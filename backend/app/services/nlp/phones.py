"""Phone number normalisation for Indian (and international) numbers.

The CRM stores one canonical E.164 value per contact.  WhatsApp forwards
numbers in every shape imaginable (``+91 98220 12345``, ``09822012345``,
``91-9822012345``, ``9822012345``, ``tel: 9822012345``), so normalisation is
forgiving about separators while still rejecting text that is not a phone
number at all (masked numbers such as ``98220xxxxx``, prices, counts...).

``+91`` is assumed whenever no explicit country code is present because the
business only deals with Indian customers.
"""

from __future__ import annotations

import re

DEFAULT_COUNTRY_CODE = "91"

_STRIP = re.compile(r"[^\d]")
_EXTENSION = re.compile(r"(?i)\b(?:ext|extension|x)\.?\s*\d{1,6}\b")
_LABEL_PREFIX = re.compile(r"(?i)^(?:tel|tele|phone|ph|mob(?:ile)?|cell|whatsapp)\s*[:.\-]?\s*")
_LETTERS = re.compile(r"[A-Za-z]")
_CANDIDATE = re.compile(r"\+?\d[\d\s\-().]{7,22}\d")
_BARE_MOBILE = re.compile(r"(?<![\d])(?:\+?91[\s\-]?)?[6-9]\d{9}(?![\d])")

_MOBILE = re.compile(r"^[6-9]\d{9}$")
_LANDLINE = re.compile(r"^[1-5]\d{9}$")


def _valid_national(national: str) -> bool:
    """Validate a 10 digit Indian national number (mobile or landline)."""
    if len(national) != 10 or national[0] == "0":
        return False
    if len(set(national)) == 1:  # 9999999999 / 8888888888 style dummies
        return False
    return bool(_MOBILE.match(national) or _LANDLINE.match(national))


def _valid_international(digits: str) -> bool:
    if not 8 <= len(digits) <= 15:
        return False
    if digits[0] in "0":
        return False
    return len(set(digits)) > 1


def normalize_phone(raw: str | None) -> str | None:
    """Return an E.164 phone number (``+91...``) or ``None`` when unusable.

    Accepts ``+91``/``91``/``0`` prefixes, spaces, dashes, dots, brackets,
    extensions and the usual labels (``tel:``, ``mob:``).  Ten digit Indian
    mobile (6-9) and landline (1-5) numbers are assumed to be Indian; numbers
    with an explicit non-Indian country code are kept as-is.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    text = _LABEL_PREFIX.sub("", text).strip()
    text = _EXTENSION.sub("", text).strip()
    # Any remaining letter means a masked / non-numeric value.
    if _LETTERS.search(text):
        return None

    has_plus = text.startswith("+")
    digits = _STRIP.sub("", text)
    if not digits:
        return None

    national: str | None = None
    if has_plus:
        if digits.startswith(DEFAULT_COUNTRY_CODE) and len(digits) == 12:
            national = digits[2:]
        elif len(digits) == 10:
            national = digits
        elif _valid_international(digits):
            return f"+{digits}"
        else:
            return None
    else:
        if digits.startswith("00"):
            digits = digits[2:]
        if digits.startswith(DEFAULT_COUNTRY_CODE) and len(digits) == 12:
            national = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            national = digits[1:]
        elif len(digits) == 10:
            national = digits
        else:
            return None

    if not national or not _valid_national(national):
        return None
    return f"+{DEFAULT_COUNTRY_CODE}{national}"


def extract_phones(text: str | None) -> list[str]:
    """Find every plausible phone number inside a free-text message."""
    if not text:
        return []
    raw = str(text)
    hits: list[tuple[int, str]] = []
    for match in _CANDIDATE.finditer(raw):
        phone = normalize_phone(match.group(0))
        if phone:
            hits.append((match.start(), phone))
    for match in _BARE_MOBILE.finditer(raw):
        phone = normalize_phone(match.group(0))
        if phone:
            hits.append((match.start(), phone))
    ordered: list[str] = []
    for _, phone in sorted(hits):
        if phone not in ordered:
            ordered.append(phone)
    return ordered


def mask_phone(raw: str | None) -> str:
    """PII-safe representation for logs / previews: ``+9198******45``."""
    phone = normalize_phone(raw)
    if not phone:
        return ""
    return f"{phone[:6]}{'*' * (len(phone) - 8)}{phone[-2:]}"
