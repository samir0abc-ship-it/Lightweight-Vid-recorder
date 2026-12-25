"""PC sound (WASAPI loopback) and microphone, lined up to the recording clock."""

import logging
import threading
import time
from collections import deque

import numpy as np

log = logging.getLogger(__name__)

RATE = 48000
BLOCK = 1024            # one AAC frame
_JUMP = int(0.15 * RATE)     # a hole or overlap this long is a real one
_SLOW = int(0.015 * RATE)    # less than this is only timing noise


class Track:
    """Puts one device's sound at the right place on the recording's timeline.

    Sound card and PC clocks differ slightly, and Windows sends no data at all
    while nothing plays. So each chunk is placed by its arrival time: holes
    become silence, and slow drift is taken out one or two samples at a time.
    """

    def __init__(self, gain=1.0):
        self.gain = gain
        self.lock = threading.Lock()    # set_format() against collect()
        self.raw = deque()      # filled by the audio callback, nothing else
        self.last_seen = time.perf_counter()
        self.rate, self.channels = RATE, 2
        self.resampler = None
        self.parts = deque()    # (start sample, 2 x n float32)
        self.end = 0
        self.drift = 0.0
        self.fresh = True       # the next chunk is the first from its device
        self.peak = 0.0

    def set_format(self, rate, channels):
        with self.lock:
            self.raw.clear()
            self.rate, self.channels = int(rate), channels
            self.resampler = None
            self.drift = 0.0
            self.fresh = True
            if self.rate != RATE:
                from av.audio.resampler import AudioResampler
                self.resampler = AudioResampler(format="fltp", layout="stereo", rate=RATE)

    def _to_stereo(self, data):
        x = np.frombuffer(data, np.float32).reshape(-1, self.channels).T
        if self.channels == 1:
            x = np.repeat(x, 2, axis=0)
        elif self.channels > 2:
            # front left/right, plus the centre where film voices sit
            x = x[:2] + 0.7 * x[2:3]
        if self.resampler is not None:
            from av import AudioFrame
            frame = AudioFrame.from_ndarray(np.ascontiguousarray(x, np.float32),
                                            format="fltp", layout="stereo")
            frame.sample_rate = self.rate
            out = [f.to_ndarray() for f in self.resampler.resample(frame)]
            x = np.concatenate(out, axis=1) if out else np.zeros((2, 0), np.float32)
        return x * self.gain if self.gain != 1.0 else x

    def collect(self):
        with self.lock:
            while self.raw:
                when, data = self.raw.popleft()
                self.place(int(when * RATE), self._to_stereo(data))

    def place(self, due_end, x):
        """Add samples whose last one belongs at due_end on the timeline."""
        n = x.shape[1]
        if n == 0:
            return
        self.peak = max(self.peak, float(np.abs(x).max()))
        if self.fresh:
            self.fresh = False
            start = due_end - n
            if start < self.end:        # before zero, or over what is there
                x = x[:, self.end - start:]
            else:
                self.end = start
        else:
            off = due_end - (self.end + n)
            self.drift += 0.05 * (off - self.drift)
            if off > _JUMP:
                self.end += off             # silence: the reader fills holes
                self.drift = 0.0
            elif off < -_JUMP:
                self.drift = 0.0            # already covered by silence
                return
            elif self.drift > _SLOW and n > 8:
                x = np.concatenate((x, x[:, -2:]), axis=1)
            elif self.drift < -_SLOW and n > 8:
                x = x[:, :-2]
        if x.shape[1]:
            self.parts.append((self.end, x))
            self.end += x.shape[1]

    def mix_into(self, out, start):
        stop = start + out.shape[1]
        while self.parts:
            at, x = self.parts[0]
            tail = at + x.shape[1]
            if at >= stop:
                break
            a, b = max(at, start), min(tail, stop)
            if a < b:
                out[:, a - start:b - start] += x[:, a - at:b - at]
            if tail > stop:
                break
            self.parts.popleft()


class Mixer:
    DELAY = 0.3     # wait this long, so that late chunks still find their place

    def __init__(self, tracks):
        self.tracks = tracks
        # An AAC encoder starts one block early. Beginning at the second block
        # keeps every time stamp at zero or later, and sound and picture level.
        self.done = BLOCK

    def read(self, now, final=False):
        """All finished blocks up to now, as (start sample, 2 x n) or None."""
        for t in self.tracks:
            t.collect()
        upto = int((now if final else now - self.DELAY) * RATE)
        n = upto - self.done
        n = -(-n // BLOCK) * BLOCK if final else n // BLOCK * BLOCK
        if n <= 0:
            return None
        out = np.zeros((2, n), np.float32)
        for t in self.tracks:
            t.mix_into(out, self.done)
        np.clip(out, -1.0, 1.0, out=out)
        start, self.done = self.done, self.done + n
        return start, out


# ---- devices ---------------------------------------------------------------------

class DefaultDevices:
    """Windows' current default speaker and microphone, to notice a change."""

    def __init__(self):
        import comtypes
        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
        from ctypes import POINTER, c_int, c_uint32, c_void_p, c_wchar_p

        class IMMDevice(IUnknown):
            _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
            _methods_ = [
                COMMETHOD([], HRESULT, "Activate", (["in"], c_void_p), (["in"], c_uint32),
                          (["in"], c_void_p), (["in"], c_void_p)),
                COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], c_uint32),
                          (["in"], c_void_p)),
                COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(c_wchar_p))),
            ]

        class IMMDeviceEnumerator(IUnknown):
            _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
            _methods_ = [
                COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int),
                          (["in"], c_uint32), (["in"], c_void_p)),
                COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int),
                          (["in"], c_int), (["out"], POINTER(POINTER(IMMDevice)))),
            ]

        self.error = comtypes.COMError
        self.all = comtypes.CoCreateInstance(
            GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"),
            interface=IMMDeviceEnumerator, clsctx=comtypes.CLSCTX_INPROC_SERVER)

    def ids(self):
        found = []
        for flow in (0, 1):
            try:
                found.append(self.all.GetDefaultAudioEndpoint(flow, 0).GetId())
            except self.error:
                found.append(None)
        return found


