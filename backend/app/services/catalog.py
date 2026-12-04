"""Entity catalogue: create/update/normalise contacts, properties and requirements.

This module is the single write path for business entities.  It owns:

* vocabulary validation (transaction/property type, status),
* canonicalisation (phone → E.164, price → rupees, area → sq.ft., locality →
  gazetteer entry, pincode, price per sq.ft.),
* title generation and completeness scoring,
* audit logging and property reference codes.

The NLP helpers from ``app.services.nlp`` (written by another module) are used
when available with small local fallbacks so this module never blocks the app.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError, ValidationError
from app.models import Contact, Locality, Property, Requirement
from app.models.enums import (
    AVAILABILITY_VALUES,
    FURNISHING_VALUES,
    LIVE_PROPERTY_STATUSES,
    OWNERSHIP_VALUES,
    PROPERTY_STATUS_VALUES,
    PROPERTY_TYPE_LABELS,
    PROPERTY_TYPE_VALUES,
    REQUIREMENT_INTENT_VALUES,
    REQUIREMENT_STATUS_VALUES,
    TRANSACTION_VALUES,
    URGENCY_VALUES,
)
from app.schemas.extraction import ExtractedProperty, ExtractedRequirement
from app.services import settings_store
from app.services.audit import assign_property_code, record_audit
from app.utils.jsonable import model_to_dict
from app.utils.text import (
    normalize_locality_key,
    normalize_name,
    title_case_locality,
    truncate,
)
from app.utils.time import utcnow

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Vocabularies / conversions
# ---------------------------------------------------------------------------

TRANSACTION_TYPES = set(TRANSACTION_VALUES)
PROPERTY_TYPES = set(PROPERTY_TYPE_VALUES)
PROPERTY_STATUS = set(PROPERTY_STATUS_VALUES)
REQUIREMENT_INTENTS = set(REQUIREMENT_INTENT_VALUES)
REQUIREMENT_STATUS = set(REQUIREMENT_STATUS_VALUES)
URGENCY_VALUES_SET = set(URGENCY_VALUES)
FURNISHING_VALUES_SET = set(FURNISHING_VALUES)
AVAILABILITY_VALUES_SET = set(AVAILABILITY_VALUES)
OWNERSHIP_VALUES_SET = set(OWNERSHIP_VALUES)

UNIT_FACTORS: dict[str, float] = {
    "sqft": 1.0,
    "sq_ft": 1.0,
    "sq ft": 1.0,
    "square feet": 1.0,
    "square foot": 1.0,
    "sqft.": 1.0,
    "sqm": 10.7639,
    "sq_m": 10.7639,
    "sq m": 10.7639,
    "square meter": 10.7639,
    "square metre": 10.7639,
    "sqyd": 9.0,
    "sq yd": 9.0,
    "gaj": 9.0,
    "square yard": 9.0,
    "guntha": 1089.0,
    "gunthas": 1089.0,
    "acre": 43560.0,
    "acres": 43560.0,
    "hectare": 107639.0,
    "hectares": 107639.0,
    "bigha": 17424.0,
    "cent": 435.6,
    "cents": 435.6,
    "चौ.फूट": 1.0,
    "चौफूट": 1.0,
    "स्क्वेअर फूट": 1.0,
    "गुंठा": 1089.0,
    "एकर": 43560.0,
    "हेक्टर": 107639.0,
    "गज": 9.0,
    "वर्ग मीटर": 10.7639,
}

PROPERTY_FIELDS = {
    "title",
    "description",
    "transaction_type",
    "property_type",
    "status",
    "city",
    "locality",
    "pincode",
    "address",
    "landmark",
    "latitude",
    "longitude",
    "area_sqft",
    "area_input_value",
    "area_input_unit",
    "carpet_area_sqft",
    "plot_area_sqft",
    "bhk",
    "bathrooms",
    "balconies",
    "floor_no",
    "total_floors",
    "floor_text",
    "age_years",
    "furnishing",
    "parking",
    "facing",
    "ownership_type",
    "availability",
    "possession_date",
    "price_inr",
    "price_negotiable",
    "deposit_inr",
    "maintenance_inr",
    "brokerage",
    "price_notes",
    "rera_id",
    "survey_number",
    "cts_number",
    "khata_number",
    "land_use",
    "title_clear",
    "legal_notes",
    "amenities",
    "photos",
    "notes",
    "source_channel",
    "source_label",
    "verified",
    "verification_notes",
    "source_contact_id",
    "source_message_id",
    "confidence",
    "last_seen_at",
}

REQUIREMENT_FIELDS = {
    "contact_id",
    "intent",
    "status",
    "property_types",
    "localities",
    "pincodes",
    "budget_min",
    "budget_max",
    "area_min_sqft",
    "area_max_sqft",
    "bhk",
    "furnishing",
    "floor_preference",
    "facing_preference",
    "parking_required",
    "loan_required",
    "possession_by",
    "urgency",
    "purpose",
    "notes",
    "language",
    "confidence",
    "source_channel",
    "source_message_id",
    "source_contact_id",
}

AMENITY_ALIASES = {
    "lift": "Lift",
    "elevator": "Lift",
    "parking": "Parking",
    "car parking": "Parking",
    "swimming pool": "Swimming Pool",
    "pool": "Swimming Pool",
    "gym": "Gym",
    "gymnasium": "Gym",
    "security": "24x7 Security",
    "24x7 security": "24x7 Security",
    "cctv": "CCTV",
    "power backup": "Power Backup",
    "generator": "Power Backup",
    "garden": "Garden",
    "children park": "Children's Park",
    "clubhouse": "Clubhouse",
    "club house": "Clubhouse",
    "play area": "Play Area",
    "water supply": "24x7 Water",
    "piped gas": "Piped Gas",
    "vaastu": "Vaastu Compliant",
    "vastu": "Vaastu Compliant",
    "modular kitchen": "Modular Kitchen",
    "servant room": "Servant Room",
    "study room": "Study Room",
    "terrace": "Terrace",
    "balcony": "Balcony",
}


# ---------------------------------------------------------------------------
# Small normalisation helpers (fallbacks when app.services.nlp is unavailable)
# ---------------------------------------------------------------------------


def _nlp():
    try:
        from app.services import nlp  # type: ignore

        return nlp
    except Exception:  # pragma: no cover - module being built in parallel
        return None


def normalize_phone(raw: str | None) -> str | None:
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "normalize_phone"):
        try:
            return nlp.normalize_phone(raw)
        except Exception:  # pragma: no cover
            logger.debug("nlp.normalize_phone failed, using fallback", exc_info=True)
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if digits.startswith("0091"):
        digits = digits[4:]
    if digits.startswith("91") and len(digits) == 12:
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if 10 <= len(digits) <= 15:
        return f"+{digits}"
    return None


def normalize_area(value: float | None, unit: str | None) -> float | None:
    if value is None:
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    key = (unit or "sqft").strip().lower().replace(".", "").replace("-", " ")
    key = " ".join(key.split())
    factor = UNIT_FACTORS.get(key)
    if factor is None:
        factor = UNIT_FACTORS.get(key.replace(" ", "_"))
    if factor is None:
        nlp = _nlp()
        if nlp is not None and hasattr(nlp, "convert_area"):
            try:
                return nlp.convert_area(value, key)
            except Exception:  # pragma: no cover
                pass
        factor = 1.0 if "ft" in key or "sq" in key and "m" not in key else None
    if factor is None:
        return None
    return round(value * factor, 2)


def normalize_unit(unit: str | None) -> str:
    if not unit:
        return "sqft"
    key = unit.strip().lower().replace(".", "").replace("-", " ")
    key = " ".join(key.split())
    if key in {"sqft", "sq ft", "square feet", "square foot", "sqft", "चौ फूट", "चौ.फूट"}:
        return "sqft"
    if key in {"sqm", "sq m", "square meter", "square metre", "वर्ग मीटर"}:
        return "sqm"
    if key in {"sqyd", "sq yd", "gaj", "square yard", "गज"}:
        return "sqyd"
    if key in {"guntha", "gunthas", "गुंठा"}:
        return "guntha"
    if key in {"acre", "acres", "एकर"}:
        return "acre"
    if key in {"hectare", "hectares", "हेक्टर"}:
        return "hectare"
    if key in {"bigha"}:
        return "bigha"
    if key in {"cent", "cents"}:
        return "cent"
    return "sqft"


def _coerce_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(round(float(value)))
    text = str(value).lower().replace(",", "").replace("₹", "").replace("rs", "").strip()
    if not text:
        return None
    multiplier = 1
    for suffix, factor in (("crore", 10_000_000), ("cr", 10_000_000), ("lakh", 100_000), ("lac", 100_000), ("l", 100_000), ("k", 1_000)):
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
            multiplier = factor
            break
    try:
        return int(float(text) * multiplier)
    except (TypeError, ValueError):
        return None


def _coerce_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(str(value).replace(",", ""))
        return number if number >= 0 else None
    except (TypeError, ValueError):
        return None


def _clean_amenities(items: Any) -> list[str]:
    if not items:
        return []
    if isinstance(items, str):
        items = [part.strip() for part in re.split(r"[,;/\n]", items)]
    out: list[str] = []
    for item in items:
        if not item:
            continue
        text = str(item).strip()
        canonical = AMENITY_ALIASES.get(text.lower(), text.title() if text.islower() else text)
        if canonical and canonical not in out:
            out.append(canonical[:80])
    return out[:40]


def _clean_pincode(value: Any) -> str | None:
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    return digits if len(digits) == 6 else None


def _clean_list_of_strings(values: Any) -> list[str]:
    if not values:
        return []
    if isinstance(values, str):
        values = [part.strip() for part in re.split(r"[,;/]", values)]
    out: list[str] = []
    for value in values:
        text = str(value).strip()
        if text and text not in out:
            out.append(text[:120])
    return out


def _clean_bhk_list(values: Any) -> list[float]:
    if not values:
        return []
    if not isinstance(values, (list, tuple, set)):
        values = [values]
    out: list[float] = []
    for value in values:
        number = _coerce_float(value)
        if number and 0 < number <= 20 and number not in out:
            out.append(number)
    return sorted(out)


def _fingerprint(*parts: Any) -> str:
    raw = "|".join(str(part) for part in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Locality resolution (database gazetteer with per-session cache)
# ---------------------------------------------------------------------------


def _locality_index(db: Session) -> dict[str, dict[str, Any]]:
    cached = db.info.get("locality_index")
    if cached is not None:
        return cached
    index: dict[str, dict[str, Any]] = {}
    rows = db.execute(select(Locality).where(Locality.is_active.is_(True))).scalars().all()
    for row in rows:
        entry = {
            "id": row.id,
            "name": row.name,
            "pincode": row.pincode,
            "city": row.city,
            "ppsf_min": row.ppsf_min,
            "ppsf_max": row.ppsf_max,
            "latitude": row.latitude,
            "longitude": row.longitude,
        }
        index[row.name_norm] = entry
        for alias in row.aliases or []:
            key = normalize_locality_key(str(alias))
            if key:
                index.setdefault(key, entry)
    db.info["locality_index"] = index
    return index


def resolve_locality(
    db: Session, raw: str | None, *, city: str = "Pune"
) -> tuple[str | None, int | None, str | None, float | None, float | None, float]:
    """Resolve free text to (canonical name, id, pincode, lat, lng, confidence)."""
    if not raw:
        return None, None, None, None, None, 0.0
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "normalize_locality"):
        try:
            name, locality_id, confidence = nlp.normalize_locality(db, raw)
            if name:
                entry = _locality_index(db).get(normalize_locality_key(name))
                if entry:
                    return (
                        entry["name"],
                        entry["id"],
                        entry["pincode"],
                        entry["latitude"],
                        entry["longitude"],
                        float(confidence or 0.9),
                    )
                return name, locality_id, None, None, None, float(confidence or 0.8)
        except Exception:  # pragma: no cover
            logger.debug("nlp.normalize_locality failed, using fallback", exc_info=True)
    index = _locality_index(db)
    key = normalize_locality_key(raw)
    if not key:
        return None, None, None, None, None, 0.0
    if key in index:
        entry = index[key]
        return entry["name"], entry["id"], entry["pincode"], entry["latitude"], entry["longitude"], 1.0
    # tolerant match: contains / word overlap
    tokens = set(key.split())
    best: tuple[float, dict[str, Any]] | None = None
    for candidate_key, entry in index.items():
        candidate_tokens = set(candidate_key.split())
        if not candidate_tokens:
            continue
        overlap = len(tokens & candidate_tokens) / max(len(tokens | candidate_tokens), 1)
        if key in candidate_key or candidate_key in key:
            overlap = max(overlap, 0.8)
        if overlap >= 0.6 and (best is None or overlap > best[0]):
            best = (overlap, entry)
    if best:
        entry = best[1]
        return entry["name"], entry["id"], entry["pincode"], entry["latitude"], entry["longitude"], round(best[0], 2)
    return title_case_locality(raw), None, None, None, None, 0.2


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------


def compute_quality_score(kind: str, data: dict[str, Any]) -> float:
    """Rough completeness score (0-100) used in list screens and the quality report."""
    if kind == "property":
        weighted = [
            ("price_inr", 20),
            ("area_sqft", 18),
            ("locality", 16),
            ("property_type", 8),
            ("transaction_type", 8),
            ("bhk", 10),
            ("pincode", 6),
            ("source_contact_id", 6),
            ("description", 4),
            ("photos", 4),
        ]
    elif kind == "requirement":
        weighted = [
            ("property_types", 12),
            ("localities", 20),
            ("budget_max", 22),
            ("budget_min", 6),
            ("bhk", 12),
            ("intent", 12),
            ("contact_id", 10),
            ("urgency", 6),
        ]
    else:
        weighted = [("phone_e164", 55), ("name", 30), ("roles", 15)]
    total = sum(weight for _, weight in weighted)
    earned = 0.0
    for field, weight in weighted:
        value = data.get(field)
        if value not in (None, "", [], 0, False):
            earned += weight
    return round(earned / total * 100, 1) if total else 0.0


def _title_for(bhk: float | None, property_type: str, locality: str | None, city: str) -> str:
    label = PROPERTY_TYPE_LABELS.get(property_type, "Property")
    parts: list[str] = []
    if bhk:
        parts.append(f"{bhk:g} BHK")
    parts.append(label)
    if locality:
        parts.append(f"in {locality}")
    elif city:
        parts.append(f"in {city}")
    return truncate(" ".join(parts), 180)


# ---------------------------------------------------------------------------
# Property normalisation & CRUD
# ---------------------------------------------------------------------------


def normalise_property_payload(db: Session, data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    """Validate + canonicalise a property payload.

    ``partial=True`` is used for PATCH updates: only provided keys are processed.
    """
    out: dict[str, Any] = {}
    provided = {key: value for key, value in data.items() if key in PROPERTY_FIELDS}

    if "transaction_type" in provided:
        txn = str(provided["transaction_type"] or "").strip().lower()
        if txn not in TRANSACTION_TYPES:
            raise ValidationError(f"Unknown transaction type: {provided['transaction_type']}")
        out["transaction_type"] = txn
    if "property_type" in provided:
        ptype = str(provided["property_type"] or "").strip().lower().replace(" ", "_")
        if ptype not in PROPERTY_TYPES:
            raise ValidationError(f"Unknown property type: {provided['property_type']}")
        out["property_type"] = ptype
    if "status" in provided:
        status = str(provided["status"] or "").strip().lower()
        if status not in PROPERTY_STATUS:
            raise ValidationError(f"Unknown property status: {provided['status']}")
        out["status"] = status
    if "furnishing" in provided and provided["furnishing"]:
        furnishing = str(provided["furnishing"]).strip().lower()
        out["furnishing"] = furnishing if furnishing in FURNISHING_VALUES_SET else None
    if "availability" in provided and provided["availability"]:
        availability = str(provided["availability"]).strip().lower()
        out["availability"] = availability if availability in AVAILABILITY_VALUES_SET else None
    if "ownership_type" in provided and provided["ownership_type"]:
        ownership = str(provided["ownership_type"]).strip().lower()
        out["ownership_type"] = ownership if ownership in OWNERSHIP_VALUES_SET else None

    city = str(provided.get("city") or (db.info.get("default_city") or "Pune")).strip() or "Pune"
    if "city" in provided:
        out["city"] = city

    locality_raw = provided.get("locality")
    locality_name, locality_id, locality_pincode, lat, lng, confidence = resolve_locality(db, locality_raw, city=city)
    if locality_name:
        out["locality"] = locality_name
        out["locality_norm"] = normalize_locality_key(locality_name)
        if locality_id:
            out["locality_id"] = locality_id
        if lat is not None and "latitude" not in provided:
            out["latitude"] = lat
        if lng is not None and "longitude" not in provided:
            out["longitude"] = lng
    elif "locality" in provided:
        out["locality"] = None
        out["locality_norm"] = None
        out["locality_id"] = None

    pincode = _clean_pincode(provided.get("pincode")) or (locality_pincode if locality_name and "pincode" in provided else None)
    if "pincode" in provided:
        out["pincode"] = pincode
    elif locality_pincode and not partial:
        out["pincode"] = locality_pincode

    # area: canonical sqft + keep original input
    area_value = _coerce_float(provided.get("area_input_value"))
    if area_value is None and provided.get("area_sqft") is not None:
        area_value = _coerce_float(provided.get("area_sqft"))
    unit = normalize_unit(provided.get("area_input_unit")) if provided.get("area_input_unit") else None
    if "area_sqft" in provided and provided["area_sqft"] is not None:
        area_sqft = _coerce_float(provided["area_sqft"])
        if area_sqft is not None:
            out["area_sqft"] = area_sqft
            if "area_input_value" not in provided:
                out["area_input_value"] = area_sqft
            if "area_input_unit" not in provided:
                out["area_input_unit"] = "sqft"
    elif area_value is not None and unit:
        converted = normalize_area(area_value, unit)
        if converted:
            out["area_sqft"] = converted
        out["area_input_value"] = area_value
        out["area_input_unit"] = unit
    elif area_value is not None:
        out["area_input_value"] = area_value
        out["area_input_unit"] = "sqft"
        out["area_sqft"] = area_value

    if "carpet_area_sqft" in provided:
        out["carpet_area_sqft"] = _coerce_float(provided["carpet_area_sqft"])
    if "plot_area_sqft" in provided:
        out["plot_area_sqft"] = _coerce_float(provided["plot_area_sqft"])
    if "price_inr" in provided:
        price = _coerce_int(provided["price_inr"])
        out["price_inr"] = price
        if price is not None and price <= 0:
            out["price_inr"] = None
    if "deposit_inr" in provided:
        out["deposit_inr"] = _coerce_int(provided["deposit_inr"])
    if "maintenance_inr" in provided:
        out["maintenance_inr"] = _coerce_int(provided["maintenance_inr"])
    for numeric in ("bhk",):
        if numeric in provided:
            value = _coerce_float(provided[numeric])
            out[numeric] = value if value and 0 < value <= 20 else None
    for integer in ("bathrooms", "balconies", "floor_no", "total_floors", "age_years"):
        if integer in provided:
            value = _coerce_int(provided[integer])
            out[integer] = value if value is not None and -10 <= value <= 200 else None
    for text_field in (
        "title",
        "description",
        "address",
        "landmark",
        "floor_text",
        "parking",
        "facing",
        "brokerage",
        "price_notes",
        "rera_id",
        "survey_number",
        "cts_number",
        "khata_number",
        "land_use",
        "legal_notes",
        "notes",
        "source_channel",
        "source_label",
        "verification_notes",
    ):
        if text_field in provided:
            value = provided[text_field]
            out[text_field] = None if value is None else truncate(str(value), 5000 if text_field == "description" else 400)
    if "title_clear" in provided:
        out["title_clear"] = bool(provided["title_clear"]) if provided["title_clear"] is not None else None
    if "price_negotiable" in provided:
        out["price_negotiable"] = bool(provided["price_negotiable"]) if provided["price_negotiable"] is not None else None
    if "verified" in provided:
        out["verified"] = bool(provided["verified"])
    if "amenities" in provided:
        out["amenities"] = _clean_amenities(provided["amenities"])
    if "photos" in provided:
        photos = provided["photos"] or []
        out["photos"] = [p if isinstance(p, dict) else {"url": str(p)} for p in photos][:30]
    for coord in ("latitude", "longitude"):
        if coord in provided:
            out[coord] = _coerce_float(provided[coord])
    for ref_field in ("source_contact_id", "source_message_id"):
        if ref_field in provided:
            out[ref_field] = _coerce_int(provided[ref_field])
    if provided.get("possession_date"):
        value = provided["possession_date"]
        if isinstance(value, datetime):
            out["possession_date"] = value.date()
        elif isinstance(value, date):
            out["possession_date"] = value
        else:
            try:
                out["possession_date"] = date.fromisoformat(str(value)[:10])
            except ValueError:
                out["possession_date"] = None
    if "confidence" in provided:
        confidence_value = _coerce_float(provided["confidence"])
        out["confidence"] = min(max(confidence_value / 100 if confidence_value and confidence_value > 1 else (confidence_value or 0.0), 0.0), 1.0)

    if not partial:
        out.setdefault("transaction_type", "sale")
        out.setdefault("property_type", "flat")
        out.setdefault("status", "active")
        out.setdefault("city", city)

    # derived fields
    merged = dict(out)
    if partial:
        existing = db.info.get("_property_defaults") or {}
        merged = {**existing, **out}
    price = merged.get("price_inr")
    area = merged.get("area_sqft")
    txn = merged.get("transaction_type", "sale")
    if partial:
        if price is not None and area and txn == "sale":
            out["price_per_sqft"] = round(price / area, 2)
    else:
        out["price_per_sqft"] = round(price / area, 2) if price and area and txn == "sale" else None
    if partial:
        if not merged.get("title") and ("bhk" in out or "locality" in out or "property_type" in out):
            out["title"] = _title_for(
                merged.get("bhk"), merged.get("property_type", "flat"), merged.get("locality"), merged.get("city", "Pune")
            )
    else:
        out["title"] = out.get("title") or _title_for(
            out.get("bhk"), out.get("property_type", "flat"), out.get("locality"), out.get("city", "Pune")
        )
    out["quality_score"] = compute_quality_score("property", merged)
    out.setdefault("last_seen_at", utcnow())
    return out


def property_payload_from_extraction(db: Session, extracted: ExtractedProperty) -> dict[str, Any]:
    data = extracted.model_dump(exclude_none=True)
    payload: dict[str, Any] = {
        "transaction_type": data.get("transaction_type"),
        "property_type": data.get("property_type"),
        "city": data.get("city") or "Pune",
        "locality": data.get("locality"),
        "pincode": data.get("pincode"),
        "address": data.get("address"),
        "landmark": data.get("landmark"),
        "bhk": data.get("bhk"),
        "bathrooms": data.get("bathrooms"),
        "balconies": data.get("balconies"),
        "floor_no": data.get("floor_no"),
        "total_floors": data.get("total_floors"),
        "floor_text": data.get("floor_text"),
        "age_years": data.get("age_years"),
        "furnishing": data.get("furnishing"),
        "parking": data.get("parking"),
        "facing": data.get("facing"),
        "ownership_type": data.get("ownership_type"),
        "availability": data.get("availability"),
        "possession_date": data.get("possession_date"),
        "price_inr": data.get("price_inr"),
        "price_negotiable": data.get("price_negotiable"),
        "deposit_inr": data.get("deposit_inr"),
        "maintenance_inr": data.get("maintenance_inr"),
        "rera_id": data.get("rera_id"),
        "survey_number": data.get("survey_number"),
        "cts_number": data.get("cts_number"),
        "khata_number": data.get("khata_number"),
        "land_use": data.get("land_use"),
        "amenities": data.get("amenities") or [],
        "notes": data.get("notes"),
        "title": data.get("title"),
    }
    if data.get("area_sqft"):
        payload["area_sqft"] = data["area_sqft"]
    elif data.get("area_value"):
        payload["area_input_value"] = data["area_value"]
        payload["area_input_unit"] = data.get("area_unit")
        converted = normalize_area(float(data["area_value"]), data.get("area_unit"))
        if converted:
            payload["area_sqft"] = converted
    if data.get("carpet_area_sqft"):
        payload["carpet_area_sqft"] = data["carpet_area_sqft"]
    if data.get("plot_area_sqft"):
        payload["plot_area_sqft"] = data["plot_area_sqft"]
    return {key: value for key, value in payload.items() if value is not None}


def create_property(
    db: Session,
    data: dict[str, Any],
    *,
    source_channel: str | None = None,
    source_contact_id: int | None = None,
    source_message_id: int | None = None,
    actor: str = "owner",
    confidence: float | None = None,
    status: str | None = None,
) -> Property:
    payload = normalise_property_payload(db, data)
    if source_channel:
        payload.setdefault("source_channel", source_channel)
    if source_contact_id:
        payload["source_contact_id"] = source_contact_id
    if source_message_id:
        payload["source_message_id"] = source_message_id
    if confidence is not None:
        payload["confidence"] = confidence
    if status:
        payload["status"] = status
    payload.setdefault("status", "active")
    prop = Property(**payload)
    db.add(prop)
    db.flush()
    prop.code = assign_property_code(db, prop.id)
    _attach_fingerprint(db, prop)
    db.flush()
    record_audit(
        db,
        entity_type="property",
        entity_id=prop.id,
        action="create",
        after=model_to_dict(prop),
        actor=actor,
    )
    return prop


def _attach_fingerprint(db: Session, prop: Property) -> None:
    try:
        from app.services.dedupe import fingerprint_property

        prop.dedupe_fingerprint = fingerprint_property(prop)
    except Exception:  # pragma: no cover - dedupe module optional at boot
        prop.dedupe_fingerprint = _fingerprint(
            prop.city,
            prop.locality_norm,
            prop.property_type,
            prop.transaction_type,
            round(prop.area_sqft or 0, -1),
            round((prop.price_inr or 0) / 100000),
            prop.survey_number,
            prop.cts_number,
        )[:32]


def update_property(db: Session, prop: Property, data: dict[str, Any], *, actor: str = "owner") -> Property:
    before = model_to_dict(prop)
    # Provide current derived values so partial recalculation stays correct.
    db.info["_property_defaults"] = {
        "price_inr": prop.price_inr,
        "area_sqft": prop.area_sqft,
        "transaction_type": prop.transaction_type,
        "bhk": prop.bhk,
        "property_type": prop.property_type,
        "locality": prop.locality,
        "city": prop.city,
        "title": prop.title,
    }
    payload = normalise_property_payload(db, data, partial=True)
    for key, value in payload.items():
        setattr(prop, key, value)
    prop.updated_at = utcnow()
    _attach_fingerprint(db, prop)
    db.flush()
    after = model_to_dict(prop)
    record_audit(db, entity_type="property", entity_id=prop.id, action="update", before=before, after=after, actor=actor)
    return prop


def delete_property(db: Session, prop: Property, *, actor: str = "owner") -> None:
    before = model_to_dict(prop)
    prop.deleted_at = utcnow()
    prop.status = "inactive"
    record_audit(db, entity_type="property", entity_id=prop.id, action="delete", before=before, actor=actor)
    db.flush()


def get_property_or_404(db: Session, property_id: int) -> Property:
    prop = db.get(Property, property_id)
    if prop is None or prop.deleted_at is not None:
        raise NotFoundError(f"Property {property_id} not found")
    return prop


# ---------------------------------------------------------------------------
# Requirement normalisation & CRUD
# ---------------------------------------------------------------------------


def normalise_requirement_payload(db: Session, data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    provided = {key: value for key, value in data.items() if key in REQUIREMENT_FIELDS}
    out: dict[str, Any] = {}
    if "intent" in provided:
        intent = str(provided["intent"] or "").strip().lower()
        if intent not in REQUIREMENT_INTENTS:
            raise ValidationError(f"Unknown requirement intent: {provided['intent']}")
        out["intent"] = intent
    if "status" in provided:
        status = str(provided["status"] or "").strip().lower()
        if status not in REQUIREMENT_STATUS:
            raise ValidationError(f"Unknown requirement status: {provided['status']}")
        out["status"] = status
    if "property_types" in provided:
        types = [str(t).strip().lower().replace(" ", "_") for t in (provided["property_types"] or [])]
        out["property_types"] = [t for t in types if t in PROPERTY_TYPES][:10]
    if "localities" in provided:
        names: list[str] = []
        for raw in provided["localities"] or []:
            name, _, _, _, _, confidence = resolve_locality(db, str(raw))
            if name and (confidence >= 0.5 or not names):
                names.append(name)
        deduped: list[str] = []
        for name in names:
            if name not in deduped:
                deduped.append(name)
        out["localities"] = deduped[:10]
    if "pincodes" in provided:
        out["pincodes"] = [pin for pin in (_clean_pincode(p) for p in (provided["pincodes"] or [])) if pin][:10]
    for money in ("budget_min", "budget_max"):
        if money in provided:
            value = _coerce_int(provided[money])
            out[money] = value if value and value > 0 else None
    for area_field in ("area_min_sqft", "area_max_sqft"):
        if area_field in provided:
            out[area_field] = _coerce_float(provided[area_field])
    if "bhk" in provided:
        out["bhk"] = _clean_bhk_list(provided["bhk"])
    if "furnishing" in provided:
        furnishing = str(provided["furnishing"] or "").strip().lower()
        out["furnishing"] = furnishing if furnishing in FURNISHING_VALUES_SET else None
    if "urgency" in provided:
        urgency = str(provided["urgency"] or "").strip().lower()
        out["urgency"] = urgency if urgency in URGENCY_VALUES_SET else None
    for text_field in ("floor_preference", "facing_preference", "purpose", "notes", "language", "source_channel"):
        if text_field in provided:
            value = provided[text_field]
            out[text_field] = None if value is None else truncate(str(value), 2000 if text_field == "notes" else 120)
    for bool_field in ("parking_required", "loan_required"):
        if bool_field in provided and provided[bool_field] is not None:
            out[bool_field] = bool(provided[bool_field])
    for ref_field in ("contact_id", "source_contact_id", "source_message_id"):
        if ref_field in provided:
            out[ref_field] = _coerce_int(provided[ref_field])
    if provided.get("possession_by"):
        value = provided["possession_by"]
        if isinstance(value, datetime):
            out["possession_by"] = value.date()
        elif isinstance(value, date):
            out["possession_by"] = value
        else:
            try:
                out["possession_by"] = date.fromisoformat(str(value)[:10])
            except ValueError:
                out["possession_by"] = None
    if "confidence" in provided:
        confidence_value = _coerce_float(provided["confidence"])
        out["confidence"] = min(max(confidence_value / 100 if confidence_value and confidence_value > 1 else (confidence_value or 0.0), 0.0), 1.0)

    if not partial:
        out.setdefault("intent", "buy")
        out.setdefault("status", "new")

    if not partial:
        if out.get("budget_min") and out.get("budget_max") and out["budget_min"] > out["budget_max"]:
            out["budget_min"], out["budget_max"] = out["budget_max"], out["budget_min"]
        out["quality_score"] = compute_quality_score("requirement", out)
        out["dedupe_fingerprint"] = _fingerprint(
            out.get("contact_id"),
            out.get("intent"),
            sorted(out.get("localities") or []),
            sorted(out.get("property_types") or []),
            (out.get("budget_max") or 0) // 500000,
        )[:32]
    return out


def requirement_payload_from_extraction(db: Session, extracted: ExtractedRequirement) -> dict[str, Any]:
    data = extracted.model_dump(exclude_none=True)
    return {
        "intent": data.get("intent") or "buy",
        "property_types": data.get("property_types") or [],
        "localities": data.get("localities") or [],
        "pincodes": data.get("pincodes") or [],
        "budget_min": data.get("budget_min_inr"),
        "budget_max": data.get("budget_max_inr"),
        "area_min_sqft": data.get("area_min_sqft"),
        "area_max_sqft": data.get("area_max_sqft"),
        "bhk": data.get("bhk") or [],
        "furnishing": data.get("furnishing"),
        "floor_preference": data.get("floor_preference"),
        "parking_required": data.get("parking_required"),
        "loan_required": data.get("loan_required"),
        "urgency": data.get("urgency"),
        "purpose": data.get("purpose"),
        "possession_by": data.get("possession_by"),
        "notes": data.get("notes"),
    }


def create_requirement(
    db: Session,
    data: dict[str, Any],
    *,
    source_channel: str | None = None,
    source_contact_id: int | None = None,
    source_message_id: int | None = None,
    confidence: float | None = None,
) -> Requirement:
    payload = normalise_requirement_payload(db, data)
    if source_channel:
        payload.setdefault("source_channel", source_channel)
    if source_contact_id:
        payload["source_contact_id"] = source_contact_id
    if source_message_id:
        payload["source_message_id"] = source_message_id
    if confidence is not None:
        payload["confidence"] = confidence
    req = Requirement(**payload)
    db.add(req)
    db.flush()
    record_audit(db, entity_type="requirement", entity_id=req.id, action="create", after=model_to_dict(req))
    return req


def update_requirement(db: Session, req: Requirement, data: dict[str, Any]) -> Requirement:
    before = model_to_dict(req)
    payload = normalise_requirement_payload(db, data, partial=True)
    for key, value in payload.items():
        if value is not None or key in {"budget_min", "budget_max", "furnishing", "urgency"}:
            setattr(req, key, value)
    req.updated_at = utcnow()
    db.flush()
    after = model_to_dict(req)
    record_audit(db, entity_type="requirement", entity_id=req.id, action="update", before=before, after=after)
    return req


def get_requirement_or_404(db: Session, requirement_id: int) -> Requirement:
    req = db.get(Requirement, requirement_id)
    if req is None or req.deleted_at is not None:
        raise NotFoundError(f"Requirement {requirement_id} not found")
    return req


# ---------------------------------------------------------------------------
# Contacts
# ---------------------------------------------------------------------------


def upsert_contact(
    db: Session,
    *,
    phone: str | None,
    name: str | None = None,
    channel: str | None = None,
    whatsapp_id: str | None = None,
    roles: list[str] | None = None,
) -> tuple[Contact, bool]:
    phone_e164 = normalize_phone(phone)
    contact: Contact | None = None
    if whatsapp_id:
        contact = db.execute(select(Contact).where(Contact.whatsapp_id == whatsapp_id)).scalar_one_or_none()
    if contact is None and phone_e164:
        contact = db.execute(select(Contact).where(Contact.phone_e164 == phone_e164)).scalar_one_or_none()
    now = utcnow()
    cleaned_name = truncate(name, 160) if name else None
    created = False
    if contact is None:
        contact = Contact(
            phone_e164=phone_e164,
            phone_raw=phone,
            whatsapp_id=whatsapp_id,
            name=cleaned_name,
            name_norm=normalize_name(cleaned_name),
            roles=[r for r in (roles or []) if r],
            source_channel=channel,
            first_seen_at=now,
            last_seen_at=now,
        )
        db.add(contact)
        db.flush()
        contact.quality_score = compute_quality_score(
            "contact", {"phone_e164": contact.phone_e164, "name": contact.name, "roles": contact.roles}
        )
        created = True
        record_audit(db, entity_type="contact", entity_id=contact.id, action="create", after=model_to_dict(contact))
    else:
        if phone_e164 and not contact.phone_e164:
            contact.phone_e164 = phone_e164
        if whatsapp_id and not contact.whatsapp_id:
            contact.whatsapp_id = whatsapp_id
        if cleaned_name and (not contact.name or len(cleaned_name) > len(contact.name)):
            contact.name = cleaned_name
            contact.name_norm = normalize_name(cleaned_name)
        if roles:
            merged_roles = list(contact.roles or [])
            for role in roles:
                if role and role not in merged_roles:
                    merged_roles.append(role)
            contact.roles = merged_roles
        contact.last_seen_at = now
        contact.quality_score = compute_quality_score(
            "contact", {"phone_e164": contact.phone_e164, "name": contact.name, "roles": contact.roles}
        )
    return contact, created


def get_contact_or_404(db: Session, contact_id: int) -> Contact:
    contact = db.get(Contact, contact_id)
    if contact is None:
        raise NotFoundError(f"Contact {contact_id} not found")
    return contact


def contact_display_name(contact: Contact | None) -> str:
    if contact is None:
        return "Unknown"
    return contact.name or contact.phone_e164 or f"Contact #{contact.id}"


def merge_contact_roles(*role_lists: list[str] | None) -> list[str]:
    out: list[str] = []
    for roles in role_lists:
        for role in roles or []:
            if role and role not in out:
                out.append(role)
    return out


def validate_property_status(status: str | None) -> str:
    if status is None:
        return "active"
    if status not in PROPERTY_STATUS:
        raise ValidationError(f"Unknown property status: {status}")
    return status


def default_city(db: Session) -> str:
    return settings_store.get_str(db, "business_city", "Pune") or "Pune"


def is_live(prop: Property) -> bool:
    return prop.deleted_at is None and prop.status in LIVE_PROPERTY_STATUSES


def age_in_days(value: datetime | None) -> int | None:
    if not value:
        return None
    reference = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return max(0, (utcnow() - reference).days)
