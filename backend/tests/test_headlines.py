from app.models import NewsItem, NewsSignal, Ticker
from app.routes import _focus_headlines


def story(title, source_key="bse_announcements", ticker_id=None, company=""):
    item = NewsItem(title=title, source_key=source_key)
    if ticker_id:
        item.signals = [NewsSignal(ticker_id=ticker_id, ticker=Ticker(company_name=company))]
    return item


def titles(rows):
    return [r.title for r in _focus_headlines(rows)]


def test_same_filing_on_both_exchanges_appears_once():
    rows = [
        story("Sirca Paints India Ltd: Resignation of a director"),
        story("Sirca Paints India Limited: Director resigns", "nse_announcements"),
        story("Spicejet Ltd: Intimation"),
    ]
    assert titles(rows) == [rows[0].title, rows[2].title]


def test_one_headline_per_stock_across_tags_and_names():
    rows = [
        story("Infosys wins a large deal", "moneycontrol", 1, "Infosys Limited"),
        story("Infosys Ltd: Board meeting outcome"),
        story("Infosys shares in focus", "economic_times", 1, "Infosys Limited"),
        story("Wipro Ltd: Buyback"),
        story("TCS Ltd: Dividend"),
        story("HCL Ltd: Results"),
    ]
    assert titles(rows) == [rows[0].title, rows[3].title, rows[4].title]


def test_repeated_title_without_a_stock_appears_once():
    rows = [story("Markets close higher - Mint", "mint"), story("Markets close higher | ET", "economic_times")]
    assert titles(rows) == [rows[0].title]
