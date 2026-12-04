"""Explainable buyer-requirement × property matching.

``score_pair`` returns a 0-100 score plus a list of human reasons shaped as
``{"label", "detail", "impact", "points"}``.  ``impact`` is one of
``blocker | negative | neutral | positive`` so the UI can colour the explanation
without parsing text.  Matches are persisted idempotently on the
``(property_id, requirement_id)`` unique pair and the score/reasons are refreshed
on every run, which is what makes the Matches screen always-current.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Contact, Locality, Match, Property, Requirement
from app.models.enums import (
    LIVE_PROPERTY_STATUSES,
    MatchStatus,
    RequirementIntent,
    RequirementStatus,
)
from app.schemas.property import PropertyMini
from app.schemas.requirement import MatchRead, RequirementRead
from app.services import catalog, settings_store
from app.utils.text import normalize_locality_key
from app.utils.time import utcnow

TXN_FOR_INTENT = {RequirementIntent.BUY: "sale", RequirementIntent.RENT: "rent"}
OPEN_REQUIREMENT_STATUSES = (
    RequirementStatus.NEW,
    RequirementStatus.MATCHING,
    RequirementStatus.SHARED,
)
#: Requirement statuses that a refresh sweep touches.
REFRESH_REQUIREMENT_STATUSES = (RequirementStatus.NEW, RequirementStatus.MATCHING)

#: Component maxima (they sum to 100).
WEIGHT_BUDGET = 25.0
WEIGHT_LOCALITY = 25.0
WEIGHT_TYPE = 10.0
WEIGHT_BHK = 15.0
WEIGHT_AREA = 10.0
WEIGHT_AMENITIES = 5.0
WEIGHT_FRESHNESS = 10.0

#: Over-budget tolerance: >125% is excluded, >110% is capped to a low score.
BUDGET_EXCLUDE_RATIO = 1.25
BUDGET_HEAVY_PENALTY_RATIO = 1.10
HEAVY_PENALTY_SCORE_CAP = 45.0


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _text(value: Any) -> str:
    return str(value or "").strip().lower()


def _reason(
    label: str, detail: str, impact: str = "neutral", points: float | None = None
) -> dict[str, Any]:
    return {"label": label, "detail": detail, "impact": impact, "points": points}


def _blocker(label: str, detail: str) -> dict[str, Any]:
    return _reason(label, detail, "blocker", 0.0)


def _impact(points: float, maximum: float) -> str:
    if maximum <= 0:
        return "neutral"
    ratio = points / maximum
    if ratio >= 0.75:
        return "positive"
    if ratio <= 0.25:
        return "negative"
    return "neutral"


def _bhk_preferences(req: Requirement) -> list[float]:
    values: list[float] = []
    for raw in req.bhk or []:
        try:
            number = float(raw)
        except (TypeError, ValueError):
            continue
        if 0 < number <= 20:
            values.append(number)
    return values


def _pincode_set(req: Requirement) -> set[str]:
    return {str(pin).strip() for pin in (req.pincodes or []) if str(pin).strip()}


def _requested_localities(req: Requirement) -> set[str]:
    keys: set[str] = set()
    for value in req.localities or []:
        key = normalize_locality_key(str(value))
        if key:
            keys.add(key)
    return keys


def _property_locality_keys(db: Session, prop: Property) -> set[str]:
    keys: set[str] = set()
    for value in (prop.locality_norm, prop.locality):
        key = normalize_locality_key(value)
        if key:
            keys.add(key)
    if getattr(prop, "locality_id", None):
        locality = db.get(Locality, prop.locality_id)
        if locality is not None:
            for value in (locality.name, *[str(alias) for alias in (locality.aliases or [])]):
                key = normalize_locality_key(value)
                if key:
                    keys.add(key)
    return keys


def _locality_overlap(requested: set[str], available: set[str]) -> bool:
    if requested & available:
        return True
    # Tolerant canonical compare: "kothrud pune" vs "kothrud" is a match.
    for left in requested:
        for right in available:
            if len(left) >= 4 and len(right) >= 4 and (left in right or right in left):
                return True
    return False


def _property_age_days(prop: Property) -> int | None:
    stamp = _as_aware(prop.last_seen_at or prop.created_at)
    if stamp is None:
        return None
    return max(0, (utcnow() - stamp).days)


def _score_budget(
    prop: Property, req: Requirement
) -> tuple[float, list[dict[str, Any]], bool, bool]:
    """Return ``(points, reasons, heavy_penalty, excluded)``."""
    price = prop.price_inr
    budget_max = req.budget_max
    budget_min = req.budget_min
    if price is None:
        return (
            10.0,
            [_reason("Price unknown", "The listing has no price yet.", "neutral", 10.0)],
            False,
            False,
        )
    if budget_max is None:
        return (
            12.5,
            [_reason("No budget given", "The requirement has no maximum budget.", "neutral", 12.5)],
            False,
            False,
        )
    ratio = float(price) / float(budget_max) if budget_max else 99.0
    if ratio > BUDGET_EXCLUDE_RATIO:
        return (
            0.0,
            [
                _blocker(
                    "Over budget",
                    f"₹{price:,} is {ratio:.0%} of the ₹{budget_max:,} budget (limit 125%).",
                )
            ],
            False,
            True,
        )
    if ratio > BUDGET_HEAVY_PENALTY_RATIO:
        return (
            0.0,
            [
                _reason(
                    "Over budget",
                    f"₹{price:,} is {(ratio - 1):.0%} above the ₹{budget_max:,} budget.",
                    "negative",
                    0.0,
                )
            ],
            True,
            False,
        )
    if ratio <= 1.0:
        if budget_min and price < budget_min:
            factor = max(0.0, min(1.0, float(price) / float(budget_min)))
            points = round(WEIGHT_BUDGET * (0.6 + 0.4 * factor), 1)
            return (
                points,
                [
                    _reason(
                        "Below budget range",
                        f"₹{price:,} is below the ₹{budget_min:,}-₹{budget_max:,} range.",
                        _impact(points, WEIGHT_BUDGET),
                        points,
                    )
                ],
                False,
                False,
            )
        return (
            WEIGHT_BUDGET,
            [
                _reason(
                    "Within budget",
                    f"₹{price:,} fits the ₹{budget_max:,} budget.",
                    "positive",
                    WEIGHT_BUDGET,
                )
            ],
            False,
            False,
        )
    # 100% < ratio <= 110%
    points = round(WEIGHT_BUDGET * (1 - (ratio - 1) / 0.10) * 0.6, 1)
    return (
        points,
        [
            _reason(
                "Slightly over budget",
                f"₹{price:,} is {(ratio - 1):.1%} above the ₹{budget_max:,} budget.",
                _impact(points, WEIGHT_BUDGET),
                points,
            )
        ],
        False,
        False,
    )


def _score_bhk(prop: Property, req: Requirement) -> tuple[float, dict[str, Any]]:
    preferences = _bhk_preferences(req)
    if not preferences:
        return 9.0, _reason("No BHK preference", "Any configuration is acceptable.", "neutral", 9.0)
    if prop.bhk is None:
        return 7.0, _reason("BHK unknown", "The listing does not state its BHK.", "neutral", 7.0)
    difference = min(abs(float(prop.bhk) - value) for value in preferences)
    wanted = ", ".join(f"{value:g}" for value in preferences)
    if difference < 0.01:
        return 15.0, _reason(
            "BHK match", f"{prop.bhk:g} BHK exactly requested ({wanted}).", "positive", 15.0
        )
    if difference <= 0.5:
        return 12.0, _reason(
            "BHK almost match",
            f"{prop.bhk:g} BHK is within half a BHK of {wanted}.",
            "positive",
            12.0,
        )
    if difference <= 1.0:
        return 7.0, _reason(
            "BHK close",
            f"{prop.bhk:g} BHK is one away from the requested {wanted}.",
            "neutral",
            7.0,
        )
    return 0.0, _reason(
        "BHK mismatch", f"{prop.bhk:g} BHK does not match the requested {wanted}.", "negative", 0.0
    )


def _score_area(prop: Property, req: Requirement) -> tuple[float, dict[str, Any]]:
    area_min, area_max = req.area_min_sqft, req.area_max_sqft
    if area_min is None and area_max is None:
        return 6.0, _reason("No area preference", "Any size is acceptable.", "neutral", 6.0)
    area = prop.area_sqft
    if area is None:
        return 4.0, _reason("Area unknown", "The listing does not state its area.", "neutral", 4.0)
    low = float(area_min or 0)
    high = float(area_max) if area_max is not None else float("inf")
    wanted = f"{area_min or '—'}-{area_max or '—'} sqft"
    if low <= area <= high:
        return 10.0, _reason(
            "Area match", f"{area:g} sqft is inside the requested {wanted}.", "positive", 10.0
        )
    gap = (low - area) / max(low, 1.0) if area < low else (area - high) / max(high, 1.0)
    if gap <= 0.10:
        return 6.0, _reason(
            "Area close", f"{area:g} sqft is within 10% of {wanted}.", "neutral", 6.0
        )
    if gap <= 0.25:
        return 3.0, _reason(
            "Area off", f"{area:g} sqft is {gap:.0%} outside {wanted}.", "negative", 3.0
        )
    return 0.0, _reason(
        "Area mismatch", f"{area:g} sqft is far outside {wanted}.", "negative", 0.0
    )


def _floor_matches(preference: str | None, prop: Property) -> bool | None:
    """``True/False`` when the floor preference is interpretable, else ``None``."""
    text = _text(preference)
    if not text or prop.floor_no is None:
        return None
    floor = prop.floor_no or 0
    if "ground" in text:
        return floor == 0
    if "top" in text or "terrace" in text:
        return prop.total_floors is not None and floor == prop.total_floors
    if "high" in text:
        return floor >= 3
    if "mid" in text:
        return 1 <= floor < 3
    if "low" in text:
        return floor <= 1
    return None


def _score_amenities(prop: Property, req: Requirement) -> tuple[float, dict[str, Any]]:
    points = 0.0
    notes: list[str] = []
    if req.furnishing:
        if _text(prop.furnishing) == _text(req.furnishing):
            points += 2.0
            notes.append(f"{req.furnishing} furnished")
        elif not prop.furnishing:
            points += 1.0
            notes.append("furnishing unknown")
        else:
            notes.append(f"furnishing {prop.furnishing} (wanted {req.furnishing})")
    else:
        points += 1.2
    if req.parking_required is not None:
        if req.parking_required is False:
            points += 1.5
            notes.append("parking not required")
        elif prop.parking:
            points += 1.5
            notes.append(f"parking available ({prop.parking})")
        else:
            notes.append("parking missing")
    else:
        points += 0.9
    if req.floor_preference:
        matched = _floor_matches(req.floor_preference, prop)
        if matched is True:
            points += 1.5
            notes.append(f"floor matches ({req.floor_preference})")
        elif matched is None:
            points += 0.75
            notes.append("floor preference cannot be verified")
    else:
        points += 0.9
    points = round(min(points, WEIGHT_AMENITIES), 2)
    detail = ", ".join(notes) if notes else "No specific furnishing/parking preference."
    return points, _reason(
        "Comfort features", detail, _impact(points, WEIGHT_AMENITIES), points
    )


def _score_freshness(prop: Property, req: Requirement) -> tuple[float, dict[str, Any]]:
    age = _property_age_days(prop)
    if age is None:
        fresh = 5.0
        age_text = "age unknown"
    elif age <= 7:
        fresh = 10.0
        age_text = "listed in the last week"
    elif age <= 30:
        fresh = 8.0
        age_text = f"listed {age} days ago"
    elif age <= 90:
        fresh = 5.0
        age_text = f"listed {age} days ago"
    else:
        fresh = 2.0
        age_text = f"listed {age} days ago"
    urgency = _text(req.urgency)
    if urgency == "immediate":
        ready = _text(prop.availability) in {"ready", "available_now"}
        possession = prop.possession_date
        soon = possession is not None and possession <= date.today() + timedelta(days=7)
        urgency_points = 10.0 if (ready or soon) else 4.0
        urgency_text = "immediate possession" if ready or soon else "not immediately available"
    elif urgency == "one_to_three_months":
        urgency_points = 8.0
        urgency_text = "1-3 month urgency"
    elif urgency == "three_to_six_months":
        urgency_points = 6.0
        urgency_text = "3-6 month urgency"
    elif urgency == "flexible":
        urgency_points = 7.0
        urgency_text = "flexible timing"
    else:
        urgency_points = 6.0
        urgency_text = "no urgency given"
    points = round(0.6 * fresh + 0.4 * urgency_points, 2)
    return points, _reason(
        "Freshness & urgency",
        f"Listing {age_text}; {urgency_text}.",
        _impact(points, WEIGHT_FRESHNESS),
        points,
    )


def score_pair(
    db: Session, prop: Property, req: Requirement
) -> tuple[float, list[dict[str, Any]]]:
    """Score a matching requirement/property pair from 0 to 100.

    Hard constraints (transaction intent, property type, budget ceiling of 125%
    and requested locality) return ``0.0`` with a single ``blocker`` reason; every
    accepted pair gets component-by-component explanations.
    """
    if prop is None or req is None:
        return 0.0, [_blocker("Missing record", "Requirement or property is missing.")]
    if prop.deleted_at is not None or prop.duplicate_of_id is not None:
        return (
            0.0,
            [
                _blocker(
                    "Inactive listing",
                    "This listing is deleted or merged as a duplicate.",
                )
            ],
        )
    if req.deleted_at is not None:
        return 0.0, [_blocker("Closed requirement", "This requirement is no longer active.")]

    intent = _text(req.intent)
    expected_transaction = TXN_FOR_INTENT.get(intent)
    if expected_transaction is None:
        return 0.0, [_blocker("No intent", "The requirement does not say buy or rent.")]
    if _text(prop.transaction_type) != expected_transaction:
        return (
            0.0,
            [
                _blocker(
                    "Sale/rent mismatch",
                    f"{intent.title()} requirement cannot match a {prop.transaction_type} listing.",
                )
            ],
        )

    # --- property type (hard) --------------------------------------------
    requested_types = [t for t in (_text(value) for value in (req.property_types or [])) if t]
    prop_type = _text(prop.property_type)
    type_reasons: list[dict[str, Any]] = []
    if requested_types:
        if prop_type not in requested_types:
            return (
                0.0,
                [
                    _blocker(
                        "Property type mismatch",
                        f"{prop.property_type} is not in the requested types "
                        f"({', '.join(requested_types)}).",
                    )
                ],
            )
        type_points = WEIGHT_TYPE
        type_reasons.append(
            _reason(
                "Property type match",
                f"{prop.property_type} is exactly what was requested.",
                "positive",
                type_points,
            )
        )
    else:
        type_points = 6.0
        type_reasons.append(
            _reason("Any property type", "No property type was specified.", "neutral", type_points)
        )

    # --- locality (hard) ---------------------------------------------------
    requested_localities = _requested_localities(req)
    available_localities = _property_locality_keys(db, prop)
    pincodes = _pincode_set(req)
    locality_reasons: list[dict[str, Any]] = []
    if requested_localities:
        if _locality_overlap(requested_localities, available_localities):
            locality_points = WEIGHT_LOCALITY
            locality_reasons.append(
                _reason(
                    "Locality match",
                    f"{prop.locality or 'Locality'} is in the requested localities.",
                    "positive",
                    locality_points,
                )
            )
        elif pincodes and prop.pincode and str(prop.pincode) in pincodes:
            locality_points = 10.0
            locality_reasons.append(
                _reason(
                    "Pincode match instead",
                    (
                        f"{prop.locality or 'Locality'} differs but pincode "
                        f"{prop.pincode} is requested."
                    ),
                    "neutral",
                    locality_points,
                )
            )
        else:
            return (
                0.0,
                [
                    _blocker(
                        "Locality mismatch",
                        f"{prop.locality or 'Unknown locality'} is outside the requested "
                        f"({', '.join(sorted(requested_localities))}).",
                    )
                ],
            )
    elif pincodes:
        if prop.pincode and str(prop.pincode) in pincodes:
            locality_points = WEIGHT_LOCALITY
            locality_reasons.append(
                _reason(
                    "Pincode match",
                    f"Pincode {prop.pincode} is requested.",
                    "positive",
                    locality_points,
                )
            )
        else:
            locality_points = 8.0
            locality_reasons.append(
                _reason(
                    "Pincode differs",
                    "The requirement only lists pincodes; this one differs.",
                    "negative",
                    locality_points,
                )
            )
    else:
        locality_points = 17.5
        locality_reasons.append(
            _reason(
                "No locality preference",
                "The requirement accepts any locality.",
                "neutral",
                locality_points,
            )
        )

    # --- scored components -------------------------------------------------
    budget_points, budget_reasons, heavy_penalty, excluded = _score_budget(prop, req)
    if excluded:
        return 0.0, budget_reasons
    bhk_points, bhk_reason = _score_bhk(prop, req)
    area_points, area_reason = _score_area(prop, req)
    comfort_points, comfort_reason = _score_amenities(prop, req)
    fresh_points, fresh_reason = _score_freshness(prop, req)

    total = (
        budget_points
        + locality_points
        + type_points
        + bhk_points
        + area_points
        + comfort_points
        + fresh_points
    )
    if heavy_penalty:
        total = min(total, HEAVY_PENALTY_SCORE_CAP)
    total = round(max(0.0, min(100.0, total)), 1)

    reasons = [
        *budget_reasons,
        *locality_reasons,
        *type_reasons,
        bhk_reason,
        area_reason,
        comfort_reason,
        fresh_reason,
    ]
    return total, reasons


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _candidate_properties(db: Session, req: Requirement, cap: int = 500) -> list[Property]:
    expected_transaction = TXN_FOR_INTENT.get(_text(req.intent))
    if expected_transaction is None:
        return []
    stmt = (
        select(Property)
        .where(
            Property.deleted_at.is_(None),
            Property.duplicate_of_id.is_(None),
            Property.transaction_type == expected_transaction,
            Property.status.in_(LIVE_PROPERTY_STATUSES),
        )
        .order_by(Property.id.desc())
        .limit(cap)
    )
    return list(db.execute(stmt).scalars().all())


def _candidate_requirements(db: Session, prop: Property, cap: int = 500) -> list[Requirement]:
    property_transaction = _text(prop.transaction_type)
    intents = [
        intent for intent, txn in TXN_FOR_INTENT.items() if txn == property_transaction
    ]
    if not intents:
        return []
    stmt = (
        select(Requirement)
        .where(
            Requirement.deleted_at.is_(None),
            Requirement.intent.in_(intents),
            Requirement.status.in_(OPEN_REQUIREMENT_STATUSES),
        )
        .order_by(Requirement.id.desc())
        .limit(cap)
    )
    return list(db.execute(stmt).scalars().all())


def _upsert_match(
    db: Session, prop: Property, req: Requirement, score: float, reasons: list[dict]
) -> tuple[Match, bool, bool]:
    """Return ``(match, created, changed)`` for one pair."""
    match = db.execute(
        select(Match).where(Match.property_id == prop.id, Match.requirement_id == req.id)
    ).scalar_one_or_none()
    if match is None:
        match = Match(
            property_id=prop.id,
            requirement_id=req.id,
            score=score,
            reasons=reasons,
            status=MatchStatus.SUGGESTED,
        )
        db.add(match)
        return match, True, True
    changed = abs(float(match.score or 0.0) - score) > 0.05 or list(match.reasons or []) != reasons
    if changed:
        match.score = score
        match.reasons = reasons
    return match, False, changed


def _persist(
    db: Session,
    req: Requirement,
    scored: list[tuple[Property, float, list[dict]]],
    *,
    limit: int,
) -> tuple[list[Match], int, int]:
    selected = scored[:limit]
    created = updated = 0
    matches: list[Match] = []
    for prop, score, reasons in selected:
        match, was_created, changed = _upsert_match(db, prop, req, score, reasons)
        if was_created:
            created += 1
        elif changed:
            updated += 1
        matches.append(match)
    if selected:
        db.flush()
    matches.sort(key=lambda item: float(item.score or 0.0), reverse=True)
    return matches, created, updated


def _run_requirement(
    db: Session, req: Requirement, limit: int, min_score: float
) -> tuple[list[Match], int, int]:
    scored: list[tuple[Property, float, list[dict]]] = []
    for prop in _candidate_properties(db, req):
        score, reasons = score_pair(db, prop, req)
        if score <= 0 or score < min_score:
            continue
        scored.append((prop, score, reasons))
    scored.sort(key=lambda item: (-item[1], item[0].id))
    matches, created, updated = _persist(db, req, scored, limit=limit)
    req.last_matched_at = utcnow()
    if matches and (req.status or RequirementStatus.NEW) == RequirementStatus.NEW:
        req.status = RequirementStatus.MATCHING
    db.flush()
    return matches, created, updated


def _normalise_limit(limit: int | None, default: int = 8) -> int:
    try:
        value = int(limit if limit is not None else default)
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, 50))


def _resolve_min_score(db: Session, min_score: float | None) -> float:
    if min_score is None:
        return max(0.0, settings_store.get_float(db, "match_min_score", 55.0))
    return max(0.0, float(min_score))


def match_requirement(
    db: Session,
    req: Requirement,
    *,
    limit: int = 8,
    min_score: float | None = None,
) -> list[Match]:
    """Score every eligible listing against ``req`` and upsert the top matches."""
    if req is None or req.id is None:
        return []
    matches, _created, _updated = _run_requirement(
        db,
        req,
        _normalise_limit(limit),
        _resolve_min_score(db, min_score),
    )
    return matches


def match_property(
    db: Session,
    prop: Property,
    *,
    limit: int = 8,
    min_score: float | None = None,
) -> list[Match]:
    """Find open requirements that ``prop`` satisfies (persisting the matches)."""
    if prop is None or prop.id is None:
        return []
    if prop.deleted_at is not None or prop.duplicate_of_id is not None:
        return []
    threshold = _resolve_min_score(db, min_score)
    top_limit = _normalise_limit(limit)
    collected: list[Match] = []
    for req in _candidate_requirements(db, prop):
        scored: list[tuple[Property, float, list[dict]]] = []
        score, reasons = score_pair(db, prop, req)
        if score > 0 and score >= threshold:
            scored.append((prop, score, reasons))
        matches, _created, _updated = _persist(db, req, scored, limit=1)
        if matches:
            collected.extend(matches)
        req.last_matched_at = utcnow()
        if matches and (req.status or RequirementStatus.NEW) == RequirementStatus.NEW:
            req.status = RequirementStatus.MATCHING
    db.flush()
    collected.sort(key=lambda item: float(item.score or 0.0), reverse=True)
    return collected[:top_limit]


def refresh_matches(db: Session, *, limit: int = 500) -> dict[str, int]:
    """Re-run matching for open requirements.

    Returns ``{"created": n, "updated": n, "requirements": n, "matches": n}``.
    Safe to call repeatedly: match rows are updated, never duplicated.
    """
    try:
        cap = max(1, int(limit or 500))
    except (TypeError, ValueError):
        cap = 500
    threshold = _resolve_min_score(db, None)
    stmt = (
        select(Requirement)
        .where(
            Requirement.deleted_at.is_(None),
            Requirement.status.in_(REFRESH_REQUIREMENT_STATUSES),
        )
        .order_by(Requirement.id)
        .limit(cap)
    )
    created = updated = total = 0
    requirements = list(db.execute(stmt).scalars().all())
    for req in requirements:
        matches, was_created, was_updated = _run_requirement(db, req, 8, threshold)
        created += was_created
        updated += was_updated
        total += len(matches)
    db.flush()
    return {
        "created": created,
        "updated": updated,
        "requirements": len(requirements),
        "matches": total,
    }


# ---------------------------------------------------------------------------
# Serialisation helpers (shared with the API layer)
# ---------------------------------------------------------------------------


def property_mini(prop: Property) -> PropertyMini:
    """Build a :class:`PropertyMini` from an ORM row (PropertyMini is not ORM-aware)."""
    return PropertyMini(
        id=prop.id,
        code=prop.code,
        title=prop.title,
        transaction_type=prop.transaction_type,
        property_type=prop.property_type,
        locality=prop.locality,
        price_inr=prop.price_inr,
        area_sqft=prop.area_sqft,
        bhk=prop.bhk,
        status=prop.status,
    )


def requirement_read(db: Session, req: Requirement) -> RequirementRead:
    """Build the UI-facing requirement model, with contact and match stats."""
    item = RequirementRead.model_validate(req)
    if req.contact_id:
        contact = db.get(Contact, req.contact_id)
        if contact is not None:
            item.contact_name = catalog.contact_display_name(contact)
            item.contact_phone = contact.phone_e164
    matches = list(
        db.execute(
            select(Match.score).where(Match.requirement_id == req.id).order_by(Match.score.desc())
        )
        .scalars()
        .all()
    )
    item.match_count = len(matches)
    item.best_match_score = float(matches[0]) if matches else None
    return item


def match_to_read(db: Session, match: Match) -> MatchRead:
    """Build the UI-facing match model with the property/requirement snapshots."""
    item = MatchRead.model_validate(match)
    prop = db.get(Property, match.property_id)
    if prop is not None:
        item.property = property_mini(prop)
    req = db.get(Requirement, match.requirement_id)
    if req is not None:
        item.requirement = requirement_read(db, req)
    return item


def matches_to_read(db: Session, matches: list[Match]) -> list[MatchRead]:
    return [match_to_read(db, match) for match in matches]
