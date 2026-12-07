from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import routes, tracked_news
from app.db import Base
from app.models import WatchlistItem
from app.schemas import FeedItemOut

CLIENT = "browser-aaaa-1111"
OTHER = "browser-bbbb-2222"


@pytest.fixture()
def db(monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    # No ticker table / network: a pick resolves to itself.
    monkeypatch.setattr(tracked_news, "_resolve_picks", lambda db_, picks, market: [
        {"name": p["name"], "symbol": p.get("symbol", ""), "exchange": p.get("exchange", ""),
         "market": p.get("market") or "INDIA", "aliases": [], "verified": True} for p in picks
    ])
    tracked_news._resolved.clear()
    yield session
    session.close()


def pick(name, symbol, exchange="NSE", market="INDIA"):
    return {"name": name, "symbol": symbol, "exchange": exchange, "market": market}


def test_client_id_is_validated():
    assert tracked_news.valid_client(CLIENT) == CLIENT
    for bad in ("", "short", "has space in it", "x" * 65, "semi;colon-1234"):
        with pytest.raises(ValueError):
            tracked_news.valid_client(bad)


def test_preferred_list_is_per_browser_idempotent_and_capped(db, monkeypatch):
    a = tracked_news.add_preferred(db, CLIENT, pick("Infosys", "INFY"))
    again = tracked_news.add_preferred(db, CLIENT, pick("Infosys", "INFY"))
    assert a.id == again.id
    assert tracked_news.list_preferred(db, OTHER) == []
    # Another browser cannot remove it.
    assert tracked_news.remove_preferred(db, OTHER, a.id) is False
    assert len(tracked_news.list_preferred(db, CLIENT)) == 1

    monkeypatch.setattr(tracked_news, "MAX_PREFERRED", 3)
    tracked_news.add_preferred(db, CLIENT, pick("TCS", "TCS"))
    tracked_news.add_preferred(db, CLIENT, pick("Wipro", "WIPRO"))
    with pytest.raises(ValueError):
        tracked_news.add_preferred(db, CLIENT, pick("HCL Technologies", "HCLTECH"))
    assert tracked_news.remove_preferred(db, CLIENT, a.id) is True
    assert {s.symbol for s in tracked_news.list_preferred(db, CLIENT)} == {"TCS", "WIPRO"}


def test_views_build_their_focus(db):
    db.add(WatchlistItem(symbol="RELIANCE.NS", exchange="NSE", company_name="Reliance Industries", market="INDIA"))
    db.add(WatchlistItem(symbol="NVDA", exchange="NASDAQ", company_name="NVIDIA", market="US"))
    db.commit()
    stock_view, focus = tracked_news.view_focus(db, "tracked")
    assert stock_view
    assert {(c["symbol"], c["exchange"]) for c in focus["companies"]} == {("RELIANCE", "NSE"), ("NVDA", "NASDAQ")}

    # Preferred: empty list (or a bad id) has no focus, so the section is empty.
    assert tracked_news.view_focus(db, "preferred", CLIENT) == (True, None)
    assert tracked_news.view_focus(db, "preferred", "bad") == (True, None)
    tracked_news.add_preferred(db, CLIENT, pick("Infosys", "INFY"))
    _, focus = tracked_news.view_focus(db, "preferred", CLIENT)
    assert [c["name"] for c in focus["companies"]] == ["Infosys"]

    assert tracked_news.view_focus(db, "generic") == (False, None)


def test_refresh_covers_watchlist_and_every_browser_once(db):
    db.add(WatchlistItem(symbol="INFY.NS", exchange="NSE", company_name="Infosys", market="INDIA"))
    db.commit()
    tracked_news.add_preferred(db, CLIENT, pick("Infosys", "INFY"))
    tracked_news.add_preferred(db, OTHER, pick("TCS", "TCS"))
    tracked_news.add_preferred(db, OTHER, pick("Infosys", "INFY"))
    picks = tracked_news._all_followed_picks(db)
    assert sorted(p["symbol"] for p in picks) == ["INFY", "TCS"]


def card(id_, title, hours):
    return FeedItemOut(
        id=id_, kind="news", title=title, brief="", source_name="Wire", market="INDIA",
        published_at=datetime(2026, 12, 8, hours), tickers=[], impact="", url="",
    )


def test_duplicate_titles_across_publishers_appear_once():
    items = [
        card(1, "Infosys wins $1 billion deal from European bank - Moneycontrol", 9),
        card(2, "Infosys wins $1 billion deal from European bank | Economic Times", 11),
        card(3, "Infosys shares rise after deal win - Livemint", 10),
        card(4, "Short - X", 8),
    ]
    kept = routes._drop_duplicate_titles(items)
    assert [i.id for i in kept] == [2, 3, 4]


def test_strict_focus_ignores_passing_mentions_in_the_body(db):
    from app.models import NewsItem
    from app.news_assistant import filter_items

    sap = {"name": "SAP SE", "symbol": "SAP", "exchange": "NYSE", "market": "US", "aliases": ["SAP"], "verified": True}
    about = NewsItem(source_key="t", source_name="T", url="https://e.com/1", market="US", content_hash="1",
                     title="SAP grew its cloud backlog by 26%", body="")
    mention = NewsItem(source_key="t", source_name="T", url="https://e.com/2", market="US", content_hash="2",
                       title="Two reasons CoreWeave stocks are falling", body="Peers such as SAP and Oracle also fell.")
    db.add_all([about, mention])
    db.commit()
    loose = {"companies": [sap], "topics": [], "publishers": []}
    assert {i.id for i in filter_items(db, [about, mention], loose)} == {about.id, mention.id}
    strict = {**loose, "strict": True}
    assert [i.id for i in filter_items(db, [about, mention], strict)] == [about.id]
