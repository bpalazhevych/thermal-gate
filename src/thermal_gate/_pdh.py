"""A small, typed wrapper over the Windows Performance Data Helper (PDH). No admin rights needed.

An unreadable counter is None, never 0: "the sensor failed" and "the machine is idle" must not look the same.
"""
from __future__ import annotations

import ctypes
import sys
import time

AVAILABLE = sys.platform == "win32"

FMT_DOUBLE = 0x00000200
FMT_NOCAP100 = 0x00008000  # per-process CPU is per core, so it may exceed 100
MORE_DATA = 0x800007D2
VALID = (0, 1)  # PDH_CSTATUS_VALID_DATA, PDH_CSTATUS_NEW_DATA

_dll = None


class _Value(ctypes.Structure):  # PDH_FMT_COUNTERVALUE
    _fields_ = [("status", ctypes.c_uint32), ("double", ctypes.c_double)]


class _Item(ctypes.Structure):  # PDH_FMT_COUNTERVALUE_ITEM_W
    _fields_ = [("name", ctypes.c_wchar_p), ("value", _Value)]


def _load():
    global _dll
    if _dll is None:
        d = ctypes.WinDLL("pdh")  # a private handle: these argtypes never affect other users of windll.pdh
        u32, handle, ptr = ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER
        d.PdhOpenQueryW.argtypes = [ctypes.c_wchar_p, ctypes.c_size_t, ptr(handle)]
        d.PdhAddEnglishCounterW.argtypes = [handle, ctypes.c_wchar_p, ctypes.c_size_t, ptr(handle)]
        d.PdhCollectQueryData.argtypes = [handle]
        d.PdhGetFormattedCounterArrayW.argtypes = [handle, u32, ptr(u32), ptr(u32), ctypes.c_void_p]
        d.PdhCloseQuery.argtypes = [handle]
        for f in (d.PdhOpenQueryW, d.PdhAddEnglishCounterW, d.PdhCollectQueryData, d.PdhGetFormattedCounterArrayW,
                  d.PdhCloseQuery):
            f.restype = u32
        _dll = d
    return _dll


def _array(d, counter, tries=3):
    """-> [(instance name, value)] of the valid items, or None when nothing could be read."""
    for _ in range(tries):
        size, count = ctypes.c_uint32(0), ctypes.c_uint32(0)
        fmt = FMT_DOUBLE | FMT_NOCAP100
        st = d.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if st != MORE_DATA or not size.value:
            return None
        buf = (ctypes.c_byte * (size.value + 4096))()  # headroom: instances can appear between the two calls
        size = ctypes.c_uint32(len(buf))
        st = d.PdhGetFormattedCounterArrayW(counter, fmt, ctypes.byref(size), ctypes.byref(count), buf)
        if st == MORE_DATA:
            continue
        if st:
            return None
        items = ctypes.cast(buf, ctypes.POINTER(_Item))
        out = [(items[i].name or "", items[i].value.double) for i in range(count.value)
               if items[i].value.status in VALID]
        return out or None
    return None


def read(paths, interval=None):
    """Reads several wildcard counters in one query -> one [(instance, value)] list or None per path.

    Rate counters need two samples: pass the seconds between them as `interval`.
    Each path fails on its own; one missing counter does not hide the others.
    """
    nothing = [None] * len(paths)
    if not AVAILABLE:
        return nothing
    try:
        d = _load()
        query = ctypes.c_void_p()
        if d.PdhOpenQueryW(None, 0, ctypes.byref(query)):
            return nothing
    except (OSError, AttributeError):
        return nothing
    try:
        counters = []
        for path in paths:
            c = ctypes.c_void_p()
            counters.append(None if d.PdhAddEnglishCounterW(query, path, 0, ctypes.byref(c)) else c)
        if not any(counters) or d.PdhCollectQueryData(query):
            return nothing
        if interval:
            time.sleep(interval)
            if d.PdhCollectQueryData(query):
                return nothing
        return [None if c is None else _array(d, c) for c in counters]
    finally:
        d.PdhCloseQuery(query)
