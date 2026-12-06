"""Feed cleaning: PostgreSQL rejects NUL bytes in text columns."""

from __future__ import annotations

from app.sources import _clean_text


def test_nul_bytes_are_stripped_from_strings():
    assert _clean_text("Blue Dart\x00 Express") == "Blue Dart Express"


def test_nested_items_are_cleaned():
    cleaned = _clean_text(
        {
            "title": "A\x00B",
            "body": ["x\x00", {"deep": "y\x00"}],
            "count": 3,
        }
    )
    assert cleaned == {"title": "AB", "body": ["x", {"deep": "y"}], "count": 3}


def test_clean_text_leaves_other_types_alone():
    assert _clean_text(None) is None
    assert _clean_text(42) == 42
