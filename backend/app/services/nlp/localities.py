"""Locality resolution against the Pune gazetteer.

Free text such as ``"near Kothrud"``, ``"kothrud pune"``, ``"hinjewadi"`` or a
bare pincode ``"411038"`` resolves to the canonical gazetteer name and row id.
Exact name/alias matches win, then tolerant containment, then a
:mod:`difflib` similarity ratio of at least 0.82, so typical typos
(``"kothrudh"``, ``"hinjewadi"``) still normalise correctly.

The bundled gazetteer is also exposed without a database so the deterministic
heuristic extractor can spot locality mentions in a message before any DB
lookup happens.
"""

from __future__ import annotations

import difflib
import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.contact import Locality
from app.utils.text import normalize_locality_key, normalize_whitespace, title_case_locality

logger = logging.getLogger(__name__)

FUZZY_THRESHOLD = 0.82
_CACHE_KEY = "nlp_locality_index"
_GAZETTEER_PATH = Path(__file__).resolve().parents[2] / "data" / "pune_localities.json"

_NOISE_WORDS = (
    "near",
    "nearest",
    "opp",
    "opposite",
    "behind",
    "beside",
    "besides",
    "at",
    "in",
    "off",
    "on",
    "the",
    "pune",
    "city",
    "area",
    "road",
    "rd",
    "marg",
)

#: Devanagari spellings most often used for the main Pune localities.  The
#: gazetteer file stays English-only, but Marathi messages are matched too.
DEVANAGARI_ALIASES: dict[str, tuple[str, ...]] = {
    "Kothrud": ("कोथरूड", "कोथरुड"),
    "Hinjawadi": ("हिंजवडी", "हिंजेवाडी", "हिंजवाडी"),
    "Baner": ("बाणेर", "बनेर", "बनर"),
    "Wakad": ("वाकड", "वाकडे"),
    "Kharadi": ("खराडी",),
    "Saswad": ("सासवड",),
    "Kalyani Nagar": ("कल्याणी नगर",),
    "Viman Nagar": ("विमान नगर",),
    "Koregaon Park": ("कोरेगाव पार्क",),
    "Aundh": ("औंध", "औंधे"),
    "Pashan": ("पाषाण",),
    "Bavdhan": ("बावधन",),
    "Warje": ("वारजे",),
    "Katraj": ("कात्रज",),
    "Kondhwa": ("कोंढवा",),
    "Hadapsar": ("हडपसर",),
    "Magarpatta": ("मगरपट्टा",),
    "Ravet": ("रावेत",),
    "Punawale": ("पुनावळे",),
    "Tathawade": ("ताथवडे",),
    "Balewadi": ("बालेवाडी",),
    "Pimpri": ("पिंपरी",),
    "Chinchwad": ("चिंचवड",),
    "Nigdi": ("निगडी",),
    "Chakan": ("चाकण",),
    "Wagholi": ("वाघोली",),
    "Talegaon": ("तळेगाव",),
    "Shivajinagar": ("शिवाजीनगर",),
    "Deccan Gymkhana": ("डेक्कन",),
    "Camp": ("कॅम्प", "कैंप"),
    "Karve Nagar": ("कर्वेनगर",),
    "Sahakar Nagar": ("सहकारनगर",),
    "Pimpri Chinchwad": ("पिंपरी चिंचवड",),
    "Pimple Gurav": ("पिंपळे गुरव",),
    "Bhosari": ("भोसरी",),
    "Dhanori": ("धानोरी",),
    "Lohegaon": ("लोहगाव",),
    "Vishrantwadi": ("विश्रांतवाडी",),
    "Yerawada": ("येरवडा",),
    "Kalas": ("काळस",),
    "Dighi": ("दिघी",),
    "Moshi": ("मोशी",),
    "Thergaon": ("थेरगाव",),
    "Kiwale": ("किवळे",),
}
_NOISE_RE = re.compile(r"(?<![a-z0-9])(" + "|".join(_NOISE_WORDS) + r")(?![a-z0-9])")
_PINCODE_RE = re.compile(r"(?<!\d)(4\d{5})(?!\d)")

