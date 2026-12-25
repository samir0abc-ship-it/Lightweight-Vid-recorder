"""Draws the mouse pointer, which Windows leaves out of captured frames."""

import ctypes

import numpy as np

from . import winapi as api

_SYSTEM_IDS = (32512, 32513, 32514, 32515, 32516, 32642, 32643, 32644, 32645,
               32646, 32648, 32649, 32650, 32651)


class Pointer:
    """One pointer picture at one place, ready to draw on a frame."""

    __slots__ = ("key", "x", "y", "color", "keep", "invert")

    def __init__(self, key, x, y, color, keep, invert):
        self.key, self.x, self.y = key, x, y
        self.color, self.keep, self.invert = color, keep, invert

    def draw(self, frame):
        """Blend onto a BGRA frame. Returns what to pass to restore()."""
        h, w = self.color.shape[:2]
        x0, y0 = max(self.x, 0), max(self.y, 0)
        x1, y1 = min(self.x + w, frame.shape[1]), min(self.y + h, frame.shape[0])
        if x0 >= x1 or y0 >= y1:
            return None
        area = frame[y0:y1, x0:x1, :3]
        under = area.copy()
        cut = (slice(y0 - self.y, y1 - self.y), slice(x0 - self.x, x1 - self.x))
        out = self.color[cut] + (under.astype(np.uint16) * self.keep[cut] + 127) // 255
        np.minimum(out, 255, out=out)
        if self.invert is not None:
            out = np.where(self.invert[cut], 255 - under, out)
        area[...] = out
        return area, under

    @staticmethod
    def restore(saved):
        if saved is not None:
            saved[0][...] = saved[1]


class PointerReader:
    def __init__(self, left, top, width, height, dpi=96):
        self.left, self.top, self.width, self.height = left, top, width, height
        self.info = api.CURSORINFO()
        self.info.cbSize = ctypes.sizeof(self.info)
        self.handle = None
        self.shape = None
        self.serial = 0
        self.want = 0
        try:
            self.want = api.user32.GetSystemMetricsForDpi(13, dpi)
        except AttributeError:
            pass
        self.system = {api.user32.LoadCursorW(None, i) for i in _SYSTEM_IDS}

    def read(self):
        """The pointer as it is now, or None when it is hidden or elsewhere."""
        if not api.user32.GetCursorInfo(ctypes.byref(self.info)):
            return None
        if not (self.info.flags & 1) or not self.info.hCursor:
            return None
        if self.info.hCursor != self.handle:
            self.handle = self.info.hCursor
            self.serial += 1
            try:
                self.shape = self._render(self.handle)
            except (OSError, ValueError):
                self.shape = None
        if self.shape is None:
            return None
        color, keep, invert, hx, hy = self.shape
        x = self.info.ptScreenPos.x - self.left - hx
        y = self.info.ptScreenPos.y - self.top - hy
        h, w = color.shape[:2]
        if x >= self.width or y >= self.height or x + w <= 0 or y + h <= 0:
            return None
        return Pointer((self.serial, x, y), x, y, color, keep, invert)

    @staticmethod
    def _measure(cursor):
        info = api.ICONINFO()
        if not api.user32.GetIconInfo(cursor, ctypes.byref(info)):
            raise OSError("GetIconInfo failed")
        bmp = api.BITMAP()
        api.gdi32.GetObjectW(info.hbmColor or info.hbmMask, ctypes.sizeof(bmp),
                             ctypes.byref(bmp))
        width, height = bmp.bmWidth, bmp.bmHeight
        if not info.hbmColor:
            height //= 2
        for h in (info.hbmMask, info.hbmColor):
            if h:
                api.gdi32.DeleteObject(h)
        return width, height, info.xHotspot, info.yHotspot

    def _render(self, cursor):
        width, height, hx, hy = self._measure(cursor)
        bigger = None
        if cursor in self.system and width < self.want:
            # LR_COPYFROMRESOURCE: the sharp larger picture for a scaled display
            bigger = api.user32.CopyImage(cursor, 2, self.want, self.want, 0x4000)
        try:
            if bigger:
                width, height, hx, hy = self._measure(bigger)
            return self._paint(bigger or cursor, width, height) + (hx, hy)
        finally:
            if bigger:
                api.user32.DestroyCursor(bigger)

    @staticmethod
    def _paint(cursor, width, height):
        if not (0 < width <= 512 and 0 < height <= 512):
            raise ValueError("odd cursor size")
        dc = api.gdi32.CreateCompatibleDC(None)
        hbmp, bits = api.make_dib(dc, width, height)
        old = api.gdi32.SelectObject(dc, hbmp)
        try:
            raw = (ctypes.c_ubyte * (width * height * 4)).from_address(bits.value)
            view = np.frombuffer(raw, np.uint8).reshape(height, width, 4)
            shots = []
            for back in (0, 255):
                view[...] = back
                api.user32.DrawIconEx(dc, 0, 0, cursor, width, height, 0, None, 3)
                api.gdi32.GdiFlush()
                shots.append(view[..., :3].astype(np.int16))
        finally:
            api.gdi32.SelectObject(dc, old)
            api.gdi32.DeleteObject(hbmp)
            api.gdi32.DeleteDC(dc)
        black, white = shots
        # Drawn on black and on white: the difference is how much shows through.
        keep = np.clip(white - black, 0, 255).astype(np.uint16)
        invert = (black - white > 8).any(axis=2, keepdims=True)
        return black.astype(np.uint16), keep, (invert if invert.any() else None)
