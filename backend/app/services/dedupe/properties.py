"""Property duplicate detection: blocking, pairwise scoring and explanations."""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Property
from app.services import settings_store
from app.services.dedupe.fingerprints import (
    fingerprint_property,
    normalize_identifier,
    proximity_band,
)
from app.utils.text import normalize_locality_key, similarity

#: Points awarded when two listings share a legal reference or fingerprint.
IDENTIFIER_WEIGHT = 0.45
#: Price closeness weights.
PRICE_NEAR_WEIGHT = 0.15
PRICE_CLOSE_WEIGHT = 0.10
#: Area closeness weights.
AREA_NEAR_WEIGHT = 0.12
AREA_CLOSE_WEIGHT = 0.06
#: Maximum weight for title/address text similarity.
TEXT_WEIGHT = 0.15
SAME_CONTACT_WEIGHT = 0.08
PINCODE_WEIGHT = 0.05
#: Penalties for comparing unlike listings.
DIFFERENT_LOCALITY_PENALTY = -0.25
DIFFERENT_LOCALITY_SAME_PIN_PENALTY = -0.10
DIFFERENT_TYPE_PENALTY = -0.35
DIFFERENT_TRANSACTION_PENALTY = -0.60
DIFFERENT_CITY_PENALTY = -0.50

#: Fallback widening only kicks in when the primary locality block is thin.
WIDEN_BELOW = 3
_MAX_CANDIDATES = 120


def _text(value: object | None) -> str:
    return str(value or "").strip().lower()


def _safe_ratio(a: float | int | None, b: float | int | None) -> float | None:
    """Symmetric relative difference ``|a-b| / max(a,b)`` (``None`` if unusable)."""
    if a is None or b is None:
        return None
    try:
        first, second = float(a), float(b)
    except (TypeError, ValueError):
        return None
    if first <= 0 or second <= 0:
        return None
    return abs(first - second) / max(first, second)


def _locality_key(prop: Property) -> str:
    return normalize_locality_key(prop.locality_norm or prop.locality)


def score_property_pair(prop: Property, other: Property) -> tuple[float, list[str]]:
    """Score how likely two property rows describe the same listing.

    Returns ``(score, reasons)`` where score is clamped to ``0..1`` and every
    point contribution is explained in ``reasons`` for the review queue.
    """
    score = 0.0
    reasons: list[str] = []

    # --- strong identifiers ---------------------------------------------
    identifier_hit = False
    for field, label in (
        ("survey_number", "survey number"),
        ("cts_number", "CTS number"),
        ("rera_id", "RERA id"),
    ):
        mine = normalize_identifier(getattr(prop, field, None))
        theirs = normalize_identifier(getattr(other, field, None))
        if mine and mine == theirs:
            score += IDENTIFIER_WEIGHT
            reasons.append(f"Same {label} ({getattr(prop, field)})")
            identifier_hit = True
            break
    if not identifier_hit:
        fingerprint = str(prop.dedupe_fingerprint or "") or fingerprint_property(prop)
        other_fingerprint = str(other.dedupe_fingerprint or "") or fingerprint_property(other)
        if fingerprint and fingerprint == other_fingerprint:
            score += IDENTIFIER_WEIGHT
            reasons.append("Identical location/size/price fingerprint")

    # --- price ----------------------------------------------------------
    price_diff = _safe_ratio(prop.price_inr, other.price_inr)
    if price_diff is not None:
        if price_diff <= 0.05:
            score += PRICE_NEAR_WEIGHT
            reasons.append(f"Price within 5% (₹{prop.price_inr:,} vs ₹{other.price_inr:,})")
        elif price_diff <= 0.12:
            score += PRICE_CLOSE_WEIGHT
            reasons.append(f"Price within 12% (₹{prop.price_inr:,} vs ₹{other.price_inr:,})")

    # --- area -----------------------------------------------------------
    area_diff = _safe_ratio(prop.area_sqft, other.area_sqft)
    if area_diff is not None:
        if area_diff <= 0.10:
            score += AREA_NEAR_WEIGHT
            reasons.append(f"Area within 10% ({prop.area_sqft:g} vs {other.area_sqft:g} sqft)")
        elif area_diff <= 0.18:
            score += AREA_CLOSE_WEIGHT
            reasons.append(f"Area within 18% ({prop.area_sqft:g} vs {other.area_sqft:g} sqft)")

    # --- text similarity -------------------------------------------------
    title_similarity = similarity(prop.title, other.title)
    address_similarity = similarity(prop.address, other.address)
    if title_similarity >= address_similarity:
        text_similarity, text_field = title_similarity, "title"
    else:
        text_similarity, text_field = address_similarity, "address"
    if text_similarity > 0.2:
        points = min(TEXT_WEIGHT, text_similarity * TEXT_WEIGHT)
        score += points
        reasons.append(f"Similar {text_field} ({text_similarity:.0%})")

    # --- provenance ------------------------------------------------------
    if prop.source_contact_id and prop.source_contact_id == other.source_contact_id:
        score += SAME_CONTACT_WEIGHT
        reasons.append("Same source contact")
    if prop.pincode and prop.pincode == other.pincode:
        score += PINCODE_WEIGHT
        reasons.append(f"Same pincode ({prop.pincode})")

    # --- hard negatives --------------------------------------------------
    if _text(prop.transaction_type) != _text(other.transaction_type):
        score += DIFFERENT_TRANSACTION_PENALTY
        reasons.append("Different transaction type (sale vs rent)")
    if _text(prop.property_type) != _text(other.property_type):
        score += DIFFERENT_TYPE_PENALTY
        reasons.append(f"Different property type ({prop.property_type} vs {other.property_type})")
    mine_city, their_city = _text(prop.city), _text(other.city)
    if mine_city and their_city and mine_city != their_city:
        score += DIFFERENT_CITY_PENALTY
        reasons.append(f"Different city ({prop.city} vs {other.city})")
    mine_locality, their_locality = _locality_key(prop), _locality_key(other)
    if mine_locality and their_locality and mine_locality != their_locality:
        if prop.pincode and prop.pincode == other.pincode:
            score += DIFFERENT_LOCALITY_SAME_PIN_PENALTY
            reasons.append(
                f"Different locality ({prop.locality} vs {other.locality}) but same pincode"
            )
        else:
            score += DIFFERENT_LOCALITY_PENALTY
            reasons.append(f"Different locality ({prop.locality} vs {other.locality})")

    return round(max(0.0, min(1.0, score)), 3), reasons


