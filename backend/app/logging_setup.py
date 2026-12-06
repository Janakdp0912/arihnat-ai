"""Central logging: one format, a console and a rotating file, and helpers to
see every call (who called what, how long it took, what came out).

Environment (optional):

* ``LOG_LEVEL``  DEBUG | INFO (default) | WARNING
* ``LOG_FILE``   path of the log file (default ``backend/logs/app.log``);
                 set to ``0`` to log to the console only

Watch it live with ``tail -f backend/logs/app.log``. Every line carries a
short id in ``[...]``: the request id for API calls, ``job:<name>`` for
scheduled jobs, so everything one request or job did can be grepped together.

What is never logged: prompts and chat messages, article text, API keys, and
anything personal. Calls are logged by name, size, status and timing only.
"""

from __future__ import annotations

import contextvars
import functools
import inspect
import logging
import logging.handlers
import os
import time
from contextlib import contextmanager
from pathlib import Path

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
_FORMAT = "%(asctime)s %(levelname)-7s [%(rid)s] %(name)s: %(message)s"
_configured = False

# Libraries that log URLs (which can carry keys) or flood the log at INFO.
_QUIET = (
    "httpx", "httpx2", "httpcore", "urllib3", "yfinance", "peewee", "asyncio", "multipart",
    "charset_normalizer", "anthropic", "openai", "google", "grpc", "langchain",
    "apscheduler", "uvicorn.access", "pdfminer", "pypdf", "watchfiles", "hpack",
)


class _RequestContext(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.rid = request_id.get()
        return True


def setup_logging() -> None:
    """Configure logging once (safe to call again)."""
    global _configured
    if _configured:
        return
    _configured = True
    level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    formatter = logging.Formatter(_FORMAT, datefmt="%Y-%m-%d %H:%M:%S")
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    target = os.getenv("LOG_FILE", str(_LOG_DIR / "app.log"))
    if target != "0":
        try:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.handlers.RotatingFileHandler(
                target, maxBytes=5_000_000, backupCount=3, encoding="utf-8",
            ))
        except OSError:
            pass  # read-only folder: console logging still works
    root = logging.getLogger()
    root.setLevel(level)
    for handler in handlers:
        handler.setFormatter(formatter)
        handler.addFilter(_RequestContext())
        root.addHandler(handler)
    for name in _QUIET:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))
    logging.getLogger("app").info(
        "Logging on: level=%s file=%s", logging.getLevelName(level), target if target != "0" else "off",
    )


# --------------------------------------------------------------------------- #
# Summaries (what a call took in and gave back, without leaking content)
# --------------------------------------------------------------------------- #
def _scalar(value) -> bool:
    return isinstance(value, (bool, int, float)) or (isinstance(value, str) and len(value) <= 40)


def summarise(value) -> str:
    """A short description of a return value: scalar fields of a dict, a list length."""
    if value is None:
        return "None"
    if isinstance(value, dict):
        parts = [f"{k}={v}" for k, v in value.items() if _scalar(v)][:12]
        return "{" + ", ".join(parts) + "}" if parts else f"dict({len(value)})"
    if isinstance(value, (list, tuple, set)):
        return f"{len(value)} items"
    if _scalar(value):
        return str(value)
    return type(value).__name__


def _args_summary(args, kwargs) -> str:
    parts = [repr(a)[:40] for a in args if _scalar(a)]
    parts += [f"{k}={v!r}"[:50] for k, v in kwargs.items() if _scalar(v)]
    return ", ".join(parts[:6])


def _is_idle(value) -> bool:
    """A job result that did no work (every number is zero)."""
    if isinstance(value, dict):
        numbers = [v for v in value.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        return bool(numbers) and not any(numbers)
    return False


def logged(name: str | None = None, *, quiet_when_idle: bool = False, show_args: bool = True):
    """Log a function's calls: start (DEBUG), then duration and result (INFO), or
    the exception (ERROR, re-raised). ``quiet_when_idle`` logs a run that did
    nothing at DEBUG, for jobs that wake up every few minutes.
    """

    def decorate(fn):
        label = name or f"{fn.__module__.rsplit('.', 1)[-1]}.{fn.__name__}"
        log = logging.getLogger(fn.__module__)

        def finish(started, result):
            took = time.perf_counter() - started
            level = logging.DEBUG if quiet_when_idle and _is_idle(result) else logging.INFO
            log.log(level, "✓ %s %.2fs → %s", label, took, summarise(result))

        def failed(started, exc):
            log.error("✗ %s failed after %.2fs: %s: %s", label, time.perf_counter() - started,
                      type(exc).__name__, str(exc)[:300], exc_info=True)

        if inspect.iscoroutinefunction(fn):
            @functools.wraps(fn)
            async def async_wrapper(*args, **kwargs):
                log.debug("→ %s(%s)", label, _args_summary(args, kwargs) if show_args else "…")
                started = time.perf_counter()
                try:
                    result = await fn(*args, **kwargs)
                except Exception as exc:
                    failed(started, exc)
                    raise
                finish(started, result)
                return result
            async_wrapper.__logged__ = True
            return async_wrapper

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            log.debug("→ %s(%s)", label, _args_summary(args, kwargs) if show_args else "…")
            started = time.perf_counter()
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                failed(started, exc)
                raise
            finish(started, result)
            return result
        wrapper.__logged__ = True
        return wrapper

    return decorate


def job(name: str, fn, *, quiet_when_idle: bool = False):
    """Wrap a scheduled job: its own request id (``job:<name>``) and start/end lines."""
    # A function already decorated with @logged logs itself; do not log it twice.
    inner = fn if getattr(fn, "__logged__", False) else logged(f"job {name}", quiet_when_idle=quiet_when_idle)(fn)
    log = logging.getLogger("app.scheduler")

    @functools.wraps(fn)
    def run(*args, **kwargs):
        token = request_id.set(f"job:{name}")
        try:
            log.debug("Job %s starting", name)
            return inner(*args, **kwargs)
        finally:
            request_id.reset(token)
    return run


@contextmanager
def timed(log: logging.Logger, what: str, level: int = logging.INFO):
    """``with timed(log, "download report 12"):`` logs how long a block took (or why it failed)."""
    started = time.perf_counter()
    try:
        yield
    except Exception as exc:
        log.warning("✗ %s failed after %.2fs: %s: %s", what, time.perf_counter() - started,
                    type(exc).__name__, str(exc)[:200])
        raise
    log.log(level, "✓ %s %.2fs", what, time.perf_counter() - started)
