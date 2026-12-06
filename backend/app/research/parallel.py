"""Run independent network or AI steps a few at a time, and report progress.

The research run is mostly waiting: for a search to answer, a PDF to download,
the AI to read a report. Doing three of those at once cuts the wait by about
the same factor. Each worker must use its own database session (a SQLAlchemy
session is not thread-safe), so callers pass a function that opens one.
"""

from __future__ import annotations

import contextvars
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Sequence, TypeVar

log = logging.getLogger(__name__)

WORKERS = 3  # how many run at once

T = TypeVar("T")
R = TypeVar("R")

_lock = threading.Lock()
_state: dict = {"stage": "", "done": 0, "total": 0, "since": 0.0}


def set_stage(stage: str, total: int = 0) -> None:
    with _lock:
        _state.update(stage=stage, done=0, total=total, since=time.time())


def tick() -> None:
    with _lock:
        _state["done"] += 1


def clear() -> None:
    with _lock:
        _state.update(stage="", done=0, total=0, since=0.0)


def snapshot() -> dict:
    with _lock:
        return {"stage": _state["stage"], "done": _state["done"], "total": _state["total"]}


def map_parallel(
    stage: str, items: Sequence[T], fn: Callable[[T], R], workers: int = WORKERS,
) -> list[tuple[bool, R | Exception]]:
    """Apply ``fn`` to every item, ``workers`` at a time; results keep the input order.

    Each result is ``(True, value)`` or ``(False, exception)``: one failing item
    never stops the others.
    """
    set_stage(stage, len(items))
    results: list[tuple[bool, R | Exception]] = [(False, RuntimeError("not run"))] * len(items)
    if not items:
        return results
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(items)))) as pool:
        futures = {
            pool.submit(contextvars.copy_context().run, fn, item): index
            for index, item in enumerate(items)
        }
        for future in as_completed(futures):
            index = futures[future]
            try:
                results[index] = (True, future.result())
            except Exception as exc:  # noqa: BLE001 - reported to the caller per item
                results[index] = (False, exc)
            tick()
    failed = sum(1 for ok, _ in results if not ok)
    log.info("%s: %d item(s), %d at a time, %.1fs%s", stage, len(items), workers,
             time.perf_counter() - started, f", {failed} failed" if failed else "")
    return results
