"""The MP4 writer, fed with made-up screens and read back."""

import os
import tempfile
import unittest

import av
import numpy as np

from recorder.compare import changed_columns, changed_rows
from recorder.encoder import Writer, pick, wrap
from recorder.pointer import Pointer

W, H, FPS = 1366, 760, 30     # neither side a multiple of 16


class Slot:
    def __init__(self, pixels):
        self.pixels = pixels
        self.frame = wrap(pixels)


def pointer(serial, x, y):
    color = np.full((32, 32, 3), 200, np.uint16)
    keep = np.zeros((32, 32, 3), np.uint16)
    return Pointer((serial, x, y), x, y, color, keep, None)


def screens():
    """(slot, pointer) for each frame; the same slot when nothing changed."""
    rng = np.random.default_rng(5)
    page = np.full((H, W, 4), 30, np.uint8)
    page[100:600, 80:900, :3] = rng.integers(0, 255, (500, 820, 3)) // 16 * 16
    slot, out = Slot(page), []
    for i in range(150):
        if i in (20, 21, 40, 41, 42, 90) or 100 <= i < 112:
            page = slot.pixels.copy()
            at = (i * 13) % 700
            page[at:at + 14, 200:260, :3] = rng.integers(0, 255, 3)
            if i == 90:
                page = np.roll(page, 77, 0)
            slot = Slot(page)
        elif i == 60:                       # a new buffer with the same picture
            slot = Slot(slot.pixels.copy())
        where = (300 + 9 * max(i - 70, 0), 200 + 5 * max(i - 70, 0)) if i < 80 else (390, 250)
        out.append((slot, pointer(1, *where)))
    return out


class WriterTest(unittest.TestCase):
    def record(self, stills, out_size=(W, H)):
        choice, works = pick(*out_size, FPS, "best", force_cpu=True)
        self.assertTrue(works)
        path = os.path.join(tempfile.mkdtemp(), "x.mp4")
        writer = Writer(path, choice, stills, (W, H), out_size, FPS, True)
        before = None
        for i, (slot, mark) in enumerate(screens()):
            clean = slot.pixels.copy()
            if writer.show(slot, before, mark):
                writer.write_picture(i)
            else:
                writer.write_repeat(i)
            self.assertTrue(np.array_equal(clean, slot.pixels), "the pointer was left on")
            before = slot
        writer.write_audio(1024, np.zeros((2, 1024 * 230), np.float32))
        writer.close()
        with av.open(path) as box:
            self.assertEqual(box.streams.video[0].average_rate, FPS)
            frames = [(f.pts * f.time_base, f.to_ndarray(format="yuv420p"))
                      for f in box.decode(video=0)]
        return frames, writer.encoded, path

    def test_matches_a_full_recording(self):
        frames, encoded, _ = self.record(True)
        self.assertEqual(len(frames), 150)
        self.assertLess(encoded, 30)
        for i, ((slot, mark), (t, got)) in enumerate(zip(screens(), frames)):
            self.assertAlmostEqual(float(t), i / FPS, places=4)
            saved = mark.draw(slot.pixels)
            want = slot.frame.reformat(W, H, "yuv420p", interpolation="POINT",
                                       dst_colorspace="ITU709", dst_color_range=1)
            want = want.to_ndarray()
            mark.restore(saved)
            error = np.abs(got.astype(int) - want)
            self.assertLess(error.mean(), 2.0, i)
            self.assertLess(np.percentile(error, 99.9), 40, i)

    def test_without_still_frames(self):
        frames, encoded, _ = self.record(False)
        self.assertEqual((len(frames), encoded), (150, 150))

    def test_power_cut(self):
        """A copy taken while recording a still screen already plays."""
        choice, works = pick(W, H, FPS, "normal", force_cpu=True)
        path = os.path.join(tempfile.mkdtemp(), "x.mp4")
        writer = Writer(path, choice, works, (W, H), (W, H), FPS, True)
        slot, mark = screens()[0]
        writer.show(slot, None, mark)
        writer.write_picture(0)
        for i in range(1, 300):
            writer.write_repeat(i)
            if i % 30 == 0:
                writer.write_audio(1024 + (i // 30 - 1) * 47 * 1024,
                                   np.zeros((2, 47 * 1024), np.float32))
        with open(path, "rb") as f:
            so_far = f.read()
        writer.close()
        with open(path + ".cut.mp4", "wb") as f:
            f.write(so_far)
        with av.open(path + ".cut.mp4") as box:
            self.assertGreater(sum(1 for _ in box.decode(video=0)), 200)

    def test_scaled(self):
        frames, encoded, _ = self.record(True, (1138, 640))
        self.assertEqual(len(frames), 150)
        self.assertLess(encoded, 40)


class ChangedRows(unittest.TestCase):
    def test_finds_strips(self):
        a = np.zeros((100, 64, 4), np.uint8)
        b = a.copy()
        self.assertEqual(changed_rows(a, b), [])
        b[30, 5, 1] = 1
        b[99, 63, 3] = 1
        self.assertEqual(changed_rows(a, b), [1, 6])
        a, b = (x[16:32].view(np.uint32)[..., 0] for x in (a, b))
        self.assertEqual(changed_columns(a, b), [0])


if __name__ == "__main__":
    unittest.main()
