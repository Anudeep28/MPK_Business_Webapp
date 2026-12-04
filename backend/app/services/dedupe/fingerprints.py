"""Cheap, stable fingerprints used to block property duplicate searches.

A fingerprint is a SHA-256 over the fields that almost never change between two
listings of the same property: city, canonical locality, property type,
transaction type, an *area bucket* and a *price bucket*.  Survey / CTS / RERA
references are folded in when present, which makes an exact reference match
produce an identical fingerprint even when the free-text fields were written by
different brokers.

Buckets intentionally coarsen the numbers so "950 sqft" and "960 sqft" (or 85 L
and 86 L) still collide for blocking; the precise comparison happens later in
:mod:`app.services.dedupe.properties`.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from app.utils.text import ascii_fold, normalize_locality_key, normalize_whitespace

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]")

#: Properties are bucketed in 50 sq.ft. steps for blocking.
AREA_BUCKET_SQFT = 50.0
#: Sale prices are bucketed in ₹5 lakh steps, rents in ₹5 thousand steps.
SALE_PRICE_BUCKET_INR = 500_000
RENT_PRICE_BUCKET_INR = 5_000


def _get(source: Any, name: str) -> Any:
    """Read a field from an ORM object or a plain mapping."""
    if isinstance(source, dict):
        return source.get(name)
    return getattr(source, name, None)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return normalize_whitespace(ascii_fold(str(value)))


def normalize_identifier(value: Any) -> str:
    """Normalise a survey / CTS / RERA reference for exact comparison.

    ``123/4``, ``123-4`` and `` 123 / 4 `` all become ``1234``.  Returns an empty
    string for missing or meaningless values.
    """
    text = _text(value)
    if not text:
        return ""
    if text in {"na", "none", "null", "-", "0"}:
        return ""
    return _NON_ALNUM_RE.sub("", text)


def area_bucket(area_sqft: float | None) -> str:
    """Rounded area bucket as a string (``"na"`` when unknown/invalid)."""
    try:
        value = float(area_sqft) if area_sqft is not None else 0.0
    except (TypeError, ValueError):
        return "na"
    if not math.isfinite(value) or value <= 0:
        return "na"
    return str(int(round(value / AREA_BUCKET_SQFT)))


def price_bucket(price_inr: int | float | None, transaction_type: str | None) -> str:
    """Rounded price bucket as a string (``"na"`` when unknown/invalid)."""
    try:
        value = float(price_inr) if price_inr is not None else 0.0
    except (TypeError, ValueError):
        return "na"
    if not math.isfinite(value) or value <= 0:
        return "na"
    is_rent = (transaction_type or "sale") == "rent"
    step = RENT_PRICE_BUCKET_INR if is_rent else SALE_PRICE_BUCKET_INR
    return str(int(round(value / step)))


def _reference_parts(source: Any) -> list[str]:
    return [
        f"survey:{normalize_identifier(_get(source, 'survey_number'))}",
        f"cts:{normalize_identifier(_get(source, 'cts_number'))}",
        f"rera:{normalize_identifier(_get(source, 'rera_id'))}",
    ]


def fingerprint_property(prop: Any) -> str:
    """Stable 64-char SHA-256 fingerprint for a property ORM row / mapping."""
    transaction_type = _text(_get(prop, "transaction_type")) or "sale"
    parts = [
        f"city:{_text(_get(prop, 'city'))}",
        f"locality:{normalize_locality_key(_get(prop, 'locality_norm') or _get(prop, 'locality'))}",
        f"type:{_text(_get(prop, 'property_type'))}",
        f"txn:{transaction_type}",
        f"area:{area_bucket(_get(prop, 'area_sqft'))}",
        f"price:{price_bucket(_get(prop, 'price_inr'), transaction_type)}",
    ]
    parts.extend(_reference_parts(prop))
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def fingerprint_contact(contact: Any) -> str:
    """Stable fingerprint for a contact (phone first, then normalised name)."""
    from app.utils.text import normalize_name

    phone = _text(_get(contact, "phone_e164"))
    name = normalize_name(_get(contact, "name"))
    company = normalize_name(_get(contact, "company"))
    raw = f"phone:{phone}|name:{name}|company:{company}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def proximity_band(value: int | float | None, pct: float = 0.25) -> tuple[float, float] | None:
    """Return a ``(low, high)`` numeric band around ``value`` or ``None``."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    return round(number * (1 - pct), 2), round(number * (1 + pct), 2)
