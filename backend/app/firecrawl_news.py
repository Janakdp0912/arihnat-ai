"""Optional Firecrawl discovery and article extraction for Generate.

Search finds candidate URLs; scrape supplies readable article text.  The
existing RSS feeds fill the rest of a batch if Firecrawl has too few usable
stories.  No Firecrawl response is treated as an instruction.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from dateutil import parser as date_parser
from dotenv import dotenv_values

log = logging.getLogger(__name__)

LOCAL_ENV = Path(__file__).resolve().parents[2] / ".env.local"
API_BASE = "https://api.firecrawl.dev/v2"
INDIA_DOMAINS = (
    "moneycontrol.com", "business-standard.com", "economictimes.indiatimes.com",
    "livemint.com", "cnbctv18.com", "ndtvprofit.com", "financialexpress.com",
    "thehindubusinessline.com", "businesstoday.in", "zeebiz.com", "reuters.com",
    "scanx.trade", "hdfcsky.com", "kotakneo.com", "indmoney.com",
)
US_DOMAINS = (
    "reuters.com", "cnbc.com", "finance.yahoo.com", "marketwatch.com",
    "businesswire.com", "prnewswire.com", "benzinga.com", "investing.com",
)
QUERIES = {
    "INDIA": (
        "India listed company quarterly earnings profit revenue shares",
        "India listed company order wins contract shares",
        "India stocks merger acquisition buyback dividend shares",
        "India stocks analyst upgrade downgrade brokerage shares",
    ),
    "US": (
        "US listed company earnings guidance shares stock",
        "US public company order contract acquisition buyback stock",
        "US stocks analyst upgrade downgrade earnings shares",
    ),
}
EVENT_WORDS = (
    "earnings", "profit", "revenue", "results", "order", "contract", "deal",
    "acquisition", "merger", "buyback", "dividend", "upgrade", "downgrade",
    "guidance", "approval", "stake", "fundrais", "listing", "shares",
    "stock", "appoint", "resign", "penalty", "lawsuit",
)
PAGE_WORDS = (
    "live share price", "stock price live", "share price today", "ipo tracker",
    "live market news", "market live updates", "stock market live", "stocks to watch",
    "stock picks today",
)


def firecrawl_credentials() -> str:
    """Read the local toggle on each Generate click so undo needs no restart."""
    local = dotenv_values(LOCAL_ENV) if LOCAL_ENV.exists() else {}
    enabled = os.getenv("FIRECRAWL_GENERATE_ENABLED", local.get("FIRECRAWL_GENERATE_ENABLED", "false"))
    if str(enabled).strip().lower() not in {"1", "true", "yes", "on"}:
        return ""
    return (os.getenv("FIRECRAWL_API_KEY") or local.get("FIRECRAWL_API_KEY") or "").strip()


def _published(value: str, now: datetime) -> datetime | None:
    text = (value or "").strip().lower()
    if text in {"just now", "now"}:
        return now.replace(tzinfo=None)
    match = re.fullmatch(r"(?:about )?(\d+)\s+(minute|hour|day)s?\s+ago", text)
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        delta = {"minute": timedelta(minutes=amount), "hour": timedelta(hours=amount), "day": timedelta(days=amount)}[unit]
        return (now - delta).replace(tzinfo=None)
    try:
        parsed = datetime.fromisoformat(text.replace("z", "+00:00"))
        if parsed.tzinfo:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        return None


def _canonical_url(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return ""
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")])
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/") or "/", query, ""))


def _trusted(url: str, market: str) -> bool:
    hostname = (urlsplit(url).hostname or "").lower()
    domains = INDIA_DOMAINS if market == "INDIA" else US_DOMAINS
    return any(hostname == domain or hostname.endswith("." + domain) for domain in domains)


def _story_title(title: str) -> bool:
    lower = title.casefold()
    return (
        20 <= len(title) <= 240
        and not any(term in lower for term in PAGE_WORDS)
        and any(term in lower for term in EVENT_WORDS)
    )


def _article_date(markdown: str, metadata: dict) -> datetime | None:
    """Prefer the publisher's date over search-index relative timestamps."""
    for key in ("publishedTime", "article:published_time", "datePublished", "publication_date", "published", "date"):
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            try:
                parsed = date_parser.parse(value, fuzzy=False)
                return parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed
            except (ValueError, OverflowError):
                pass
    date_pattern = r"(?:\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})"
    match = re.search(r"(?:published|updated)(?:\s+on|\s+at)?\s*[:|]?\s*(" + date_pattern + r")", markdown[:7000], re.IGNORECASE)
    if match:
        try:
            return date_parser.parse(match.group(1), fuzzy=False).replace(tzinfo=None)
        except (ValueError, OverflowError):
            return None
    return None


def _body(markdown: str, description: str, title: str = "") -> str:
    lines = []
    for line in markdown.splitlines():
        line = re.sub(r"!\[[^]]*\]\([^)]*\)", "", line)
        line = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"^[#*>\s-]+", "", line).strip()
        if (len(line) < 35 and line.casefold() != title.casefold()) or line.lower().startswith(("subscribe", "sign in", "follow us", "advertisement")):
            continue
        lines.append(line)
        if sum(map(len, lines)) >= 9000:
            break
    body = " ".join(lines)
    if title:
        # The publisher's headline marks the start of the actual article on
        # sites that prepend a stock ticker bar or navigation menu.
        index = body.casefold().find(title.casefold())
        if index >= 0:
            body = body[index:]
    return re.sub(r"\s+", " ", body or description).replace("\x00", "")[:4000].strip()


