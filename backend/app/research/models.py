"""Tables for the Reports tab. Kept apart from the older brokerage tables."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


class ResearchSource(Base):
    """A broker website we may read, with its robots.txt verdict and health."""

    __tablename__ = "research_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    domain: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    reports_found: Mapped[int] = mapped_column(Integer, default=0)
    last_found_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")


class ResearchReport(Base):
    """One brokerage report: a downloaded PDF, or a call reported in the news."""

    __tablename__ = "research_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)  # pdf | news
    broker: Mapped[str] = mapped_column(String(160), default="", index=True)
    source_key: Mapped[str] = mapped_column(String(40), default="", index=True)
    title: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(Text)
    # sha256 of the cleaned link: the first duplicate check.
    url_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # sha256 of the PDF bytes: the same file found through two links.
    file_sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    file_path: Mapped[str] = mapped_column(Text, default="")
    file_bytes: Mapped[int] = mapped_column(Integer, default=0)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    report_type: Mapped[str] = mapped_column(String(20), default="")  # company | sector | strategy | ...
    market: Mapped[str] = mapped_column(String(10), default="INDIA", index=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    # discovered | downloaded | read | no_calls | skipped | failed | duplicate
    status: Mapped[str] = mapped_column(String(20), default="discovered", index=True)
    status_note: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_of: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    news_report_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("brokerage_reports.id", ondelete="SET NULL"), nullable=True, unique=True,
    )
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    model: Mapped[str] = mapped_column(String(80), default="")
    # News-reported calls: whether the publisher's article was read.
    article_status: Mapped[str] = mapped_column(String(12), default="")
    # Pages whose text was kept (0 = read before long reports were supported).
    text_pages: Mapped[int] = mapped_column(Integer, default=0)
    # "layer" = the PDF's own text; "ocr" = transcribed by AI from page images.
    text_source: Mapped[str] = mapped_column(String(10), default="")
    # search | listing (broker's own research page) | news
    discovered_via: Mapped[str] = mapped_column(String(10), default="search")

    calls: Mapped[list["ResearchCall"]] = relationship(
        back_populates="report", cascade="all, delete-orphan", order_by="ResearchCall.id",
    )


class ResearchCall(Base):
    """One company's call inside a report (sector notes hold several)."""

    __tablename__ = "research_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("research_reports.id", ondelete="CASCADE"), index=True)
    company_name: Mapped[str] = mapped_column(String(200))
    symbol: Mapped[str] = mapped_column(String(30), default="", index=True)  # "" = UNKNOWN
    exchange: Mapped[str] = mapped_column(String(10), default="")
    rating_raw: Mapped[str] = mapped_column(String(60), default="")
    rating: Mapped[str] = mapped_column(String(10), default="", index=True)  # buy | hold | sell | ""
    target_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    prior_target: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    price_in_report: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="INR")
    summary: Mapped[list] = mapped_column(JSON, default=list)  # three lines
    positives: Mapped[list] = mapped_column(JSON, default=list)
    negatives: Mapped[list] = mapped_column(JSON, default=list)
    outlook: Mapped[str] = mapped_column(String(10), default="same", index=True)  # up | down | same
    # research: an analyst's fundamental call (usually a 12-month target).
    # technical: a short-term chart trade with a stop-loss. Kept out of target averages.
    call_type: Mapped[str] = mapped_column(String(12), default="research", index=True)
    # Rating change: initiate | upgrade | downgrade | maintain | "" (not known).
    # action_source: "report" (stated in the report, quote proven) or "history"
    # (compared with the same broker's previous call on the stock).
    prior_rating_raw: Mapped[str] = mapped_column(String(60), default="")
    rating_action: Mapped[str] = mapped_column(String(12), default="", index=True)
    action_source: Mapped[str] = mapped_column(String(8), default="")
    action_quote: Mapped[str] = mapped_column(Text, default="")
    # [{"field": "target_price", "quote": "...", "page": 1}] — proof from the text.
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    duplicate_of: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)

    report: Mapped[ResearchReport] = relationship(back_populates="calls")


class ResearchCompanyView(Base):
    """A consolidated, AI-written view across brokers. New rows, never overwritten."""

    __tablename__ = "research_company_views"

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    exchange: Mapped[str] = mapped_column(String(10), default="")
    company_name: Mapped[str] = mapped_column(String(200), default="")
    call_ids: Mapped[list] = mapped_column(JSON, default=list)
    calls_key: Mapped[str] = mapped_column(String(64), default="", index=True)
    outlook: Mapped[str] = mapped_column(String(10), default="same")
    consensus: Mapped[str] = mapped_column(String(12), default="")  # agree | mixed | conflict
    summary: Mapped[str] = mapped_column(Text, default="")
    positives: Mapped[list] = mapped_column(JSON, default=list)  # [{"text", "calls": [ids]}]
    negatives: Mapped[list] = mapped_column(JSON, default=list)
    model: Mapped[str] = mapped_column(String(80), default="")
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class ResearchRun(Base):
    """One run of the daily agent, for status and 'last successful run'."""

    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String(12), default="schedule")  # schedule | manual | startup
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="running")  # running | ok | partial | failed
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    errors: Mapped[list] = mapped_column(JSON, default=list)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class ResearchCallOutcome(Base):
    """Did a broker's target come true? One row per tracked research call.

    Computed from daily closes (Yahoo Finance) after the report date, never by
    the AI. A target counts as hit when a close reaches it within the horizon.
    """

    __tablename__ = "research_call_outcomes"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[int] = mapped_column(
        ForeignKey("research_calls.id", ondelete="CASCADE"), unique=True, index=True,
    )
    broker: Mapped[str] = mapped_column(String(160), default="", index=True)
    symbol: Mapped[str] = mapped_column(String(30), default="", index=True)
    exchange: Mapped[str] = mapped_column(String(10), default="")
    rating: Mapped[str] = mapped_column(String(10), default="")
    direction: Mapped[str] = mapped_column(String(4), default="up")  # up | down (target vs base price)
    base_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    base_source: Mapped[str] = mapped_column(String(10), default="")  # report | close
    base_date: Mapped[str] = mapped_column(String(10), default="")
    target: Mapped[float] = mapped_column(Float)
    horizon_end: Mapped[str] = mapped_column(String(10), default="")
    # open | hit | missed | no_data
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)
    hit_date: Mapped[str] = mapped_column(String(10), default="")
    days_to_hit: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_close: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    last_date: Mapped[str] = mapped_column(String(10), default="")
    return_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # base -> last close
    best_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)  # best close in the call's direction
    note: Mapped[str] = mapped_column(Text, default="")
    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
