"""Finds the lightest H.264 encoder this PC has, and writes the MP4."""

import logging
import time
from dataclasses import dataclass, field
from fractions import Fraction

import av
import numpy as np
from av.video.reformatter import VideoReformatter

from .audio import RATE
from .compare import BLOCK, changed_columns, changed_rows
from .stillframes import StillFrames, Unsupported

log = logging.getLogger(__name__)

QUALITIES = ("small", "normal", "best")
KEY_SECONDS = 2         # between key frames while things move: smooth to scrub
STILL_KEY_SECONDS = 5   # the same while little or nothing moves
I_FRAME = 1


@dataclass(frozen=True)
class Choice:
    codec: str
    label: str
    hardware: bool
    options: dict = field(default_factory=dict, hash=False)
    bitrate: int = 0


def _bitrate(width, height, fps, quality):
    per_pixel = {"small": 0.045, "normal": 0.08, "best": 0.14}[quality]
    return int(min(max(width * height * fps * per_pixel, 1_500_000), 40_000_000))


def choices(width, height, fps, quality):
    """Encoders to try, in order. The graphics chip's own encoder comes first."""
    q = QUALITIES.index(quality)
    rate = _bitrate(width, height, fps, quality)
    # Each one is told to hand every frame back at once, see stillframes.py.
    qsv = {"preset": "veryfast", "async_depth": "1", "forced_idr": "1"}
    icq = str((29, 25, 20)[q])
    yield Choice("h264_qsv", "Intel Quick Sync", True, {**qsv, "global_quality": icq})
    yield Choice("h264_qsv", "Intel Quick Sync", True, dict(qsv), rate)
    qp = (28, 24, 20)[q]
    yield Choice("h264_amf", "AMD VCE", True, {
        "usage": "transcoding", "quality": "speed", "rc": "cqp",
        "qp_i": str(qp - 2), "qp_p": str(qp), "forced_idr": "1"})
    yield Choice("h264_nvenc", "NVIDIA NVENC", True, {
        "preset": "p2", "rc": "vbr", "cq": str(qp + 1), "zerolatency": "1",
        "delay": "0", "forced-idr": "1"})
    yield Choice("h264_mf", "Windows hardware encoder", True,
                 {"hw_encoding": "1", "rate_control": "u_vbr"}, rate)
    # A fixed quantiser spares x264 the scaled-down copy it makes of each frame
    # to plan its bits: about a third of its work.
    yield Choice("libx264", "CPU (x264 ultrafast)", False, {
        "preset": "ultrafast", "tune": "zerolatency", "forced-idr": "1",
        "qp": str((28, 24, 20)[q])})


def _setup(ctx, choice, width, height, fps):
    ctx.width, ctx.height, ctx.pix_fmt = width, height, "nv12"
    ctx.time_base = Fraction(1, fps)
    ctx.framerate = Fraction(fps, 1)
    ctx.gop_size = fps * KEY_SECONDS
    ctx.max_b_frames = 0            # easier for editors to play
    ctx.color_range = 1
    ctx.colorspace = ctx.color_primaries = ctx.color_trc = 1    # BT.709
    if choice.bitrate:
        ctx.bit_rate = choice.bitrate
    if choice.codec == "libx264":
        # One thread does less work in all. Two only where one may be too slow.
        ctx.thread_count = 2 if width * height * fps > 1920 * 1080 * 30 else 1


