"""Approved broker websites and the polite, safe fetcher used to read them.

Only domains listed here are ever downloaded from. Each URL must also pass the
site's robots.txt, read two ways:

1. RFC 9309 rules via Protego (what the standard says), and
2. the same rules compared case-insensitively. A site that writes
   ``Disallow: /MailContent/`` clearly means ``/mailcontent/`` too, so we
   treat such a URL as off limits even though the standard would allow it.

A robots.txt that answers 401/403 means "do not crawl". Login walls, paywalls
and blocks are recorded and skipped, never worked around.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from dotenv import dotenv_values
from protego import Protego

from ..report_content import _is_public_url

log = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; ArihantDesk/0.1; research reader for personal use)"
ROBOTS_AGENT = "ArihantDesk"
ROBOTS_TTL = 6 * 3600
HOST_DELAY_SECONDS = 1.5
MAX_REDIRECTS = 3

#: Brokers on the user's list (app/brokers.py) with an Indian website whose
#: public research we may read. `domain` matches the host and its subdomains.
#: Morgan Stanley, JPMorgan, Goldman Sachs and Jefferies publish to their own
#: clients only, so their calls come from news coverage.
BROKERS: list[dict] = [
    {"key": "hdfcsec", "name": "HDFC Securities", "domain": "hdfcsec.com"},
    {"key": "icicisec", "name": "ICICI Securities", "domain": "icicidirect.com"},
    {"key": "motilal", "name": "Motilal Oswal", "domain": "motilaloswal.com"},
    {"key": "kotak", "name": "Kotak Securities", "domain": "kotaksecurities.com"},
    {"key": "axis", "name": "Axis Securities", "domain": "axisdirect.in"},
]

# Brokers' own public research pages, read as a second discovery route (no
# search credits). Each lists report PDFs; `pdf` picks research files and
# leaves out regulatory documents. Checked by hand: robots.txt allows them and
# the links are in the page itself (pages that load lists by script are left out).
LISTINGS: list[dict] = [
    {"broker": "axis", "url": "https://simplehai.axisdirect.in/research/reports/fundamental",
     "pdf": r"/insights/reports/downloadReport/file/"},
]

_robots: dict[str, tuple[float, object]] = {}
_robots_lock = threading.Lock()
_last_hit: dict[str, float] = {}
_hit_lock = threading.Lock()


def broker_for_url(url: str) -> dict | None:
    host = (urlsplit(url).hostname or "").lower()
    for broker in BROKERS:
        if host == broker["domain"] or host.endswith("." + broker["domain"]):
            return broker
    return None


def firecrawl_key() -> str:
    """Firecrawl key from the environment, .env.local or backend/.env (never logged)."""
    if os.getenv("FIRECRAWL_API_KEY"):
        return os.environ["FIRECRAWL_API_KEY"].strip()
    root = Path(__file__).resolve().parents[3]
    for path in (root / ".env.local", root / "backend" / ".env"):
        if path.exists():
            value = (dotenv_values(path).get("FIRECRAWL_API_KEY") or "").strip()
            if value:
                return value
    return ""


def _robots_for(origin: str, client: httpx.Client):
    """(standard, strict) Protego parsers, "deny", or None when there is no file."""
    now = time.time()
    with _robots_lock:
        hit = _robots.get(origin)
        if hit and now - hit[0] < ROBOTS_TTL:
            return hit[1]
    try:
        response = client.get(origin + "/robots.txt", follow_redirects=True)
        if response.status_code in (401, 403):
            parsed: object = "deny"
        elif response.status_code >= 400:
            parsed = None
        else:
            parsed = (Protego.parse(response.text), Protego.parse(_lower_rules(response.text)))
    except httpx.HTTPError as exc:
        log.info("robots.txt unreadable for %s: %s", origin, type(exc).__name__)
        parsed = "deny"  # cannot confirm permission: do not fetch
    with _robots_lock:
        _robots[origin] = (now, parsed)
    return parsed


def _lower_rules(text: str) -> str:
    return re.sub(
        r"(?im)^(\s*(?:dis)?allow\s*:\s*)(\S*)", lambda m: m.group(1) + m.group(2).lower(), text,
    )


def robots_allows(url: str, client: httpx.Client) -> tuple[bool, str]:
    parts = urlsplit(url)
    rules = _robots_for(f"{parts.scheme}://{parts.netloc}", client)
    if rules == "deny":
        return False, "robots.txt refused or unreadable"
    if rules is None:
        return True, ""
    standard, strict = rules
    if not standard.can_fetch(url, ROBOTS_AGENT):
        return False, "blocked by robots.txt"
    if not strict.can_fetch(url.lower(), ROBOTS_AGENT):
        return False, "blocked by robots.txt (case-insensitive reading)"
    return True, ""


def _pace(host: str) -> None:
    """At most one request per host every HOST_DELAY_SECONDS."""
    with _hit_lock:
        wait = _last_hit.get(host, 0) + HOST_DELAY_SECONDS - time.time()
        _last_hit[host] = max(time.time(), _last_hit.get(host, 0) + HOST_DELAY_SECONDS)
    if wait > 0:
        time.sleep(wait)


class FetchRefused(Exception):
    """The URL may not or cannot be fetched (robots, private host, size, type)."""


def fetch_public(url: str, max_bytes: int, *, brokers_only: bool, accept: str) -> tuple[bytes, str, str]:
    """GET a public URL politely. Returns (bytes, final_url, content_type).

    Redirects are followed by hand so every hop is re-checked: public
    address, robots.txt, and (for broker research) an approved domain.
    """
    with httpx.Client(
        timeout=httpx.Timeout(30.0, connect=10.0),
        headers={"User-Agent": USER_AGENT, "Accept": accept},
        follow_redirects=False,
    ) as client:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            if brokers_only and not broker_for_url(current):
                raise FetchRefused("not an approved broker domain")
            if not _is_public_url(current):
                raise FetchRefused("host is not a public address")
            allowed, reason = robots_allows(current, client)
            if not allowed:
                raise FetchRefused(reason)
            _pace(urlsplit(current).hostname or "")
            with client.stream("GET", current) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location", "")
                    if not location:
                        raise FetchRefused("redirect without a location")
                    current = urljoin(current, location)
                    continue
                if response.status_code in (401, 402, 403):
                    raise FetchRefused(f"access denied ({response.status_code}); login, paywall or block")
                if response.status_code >= 400:
                    raise FetchRefused(f"HTTP {response.status_code}")
                declared = int(response.headers.get("content-length") or 0)
                if declared > max_bytes:
                    raise FetchRefused(f"too large ({declared // 1_000_000} MB)")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        raise FetchRefused("too large")
                    chunks.append(chunk)
                return b"".join(chunks), current, response.headers.get("content-type", "")
        raise FetchRefused("too many redirects")


def fetch_pdf(url: str, max_bytes: int) -> tuple[bytes, str]:
    """Download a public PDF from an approved broker. Returns (bytes, final_url)."""
    data, final_url, _ = fetch_public(
        url, max_bytes, brokers_only=True, accept="application/pdf,*/*;q=0.5",
    )
    if not data.startswith(b"%PDF"):
        raise FetchRefused("not a PDF (probably a web page or login screen)")
    return data, final_url
