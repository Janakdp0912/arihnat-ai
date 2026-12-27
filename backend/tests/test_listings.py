from app.quotes import indian_first


def listing(symbol, exchange, name="Infosys Limited"):
    return {"symbol": symbol, "ticker": symbol, "exchange": exchange, "company_name": name, "market": "GLOBAL"}


def test_indian_listing_replaces_the_foreign_ones():
    found = indian_first([
        listing("INFY", "NYSE"), listing("INFY.BO", "Bombay"), listing("INFY.NS", "NSE"),
        listing("INFY.BA", "Buenos Aires"), listing("NVDA", "NASDAQ", "NVIDIA Corporation"),
    ])
    assert [(x["symbol"], x["exchange"]) for x in found] == [
        ("INFY.NS", "NSE"), ("INFY.BO", "BSE"), ("NVDA", "NASDAQ")]
    assert found[1]["ticker"] == "INFY" and found[1]["market"] == "INDIA"