# Minimal fallback if the packaged gazetteer file is ever missing.
_FALLBACK_LOCALITIES: tuple[dict[str, Any], ...] = (
    {"name": "Kothrud", "aliases": ["Kothrudh"], "pincode": "411038"},
    {"name": "Hinjawadi", "aliases": ["Hinjewadi", "Hinjawdi"], "pincode": "411057"},
    {"name": "Baner", "aliases": [], "pincode": "411045"},
    {"name": "Wakad", "aliases": [], "pincode": "411057"},
    {"name": "Kharadi", "aliases": [], "pincode": "411014"},
    {"name": "Saswad", "aliases": ["Saswad Pune"], "pincode": "412301"},
    {"name": "Viman Nagar", "aliases": ["Vimannagar"], "pincode": "411014"},
    {"name": "Aundh", "aliases": [], "pincode": "411007"},
    {"name": "Pashan", "aliases": [], "pincode": "411021"},
    {"name": "Bavdhan", "aliases": [], "pincode": "411021"},
    {"name": "Warje", "aliases": [], "pincode": "411058"},
    {"name": "Katraj", "aliases": [], "pincode": "411046"},
    {"name": "Kondhwa", "aliases": [], "pincode": "411048"},
    {"name": "Hadapsar", "aliases": [], "pincode": "411028"},
    {"name": "Magarpatta", "aliases": ["Magarpatta City"], "pincode": "411028"},
    {"name": "Ravet", "aliases": [], "pincode": "412101"},
    {"name": "Punawale", "aliases": [], "pincode": "412107"},
    {"name": "Tathawade", "aliases": [], "pincode": "411033"},
    {"name": "Balewadi", "aliases": [], "pincode": "411045"},
    {"name": "Pimpri", "aliases": ["Pimpri Chinchwad"], "pincode": "411017"},
    {"name": "Chinchwad", "aliases": [], "pincode": "411019"},
    {"name": "Wagholi", "aliases": [], "pincode": "412207"},
    {"name": "Talegaon", "aliases": [], "pincode": "410507"},
    {"name": "Chakan", "aliases": [], "pincode": "410501"},
)


class _LocalityIndex:
    """In-memory index of the gazetteer rows for one session."""

    __slots__ = ("entries", "by_key", "by_pincode")

    def __init__(self) -> None:
        self.entries: list[dict[str, Any]] = []
        self.by_key: dict[str, dict[str, Any]] = {}
        self.by_pincode: dict[str, list[dict[str, Any]]] = {}


def _build_index(db: Session) -> _LocalityIndex:
    index = _LocalityIndex()
    rows = db.execute(select(Locality).where(Locality.is_active.is_(True))).scalars().all()
    for row in rows:
        entry = {
            "id": row.id,
            "name": row.name,
            "pincode": row.pincode,
            "keys": set(),
        }
        keys = {normalize_locality_key(row.name), normalize_locality_key(row.name_norm)}
        for alias in row.aliases or []:
            alias_key = normalize_locality_key(str(alias))
            if alias_key:
                keys.add(alias_key)
        for alias in DEVANAGARI_ALIASES.get(str(row.name), ()):  # Marathi spellings
            keys.add(normalize_locality_key(alias))
        keys.discard("")
        entry["keys"] = keys
        index.entries.append(entry)
        for key in keys:
            index.by_key.setdefault(key, entry)
        if row.pincode:
            index.by_pincode.setdefault(str(row.pincode).strip(), []).append(entry)
    return index


def _index(db: Session) -> _LocalityIndex:
    cached = db.info.get(_CACHE_KEY)
    if cached is None:
        cached = _build_index(db)
        db.info[_CACHE_KEY] = cached
    return cached


def invalidate_locality_cache(db: Session | None = None) -> None:
    """Drop the cached gazetteer index (call after editing localities)."""
    if db is not None:
        db.info.pop(_CACHE_KEY, None)


def _clean_query(key: str) -> str:
    cleaned = _PINCODE_RE.sub(" ", key)
    cleaned = _NOISE_RE.sub(" ", cleaned)
    return " ".join(cleaned.split())


def _result(entry: dict[str, Any], confidence: float) -> tuple[str, int, float]:
    return str(entry["name"]), int(entry["id"]), round(float(confidence), 3)


def _pincode_match(index: _LocalityIndex, pincode: str) -> dict[str, Any] | None:
    matches = index.by_pincode.get(pincode) or []
    return matches[0] if matches else None


