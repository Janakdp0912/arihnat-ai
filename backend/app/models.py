from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Ticker(Base):
    __tablename__ = "tickers"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    exchange: Mapped[str] = mapped_column(String(20))
    company_name: Mapped[str] = mapped_column(String(255))
    market: Mapped[str] = mapped_column(String(10), index=True)  # INDIA | US
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    sector: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # curated: hand-picked with nicknames. nse_master: loaded from NSE's full
    # equity list, matched more strictly (exact-case symbol or company name).
    origin: Mapped[str] = mapped_column(String(20), default="curated", index=True)
    isin: Mapped[str] = mapped_column(String(20), default="")

    __table_args__ = (UniqueConstraint("symbol", "exchange", name="uq_ticker_symbol_exchange"),)


class NewsItem(Base):
    __tablename__ = "news_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_key: Mapped[str] = mapped_column(String(64), index=True)
    source_name: Mapped[str] = mapped_column(String(160))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, default="")
    market: Mapped[str] = mapped_column(String(10), index=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set once the AI has read this row; attempts cap retries of failing calls.
    ai_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    ai_attempts: Mapped[int] = mapped_column(Integer, default=0)
    # The publisher's own copy of the story (feeds give unreadable Google links).
    article_url: Mapped[str] = mapped_column(Text, default="")
    article_status: Mapped[str] = mapped_column(String(12), default="")  # ok|snippet|blocked|not_found|failed
    article_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    # Text of an exchange filing's PDF/XML (see filings.py).
    filing_text: Mapped[str] = mapped_column(Text, default="", nullable=True)

    signals: Mapped[list["NewsSignal"]] = relationship(back_populates="news_item", cascade="all, delete-orphan")


class NewsSignal(Base):
    """One stock/event interpretation of one news item."""

    __tablename__ = "news_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    news_item_id: Mapped[int] = mapped_column(ForeignKey("news_items.id", ondelete="CASCADE"), index=True)
    ticker_id: Mapped[int] = mapped_column(ForeignKey("tickers.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    direction: Mapped[str] = mapped_column(String(20), default="mixed")  # up | down | mixed
    materiality: Mapped[str] = mapped_column(String(20), default="medium")  # high | medium | low
    confidence: Mapped[str] = mapped_column(String(20), default="medium")
    reasoning: Mapped[str] = mapped_column(Text, default="")
    source_kind: Mapped[str] = mapped_column(String(20), default="heuristic")  # llm | heuristic
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    news_item: Mapped["NewsItem"] = relationship(back_populates="signals")
    ticker: Mapped["Ticker"] = relationship()

    __table_args__ = (UniqueConstraint("news_item_id", "ticker_id", name="uq_signal_item_ticker"),)


class NewsView(Base):
    """A news story the user opened. Saved so History can show viewing history."""

    __tablename__ = "news_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    news_item_id: Mapped[int] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), unique=True, index=True
    )
    viewed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    view_count: Mapped[int] = mapped_column(Integer, default=1)

    news_item: Mapped["NewsItem"] = relationship()


class WatchlistItem(Base):
    """A priority company the user pinned for live movement tracking.

    Any listed company in the world can be pinned. ``symbol`` is the full Yahoo
    symbol (for example WHIRLPOOL.NS, NVDA or 7203.T) so quotes resolve exactly.
    """

    __tablename__ = "watchlist"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    exchange: Mapped[str] = mapped_column(String(40), default="")
    company_name: Mapped[str] = mapped_column(String(255), default="")
    market: Mapped[str] = mapped_column(String(10), default="GLOBAL")  # INDIA | US | GLOBAL
    currency: Mapped[str] = mapped_column(String(10), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class MonitoredStock(Base):
    """A stock the user wants to be told about when news appears."""

    __tablename__ = "monitored_stocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True, index=True)  # EXCHANGE:SYMBOL or the name
    name: Mapped[str] = mapped_column(String(255))
    symbol: Mapped[str] = mapped_column(String(24), default="")
    exchange: Mapped[str] = mapped_column(String(12), default="")
    market: Mapped[str] = mapped_column(String(8), default="INDIA")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PreferredStock(Base):
    """A stock one browser chose for its Preferred News section.

    There is no login: ``client_id`` is a random id the browser creates once and
    keeps in local storage, so each browser has its own list.
    """

    __tablename__ = "preferred_stocks"
    __table_args__ = (UniqueConstraint("client_id", "key", name="uq_preferred_stock"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64), index=True)
    key: Mapped[str] = mapped_column(String(80))  # EXCHANGE:SYMBOL or the name
    name: Mapped[str] = mapped_column(String(255))
    symbol: Mapped[str] = mapped_column(String(24), default="")
    exchange: Mapped[str] = mapped_column(String(12), default="")
    market: Mapped[str] = mapped_column(String(8), default="INDIA")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MonitorAlert(Base):
    """One story that appeared for one monitored stock (shown as a pop-up)."""

    __tablename__ = "monitor_alerts"
    __table_args__ = (UniqueConstraint("stock_id", "news_item_id", name="uq_monitor_alert"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    stock_id: Mapped[int] = mapped_column(ForeignKey("monitored_stocks.id", ondelete="CASCADE"), index=True)
    news_item_id: Mapped[int] = mapped_column(ForeignKey("news_items.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)


class Ranking(Base):
    """A snapshot of the ordered watchlist produced by one analysis run."""

    __tablename__ = "rankings"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    ticker_id: Mapped[int] = mapped_column(ForeignKey("tickers.id"), index=True)
    rank: Mapped[int] = mapped_column(Integer)
    direction: Mapped[str] = mapped_column(String(20), default="mixed")
    confidence: Mapped[str] = mapped_column(String(20), default="medium")
    reasoning: Mapped[str] = mapped_column(Text, default="")
    # One-line event signal for the Movers table (the full text is `reasoning`).
    signal: Mapped[str] = mapped_column(String(160), default="")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    signal_count: Mapped[int] = mapped_column(Integer, default=0)
    source_count: Mapped[int] = mapped_column(Integer, default=0)
    source_kind: Mapped[str] = mapped_column(String(20), default="heuristic")
    move_probability: Mapped[float] = mapped_column(Float, default=0.0)
    upside_probability: Mapped[float] = mapped_column(Float, default=0.0)
    # AI-rated likely price impact: high | medium | low.
    impact: Mapped[str] = mapped_column(String(10), default="")

    ticker: Mapped["Ticker"] = relationship()

    __table_args__ = (Index("ix_ranking_run_rank", "run_at", "rank"),)


class BrokerageSource(Base):
    __tablename__ = "brokerage_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    market: Mapped[str] = mapped_column(String(10), index=True)
    access_mode: Mapped[str] = mapped_column(String(30), default="public")  # public | paid
    query: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    website: Mapped[str] = mapped_column(String(255), default="")
    priority: Mapped[int] = mapped_column(Integer, default=3)  # 1 = preferred source


class BrokerageReport(Base):
    __tablename__ = "brokerage_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("brokerage_sources.id"), index=True)
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="")
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set once the AI has read this row; attempts cap retries of failing calls.
    ai_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    ai_attempts: Mapped[int] = mapped_column(Integer, default=0)

    source: Mapped["BrokerageSource"] = relationship()
    actions: Mapped[list["BrokerageAction"]] = relationship(
        back_populates="report", cascade="all, delete-orphan"
    )


class Generation(Base):
    """One user-triggered batch of news and brokerage reports."""

    __tablename__ = "generations"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    range: Mapped[str] = mapped_column(String(10), default="today")
    limit: Mapped[int] = mapped_column(Integer, default=30)
    market: Mapped[str] = mapped_column(String(10), default="ALL")
    batch_no: Mapped[int] = mapped_column(Integer, default=0)  # per-market sequence
    item_ids: Mapped[list] = mapped_column(JSON, default=list)
    report_ids: Mapped[list] = mapped_column(JSON, default=list)
    counts: Mapped[dict] = mapped_column(JSON, default=dict)
    digest: Mapped[str] = mapped_column(Text, default="")
    market_mode: Mapped[str] = mapped_column(String(30), default="")


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    kind: Mapped[str] = mapped_column(String(120), index=True)
    status: Mapped[str] = mapped_column(String(20), default="ok")
    counts: Mapped[dict] = mapped_column(JSON, default=dict)


class LiveSessionSnapshot(Base):
    """A frozen copy of one market's live-session feed, saved when it closes."""

    __tablename__ = "live_session_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    market: Mapped[str] = mapped_column(String(10), index=True)
    session_key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(120), default="")
    opened_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    item_ids: Mapped[list] = mapped_column(JSON, default=list)
    count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class NewsAgentSummary(Base):
    """An AI-written summary for one news item, produced automatically or on demand."""

    __tablename__ = "news_agent_summaries"

    id: Mapped[int] = mapped_column(primary_key=True)
    news_item_id: Mapped[int] = mapped_column(
        ForeignKey("news_items.id", ondelete="CASCADE"), unique=True, index=True
    )
    summary: Mapped[str] = mapped_column(Text, default="")
    sentiment: Mapped[str] = mapped_column(String(16), default="Neutral")
    ticker: Mapped[str] = mapped_column(String(40), default="")
    key_points: Mapped[list] = mapped_column(JSON, default=list)
    model: Mapped[str] = mapped_column(String(80), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class MorningRun(Base):
    """One morning list of brokerage-covered stocks likely to move."""

    __tablename__ = "morning_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_date: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD (IST)
    market: Mapped[str] = mapped_column(String(10), default="ALL", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    method: Mapped[str] = mapped_column(String(20), default="heuristic")
    note: Mapped[str] = mapped_column(Text, default="")

    items: Mapped[list["MorningItem"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("run_date", "market", name="uq_morning_date_market"),)


class MorningItem(Base):
    __tablename__ = "morning_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("morning_runs.id", ondelete="CASCADE"), index=True
    )
    ticker_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("tickers.id"), nullable=True, index=True
    )
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    exchange: Mapped[str] = mapped_column(String(20), default="NSE")
    company_name: Mapped[str] = mapped_column(String(255), default="")
    market: Mapped[str] = mapped_column(String(10), default="INDIA")
    direction: Mapped[str] = mapped_column(String(10), default="up")  # up | down
    probability: Mapped[float] = mapped_column(Float, default=0.0)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    # AI-rated likely price impact: high | medium | low.
    impact: Mapped[str] = mapped_column(String(10), default="")
    brokerage_count: Mapped[int] = mapped_column(Integer, default=0)
    news_count: Mapped[int] = mapped_column(Integer, default=0)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list)

    run: Mapped["MorningRun"] = relationship(back_populates="items")
    ticker: Mapped[Optional["Ticker"]] = relationship()


class BrokerageSummary(Base):
    """Agent-written, user-facing summary of one brokerage report."""

    __tablename__ = "brokerage_summaries"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("brokerage_reports.id", ondelete="CASCADE"), unique=True, index=True
    )
    headline: Mapped[str] = mapped_column(Text, default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    relevance: Mapped[str] = mapped_column(Text, default="")
    key_points: Mapped[list] = mapped_column(JSON, default=list)
    tickers: Mapped[list] = mapped_column(JSON, default=list)
    sentiment: Mapped[str] = mapped_column(String(16), default="Neutral")
    rating: Mapped[str] = mapped_column(String(60), default="")
    model: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(20), default="ok")  # ok | fallback | failed
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class BrokerageAction(Base):
    __tablename__ = "brokerage_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("brokerage_reports.id", ondelete="CASCADE"), index=True)
    broker: Mapped[str] = mapped_column(String(160), index=True)
    market: Mapped[str] = mapped_column(String(10), index=True)
    ticker_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tickers.id"), nullable=True, index=True)
    ticker_symbol: Mapped[str] = mapped_column(String(20), default="")
    action: Mapped[str] = mapped_column(String(30), default="maintain")  # initiate|upgrade|downgrade|maintain|reiterate
    old_rating: Mapped[str] = mapped_column(String(40), default="")
    new_rating: Mapped[str] = mapped_column(String(40), default="")
    old_target: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    new_target: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    thesis: Mapped[str] = mapped_column(Text, default="")
    reasoning: Mapped[str] = mapped_column(Text, default="")
    is_new_buy: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_downgrade_sell: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    target_changed: Mapped[bool] = mapped_column(Boolean, default=False)
    source_kind: Mapped[str] = mapped_column(String(20), default="heuristic")
    detected_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    report: Mapped["BrokerageReport"] = relationship(back_populates="actions")
    ticker: Mapped[Optional["Ticker"]] = relationship()


class AgentJob(Base):
    """One persisted background agent batch.

    Jobs used to live in a process-local dictionary, so restarting the backend
    lost every running batch. The row is the source of truth; the API shape is
    unchanged, with usage fields added for the cost meter.
    """

    __tablename__ = "agent_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    results: Mapped[list] = mapped_column(JSON, default=list)
    failures: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    total: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    succeeded: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    model: Mapped[str] = mapped_column(String(80), default="")
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class PriceForecast(Base):
    """One AI price forecast for a story and stock, kept to be scored later.

    No foreign key to the story: clearing old news must not erase the record.
    """

    __tablename__ = "price_forecasts"

    id: Mapped[int] = mapped_column(primary_key=True)
    news_item_id: Mapped[int] = mapped_column(Integer, index=True)
    symbol: Mapped[str] = mapped_column(String(20))
    exchange: Mapped[str] = mapped_column(String(20))
    headline: Mapped[str] = mapped_column(Text, default="")
    direction: Mapped[str] = mapped_column(String(10))
    horizon_days: Mapped[int] = mapped_column(Integer)
    base_price: Mapped[float] = mapped_column(Float)
    base_date: Mapped[str] = mapped_column(String(10))  # YYYY-MM-DD (IST)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    made_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    outcome_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    __table_args__ = (UniqueConstraint("news_item_id", "symbol", "exchange", name="uq_forecast_story_stock"),)


class WipedStory(Base):
    """A story removed by the weekly wipe, so the feeds cannot bring it back."""

    __tablename__ = "wiped_stories"

    content_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    wiped_at: Mapped[datetime] = mapped_column(DateTime, index=True)


# Registers the exchange-only read filter for NewsItem.
from . import news_scope  # noqa: E402,F401
