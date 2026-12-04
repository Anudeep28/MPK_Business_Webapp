"""Price parsing for Indian real-estate amounts.

Brokers write money in every shorthand: ``1.25 Cr``, ``85 lakh``, ``85L``,
``75,00,000``, ``₹75,00,000``, ``35k``, ``2.5 कोटी``, ``१.२५ कोटी``,
``85 लाख``, ``12 हजार``, ``1.25 crore`` or word forms such as ``sava lakh``
and ``do crore``.  Everything is returned as integer rupees (never floats).

Prices also carry a *context*: a message can contain a sale price, a security
deposit, monthly maintenance and rent at the same time, so
:func:`extract_price_fields` classifies each amount from the words around it.
"""

from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def devanagari_digits_to_ascii(text: str | None) -> str:
    """Translate Devanagari digits (``१२५``) to ASCII (``125``)."""
    if text is None:
        return ""
    return unicodedata.normalize("NFKC", str(text)).translate(_DEVANAGARI_DIGITS)

_CRORE = 10_000_000
_LAKH = 100_000
_THOUSAND = 1_000

# Suffix -> multiplier.  Order matters for the regular expression (longest
# spellings first) so "lakhs" is not matched as "lakh" + junk.
_SUFFIXES: tuple[tuple[str, int], ...] = (
    ("crores", _CRORE),
    ("crore", _CRORE),
    ("cror", _CRORE),
    ("cr", _CRORE),
    ("कोटी", _CRORE),
    ("करोड", _CRORE),
    ("करोड़", _CRORE),
    ("lakhs", _LAKH),
    ("lakh", _LAKH),
    ("lacs", _LAKH),
    ("lac", _LAKH),
    ("लाख", _LAKH),
    ("thousands", _THOUSAND),
    ("thousand", _THOUSAND),
    ("हजार", _THOUSAND),
    ("हज़र", _THOUSAND),
    ("हज़ार", _THOUSAND),
    ("k", _THOUSAND),
    ("l", _LAKH),
)

_DEVANAGARI_LETTERS = "\u0900-\u097F"
_WORD_BOUND_AFTER = rf"(?![a-zA-Z{_DEVANAGARI_LETTERS}])"
_WORD_BOUND_BEFORE = rf"(?<![a-zA-Z{_DEVANAGARI_LETTERS}])"
_SUFFIX_PATTERN = (
    "(?:" + "|".join(re.escape(word) for word, _ in _SUFFIXES) + ")" + _WORD_BOUND_AFTER
)

_AMOUNT_RE = re.compile(
    r"(?<![\d,.])(?:(?P<prefix>₹|rs\.?|inr|रु\.?|रुपये)\s*)?"
    r"(?P<num>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<suffix>" + _SUFFIX_PATTERN + r")?",
    re.IGNORECASE,
)

_WORD_NUMBERS: dict[str, float] = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "panch": 5,
    "paanch": 5,
    "chhah": 6,
    "chhe": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "एक": 1,
    "दोन": 2,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पाच": 5,
    "पांच": 5,
    "सहा": 6,
    "सात": 7,
    "आठ": 8,
    "नऊ": 9,
    "दहा": 10,
}

_FRACTION_NUMBERS: dict[str, float] = {
    "sava": 1.25,
    "savva": 1.25,
    "सव्वा": 1.25,
    "dedh": 1.5,
    "dhed": 1.5,
    "दीड": 1.5,
    "dhai": 2.5,
    "ढाई": 2.5,
    "adha": 0.5,
    "ardha": 0.5,
    "अर्धा": 0.5,
    "अर्ध": 0.5,
}

_WORD_AMOUNT_RE = re.compile(
    r"(?<![a-zA-Z" + _DEVANAGARI_LETTERS + r"])"
    r"(?P<word>" + "|".join(re.escape(w) for w in (*_FRACTION_NUMBERS, *_WORD_NUMBERS)) + r")"
    r"\s+(?P<mult>" + _SUFFIX_PATTERN + r")",
    re.IGNORECASE,
)

