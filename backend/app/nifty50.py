"""Nifty 50 constituent snapshot used by the dedicated Nifty 50 news division.

Index membership changes periodically. This is a dated snapshot kept in code
(deliberately simple and reviewable); update the list when NSE rebalances the
index. Symbols missing from the main ticker master are seeded automatically.
"""

from __future__ import annotations

import re

SNAPSHOT = "2026-11-23"

# (symbol, company name, aliases)
NIFTY50: list[tuple[str, str, list[str]]] = [
    ("ADANIENT", "Adani Enterprises", ["adani enterprises", "adani ent"]),
    ("ADANIPORTS", "Adani Ports", ["adani ports", "adani port"]),
    ("APOLLOHOSP", "Apollo Hospitals", ["apollo hospitals", "apollo hosp"]),
    ("ASIANPAINT", "Asian Paints", ["asian paints"]),
    ("AXISBANK", "Axis Bank", ["axis bank"]),
    ("BAJAJ-AUTO", "Bajaj Auto", ["bajaj auto"]),
    ("BAJFINANCE", "Bajaj Finance", ["bajaj finance"]),
    ("BAJAJFINSV", "Bajaj Finserv", ["bajaj finserv"]),
    ("BEL", "Bharat Electronics", ["bharat electronics", "bel"]),
    ("BHARTIARTL", "Bharti Airtel", ["bharti airtel", "airtel"]),
    ("CIPLA", "Cipla", ["cipla"]),
    ("COALINDIA", "Coal India", ["coal india"]),
    ("DRREDDY", "Dr Reddy's Laboratories", ["dr reddy", "dr reddys", "dr reddy's"]),
    ("EICHERMOT", "Eicher Motors", ["eicher motors", "royal enfield"]),
    ("ETERNAL", "Eternal (Zomato)", ["eternal", "zomato"]),
    ("GRASIM", "Grasim Industries", ["grasim"]),
    ("HCLTECH", "HCL Technologies", ["hcl tech", "hcl technologies"]),
    ("HDFCBANK", "HDFC Bank", ["hdfc bank"]),
    ("HDFCLIFE", "HDFC Life Insurance", ["hdfc life"]),
    ("HEROMOTOCO", "Hero MotoCorp", ["hero motocorp", "hero honda"]),
    ("HINDALCO", "Hindalco Industries", ["hindalco"]),
    ("HINDUNILVR", "Hindustan Unilever", ["hindustan unilever", "hul"]),
    ("ICICIBANK", "ICICI Bank", ["icici bank"]),
    ("INDUSINDBK", "IndusInd Bank", ["indusind bank"]),
    ("INFY", "Infosys", ["infosys", "infy"]),
    ("ITC", "ITC", ["itc ltd", "itc limited"]),
    ("JIOFIN", "Jio Financial Services", ["jio financial", "jiofin"]),
    ("JSWSTEEL", "JSW Steel", ["jsw steel"]),
    ("KOTAKBANK", "Kotak Mahindra Bank", ["kotak bank", "kotak mahindra"]),
    ("LT", "Larsen & Toubro", ["larsen and toubro", "larsen & toubro", "l&t"]),
    ("M&M", "Mahindra & Mahindra", ["mahindra and mahindra", "mahindra & mahindra", "m&m"]),
    ("MARUTI", "Maruti Suzuki", ["maruti suzuki", "maruti"]),
    ("MAXHEALTH", "Max Healthcare", ["max healthcare", "max health"]),
    ("NESTLEIND", "Nestle India", ["nestle india", "nestle"]),
    ("NTPC", "NTPC", ["ntpc"]),
    ("ONGC", "Oil and Natural Gas Corporation", ["ongc", "oil and natural gas"]),
    ("POWERGRID", "Power Grid Corporation", ["power grid", "powergrid"]),
    ("RELIANCE", "Reliance Industries", ["reliance industries", "reliance", "ril"]),
    ("SBILIFE", "SBI Life Insurance", ["sbi life"]),
    ("SBIN", "State Bank of India", ["state bank of india", "sbi"]),
    ("SHRIRAMFIN", "Shriram Finance", ["shriram finance", "shriram transport"]),
    ("SUNPHARMA", "Sun Pharmaceutical", ["sun pharma", "sun pharmaceutical"]),
    ("TATACONSUM", "Tata Consumer Products", ["tata consumer", "tata consumer products"]),
    ("TATAMOTORS", "Tata Motors", ["tata motors"]),
    ("TATASTEEL", "Tata Steel", ["tata steel"]),
    ("TCS", "Tata Consultancy Services", ["tata consultancy", "tcs"]),
    ("TECHM", "Tech Mahindra", ["tech mahindra"]),
    ("TITAN", "Titan Company", ["titan company", "titan"]),
    ("TRENT", "Trent", ["trent ltd", "trent limited"]),
    ("ULTRACEMCO", "UltraTech Cement", ["ultratech cement", "ultratech"]),
]

NIFTY50_SYMBOLS = frozenset(symbol for symbol, _, _ in NIFTY50)
NIFTY50_NAMES = tuple(name for _, name, _ in NIFTY50)


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


# Match on word boundaries so "ITC" does not fire inside "kitchen".
_ALIAS_PATTERNS = [
    re.compile(r"(?<![a-z0-9])" + re.escape(_normalise(alias)) + r"(?![a-z0-9])")
    for _, _, aliases in NIFTY50
    for alias in aliases
    if alias
]


def matches_nifty50(text: str) -> bool:
    """True when the text mentions a Nifty 50 constituent by name or alias."""
    normalised = _normalise(text)
    if not normalised:
        return False
    return any(pattern.search(normalised) for pattern in _ALIAS_PATTERNS)


def is_nifty_symbol(symbol: str, exchange: str = "NSE") -> bool:
    return (exchange or "").upper() == "NSE" and (symbol or "").upper() in NIFTY50_SYMBOLS
