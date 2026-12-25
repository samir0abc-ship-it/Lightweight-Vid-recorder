"""Small ctypes helpers for the Windows calls the recorder needs."""

import ctypes
import os
from ctypes import wintypes as w
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
winmm = ctypes.WinDLL("winmm")
shell32 = ctypes.WinDLL("shell32")


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("flags", w.DWORD),
                ("hCursor", w.HANDLE), ("ptScreenPos", w.POINT)]


class ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", w.BOOL), ("xHotspot", w.DWORD), ("yHotspot", w.DWORD),
                ("hbmMask", w.HBITMAP), ("hbmColor", w.HBITMAP)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", w.LONG), ("bmWidth", w.LONG), ("bmHeight", w.LONG),
                ("bmWidthBytes", w.LONG), ("bmPlanes", w.WORD),
                ("bmBitsPixel", w.WORD), ("bmBits", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG),
                ("biPlanes", w.WORD), ("biBitCount", w.WORD),
                ("biCompression", w.DWORD), ("biSizeImage", w.DWORD),
                ("biXPelsPerMeter", w.LONG), ("biYPelsPerMeter", w.LONG),
                ("biClrUsed", w.DWORD), ("biClrImportant", w.DWORD)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT),
                ("dwFlags", w.DWORD), ("szDevice", w.WCHAR * 32)]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("PageFaultCount", w.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t)]


class POWER_THROTTLING(ctypes.Structure):
    _fields_ = [("Version", w.ULONG), ("ControlMask", w.ULONG), ("StateMask", w.ULONG)]


MONITORENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC,
                                     ctypes.POINTER(w.RECT), w.LPARAM)


def _sig(fn, res, *args):
    fn.restype, fn.argtypes = res, args


_sig(user32.GetCursorInfo, w.BOOL, ctypes.POINTER(CURSORINFO))
_sig(user32.GetIconInfo, w.BOOL, w.HANDLE, ctypes.POINTER(ICONINFO))
_sig(user32.DrawIconEx, w.BOOL, w.HDC, ctypes.c_int, ctypes.c_int, w.HANDLE,
     ctypes.c_int, ctypes.c_int, w.UINT, w.HBRUSH, w.UINT)
_sig(user32.CopyImage, w.HANDLE, w.HANDLE, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT)
_sig(user32.LoadCursorW, w.HANDLE, w.HINSTANCE, ctypes.c_void_p)
_sig(user32.DestroyCursor, w.BOOL, w.HANDLE)
_sig(user32.GetDC, w.HDC, w.HWND)
_sig(user32.ReleaseDC, ctypes.c_int, w.HWND, w.HDC)
_sig(user32.EnumDisplayMonitors, w.BOOL, w.HDC, ctypes.POINTER(w.RECT),
     MONITORENUMPROC, w.LPARAM)
_sig(user32.GetMonitorInfoW, w.BOOL, w.HMONITOR, ctypes.POINTER(MONITORINFOEXW))
_sig(user32.RegisterHotKey, w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
_sig(user32.UnregisterHotKey, w.BOOL, w.HWND, ctypes.c_int)
_sig(user32.GetMessageW, ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_sig(user32.PostThreadMessageW, w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
_sig(user32.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.HANDLE,
     w.HANDLE, ctypes.c_void_p)
_sig(user32.GetAncestor, w.HWND, w.HWND, w.UINT)
_sig(gdi32.CreateCompatibleDC, w.HDC, w.HDC)
_sig(gdi32.DeleteDC, w.BOOL, w.HDC)
_sig(gdi32.SelectObject, w.HGDIOBJ, w.HDC, w.HGDIOBJ)
_sig(gdi32.DeleteObject, w.BOOL, w.HGDIOBJ)
_sig(gdi32.GetObjectW, ctypes.c_int, w.HANDLE, ctypes.c_int, ctypes.c_void_p)
_sig(gdi32.CreateDIBSection, w.HBITMAP, w.HDC, ctypes.c_void_p, w.UINT,
     ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD)
_sig(gdi32.BitBlt, w.BOOL, w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     ctypes.c_int, w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD)
_sig(gdi32.GdiFlush, w.BOOL)
_sig(kernel32.GetCurrentProcess, w.HANDLE)
_sig(kernel32.GetCurrentThread, w.HANDLE)
_sig(kernel32.GetCurrentThreadId, w.DWORD)
_sig(kernel32.SetPriorityClass, w.BOOL, w.HANDLE, w.DWORD)
_sig(kernel32.SetThreadPriority, w.BOOL, w.HANDLE, ctypes.c_int)
_sig(kernel32.SetThreadExecutionState, w.DWORD, w.DWORD)
_sig(kernel32.GetProcessTimes, w.BOOL, w.HANDLE, *[ctypes.POINTER(w.FILETIME)] * 4)
_sig(kernel32.CreateMutexW, w.HANDLE, ctypes.c_void_p, w.BOOL, w.LPCWSTR)


def set_dpi_aware():
    """Must run before any window is made, so that pixels mean real pixels."""
    try:
        fn = user32.SetProcessDpiAwarenessContext
        _sig(fn, w.BOOL, ctypes.c_void_p)
        if fn(ctypes.c_void_p(-4)):
            return
    except AttributeError:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        user32.SetProcessDPIAware()


@dataclass(frozen=True)
class Monitor:
    device: str
    left: int
    top: int
    right: int
    bottom: int
    primary: bool
    dpi: int

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top


def list_monitors():
    found = []

    def each(hmon, _dc, _rect, _param):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            dx, dy = w.UINT(96), w.UINT(96)
            try:
                ctypes.windll.shcore.GetDpiForMonitor(
                    w.HMONITOR(hmon), 0, ctypes.byref(dx), ctypes.byref(dy))
            except (AttributeError, OSError):
                pass
            found.append(Monitor(info.szDevice, r.left, r.top, r.right, r.bottom,
                                 bool(info.dwFlags & 1), dx.value or 96))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(each), 0)
    found.sort(key=lambda m: (not m.primary, m.left, m.top))
    return found


def make_dib(hdc, width, height):
    """A top-down 32-bit bitmap whose pixels Python can read directly."""
    head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), width, -height, 1, 32)
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
    if not hbmp:
        raise OSError("CreateDIBSection failed")
    return hbmp, bits