_DEPOSIT_WORDS = (
    "deposit",
    "deposite",
    "security",
    "advance",
    "token",
    "डिपॉझिट",
    "डिपॉजिट",
    "अॅडव्हान्स",
    "अडव्हान्स",
    "सिक्युरिटी",
    "अमानत",
)
_MAINTENANCE_WORDS = (
    "maintenance",
    "maintanance",
    "maint",
    "society charges",
    "society charge",
    "society maintenance",
    "मेंटेनन्स",
    "मेंटेनेंस",
    "मेंटेनंस",
    "सोसायटी चार्ज",
    "सोसायटी",
)
_RENT_WORDS = (
    "rent",
    "rental",
    "on rent",
    "for rent",
    "per month",
    "monthly",
    "p.m.",
    "pcm",
    "भाडे",
    "भाडं",
    "भाड्या",
    "भाड्याने",
    "किराया",
)
_KEYWORD_KINDS: dict[str, str] = {}
for _word in _DEPOSIT_WORDS:
    _KEYWORD_KINDS[_word] = "deposit"
for _word in _MAINTENANCE_WORDS:
    _KEYWORD_KINDS.setdefault(_word, "maintenance")
for _word in _RENT_WORDS:
    _KEYWORD_KINDS.setdefault(_word, "rent")

_MONTH_WORDS = ("per month", "monthly", "p.m.", "pcm", "/month", "महिना", "महिन्याला")

#: Plain numbers sitting right after these words are areas, not prices.
_AREA_TAIL_RE = re.compile(
    r"\s*(?:sq|square|gunth|gunta|acre|hect|bigha|cent|gaj|चौ|गुं|एकर|वर्ग|हेक्ट)",
    re.IGNORECASE,
)

_RANGE_RE = re.compile(
    r"(?<![\d.])(?P<a>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?:(?P<unit_a>" + _SUFFIX_PATTERN + r")\s*)?"
    r"(?:-|–|—|to|ते)\s*"
    r"(?P<b>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<unit_b>" + _SUFFIX_PATTERN + r")",
    re.IGNORECASE,
)


class MoneyMention(NamedTuple):
    """One amount found in a message, with its inferred business meaning."""

    value: int
    kind: str  # price | rent | deposit | maintenance
    start: int
    end: int
    explicit: bool  # had ₹/Rs or crore/lakh/k suffix (vs a bare number)


def _prepare(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text))
    return value.translate(_DEVANAGARI_DIGITS).lower()


def _suffix_value(suffix: str | None) -> int | None:
    if not suffix:
        return None
    key = suffix.strip().lower()
    for word, multiplier in _SUFFIXES:
        if key == word.lower():
            return multiplier
    return None


def _classify(before: str, after: str) -> str:
    """Infer what a money amount means from the words closest around it."""
    head = before[-40:]
    best_kind: str | None = None
    best_position = -1
    for keyword, kind in _KEYWORD_KINDS.items():
        position = head.rfind(keyword)
        if position > best_position:
            best_position = position
            best_kind = kind
    if best_kind is None:
        tail = after[:20]
        if any(word in tail for word in _MONTH_WORDS):
            return "rent"
        if any(word in tail for word in _RENT_WORDS):
            return "rent"
        return "price"
    # "25k per month" is a rent even if an earlier word said something else.
    tail = after[:20]
    if best_kind != "deposit" and any(word in tail for word in _MONTH_WORDS):
        return "rent"
    return best_kind


def _num_value(num_text: str) -> float | None:
    cleaned = num_text.replace(",", "").strip()
    try:
        return float(cleaned)
    except (TypeError, ValueError):
        return None


