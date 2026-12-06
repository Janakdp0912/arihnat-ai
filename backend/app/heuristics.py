"""Rating vocabulary used to parse what a brokerage report states.

These lists never judge a story. They only map a rating the AI has already
extracted ("Overweight", "Reduce"...) to buy / sell / hold, and strip broker
names before company matching so "Morgan Stanley upgrades X" does not link
Morgan Stanley itself. All sentiment, impact and ranking come from the AI.
"""

from __future__ import annotations

BUY_WORDS = ["strong buy", "buy", "overweight", "outperform", "add", "accumulate", "positive", "constructive", "attractive"]
SELL_WORDS = ["strong sell", "sell", "underweight", "underperform", "reduce", "avoid", "negative", "unattractive"]
HOLD_WORDS = ["hold", "neutral", "equal weight", "equal-weight", "market perform", "accumulate"]

KNOWN_BROKERS = [
    "motilal oswal", "hdfc securities", "icici securities", "icici direct", "kotak securities",
    "nuvama", "edelweiss", "jefferies", "clsa", "nomura", "morgan stanley", "goldman sachs",
    "jpmorgan", "j.p. morgan", "bank of america", "bofa", "ubs", "citi", "citigroup", "barclays",
    "bernstein", "evercore isi", "piper sandler", "raymond james", "macquarie", "hsbc", "axis securities",
    "emkay", "jm financial", "prabhudas lilladher", "sharekhan", "antique", "dolat", "systematix",
]
