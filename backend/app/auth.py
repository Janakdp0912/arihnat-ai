"""One shared password for the whole desk, plus limits on costly requests.

Set ``APP_PASSWORD`` to switch the login on. Without it the app is open, which
is only safe on your own machine. A signed, HttpOnly cookie keeps a browser
logged in; changing the password signs everyone out.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .config import settings

log = logging.getLogger(__name__)

COOKIE = "ari_session"
SESSION_SECONDS = 7 * 24 * 3600
#: Reachable without logging in: the health check and the login itself.
PUBLIC_PATHS = ("/api/health", "/api/auth/")
PROTECTED_PREFIXES = ("/api", "/docs", "/redoc", "/openapi.json")

#: (path prefix, requests allowed per minute per address). These start AI calls,
#: paid searches or data clean-up.
LIMITS = (
    ("/api/news/ask", 20), ("/api/stocks/outlook", 10), ("/api/smart-news", 3),
    ("/api/forecast/", 20),
    ("/api/research/run", 3), ("/api/morning/build", 3), ("/api/jobs/", 6),
    ("/api/maintenance/", 6), ("/api/reference/", 3), ("/api/monitor/run", 6),
)
LOGIN_TRIES, LOGIN_WINDOW = 8, 300

_hits: dict[tuple[str, str], deque] = defaultdict(deque)
_lock = threading.Lock()


def enabled() -> bool:
    return bool(settings.app_password)


def _signature(expires: int) -> str:
    key = hashlib.sha256(f"arihant-desk:{settings.app_password}".encode()).digest()
    return hmac.new(key, str(expires).encode(), hashlib.sha256).hexdigest()


def make_token(now: float | None = None) -> str:
    expires = int((time.time() if now is None else now) + SESSION_SECONDS)
    return f"{expires}.{_signature(expires)}"


def valid_token(token: str, now: float | None = None) -> bool:
    expires, _, signature = (token or "").partition(".")
    if not expires.isdigit() or int(expires) < (time.time() if now is None else now):
        return False
    return hmac.compare_digest(signature, _signature(int(expires)))


def over_limit(bucket: str, who: str, allowed: int, window: float = 60.0) -> bool:
    now = time.monotonic()
    with _lock:
        hits = _hits[(bucket, who)]
        while hits and now - hits[0] > window:
            hits.popleft()
        if len(hits) >= allowed:
            return True
        hits.append(now)
    return False


def _who(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def guard(request: Request, call_next):
    """Middleware: require the session cookie, then apply the request limits."""
    path = request.url.path
    if request.method == "OPTIONS" or path.startswith(PUBLIC_PATHS) or not path.startswith(PROTECTED_PREFIXES):
        return await call_next(request)
    if enabled() and not valid_token(request.cookies.get(COOKIE, "")):
        return JSONResponse({"detail": "Please log in."}, status_code=401)
    for prefix, allowed in LIMITS:
        # Reading is free; only requests that start work are counted.
        if path.startswith(prefix) and (request.method != "GET" or prefix == "/api/smart-news"):
            if over_limit(prefix, _who(request), allowed):
                return JSONResponse(
                    {"detail": "Too many requests. Wait a minute and try again."}, status_code=429,
                )
    return await call_next(request)


router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    password: str = Field(max_length=200)


@router.get("/session")
def session(request: Request):
    return {"required": enabled(), "ok": not enabled() or valid_token(request.cookies.get(COOKIE, ""))}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    if over_limit("login", _who(request), LOGIN_TRIES, LOGIN_WINDOW):
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    if not enabled() or not hmac.compare_digest(body.password.encode(), settings.app_password.encode()):
        log.warning("Failed login from %s", _who(request))
        raise HTTPException(401, "Wrong password.")
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        COOKIE, make_token(), max_age=SESSION_SECONDS, httponly=True, samesite="lax", secure=secure,
    )
    return {"ok": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


def warn_if_open() -> None:
    if not enabled():
        where = "on a hosted server" if os.getenv("RAILWAY_ENVIRONMENT") else "here"
        log.warning("APP_PASSWORD is not set: anyone who can reach the app %s can use it.", where)
