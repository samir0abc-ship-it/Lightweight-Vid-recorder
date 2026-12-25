"""A picture of the mouse pointer, and how to draw it on a frame."""

import numpy as np


class Pointer:
    """One pointer picture at one place, ready to draw on a frame."""

    __slots__ = ("key", "x", "y", "color", "keep", "invert")

    def __init__(self, key, x, y, color, keep, invert):
        self.key, self.x, self.y = key, x, y
        self.color, self.keep, self.invert = color, keep, invert

    def rect(self):
        h, w = self.color.shape[:2]
        return self.x, self.y, self.x + w, self.y + h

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
