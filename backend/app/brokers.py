"""The only brokers whose reports and calls Arihant Desk collects and shows.

Chosen by the user. Everything that fetches, reads or lists broker research
goes through this list; rows from other brokers stay in the database, unseen.
"""

from __future__ import annotations

import re

#: Display names as they are stored on reports.
ALLOWED_NAMES: tuple[str, ...] = (
    "Morgan Stanley", "Motilal Oswal", "JPMorgan", "Goldman Sachs", "HDFC Securities",
    "Axis Securities", "ICICI Securities", "Jefferies",
    "Kotak Securities", "Kotak Institutional Equities",
)

# Cheap test on a headline or text: could it be about one of these brokers?
# Deliberately loose; the broker the AI names is then checked strictly.
_MENTION = re.compile(
    r"(?<![a-z])(morgan stanley|motilal|mofsl|j\.? ?p\.? ?morgan|goldman|hdfc|axis|icici|"
    r"jefferies|kotak)(?![a-z])",
    re.I,
)


def allowed_broker(name: str) -> bool:
    """Is this broker name (any usual spelling) on the list?"""
    from .research.extract import canonical_broker

    key = (name or "").strip().casefold()
    if key in ("icici", "hdfc"):
        return True
    return canonical_broker(name) in ALLOWED_NAMES


def mentions_allowed(text: str) -> bool:
    return bool(_MENTION.search(text or ""))