def _check(choice, width, height, fps):
    """Really encode a short clip: opening alone does not prove a driver works.

    Returns True when hand-written still frames fit between this encoder's own.
    To know that, the clip is decoded again and compared picture by picture.
    """
    ctx = av.CodecContext.create(choice.codec, "w")
    _setup(ctx, choice, width, height, fps)
    ctx.options = dict(choice.options)
    ctx.open()
    size, stream, shows, stills, at_once = 0, b"", [], None, True
    for i in range(7):
        frame = av.VideoFrame(width, height, "nv12")
        bars = np.full((frame.planes[0].line_size,), 40, np.uint8)
        bars[i * 40 + 32:i * 40 + 160] = 200
        frame.planes[0].update(np.tile(bars, height).tobytes())
        frame.planes[1].update(bytes([128]) * frame.planes[1].buffer_size)
        frame.pts, frame.time_base = i, ctx.time_base
        if i == 5:
            frame.pict_type = I_FRAME
        packets = ctx.encode(frame)
        size += sum(p.size for p in packets)
        if len(packets) != 1:
            at_once = False
        if not at_once:
            continue
        data = bytes(packets[0])
        try:
            stills = stills or StillFrames(bytes(ctx.extradata or b"") + data)
            stream += stills.encoded(data)
            shows.append(i)
            for _ in range(i % 3):
                stream += stills.still()
                shows.append(i)
        except (Unsupported, IndexError) as exc:
            log.info("%s: no still frames (%s)", choice.codec, exc)
            at_once = False
    size += sum(p.size for p in ctx.encode(None))
    if size == 0:
        raise RuntimeError("no output")
    if not at_once:
        return False
    try:
        return _decodes_to(bytes(ctx.extradata or b"") + stream, shows)
    except Exception as exc:
        log.info("%s: still frames do not decode (%s)", choice.codec, exc)
        return False


