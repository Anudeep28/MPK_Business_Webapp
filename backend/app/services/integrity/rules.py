"""Validation rules for properties, requirements and contacts.

Each rule returns a :class:`Finding` with a stable ``rule`` identifier, a
severity (``low`` / ``medium`` / ``high``), the offending ``field`` and a
human-readable message.  :func:`app.services.integrity.record_findings` turns
findings into review-queue items, so the rules themselves stay pure (read-only).

Rule ids are part of the product contract: the UI groups issues by rule and the
tests assert on them, so never rename one without changing both.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Contact, Locality, Property, Requirement
from app.models.enums import (
    PROPERTY_TYPE_LABELS,
    REQUIREMENT_INTENT_VALUES,
    URGENCY_VALUES,
)
from app.services import settings_store

#: Contact phone must be a valid Indian mobile in E.164 form.
_INDIA_MOBILE_RE = re.compile(r"^\+91[6-9]\d{9}$")
#: MahaRERA registration numbers look like ``P52100012345``; lenient on length.
_MAHARERA_RE = re.compile(r"^P\d{10,12}$")

RESIDENTIAL_TYPES = {"flat", "rowhouse", "villa", "bungalow", "pg"}
LAND_TYPES = {"plot", "land", "agricultural_land"}
AGRICULTURAL_UNITS = {
    "guntha",
    "gunthas",
    "acre",
    "acres",
    "hectare",
    "hectares",
    "गुंठा",
    "एकर",
    "हेक्टर",
}

#: Rule id -> short human title used for review items.
RULE_LABELS: dict[str, str] = {
    # properties
    "missing_price": "Missing price",
    "missing_area": "Missing area",
    "missing_locality": "Missing locality",
    "missing_property_type": "Missing property type",
    "missing_pincode": "Missing pincode",
    "missing_bhk": "Missing BHK",
    "non_positive_value": "Invalid zero/negative value",
    "price_out_of_locality_band": "Price outside locality benchmark",
    "price_per_sqft_outlier": "Price per sqft outlier",
    "ppsf_inconsistent": "Price per sqft inconsistent",
    "rent_vs_sale_confusion": "Rent/sale value confusion",
    "pincode_mismatch": "Pincode does not match locality",
    "impossible_floor": "Impossible floor number",
    "bhk_area_incoherence": "BHK and area do not match",
    "land_fields": "Missing land details",
    "agricultural_area_unit": "Agricultural area not in guntha/acre",
    "rera_format": "Invalid RERA number format",
    "missing_source_contact": "Missing source contact",
    "suspicious_duplicate_pointer": "Suspicious duplicate link",
    # requirements
    "missing_intent": "Missing buy/rent intent",
    "budget_inversion": "Budget range inverted",
    "zero_budget": "Zero budget",
    "missing_location": "No locality or pincode",
    "possession_in_past": "Possession date in the past",
    "invalid_urgency": "Unknown urgency value",
    "area_inversion": "Area range inverted",
    "implausible_budget": "Implausible budget for intent",
    "invalid_bhk": "Invalid BHK preference",
    "missing_contact": "Requirement has no contact",
    # contacts
    "invalid_phone": "Invalid phone number",
    "missing_phone": "Missing phone number",
    "missing_name": "Missing contact name",
    "duplicate_phone": "Duplicate phone number",
}


class Finding(BaseModel):
    """One validation problem detected on an entity."""

    rule: str
    severity: str
    field: str | None = None
    message: str
    suggested_value: Any | None = None


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _as_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _locality_for(db: Session, prop: Property) -> Locality | None:
    """Resolve the gazetteer row for a property (id first, then canonical name)."""
    if getattr(prop, "locality_id", None):
        locality = db.get(Locality, prop.locality_id)
        if locality is not None:
            return locality
    key = (prop.locality_norm or prop.locality or "").strip().lower()
    if not key:
        return None
    stmt = select(Locality).where(func.lower(Locality.name_norm) == key).limit(1)
    if prop.city:
        stmt = select(Locality).where(
            func.lower(Locality.name_norm) == key,
            func.lower(Locality.city) == prop.city.strip().lower(),
        ).limit(1)
    return db.execute(stmt).scalar_one_or_none()


def _sale_ppsf(prop: Property) -> float | None:
    price, area = _as_float(prop.price_inr), _as_float(prop.area_sqft)
    if not price or not area or price <= 0 or area <= 0:
        return None
    return price / area


def _check_duplicate_pointer(db: Session, prop: Property) -> list[Finding]:
    findings: list[Finding] = []
    if prop.duplicate_of_id is None:
        return findings
    if prop.duplicate_of_id == prop.id:
        findings.append(
            Finding(
                rule="suspicious_duplicate_pointer",
                severity="high",
                field="duplicate_of_id",
                message="Property points at itself as its duplicate master.",
            )
        )
        return findings
    master = db.get(Property, prop.duplicate_of_id)
    if master is None:
        findings.append(
            Finding(
                rule="suspicious_duplicate_pointer",
                severity="medium",
                field="duplicate_of_id",
                message=f"Duplicate master property #{prop.duplicate_of_id} does not exist.",
            )
        )
    elif master.deleted_at is not None:
        findings.append(
            Finding(
                rule="suspicious_duplicate_pointer",
                severity="medium",
                field="duplicate_of_id",
                message=f"Duplicate master property #{master.id} is deleted.",
            )
        )
    return findings


def check_property(db: Session, prop: Property) -> list[Finding]:
    """Validate a property listing; returns an empty list for a clean record."""
    if prop is None or prop.deleted_at is not None:
        return []
    findings: list[Finding] = []
    if prop.duplicate_of_id is not None:
        # A merged duplicate is expected to be incomplete; only audit the pointer.
        return _check_duplicate_pointer(db, prop)

    transaction_type = (prop.transaction_type or "sale").strip().lower()
    property_type = (prop.property_type or "").strip().lower()
    is_sale = transaction_type == "sale"
    label = PROPERTY_TYPE_LABELS.get(property_type, property_type or "property")

    # --- required content ------------------------------------------------
    if not property_type:
        findings.append(
            Finding(rule="missing_property_type", severity="medium", field="property_type",
                    message="Property has no type (flat, plot, shop...).")
        )
    if prop.price_inr is None:
        findings.append(
            Finding(
                rule="missing_price",
                severity="high" if is_sale else "medium",
                field="price_inr",
                message=(
                    "Sale listing has no price."
                    if is_sale
                    else "Rent listing has no monthly rent."
                ),
            )
        )
    if prop.area_sqft is None:
        severity = "high" if property_type in LAND_TYPES else ("medium" if is_sale else "low")
        findings.append(
            Finding(
                rule="missing_area",
                severity=severity,
                field="area_sqft",
                message=f"{label} listing has no area in sq.ft.",
            )
        )
    if _empty(prop.locality) and _empty(prop.locality_norm):
        findings.append(
            Finding(
                rule="missing_locality",
                severity="high" if is_sale else "medium",
                field="locality",
                message="Listing has no locality; it cannot be matched reliably.",
            )
        )
    if _empty(prop.pincode):
        findings.append(
            Finding(rule="missing_pincode", severity="low", field="pincode",
                    message="Listing has no pincode.")
        )
    if property_type == "flat" and prop.bhk is None:
        findings.append(
            Finding(
                rule="missing_bhk",
                severity="medium" if is_sale else "low",
                field="bhk",
                message="Flat listing has no BHK configuration.",
            )
        )

    # --- impossible / non-positive values --------------------------------
    bad_fields = [
        field
        for field, value in (("price_inr", prop.price_inr), ("area_sqft", prop.area_sqft))
        if value is not None and _as_float(value) is not None and _as_float(value) <= 0
    ]
    if bad_fields:
        findings.append(
            Finding(
                rule="non_positive_value",
                severity="high",
                field=", ".join(bad_fields),
                message=f"Non-positive value for {', '.join(bad_fields)}.",
            )
        )

    # --- price sanity ----------------------------------------------------
    ppsf = _sale_ppsf(prop)
    if ppsf is not None and is_sale:
        if ppsf < 500 or ppsf > 200_000:
            findings.append(
                Finding(
                    rule="price_per_sqft_outlier",
                    severity="medium",
                    field="price_inr",
                    message=f"Price per sq.ft. is ₹{ppsf:,.0f}, which is implausible for Pune.",
                )
            )
        stored = _as_float(prop.price_per_sqft)
        if stored and abs(stored - ppsf) / ppsf > 0.10:
            findings.append(
                Finding(
                    rule="ppsf_inconsistent",
                    severity="low",
                    field="price_per_sqft",
                    message=(
                        f"Stored price/sqft ₹{stored:,.0f} does not match "
                        f"₹{ppsf:,.0f} from price and area."
                    ),
                    suggested_value=round(ppsf, 2),
                )
            )
        locality = _locality_for(db, prop)
        if locality and locality.ppsf_min and locality.ppsf_max:
            tolerance = settings_store.get_float(db, "price_sanity_pct", 0.30)
            low = float(locality.ppsf_min) * (1 - tolerance)
            high = float(locality.ppsf_max) * (1 + tolerance)
            if ppsf < low or ppsf > high:
                clamped = min(max(ppsf, low), high)
                findings.append(
                    Finding(
                        rule="price_out_of_locality_band",
                        severity="medium",
                        field="price_inr",
                        message=(
                            f"₹{ppsf:,.0f}/sqft is outside the {locality.name} benchmark "
                            f"₹{locality.ppsf_min:,.0f}-{locality.ppsf_max:,.0f}/sqft "
                            f"(tolerance ±{tolerance:.0%})."
                        ),
                        suggested_value=int(round(clamped * float(prop.area_sqft))),
                    )
                )

    # --- rent vs sale confusion ------------------------------------------
    price = _as_float(prop.price_inr)
    if price is not None:
        if is_sale and price < 50_000:
            findings.append(
                Finding(
                    rule="rent_vs_sale_confusion",
                    severity="high",
                    field="transaction_type",
                    message=(
                        f"Sale price ₹{price:,.0f} looks like a monthly rent; "
                        "transaction type may be wrong."
                    ),
                )
            )
        elif not is_sale and price > 50_000_000:
            findings.append(
                Finding(
                    rule="rent_vs_sale_confusion",
                    severity="high",
                    field="transaction_type",
                    message=(
                        f"Rent ₹{price:,.0f} looks like a sale price; "
                        "transaction type may be wrong."
                    ),
                )
            )

    # --- locality / pincode consistency ----------------------------------
    locality = _locality_for(db, prop)
    if (
        locality
        and locality.pincode
        and prop.pincode
        and str(prop.pincode) != str(locality.pincode)
    ):
        findings.append(
            Finding(
                rule="pincode_mismatch",
                severity="medium",
                field="pincode",
                message=(
                    f"Pincode {prop.pincode} does not match {locality.name} "
                    f"(expected {locality.pincode})."
                ),
                suggested_value=locality.pincode,
            )
        )

    # --- configuration coherence -----------------------------------------
    if prop.floor_no is not None and prop.total_floors is not None:
        if prop.floor_no > prop.total_floors:
            findings.append(
                Finding(
                    rule="impossible_floor",
                    severity="medium",
                    field="floor_no",
                    message=(
                        f"Floor {prop.floor_no} is above the building's "
                        f"{prop.total_floors} floors."
                    ),
                    suggested_value=prop.total_floors,
                )
            )
    bhk = _as_float(prop.bhk)
    area = _as_float(prop.area_sqft)
    if bhk is not None:
        if bhk <= 0 or bhk > 10:
            findings.append(
                Finding(
                    rule="bhk_area_incoherence",
                    severity="medium",
                    field="bhk",
                    message=f"BHK value {prop.bhk:g} is not plausible.",
                )
            )
    if bhk is not None and area is not None and property_type in RESIDENTIAL_TYPES:
        if bhk >= 3 and area < 450:
            findings.append(
                Finding(
                    rule="bhk_area_incoherence",
                    severity="medium",
                    field="area_sqft",
                    message=f"{bhk:g} BHK in {area:g} sq.ft. is too small to be plausible.",
                )
            )
        elif bhk <= 1 and area > 2000:
            findings.append(
                Finding(
                    rule="bhk_area_incoherence",
                    severity="medium",
                    field="area_sqft",
                    message=f"{bhk:g} BHK in {area:g} sq.ft. is unusually large.",
                )
            )

    # --- land specific ----------------------------------------------------
    if property_type in LAND_TYPES:
        missing: list[str] = []
        if _empty(prop.survey_number) and _empty(prop.cts_number):
            missing.append("survey/CTS number")
        if _empty(prop.land_use):
            missing.append("land use")
        if missing:
            findings.append(
                Finding(
                    rule="land_fields",
                    severity="medium" if "survey/CTS number" in missing else "low",
                    field="survey_number" if "survey/CTS number" in missing else "land_use",
                    message=f"Land/plot listing is missing its {' and '.join(missing)}.",
                )
            )
    if property_type == "agricultural_land":
        unit = (prop.area_input_unit or "").strip().lower()
        if unit not in AGRICULTURAL_UNITS:
            findings.append(
                Finding(
                    rule="agricultural_area_unit",
                    severity="medium",
                    field="area_input_unit",
                    message="Agricultural land area should be recorded in guntha or acre.",
                )
            )

    # --- legal / provenance ----------------------------------------------
    rera = re.sub(r"[^A-Za-z0-9]", "", str(prop.rera_id or "")).upper()
    if rera and not _MAHARERA_RE.match(rera):
        findings.append(
            Finding(
                rule="rera_format",
                severity="low",
                field="rera_id",
                message=(
                    f"RERA id {prop.rera_id!r} does not look like a "
                    "MahaRERA number (P521000xxxxx)."
                ),
            )
        )
    if prop.source_contact_id is None:
        findings.append(
            Finding(
                rule="missing_source_contact",
                severity="low",
                field="source_contact_id",
                message="Listing is not linked to the contact who gave it.",
            )
        )
    return findings


def check_requirement(db: Session, req: Requirement) -> list[Finding]:
    """Validate a buyer/tenant requirement."""
    if req is None or req.deleted_at is not None:
        return []
    findings: list[Finding] = []
    intent = (req.intent or "").strip().lower()

    if intent not in REQUIREMENT_INTENT_VALUES:
        findings.append(
            Finding(
                rule="missing_intent",
                severity="high",
                field="intent",
                message="Requirement does not say whether the buyer wants to buy or rent.",
            )
        )
    budget_min, budget_max = req.budget_min, req.budget_max
    if budget_min is not None and budget_max is not None and budget_min > budget_max:
        findings.append(
            Finding(
                rule="budget_inversion",
                severity="high",
                field="budget_min",
                message=f"Budget minimum ₹{budget_min:,} is above the maximum ₹{budget_max:,}.",
                suggested_value=budget_max,
            )
        )
    if (budget_max == 0) or (budget_min == 0):
        findings.append(
            Finding(
                rule="zero_budget",
                severity="high",
                field="budget_max" if budget_max == 0 else "budget_min",
                message="Requirement has a zero budget.",
            )
        )
    if _empty(req.localities) and _empty(req.pincodes):
        findings.append(
            Finding(
                rule="missing_location",
                severity="high",
                field="localities",
                message="Requirement has no locality and no pincode.",
            )
        )
    if req.possession_by is not None and req.possession_by < date.today():
        findings.append(
            Finding(
                rule="possession_in_past",
                severity="medium",
                field="possession_by",
                message=f"Possession date {req.possession_by.isoformat()} is already in the past.",
            )
        )
    urgency = (req.urgency or "").strip().lower()
    if urgency and urgency not in URGENCY_VALUES:
        findings.append(
            Finding(
                rule="invalid_urgency",
                severity="low",
                field="urgency",
                message=f"Unknown urgency {req.urgency!r}.",
            )
        )
    area_min, area_max = _as_float(req.area_min_sqft), _as_float(req.area_max_sqft)
    if area_min is not None and area_max is not None and area_min > area_max:
        findings.append(
            Finding(
                rule="area_inversion",
                severity="high",
                field="area_min_sqft",
                message=f"Area minimum {area_min:g} sqft is above the maximum {area_max:g} sqft.",
                suggested_value=area_max,
            )
        )
    # Semantic plausibility: a rent budget is monthly, a sale budget is capital.
    if budget_max is not None:
        if intent == "rent" and budget_max > 5_000_000:
            findings.append(
                Finding(
                    rule="implausible_budget",
                    severity="high",
                    field="budget_max",
                    message=(
                        f"Rent budget ₹{budget_max:,} is implausibly high "
                        "(looks like a sale budget)."
                    ),
                )
            )
        elif intent == "buy" and budget_max < 100_000:
            findings.append(
                Finding(
                    rule="implausible_budget",
                    severity="medium",
                    field="budget_max",
                    message=f"Purchase budget ₹{budget_max:,} is implausibly low.",
                )
            )
        elif intent == "buy" and budget_max > 10_000_000_000:
            findings.append(
                Finding(
                    rule="implausible_budget",
                    severity="medium",
                    field="budget_max",
                    message=f"Purchase budget ₹{budget_max:,} is implausibly high.",
                )
            )
    for value in req.bhk or []:
        number = _as_float(value)
        if number is None or number <= 0 or number > 10:
            findings.append(
                Finding(
                    rule="invalid_bhk",
                    severity="low",
                    field="bhk",
                    message=f"Invalid BHK preference {value!r}.",
                )
            )
            break
    if req.contact_id is None:
        findings.append(
            Finding(
                rule="missing_contact",
                severity="low",
                field="contact_id",
                message="Requirement is not linked to a contact.",
            )
        )
    return findings


def _duplicate_phone(db: Session, contact: Contact) -> Contact | None:
    if contact.phone_e164:
        other = db.execute(
            select(Contact).where(
                Contact.phone_e164 == contact.phone_e164,
                Contact.id != contact.id,
                Contact.deleted_at.is_(None),
            )
        ).scalars().first()
        if other is not None:
            return other
    raw = re.sub(r"\D", "", contact.phone_raw or "")
    if len(raw) >= 10:
        digits = raw[-10:]
        for other in db.execute(
            select(Contact).where(Contact.id != contact.id, Contact.deleted_at.is_(None)).limit(500)
        ).scalars().all():
            candidate = re.sub(r"\D", "", other.phone_e164 or other.phone_raw or "")
            if len(candidate) >= 10 and candidate[-10:] == digits:
                return other
    return None


def check_contact(db: Session, contact: Contact) -> list[Finding]:
    """Validate a contact record."""
    if contact is None or contact.deleted_at is not None or contact.merged_into_id is not None:
        return []
    findings: list[Finding] = []
    if contact.phone_e164:
        if not _INDIA_MOBILE_RE.match(contact.phone_e164.strip()):
            findings.append(
                Finding(
                    rule="invalid_phone",
                    severity="medium",
                    field="phone_e164",
                    message=(
                        f"Phone {contact.phone_e164!r} is not a valid Indian mobile "
                        "in E.164 form."
                    ),
                )
            )
    elif contact.phone_raw:
        findings.append(
            Finding(
                rule="invalid_phone",
                severity="low",
                field="phone_e164",
                message=f"Phone {contact.phone_raw!r} has not been normalised to E.164.",
            )
        )
    else:
        findings.append(
            Finding(
                rule="missing_phone",
                severity="low",
                field="phone_e164",
                message="Contact has no phone number.",
            )
        )
    if _empty(contact.name):
        findings.append(
            Finding(
                rule="missing_name",
                severity="low",
                field="name",
                message="Contact has no name.",
            )
        )
    duplicate = _duplicate_phone(db, contact)
    if duplicate is not None:
        findings.append(
            Finding(
                rule="duplicate_phone",
                severity="medium",
                field="phone_e164",
                message=f"Phone number is also used by contact #{duplicate.id}.",
                suggested_value=duplicate.id,
            )
        )
    return findings
