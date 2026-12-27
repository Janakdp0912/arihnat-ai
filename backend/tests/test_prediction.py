from datetime import date, datetime, timedelta

from app.prediction import clean, history_stats, moves, outcome

STATS = history_stats([100 + (i % 5) for i in range(200)])


def answer(**changes):
    return {"direction": "up", "sentiment": "positive", "strength": "typical", "chance": 60,
            "horizon_days": 5, "impact": "A large order.", **changes}


def test_range_comes_from_history_not_from_the_ai():
    result = clean(answer(low=25, high=40), STATS)
    assert (result["low"], result["high"]) == (STATS[5]["sizes"]["25"], STATS[5]["sizes"]["75"])
    fall = clean(answer(direction="down", strength="large"), STATS)
    assert fall["high"] == -STATS[5]["sizes"]["90"]


def test_chance_is_limited_and_unclear_has_no_numbers():
    assert clean(answer(chance=99), STATS)["chance"] == 70
    assert clean(answer(chance=10), STATS)["chance"] == 50
    unclear = clean(answer(direction="unclear"), STATS)
    assert unclear["chance"] is None and unclear["low"] is None
    assert clean(answer(direction="moon"), STATS) is None


def test_split_like_jumps_are_left_out():
    closes = [100.0] * 10 + [20.0] * 10
    assert set(moves(closes, 1)) == {0.0}
    assert history_stats(closes) == {}  # too little history for any forecast


def test_outcome_waits_for_the_timeframe_to_close():
    start = datetime(2026, 3, 2)
    rows = [(start + timedelta(days=i), 0, 0, 0, 100.0 + i, 0) for i in range(6)]
    assert outcome(rows, "2026-03-02", 100.0, 5, date(2026, 3, 7)) is None  # fifth day not over
    assert outcome(rows, "2026-03-02", 100.0, 5, date(2026, 3, 8)) == 5.0


def test_only_new_high_impact_stories_are_prepared(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app import prediction
    from app.models import Base, NewsItem, NewsSignal, PriceForecast, Ticker

    monkeypatch.setattr(prediction, "_tried", {})
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for number, materiality in enumerate(("high", "low", "high"), 1):
            item = NewsItem(id=number, source_key="nse_announcements", source_name="NSE", url="u",
                            title="t", market="INDIA", content_hash=str(number))
            item.signals = [NewsSignal(event_type="e", materiality=materiality, ticker=Ticker(
                symbol=f"S{number}", exchange="NSE", company_name="c", market="INDIA"))]
            db.add(item)
        db.add(PriceForecast(news_item_id=3, symbol="S3", exchange="NSE", direction="up",
                             horizon_days=1, base_price=1, base_date="2026-01-01"))
        db.commit()
        assert prediction.due_high_impact(db) == [(1, "S1", "NSE")]
