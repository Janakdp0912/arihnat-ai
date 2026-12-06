from app.nifty50 import NIFTY50, NIFTY50_SYMBOLS, is_nifty_symbol, matches_nifty50


def test_snapshot_has_exactly_fifty_unique_symbols():
    assert len(NIFTY50) == 50
    assert len(NIFTY50_SYMBOLS) == 50
    assert all(symbol for symbol, _, _ in NIFTY50)


def test_matches_company_names_and_aliases():
    assert matches_nifty50("Reliance Industries reports Q2 results")
    assert matches_nifty50("HDFC Bank raises deposit rates")
    assert matches_nifty50("Zomato shares jump after results")
    assert matches_nifty50("L&T wins a new order")


def test_short_names_do_not_match_inside_unrelated_words():
    assert not matches_nifty50("The kitchen appliance market grew")
    assert not matches_nifty50("A routine compliance update")


def test_exchange_qualified_check():
    assert is_nifty_symbol("RELIANCE", "NSE")
    assert is_nifty_symbol("TCS")
    assert not is_nifty_symbol("RELIANCE", "BSE")
    assert not is_nifty_symbol("AAPL", "NASDAQ")
