"""Finds what differs between two pictures, without looking at every pixel twice."""

import ctypes
import sys

import numpy as np

memcmp = (ctypes.cdll.msvcrt if sys.platform == "win32" else ctypes.CDLL(None)).memcmp
memcmp.restype = ctypes.c_int
memcmp.argtypes = ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t
BLOCK = 16      # rows looked at together: one row of H.264 macroblocks


def changed_rows(a, b):
    """Block rows (numbered from the top) where two same-size images differ."""
    height, pitch = a.shape[0], a.strides[0]
    pa, pb, step = a.ctypes.data, b.ctypes.data, BLOCK * pitch
    return [n for n in range(-(-height // BLOCK))
            if memcmp(pa + n * step, pb + n * step,
                       min(BLOCK, height - n * BLOCK) * pitch)]


def changed_columns(a, b):
    """Block columns where two block rows of 32-bit pixels differ."""
    differ = (a != b).any(axis=0)
    differ = np.append(differ, np.zeros(-len(differ) % BLOCK, bool))
    return np.flatnonzero(differ.reshape(-1, BLOCK).any(axis=1)).tolist()