def _base_property_query(prop: Property):
    stmt = select(Property).where(
        Property.deleted_at.is_(None),
        Property.duplicate_of_id.is_(None),
        Property.id != prop.id,
    )
    if prop.transaction_type:
        stmt = stmt.where(Property.transaction_type == prop.transaction_type)
    if prop.city:
        stmt = stmt.where(func.lower(Property.city) == _text(prop.city))
    return stmt


def _run_candidates(db: Session, stmt, limit: int = _MAX_CANDIDATES) -> list[Property]:
    return list(db.execute(stmt.order_by(Property.id).limit(limit)).scalars().all())


def _blocked_candidates(db: Session, prop: Property) -> list[Property]:
    """Blocking: locality+type first, widening by reference / pincode / price."""
    base = _base_property_query(prop)
    candidates: list[Property] = []
    seen: set[int] = set()

    def _add(rows: list[Property]) -> None:
        for row in rows:
            if row.id not in seen:
                seen.add(row.id)
                candidates.append(row)

    locality_key = _locality_key(prop)
    if locality_key:
        _add(
            _run_candidates(
                db,
                base.where(
                    Property.locality_norm == locality_key,
                    Property.property_type == prop.property_type,
                ),
            )
        )

    # Legal references are always checked: two brokers may write different
    # localities/areas but the same survey number still proves duplication.
    identifier_conditions = []
    fingerprint = str(prop.dedupe_fingerprint or "")
    if fingerprint:
        identifier_conditions.append(Property.dedupe_fingerprint == fingerprint)
    survey = _text(prop.survey_number)
    if survey:
        identifier_conditions.append(func.lower(Property.survey_number) == survey)
    cts = _text(prop.cts_number)
    if cts:
        identifier_conditions.append(func.lower(Property.cts_number) == cts)
    rera = _text(prop.rera_id)
    if rera:
        identifier_conditions.append(func.lower(Property.rera_id) == rera)
    if identifier_conditions:
        _add(_run_candidates(db, base.where(or_(*identifier_conditions))))

    # Fallback 1: same pincode (locality spelling differs between brokers).
    if len(candidates) < WIDEN_BELOW and prop.pincode:
        _add(_run_candidates(db, base.where(Property.pincode == prop.pincode)))

    # Fallback 2: same type within a price band.
    band = proximity_band(prop.price_inr)
    if len(candidates) < WIDEN_BELOW and band is not None:
        _add(
            _run_candidates(
                db,
                base.where(
                    Property.property_type == prop.property_type,
                    Property.price_inr >= band[0],
                    Property.price_inr <= band[1],
                ),
            )
        )

    # Last resort when a listing has no locality at all: same type, recent rows.
    if not candidates:
        _add(
            _run_candidates(
                db, base.where(Property.property_type == prop.property_type), limit=50
            )
        )
    return candidates


def find_property_duplicates(
    db: Session,
    prop: Property,
    *,
    threshold: float | None = None,
    limit: int = 5,
) -> list[tuple[Property, float, list[str]]]:
    """Return likely duplicates of ``prop`` sorted by descending score.

    Soft-deleted / already-merged rows and listings of a different transaction
    type are never returned.  ``threshold`` defaults to the ``dedupe_review_threshold``
    runtime setting.
    """
    if prop is None or prop.id is None:
        return []
    if prop.deleted_at is not None or prop.duplicate_of_id is not None:
        return []
    if threshold is None:
        threshold = settings_store.get_float(db, "dedupe_review_threshold", 0.75)
    threshold = max(0.0, min(1.0, float(threshold)))
    limit = max(1, int(limit or 5))

    # Persist the fingerprint opportunistically; it makes later scans cheap.
    if not prop.dedupe_fingerprint:
        prop.dedupe_fingerprint = fingerprint_property(prop)
        db.flush()

    scored: list[tuple[Property, float, list[str]]] = []
    for candidate in _blocked_candidates(db, prop):
        if candidate.deleted_at is not None or candidate.duplicate_of_id is not None:
            continue
        if _text(candidate.transaction_type) != _text(prop.transaction_type):
            continue
        score, reasons = score_property_pair(prop, candidate)
        if score >= threshold:
            scored.append((candidate, score, reasons))

    scored.sort(key=lambda item: (-item[1], item[0].id))
    return scored[:limit]