def normalize_locality(
    db: Session, raw: str | None
) -> tuple[str | None, int | None, float]:
    """Resolve free text to ``(canonical name, locality id, confidence)``.

    Returns ``(None, None, 0.0)`` for empty input; unknown areas fall back to a
    title-cased version of the input with a low confidence so the caller can
    still display what the broker said.
    """
    if not raw:
        return None, None, 0.0
    text = normalize_whitespace(str(raw))
    if not text:
        return None, None, 0.0
    key = normalize_locality_key(text)
    if not key:
        return None, None, 0.0
    index = _index(db)

    pin_only = re.fullmatch(r"\d{6}", key)
    if pin_only:
        entry = _pincode_match(index, pin_only.group(0))
        if entry is not None:
            return _result(entry, 0.95)
        return None, None, 0.0

    entry = index.by_key.get(key)
    if entry is not None:
        return _result(entry, 1.0)

    cleaned = _clean_query(key)
    if cleaned and cleaned != key:
        entry = index.by_key.get(cleaned)
        if entry is not None:
            return _result(entry, 0.98)

    # Tolerant containment: "kothrud annexe" -> Kothrud, "hinjawadi phase 1" -> Hinjawadi.
    key_tokens = set((cleaned or key).split())
    best_contain: tuple[int, dict[str, Any]] | None = None
    for candidate_key, candidate in index.by_key.items():
        candidate_tokens = set(candidate_key.split())
        if not candidate_tokens or not key_tokens:
            continue
        if candidate_tokens <= key_tokens or key_tokens <= candidate_tokens:
            score = len(candidate_tokens)
            if best_contain is None or score > best_contain[0]:
                best_contain = (score, candidate)
    if best_contain is not None:
        return _result(best_contain[1], 0.9)

    # Embedded pincode ("kothrud 411038") when the name did not match.
    pincode_match = _PINCODE_RE.search(key)
    if pincode_match:
        entry = _pincode_match(index, pincode_match.group(1))
        if entry is not None:
            return _result(entry, 0.85)

    # Fuzzy match for typos / transliteration variants.
    probe = cleaned or key
    best: tuple[float, dict[str, Any]] | None = None
    for candidate_key, candidate in index.by_key.items():
        if len(candidate_key) < 4 or len(probe) < 4:
            continue
        ratio = difflib.SequenceMatcher(None, probe, candidate_key).ratio()
        if ratio >= FUZZY_THRESHOLD and (best is None or ratio > best[0]):
            best = (ratio, candidate)
    if best is not None:
        return _result(best[1], min(0.94, round(best[0], 3)))

    return title_case_locality(text), None, 0.15


def lookup_pincode(db: Session, raw: str | None) -> str | None:
    """Best-effort pincode for a locality mention (DB gazetteer)."""
    name, locality_id, confidence = normalize_locality(db, raw)
    if not name or confidence < 0.5:
        return None
    index = _index(db)
    if locality_id:
        for entry in index.entries:
            if entry["id"] == locality_id:
                return entry.get("pincode")
    entry = index.by_key.get(normalize_locality_key(name))
    return entry.get("pincode") if entry else None


# ---------------------------------------------------------------------------
# Database-free gazetteer helpers (used by the heuristic extractor)
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def known_localities() -> tuple[dict[str, Any], ...]:
    """The bundled gazetteer as plain dictionaries (canonical name + keys)."""
    raw_entries: list[dict[str, Any]]
    try:
        raw_entries = json.loads(_GAZETTEER_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # pragma: no cover - packaging issue
        logger.warning("Locality gazetteer missing at %s; using built-in list", _GAZETTEER_PATH)
        raw_entries = [dict(item) for item in _FALLBACK_LOCALITIES]

    prepared: list[dict[str, Any]] = []
    for item in raw_entries:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        keys = {normalize_locality_key(name)}
        for alias in item.get("aliases") or []:
            alias_key = normalize_locality_key(str(alias))
            if alias_key:
                keys.add(alias_key)
        for alias in DEVANAGARI_ALIASES.get(name, ()):
            keys.add(normalize_locality_key(alias))
        keys.discard("")
        prepared.append(
            {
                "name": name,
                "pincode": item.get("pincode"),
                "keys": keys,
            }
        )
    return tuple(prepared)


@lru_cache(maxsize=1)
def _locality_pattern() -> tuple[re.Pattern[str], dict[str, str]]:
    mapping: dict[str, str] = {}
    for entry in known_localities():
        for key in entry["keys"]:
            if len(key) >= 3 and key not in mapping:
                mapping[key] = entry["name"]
    if not mapping:
        return re.compile(r"(?!x)x"), {}
    alternation = "|".join(re.escape(key) for key in sorted(mapping, key=len, reverse=True))
    pattern = re.compile(r"(?<![a-z0-9])(?P<loc>" + alternation + r")(?![a-z0-9])")
    return pattern, mapping


def find_locality_mentions(text: str | None) -> list[str]:
    """Canonical locality names mentioned in a message, in text order."""
    if not text:
        return []
    key = normalize_locality_key(str(text))
    if not key:
        return []
    pattern, mapping = _locality_pattern()
    found: list[tuple[int, str]] = []
    for match in pattern.finditer(key):
        canonical = mapping.get(match.group("loc"))
        if canonical:
            found.append((match.start(), canonical))
    found.sort()
    ordered: list[str] = []
    for _, canonical in found:
        if canonical not in ordered:
            ordered.append(canonical)
    return ordered
