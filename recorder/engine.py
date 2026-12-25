"""The recording itself: one thread looks at the screen, one writes the file."""

import logging
import os
import queue
import shutil
import threading
import time
from dataclasses import dataclass

import numpy as np

from . import winapi as api
from .audio import AudioInput
from .capture import open_source
from .cursor import PointerReader
from .encoder import Writer, pick, wrap

log = logging.getLogger(__name__)

SLOTS = 5               # newest, being filled, last written, and the ones waiting
WAITING = 2             # frames that may wait for the encoder before we skip
LOW_DISK = 300 * 1048576


@dataclass(frozen=True)
class Settings:
    monitor: api.Monitor
    region: tuple | None = None     # (left, top, right, bottom) on the desktop
    max_height: int = 1080          # 0 keeps the screen's own size
    fps: int = 30
    quality: str = "normal"
    pointer: bool = True
    system_audio: bool = True
    mic: str | None = None          # None off, "" default, or a device name
    force_cpu: bool = False
    force_gdi: bool = False


class Clock:
    """Seconds recorded so far. It stands still while paused."""

    def __init__(self):
        self.base = 0.0
        self.since = None

    @property
    def running(self):
        return self.since is not None

    def start(self):
        if self.since is None:
            self.since = time.perf_counter()

    def pause(self):
        if self.since is not None:
            self.base, self.since = self.now(), None

    def now(self):
        since = self.since
        return self.base if since is None else self.base + time.perf_counter() - since


class Slot:
    """A reusable frame buffer. Free again when nobody holds it."""

    def __init__(self, width, height):
        self.pixels = np.zeros((height, width, 4), np.uint8)
        self.frame = wrap(self.pixels)
        self.users = 0


class Pool:
    def __init__(self, count, width, height):
        self.slots = [Slot(width, height) for _ in range(count)]
        self.lock = threading.Lock()

    def take(self):
        with self.lock:
            for s in self.slots:
                if s.users == 0:
                    s.users = 1
                    return s
        return None

    def hold(self, slot):
        with self.lock:
            slot.users += 1

    def drop(self, slot):
        with self.lock:
            slot.users -= 1


