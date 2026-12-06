"""Ticker master and company-name -> symbol resolution.

This is deliberately a plain Python table for the MVP. Swap it for a proper
reference-data feed (NSE bhavcopy, SEC ticker file, paid master) later.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Ticker
from .nifty50 import NIFTY50

# (symbol, exchange, company name, aliases, sector)
UNIVERSE: list[tuple[str, str, str, list[str], str]] = [
    # ---------- India (NSE) ----------
    ("RELIANCE", "NSE", "Reliance Industries", ["reliance industries", "ril", "reliance"], "Energy"),
    ("TCS", "NSE", "Tata Consultancy Services", ["tata consultancy", "tcs"], "IT"),
    ("HDFCBANK", "NSE", "HDFC Bank", ["hdfc bank"], "Banking"),
    ("INFOSYS", "NSE", "Infosys", ["infosys", "infy"], "IT"),
    ("ICICIBANK", "NSE", "ICICI Bank", ["icici bank"], "Banking"),
    ("BHARTIARTL", "NSE", "Bharti Airtel", ["airtel", "bharti airtel"], "Telecom"),
    ("SBIN", "NSE", "State Bank of India", ["state bank of india", "sbi"], "Banking"),
    ("LICI", "NSE", "Life Insurance Corporation", ["lic", "life insurance corporation"], "Insurance"),
    ("HINDUNILVR", "NSE", "Hindustan Unilever", ["hindustan unilever", "hul"], "FMCG"),
    ("ITC", "NSE", "ITC", ["itc ltd", "itc limited"], "FMCG"),
    ("KOTAKBANK", "NSE", "Kotak Mahindra Bank", ["kotak bank", "kotak mahindra"], "Banking"),
    ("LT", "NSE", "Larsen & Toubro", ["larsen and toubro", "l&t", "l t"], "Capital Goods"),
    ("M&M", "NSE", "Mahindra & Mahindra", ["mahindra and mahindra", "mahindra & mahindra", "m&m"], "Auto"),
    ("AXISBANK", "NSE", "Axis Bank", ["axis bank"], "Banking"),
    ("ASIANPAINT", "NSE", "Asian Paints", ["asian paints"], "Consumer"),
    ("MARUTI", "NSE", "Maruti Suzuki", ["maruti suzuki"], "Auto"),
    ("TITAN", "NSE", "Titan Company", ["titan company", "tanishq"], "Consumer"),
    ("SUNPHARMA", "NSE", "Sun Pharmaceutical", ["sun pharma"], "Pharma"),
    ("BAJFINANCE", "NSE", "Bajaj Finance", ["bajaj finance"], "Finance"),
    ("WIPRO", "NSE", "Wipro", ["wipro"], "IT"),
    ("HCLTECH", "NSE", "HCL Technologies", ["hcl tech", "hcl technologies"], "IT"),
    ("NESTLEIND", "NSE", "Nestle India", ["nestle india"], "FMCG"),
    ("TATAMOTORS", "NSE", "Tata Motors", ["tata motors"], "Auto"),
    ("ULTRACEMCO", "NSE", "UltraTech Cement", ["ultratech cement"], "Cement"),
    ("POWERGRID", "NSE", "Power Grid Corporation", ["power grid"], "Power"),
    ("ADANIPORTS", "NSE", "Adani Ports", ["adani ports"], "Infrastructure"),
    ("TECHM", "NSE", "Tech Mahindra", ["tech mahindra"], "IT"),
    ("TATASTEEL", "NSE", "Tata Steel", ["tata steel"], "Metals"),
    ("ONGC", "NSE", "Oil and Natural Gas Corporation", ["ongc"], "Energy"),
    ("COALINDIA", "NSE", "Coal India", ["coal india"], "Mining"),
    ("BPCL", "NSE", "Bharat Petroleum", ["bharat petroleum", "bpcl"], "Energy"),
    ("HINDALCO", "NSE", "Hindalco Industries", ["hindalco"], "Metals"),
    ("JSWSTEEL", "NSE", "JSW Steel", ["jsw steel"], "Metals"),
    ("DRREDDY", "NSE", "Dr Reddy's Laboratories", ["dr reddy", "dr reddys"], "Pharma"),
    ("CIPLA", "NSE", "Cipla", ["cipla"], "Pharma"),
    ("DIVISLAB", "NSE", "Divi's Laboratories", ["divis lab", "divis labs"], "Pharma"),
    ("EICHERMOT", "NSE", "Eicher Motors", ["eicher motors", "royal enfield"], "Auto"),
    ("HEROMOTOCO", "NSE", "Hero MotoCorp", ["hero motocorp", "hero honda"], "Auto"),
    ("GRASIM", "NSE", "Grasim Industries", ["grasim"], "Textiles"),
    ("INDUSINDBK", "NSE", "IndusInd Bank", ["indusind bank"], "Banking"),
    ("FEDERALBNK", "NSE", "Federal Bank", ["federal bank"], "Banking"),
    ("BANKBARODA", "NSE", "Bank of Baroda", ["bank of baroda", "bob"], "Banking"),
    ("PNB", "NSE", "Punjab National Bank", ["punjab national bank"], "Banking"),
    ("BSE", "NSE", "BSE", ["bombay stock exchange", "bse ltd"], "Exchange"),
    ("NUVAMA", "NSE", "Nuvama Wealth Management", ["nuvama", "edelweiss wealth"], "Finance"),
    ("ETERNAL", "NSE", "Eternal (Zomato)", ["zomato", "eternal ltd"], "Internet"),
    ("SWIGGY", "NSE", "Swiggy", ["swiggy"], "Internet"),
    ("IRCTC", "NSE", "Indian Railways Catering", ["irctc"], "Travel"),
    ("HAL", "NSE", "Hindustan Aeronautics", ["hindustan aeronautics", "hal"], "Defence"),
    ("BEL", "NSE", "Bharat Electronics", ["bharat electronics", "bel"], "Defence"),
    ("DMART", "NSE", "Avenue Supermarts", ["dmart", "avenue supermarts"], "Retail"),
    ("POLYCAB", "NSE", "Polycab India", ["polycab"], "Capital Goods"),
    ("SOMANYCERA", "NSE", "Somany Ceramics", ["somany ceramics"], "Building Materials"),

    # ---------- US ----------
    ("AAPL", "NASDAQ", "Apple", ["apple inc", "apple"], "Technology"),
    ("MSFT", "NASDAQ", "Microsoft", ["microsoft corp", "microsoft"], "Technology"),
    ("NVDA", "NASDAQ", "Nvidia", ["nvidia corp", "nvidia"], "Semiconductors"),
    ("GOOGL", "NASDAQ", "Alphabet", ["alphabet", "google"], "Internet"),
    ("AMZN", "NASDAQ", "Amazon", ["amazon com", "amazon"], "Internet"),
    ("META", "NASDAQ", "Meta Platforms", ["meta platforms", "facebook"], "Internet"),
    ("TSLA", "NASDAQ", "Tesla", ["tesla inc", "tesla"], "Auto"),
    ("JPM", "NYSE", "JPMorgan Chase", ["jpmorgan chase", "jpmorgan"], "Banking"),
    ("GS", "NYSE", "Goldman Sachs", ["goldman sachs", "goldman"], "Banking"),
    ("MS", "NYSE", "Morgan Stanley", ["morgan stanley"], "Banking"),
    ("BAC", "NYSE", "Bank of America", ["bank of america", "bofa"], "Banking"),
    ("C", "NYSE", "Citigroup", ["citigroup", "citi group"], "Banking"),
    ("WFC", "NYSE", "Wells Fargo", ["wells fargo"], "Banking"),
    ("V", "NYSE", "Visa", ["visa inc"], "Payments"),
    ("MA", "NYSE", "Mastercard", ["mastercard"], "Payments"),
    ("UNH", "NYSE", "UnitedHealth Group", ["unitedhealth", "united health"], "Healthcare"),
    ("JNJ", "NYSE", "Johnson & Johnson", ["johnson and johnson", "jnj"], "Pharma"),
    ("LLY", "NYSE", "Eli Lilly", ["eli lilly", "lilly"], "Pharma"),
    ("PFE", "NYSE", "Pfizer", ["pfizer"], "Pharma"),
    ("XOM", "NYSE", "Exxon Mobil", ["exxon mobil", "exxon"], "Energy"),
    ("CVX", "NYSE", "Chevron", ["chevron corp", "chevron"], "Energy"),
    ("COST", "NASDAQ", "Costco", ["costco wholesale", "costco"], "Retail"),
    ("WMT", "NYSE", "Walmart", ["walmart stores", "walmart"], "Retail"),
    ("HD", "NYSE", "Home Depot", ["home depot"], "Retail"),
    ("PG", "NYSE", "Procter & Gamble", ["procter and gamble", "p&g"], "FMCG"),
    ("KO", "NYSE", "Coca-Cola", ["coca cola", "coca-cola"], "Beverages"),
    ("PEP", "NASDAQ", "PepsiCo", ["pepsico", "pepsi"], "Beverages"),
    ("DIS", "NYSE", "Walt Disney", ["walt disney", "disney"], "Media"),
    ("NFLX", "NASDAQ", "Netflix", ["netflix inc", "netflix"], "Media"),
    ("AMD", "NASDAQ", "Advanced Micro Devices", ["advanced micro devices", "amd"], "Semiconductors"),
    ("INTC", "NASDAQ", "Intel", ["intel corp", "intel"], "Semiconductors"),
    ("AVGO", "NASDAQ", "Broadcom", ["broadcom inc", "broadcom"], "Semiconductors"),
    ("TSM", "NYSE", "Taiwan Semiconductor", ["taiwan semiconductor", "tsmc"], "Semiconductors"),
    ("MU", "NASDAQ", "Micron Technology", ["micron technology", "micron"], "Semiconductors"),
    ("CRM", "NYSE", "Salesforce", ["salesforce com", "salesforce"], "Software"),
    ("ORCL", "NYSE", "Oracle", ["oracle corp", "oracle"], "Software"),
    ("ADBE", "NASDAQ", "Adobe", ["adobe inc", "adobe"], "Software"),
    ("QCOM", "NASDAQ", "Qualcomm", ["qualcomm inc", "qualcomm"], "Semiconductors"),
    ("BA", "NYSE", "Boeing", ["boeing co", "boeing"], "Aerospace"),
    ("CAT", "NYSE", "Caterpillar", ["caterpillar inc", "caterpillar"], "Industrials"),
    ("GE", "NYSE", "GE Aerospace", ["ge aerospace", "general electric"], "Aerospace"),
    ("UBER", "NYSE", "Uber Technologies", ["uber technologies", "uber"], "Internet"),
    ("ABNB", "NASDAQ", "Airbnb", ["airbnb inc", "airbnb"], "Internet"),
    ("PLTR", "NASDAQ", "Palantir", ["palantir technologies", "palantir"], "Software"),
    ("COIN", "NASDAQ", "Coinbase", ["coinbase global", "coinbase"], "Crypto"),
    ("HOOD", "NASDAQ", "Robinhood", ["robinhood markets", "robinhood"], "Fintech"),
    ("SHOP", "NYSE", "Shopify", ["shopify inc", "shopify"], "Software"),
]


def seed_tickers(db: Session) -> int:
    existing = {(t.symbol, t.exchange) for t in db.execute(select(Ticker)).scalars()}
    added = 0
    for symbol, exchange, name, aliases, sector in UNIVERSE:
        if (symbol, exchange) in existing:
            continue
        db.add(
            Ticker(
                symbol=symbol,
                exchange=exchange,
                company_name=name,
                market="INDIA" if exchange in ("NSE", "BSE") else "US",
                aliases=aliases,
                sector=sector,
            )
        )
        added += 1
    db.commit()
    return added


def seed_nifty50(db: Session) -> int:
    """Ensure every Nifty 50 constituent exists in the ticker master."""
    existing = {(t.symbol, t.exchange) for t in db.execute(select(Ticker)).scalars()}
    added = 0
    for symbol, name, aliases in NIFTY50:
        if (symbol, "NSE") in existing:
            continue
        db.add(Ticker(
            symbol=symbol,
            exchange="NSE",
            company_name=name,
            market="INDIA",
            aliases=aliases,
            sector="Nifty 50",
        ))
        added += 1
    db.commit()
    return added


def _word_hit(text: str, term: str) -> bool:
    pattern = r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])"
    return re.search(pattern, text) is not None


# Symbols that are also common market vocabulary; require a company alias instead.
AMBIGUOUS_SYMBOLS = {"BSE"}


#: NSE symbols that are also everyday finance words; never matched as symbols.
MASTER_STOP_SYMBOLS = {
    "IPO", "CEO", "GST", "RBI", "SEBI", "USD", "INR", "GDP", "AGM", "EPS", "FII", "DII", "NAV",
    "ETF", "CPI", "PSU", "FMCG", "NBFC", "OPEC", "NEWS", "INDIA", "BANK", "GOLD", "STOCK",
}

_index: dict = {"key": None, "rows": []}


def _pattern(term: str, case_sensitive: bool) -> re.Pattern:
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", flags)


def _master_terms(t: Ticker) -> tuple[re.Pattern | None, list[re.Pattern]]:
    """Strict matching for bulk-loaded NSE tickers (no fuzzy, no lower-case symbols)."""
    symbol_pattern = None
    if len(t.symbol) >= 3 and t.symbol not in MASTER_STOP_SYMBOLS and t.symbol not in AMBIGUOUS_SYMBOLS:
        symbol_pattern = _pattern(t.symbol, case_sensitive=True)  # "OIL" yes, "oil" no
    patterns = []
    names = {t.company_name, *(t.aliases or [])}
    for name in list(names):
        trimmed = re.sub(r"\s+india$", "", name, flags=re.I)
        if trimmed != name:
            names.add(trimmed)
    for name in names:
        words = name.split()
        if len(words) >= 2 and len(name) >= 6:
            patterns.append(_pattern(name, case_sensitive=False))
        elif len(words) == 1 and len(name) >= 5:
            patterns.append(_pattern(name, case_sensitive=True))  # "Trent", not "trent"
    return symbol_pattern, patterns


def _ticker_index(db: Session) -> list[tuple]:
    """Matching data for every ticker, rebuilt only when the table changes."""
    count, newest = db.execute(select(func.count(Ticker.id), func.max(Ticker.id))).one()
    key = (id(db.get_bind()), count, newest)
    if _index["key"] == key:
        return _index["rows"]
    rows = []
    for t in db.execute(select(Ticker)).scalars():
        origin = getattr(t, "origin", None) or "curated"
        if origin == "curated":
            aliases = [a.lower().strip() for a in [t.company_name, *(t.aliases or [])]]
            rows.append((t.id, t.market, origin, t.symbol.lower(), aliases, None, []))
        else:
            symbol_pattern, name_patterns = _master_terms(t)
            rows.append((t.id, t.market, origin, t.symbol, [], symbol_pattern, name_patterns))
    _index.update(key=key, rows=rows)
    return rows


def resolve_tickers(db: Session, text: str, market: str | None = None, max_results: int = 8) -> list[Ticker]:
    """Resolve company mentions in free text to known tickers.

    Curated tickers: exact symbol / alias matches first, then conservative
    fuzzy matching. Short US symbols only match via `$SYMBOL` or their full
    company name to avoid absurd false positives ("C", "V", "T", "GE").
    NSE master tickers: exact-case symbol or company name only.
    """
    if not text:
        return []
    lowered = text.lower()
    scored: list[tuple[int, str, int]] = []
    for ticker_id, ticker_market, origin, symbol, aliases, symbol_pattern, name_patterns in _ticker_index(db):
        if market and ticker_market != market:
            continue
        score = 0
        if origin != "curated":
            if symbol_pattern is not None and symbol_pattern.search(text):
                score = 3
            elif any(p.search(text) for p in name_patterns):
                score = 2
        else:
            if len(symbol) >= 3 and symbol.upper() not in AMBIGUOUS_SYMBOLS and _word_hit(lowered, symbol):
                score = 3
            elif len(symbol) <= 2 and re.search(r"\$" + re.escape(symbol) + r"\b", lowered):
                score = 3
            for a in aliases:
                if len(a) < 3:
                    continue
                if _word_hit(lowered, a):
                    score = max(score, 2)
                elif len(a) >= 6 and SequenceMatcher(None, a, lowered).ratio() >= 0.86:
                    score = max(score, 1)
        if score:
            scored.append((score, symbol.upper(), ticker_id))

    scored.sort(key=lambda row: (-row[0], row[1]))
    found = [db.get(Ticker, ticker_id) for _, _, ticker_id in scored[:max_results]]
    return [t for t in found if t is not None]
