"""Thread-safe in-process TTL cache for lightweight settings & metadata."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

_LOCK = threading.Lock()
_STORE: dict[str, tuple[float, Any]] = {}


def ttl_get(key: str, default: Any = None) -> Any:
    now = time.monotonic()
    with _LOCK:
        entry = _STORE.get(key)
        if entry is None:
            return default
        expires_at, val = entry
        if now >= expires_at:
            _STORE.pop(key, None)
            return default
        return val


def ttl_set(key: str, value: Any, ttl_seconds: float) -> Any:
    expires_at = time.monotonic() + max(0.5, float(ttl_seconds))
    with _LOCK:
        _STORE[key] = (expires_at, value)
    return value


def ttl_get_or_set(key: str, ttl_seconds: float, loader: Callable[[], Any]) -> Any:
    now = time.monotonic()
    with _LOCK:
        entry = _STORE.get(key)
        if entry is not None and now < entry[0]:
            return entry[1]
    val = loader()
    return ttl_set(key, val, ttl_seconds)


def ttl_invalidate(*keys: str) -> None:
    with _LOCK:
        if not keys:
            _STORE.clear()
        else:
            for k in keys:
                _STORE.pop(k, None)