def find_money_mentions(text: str | None) -> list[MoneyMention]:
    """All plausible rupee amounts in a message, in text order."""
    if not text:
        return []
    prepared = _prepare(text)
    mentions: list[MoneyMention] = []

    for match in _AMOUNT_RE.finditer(prepared):
        num_text = match.group("num")
        suffix = match.group("suffix")
        prefix = match.group("prefix")
        number = _num_value(num_text)
        if number is None:
            continue
        if suffix:
            multiplier = _suffix_value(suffix)
            if multiplier is None:
                continue
        else:
            multiplier = 1
        explicit = bool(suffix) or bool(prefix)
        if not explicit:
            digit_count = len(re.sub(r"\D", "", num_text))
            if not 5 <= digit_count <= 9:
                continue
            next_char = prepared[match.end() : match.end() + 1]
            if next_char and next_char.isalpha():
                continue  # "98220xxxxx" or "950sqft" style noise
            if digit_count == 6 and num_text.startswith("41"):
                continue  # Pune pincode
            if _AREA_TAIL_RE.match(prepared[match.end() : match.end() + 7]):
                continue
        value = int(round(number * multiplier))
        if value <= 0:
            continue
        before = prepared[max(0, match.start() - 40) : match.start()]
        after = prepared[match.end() : match.end() + 32]
        mentions.append(
            MoneyMention(
                value=value,
                kind=_classify(before, after),
                start=match.start(),
                end=match.end(),
                explicit=explicit,
            )
        )

    for match in _WORD_AMOUNT_RE.finditer(prepared):
        word = match.group("word").lower()
        multiplier = _suffix_value(match.group("mult"))
        if multiplier is None:
            continue
        number = _FRACTION_NUMBERS.get(word) or _WORD_NUMBERS.get(word)
        if number is None:
            continue
        value = int(round(number * multiplier))
        if value <= 0:
            continue
        before = prepared[max(0, match.start() - 40) : match.start()]
        after = prepared[match.end() : match.end() + 32]
        mentions.append(
            MoneyMention(
                value=value,
                kind=_classify(before, after),
                start=match.start(),
                end=match.end(),
                explicit=True,
            )
        )

    mentions.sort(key=lambda item: item.start)
    # Drop exact duplicates (a word amount can overlap a numeric one very rarely).
    deduped: list[MoneyMention] = []
    for mention in mentions:
        if deduped and mention.start == deduped[-1].start:
            continue
        deduped.append(mention)
    return deduped


def parse_price_inr(text: str | None) -> int | None:
    """Best single price in the text (prefers sale/rent amounts over deposits).

    Examples: ``"1.25 Cr"`` -> 12500000, ``"85L"`` -> 8500000,
    ``"₹75,00,000"`` -> 7500000, ``"१.२५ कोटी"`` -> 12500000.
    """
    mentions = find_money_mentions(text)
    if not mentions:
        return None
    for mention in mentions:
        if mention.kind in ("price", "rent"):
            return mention.value
    return mentions[0].value


def parse_price_range(text: str | None) -> tuple[int, int] | None:
    """Parse a budget range such as ``1.2 to 1.4 crore`` -> (min, max)."""
    if not text:
        return None
    prepared = _prepare(text)
    best: tuple[int, int] | None = None
    for match in _RANGE_RE.finditer(prepared):
        first = _num_value(match.group("a"))
        second = _num_value(match.group("b"))
        if first is None or second is None:
            continue
        unit_b = _suffix_value(match.group("unit_b"))
        unit_a = _suffix_value(match.group("unit_a")) or unit_b
        if unit_a is None or unit_b is None:
            continue
        low = int(round(first * unit_a))
        high = int(round(second * unit_b))
        if low <= 0 or high <= 0:
            continue
        if low > high:
            low, high = high, low
        if high > 10**13:  # absurd for a Pune property budget
            continue
        if best is None or high > best[1]:
            best = (low, high)
    return best


def extract_price_fields(text: str | None) -> dict[str, int]:
    """Split the amounts in a message into sale price / rent / deposit / maintenance."""
    fields: dict[str, int] = {}
    mentions = find_money_mentions(text)
    if not mentions:
        return fields
    deposits = [item for item in mentions if item.kind == "deposit"]
    maintenance = [item for item in mentions if item.kind == "maintenance"]
    rents = [item for item in mentions if item.kind == "rent"]
    prices = [item for item in mentions if item.kind == "price"]
    if deposits:
        fields["deposit_inr"] = deposits[0].value
    if maintenance:
        fields["maintenance_inr"] = maintenance[0].value
    if rents:
        fields["rent_inr"] = rents[0].value
    if prices:
        fields["price_inr"] = prices[0].value
    return fields


def format_inr(value: int | float | None) -> str:
    """Format rupees the Indian way: ``8500000`` -> ``₹85,00,000``."""
    if value is None:
        return ""
    amount = int(round(float(value)))
    sign = "-" if amount < 0 else ""
    digits = str(abs(amount))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        digits = ",".join(groups) + "," + tail
    return f"{sign}₹{digits}"
