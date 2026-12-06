from app.outlook import _clean

STORIES = [{"n": 1}, {"n": 2}]


def test_invented_citations_are_dropped():
    out = _clean({
        "outlook": "likely_up", "confidence": "medium", "summary": "s",
        "reasons": [{"text": "promoters bought shares", "sources": [1, 9, "x"]},
                    {"text": "no source", "sources": []}],
        "risk": "r",
    }, STORIES)
    assert out["outlook"] == "likely_up"
    assert out["reasons"] == [{"text": "promoters bought shares", "sources": [1]}]


def test_direction_without_evidence_becomes_unclear():
    out = _clean({"outlook": "likely_down", "reasons": [{"text": "t", "sources": [7]}]}, STORIES)
    assert out["outlook"] == "unclear"
    assert out["confidence"] == "low"


def test_bad_outlook_rejected():
    assert _clean({"outlook": "buy now"}, STORIES) is None
    assert _clean("not json", STORIES) is None


LEVELS = [
    {"key": "high_52w", "label": "52-week high", "price": 1600.0},
    {"key": "ma50", "label": "50-day average", "price": 1400.0},
]


def test_price_view_uses_only_real_levels():
    out = _clean({
        "outlook": "likely_up",
        "reasons": [{"text": "t", "sources": [1]}],
        "price_view": {"text": "Watch the high.", "watch": [
            {"level": "high_52w", "why": "a break above it would confirm strength"},
            {"level": "target_2000", "why": "invented"},
            {"level": "ma50", "why": ""},
        ]},
    }, STORIES, LEVELS)
    assert out["price_view"]["watch"] == [
        {"key": "high_52w", "label": "52-week high", "price": 1600.0,
         "why": "a break above it would confirm strength"},
    ]


def test_price_view_dropped_without_valid_levels():
    out = _clean({
        "outlook": "unclear", "price_view": {"text": "Target 2000", "watch": [{"level": "x", "why": "y"}]},
    }, STORIES, LEVELS)
    assert out["price_view"] == {"text": "", "watch": []}
