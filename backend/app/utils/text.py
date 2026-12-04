"""Text normalisation and similarity helpers (no heavy dependencies)."""

from __future__ import annotations

import difflib
import re
import unicodedata
from decimal import Decimal, InvalidOperation

_WS_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Common Hinglish/Marathi transliteration variants seen in WhatsApp messages.
_TRANSLIT = {
    "hinjewadi": "hinjawadi",
    "hinjewdi": "hinjawadi",
    "hinjewdi": "hinjawadi",
    "pimpri chinchwad": "pimpri",
    "pimprichinchwad": "pimpri",
    "kothrud": "kothrud",
    "kothrudh": "kothrud",
    "aundh": "aundh",
    "viman nagar": "viman nagar",
    "vimannagar": "viman nagar",
    "kalyani nagar": "kalyani nagar",
    "kalyaninagar": "kalyani nagar",
    "koregaon park": "koregaon park",
    "koregaonpark": "koregaon park",
    "magarpatta": "magarpatta",
    "nibm": "nibm",
    "saswad": "saswad",
    "talegaon": "talegaon",
    "wagholi": "wagholi",
    "wakad": "wakad",
    "ravet": "ravet",
    "punawale": "punawale",
    "tathawade": "tathawade",
    "balewadi": "balewadi",
    "bavdhan": "bavdhan",
    "baner": "baner",
    "pashan": "pashan",
    "warje": "warje",
    "katraj": "katraj",
    "kondhwa": "kondhwa",
    "hadapsar": "hadapsar",
    "kharadi": "kharadi",
    "chakan": "chakan",
}

_STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "for",
    "with",
    "in",
    "at",
    "of",
    "is",
    "are",
    "i",
    "we",
    "you",
    "my",
    "me",
    "want",
    "need",
    "looking",
    "looking for",
    "available",
    "hai",
    "ha",
    "aahe",
    "ahe",
    "me",
    "mala",
    "muje",
    "mujhe",
    "chahiye",
    "pahije",
    "please",
    "pls",
    "kindly",
}


def normalize_whitespace(text: str | None) -> str:
    if not text:
        return ""
    return _WS_RE.sub(" ", str(text)).strip()


def ascii_fold(text: str | None) -> str:
    """Lowercase ASCII-friendly form; Devanagari is preserved as-is."""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text))
    normalized = normalized.replace("₹", " rs ").replace("’", "'")
    normalized = normalized.lower()
    return normalize_whitespace(normalized)


def normalize_name(name: str | None) -> str:
    """Canonical person / company name for matching (keeps Devanagari)."""
    if not name:
        return ""
    text = ascii_fold(name)
    text = re.sub(r"\b(adv|mr|mrs|ms|shri|smt|dr|sri|sau)\.?\s+", "", text)
    text = _NON_ALNUM_RE.sub(" ", text)
    return normalize_whitespace(text)


def normalize_locality_key(name: str | None) -> str:
    if not name:
        return ""
    text = ascii_fold(name)
    text = re.sub(r"[^a-z0-9\u0900-\u097F\s]", " ", text)
    text = normalize_whitespace(text)
    return _TRANSLIT.get(text, text)


def has_devanagari(text: str | None) -> bool:
    return bool(text and _DEVANAGARI_RE.search(text))


def token_set(text: str | None, *, keep_stopwords: bool = False) -> set[str]:
    text = normalize_name(text)
    tokens = {t for t in text.split() if len(t) > 1}
    if not keep_stopwords:
        tokens -= _STOPWORDS
    return tokens


def similarity(a: str | None, b: str | None) -> float:
    """0..1 string similarity blending token overlap and sequence ratio."""
    ta, tb = token_set(a), token_set(b)
    if not ta and not tb:
        return 0.0
    if ta and tb:
        jaccard = len(ta & tb) / len(ta | tb)
    else:
        jaccard = 0.0
    ratio = difflib.SequenceMatcher(None, normalize_name(a), normalize_name(b)).ratio()
    return round(0.6 * ratio + 0.4 * jaccard, 4)


def parse_decimal(value: str | None) -> Decimal | None:
    if value is None:
        return None
    text = str(value).replace(",", "").strip()
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return None


def truncate(text: str | None, length: int = 240) -> str:
    if not text:
        return ""
    text = normalize_whitespace(text)
    return text if len(text) <= length else text[: length - 1].rstrip() + "…"


def title_case_locality(name: str | None) -> str:
    if not name:
        return ""
    text = normalize_whitespace(name)
    if has_devanagari(text):
        return text
    return " ".join(word.capitalize() for word in text.split())
