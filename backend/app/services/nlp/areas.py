"""Area parsing and conversion for Pune real-estate units.

Everything is stored canonically in square feet.  Pune brokers mix imperial
units (``sq.ft``, ``gaj``), regional land units (``guntha``, ``bigha``) and
metric units (``sq.m``, ``hectare``) in the same WhatsApp message, often with
Marathi spellings (``चौ.फूट``, ``गुंठा``, ``एकर``), so the parsers accept both
scripts and keep the original value/unit for the owner to see.
"""

from __future__ import annotations

import re
import unicodedata

from app.services.nlp.prices import devanagari_digits_to_ascii

#: Canonical unit -> square feet factor.  ``bigha`` uses the West Maharashtra
#: (Pune region) convention of 17424 sq.ft. per bigha.
UNIT_FACTORS: dict[str, float] = {
    "sqft": 1.0,
    "sqm": 10.7639,
    "sqyd": 9.0,
    "gaj": 9.0,
    "guntha": 1089.0,
    "acre": 43560.0,
    "hectare": 107639.0,
    "bigha": 17424.0,
    "cent": 435.6,
}

#: Alias (normalised) -> canonical unit.
UNIT_ALIASES: dict[str, str] = {
    "sqft": "sqft",
    "sq ft": "sqft",
    "sq.ft": "sqft",
    "sq. ft": "sqft",
    "sqft.": "sqft",
    "square ft": "sqft",
    "square feet": "sqft",
    "square foot": "sqft",
    "feet": "sqft",
    "चौ.फूट": "sqft",
    "चौ फूट": "sqft",
    "चौफूट": "sqft",
    "चौ. फूट": "sqft",
    "स्क्वेअर फीट": "sqft",
    "स्क्वेअर फूट": "sqft",
    "वर्ग फूट": "sqft",
    "sqm": "sqm",
    "sq m": "sqm",
    "sq.m": "sqm",
    "square meter": "sqm",
    "square metre": "sqm",
    "square meters": "sqm",
    "square metres": "sqm",
    "वर्ग मीटर": "sqm",
    "वर्गमीटर": "sqm",
    "sqyd": "sqyd",
    "sq yd": "sqyd",
    "sq.yd": "sqyd",
    "square yard": "sqyd",
    "square yards": "sqyd",
    "gaj": "gaj",
    "गज": "gaj",
    "guntha": "guntha",
    "gunthas": "guntha",
    "gunta": "guntha",
    "गुंठा": "guntha",
    "गुंठे": "guntha",
    "acre": "acre",
    "acres": "acre",
    "एकर": "acre",
    "hectare": "hectare",
    "hectares": "hectare",
    "हेक्टर": "hectare",
    "हेक्टेअर": "hectare",
    "bigha": "bigha",
    "bighas": "bigha",
    "बिघा": "bigha",
    "cent": "cent",
    "cents": "cent",
}

#: Units that a broker would never write without the unit word.
_UNIT_REGEX = (
    r"sq\.?\s*ft\.?|sqft|square\s*(?:feet|foot|ft)|"
    r"sq\.?\s*m\.?|sqm|square\s*met(?:er|re)s?|"
    r"sq\.?\s*yd\.?|sqyd|square\s*yards?|gaj|"
    r"gunthas?|gunta|"
    r"acres?|hectares?|bighas?|cents?|"
    r"चौ\.?\s*फूट|चौफूट|स्क्वेअर\s*फीट|वर्ग\s*फूट|वर्ग\s*मीटर|"
    r"गुंठा|गुंठे|एकर|हेक्टर|हेक्टेअर|गज|बिघा"
)

_AREA_RE = re.compile(
    r"(?<![\d.])(?P<value>\d{1,7}(?:\.\d{1,3})?)\s*(?P<unit>" + _UNIT_REGEX + r")"
    r"(?![a-zA-Z\u0900-\u097F])",
    re.IGNORECASE,
)

#: Marathi/Hindi word order can put the unit first: "गुंठा २.५".
_UNIT_FIRST_RE = re.compile(
    r"(?P<unit>गुंठा|गुंठे|एकर|हेक्टर|हेक्टेअर|बिघा|गज|"
    r"चौ\.?\s*फूट|चौफूट|स्क्वेअर\s*फीट|वर्ग\s*फूट|वर्ग\s*मीटर)"
    r"\s*(?P<value>\d{1,7}(?:\.\d{1,3})?)"
)


def _clean_unit_text(unit: str | None) -> str:
    if not unit:
        return ""
    text = unicodedata.normalize("NFKC", str(unit)).strip().lower()
    text = text.replace("-", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text.strip(" .,:")


def normalize_area_unit(unit: str | None) -> str | None:
    """Return the canonical unit name (``sqft``/``guntha``/...) or ``None``."""
    text = _clean_unit_text(unit)
    if not text:
        return None
    if text in UNIT_ALIASES:
        return UNIT_ALIASES[text]
    compact = text.replace(" ", "")
    for alias, canonical in UNIT_ALIASES.items():
        if alias.replace(" ", "") == compact:
            return canonical
    return None


def convert_area(value: float | None, unit: str | None) -> float | None:
    """Convert ``value`` in ``unit`` to square feet; ``None`` when unknown."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    canonical = normalize_area_unit(unit)
    if canonical is None:
        # A bare number without a unit is almost always square feet already.
        return round(number, 2) if unit in (None, "") else None
    factor = UNIT_FACTORS[canonical]
    return round(number * factor, 2)


def parse_area_sqft(value: float | None, unit: str | None) -> float | None:
    """Canonical square feet for a value/unit pair (default unit: sq.ft.)."""
    if value is None:
        return None
    canonical = normalize_area_unit(unit) or "sqft"
    return convert_area(value, canonical)


def extract_area_mention(text: str | None) -> tuple[float | None, str | None]:
    """First ``(value, canonical_unit)`` area mention in a message."""
    if not text:
        return None, None
    raw = devanagari_digits_to_ascii(text)
    match = _AREA_RE.search(raw)
    if match is None:
        # Marathi word order: "गुंठा 2.5" rather than "2.5 गुंठा".
        match = _UNIT_FIRST_RE.search(raw)
        if match is None:
            return None, None
    value = float(match.group("value"))
    unit = normalize_area_unit(match.group("unit")) or "sqft"
    return value, unit


def extract_area_mentions(text: str | None) -> list[tuple[float, str]]:
    """Every ``(value, canonical_unit)`` area mention, in text order."""
    if not text:
        return []
    raw = devanagari_digits_to_ascii(text)
    out: list[tuple[float, str]] = []
    for match in _AREA_RE.finditer(raw):
        unit = normalize_area_unit(match.group("unit")) or "sqft"
        out.append((float(match.group("value")), unit))
    return out
