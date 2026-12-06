from datetime import datetime, time, timedelta

from app.intraday import MIN_TRIGGERS, compute, replay_breakout, split_sessions, verdict_for

OPEN, CLOSE = time(9, 15), time(15, 30)


def day(date, closes, *, start=OPEN):
    """5-minute bars for one day; each tuple is (open, high, low, close)."""
    stamp = datetime.combine(date, start)
    return [(stamp + timedelta(minutes=5 * i), *bar) for i, bar in enumerate(closes)]


def flat_open(price=100.0):
    # first three bars: range 99..101
    return [(price, 101, 99, price)] * 3


def test_opening_range_is_first_fifteen_minutes():
    bars = day(datetime(2026, 12, 4).date(), flat_open() + [(100, 103, 100, 102)])
    result = compute(bars, OPEN, CLOSE, "IST")
    latest = result["latest"]
    assert (latest["high"], latest["low"], latest["range"], latest["middle"]) == (101.0, 99.0, 2.0, 100.0)
    assert latest["window"] == "09:15–09:30 IST"
    assert latest["position"] == "above"


def test_day_missing_its_opening_bar_is_skipped():
    d = datetime(2026, 12, 4).date()
    assert split_sessions(day(d, flat_open(), start=time(9, 20)), OPEN, CLOSE) == []


def test_breakout_outcomes():
    d = datetime(2026, 12, 4).date()
    # entry close 102 (> 101), middle 100, risk 2, target 104
    target = day(d, flat_open() + [(101, 102, 101, 102), (102, 104.5, 102, 104)])
    stop = day(d, flat_open() + [(101, 102, 101, 102), (102, 102, 99.5, 100)])
    neither = day(d, flat_open() + [(101, 102, 101, 102), (102, 103, 101, 102.5)])
    none = day(d, flat_open() + [(100, 100.5, 99.5, 100)])
    first = lambda bars: split_sessions(bars, OPEN, CLOSE)[0]
    assert replay_breakout(first(target)) == "target"
    assert replay_breakout(first(stop)) == "stop"
    assert replay_breakout(first(neither)) == "neither"
    assert replay_breakout(first(none)) is None
    both = day(d, flat_open() + [(101, 102, 101, 102), (102, 105, 99, 103)])
    assert replay_breakout(first(both)) == "stop"  # touching both counts against the target


def test_unfinished_day_is_not_counted_in_the_past_odds():
    d = datetime(2026, 12, 4).date()
    bars = day(d, flat_open() + [(101, 102, 101, 102)])  # stops at 09:30, long before the close
    result = compute(bars, OPEN, CLOSE, "IST")
    assert result["latest"]["partial"] is True
    assert result["past"]["sessions"] == 0


def test_verdict_wording():
    assert "Too few" in verdict_for(MIN_TRIGGERS - 1, 5, 1)
    assert "coin flip" in verdict_for(20, 10, 10)
    assert "reached the target first more often" in verdict_for(20, 15, 5)
    assert "fell back first more often" in verdict_for(20, 5, 15)
    assert "rarely settled" in verdict_for(20, 0, 0)
