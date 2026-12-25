"""Screen sources. Both fill a BGRA array the caller owns and reuses."""

import ctypes
import logging
import time

import numpy as np

from . import winapi as api
from .compare import memcmp

log = logging.getLogger(__name__)


class GdiSource:
    """Plain BitBlt. Slower than dxcam, but works where dxcam can't start."""

    name = "GDI"

    def __init__(self, left, top, width, height):
        self.left, self.top, self.width, self.height = left, top, width, height
        self.screen = api.user32.GetDC(None)
        self.dc = api.gdi32.CreateCompatibleDC(self.screen)
        self.hbmp, bits = api.make_dib(self.dc, width, height)
        self.old = api.gdi32.SelectObject(self.dc, self.hbmp)
        raw = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
        self.view = np.frombuffer(raw, np.uint8).reshape(height, width, 4)
        self.pixels = self.view.view(np.uint32)
        self.last = None

    def grab(self, dst):
        if not api.gdi32.BitBlt(self.dc, 0, 0, self.width, self.height,
                                self.screen, self.left, self.top, 0x00CC0020):
            return False
        api.gdi32.GdiFlush()
        if self.last is None:
            self.last = self.pixels.copy()
        elif not memcmp(self.last.ctypes.data, self.pixels.ctypes.data, self.last.nbytes):
            return False
        else:
            np.copyto(self.last, self.pixels)
        np.copyto(dst, self.view)
        return True

    def close(self):
        if self.dc:
            self.view = self.pixels = None
            api.gdi32.SelectObject(self.dc, self.old)
            api.gdi32.DeleteObject(self.hbmp)
            api.gdi32.DeleteDC(self.dc)
            api.user32.ReleaseDC(None, self.screen)
            self.dc = None


class DxcamSource:
    """dxcam (Desktop Duplication): hands over a frame only when one changed."""

    name = "dxcam"

    def __init__(self, monitor, left, top, width, height):
        import dxcam

        device, output = self._find(dxcam, monitor.device)
        self.region = (left - monitor.left, top - monitor.top,
                       left - monitor.left + width, top - monitor.top + height)
        self.width, self.height = width, height
        # BGRA and the numpy processor: no colour conversion, and no OpenCV.
        self.cam = dxcam.create(device_idx=device, output_idx=output,
                                region=self.region, output_color="BGRA",
                                max_buffer_len=2, processor_backend="numpy")
        self.screen_size = (self.cam.width, self.cam.height)
        if self.screen_size != (monitor.width, monitor.height):
            log.warning("dxcam sees %s, Windows says %dx%d", self.screen_size,
                        monitor.width, monitor.height)
        self.into = getattr(self.cam, "_grab_into", None)
        self.seen = None        # the duplicator that gave us its first picture
        self._skip_pointer_moves()

    def _skip_pointer_moves(self):
        """dxcam copies the whole screen when only the pointer moved. We draw the
        pointer ourselves, so such an update is no news and needs no copy."""
        acquire = getattr(self.cam, "_acquire_new_frame", None)
        if acquire is None:
            return

        def only_news(wait_for_frame=False):
            if not acquire(wait_for_frame=wait_for_frame):
                return False
            now = self.cam._duplicator
            if self.seen is now and getattr(now, "accumulated_frames", 1) == 0:
                now.release_frame()
                return False
            self.seen = now
            return True

        self.cam._acquire_new_frame = only_news

    @staticmethod
    def _find(dxcam, device_name):
        factory = getattr(dxcam, "__factory", None)
        if factory is not None:
            for d, outputs in enumerate(factory.outputs):
                for o, output in enumerate(outputs):
                    if output.devicename == device_name:
                        return d, o
        return 0, None

    def grab(self, dst):
        if (self.cam.width, self.cam.height) != self.screen_size:
            return self._grab_resized(dst)
        if self.into is not None:
            return bool(self.into(self.region, dst)[0])
        frame = self.cam.grab(region=self.region, copy=False)
        if frame is None or frame.shape != dst.shape:
            return False
        np.copyto(dst, frame)
        return True

    def _grab_resized(self, dst):
        """The screen's resolution changed mid-recording: keep the video's size."""
        frame = self.cam.grab(region=(0, 0, self.cam.width, self.cam.height), copy=False)
        if frame is None:
            return False
        x, y = self.region[:2]
        part = frame[y:y + self.height, x:x + self.width]
        dst[...] = 0
        dst[:part.shape[0], :part.shape[1]] = part
        return True

    def close(self):
        self.cam.release()


def open_source(monitor, left, top, width, height, first_frame, force_gdi=False):
    """Open the best source and put the screen's first picture in first_frame."""
    source = None
    if not force_gdi:
        try:
            source = DxcamSource(monitor, left, top, width, height)
        except Exception as exc:
            log.warning("dxcam could not start (%s); using GDI", exc)
    if source is None:
        source = GdiSource(left, top, width, height)
    end = time.perf_counter() + 0.7
    while time.perf_counter() < end:
        # The very first frame can be blank while Windows sets things up.
        if source.grab(first_frame) and first_frame[..., :3].any():
            return source
        time.sleep(0.01)
    # Nothing on the screen has moved yet, so take one still picture ourselves.
    still = GdiSource(left, top, width, height)
    still.grab(first_frame)
    still.close()
    return source
