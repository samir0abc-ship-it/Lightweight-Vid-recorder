"""Finds the lightest H.264 encoder this PC has, and writes the MP4."""

import logging
import os
import time
from dataclasses import dataclass, field
from fractions import Fraction

import av
import numpy as np
from av.video.reformatter import VideoReformatter

from .audio import RATE

log = logging.getLogger(__name__)

QUALITIES = ("small", "normal", "best")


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
    qsv = {"preset": "veryfast", "async_depth": "4"}
    icq = str((29, 25, 20)[q])
    yield Choice("h264_qsv", "Intel Quick Sync", True, {**qsv, "global_quality": icq})
    yield Choice("h264_qsv", "Intel Quick Sync", True, dict(qsv), rate)
    qp = (28, 24, 20)[q]
    yield Choice("h264_amf", "AMD VCE", True, {
        "usage": "transcoding", "quality": "speed", "rc": "cqp",
        "qp_i": str(qp - 2), "qp_p": str(qp)})
    yield Choice("h264_nvenc", "NVIDIA NVENC", True, {
        "preset": "p2", "rc": "vbr", "cq": str(qp + 1)})
    yield Choice("h264_mf", "Windows hardware encoder", True,
                 {"hw_encoding": "1", "rate_control": "u_vbr"}, rate)
    yield Choice("libx264", "CPU (x264 ultrafast)", False, {
        "preset": "ultrafast", "crf": str((28, 23, 19)[q])})


def _setup(ctx, choice, width, height, fps):
    ctx.width, ctx.height, ctx.pix_fmt = width, height, "nv12"
    ctx.time_base = Fraction(1, fps)
    ctx.framerate = Fraction(fps, 1)
    ctx.gop_size = fps * 2          # a key frame every 2 s: smooth to scrub
    ctx.max_b_frames = 0            # easier for editors to play
    ctx.color_range = 1
    ctx.colorspace = ctx.color_primaries = ctx.color_trc = 1    # BT.709
    if choice.bitrate:
        ctx.bit_rate = choice.bitrate
    if choice.codec == "libx264":
        ctx.thread_count = min(4, max(1, (os.cpu_count() or 2) - 1))


def _works(choice, width, height, fps):
    """Really encode a few frames: opening alone does not prove a driver works."""
    ctx = av.CodecContext.create(choice.codec, "w")
    _setup(ctx, choice, width, height, fps)
    ctx.options = dict(choice.options)
    size = 0
    for i in range(6):
        frame = av.VideoFrame(width, height, "nv12")
        for plane, value in zip(frame.planes, (40 + 20 * i, 128)):
            plane.update(bytes([value]) * plane.buffer_size)
        frame.pts, frame.time_base = i, ctx.time_base
        size += sum(p.size for p in ctx.encode(frame))
    size += sum(p.size for p in ctx.encode(None))
    if size == 0:
        raise RuntimeError("no output")


_failed = set()


def pick(width, height, fps, quality, force_cpu=False):
    for choice in choices(width, height, fps, quality):
        if force_cpu and choice.hardware:
            continue
        key = (choice.codec, bool(choice.bitrate))
        if key in _failed:
            continue
        t = time.perf_counter()
        try:
            _works(choice, width, height, fps)
        except Exception as exc:
            log.info("%s does not work here: %s", choice.codec, exc)
            if width >= 640 and height >= 360:
                _failed.add(key)
            continue
        log.info("using %s (checked in %.0f ms)", choice.label,
                 (time.perf_counter() - t) * 1000)
        return choice
    raise RuntimeError("Koi video encoder nahi chala")


class Writer:
    """One MP4 file. Used from a single thread."""

    def __init__(self, path, choice, in_size, out_size, fps, with_audio):
        self.out_w, self.out_h = out_size
        self.same_size = in_size == out_size
        self.convert = VideoReformatter()
        # Until it is closed the file is in pieces, so that a crash or power cut
        # loses only the last seconds. On close it becomes a normal MP4.
        self.box = av.open(path, "w", format="mp4",
                           options={"movflags": "hybrid_fragmented"})
        try:
            self.video = self.box.add_stream(choice.codec, rate=fps,
                                             options=dict(choice.options))
            ctx = self.video.codec_context
            _setup(ctx, choice, self.out_w, self.out_h, fps)
            self.video.time_base = ctx.time_base
            self.tick = ctx.time_base
            self.audio = None
            if with_audio:
                self.audio = self.box.add_stream("aac", rate=RATE, layout="stereo")
                self.audio.bit_rate = 160_000
            ctx.open()
        except Exception:
            self.box.close()
            raise

    def to_yuv(self, frame):
        return self.convert.reformat(
            frame, self.out_w, self.out_h, "nv12",
            interpolation="POINT" if self.same_size else "AREA",
            dst_colorspace="ITU709", dst_color_range=1, threads=1)

    def write_video(self, yuv, index):
        yuv.pts, yuv.time_base = index, self.tick
        for packet in self.video.encode(yuv):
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
