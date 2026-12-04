"""Map extraction output onto catalogue payloads.

The extractor produces :class:`~app.schemas.extraction.ExtractedProperty` /
``ExtractedRequirement`` objects (LLM or heuristic).  This module turns them
into the clean dictionaries :mod:`app.services.catalog` expects: canonical
locality + pincode, canonical area units, a human title ("2 BHK Flat in
Kothrud, Pune") and the raw message text kept as description/notes.

All catalog access is guarded: if the catalogue module is unavailable the
normalizer falls back to a small local payload builder so the pipeline still
runs (and the caller can log a warning).
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.enums import PropertyTypes
from app.schemas.extraction import ExtractionPayload, ExtractedProperty, ExtractedRequirement
from app.services import nlp, settings_store
from app.services.nlp import (
    clean_message_text,
    find_locality_mentions,
    lookup_pincode,
    normalize_area_unit,
)

logger = logging.getLogger(__name__)

_PINCODE_RE = re.compile(r"(?<!\d)(4\d{5})(?!\d)")

_SHORT_TYPE_LABELS = {
    PropertyTypes.FLAT: "Flat",
    PropertyTypes.ROWHOUSE: "Rowhouse",
    PropertyTypes.VILLA: "Villa",
    PropertyTypes.BUNGALOW: "Bungalow",
    PropertyTypes.PLOT: "Plot",
    PropertyTypes.LAND: "Land",
    PropertyTypes.AGRICULTURAL_LAND: "Agricultural Land",
    PropertyTypes.SHOP: "Shop",
    PropertyTypes.OFFICE: "Office",
    PropertyTypes.SHOWROOM: "Showroom",
    PropertyTypes.WAREHOUSE: "Warehouse",
    PropertyTypes.INDUSTRIAL_SHED: "Industrial Shed",
    PropertyTypes.PG: "PG",
}


def get_catalog():
    """Import :mod:`app.services.catalog` defensively (may be mid-write)."""
    try:
        from app.services import catalog

        return catalog
    except Exception as exc:  # pragma: no cover - catalogue is a foundation module
        logger.warning("Property catalogue is unavailable: %s", exc)
        return None


def default_city(db: Session) -> str:
    try:
        return settings_store.get_str(db, "business_city", "Pune") or "Pune"
    except Exception:  # pragma: no cover
        return "Pune"


def build_title(
    extracted: ExtractedProperty,
    *,
    city: str = "Pune",
    locality: str | None = None,
) -> str:
    """Human title, e.g. ``"2 BHK Flat in Kothrud, Pune"``."""
    type_label = _SHORT_TYPE_LABELS.get(extracted.property_type or "", "Property")
    head = f"{extracted.bhk:g} BHK " if extracted.bhk else ""
    place = locality or extracted.locality
    if place:
        return f"{head}{type_label} in {place}, {city}"[:240]
    return f"{head}{type_label} in {city}"[:240]


def _canonicalise_area_value(extracted: ExtractedProperty) -> dict[str, Any]:
    """Normalise the area unit so the catalogue can convert it reliably."""
    update: dict[str, Any] = {}
    if extracted.area_value is None:
        return update
    canonical = normalize_area_unit(extracted.area_unit)
    if canonical:
        update["area_unit"] = canonical
    return update


def _prepare_property(extracted: ExtractedProperty) -> ExtractedProperty:
    update = _canonicalise_area_value(extracted)
    if not update:
        return extracted
    try:
        return extracted.model_copy(update=update)
    except Exception:  # pragma: no cover - defensive
        return extracted


def _pincode_from_text(raw_text: str | None) -> str | None:
    if not raw_text:
        return None
    match = _PINCODE_RE.search(raw_text)
    return match.group(1) if match else None


def _local_property_payload(extracted: ExtractedProperty) -> dict[str, Any]:
    """Minimal property payload when ``app.services.catalog`` cannot be imported."""
    data: dict[str, Any] = {
        "transaction_type": extracted.transaction_type,
        "property_type": extracted.property_type,
        "locality": extracted.locality,
        "pincode": extracted.pincode,
        "address": extracted.address,
        "landmark": extracted.landmark,
        "area_sqft": extracted.area_sqft,
        "carpet_area_sqft": extracted.carpet_area_sqft,
        "plot_area_sqft": extracted.plot_area_sqft,
        "bhk": extracted.bhk,
        "bathrooms": extracted.bathrooms,
        "balconies": extracted.balconies,
        "floor_no": extracted.floor_no,
        "total_floors": extracted.total_floors,
        "floor_text": extracted.floor_text,
        "age_years": extracted.age_years,
        "furnishing": extracted.furnishing,
        "parking": extracted.parking,
        "facing": extracted.facing,
        "ownership_type": extracted.ownership_type,
        "availability": extracted.availability,
        "possession_date": extracted.possession_date,
        "price_inr": extracted.price_inr,
        "price_negotiable": extracted.price_negotiable,
        "deposit_inr": extracted.deposit_inr,
        "maintenance_inr": extracted.maintenance_inr,
        "rera_id": extracted.rera_id,
        "survey_number": extracted.survey_number,
        "cts_number": extracted.cts_number,
        "khata_number": extracted.khata_number,
        "land_use": extracted.land_use,
        "amenities": extracted.amenities,
    }
    if data["area_sqft"] is None and extracted.area_value is not None:
        data["area_sqft"] = nlp.convert_area(extracted.area_value, extracted.area_unit)
        data["area_input_value"] = extracted.area_value
        data["area_input_unit"] = extracted.area_unit
    return {key: value for key, value in data.items() if value is not None}


def _local_requirement_payload(extracted: ExtractedRequirement) -> dict[str, Any]:
    """Minimal requirement payload when ``app.services.catalog`` is unavailable."""
    data: dict[str, Any] = {
        "intent": extracted.intent or "buy",
        "property_types": extracted.property_types,
        "localities": extracted.localities,
        "pincodes": extracted.pincodes,
        "budget_min": extracted.budget_min_inr,
        "budget_max": extracted.budget_max_inr,
        "area_min_sqft": extracted.area_min_sqft,
        "area_max_sqft": extracted.area_max_sqft,
        "bhk": extracted.bhk,
        "furnishing": extracted.furnishing,
        "floor_preference": extracted.floor_preference,
        "parking_required": extracted.parking_required,
        "loan_required": extracted.loan_required,
        "urgency": extracted.urgency,
        "purpose": extracted.purpose,
        "possession_by": extracted.possession_by,
    }
    return {key: value for key, value in data.items() if value is not None}


def build_property_payload(
    db: Session,
    extracted: ExtractedProperty,
    *,
    raw_text: str | None = None,
) -> dict[str, Any]:
    """Clean property dict for ``catalog.create_property`` / ``update_property``."""
    prepared = _prepare_property(extracted)
    catalog = get_catalog()
    if catalog is not None:
        try:
            data = catalog.property_payload_from_extraction(db, prepared)
        except Exception:  # pragma: no cover - catalogue mid-build
            logger.warning("catalog.property_payload_from_extraction failed", exc_info=True)
            data = _local_property_payload(prepared)
    else:
        data = _local_property_payload(prepared)

    if not data.get("locality") and raw_text:
        mentions = find_locality_mentions(raw_text)
        if mentions:
            data["locality"] = mentions[0]
    if not data.get("pincode"):
        pincode = _pincode_from_text(raw_text)
        if not pincode and data.get("locality"):
            try:
                pincode = lookup_pincode(db, data["locality"])
            except Exception:  # pragma: no cover - gazetteer issue
                pincode = None
        if pincode:
            data["pincode"] = pincode
    if not data.get("city"):
        data["city"] = default_city(db)

    if raw_text:
        description = clean_message_text(raw_text)[:2000]
        if description:
            data.setdefault("description", description)
            if not data.get("notes"):
                data["notes"] = description

    if not data.get("title"):
        data["title"] = build_title(
            prepared, city=str(data.get("city") or "Pune"), locality=data.get("locality")
        )
    return data


def build_requirement_payload(
    db: Session,
    extracted: ExtractedRequirement,
    *,
    raw_text: str | None = None,
) -> dict[str, Any]:
    """Clean requirement dict for ``catalog.create_requirement``."""
    catalog = get_catalog()
    if catalog is not None:
        try:
            data = catalog.requirement_payload_from_extraction(db, extracted)
        except Exception:  # pragma: no cover
            logger.warning("catalog.requirement_payload_from_extraction failed", exc_info=True)
            data = _local_requirement_payload(extracted)
    else:
        data = _local_requirement_payload(extracted)

    if not data.get("localities") and raw_text:
        mentions = find_locality_mentions(raw_text)
        if mentions:
            data["localities"] = mentions
    if not data.get("pincodes"):
        pincode = _pincode_from_text(raw_text)
        if pincode:
            data["pincodes"] = [pincode]
    if raw_text:
        notes = clean_message_text(raw_text)[:2000]
        if notes and not data.get("notes"):
            data["notes"] = notes
    if not data.get("intent"):
        data["intent"] = extracted.intent or "buy"
    return data


def build_payload(
    db: Session,
    payload: ExtractionPayload,
    *,
    raw_text: str | None = None,
) -> dict[str, Any] | None:
    """Convenience: payload for whichever entity the extraction produced."""
    if payload.intent == "property_offer" and payload.property is not None:
        return build_property_payload(db, payload.property, raw_text=raw_text)
    if payload.intent == "requirement" and payload.requirement is not None:
        return build_requirement_payload(db, payload.requirement, raw_text=raw_text)
    return None
