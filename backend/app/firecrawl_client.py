"""One rate-limited Firecrawl search client for the whole backend.

The Firecrawl plan allows about 20 requests a minute. The Reports agent and
article fetching share that budget, so every search goes through here: at most
MAX_PER_MINUTE calls in any 60 seconds, and a 429 answer waits as told, once.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque

import httpx

from .logging_setup import logged
from .research.sources import firecrawl_key

log = logging.getLogger(__name__)

SEARCH_URL = "https://api.firecrawl.dev/v2/search"
MAX_PER_MINUTE = 18  # the plan allows about 20; parallel searches stay under it
MAX_WAIT_SECONDS = 30

_calls: deque[float] = deque()
_lock = threading.Lock()


def available() -> bool:
    return bool(firecrawl_key())


def _wait_for_slot() -> None:
    while True:
        with _lock:
            now = time.time()
            while _calls and now - _calls[0] >= 60:
                _calls.popleft()
            if len(_calls) < MAX_PER_MINUTE:
                _calls.append(now)
                return
            wait = 60 - (now - _calls[0]) + 0.2
        time.sleep(min(wait, MAX_WAIT_SECONDS))


@logged()
def search(query: str, limit: int = 5, tbs: str | None = None) -> list[dict] | None:
    """Web results [{url, title, description, ...}] or None when the call failed."""
    key = firecrawl_key()
    if not key:
        return None
    body: dict = {"query": query[:300], "limit": limit}
    if tbs:
        body["tbs"] = tbs
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for attempt in range(2):
        _wait_for_slot()
        try:
            response = httpx.post(SEARCH_URL, json=body, headers=headers, timeout=60)
        except httpx.HTTPError as exc:
            log.warning("Firecrawl search failed: %s", type(exc).__name__)
            return None
        if response.status_code == 429 and attempt == 0:
            match = re.search(r"retry after (\d+)s", response.text)
            time.sleep(min(int(match.group(1)) + 1 if match else 15, MAX_WAIT_SECONDS))
            continue
        if response.status_code != 200:
            log.warning("Firecrawl search HTTP %s", response.status_code)
            return None
        try:
            return response.json().get("data", {}).get("web", []) or []
        except ValueError:
            return None
    return None
