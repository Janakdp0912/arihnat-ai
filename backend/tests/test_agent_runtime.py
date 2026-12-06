"""Phase 0 contract tests: model routing, usage accounting, persisted jobs."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from agents.runtime import llm as rt  # noqa: E402
from agents.runtime.contracts import (  # noqa: E402
    ClassifyStoriesResult,
    NewsFilterSpec,
    StoryBrief,
)


# --------------------------------------------------------------------------- #
# Model names, keys, chains
# --------------------------------------------------------------------------- #
def test_normalise_model_prefixes():
    assert rt.normalise_model("claude-sonnet-5") == "anthropic:claude-sonnet-5"
    assert rt.normalise_model("claude/sonnet-5") == "anthropic:sonnet-5"
    assert rt.normalise_model("gemini-3.5-flash") == "google_genai:gemini-3.5-flash"
    assert rt.normalise_model("anthropic:claude-haiku-5-5") == "anthropic:claude-haiku-5-5"


def test_normalise_model_default():
    assert rt.normalise_model("") == "google_genai:gemini-3.5-flash"
    assert rt.normalise_model(None, "gemini-3.5-flash") == "google_genai:gemini-3.5-flash"


@pytest.mark.parametrize(
    "key,expected",
    [
        ("", False),
        ("apikey_015RBgU", False),
        ("PASTE_YOUR_KEY", False),
        ("sk-ant-api03-abc", True),
        ("sk-ant-usr-1-abc", True),
    ],
)
def test_claude_available_checks_prefix(monkeypatch, key, expected):
    monkeypatch.setattr(rt, "anthropic_key", lambda: key)
    assert rt.claude_available() is expected


def test_first_usable_skips_claude_with_bad_key(monkeypatch):
    monkeypatch.setattr(rt, "anthropic_key", lambda: "not-a-real-key")
    chosen = rt.first_usable(
        ["anthropic:claude-sonnet-5", "gemini-3.5-flash"], "gemini-3.5-flash"
    )
    assert chosen == "google_genai:gemini-3.5-flash"


def test_first_usable_takes_claude_with_good_key(monkeypatch):
    monkeypatch.setattr(rt, "anthropic_key", lambda: "sk-ant-api03-test")
    chosen = rt.first_usable(
        ["anthropic:claude-sonnet-5", "gemini-3.5-flash"], "gemini-3.5-flash"
    )
    assert chosen == "anthropic:claude-sonnet-5"


def test_build_model_chain_dedupes(monkeypatch):
    monkeypatch.setattr(rt, "anthropic_key", lambda: "sk-ant-api03-test")
    chain = rt.build_model_chain(
        primary=["anthropic:claude-sonnet-5"],
        fallback=["gemini-3.5-flash"],
        default_primary="gemini-3.5-flash",
        default_fallback="gemini-3.5-flash",
    )
    assert chain == ["anthropic:claude-sonnet-5", "google_genai:gemini-3.5-flash"]


def test_news_agent_chain_uses_claude_then_gemini(monkeypatch):
    import agents.env as agent_env
    import agents.news_agent as news

    monkeypatch.setattr(agent_env, "load_local_env", lambda: None)
    monkeypatch.setattr(rt, "anthropic_key", lambda: "sk-ant-api03-test")
    monkeypatch.setenv("SMART_NEWS_MODEL", "")
    monkeypatch.setenv("CLAUDE_MODEL_FAST", "anthropic:claude-haiku-5-5")
    monkeypatch.setenv("GEMINI_MODEL", "")
    monkeypatch.setenv("SMART_NEWS_FALLBACK_MODEL", "gemini-3.5-flash")

    assert news._model_chain() == [
        "anthropic:claude-haiku-5-5",
        "google_genai:gemini-3.5-flash",
    ]


def test_news_agent_chain_skips_invalid_claude_key(monkeypatch):
    import agents.env as agent_env
    import agents.news_agent as news

    monkeypatch.setattr(agent_env, "load_local_env", lambda: None)
    monkeypatch.setattr(rt, "anthropic_key", lambda: "apikey_015")
    monkeypatch.setenv("SMART_NEWS_MODEL", "")
    monkeypatch.setenv("CLAUDE_MODEL_FAST", "anthropic:claude-haiku-5-5")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash")
    monkeypatch.setenv("SMART_NEWS_FALLBACK_MODEL", "gemini-3.5-flash")

    assert news._model_chain() == ["google_genai:gemini-3.5-flash"]


# --------------------------------------------------------------------------- #
# Cost meter
# --------------------------------------------------------------------------- #
def test_estimate_cost_orders_models():
    haiku = rt.estimate_cost("anthropic:claude-haiku-5-5", 1_000_000, 1_000_000)
    sonnet = rt.estimate_cost("anthropic:claude-sonnet-5", 1_000_000, 1_000_000)
    opus = rt.estimate_cost("anthropic:claude-opus-5", 1_000_000, 1_000_000)
    # Published per-million prices: Haiku 5.5 $0.10/$0.50, Sonnet 5 $2/$10, Opus 5 $5/$25.
    assert haiku == pytest.approx(0.6)
    assert sonnet == pytest.approx(12.0)
    assert opus == pytest.approx(30.0)
    assert haiku < sonnet < opus
    # The most specific prefix wins: Opus 5.5 is cheaper than Opus 5.
    assert rt.estimate_cost("anthropic:claude-opus-5-5", 1_000_000, 1_000_000) == pytest.approx(24.0)


def test_usage_tracker_reads_usage_metadata():
    class Message:
        usage_metadata = {"input_tokens": 120, "output_tokens": 40}

    class Generation:
        message = Message()

    class Response:
        generations = [[Generation()]]
        llm_output = {}

    tracker = rt.UsageTracker()
    tracker.on_llm_end(Response())
    payload = tracker.as_dict("anthropic:claude-haiku-5-5")

    assert payload["tokens_in"] == 120
    assert payload["tokens_out"] == 40
    assert payload["cost_usd"] == pytest.approx(0.000032)


def test_usage_tracker_reads_llm_output_fallback():
    class Response:
        generations = [[]]
        llm_output = {"usage_metadata": {"prompt_token_count": 90, "candidates_token_count": 10}}

    tracker = rt.UsageTracker()
    tracker.on_llm_end(Response())

    assert (tracker.input_tokens, tracker.output_tokens) == (90, 10)


# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #
def test_classify_contract_parses_model_output():
    result = ClassifyStoriesResult.model_validate({
        "stories": [{
            "id": 7,
            "ticker": "NSE:RELIANCE",
            "event_type": "results",
            "sentiment": "Bullish",
            "materiality": "high",
        }],
    })
    assert result.stories[0].id == 7
    assert result.stories[0].materiality == "high"
    # Unknown tickers are allowed but must be explicit, never invented.
    assert result.stories[0].ticker == "NSE:RELIANCE"


def test_story_brief_requires_summary():
    with pytest.raises(Exception):
        StoryBrief.model_validate({"news_id": 1})


def test_filter_spec_defaults_and_bounds():
    spec = NewsFilterSpec()
    assert spec.range == "today"
    assert spec.limit == 30
    assert spec.markets == []

    with pytest.raises(Exception):
        NewsFilterSpec.model_validate({"limit": 500})
    with pytest.raises(Exception):
        NewsFilterSpec.model_validate({"markets": ["EUROPE"]})


# --------------------------------------------------------------------------- #
# Persisted jobs
# --------------------------------------------------------------------------- #
def _db_ready() -> bool:
    try:
        from sqlalchemy import text

        from app.db import SessionLocal

        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
        finally:
            db.close()
        return True
    except Exception:  # noqa: BLE001 - no database in this environment
        return False


pytestmark_db = pytest.mark.skipif(not _db_ready(), reason="PostgreSQL not reachable")


@pytestmark_db
def test_agent_job_survives_round_trip():
    from app.agent_jobs import _record_usage, _update, cost_summary, get_job, list_jobs
    from app.db import Base, SessionLocal, engine
    from app.models import AgentJob

    # A fresh checkout may run tests before the app has started once.
    Base.metadata.create_all(bind=engine)

    job_id = f"test{uuid.uuid4().hex[:8]}"
    db = SessionLocal()
    try:
        db.add(AgentJob(
            job_id=job_id,
            kind="test-job",
            status="queued",
            params={"limit": 2, "market": "INDIA", "force": False},
        ))
        db.commit()
    finally:
        db.close()

    try:
        row = get_job(job_id)
        assert row is not None
        assert row["status"] == "queued"
        assert row["market"] == "INDIA"

        _update(job_id, status="running", total=2)
        _record_usage(
            job_id,
            {"headline": "Test", "sentiment": "Neutral", "model_used": "m",
             "summary": "s", "usage": {"model": "m", "tokens_in": 100,
                                       "tokens_out": 50, "cost_usd": 0.001}},
            report_id=1,
            elapsed=0.5,
        )

        row = get_job(job_id)
        assert row["status"] == "running"
        assert row["processed"] == 1 and row["succeeded"] == 1
        assert row["tokens_in"] == 100 and row["tokens_out"] == 50
        assert row["cost_usd"] == pytest.approx(0.001)
        assert row["results"][0]["report_id"] == 1

        assert any(job["job_id"] == job_id for job in list_jobs("test-job"))
        summary = cost_summary(1)
        assert summary["total"]["jobs"] >= 1
    finally:
        db = SessionLocal()
        try:
            db.query(AgentJob).filter(AgentJob.job_id == job_id).delete()
            db.commit()
        finally:
            db.close()
