"""A short-lived cache for built news feeds.

Every open tab (and every range switch) asks for the same feed, and building it
reads thousands of rows and makes a card for each. Results are kept for a few
seconds and thrown away at once whenever something that changes a card happens:
new stories stored, AI labels written, a story opened, old news deleted.
"""

from __future__ import annotations

import functools
import json
import logging
import threading
import time

log = logging.getLogger(__name__)

TTL_SECONDS = 15
MAX_ENTRIES = 64

_lock = threading.Lock()
_version = 0
_store: dict[str, tuple[float, int, list]] = {}
_stats = {"hit": 0, "miss": 0}
_build_locks = [threading.Lock() for _ in range(16)]


def building(key: str) -> threading.Lock:
    """Hold while building ``key``, so simultaneous requests build a feed once."""
    return _build_locks[hash(key) % len(_build_locks)]


def make_key(*parts) -> str:
    return json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False)


def get(key: str) -> list | None:
    with _lock:
        entry = _store.get(key)
        if entry and entry[1] == _version and time.monotonic() - entry[0] < TTL_SECONDS:
            _stats["hit"] += 1
            return list(entry[2])
        _stats["miss"] += 1
    return None


def put(key: str, items: list) -> None:
    with _lock:
        if len(_store) >= MAX_ENTRIES:
            _store.pop(min(_store, key=lambda k: _store[k][0]), None)
        _store[key] = (time.monotonic(), _version, list(items))


def bump(reason: str = "") -> None:
    """Forget every cached feed (something a card shows has changed)."""
    global _version
    with _lock:
        _version += 1
        _store.clear()
    if reason:
        log.debug("Feed cache cleared: %s", reason)


def invalidates(fn):
    """Decorator: clear the cache after ``fn`` returns (or fails part-way)."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        finally:
            bump(fn.__name__)

    return wrapper


def version() -> int:
    return _version


def stats() -> dict:
    with _lock:
        return {**_stats, "entries": len(_store)}
