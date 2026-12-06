"""Quantified commitments in Japanese clause text.

A clause-level audit mostly turns on numbers: 72時間 or 5営業日, 年1回 or
四半期ごと, 5年間 or 3年間, 12か月分 or 6か月分, 翌月末日 or 翌々月末日. This
module pulls those out as ``(family, canonical)`` pairs so two clauses can be
compared without comparing their prose.

Time limits are normalised to hours: 72時間 and 5営業日 are the same *kind* of
commitment, and 72 vs 120 is the deviation that matters, not the unit.

Deliberately small: the families below are the ones the checksheet turns on.
Anything not modelled here falls back to lexical coverage in the reviewer.
"""

from __future__ import annotations

import re
import unicodedata

SPACE = re.compile(r"[\s\u3000]+")

DURATION = "duration"
YEARS = "years"
MONTHS = "months"
PERCENT = "percent"
FREQUENCY = "frequency"
PAYMENT = "payment"

FAMILY_LABEL = {
    DURATION: "期限",
    YEARS: "年数",
    MONTHS: "月数",
    PERCENT: "割合",
    FREQUENCY: "頻度",
    PAYMENT: "支払期日",
}

# Per-year frequency vocabulary: ``四半期ごと`` and ``年4回`` mean the same thing.
FREQUENCY_WORDS = {
    "毎日": 365.0,
    "毎週": 52.0,
    "毎月": 12.0,
    "四半期ごと": 4.0,
    "四半期に1回": 4.0,
    "半年ごと": 2.0,
    "隔年": 0.5,
}

PAYMENT_WORDS = {
    "翌月末日": "翌月末日",
    "翌々月末日": "翌々月末日",
    "翌月15日": "翌月15日",
    "翌月20日": "翌月20日",
    "翌月10日": "翌月10日",
    "翌月5日": "翌月5日",
}

TOKEN = re.compile(
    r"(?P<hours>\d+(?:\.\d+)?)時間"
    r"|(?P<bdays>\d+)営業日"
    r"|(?P<days>\d+)日"
    r"|(?P<freq_year>年(?P<freq_n>\d+)回)"
    r"|(?P<years>\d+)年間?"
    r"|(?P<months>\d+)か月"
    r"|(?P<percent>\d+(?:\.\d+)?)パーセント"
)

HOURS_PER_DAY = 24.0


def fold(text: str) -> str:
    return SPACE.sub("", unicodedata.normalize("NFKC", text))


def _num(raw: float) -> str:
    return str(int(raw)) if float(raw).is_integer() else str(raw)


class Value:
    __slots__ = ("family", "canonical", "raw")

    def __init__(self, family: str, canonical: str, raw: str) -> None:
        self.family = family
        self.canonical = canonical
        self.raw = raw

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, Value)
            and self.family == other.family
            and self.canonical == other.canonical
        )

    def __hash__(self) -> int:
        return hash((self.family, self.canonical))

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Value({self.family}={self.canonical})"

    def describe(self) -> str:
        return self.raw


def extract_values(text: str) -> list[Value]:
    """All quantified commitments in ``text``, in reading order."""
    folded = fold(text)
    values: list[Value] = []

    for word, per_year in FREQUENCY_WORDS.items():
        if word in folded:
            values.append(Value(FREQUENCY, _num(per_year), word))

    for word, canonical in PAYMENT_WORDS.items():
        if word in folded:
            values.append(Value(PAYMENT, canonical, word))

    for match in TOKEN.finditer(folded):
        raw = match.group(0)
        if match.group("hours"):
            values.append(Value(DURATION, _num(float(match.group("hours"))), raw))
        elif match.group("bdays"):
            hours = float(match.group("bdays")) * HOURS_PER_DAY
            values.append(Value(DURATION, _num(hours), raw))
        elif match.group("days"):
            hours = float(match.group("days")) * HOURS_PER_DAY
            values.append(Value(DURATION, _num(hours), raw))
        elif match.group("freq_year"):
            values.append(Value(FREQUENCY, _num(float(match.group("freq_n"))), raw))
        elif match.group("years"):
            values.append(Value(YEARS, _num(float(match.group("years"))), raw))
        elif match.group("months"):
            values.append(Value(MONTHS, _num(float(match.group("months"))), raw))
        elif match.group("percent"):
            values.append(Value(PERCENT, _num(float(match.group("percent"))), raw))

    return values


def by_family(values: list[Value]) -> dict[str, list[Value]]:
    grouped: dict[str, list[Value]] = {}
    for value in values:
        grouped.setdefault(value.family, []).append(value)
    return grouped
