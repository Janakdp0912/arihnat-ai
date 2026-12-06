from datetime import datetime

from app.market_session import IST, india_market_status, market_context
from app.probability import clean_impact, impact_of, impact_rank, net_direction
from app.sources import PREFERRED_BROKERS, generation_brokerage_feeds, generation_feeds


def test_impact_takes_the_strongest_ai_rating():
    assert impact_of([{"materiality": "low"}, {"materiality": "high"}]) == "high"
    assert impact_of([]) == ""
    assert impact_rank("high") > impact_rank("medium") > impact_rank("low") > impact_rank("")


def test_clean_impact_rejects_unknown_values():
    assert clean_impact("Moderate") == "medium"
    assert clean_impact("90%") == ""


def test_net_direction_tie_is_mixed():
    signals = [{"direction": "up"}, {"direction": "down"}]
    assert net_direction(signals) == "mixed"


def test_india_market_session_states():
    open_now = datetime(2026, 11, 18, 10, 0, tzinfo=IST)  # Wednesday 10:00 IST
    closed_now = datetime(2026, 11, 18, 20, 0, tzinfo=IST)  # Wednesday 20:00 IST
    weekend = datetime(2026, 11, 21, 11, 0, tzinfo=IST)  # Saturday
    assert india_market_status(open_now)["open"] is True
    assert india_market_status(closed_now)["open"] is False
    assert india_market_status(weekend)["session"] == "weekend"


def test_market_context_fallback_mode_when_closed():
    ctx = market_context(datetime(2026, 11, 18, 20, 0, tzinfo=IST))
    assert ctx["mode"] == "india_closed_fallback"
    assert "usual brokerage report" in ctx["instruction"]


def test_preferred_brokers_are_priority_one():
    assert len(PREFERRED_BROKERS) == 14
    feeds = generation_brokerage_feeds(3)
    priority = [f for f in feeds if f.priority == 1]
    assert len(priority) >= 14
    assert any(f.market == "US" for f in priority)


def test_generate_feeds_force_india_when_market_closed():
    base = generation_feeds(2)
    forced = generation_feeds(2, force_india=True)
    assert len(forced) > len(base)
    assert any(f.market == "INDIA" and "fallback" in f.name for f in forced)
