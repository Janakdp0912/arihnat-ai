from datetime import datetime, timedelta, timezone

from app.routes import _day_label, _local_stamp
from app.schemas import FeedItemOut


def feed(published_at: datetime) -> FeedItemOut:
    return FeedItemOut(
        id=1, kind="news", title="t", url="", source_name="s",
        published_at=published_at, market="INDIA", brief="",
    )


def test_naive_datetimes_serialize_with_explicit_utc():
    payload = feed(datetime(2026, 11, 23, 12, 17, 31)).model_dump(mode="json")
    assert payload["published_at"] == "2026-11-23T12:17:31+00:00"


def test_aware_datetimes_are_normalised_to_utc():
    aware = datetime(2026, 11, 23, 17, 47, 31, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    payload = feed(aware).model_dump(mode="json")
    assert payload["published_at"] == "2026-11-23T12:17:31+00:00"


def test_india_story_uses_ist_not_utc_for_local_time():
    # 18:45 UTC is 00:15 IST on the next calendar day.
    local = _local_stamp(datetime(2026, 11, 22, 18, 45), "INDIA")
    assert (local.year, local.month, local.day, local.hour, local.minute) == (2026, 11, 23, 0, 15)


def test_us_story_uses_eastern_time():
    # 01:00 UTC in late November is 20:00 ET on the previous day.
    local = _local_stamp(datetime(2026, 11, 23, 1, 0), "US")
    assert (local.day, local.hour) == (22, 20)


def test_day_label_buckets_by_exchange_day():
    india_local_midnight = datetime.now(timezone.utc) - timedelta(hours=1)
    assert _day_label(india_local_midnight, "INDIA") in ("Today", "Yesterday")
