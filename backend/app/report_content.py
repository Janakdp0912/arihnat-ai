"""Best-effort reader for public brokerage report links.

Brokerage notes usually point at a publisher page. This module fetches that page
once, extracts the readable article text, and caches it for an hour so opening
the same report twice does not hit the network twice.

It is deliberately defensive:

- only http/https URLs;
- hosts that resolve to private, loopback, link-local or reserved addresses are
  refused (basic SSRF guard);
- the response body is capped before parsing;
- every failure returns a readable error instead of raising.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
import time
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 StockNewsAI/0.1"
)

MAX_BYTES = 1_500_000
MAX_CHARS = 7000
SUCCESS_TTL = 3600
ERROR_TTL = 300

_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_locks: dict[str, asyncio.Lock] = {}

# Google News RSS links point at a JavaScript roundup page, not the publisher's
# article, so there is no server-side text to extract. Say so instead of
# returning Google's boilerplate as if it were the report.
AGGREGATOR_HOSTS = ("news.google.com", "news.googleusercontent.com")
BOILERPLATE_MARKERS = (
    "comprehensive, up-to-date news coverage",
    "aggregated from sources all over the world",
    "google news",
)


def _lock_for(url: str) -> asyncio.Lock:
    lock = _locks.get(url)
    if lock is None:
        lock = asyncio.Lock()
        _locks[url] = lock
    return lock


def _is_public_url(url: str) -> bool:
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https"):
        return False
    host = parsed.hostname
    if not host or host.lower() in ("localhost", "localhost.localdomain"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        raw = info[4][0]
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            return False
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
    return True


def _extract_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(
        ["script", "style", "nav", "header", "footer", "aside", "noscript", "iframe", "form"]
    ):
        tag.decompose()

    root = soup.find("article") or soup.find("main") or soup.body or soup
    blocks = []
    for node in root.find_all(["h1", "h2", "h3", "p", "li"]):
        text = node.get_text(" ", strip=True)
        if len(text) < 25:
            continue
        if text in blocks:
            continue
        blocks.append(text)

    text = "\n\n".join(blocks)
    if len(text) < 200:
        description = soup.find("meta", attrs={"name": "description"})
        og = soup.find("meta", attrs={"property": "og:description"})
        fallback = ""
        if description and description.get("content"):
            fallback = str(description["content"]).strip()
        elif og and og.get("content"):
            fallback = str(og["content"]).strip()
        if fallback:
            text = fallback

    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()[:MAX_CHARS]
    lowered = text.casefold()
    if len(text) < 200 or any(marker in lowered for marker in BOILERPLATE_MARKERS[:2]):
        return ""
    return text


def _is_aggregator(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == item or host.endswith("." + item) for item in AGGREGATOR_HOSTS)


def _cached(url: str) -> dict[str, Any] | None:
    entry = _cache.get(url)
    if not entry:
        return None
    created, payload = entry
    ttl = SUCCESS_TTL if not payload.get("error") else ERROR_TTL
    if time.monotonic() - created > ttl:
        _cache.pop(url, None)
        return None
    return payload


def _store(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    _cache[url] = (time.monotonic(), payload)
    if len(_cache) > 200:
        _cache.pop(next(iter(_cache)), None)
    return payload


async def fetch_report_text(url: str) -> dict[str, Any]:
    """Return ``{content, chars, truncated, fetched_at, error}`` for one URL."""
    url = (url or "").strip()
    if not url:
        return {"content": "", "chars": 0, "truncated": False,
                "fetched_at": datetime.utcnow().isoformat(timespec="seconds"),
                "error": "This report has no source URL."}

    cached = _cached(url)
    if cached:
        return cached

    if _is_aggregator(url):
        return _store(url, {
            "content": "", "chars": 0, "truncated": False,
            "fetched_at": datetime.utcnow().isoformat(timespec="seconds"),
            "error": (
                "This note links to a Google News roundup rather than the "
                "publisher page, so the full article cannot be extracted. "
                "The public summary and rating calls above are the reliable extract."
            ),
        })

    lock = _lock_for(url)
    async with lock:
        cached = _cached(url)
        if cached:
            return cached

        if not await asyncio.to_thread(_is_public_url, url):
            return _store(url, {
                "content": "", "chars": 0, "truncated": False,
                "fetched_at": datetime.utcnow().isoformat(timespec="seconds"),
                "error": "Source address is not a public web page.",
            })

        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": USER_AGENT,
                         "Accept": "text/html,application/xhtml+xml,*/*"},
                follow_redirects=True,
                timeout=15.0,
            ) as client:
                buffer = bytearray()
                truncated = False
                async with client.stream("GET", url) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_bytes():
                        buffer.extend(chunk)
                        if len(buffer) >= MAX_BYTES:
                            truncated = True
                            break
            html = buffer.decode("utf-8", errors="ignore")
            text = await asyncio.to_thread(_extract_text, html)
            if not text:
                raise ValueError("no readable article text found on the page")
            return _store(url, {
                "content": text,
                "chars": len(text),
                "truncated": truncated or len(text) >= MAX_CHARS,
                "fetched_at": datetime.utcnow().isoformat(timespec="seconds"),
                "error": "",
            })
        except Exception as exc:  # noqa: BLE001 - return a readable message
            return _store(url, {
                "content": "", "chars": 0, "truncated": False,
                "fetched_at": datetime.utcnow().isoformat(timespec="seconds"),
                "error": f"Could not read the source page: {str(exc)[:180]}",
            })