# ---- speed, sleep and priority -------------------------------------------------

ABOVE_NORMAL_CLASS, NORMAL_CLASS = 0x8000, 0x20


def boost_process(on, software_encoder=False):
    """Stop Windows from slowing the recorder down while it records.

    Windows 11 puts a covered or minimised app into its efficiency mode, which
    makes a recording jerky. With a software encoder the class stays normal, so
    the person's own apps stay smooth too.
    """
    me = kernel32.GetCurrentProcess()
    high = on and not software_encoder
    kernel32.SetPriorityClass(me, ABOVE_NORMAL_CLASS if high else NORMAL_CLASS)
    try:
        # 0x1 = execution speed, 0x4 = ignore timer resolution; state 0 = both off
        state = POWER_THROTTLING(1, 0x5 if on else 0, 0)
        kernel32.SetProcessInformation(w.HANDLE(me), 4, ctypes.byref(state),
                                       ctypes.sizeof(state))
    except AttributeError:
        pass
    # ES_CONTINUOUS, plus system and display required while recording
    kernel32.SetThreadExecutionState(0x80000000 | (0x3 if on else 0))
    (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)


def raise_thread_priority():
    kernel32.SetThreadPriority(kernel32.GetCurrentThread(), 1)


def cpu_seconds():
    a, b, k, u = (w.FILETIME() for _ in range(4))
    kernel32.GetProcessTimes(kernel32.GetCurrentProcess(), *map(ctypes.byref, (a, b, k, u)))
    return sum((t.dwHighDateTime << 32 | t.dwLowDateTime) for t in (k, u)) / 1e7


def memory_mb():
    c = PROCESS_MEMORY_COUNTERS()
    c.cb = ctypes.sizeof(c)
    fn = kernel32.K32GetProcessMemoryInfo
    _sig(fn, w.BOOL, w.HANDLE, ctypes.c_void_p, w.DWORD)
    fn(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 1048576


# ---- shell ---------------------------------------------------------------------

def videos_dir():
    buf = ctypes.create_unicode_buffer(260)
    if shell32.SHGetFolderPathW(None, 14, None, 0, buf) == 0 and buf.value:
        return buf.value
    return os.path.join(os.path.expanduser("~"), "Videos")


def hide_from_capture(hwnd):
    """Keep the recorder's own window out of the video (Windows 10 2004+)."""
    build = 0
    try:
        import sys
        build = sys.getwindowsversion().build
    except AttributeError:
        pass
    if build < 19041:
        return False
    fn = user32.SetWindowDisplayAffinity
    _sig(fn, w.BOOL, w.HWND, w.DWORD)
    return bool(fn(user32.GetAncestor(hwnd, 2), 0x11))


def message_window():
    """An invisible window that only receives messages."""
    return user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0,
                                  w.HWND(-3), None, None, None)


def first_instance(name):
    handle = kernel32.CreateMutexW(None, False, name)
    already = ctypes.get_last_error() == 183
    return (None if already else handle)
