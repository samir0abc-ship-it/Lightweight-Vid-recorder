"""Halka Recorder: a very light screen recorder for slow Windows laptops."""

import os

# numpy would otherwise start one maths thread per core, each with its own
# memory. The recorder does no matrix maths, so one is enough.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

APP_NAME = "Halka Recorder"
VERSION = "1.0.0"
