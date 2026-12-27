from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_serializer


def _as_utc(value: datetime) -> datetime:
    """Treat stored naive datetimes as UTC and return an aware datetime."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class UTCModel(BaseModel):
    """Base model that makes every datetime explicit UTC on the wire.

    The database stores naive UTC values. Without this, JSON contains
    ``"2026-11-23T12:17:31"`` and the browser incorrectly treats it as local
    time, showing IST/ET times several hours behind reality.
    """

    @field_serializer("*", when_used="json", check_fields=False)
    def _serialize_datetimes_as_utc(self, value):
        if isinstance(value, datetime):
            return _as_utc(value).isoformat()
        return value


class ORMModel(UTCModel):
    model_config = ConfigDict(from_attributes=True)


class TickerOut(ORMModel):
    symbol: str
    exchange: str
    company_name: str
    market: str
    sector: Optional[str] = None


class EvidenceOut(ORMModel):
    id: int
    title: str
    url: str
    source_name: str
    published_at: Optional[datetime] = None
    event_type: Optional[str] = None
    signal_reasoning: Optional[str] = None
    is_demo: bool = False


class MoverOut(UTCModel):
    rank: int
    ticker: TickerOut
    direction: str
    confidence: str
    reasoning: str
    # One-line event signal for tables; `reasoning` is the full text.
    signal: str = ""
    score: float
    # AI-rated likely price impact: high | medium | low, or "" when not rated yet.
    impact: str = ""
    signal_count: int
    source_count: int
    source_kind: str
    run_at: datetime
    evidence: list[EvidenceOut] = []


class SourceOut(ORMModel):
    id: int
    name: str
    market: str
    access_mode: str
    enabled: bool
    website: str = ""
    priority: int = 3


class NewsTickerOut(UTCModel):
    symbol: str
    exchange: str
    company_name: str
    market: str
    event_type: str
    direction: str
    materiality: str
    confidence: str
    reasoning: str
    # AI-rated likely price impact: high | medium | low, or "" when not rated yet.
    impact: str = ""


class NewsOut(UTCModel):
    id: int
    title: str
    url: str
    source_name: str
    published_at: Optional[datetime] = None
    market: str
    brief: str
    is_demo: bool = False
    tickers: list[NewsTickerOut] = []


class NewsStoryOut(UTCModel):
    """The News tab article view: source, summary and the stocks it concerns."""

    news: NewsOut
    summary: str
    # 3-5 facts that make the story clear (empty when the AI is unavailable).
    key_points: list[str] = []
    summary_source: str  # ai | article | pending
    stocks: list[NewsTickerOut] = []
    ai_pending: bool = False
    # The publisher's own copy, when found. reading = being fetched now.
    article_url: str = ""
    article_status: str = ""  # "" | reading | ok | snippet | blocked | not_found | failed


class BrokerageReportOut(UTCModel):
    id: int
    broker: str
    market: str
    title: str
    url: str
    summary: str
    published_at: Optional[datetime] = None
    priority: int = 3
    website: str = ""


class FeedItemOut(UTCModel):
    """One row in the unified Today feed. Report ids are negative (-report.id)."""

    id: int
    kind: str = "news"  # news | report
    title: str
    url: str
    source_name: str
    published_at: Optional[datetime] = None
    market: str
    brief: str
    priority: int = 3
    website: str = ""
    is_demo: bool = False
    seen: bool = False
    tickers: list[NewsTickerOut] = []
    # AI-rated likely price impact: high | medium | low, or "" when not rated yet.
    impact: str = ""
    # True until the AI has read this story.
    ai_pending: bool = False


class ViewedNewsOut(FeedItemOut):
    """A news item the user opened, with the time it was last viewed."""

    viewed_at: datetime
    view_count: int = 1




class OutlookSourceOut(UTCModel):
    n: int
    id: int
    title: str
    source_name: str
    url: str
    published_at: Optional[datetime] = None
    sentiment: str = ""
    impact: str = ""
    cited: bool = False


class OutlookReasonOut(UTCModel):
    text: str
    sources: list[int] = []


class PriceLevelOut(UTCModel):
    key: str
    label: str
    price: float
    why: str = ""


class PriceViewOut(UTCModel):
    text: str = ""
    watch: list[PriceLevelOut] = []


class PricePointOut(UTCModel):
    date: str
    close: float
    volume: int = 0


class PriceHistoryOut(UTCModel):
    adjusted: bool = True  # False: the change over the period cannot be trusted
    available: bool
    symbol: str
    exchange: str
    currency: str = ""
    period: str
    period_label: str
    interval: str
    series: list[PricePointOut] = []
    first_close: Optional[float] = None
    last_close: Optional[float] = None
    change_pct: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    as_of: Optional[str] = None
    note: str = ""
    previous_close: Optional[float] = None
    source: str = ""
    live: bool = False


class OpeningRangeLatestOut(BaseModel):
    date: str
    window: str
    high: float
    low: float
    range: float
    middle: float
    day_high: float
    day_low: float
    last_price: float
    position: str
    partial: bool = False


class OpeningRangePastOut(BaseModel):
    sessions: int
    triggered: int
    target_first: int
    stop_first: int
    neither: int
    verdict: str


class OpeningRangeOut(BaseModel):
    available: bool
    symbol: str
    exchange: str
    currency: str = ""
    latest: Optional[OpeningRangeLatestOut] = None
    past: Optional[OpeningRangePastOut] = None
    rule: str = ""
    note: str = ""


class StockAnalysisIn(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=24)
    exchange: str = Field("", max_length=24)
    name: str = Field(..., min_length=2, max_length=120)
    market: str = Field("", max_length=10)
    #: What the user typed in search ("tata motors"); news often uses this
    #: shorter name rather than the full listing name.
    query: str = Field("", max_length=60)
    refresh: bool = False


class StockOutlookOut(UTCModel):
    """AI near-term direction call for the stock behind a story, with sources."""

    status: str  # ok | pending | no_news | no_stock | no_ai
    note: str = ""
    company: str = ""
    symbol: str = ""
    exchange: str = ""
    outlook: str = "unclear"  # likely_up | likely_down | unclear
    confidence: str = "low"
    summary: str = ""
    reasons: list[OutlookReasonOut] = []
    risk: str = ""
    sources: list[OutlookSourceOut] = []
    price_basis: str = ""
    fresh_stories: int = 0
    price_view: PriceViewOut = PriceViewOut()
    levels: list[PriceLevelOut] = []
    generated_at: Optional[datetime] = None
    model: str = ""
    cached: bool = False


class NewsSummaryOut(UTCModel):
    """A short, stock-focused summary returned by the per-card Summary action."""

    news_id: int
    headline: str
    market: str
    symbol: str = ""
    exchange: str = ""
    company_name: str = ""
    event_type: str = ""
    direction: str = ""
    summary: str
    key_points: list[str] = []
    # AI-rated likely price impact: high | medium | low, or "" when not rated yet.
    impact: str = ""
    source: str = "pending"


class HeadlineOut(UTCModel):
    id: int
    title: str
    source_name: str
    published_at: Optional[datetime] = None


class CallOut(UTCModel):
    id: int
    broker: str
    ticker_symbol: str
    new_rating: str
    action: str


class SummaryOut(UTCModel):
    news_today: int
    news_7d: int
    news_items: int
    new_buys: int
    downgrades: int
    top_headlines: list[HeadlineOut] = []
    top_calls: list[CallOut] = []








class WatchlistIn(UTCModel):
    symbol: str
    exchange: str = ""
    company_name: str = ""
    market: str = "GLOBAL"
    currency: str = ""


class WatchlistItemOut(UTCModel):
    id: int
    symbol: str
    ticker: str
    exchange: str
    company_name: str
    market: str
    currency: str
    created_at: datetime


class WatchlistQuoteOut(WatchlistItemOut):
    price: Optional[float] = None
    previous_close: Optional[float] = None
    change: Optional[float] = None
    change_percent: Optional[float] = None
    day_high: Optional[float] = None
    day_low: Optional[float] = None
    volume: Optional[float] = None
    market_open: Optional[bool] = None
    market_label: str = ""
    available: bool = False
    note: str = ""
    as_of: Optional[datetime] = None
    source: str = ""


class WatchlistSearchOut(UTCModel):
    symbol: str
    ticker: str
    exchange: str
    company_name: str
    market: str
    currency: str = ""
    quote_type: str = "EQUITY"
    saved: bool = False


class MorningReasonOut(UTCModel):
    text: str
    kind: str = "news"  # brokerage | news
    url: str = ""


class MorningItemOut(UTCModel):
    id: int
    symbol: str
    exchange: str
    company_name: str
    market: str
    direction: str
    probability: float = 0.0
    score: float = 0.0
    impact: str = ""
    brokerage_count: int = 0
    news_count: int = 0
    reasons: list[MorningReasonOut] = []


class MorningRunOut(UTCModel):
    id: int
    run_date: str
    market: str
    created_at: datetime
    method: str
    note: str
    items: list[MorningItemOut] = []


class StatusOut(UTCModel):
    news_items: int
    news_signals: int
    rankings: int
    brokerage_reports: int
    brokerage_actions: int
    last_run_at: Optional[datetime] = None
    last_run_status: Optional[str] = None
    llm_enabled: bool
    llm_model: str
    latest_ranking_kind: Optional[str] = None
    india_market_open: bool = False
    india_market_label: str = ""
    us_market_open: bool = False
    us_market_label: str = ""


class AssistantTurn(BaseModel):
    role: str = "user"
    text: str = Field(default="", max_length=2000)


class StockPick(BaseModel):
    """One stock chosen in the News tab's stock picker."""

    name: str = Field(min_length=1, max_length=120)
    symbol: str = Field(default="", max_length=24)
    exchange: str = Field(default="", max_length=12)
    market: str = Field(default="", max_length=8)


class StockNewsIn(BaseModel):
    stocks: list[StockPick] = Field(min_length=1, max_length=8)
    market: str = "ALL"


class AssistantAskIn(BaseModel):
    """One message to the News-tab markets assistant."""

    message: str = Field(min_length=1, max_length=1500)
    history: list[AssistantTurn] = Field(default_factory=list, max_length=20)
    focus: Optional[dict] = None
    market: str = "ALL"
