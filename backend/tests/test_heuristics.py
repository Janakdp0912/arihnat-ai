from app.llm import _extract_json
from app.pipeline import _without_broker_names


def test_broker_names_are_stripped_before_resolution():
    cleaned = _without_broker_names("Morgan Stanley upgrades Reliance Industries to Overweight")
    assert "morgan stanley" not in cleaned.lower()
    assert "reliance industries" in cleaned.lower()


def test_json_extraction_from_fenced_text():
    assert _extract_json('```json\n{"rankings": []}\n```') == {"rankings": []}


def test_yahoo_symbol_mapping():
    from app.analytics import yahoo_symbol

    assert yahoo_symbol("RELIANCE", "NSE") == "RELIANCE.NS"
    assert yahoo_symbol("AAPL", "NASDAQ") == "AAPL"


def test_rsi_extremes():
    from app.analytics import _rsi

    assert _rsi([float(i) for i in range(1, 25)]) == 100.0
    assert _rsi([float(i) for i in range(24, 0, -1)]) == 0.0