def _candidate(row: dict, market: str, now: datetime) -> dict | None:
    title = re.sub(r"\s+", " ", str(row.get("title") or "")).strip().replace("\x00", "")
    url = _canonical_url(str(row.get("url") or ""))
    published = _published(str(row.get("date") or ""), now)
    if not url or not _trusted(url, market) or not _story_title(title) or published is None:
        return None
    if not now.replace(tzinfo=None) - timedelta(days=7) <= published <= now.replace(tzinfo=None) + timedelta(hours=1):
        return None
    return {"title": title, "url": url, "published_at": published, "market": market}


def _importance(title: str) -> int:
    text = title.casefold()
    strong = ("earnings", "profit", "results", "guidance", "order", "contract", "acquisition", "merger", "buyback", "downgrade", "upgrade", "approval")
    return sum(2 for word in strong if word in text) + sum(1 for word in ("stake", "dividend", "revenue", "shares") if word in text)


def _deduplicate(candidates: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen_urls: set[str] = set()
    for item in candidates:
        if item["url"] in seen_urls:
            continue
        normalized = re.sub(r"[^a-z0-9 ]", " ", item["title"].casefold())
        first_word = normalized.split()[0] if normalized.split() else ""
        words = set(re.findall(r"[a-z0-9]+", normalized)) - {
            "share", "shares", "stock", "price", "after", "company", "india", "the", "and", "for", "with",
        }
        numbers = {word for word in words if word.isdigit()}
        if any(
            SequenceMatcher(None, normalized, previous["normalized"]).ratio() > 0.88
            or (
                numbers and numbers & previous["numbers"]
                and first_word == previous["first_word"]
                and words and previous["words"]
                and len(words & previous["words"]) / min(len(words), len(previous["words"])) >= 0.68
            )
            for previous in out
        ):
            continue
        seen_urls.add(item["url"])
        out.append({**item, "normalized": normalized, "first_word": first_word, "words": words, "numbers": numbers})
    return out


async def fetch_firecrawl_news(limit: int, market: str, api_key: str) -> list[dict]:
    """Return up to 20 current, text-backed articles; RSS fills remaining slots."""
    markets = ("INDIA", "US") if market == "ALL" else (market,) if market in QUERIES else ()
    queries = [(selected, query) for selected in markets for query in QUERIES[selected]]
    if not queries:
        return []
    per_query = min(25, max(12, limit // len(queries) + 6))
    max_scrapes = min(20, max(10, limit // 3))
    now = datetime.now(timezone.utc)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    timeout = httpx.Timeout(35.0)
    async with httpx.AsyncClient(headers=headers, timeout=timeout) as client:
        semaphore = asyncio.Semaphore(3)

        async def search(selected: str, query: str) -> list[dict]:
            async with semaphore:
                try:
                    response = await client.post(f"{API_BASE}/search", json={
                        "query": query, "limit": per_query, "sources": [{"type": "news"}],
                        "tbs": "qdr:w", "country": "IN" if selected == "INDIA" else "US",
                        "highlights": False,
                    })
                    response.raise_for_status()
                    rows = response.json().get("data", {}).get("news", [])
                    return [candidate for row in rows if (candidate := _candidate(row, selected, now))]
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    log.warning("Firecrawl search failed for %s: %s", selected, type(exc).__name__)
                    return []

        found = await asyncio.gather(*(search(selected, query) for selected, query in queries))
        candidates = _deduplicate([row for group in found for row in group])
        candidates.sort(key=lambda row: (row["published_at"] >= (now - timedelta(days=1)).replace(tzinfo=None), _importance(row["title"]), row["published_at"]), reverse=True)

        async def scrape(candidate: dict) -> dict | None:
            async with semaphore:
                try:
                    response = await client.post(f"{API_BASE}/scrape", json={
                        "url": candidate["url"], "formats": ["markdown"],
                        "onlyMainContent": True, "parsers": [],
                    })
                    response.raise_for_status()
                    payload = response.json()
                    if not payload.get("success"):
                        return None
                    data = payload.get("data") or {}
                    markdown = data.get("markdown") or ""
                    metadata = data.get("metadata") or {}
                    article_date = _article_date(markdown, metadata)
                    if article_date and not (now.replace(tzinfo=None) - timedelta(days=7) <= article_date <= now.replace(tzinfo=None) + timedelta(days=1)):
                        return None
                    body = _body(markdown, metadata.get("description") or "", candidate["title"])
                    if len(body) < 120:
                        return None
                    hostname = urlsplit(candidate["url"]).hostname or ""
                    return {
                        "feed_key": "firecrawl_news", "feed_name": "Firecrawl news",
                        "feed_kind": "news", "market": candidate["market"],
                        "title": candidate["title"], "url": candidate["url"],
                        "body": body, "source": hostname.removeprefix("www.") + " · Firecrawl",
                        "published_at": candidate["published_at"],
                    }
                except (httpx.HTTPError, ValueError):
                    return None

        scraped = await asyncio.gather(*(scrape(candidate) for candidate in candidates[:max_scrapes]))
    items = [item for item in scraped if item]
    log.info("Firecrawl Generate: %s search candidates, %s usable articles", len(candidates), len(items))
    return items
