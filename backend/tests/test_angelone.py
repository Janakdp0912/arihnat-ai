from app import angelone, quotes
from app.config import settings


def _setup(monkeypatch):
    for name, value in (("api_key", "k"), ("client_code", "c"), ("pin", "1"),
                        ("totp_secret", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")):
        monkeypatch.setattr(settings, f"angelone_{name}", value)
    monkeypatch.setattr(angelone, "_master", {("NSE", "SBIN-EQ"): "3045"})
    monkeypatch.setattr(angelone, "_ensure_master", lambda: None)
    monkeypatch.setattr(angelone, "_jwt", "")
    monkeypatch.setattr(angelone, "_login_failed_at", 0.0)
    monkeypatch.setattr(angelone, "MIN_GAP", 0)
    quotes._quote_cache.clear()


def test_totp_matches_rfc_vector():
    assert angelone.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", at=59) == "287082"


def test_indian_from_angelone_and_the_rest_from_yahoo(monkeypatch):
    _setup(monkeypatch)

    def post(path, body, jwt=""):
        if path == angelone.LOGIN_PATH:
            return 200, {"status": True, "data": {"jwtToken": "t"}}
        return 200, {"status": True, "data": {"fetched": [
            {"exchange": "NSE", "symbolToken": "3045", "ltp": 110, "close": 100}]}}

    monkeypatch.setattr(angelone, "_post", post)
    monkeypatch.setattr(quotes, "_fetch_quote", lambda s: {"price": 1, "source": "Yahoo"})
    out = quotes.quotes_for(["SBIN.NS", "AAPL"])
    assert out["SBIN.NS"]["source"] == "Angel One"
    assert out["SBIN.NS"]["change_percent"] == 10
    assert out["AAPL"]["source"] == "Yahoo"


def test_failed_login_falls_back_and_is_not_retried_at_once(monkeypatch):
    _setup(monkeypatch)
    calls = []

    def post(path, body, jwt=""):
        calls.append(path)
        return 200, {"status": False, "message": "Invalid totp"}

    monkeypatch.setattr(angelone, "_post", post)
    monkeypatch.setattr(quotes, "_fetch_quote", lambda s: {"price": 1, "source": "Yahoo"})
    assert quotes.quotes_for(["SBIN.NS"])["SBIN.NS"]["source"] == "Yahoo"
    quotes._quote_cache.clear()
    quotes.quotes_for(["SBIN.NS"])
    assert calls == [angelone.LOGIN_PATH]


def test_off_without_credentials(monkeypatch):
    monkeypatch.setattr(settings, "angelone_pin", "")
    assert angelone.quotes(["SBIN.NS"]) == {}


def test_angelone_quotes_expire_quickly_and_yahoo_ones_do_not(monkeypatch):
    now = 1000.0
    assert not quotes._warm((now - 5, {"source": "Angel One"}), now)
    assert quotes._warm((now - 1, {"source": "Angel One"}), now)
    assert quotes._warm((now - 5, {"source": "Yahoo"}), now)


def test_one_day_chart_keeps_only_the_latest_session(monkeypatch):
    from datetime import datetime

    from app import price_history

    rows = [(datetime(2026, 12, day, 9, minute), 1, 1, 1, price, 5)
            for day, minute, price in ((23, 15, 90), (24, 15, 100), (24, 16, 101))]
    monkeypatch.setattr(angelone, "candles", lambda *a: rows)
    monkeypatch.setattr(price_history, "quotes_for",
                        lambda s: {s[0]: {"price": 102, "previous_close": 100, "source": "Angel One"}})
    price_history._angel_cache.clear()
    out = price_history.price_history("SBIN", "NSE", "1d")
    assert [p["date"] for p in out["series"]] == ["09:15", "09:16"]
    assert (out["change_pct"], out["last_close"], out["live"]) == (2.0, 102, True)


def test_angel_only_never_asks_yahoo_for_a_price(monkeypatch):
    import yfinance

    from app import analytics, intraday, price_history, quotes
    from app.config import settings

    def forbidden(*args, **kwargs):
        raise AssertionError("Yahoo was asked for a price")

    monkeypatch.setattr(settings, "price_source", "angelone")
    monkeypatch.setattr(yfinance, "Ticker", forbidden)
    monkeypatch.setattr(yfinance, "download", forbidden)
    monkeypatch.setattr(angelone, "quotes", lambda symbols: {})
    monkeypatch.setattr(angelone, "candles", lambda *a, **k: None)
    for cache in (quotes._quote_cache, price_history._cache, price_history._angel_cache, intraday._cache):
        cache.clear()

    assert quotes.quotes_for(["AAPL", "TCS.NS"]) == {"AAPL": None, "TCS.NS": None}
    assert quotes.quote_for("AAPL") is None
    assert price_history.price_history("AAPL", "NASDAQ", "1y")["note"] == "No price: Angel One covers NSE and BSE only."
    assert price_history.price_history("TCS", "NSE", "max")["available"] is False
    assert price_history.key_levels("TCS", "NSE") == []
    assert analytics.price_analytics("TCS", "NSE")["available"] is False
    assert intraday.opening_range("AAPL", "NASDAQ")["available"] is False


def test_indices_and_full_history_come_from_angel(monkeypatch):
    assert angelone.instrument("^NSEI") == ("NSE", "99926000")
    day = __import__("datetime").datetime
    blocks = {0: [(day(2026, 1, 1), 1, 1, 1, 2.0, 1)], angelone.CHUNK_DAYS: [(day(2021, 1, 1), 1, 1, 1, 1.0, 1)]}
    monkeypatch.setattr(angelone, "candles", lambda s, i, d, until_days_ago=0: blocks.get(until_days_ago))
    assert [r[4] for r in angelone.all_daily_candles("TCS.NS")] == [1.0, 2.0]


def test_quote_time_is_the_last_trade_not_the_fetch():
    row = {"ltp": 10, "close": 9, "exchTradeTime": "24-Dec-2026 15:59:43", "52WeekHigh": 12, "52WeekLow": 8}
    quote = angelone._quote(row)
    assert quote["as_of"].isoformat() == "2026-12-24T10:29:43"
    assert (quote["week52_high"], quote["week52_low"]) == (12, 8)
    assert angelone._quote({**row, "exchTradeTime": "01-Jan-1970 05:30:00"})["as_of"] is None


def test_old_and_series_symbols_find_their_instrument(monkeypatch):
    monkeypatch.setattr(angelone, "_master", {("NSE", "INFY-EQ"): "1", ("NSE", "ABC-SM"): "2"})
    assert angelone.instrument("INFOSYS.NS") == ("NSE", "1")
    assert angelone.instrument("ABC-SM.NS") == ("NSE", "2")


def test_simultaneous_requests_share_one_angel_call(monkeypatch):
    import threading
    import time

    from app import quotes

    asked = []

    def slow(symbols):
        if symbols:
            asked.append(list(symbols))
            time.sleep(0.2)
        return {s: {"price": 1.0, "source": angelone.SOURCE} for s in symbols}

    monkeypatch.setattr(angelone, "quotes", slow)
    quotes._quote_cache.clear()
    threads = [threading.Thread(target=quotes.quotes_for, args=(["TCS.NS"],)) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert asked == [["TCS.NS"]]


def test_an_unadjusted_step_is_flagged(monkeypatch):
    from datetime import datetime

    from app import price_history

    rows = [(datetime(2026, 1, d), 1, 1, 1, close, 1) for d, close in ((1, 100.0), (2, 101.0), (5, 50.0), (6, 51.0))]
    monkeypatch.setattr(angelone, "candles", lambda *a, **k: rows)
    price_history._angel_cache.clear()
    out = price_history.price_history("ACME", "NSE", "1y")
    assert out["adjusted"] is False and "2026-01-05" in out["note"]


def test_session_ended_at_midnight_logs_in_again(monkeypatch):
    _setup(monkeypatch)
    monkeypatch.setattr(angelone, "_jwt", "yesterdays")
    used = []

    def post(path, body, jwt=""):
        if path == angelone.LOGIN_PATH:
            return 200, {"data": {"jwtToken": "todays"}}
        used.append(jwt)
        if jwt == "yesterdays":
            return 200, {"success": False, "message": "Invalid Token", "errorCode": ""}
        return 200, {"status": True, "data": ["ok"]}

    monkeypatch.setattr(angelone, "_post", post)
    assert angelone._call("/candles", {}) == ["ok"]
    assert used == ["yesterdays", "todays"]
