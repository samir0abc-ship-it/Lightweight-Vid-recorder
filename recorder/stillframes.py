"""Frames written by hand instead of encoded: "same again", and small changes.

H.264 has a macroblock type, P_Skip, that copies the previous picture. A frame
made only of those is a few bytes long and always the same, so there is no
reason to wake an encoder for it. StillFrames writes such frames between an
encoder's own ones, and renumbers the encoder's later frames to match.

A small change, like a typed letter or the mouse pointer, can go into such a
frame too: the few macroblocks it touches are stored as plain pixels (I_PCM). The
encoder knows nothing of those, so its next frame must then be a key frame.

This holds only for an encoder that hands each frame back at once and predicts
from the newest picture. encoder.py checks that on the real encoder, by decoding
a short clip, before it relies on this module.
"""

import re

_START = re.compile(b"\x00\x00\x01")


class Unsupported(Exception):
    pass


class BitReader:
    def __init__(self, data):
        self.value = int.from_bytes(data, "big")
        self.size = len(data) * 8
        self.pos = 0

    def u(self, n):
        self.pos += n
        if self.pos > self.size:
            raise Unsupported("header ends early")
        return self.value >> (self.size - self.pos) & ((1 << n) - 1)

    def ue(self):
        zeros = 0
        while not self.u(1):
            zeros += 1
        return (1 << zeros) - 1 + self.u(zeros)

    def se(self):
        k = self.ue()
        return (k + 1) // 2 if k & 1 else -(k // 2)


class BitWriter:
    def __init__(self):
        self.bits = []

    def u(self, value, n):
        self.bits += [value >> i & 1 for i in range(n - 1, -1, -1)]

    def ue(self, value):
        n = (value + 1).bit_length()
        self.u(value + 1, 2 * n - 1)

    def data(self):
        bits = self.bits + [0] * (-len(self.bits) % 8)
        return bytes(int("".join(map(str, bits[i:i + 8])), 2)
                     for i in range(0, len(bits), 8))


def split(data):
    """The NAL units of an Annex B byte string, without their start codes."""
    marks = [m.start() for m in _START.finditer(data)]
    for at, following in zip(marks, marks[1:] + [len(data)]):
        nal = data[at + 3:following]
        # The zero before a four-byte start code belongs to that start code.
        yield nal.rstrip(b"\x00") if following < len(data) else nal


def unescape(data):
    return data.replace(b"\x00\x00\x03", b"\x00\x00")


_DANGER = re.compile(rb"\x00\x00(?=[\x00-\x03])")


def escape(data):
    """Keep start codes from appearing inside a NAL unit."""
    if not _DANGER.search(data):
        return data
    # Each match ends before the byte that needs a 3 in front of it, and the next
    # search starts at that byte, which is just how the zeros are counted.
    return _DANGER.sub(b"\x00\x00\x03", data)


# -- the one CABAC run we need ------------------------------------------------------

_LPS = [
    (128, 176, 208, 240), (128, 167, 197, 227), (128, 158, 187, 216), (123, 150, 178, 205),
    (116, 142, 169, 195), (111, 135, 160, 185), (105, 128, 152, 175), (100, 122, 144, 166),
    (95, 116, 137, 158), (90, 110, 130, 150), (85, 104, 123, 142), (81, 99, 117, 135),
    (77, 94, 111, 128), (73, 89, 105, 122), (69, 85, 100, 116), (66, 80, 95, 110),
    (62, 76, 90, 104), (59, 72, 86, 99), (56, 69, 81, 94), (53, 65, 77, 89),
    (51, 62, 73, 85), (48, 59, 69, 80), (46, 56, 66, 76), (43, 53, 63, 72),
    (41, 50, 59, 69), (39, 48, 56, 65), (37, 45, 54, 62), (35, 43, 51, 59),
    (33, 41, 48, 56), (32, 39, 46, 53), (30, 37, 43, 50), (29, 35, 41, 48),
    (27, 33, 39, 45), (26, 31, 37, 43), (24, 30, 35, 41), (23, 28, 33, 39),
    (22, 27, 32, 37), (21, 26, 30, 35), (20, 24, 29, 33), (19, 23, 27, 31),
    (18, 22, 26, 30), (17, 21, 25, 28), (16, 20, 23, 27), (15, 19, 22, 25),
    (14, 18, 21, 24), (14, 17, 20, 23), (13, 16, 19, 22), (12, 15, 18, 21),
    (12, 14, 17, 20), (11, 14, 16, 19), (11, 13, 15, 18), (10, 12, 15, 17),
    (10, 12, 14, 16), (9, 11, 13, 15), (9, 11, 12, 14), (8, 10, 12, 14),
    (8, 9, 11, 13), (7, 9, 11, 12), (7, 9, 10, 12), (7, 8, 10, 11),
    (6, 8, 9, 11), (6, 7, 9, 10), (6, 7, 8, 9), (2, 2, 2, 2)]


