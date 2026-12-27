"""Number check: AI text may only contain figures that are in its source.

A sentence with a figure that cannot be found in the source is removed. Units
(lakh, crore, million ...), tables stated "in lakhs", dates and ordinary
rounding are understood.

What it does NOT do: judge whether a real figure is used correctly, or check
names and claims made without numbers.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime

log = logging.getLogger(__name__)

_SCALES = {
    "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5,
    "million": 1e6, "mn": 1e6, "crore": 1e7, "crores": 1e7, "cr": 1e7,
    "billion": 1e9, "bn": 1e9,
}
_UNIT = "|".join(sorted(_SCALES, key=len, reverse=True))
# Not preceded by a letter or digit, so FY27, Q3 and H1 are names, not figures.
_NUMBER = re.compile(
    rf"(?<![A-Za-z0-9_.])(?<!\d,)(\d[\d,]*(?:\.\d+)?)((?:\s*(?:{_UNIT})\b)*)", re.I)
#: "1,200-1,400 crore": the unit belongs to both ends of the range.
_RANGE = re.compile(
    rf"(\d[\d,]*(?:\.\d+)?)(\s*(?:-|–|to)\s*)(\d[\d,]*(?:\.\d+)?)((?:\s*(?:{_UNIT})\b)+)", re.I)
#: Numbers that are part of a name, a list marker or a story citation.
_NOT_FIGURES = re.compile(
    r"\b52[- ]?week\b|\bnifty ?(?:next ?)?(?:50|100|200|500)\b|\bs&p ?500\b|\bbse ?(?:100|200|500)\b"
    r"|\[\d+\]|^\s*\d+[.)]\s", re.I | re.M)
_TABLE_UNIT = re.compile(rf"(?:\bin|₹|\brs\.?)\s*(?:of\s+)?({_UNIT})\b", re.I)
_DOTTED_DATE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4}|\d{2})\b")
# Exchange forms write 31 December 2026 as 31122026.
_PACKED_DATE = re.compile(r"(?<![\d,.])(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2])(20\d\d)(?![\d,]|\.\d)")
# A table cell can wrap inside a number: "1,61,86,6 10".
_WRAPPED = re.compile(r"(,\d{0,2}) (\d{1,3})(?![\d,])")
_YEAR_RANGE = re.compile(r"\b(20)(\d\d)\s*[-–]\s*(\d\d)\b")
_ABBREVIATION = re.compile(r"\b(Mr|Mrs|Ms|Dr|Ltd|No|Rs|Re|Co|Inc|St|vs|approx|w\.e\.f)\.", re.I)
_ONES = ("one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
         "fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_WORD_NUMBER = re.compile(
    rf"\b(?:({'|'.join(_TENS)})(?:[- ]({'|'.join(_ONES[:9])}))?|({'|'.join(_ONES)}))\b", re.I)


def _digits_for_words(text: str) -> str:
    """Filings often write "forty eight hours" or "two plants"."""
    def number(m):
        if m[3]:
            return f" {_ONES.index(m[3].lower()) + 1} "
        units = _ONES.index(m[2].lower()) + 1 if m[2] else 0
        return f" {(_TENS.index(m[1].lower()) + 2) * 10 + units} "
    return _WORD_NUMBER.sub(number, text)


_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[\"'“(\[*₹A-Z0-9-])")


def _prepare(text: str) -> str:
    text = re.sub(r"₹|\b(?:Rs|INR)(?![A-Za-z])\.?", " ", text or "", flags=re.I)
    text = _DOTTED_DATE.sub(lambda m: f" {m[1]} {m[2]} {m[3] if len(m[3]) == 4 else '20' + m[3]} ", text)
    # "2022-23" means the years 2022 and 2023.
    text = _YEAR_RANGE.sub(lambda m: f"{m[1]}{m[2]} {m[1]}{m[3]}", text)
    return _RANGE.sub(lambda m: f"{m[1]}{m[4]}{m[2]}{m[3]}{m[4]}", text)


def figures(text: str) -> list[tuple[str, float, float]]:
    """(digits as written, scale, value) for every figure in the text."""
    found = []
    for match in _NUMBER.finditer(_prepare(_NOT_FIGURES.sub(" ", text or ""))):
        digits = match.group(1).replace(",", "").rstrip(".")
        scale = 1.0
        for unit in re.findall(_UNIT, match.group(2), re.I):
            scale *= _SCALES[unit.lower()]
        found.append((digits, scale, float(digits) * scale))
    return found


def _unwrap(match) -> str:
    whole = len(match[1]) - 1 + len(match[2]) == 3  # the last group has three digits
    return match[1] + match[2] if whole else match[0]


def _strings(value):
    """Every string and number inside a source (text, list, dict, date)."""
    if isinstance(value, dict):
        for inner in value.values():
            yield from _strings(inner)
    elif isinstance(value, (list, tuple, set)):
        for inner in value:
            yield from _strings(inner)
    elif isinstance(value, datetime):
        yield value.strftime("%d %m %Y %H:%M")
    elif isinstance(value, date):
        yield value.strftime("%d %m %Y")
    elif isinstance(value, float):
        yield f"{abs(value):f}"
    elif value is not None and not isinstance(value, bool):
        yield str(value)


class Checker:
    def __init__(self, *sources):
        text = "\n".join(_strings(sources))
        # Extra readings of the same source, so wrapped and packed figures are found.
        text = "\n".join((
            text, _digits_for_words(text), _WRAPPED.sub(_unwrap, text),
            " ".join(f"{d} {m} {y}" for d, m, y in _PACKED_DATE.findall(text)),
        ))
        found = figures(text)
        values = {value for _, _, value in found}
        # A table headed "Rs in lakhs" states every figure in lakhs.
        for unit in {u.lower() for u in _TABLE_UNIT.findall(text)}:
            values |= {value * _SCALES[unit] for _, scale, value in found if scale == 1}
        self.values = sorted(values)

    def supports(self, digits: str, scale: float, value: float) -> bool:
        decimals = len(digits.partition(".")[2])
        tolerance = max(0.5 * 10 ** -decimals * scale, 0.005 * value) * 1.0001
        return any(abs(value - known) <= tolerance for known in self.values)

    def unsupported(self, text: str) -> list[str]:
        return [digits for digits, scale, value in figures(text) if not self.supports(digits, scale, value)]

    def clean(self, text: str, where: str) -> str:
        """The text without the sentences that carry an unsupported figure."""
        lines, removed = [], []
        for line in (text or "").split("\n"):
            guarded = _ABBREVIATION.sub(lambda m: m[1] + "\x00", line)
            kept = []
            for sentence in _SENTENCE.split(guarded):
                sentence = sentence.replace("\x00", ".")
                missing = self.unsupported(sentence)
                if missing:
                    removed.append((missing, sentence))
                else:
                    kept.append(sentence)
            if kept or not line.strip():
                lines.append(" ".join(kept))
        for missing, sentence in removed:
            log.warning("Number check (%s) removed a sentence; not in source: %s | %.200s",
                        where, ", ".join(missing), sentence)
        return "\n".join(lines).strip() if removed else (text or "")
