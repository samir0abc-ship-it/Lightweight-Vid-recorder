"""Sound placement, checked with made-up devices. Run: python -m unittest"""

import unittest

import numpy as np

from recorder.audio import BLOCK, RATE, Mixer, Track


def play(track, mixer, seconds, chunk=0.025, card=1.0, late=lambda t: 0.0,
         sound=lambda t: True, rate=RATE, tone=1000.0):
    """Feed a device that runs `card` times as fast as the PC clock."""
    track.set_format(rate, 2)
    n = int(rate * chunk)
    out, sent, now = [], 0, 0.0
    while now < seconds:
        now = (sent + n) / (rate * card)
        t = (np.arange(n) + sent) / rate
        if sound(now):
            x = np.repeat((0.5 * np.sin(2 * np.pi * tone * t))[:, None], 2, 1)
            track.raw.append((now + late(now), x.astype(np.float32).tobytes()))
        sent += n
        block = mixer.read(now)
        if block:
            out.append(block)
    block = mixer.read(seconds, final=True)
    if block:
        out.append(block)
    at = BLOCK
    for start, x in out:
        assert start == at and x.shape[1] % BLOCK == 0
        at += x.shape[1]
    return np.concatenate([x for _, x in out], axis=1)


class Placement(unittest.TestCase):
    def test_steady(self):
        track = Track()
        out = play(track, Mixer([track]), 5)
        self.assertAlmostEqual(out.shape[1] / RATE, 5, delta=0.05)
        self.assertLess(np.abs(np.diff(out[0, :-RATE // 10])).max(), 0.08)

    def test_silence_keeps_time(self):
        """Nothing arrives for two seconds; later sound must not move up."""
        track = Track()
        out = play(track, Mixer([track]), 6, sound=lambda t: not 2 < t <= 4)
        loud = np.abs(out[0]) > 0.05
        self.assertFalse(loud[int(2.05 * RATE):int(3.93 * RATE)].any())
        self.assertTrue(loud[int(4.0 * RATE):int(4.1 * RATE)].any())
        self.assertTrue(loud[int(1.8 * RATE):int(1.95 * RATE)].any())

    def test_fast_and_slow_sound_cards(self):
        for card in (0.9995, 1.0005):
            track = Track()
            play(track, Mixer([track]), 120, card=card)
            off = track.end / RATE - 120
            self.assertLess(abs(off), 0.04, card)

    def test_short_hiccup_is_not_a_hole(self):
        """Chunks that come 100 ms late are played on, without a click."""
        track = Track()
        out = play(track, Mixer([track]), 6,
                   late=lambda t: max(0.0, 0.1 - (t - 3)) if 3 <= t < 3.1 else 0.0)
        self.assertLess(np.abs(np.diff(out[0, :-RATE // 10])).max(), 0.1)

    def test_reopened_device_starts_on_time(self):
        """Headphones pulled out: 120 ms are lost, the rest stays in step."""
        track = Track()
        track.set_format(RATE, 2)
        track.place(RATE, np.ones((2, RATE), np.float32))
        track.set_format(44100, 2)
        track.place(int(1.32 * RATE), np.ones((2, RATE // 5), np.float32))
        self.assertAlmostEqual(track.end / RATE, 1.32, delta=0.001)

    def test_other_rate(self):
        track = Track()
        out = play(track, Mixer([track]), 4, rate=44100)
        spectrum = np.abs(np.fft.rfft(out[0, RATE:2 * RATE]))
        self.assertAlmostEqual(int(spectrum.argmax()), 1000, delta=2)
        self.assertAlmostEqual(track.end / RATE, 4, delta=0.05)

    def test_mono_and_surround(self):
        for channels in (1, 6):
            track = Track()
            track.set_format(RATE, channels)
            data = np.full((480, channels), 0.25, np.float32).tobytes()
            self.assertEqual(track._to_stereo(data).shape, (2, 480))

    def test_two_devices_mix_and_clip(self):
        a, b = Track(), Track()
        mixer = Mixer([a, b])
        for t in (a, b):
            t.place(RATE, np.full((2, RATE), 0.8, np.float32))
        _, out = mixer.read(1.0, final=True)
        self.assertEqual(out.max(), 1.0)


if __name__ == "__main__":
    unittest.main()
