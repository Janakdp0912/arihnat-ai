"""Likely price impact of a story, as rated by the AI.

There is no formula and no percentage here: the AI rates each story's likely
impact on the stock as high, medium or low, and these helpers only pick the
strongest rating among a story's (or a stock's) AI signals. A story the AI has
not read yet has no impact ("").
"""

from __future__ import annotations

IMPACTS = ("high", "medium", "low")
_RANK = {"high": 3, "medium": 2, "low": 1}


def clean_impact(value) -> str:
    text = str(value or "").strip().lower()
    if text in ("moderate", "med"):
        text = "medium"
    return text if text in _RANK else ""


def impact_rank(label: str) -> int:
    """Sort key: high 3, medium 2, low 1, unrated 0."""
    return _RANK.get(clean_impact(label), 0)


def impact_of(signals: list[dict]) -> str:
    """The strongest AI impact among signals (stored as ``materiality``)."""
    best = max((impact_rank(s.get("materiality", "")) for s in signals), default=0)
    return {3: "high", 2: "medium", 1: "low"}.get(best, "")


def net_direction(signals: list[dict]) -> str:
    ups = sum(1 for s in signals if s.get("direction") == "up")
    downs = sum(1 for s in signals if s.get("direction") == "down")
    if ups > downs:
        return "up"
    if downs > ups:
        return "down"
    return "mixed"
