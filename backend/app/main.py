from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from .logging_setup import request_id, setup_logging

setup_logging()

from .db import SessionLocal, init_db
from .monitor_api import router as monitor_router
from .research.api import router as research_router
from .routes import router
from .tracked_news_api import router as preferred_router
from . import angelone, auth
from .scheduler import start_scheduler, stop_scheduler

import logging
import os
import threading
import time
import uuid
import warnings

import yfinance  # noqa: F401 - imported first: it re-enables its own DeprecationWarnings

# yfinance 0.2.x calls pandas APIs that pandas 3.1 deprecates; the warnings are
# noise (nothing we can fix here) and drown the server log. A filter added after
# yfinance's own takes priority.
warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"^yfinance")
warnings.filterwarnings("ignore", category=FutureWarning, module=r"^yfinance")

log = logging.getLogger(__name__)


def _morning_catch_up() -> None:
    from .morning import ensure_today_morning

    db = SessionLocal()
    try:
        ensure_today_morning(db)
    except Exception:  # noqa: BLE001 - never break startup on the morning list
        log.exception("Morning list catch-up failed")
        db.rollback()
    finally:
        db.close()

init_db()

app = FastAPI(
    title="AI Stock News & Brokerage Signals",
    version="0.1.0",
    description="News-driven movement watchlist and daily brokerage rating-change board.",
)

_extra_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]

# Registered before CORS so that a refused request still carries CORS headers.
app.middleware("http")(auth.guard)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", *_extra_origins],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Polled constantly by the page; logged at DEBUG so they do not bury real work.
_QUIET_PATHS = (
    "/api/status", "/api/live-sessions", "/api/history/viewed", "/api/news/stocks/search",
    "/api/research/status", "/api/watchlist/quotes", "/api/monitor",
)
_access = logging.getLogger("app.access")


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """One line per API call: method, path, status, time; plus a request id on every
    log line the call produces."""
    rid = uuid.uuid4().hex[:6]
    token = request_id.set(rid)
    started = time.perf_counter()
    path = request.url.path
    query = request.url.query[:160]
    target = f"{path}?{query}" if query else path
    try:
        response = await call_next(request)
        took = (time.perf_counter() - started) * 1000
        level = (
            logging.ERROR if response.status_code >= 500
            else logging.WARNING if response.status_code >= 400 or took > 15000
            else logging.DEBUG if path.startswith(_QUIET_PATHS) or not path.startswith("/api")
            else logging.INFO
        )
        _access.log(level, "%s %s → %d %.0fms", request.method, target, response.status_code, took)
        return response
    except Exception:
        _access.exception("%s %s → 500 (unhandled) %.0fms", request.method, target,
                          (time.perf_counter() - started) * 1000)
        raise
    finally:
        request_id.reset(token)


app.include_router(auth.router)
app.include_router(preferred_router, prefix="/api")  # before /news/{id}-style routes
app.include_router(router)
app.include_router(research_router, prefix="/api")
app.include_router(monitor_router, prefix="/api")


@app.on_event("startup")
def on_startup():
    from .pipeline import purge_rule_based_labels, seed_reference_data

    db = SessionLocal()
    try:
        seed_reference_data(db)
        # Labels from the retired keyword rules are dropped; the AI relabels
        # those stories on its next background passes.
        purged = purge_rule_based_labels(db)
        if any(purged.values()):
            log.info("Removed rule-based labels for AI relabelling: %s", purged)
    finally:
        db.close()
    # Catch up if the app opens after 07:30 IST and today's list is missing.
    # The list is AI-built, so it runs in the background instead of delaying startup.
    threading.Thread(target=_morning_catch_up, name="morning-catch-up", daemon=True).start()
    # Catch up if the backend was off at local midnight in either market.
    try:
        from .retention import run_retention

        result = run_retention()
        if result.get("totals", {}).get("news"):
            log.info("Retention catch-up removed %s news items", result["totals"]["news"])
    except Exception as exc:  # noqa: BLE001 - never block startup on cleanup
        log.warning("Retention catch-up failed: %s", exc)
    # Daily brokerage research: catch up in the background if the last
    # successful run is older than about a day (e.g. the laptop was off).
    from .research.runner import catch_up as research_catch_up
    from .nse_master import refresh_nse_master
    from .models import Ticker
    from sqlalchemy import func, select

    db = SessionLocal()
    try:
        has_master = db.scalar(select(func.count()).select_from(Ticker).where(Ticker.origin == "nse_master"))
    finally:
        db.close()
    if not has_master:
        threading.Thread(target=refresh_nse_master, name="nse-equity-list", daemon=True).start()

    threading.Thread(target=research_catch_up, name="research-catch-up", daemon=True).start()
    auth.warn_if_open()
    start_scheduler()
    angelone.warm_up()  # load the symbol list before the first quote is asked for


@app.on_event("shutdown")
def on_shutdown():
    stop_scheduler()


_DIST = Path(os.getenv("FRONTEND_DIST") or Path(__file__).resolve().parents[2] / "frontend" / "dist")

if (_DIST / "index.html").is_file():
    # Production: one service serves the built page and the API.
    app.mount("/assets", StaticFiles(directory=_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(("api/", "docs", "openapi.json")):
            raise HTTPException(status_code=404)
        target = (_DIST / path).resolve()
        if path and _DIST.resolve() in target.parents and target.is_file():
            return FileResponse(target)
        return FileResponse(_DIST / "index.html")
else:
    @app.get("/", include_in_schema=False)
    def root():
        return {
            "name": "AI Stock News & Brokerage Signals",
            "docs": "/docs",
            "api": "/api",
        }