def _cabac_skips(count, qp):
    """count times mb_skip_flag = 1 and end_of_slice (1 on the last), as bits."""
    pre = min(max((23 * min(max(qp, 0), 51) >> 4) + 33, 1), 126)    # context 11
    mps, state = (0, 63 - pre) if pre <= 63 else (1, pre - 64)
    low, span, waiting, first, out = 0, 510, 0, True, []

    def put(bit):
        nonlocal waiting, first
        if first:
            first = False
        else:
            out.append(bit)
        out.extend([1 - bit] * waiting)
        waiting = 0

    def settle():
        nonlocal low, span, waiting
        while span < 256:
            if low < 256:
                put(0)
            elif low >= 512:
                low -= 512
                put(1)
            else:
                low -= 256
                waiting += 1
            span <<= 1
            low <<= 1

    for i in range(count):
        lps = _LPS[state][span >> 6 & 3]
        span -= lps
        if mps == 1:
            state = min(state + 1, 62)
        else:
            low += span
            span = lps
            if state == 0:
                mps = 1
            else:
                state = _NEXT_LPS[state]
        settle()
        span -= 2
        if i == count - 1:
            low += span
            span = 2
            settle()
            put(low >> 9 & 1)
            out.extend([low >> 8 & 1, 1])   # the last 1 is the stop bit
        else:
            settle()
    return out


_NEXT_LPS = [0, 0, 1, 2, 2, 4, 4, 5, 6, 7, 8, 9, 9, 11, 11, 12, 13, 13, 15, 15, 16, 16,
             18, 18, 19, 19, 21, 21, 22, 22, 23, 24, 24, 25, 26, 26, 27, 27, 28, 29, 29,
             30, 30, 30, 31, 32, 32, 33, 33, 33, 34, 34, 35, 35, 35, 36, 36, 36, 37, 37,
             37, 38, 38, 63]


# -- the stream ---------------------------------------------------------------------