def fit(width, height, max_height):
    """The video's size: never larger than the source, always even."""
    if max_height and height > max_height:
        width, height = round(width * max_height / height), max_height
    return max(width // 2 * 2, 2), max(height // 2 * 2, 2)


class Recorder:
    def __init__(self, settings, path):
        s = self.settings = settings
        self.path = path
        m = s.monitor
        left, top, right, bottom = s.region or (m.left, m.top, m.right, m.bottom)
        self.left, self.top = left, top
        self.width, self.height = (right - left) // 2 * 2, (bottom - top) // 2 * 2
        if self.width < 64 or self.height < 64:
            raise ValueError("Area bahut chhota hai")
        self.out_size = fit(self.width, self.height, s.max_height)
        self.clock = Clock()
        self.stopping = threading.Event()
        self.queue = queue.Queue()
        self.error = ""
        self.warning = ""
        self.source_name = self.encoder_name = ""
        self.captured = self.dropped = self.written = self.skipped = 0
        self.grab_time = self.encode_time = 0.0
        self.audio = None
        self.writer = None
        self.threads = []
        self.cpu0 = self.t0 = 0.0

    # -- control, from the window's thread -------------------------------------------

    def start(self):
        """Open everything first, then start the clock. Raises if it can't."""
        s = self.settings
        if shutil.disk_usage(os.path.dirname(self.path)).free < LOW_DISK:
            raise RuntimeError("Disk mein jagah bahut kam hai")
        choice, stills = pick(*self.out_size, s.fps, s.quality, s.force_cpu)
        self.encoder_name = choice.label
        self.hardware = choice.hardware
        if s.system_audio or s.mic is not None:
            self.audio = AudioInput(self.clock, s.system_audio, s.mic)
            self.audio.start()
        self.pool = Pool(SLOTS, self.width, self.height)
        opened = threading.Event()
        look = threading.Thread(target=self._look, args=(opened,), name="screen", daemon=True)
        look.start()
        try:
            if not opened.wait(15):
                raise RuntimeError("Screen capture shuru nahi hua")
            if self.error:
                raise RuntimeError(self.error)
            if self.audio:
                self.audio.ready.wait(6)
            self.writer = Writer(self.path, choice, stills, (self.width, self.height),
                                 self.out_size, s.fps, bool(self.audio))
        except Exception:
            self.stopping.set()
            if self.audio:
                self.audio.stop()
            raise
        write = threading.Thread(target=self._write, name="writer", daemon=True)
        self.threads = [look, write]
        self.cpu0, self.t0 = api.cpu_seconds(), time.perf_counter()
        self.clock.start()
        write.start()

    def pause(self):
        self.clock.pause()

    def resume(self):
        self.clock.start()

    @property
    def paused(self):
        return not self.clock.running

    def stop(self):
        """Finish the file. May take a moment; safe to call twice."""
        self.clock.pause()
        self.stopping.set()
        if self.threads:
            look, write = self.threads
            write.join(60)
            look.join(2)
        if self.audio:
            self.audio.stop()
            self.audio.join(3)
        return self.report()

    @property
    def finished(self):
        return bool(self.threads) and not self.threads[1].is_alive()

    def report(self):
        wall = max(time.perf_counter() - self.t0, 0.001)
        ticks = self.captured + self.dropped
        return {
            "seconds": self.clock.now(),
            "encoder": self.encoder_name,
            "source": self.source_name,
            "written": self.written,
            "encoded": self.writer.encoded if self.writer else 0,
            "captured": self.captured,
            "dropped": self.dropped,
            "drop_percent": 100 * self.dropped / max(self.clock.now() * self.settings.fps, 1),
            "cpu_percent": 100 * (api.cpu_seconds() - self.cpu0) / wall / (os.cpu_count() or 1),
            "grab_ms": 1000 * self.grab_time / max(ticks, 1),
            "encode_ms": 1000 * self.encode_time / max(self.written, 1),
            "memory_mb": api.memory_mb(),
            "size": self.out_size,
        }

    # -- screen thread ---------------------------------------------------------------

    def _look(self, opened):
        source = None
        try:
            api.raise_thread_priority()
            shown = self.pool.take()
            s = self.settings
            source = open_source(s.monitor, self.left, self.top, self.width, self.height,
                                 shown.pixels, s.force_gdi)
            self.source_name = source.name
            pointer = (PointerReader(self.left, self.top, self.width, self.height,
                                     s.monitor.dpi) if s.pointer else None)
            opened.set()
            self._watch(source, pointer, shown)
        except Exception as exc:
            log.exception("screen capture failed")
            self.error = self.error or f"Screen capture ruk gaya: {exc}"
            self.stopping.set()
        finally:
            opened.set()
            if source is not None:
                try:
                    source.close()
                except Exception:
                    log.exception("closing the screen source")

    def _watch(self, source, pointer, shown):
        fps, clock, pool = self.settings.fps, self.clock, self.pool
        tick, changed, last_key = -1, True, None
        while not self.stopping.is_set():
            if not clock.running:
                self.stopping.wait(0.02)
                continue
            now = clock.now()
            due = int(now * fps)
            if due <= tick:
                time.sleep(max((tick + 1) / fps - now, 0.0005))
                continue
            tick = due
            begin = time.perf_counter()
            slot = pool.take()
            if slot is not None:
                if source.grab(slot.pixels):
                    pool.drop(shown)
                    shown, changed = slot, True
                else:
                    pool.drop(slot)
            seen = pointer.read() if pointer else None
            key = seen.key if seen else None
            if slot is None or ((changed or key != last_key)
                                and self.queue.qsize() >= WAITING):
                self.dropped += 1
            elif changed or key != last_key:
                pool.hold(shown)
                self.queue.put((tick, shown, seen))
                self.captured += 1
                changed, last_key = False, key
            self.grab_time += time.perf_counter() - begin

    # -- writer thread ---------------------------------------------------------------

    def _write(self):
        try:
            self._write_all()
        except Exception as exc:
            log.exception("writing failed")
            self.error = self.error or f"File likhna ruk gaya: {exc}"
        finally:
            self.stopping.set()
            self.clock.pause()
            try:
                self.writer.close()
            except Exception as exc:
                log.exception("closing the file")
                self.error = self.error or f"File band nahi hui: {exc}"

    def _write_all(self):
        fps, clock, writer = self.settings.fps, self.clock, self.writer
        following = 0           # index of the next video frame
        shown = None            # the slot whose picture is on show
        last_check = 0.0

        def repeat(upto):
            """A steady frame rate: show the last picture again until upto."""
            nonlocal following
            while following < upto:
                if self.queue.qsize() > 1 and not self.stopping.is_set():
                    # Behind already: leave a longer frame, don't add work.
                    self.skipped += upto - following
                    following = upto
                    return
                writer.write_repeat(following)
                following += 1
                self.written += 1

        while True:
            ending = self.stopping.is_set()
            try:
                item = self.queue.get(timeout=0 if ending else 0.25)
            except queue.Empty:
                item = None
            begin = time.perf_counter()
            if item is not None:
                tick, slot, pointer = item
                if shown is not None:
                    repeat(tick)            # the old picture, up to this moment
                different = writer.show(slot, shown, pointer)
                if shown is not None:
                    self.pool.drop(shown)
                shown = slot
                if different:
                    writer.write_picture(following)
                else:
                    writer.write_repeat(following)
                following += 1
                self.written += 1
            elif shown is not None and not ending:
                # Nothing moved. Stay a little behind, since a frame for the
                # latest ticks may still be on its way.
                repeat(int((clock.now() - 0.1) * fps))
            if ending and item is None:
                break
            if self.audio:
                block = self.audio.mixer.read(clock.now())
                if block:
                    writer.write_audio(*block)
            self.encode_time += time.perf_counter() - begin
            if begin - last_check > 5:
                last_check = begin
                self._check_disk()
        if shown is not None:
            repeat(max(int(clock.now() * fps), 1))
        if self.audio:
            block = self.audio.mixer.read(clock.now(), final=True)
            if block:
                writer.write_audio(*block)

    def _check_disk(self):
        free = shutil.disk_usage(os.path.dirname(self.path)).free
        if free < LOW_DISK:
            self.error = "Disk bhar gayi, isliye recording rok kar save kar di"
            self.stopping.set()