def list_mics():
    """Names of the microphones Windows offers, the default one first."""
    import pyaudiowpatch as pa
    p = pa.PyAudio()
    try:
        api = p.get_host_api_info_by_type(pa.paWASAPI)
        names = []
        for i in range(p.get_device_count()):
            d = p.get_device_info_by_index(i)
            if (d["hostApi"] == api["index"] and d["maxInputChannels"] > 0
                    and not d.get("isLoopbackDevice")):
                if i == api["defaultInputDevice"]:
                    names.insert(0, d["name"])
                else:
                    names.append(d["name"])
        return list(dict.fromkeys(names))
    except OSError:
        return []
    finally:
        p.terminate()


class AudioInput(threading.Thread):
    """Owns the sound devices, and opens them again when they change.

    mic is None for no microphone, "" for the default one, or a device name.
    """

    def __init__(self, clock, system=True, mic=None, mic_gain=1.0):
        super().__init__(name="audio", daemon=True)
        self.clock = clock
        self.system = Track() if system else None
        self.mic = Track(mic_gain) if mic is not None else None
        self.mic_name = mic
        self.tracks = [t for t in (self.system, self.mic) if t]
        self.mixer = Mixer(self.tracks)
        self.ready = threading.Event()
        self.quit = threading.Event()
        self.problem = ""
        self.pa = None
        self.streams = []
        self.watched = []

    def run(self):
        import comtypes
        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        defaults = ids = None
        try:
            try:
                defaults = DefaultDevices()
                ids = defaults.ids()
            except Exception as exc:
                log.warning("can't watch the default devices: %s", exc)
            self._open()
            self.ready.set()
            wait = 2.0
            while not self.quit.wait(wait):
                new = defaults.ids() if ids is not None else None
                quiet = time.perf_counter() - 2.5
                stalled = any(t.last_seen < quiet for t in self.watched)
                if new != ids or stalled or self.problem:
                    log.info("audio devices changed or stopped; opening them again")
                    ids = new
                    self._close()
                    self._open()
                wait = 5.0 if self.problem else 2.0
        except Exception:
            log.exception("audio thread failed")
            self.problem = self.problem or "Awaaz record nahi ho rahi"
        finally:
            self.ready.set()
            self._close()
            del defaults

    def _open(self):
        import pyaudiowpatch as pa
        self.problem = ""
        self.watched = []
        self.pa = p = pa.PyAudio()
        if self.system is not None:
            try:
                speaker = p.get_default_wasapi_device(d_out=True)
                self._listen(pa, self.system, p.get_wasapi_loopback_analogue_by_dict(speaker))
                self._keep_awake(pa, speaker)
            except (OSError, LookupError) as exc:
                log.warning("no PC sound: %s", exc)
                self.problem = "PC ki awaaz nahi mil rahi"
        if self.mic is not None:
            try:
                self._listen(pa, self.mic, self._find_mic(pa, p))
            except (OSError, LookupError) as exc:
                log.warning("no microphone: %s", exc)
                self.problem = "Mic nahi mil raha"

    def _find_mic(self, pa, p):
        api = p.get_host_api_info_by_type(pa.paWASAPI)
        if self.mic_name:
            for i in range(p.get_device_count()):
                d = p.get_device_info_by_index(i)
                if (d["hostApi"] == api["index"] and d["name"] == self.mic_name
                        and d["maxInputChannels"] > 0):
                    return d
        return p.get_device_info_by_index(api["defaultInputDevice"])

    def _listen(self, pa, track, device):
        rate, channels = int(device["defaultSampleRate"]), device["maxInputChannels"]
        track.set_format(rate, channels)
        clock, raw = self.clock, track.raw

        def heard(data, _frames, _time, _status):
            track.last_seen = time.perf_counter()
            if clock.running:
                raw.append((clock.now(), data))
            return None, pa.paContinue

        self.streams.append(self.pa.open(
            format=pa.paFloat32, channels=channels, rate=rate, input=True,
            input_device_index=device["index"], frames_per_buffer=rate // 40,
            stream_callback=heard))
        track.last_seen = time.perf_counter()
        self.watched.append(track)
        log.info("listening to %s (%d Hz, %d ch)", device["name"], rate, channels)

    def _keep_awake(self, pa, speaker):
        """Play silence, so that Windows keeps sending PC sound without gaps."""
        rate, channels = int(speaker["defaultSampleRate"]), speaker["maxOutputChannels"]
        block = rate // 10
        silence = bytes(block * channels * 4)

        def silent(_data, frames, _time, _status):
            need = frames * channels * 4
            return (silence if need == len(silence) else bytes(need)), pa.paContinue

        try:
            self.streams.append(self.pa.open(
                format=pa.paFloat32, channels=channels, rate=rate, output=True,
                output_device_index=speaker["index"], frames_per_buffer=block,
                stream_callback=silent))
        except OSError as exc:
            log.info("no silent stream (%s); gaps are filled by time instead", exc)
            if self.system in self.watched:
                self.watched.remove(self.system)

    def _close(self):
        for s in self.streams:
            try:
                s.close()
            except OSError:
                pass
        self.streams = []
        if self.pa is not None:
            self.pa.terminate()
            self.pa = None

    def stop(self):
        self.quit.set()