class StillFrames:
    def __init__(self, headers):
        """headers: the encoder's SPS and PPS as Annex B."""
        sps = pps = None
        for nal in split(headers):
            kind = nal[0] & 31
            if kind == 7:
                sps = nal
            elif kind == 8:
                pps = nal
        if not sps or not pps:
            raise Unsupported("no SPS or PPS")
        self._read_sps(BitReader(unescape(sps[1:])))
        self._read_pps(BitReader(unescape(pps[1:]) + bytes(4)))
        self.added = 0          # frames put in since the last key frame
        self.frame_num = None   # of the newest frame, as written
        self.poc = 0
        self.poc_step = 2
        self.ref_idc = 1
        self._tail = None

    def _read_sps(self, r):
        profile = r.u(8)
        r.u(16)
        r.ue()
        if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128):
            if r.ue() != 1:
                raise Unsupported("not 4:2:0")
            r.ue(), r.ue(), r.u(1)
            if r.u(1):
                raise Unsupported("scaling matrix")
        self.num_bits = r.ue() + 4
        self.poc_type = r.ue()
        if self.poc_type == 0:
            self.poc_bits = r.ue() + 4
        elif self.poc_type != 2:
            raise Unsupported("picture order type 1")
        r.ue()          # number of reference frames
        r.u(1)
        width, height = r.ue() + 1, r.ue() + 1
        if not r.u(1):
            raise Unsupported("interlaced")
        self.blocks = width * height

    def _read_pps(self, r):
        self.pps_id = r.ue()
        r.ue()
        self.cabac = r.u(1)
        self.poc_extra = r.u(1)
        if r.ue():
            raise Unsupported("slice groups")
        r.ue(), r.ue()
        self.weighted = r.u(1)
        r.u(2)
        self.qp = 26 + r.se()
        r.se(), r.se()
        self.deblock = r.u(1)
        r.u(1)
        self.redundant = r.u(1)

    def encoded(self, data):
        """Take in one frame from the encoder; returns it, renumbered if needed."""
        nals, changed, key = [], False, False
        for nal in split(data):
            kind = nal[0] & 31
            if kind in (1, 5):
                key = kind == 5
                if key:
                    self.added = 0
                if not nal[0] >> 5:
                    raise Unsupported("a frame nobody refers to")
                self.ref_idc = nal[0] >> 5
                new = self._renumber(nal, key)
                changed |= new is not nal
                nal = new
            nals.append(nal)
        if self.frame_num is None:
            raise Unsupported("no picture in the packet")
        if not changed:
            return data
        return b"".join(b"\x00\x00\x00\x01" + n for n in nals)

    def _renumber(self, nal, key):
        head = unescape(nal[1:40])      # the fields are within the first bytes
        r = BitReader(head)
        r.ue(), r.ue(), r.ue()
        num_at = r.pos
        num = r.u(self.num_bits)
        if key:
            r.ue()
        poc_at = r.pos
        poc = r.u(self.poc_bits) if self.poc_type == 0 else 0
        if not self.added:
            self.frame_num, self.poc = num, poc
            return nal
        num = (num + self.added) % (1 << self.num_bits)
        value = self._patch(r, num_at, self.num_bits, num)
        if self.poc_type == 0:
            poc = (poc + self.added * self.poc_step) % (1 << self.poc_bits)
            r.value = value
            value = self._patch(r, poc_at, self.poc_bits, poc)
        self.frame_num, self.poc = num, poc
        # Everything after the header's bytes stays as it is, escapes included.
        whole = unescape(nal[1:]) if len(nal) < 64 else None
        fresh = value.to_bytes(len(head), "big")
        if whole is not None:
            return nal[:1] + escape(fresh + whole[len(head):])
        used = (r.pos + 7) // 8 + 1
        # Find where byte `used` sits in the escaped data.
        at, zeros, plain = 1, 0, 0
        while plain < used or zeros:
            b = nal[at]
            if zeros >= 2 and b == 3:
                zeros = 0
            else:
                zeros = zeros + 1 if b == 0 else 0
                plain += 1
            at += 1
            if plain >= len(head):
                return nal[:1] + escape(fresh + unescape(nal[1:])[len(head):])
        return nal[:1] + escape(fresh[:plain]) + nal[at:]

    @staticmethod
    def _patch(r, at, bits, new):
        shift = r.size - at - bits
        return r.value & ~(((1 << bits) - 1) << shift) | new << shift

    def _header(self):
        """The start of a P frame that refers to the newest picture."""
        self.added += 1
        self.frame_num = (self.frame_num + 1) % (1 << self.num_bits)
        self.poc += self.poc_step
        w = BitWriter()
        w.ue(0)                     # first macroblock
        w.ue(5)                     # P, and so is the whole picture
        w.ue(self.pps_id)
        w.u(self.frame_num, self.num_bits)
        if self.poc_type == 0:
            self.poc %= 1 << self.poc_bits
            w.u(self.poc, self.poc_bits)
            if self.poc_extra:
                w.ue(0)
        if self.redundant:
            w.ue(0)
        w.u(1, 1)                   # one reference picture: the newest
        w.ue(0)
        w.u(0, 1)
        if self.weighted:
            w.ue(0), w.ue(0), w.u(0, 2)
        w.u(0, 1)                   # plain sliding-window marking
        if self.cabac:
            w.ue(0)
        w.ue(0)                     # same quantiser
        if self.deblock:
            w.ue(1)                 # no smoothing across block edges
        return w

    def _nal(self, payload):
        return b"\x00\x00\x00\x01" + bytes([self.ref_idc << 5 | 1]) + escape(payload)

    def still(self):
        """One more frame that repeats the newest picture."""
        w = self._header()
        if self._tail is None:
            self._tail = self._all_skipped()
        if self.cabac:
            w.bits += [1] * (-len(w.bits) % 8)
        w.bits += self._tail
        return self._nal(w.data())

    @property
    def can_patch(self):
        return not self.cabac and bool(self.deblock)

    def patched(self, blocks):
        """A frame that repeats the newest picture except for some macroblocks.

        blocks: (number, 384 bytes of Y, Cb and Cr) in rising order.
        """
        w, out, following = self._header(), [], 0
        for number, pixels in blocks:
            w.ue(number - following)            # macroblocks skipped before it
            w.ue(30)                            # I_PCM, in a P frame
            out += w.data(), pixels             # data() pads up to a whole byte
            w.bits = []
            following = number + 1
        if following < self.blocks:
            w.ue(self.blocks - following)
        w.u(1, 1)
        out.append(w.data())
        return self._nal(b"".join(out))

    def _all_skipped(self):
        if self.cabac:
            return _cabac_skips(self.blocks, self.qp)
        w = BitWriter()
        w.ue(self.blocks)
        w.u(1, 1)
        return w.bits
