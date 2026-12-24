"""
Process Memory Guard & Linux glibc Heap Trimmer for 512 MiB Render Containers.

Prevents OOM crashes by:
  1. Reading exact container RSS from `/proc/self/status` (microsecond cost).
  2. Running Python GC + `libc.malloc_trim(0)` after heavy audio/AI/image operations
     so freed buffers return immediately to the OS instead of sticking in glibc arenas.
  3. Providing a soft/hard RSS pressure valve checked periodically between requests
     and before launching expensive synthesis jobs.
"""
from __future__ import annotations

import ctypes
import gc
import threading
import time

_LOCK = threading.Lock()
_LAST_TRIM_AT = 0.0
_LAST_CHECK_AT = 0.0
_REQ_COUNTER = 0

try:
    _LIBC = ctypes.CDLL('libc.so.6')
    _MALLOC_TRIM = getattr(_LIBC, 'malloc_trim', None)
    if _MALLOC_TRIM is not None:
        _MALLOC_TRIM.argtypes = [ctypes.c_size_t]
        _MALLOC_TRIM.restype = ctypes.c_int
except Exception:
    _MALLOC_TRIM = None


def get_rss_mb() -> float:
    """Return current process Resident Set Size (VmRSS) in MiB on Linux, else 0.0."""
    try:
        with open('/proc/self/status', 'r', encoding='ascii') as fh:
            for line in fh:
                if line.startswith('VmRSS:'):
                    parts = line.split()
                    if len(parts) >= 2:
                        return round(int(parts[1]) / 1024.0, 1)
    except Exception:
        pass
    return 0.0


def trim_c_heap() -> None:
    """Ask glibc to return free heap pages back to the Linux kernel."""
    if _MALLOC_TRIM is not None:
        try:
            _MALLOC_TRIM(0)
        except Exception:
            pass


def reclaim_memory(aggressive: bool = False, min_interval: float = 1.0) -> float:
    """Run garbage collection + glibc malloc_trim(0). Returns RSS in MiB afterward."""
    global _LAST_TRIM_AT
    now = time.monotonic()
    with _LOCK:
        if not aggressive and (now - _LAST_TRIM_AT) < min_interval:
            return get_rss_mb()
        _LAST_TRIM_AT = now

    if aggressive:
        try:
            from app.utils.ttl_cache import ttl_invalidate_prefix, ttl_invalidate
            ttl_invalidate_prefix('jingle_pcm_')
            ttl_invalidate_prefix('cld_audio:')
            ttl_invalidate('home_html_v1')
        except Exception:
            pass

    try:
        gc.collect()
    except Exception:
        pass
    trim_c_heap()
    return get_rss_mb()


def maybe_guard_memory(soft_mb: float = 230.0, hard_mb: float = 310.0) -> None:
    """Lightweight per-request RSS watchdog: trims heap automatically before memory builds up."""
    global _REQ_COUNTER, _LAST_CHECK_AT
    _REQ_COUNTER += 1
    now = time.monotonic()
    if (_REQ_COUNTER % 20) != 0 and (now - _LAST_CHECK_AT) < 15.0:
        return
    _LAST_CHECK_AT = now

    rss = get_rss_mb()
    if rss <= 0.0:
        return
    if rss >= hard_mb:
        reclaim_memory(aggressive=True, min_interval=0.0)
    elif rss >= soft_mb:
        reclaim_memory(aggressive=False, min_interval=5.0)


def check_memory_headroom(max_rss_mb: float = 340.0) -> bool:
    """
    Ensure the process has safe RAM headroom before starting an expensive synthesis/AI task.
    If currently above `max_rss_mb`, aggressively reclaims first and re-checks.
    Returns True when safe to proceed, False if still critically close to the 512 MiB ceiling.
    """
    rss = get_rss_mb()
    if rss <= 0.0 or rss < max_rss_mb:
        return True
    rss_after = reclaim_memory(aggressive=True, min_interval=0.0)
    return rss_after < max_rss_mb