def _decodes_to(stream, shows):
    decoder = av.CodecContext.create("h264", "r")
    decoder.thread_count = 1
    decoder.options = {"err_detect": "explode"}
    frames = []
    for packet in decoder.parse(stream) + decoder.parse(None):
        frames += decoder.decode(packet)
    frames += decoder.decode(None)
    if len(frames) != len(shows):
        return False
    for frame, i in zip(frames, shows):
        plane = frame.planes[0]
        row = np.frombuffer(plane, np.uint8).reshape(-1, plane.line_size)
        row = row[frame.height // 2, :frame.width].astype(int)
        bright = row[i * 40 + 40:i * 40 + 152]
        if bright.min() < 150 or row[i * 40 + 176:].max() > 90 or row[:i * 40 + 16].max() > 90:
            return False
    return True


_failed = set()
_stills = {}


def pick(width, height, fps, quality, force_cpu=False):
    """The best encoder that works here, as (choice, still frames allowed)."""
    for choice in choices(width, height, fps, quality):
        if force_cpu and choice.hardware:
            continue
        key = (choice.codec, bool(choice.bitrate))
        if key in _failed:
            continue
        case = (key, width, height, fps, quality)
        if case in _stills:
            return choice, _stills[case]
        t = time.perf_counter()
        try:
            _stills[case] = _check(choice, width, height, fps)
        except Exception as exc:
            log.info("%s does not work here: %s", choice.codec, exc)
            if width >= 640 and height >= 360:
                _failed.add(key)
            continue
        log.info("using %s, still frames %s (checked in %.0f ms)", choice.label,
                 _stills[case], (time.perf_counter() - t) * 1000)
        return choice, _stills[case]
    raise RuntimeError("Koi video encoder nahi chala")


# -- the file ----------------------------------------------------------------------

def _runs(rows):
    """[3, 4, 5, 9] as [(3, 6), (9, 10)]."""
    out = []
    for n in rows:
        if out and out[-1][1] == n:
            out[-1][1] = n + 1
        else:
            out.append([n, n + 1])
    return out


class Allowance:
    """How many bytes of plain pixels may be stored: a rate, with some saved up."""

    RATE, SAVED = 500_000, 400_000

    def __init__(self, fps):
        self.per_frame = self.RATE / fps
        self.left, self.index = self.SAVED, 0

    def spend(self, size, index):
        self.left = min(self.left + (index - self.index) * self.per_frame, self.SAVED)
        self.index = index
        if size > self.left:
            return False
        self.left -= size
        return True


class Writer:
    """One MP4 file. Used from a single thread."""

    def __init__(self, path, choice, stills, in_size, out_size, fps, with_audio):
        self.in_w, self.in_h = in_size
        self.out_w, self.out_h = out_size
        self.same_size = in_size == out_size
        self.fps = fps
        self.convert = VideoReformatter()
        self.use_stills = stills
        self.stills = None
        self.yuv = None         # the picture on show, as the encoder wants it
        self.planes = None      # its memory, where it may be changed in place
        self.pointer = None
        self.blocks = None      # macroblocks that differ, or None for many
        self.last_key = 0
        self.last_big = 0       # frame of the latest change too large to patch in
        self.stale = False      # the encoder has not seen the picture on show
        self.can_patch = stills and not choice.hardware
        self.allowance = Allowance(fps)
        self.patches = 0
        self.encoded = 0        # frames that really went through the encoder
        # Until it is closed the file is in pieces, so that a crash or power cut
        # loses only the last seconds. On close it becomes a normal MP4.
        self.box = av.open(path, "w", format="mp4",
                           options={"movflags": "hybrid_fragmented",
                                    "frag_duration": "2000000", "flush_packets": "1"})
        try:
            self.video = self.box.add_stream(choice.codec, rate=fps,
                                             options=dict(choice.options))
            ctx = self.video.codec_context
            _setup(ctx, choice, self.out_w, self.out_h, fps)
            self.video.time_base = ctx.time_base
            self.tick = ctx.time_base
            self.audio = None
            if with_audio:
                self.audio = self.box.add_stream("aac", rate=RATE, layout="stereo",
                                                 options={"aac_coder": "fast"})
                self.audio.codec_context.bit_rate = 160_000
            ctx.open()
        except Exception:
            self.box.close()
            raise

    # -- the picture -----------------------------------------------------------------

    def show(self, slot, before, pointer):
        """Make slot's pixels, with the pointer, the picture on show.

        before is the slot shown until now. Returns False if nothing differs.
        """
        marks = []
        if (pointer.key if pointer else None) != (self.pointer and self.pointer.key):
            marks = [p.rect() for p in (self.pointer, pointer) if p]
        if self.yuv is None:
            rows, self.blocks = None, None
        else:
            rows = [] if slot is before else changed_rows(slot.pixels, before.pixels)
            if not rows and not marks:
                return False
            rows = self._find_blocks(slot.pixels, before.pixels, rows, marks)
        self.pointer = pointer
        saved = pointer.draw(slot.pixels) if pointer else None
        try:
            if self.planes is None or not self.same_size or rows is None:
                self._convert_all(slot)
            else:
                for first, last in _runs(rows):
                    self._convert_rows(slot.pixels, first * BLOCK,
                                       min(last * BLOCK, self.in_h))
        finally:
            if saved:
                pointer.restore(saved)
        return True

    def _find_blocks(self, new, old, rows, marks):
        """Note which macroblocks differ. Returns the block rows to convert again,
        or None if so much differs that converting everything is quicker."""
        self.blocks = None
        if len(rows) * BLOCK > 0.6 * self.in_h:
            return None
        if not self.same_size:
            return rows
        across, down = -(-self.in_w // BLOCK), -(-self.in_h // BLOCK)
        blocks = set()
        if self.can_patch and len(rows) <= 24:
            for n in rows:
                part = slice(n * BLOCK, (n + 1) * BLOCK)
                a, b = (x[part].view(np.uint32)[..., 0] for x in (new, old))
                blocks.update(n * across + c for c in changed_columns(a, b))
        rows = set(rows)
        for left, top, right, bottom in marks:
            for n in range(max(top // BLOCK, 0), min((bottom - 1) // BLOCK + 1, down)):
                rows.add(n)
                blocks.update(range(n * across + max(left // BLOCK, 0),
                                    n * across + min((right - 1) // BLOCK + 1, across)))
        if self.can_patch and len(rows) <= 32:
            self.blocks = sorted(blocks)
        return sorted(rows)

    def _to_nv12(self, frame, width, height):
        return self.convert.reformat(
            frame, width, height, "nv12",
            interpolation="POINT" if self.same_size else "AREA",
            dst_colorspace="ITU709", dst_color_range=1, threads=1)

    @staticmethod
    def _views(frame, height):
        return [np.frombuffer(p, np.uint8).reshape(-1, p.line_size)[:rows]
                for p, rows in zip(frame.planes, (height, height // 2))]

    def _convert_all(self, slot):
        self.yuv = self._to_nv12(slot.frame, self.out_w, self.out_h)
        # The encoder is done with a frame once it has handed the packet back,
        # and only then may the next picture be written over this one.
        if self.use_stills and self.same_size:
            self.planes = self._views(self.yuv, self.out_h)

    def _convert_rows(self, pixels, top, bottom):
        part = self._to_nv12(wrap(pixels[top:bottom]), self.out_w, bottom - top)
        luma, chroma = self._views(part, bottom - top)
        w = self.out_w
        self.planes[0][top:bottom, :w] = luma[:, :w]
        self.planes[1][top // 2:bottom // 2, :w] = chroma[:, :w]

    # -- the file --------------------------------------------------------------------

    def write_picture(self, index):
        """Put the picture on show into the file as frame number index."""
        if self._write_patch(index):
            return
        yuv = self.yuv
        yuv.pts, yuv.time_base = index, self.tick
        key = self.stale or index - self.last_key >= KEY_SECONDS * self.fps
        yuv.pict_type = I_FRAME if key and self.use_stills else 0
        if key:
            self.last_key = index
        self.stale = False
        self.encoded += 1
        for packet in self.video.encode(yuv):
            if self.use_stills:
                packet = self._fit_in(packet)
            packet.duration = 1
            self.box.mux(packet)

    def _write_patch(self, index):
        """Store a small change as it is, without the encoder, if that is wise."""
        if self.stills is None or not self.can_patch or not self.stills.can_patch:
            return False
        blocks, self.blocks = self.blocks, None
        if blocks is None or not self.allowance.spend(len(blocks) * 384, index):
            self.last_big = index
            return False
        # Going back to the encoder costs a key frame, so don't leave it while
        # large changes are still coming.
        if (not self.stale and index - self.last_big < self.fps // 2
                or index - self.last_key >= STILL_KEY_SECONDS * self.fps):
            return False
        across = -(-self.out_w // BLOCK)
        data = self.stills.patched(
            [(n, self._block(n % across * BLOCK, n // across * BLOCK)) for n in blocks])
        self.stale = True
        self.patches += 1
        self._mux(data, index)
        return True

    def _block(self, x, y):
        luma, chroma = self.planes
        w, h = self.out_w, self.out_h
        a = luma[y:min(y + 16, h), x:min(x + 16, w)]
        b = chroma[y // 2:min(y // 2 + 8, h // 2), x:min(x + 16, w)]
        if a.shape != (16, 16):
            # Past the picture's edge: what is there is cut off when shown.
            a = np.pad(a, ((0, 16 - a.shape[0]), (0, 16 - a.shape[1])), "edge")
            b = np.pad(b, ((0, 8 - b.shape[0]), (0, 16 - b.shape[1])), "wrap")
        return a.tobytes() + b[:, 0::2].tobytes() + b[:, 1::2].tobytes()

    def _fit_in(self, packet):
        """Number an encoder's frame so that it follows our still frames."""
        data = bytes(packet)
        packet.dts = packet.pts
        try:
            if self.stills is None:
                head = bytes(self.video.codec_context.extradata or b"")
                self.stills = StillFrames(head + data)
            fixed = self.stills.encoded(data)
        except Unsupported as exc:
            if self.stills is not None and self.stills.added:
                raise
            log.warning("still frames switched off: %s", exc)
            self.use_stills, self.stills, self.planes = False, None, None
            return packet
        return packet if fixed is data else self._packet(fixed, packet.pts)

    def write_repeat(self, index):
        """Show the same picture for one more frame."""
        if (self.stills is None
                or index - self.last_key >= STILL_KEY_SECONDS * self.fps):
            self.blocks = None
            self.write_picture(index)
        else:
            self._mux(self.stills.still(), index)

    def _packet(self, data, pts):
        packet = av.Packet(data)
        packet.stream = self.video
        packet.pts = packet.dts = pts
        packet.time_base = self.tick
        return packet

    def _mux(self, data, index):
        packet = self._packet(data, index)
        packet.duration = 1
        self.box.mux(packet)

    def write_audio(self, start, samples):
        frame = av.AudioFrame.from_ndarray(samples, format="fltp", layout="stereo")
        frame.sample_rate = RATE
        frame.pts, frame.time_base = start, Fraction(1, RATE)
        self.box.mux(self.audio.encode(frame))

    def close(self):
        try:
            for stream in (self.video, self.audio):
                if stream is not None:
                    self.box.mux(stream.encode(None))
        finally:
            self.box.close()


def wrap(array):
    """A video frame that shares the array's memory: nothing is copied."""
    return av.VideoFrame.from_numpy_buffer(np.ascontiguousarray(array), "bgra")
