from app.research import watch
from app.sources import BROKERAGE_FEEDS


def test_searches_rotate_through_every_broker(monkeypatch):
    monkeypatch.setattr(watch, "_next_feed", 0)
    monkeypatch.setattr(watch, "host_paused", lambda url: False)
    seen = []
    for _ in range(-(-len(BROKERAGE_FEEDS) // watch.FEEDS_PER_TICK)):
        batch = watch.next_feeds()
        assert len(batch) <= watch.FEEDS_PER_TICK
        seen += [feed.key for feed in batch]
    assert set(seen) == {feed.key for feed in BROKERAGE_FEEDS}


def test_axis_report_links_are_recognised():
    from app.research.documents import _listing_title, _pdf_links

    html = '<a href="/r/downloadReport/file/Acme+-+Update_22-12-2026_10.pdf/type/fundamental">Download Report <i></i></a>'
    [(url, text)] = _pdf_links(html, "https://simplehai.axisdirect.in/research")
    assert _listing_title(text, url).startswith("Acme - Update")
