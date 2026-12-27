"""Which feed ranges include NSE exchange filings."""

from app.routes import _includes_nse


def test_nse_filings_only_in_live_session():
    assert _includes_nse("session") is True
    for value in ("today", "1d", "3d", "7d"):
        assert _includes_nse(value) is False


def test_signal_is_one_short_line():
    from app.pipeline import clean_signal, signal_for

    assert clean_signal("Buyback of up to ₹200 cr at ₹1,400.\n") == "Buyback of up to ₹200 cr at ₹1,400"
    long = clean_signal("word " * 60)
    assert len(long) <= 111 and long.endswith("…") and "\n" not in long
    # Older rankings have no signal: first sentence of the reasoning is used.
    assert signal_for("The board approved a buyback. The plan needs approval.") == "The board approved a buyback"
    assert signal_for("anything", "Stored signal") == "Stored signal"


def test_chat_questions_never_change_the_feed_focus():
    from app.news_assistant import _build_focus

    current = {"companies": [], "topics": ["results"], "publishers": [], "label": "results"}
    for intent in ("question", "general"):
        assert _build_focus(None, {"intent": intent, "companies": ["Tata Motors"]}, current, "ALL") is current


def test_filings_show_in_every_window_when_news_is_exchange_only(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "news_sources", "exchanges")
    for value in ("today", "1d", "3d", "7d", "session"):
        assert _includes_nse(value) is True
