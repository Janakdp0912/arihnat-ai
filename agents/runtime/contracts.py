"""Typed job contracts.

Every AI job in the project has a fixed input and output shape. Pinning them
here means a job can be validated, cached, tested and priced without reading
the prompt, and that a schema change is a deliberate act rather than a side
effect of editing one agent's prompt.

The four Phase 0 jobs:

``ClassifyStoriesResult``  batched story tagging (ticker, event, sentiment)
``StoryBrief``             one story summarised for the detail panel
``BrokerageBrief``         one brokerage report interpreted
``NewsFilterSpec``         natural-language news preference -> structured filter

``SmartNewsReport`` is kept for the existing batch endpoint.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Sentiment = Literal["Bullish", "Bearish", "Neutral"]
Materiality = Literal["low", "medium", "high"]
Market = Literal["INDIA", "US"]
Range = Literal["today", "24h", "3d", "7d"]


# --------------------------------------------------------------------------- #
# News: batch analysis (existing endpoint)
# --------------------------------------------------------------------------- #
class ArticleBrief(BaseModel):
    """One de-duplicated, analysed news story."""

    headline: str = Field(description="The kept headline, trimmed of publisher suffixes.")
    ticker: str = Field(
        default="UNKNOWN",
        description="Exchange-qualified ticker such as NSE:RELIANCE, or UNKNOWN.",
    )
    company: str = Field(default="", description="Company name, or empty when unknown.")
    sentiment: Sentiment = Field(
        default="Neutral", description="Directional read for the stock."
    )
    summary: str = Field(description="Exactly two plain-English sentences.")
    source: str = Field(default="", description="Publisher of the kept headline.")
    url: str = Field(default="", description="URL of the kept headline.")
    duplicate_headlines: list[str] = Field(
        default_factory=list,
        description="Headlines that were dropped as duplicates of this story.",
    )


class SmartNewsReport(BaseModel):
    """Structured output returned by the batch news agent."""

    articles: list[ArticleBrief] = Field(default_factory=list)
    duplicates_removed: int = Field(default=0, ge=0)
    notes: str = Field(default="")


# --------------------------------------------------------------------------- #
# Job 1: classify new stories
# --------------------------------------------------------------------------- #
class StoryClassification(BaseModel):
    """Tags attached to one stored story during ingestion."""

    id: int = Field(description="The news item id you were given.")
    ticker: str = Field(default="UNKNOWN", description="NSE:RELIANCE, NASDAQ:NVDA, or UNKNOWN.")
    company: str = Field(default="", description="Company name, or empty when unknown.")
    event_type: str = Field(
        default="general",
        description=(
            "One of: results, order_win, contract, expansion, merger, stake, "
            "fundraise, buyback, dividend, rating, regulatory, management, "
            "legal, macro, general."
        ),
    )
    sentiment: Sentiment = Field(default="Neutral")
    materiality: Materiality = Field(default="medium")
    reason: str = Field(default="", description="One short clause of justification.")


class ClassifyStoriesResult(BaseModel):
    stories: list[StoryClassification] = Field(default_factory=list)
    notes: str = Field(default="")


# --------------------------------------------------------------------------- #
# Job 2: summarise one story for the detail panel
# --------------------------------------------------------------------------- #
class StoryBrief(BaseModel):
    news_id: int = Field(description="The news item id you were given.")
    summary: str = Field(description="Exactly two plain-English sentences.")
    why_it_matters: str = Field(default="", description="One sentence for an investor.")
    risk: str = Field(default="", description="One sentence naming the main risk.")
    ticker: str = Field(default="UNKNOWN")
    sentiment: Sentiment = Field(default="Neutral")


# --------------------------------------------------------------------------- #
# Job 3: interpret one brokerage report
# --------------------------------------------------------------------------- #
class BrokerageBrief(BaseModel):
    """Structured, user-facing summary of one brokerage report."""

    report_id: int = Field(description="The report id you were given.")
    headline: str = Field(description="Short, clear rewritten headline.")
    broker: str = Field(default="", description="Brokerage house.")
    tickers: list[str] = Field(
        default_factory=list,
        description="Exchange-qualified tickers, e.g. NSE:RELIANCE, or UNKNOWN.",
    )
    rating: str = Field(default="", description="Rating stated by the broker, verbatim.")
    sentiment: Sentiment = Field(
        default="Neutral", description="Read from the stock's perspective."
    )
    key_points: list[str] = Field(
        default_factory=list, description="3-5 short factual bullets."
    )
    summary: str = Field(description="2-3 plain-English sentences.")
    relevance: str = Field(description="One sentence on why this matters to a reader.")
    source_note: str = Field(
        default="", description="What was readable; say so if a number was missing."
    )


# --------------------------------------------------------------------------- #
# Job 4: natural-language news preference -> structured filter
# --------------------------------------------------------------------------- #
class NewsFilterSpec(BaseModel):
    """A validated filter for the news prompt bar.

    Every field is an allow-list value checked by the caller against the
    database. The model proposes; the server decides what is real.
    """

    markets: list[Market] = Field(default_factory=list)
    sectors: list[str] = Field(default_factory=list)
    tickers: list[str] = Field(default_factory=list, description="Symbols, no exchange prefix.")
    keywords: list[str] = Field(default_factory=list)
    sentiment: list[Sentiment] = Field(default_factory=list)
    range: Range = Field(default="today")
    exclude: list[str] = Field(
        default_factory=list, description="Terms to drop, e.g. SME, results, rumour."
    )
    min_importance: int = Field(default=0, ge=0, le=3)
    sort: Literal["latest", "importance"] = "latest"
    limit: int = Field(default=30, ge=5, le=100)
