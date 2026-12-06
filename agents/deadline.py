"""A small per-run time budget shared by the agent's tools.

Tools check :func:`expired` before doing network work. This keeps a stuck
source from consuming the whole report budget. The budget is thread-local, so
concurrent reports do not interfere.
"""

from __future__ import annotations

import threading
import time

_local = threading.local()


def set_budget(seconds: float) -> None:
    _local.deadline = time.monotonic() + max(0.0, seconds)


def clear() -> None:
    _local.deadline = None


def remaining() -> float | None:
    deadline = getattr(_local, "deadline", None)
    if deadline is None:
        return None
    return max(0.0, deadline - time.monotonic())


def expired() -> bool:
    left = remaining()
    return left is not None and left <= 0
