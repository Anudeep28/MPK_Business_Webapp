"""NLP utilities for Indian real-estate messages.

Everything in this package is dependency-free (stdlib + SQLAlchemy models) and
safe to import at application start: no network calls, no heavy NLP models.
The public helpers match the interface in ``docs/BUILD_CONTRACT.md`` §4.3.
"""

from __future__ import annotations

import re
import unicodedata

from app.services.nlp.areas import (
    UNIT_FACTORS,
    convert_area,
    extract_area_mention,
    extract_area_mentions,
    normalize_area_unit,
    parse_area_sqft,
)
from app.services.nlp.language import (
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    detect_language,
    language_name,
    normalize_language,
)
from app.services.nlp.localities import (
    find_locality_mentions,
    known_localities,
    lookup_pincode,
    normalize_locality,
)
from app.services.nlp.phones import extract_phones, mask_phone, normalize_phone
from app.services.nlp.prices import (
    devanagari_digits_to_ascii,
    extract_price_fields,
    find_money_mentions,
    format_inr,
    parse_price_inr,
    parse_price_range,
)
from app.services.nlp.vocabulary import (
    extract_bhk_values,
    find_amenities,
    find_property_types,
    has_property_vocabulary,
    normalize_availability,
    normalize_furnishing,
    normalize_property_type,
    normalize_purpose,
    normalize_requirement_intent,
    normalize_transaction_type,
    normalize_urgency,
)

_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_FORWARD_RE = re.compile(r"(?im)^\s*forwarded(?:\s+many\s+times)?\s*$")
_SENT_FROM_RE = re.compile(
    r"(?im)\bsent from (?:my )?(?:iphone|ipad|android|samsung|pixel|oneplus|whatsapp)\b[^\n]*"
)
_QUOTE_PREFIX_RE = re.compile(r"(?m)^\s*>\s?")
_FORMATTING_RE = re.compile(r"[*`]+")
_REPEAT_PUNCT_RE = re.compile(r"([!?])\1{2,}")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_message_text(text: str | None) -> str:
    """Strip chat noise so extraction sees the actual message.

    Removes zero-width characters, "Forwarded" / "Sent from my iPhone" chrome,
    URLs, quote markers, WhatsApp formatting asterisks and repeated
    punctuation, then collapses whitespace to a single line.
    """
    if text is None:
        return ""
    value = unicodedata.normalize("NFKC", str(text))
    value = value.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    value = _ZERO_WIDTH_RE.sub("", value)
    value = _URL_RE.sub(" ", value)
    value = _FORWARD_RE.sub(" ", value)
    value = _SENT_FROM_RE.sub(" ", value)
    value = _QUOTE_PREFIX_RE.sub(" ", value)
    value = _FORMATTING_RE.sub("", value)
    value = _REPEAT_PUNCT_RE.sub(r"\1\1", value)
    value = _WHITESPACE_RE.sub(" ", value)
    return value.strip()


__all__ = [
    "DEFAULT_LANGUAGE",
    "SUPPORTED_LANGUAGES",
    "UNIT_FACTORS",
    "clean_message_text",
    "convert_area",
    "detect_language",
    "devanagari_digits_to_ascii",
    "extract_area_mention",
    "extract_area_mentions",
    "extract_bhk_values",
    "extract_phones",
    "extract_price_fields",
    "find_amenities",
    "find_locality_mentions",
    "find_money_mentions",
    "find_property_types",
    "format_inr",
    "has_property_vocabulary",
    "known_localities",
    "language_name",
    "lookup_pincode",
    "mask_phone",
    "normalize_area_unit",
    "normalize_availability",
    "normalize_furnishing",
    "normalize_language",
    "normalize_locality",
    "normalize_phone",
    "normalize_property_type",
    "normalize_purpose",
    "normalize_requirement_intent",
    "normalize_transaction_type",
    "normalize_urgency",
    "parse_area_sqft",
    "parse_price_inr",
    "parse_price_range",
]
