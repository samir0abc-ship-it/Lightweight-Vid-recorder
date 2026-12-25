"""Hand-written "nothing changed" frames, checked by decoding them."""

import unittest
from fractions import Fraction

import av
import numpy as np

from recorder.stillframes import BitReader, BitWriter, StillFrames, escape, unescape

W, H = 640, 368


def picture(i):
    rng = np.random.default_rng(i)
    a = np.full((H * 3 // 2, W), 128, np.uint8)
    a[:H] = 40
    a[20 + i * 5:60 + i * 5, 40:600] = rng.integers(16, 235, (40, 560))
    a[H + i:H + 40 + i, 100:300] = 90
    return a


def encode(options, stills, threads=1, frames=50):
    """The luma of every decoded frame, and which picture each one shows."""
    ctx = av.CodecContext.create("libx264", "w")
    ctx.width, ctx.height, ctx.pix_fmt = W, H, "nv12"
    ctx.time_base, ctx.framerate = Fraction(1, 30), Fraction(30)
    ctx.gop_size, ctx.max_b_frames, ctx.thread_count = 23, 0, threads
    ctx.options = {"preset": "ultrafast", "tune": "zerolatency", "qp": "24", **options}
    ctx.open()
    stream, shows, maker = b"", [], None
    for i in range(frames):
        frame = av.VideoFrame.from_ndarray(picture(i % 40), "nv12")
        frame.pts = i
        (packet,) = ctx.encode(frame)
        data = bytes(packet)
        maker = maker or StillFrames(data)
        stream += maker.encoded(data)
        shows.append(i)
        for _ in range(stills[i % len(stills)]):
            stream += maker.still()
            shows.append(i)
    decoder = av.CodecContext.create("h264", "r")
    out = [f for p in decoder.parse(stream) + decoder.parse(None) for f in decoder.decode(p)]
    out += decoder.decode(None)
    return [np.asarray(f.planes[0]).reshape(H, -1)[:, :W].copy() for f in out], shows, maker


class Stills(unittest.TestCase):
    def check(self, options, threads=1):
        plain, _, _ = encode(options, [0], threads)
        mixed, shows, maker = encode(options, [3, 0, 1, 17, 0, 0, 40], threads)
        self.assertEqual(len(mixed), len(shows))
        for got, i in zip(mixed, shows):
            self.assertTrue(np.array_equal(got, plain[i]), i)
        return maker

    def test_cavlc(self):
        maker = self.check({})
        self.assertFalse(maker.cabac)
        self.assertLess(len(maker.still()), 16)

    def test_slices(self):
        self.check({}, threads=3)

    def test_cabac(self):
        for qp in ("12", "24", "36"):
            self.assertTrue(self.check({"x264-params": "cabac=1", "qp": qp}).cabac)

    def test_weighted_prediction(self):
        self.check({"x264-params": "cabac=1:weightp=2:ref=1"})


class Bits(unittest.TestCase):
    def test_round_trip(self):
        w = BitWriter()
        for v in (0, 1, 7, 8159):
            w.ue(v)
        w.u(5, 3)
        r = BitReader(w.data())
        self.assertEqual([r.ue() for _ in range(4)] + [r.u(3)], [0, 1, 7, 8159, 5])

    def test_escaping(self):
        for raw in (b"\0\0\0\0\1", b"\0\0\3\0\0\2", b"abc", bytes(9)):
            safe = escape(raw)
            self.assertEqual(unescape(safe), raw)
            self.assertNotIn(b"\0\0\1", safe)


if __name__ == "__main__":
    unittest.main()
