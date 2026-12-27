from datetime import datetime

from app.factcheck import Checker

SOURCE = Checker(
    "Order worth Rs 524,273,074 won. Rs1,060 crore issue in FY 2022-23. Window shut for "
    "forty-eight hours after results for 31122026. Holding 1,61,86,6 10 shares (24.18%).",
    datetime(2026, 12, 27, 18, 53),
)


def test_real_figures_pass_in_the_forms_they_are_written():
    for text in (
        "The order is about ₹52.4 crore.", "It is a 524 million rupee order.",
        "The Rs1,060 crore issue dates from 2023.", "The window stays shut for 48 hours.",
        "Results are for 31 December 2026.", "The holding is 1,61,86,610 shares, or 24.2%.",
        "Filed on 27 December [1].", "The shares are near a 52-week high and the Nifty 50 fell.",
    ):
        assert SOURCE.unsupported(text) == [], text


def test_invented_figures_are_caught():
    for text in ("The order is ₹80 crore.", "Profit rose 37%.", "The order is ₹52.4 lakh."):
        assert SOURCE.unsupported(text), text


def test_only_the_bad_sentence_is_removed():
    text = "Mr. Rao won a Rs. 52.4 crore order. Profit will rise 37%. Work starts soon."
    assert SOURCE.clean(text, "test") == "Mr. Rao won a Rs. 52.4 crore order. Work starts soon."
    assert SOURCE.clean("- Order: ₹52.4 crore\n- Margin: 19%", "test") == "- Order: ₹52.4 crore"
    assert SOURCE.clean("Margin is 19%.", "test") == ""
    assert SOURCE.clean("Nothing to check here.", "test") == "Nothing to check here."


def test_figures_stated_in_lakhs_match_crore():
    table = Checker("Statement of results (Rs in Lakhs). Revenue 5,240.00")
    assert table.unsupported("Revenue was ₹52.4 crore.") == []


def test_a_unit_after_a_range_covers_both_ends():
    source = Checker("Capex of Rs 1,200 crore to Rs 1,400 crore.")
    assert source.unsupported("A Rs 1,200-1,400 crore capex cycle.") == []
    assert source.unsupported("A Rs 900-1,400 crore capex cycle.") == ["900"]
