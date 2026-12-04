"""CSV and WhatsApp chat-export importers.

The owner brings years of spreadsheets and WhatsApp exports; this module turns
them into clean CRM rows using the same write path as the rest of the app.

* CSV imports (properties / contacts / requirements) normalise messy headers
  (``Expected Price``, ``Carpet Area``, ``Mobile``, ``BHK`` ...), parse
  Indian money and land units ("1.25 Cr", "2.5 guntha", "1200 sqft"), resolve
  localities against the gazetteer, deduplicate (contacts by phone, properties
  by price/area/title fingerprint, requirements by contact+intent+budget) and
  collect row-level errors instead of failing the whole file.
* WhatsApp chat exports are parsed line by line (``dd/mm/yy, hh:mm - Name:``
  and ``[dd/mm/yyyy, hh:mm:ss] Name:`` formats, 12h/24h, Devanagari) into
  contacts, one conversation per chat and message rows.  Inbound messages are
  pushed through the ingestion pipeline so extraction / matching / review items
  happen exactly as for live messages.

Every import is recorded in ``import_batches`` with counts and the first 50
row errors.  Optional modules (``services.catalog``, ``services.nlp``,
``services.pipeline``, ``services.dedupe``) are imported lazily with safe
fallbacks so an import can never crash the app.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ValidationError
from app.models import (
    Contact,
    Conversation,
    Extraction,
    ImportBatch,
    Locality,
    Message,
    Property,
    ReplyDraft,
    Requirement,
)
from app.models.enums import Channels, Directions, ImportKinds, ImportStatus, MessageKinds, MessageStatus
from app.schemas.imports import ImportKindInfo, ImportSummary
from app.utils.jsonable import to_jsonable
from app.utils.text import ascii_fold, normalize_name, similarity, title_case_locality
from app.utils.time import LOCAL_TZ, utcnow

logger = logging.getLogger(__name__)

MAX_CSV_ROWS = 10_000
MAX_WHATSAPP_MESSAGES = 300
_ERROR_LIMIT = 50
_BLANK_VALUES = {"", "-", "na", "n/a", "none", "null", "nil"}

TEMPLATE_PROPERTIES: list[str] = [
    "title",
    "transaction_type",
    "property_type",
    "locality",
    "pincode",
    "address",
    "bhk",
    "bathrooms",
    "area_sqft",
    "price_inr",
    "deposit_inr",
    "maintenance_inr",
    "furnishing",
    "floor_text",
    "description",
    "contact_name",
    "contact_phone",
]
TEMPLATE_CONTACTS: list[str] = [
    "name",
    "phone",
    "email",
    "company",
    "roles",
    "language",
    "notes",
    "tags",
]
TEMPLATE_REQUIREMENTS: list[str] = [
    "contact_name",
    "contact_phone",
    "intent",
    "property_types",
    "localities",
    "budget_min",
    "budget_max",
    "area_min_sqft",
    "area_max_sqft",
    "bhk",
    "furnishing",
    "urgency",
    "notes",
]

_TEMPLATE_ROWS: dict[str, list[str]] = {
    ImportKinds.PROPERTIES: [
        "3BHK flat in Baner near Balewadi High Street",
        "sale",
        "flat",
        "Baner",
        "411045",
        "Baner Road, Pune",
        "3",
        "3",
        "1150",
        "12000000",
        "",
        "3500",
        "semi_furnished",
        "5th floor",
        "Well maintained, ready possession",
        "Ramesh Patil",
        "+919876543210",
    ],
    ImportKinds.CONTACTS: [
        "Ramesh Patil",
        "+919876543210",
        "ramesh.patil@example.com",
        "Patil Properties",
        "buyer,investor",
        "mr",
        "Looking for 3BHK in Baner",
        "hot,investor",
    ],
    ImportKinds.REQUIREMENTS: [
        "Ramesh Patil",
        "+919876543210",
        "buy",
        "flat,rowhouse",
        "Baner,Balewadi",
        "8000000",
        "15000000",
        "900",
        "1300",
        "3,3.5",
        "semi_furnished",
        "immediate",
        "Wants ready possession",
    ],
}

KIND_INFO: dict[str, dict[str, Any]] = {
    ImportKinds.PROPERTIES: {
        "label": "Properties (listings)",
        "description": (
            "Import property listings from a spreadsheet. Messy headers such as "
            "'Expected Price', 'Carpet Area', 'Rate', 'BHK' and 'Location' are "
            "understood; prices are converted to rupees and areas to sq. ft."
        ),
        "columns": TEMPLATE_PROPERTIES,
    },
    ImportKinds.CONTACTS: {
        "label": "Contacts",
        "description": (
            "Import buyers, sellers and brokers. Contacts are deduplicated by "
            "phone number; existing contacts are enriched rather than duplicated."
        ),
        "columns": TEMPLATE_CONTACTS,
    },
    ImportKinds.REQUIREMENTS: {
        "label": "Requirements",
        "description": (
            "Import buyer/tenant requirements. Requirements are deduplicated by "
            "contact + intent + budget so re-importing a sheet updates the record."
        ),
        "columns": TEMPLATE_REQUIREMENTS,
    },
    ImportKinds.WHATSAPP_EXPORT: {
        "label": "WhatsApp chat export",
        "description": (
            "Import a WhatsApp chat (.txt) exported from the owner's phone. "
            "Creates one contact per sender, one conversation per chat and "
            "message rows; inbound messages are run through AI extraction."
        ),
        "columns": [],
    },
}


# ---------------------------------------------------------------------------
# lazy integrations
# ---------------------------------------------------------------------------


def _catalog() -> Any | None:
    try:
        from app.services import catalog
    except Exception:
        return None
    return catalog


def _nlp() -> Any | None:
    try:
        from app.services import nlp
    except Exception:
        return None
    return nlp


def _pipeline() -> Any | None:
    try:
        from app.services import pipeline
    except Exception:
        return None
    return pipeline


# ---------------------------------------------------------------------------
# kind helpers (API)
# ---------------------------------------------------------------------------


def kinds() -> list[ImportKindInfo]:
    return [
        ImportKindInfo(
            kind=kind,
            label=str(info["label"]),
            description=str(info["description"]),
            template_columns=list(info["columns"]),
        )
        for kind, info in KIND_INFO.items()
    ]


def template_columns(kind: str) -> list[str]:
    if kind not in KIND_INFO:
        raise ValidationError(f"Unknown import kind '{kind}'. Choose one of: {', '.join(KIND_INFO)}.")
    return list(KIND_INFO[kind]["columns"])


def template_csv(kind: str) -> str:
    columns = template_columns(kind)
    if not columns:
        raise ValidationError(
            "WhatsApp chat exports do not use a CSV template - upload the .txt export directly."
        )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    row = _TEMPLATE_ROWS.get(kind)
    if row:
        writer.writerow(row)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# parsing primitives
# ---------------------------------------------------------------------------


def _decode_bytes(data: bytes | str) -> str:
    if isinstance(data, str):
        return data
    if not data:
        return ""
    for encoding in ("utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"):
        try:
            text = data.decode(encoding)
        except (UnicodeDecodeError, UnicodeError):
            continue
        if text.strip():
            return text
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:  # pragma: no cover - last resort
        return data.decode("latin-1", errors="replace")


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).replace("\u00a0", " ").split()).strip()


def _is_blank(value: Any) -> bool:
    return _clean(value).lower() in _BLANK_VALUES


def _norm_header(header: str) -> str:
    text = unicodedata.normalize("NFKC", str(header or "")).lower()
    text = re.sub(r"[^a-z0-9\u0900-\u097f]+", " ", text)
    return " ".join(text.split())


def _parse_number(value: Any) -> float | None:
    text = _clean(value).replace(",", "").replace("₹", "")
    if not text or _is_blank(text):
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:  # pragma: no cover - regex guarantees a number
        return None


def _parse_price(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(round(value))
    text = _clean(value)
    if not text or _is_blank(text):
        return None
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "parse_price_inr"):
        try:
            parsed = nlp.parse_price_inr(text)
            if parsed is not None:
                return int(parsed)
        except Exception:  # pragma: no cover - nlp defensive
            logger.debug("nlp.parse_price_inr failed", exc_info=True)
    folded = ascii_fold(text).replace("₹", " ").replace("rs", " ").replace(",", "")
    match = re.search(r"(\d+(?:\.\d+)?)\s*(cr(?:ore)?|करोड|कोटी|lakh|lac|लाख|k)?", folded)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or "").lower()
    if unit.startswith("cr") or unit in {"करोड", "कोटी"}:
        number *= 10_000_000
    elif unit.startswith("lakh") or unit.startswith("lac") or unit == "लाख":
        number *= 100_000
    elif unit == "k":
        number *= 1_000
    return int(round(number))


_AREA_UNITS: tuple[tuple[str, float], ...] = (
    ("sqft", 1.0),
    ("sq ft", 1.0),
    ("sft", 1.0),
    ("square feet", 1.0),
    ("square foot", 1.0),
    ("चौ.फूट", 1.0),
    ("चौफूट", 1.0),
    ("guntha", 1089.0),
    ("गुंठा", 1089.0),
    ("acre", 43560.0),
    ("एकर", 43560.0),
    ("hectare", 107639.0),
    ("हेक्टर", 107639.0),
    ("sqm", 10.764),
    ("sq m", 10.764),
    ("square meter", 10.764),
    ("square metre", 10.764),
    ("sqyd", 9.0),
    ("sq yd", 9.0),
    ("gaj", 9.0),
    ("square yard", 9.0),
)


def _parse_area(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = _clean(value)
    if not text or _is_blank(text):
        return None
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "extract_area_mention"):
        try:
            extraction = nlp.extract_area_mention(text)
            parsed_value, unit = extraction[0], extraction[1]
            if parsed_value is not None:
                if unit and hasattr(nlp, "convert_area"):
                    converted = nlp.convert_area(float(parsed_value), unit)
                    if converted is not None:
                        return float(converted)
                return float(parsed_value)
        except Exception:  # pragma: no cover - nlp defensive
            logger.debug("nlp area parsing failed", exc_info=True)
    folded = ascii_fold(text).replace(",", "")
    match = re.search(r"(\d+(?:\.\d+)?)", folded)
    if not match:
        return None
    number = float(match.group(1))
    remainder = folded[match.end() :].strip()
    for unit_name, factor in _AREA_UNITS:
        if remainder.startswith(unit_name):
            return round(number * factor, 2)
    return number


def _parse_date(value: Any) -> date | None:
    text = _clean(value)
    if not text or _is_blank(text):
        return None
    try:
        from dateutil import parser as date_parser

        return date_parser.parse(text, dayfirst=True).date()
    except Exception:
        pass
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y", "%d-%m-%y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def _parse_bool(value: Any) -> bool | None:
    text = ascii_fold(_clean(value))
    if not text:
        return None
    if text in {"1", "true", "yes", "y", "haan", "ha", "on"}:
        return True
    if text in {"0", "false", "no", "n", "nahi", "off"}:
        return False
    return None


def _parse_list(value: Any) -> list[str]:
    text = _clean(value)
    if not text or _is_blank(text):
        return []
    return [part.strip() for part in re.split(r"[,;/|]+", text) if part.strip()]


def _parse_bhk_list(value: Any) -> list[float]:
    values: list[float] = []
    for part in re.split(r"[,;/|]+", _clean(value)):
        number = _parse_number(part)
        if number and 0 < number <= 20 and number not in values:
            values.append(float(number))
    return sorted(values)


def _normalise_transaction(value: Any) -> str | None:
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "normalize_transaction_type"):
        try:
            normalised = nlp.normalize_transaction_type(_clean(value))
            if normalised:
                return str(normalised)
        except Exception:  # pragma: no cover - nlp defensive
            pass
    text = ascii_fold(_clean(value))
    if not text:
        return None
    if re.search(r"\b(rent|rental|lease|tenant|kiraya)\b", text):
        return "rent"
    if re.search(r"\b(sale|sell|resale|buy|purchase|vikri)\b", text):
        return "sale"
    return None


def _normalise_property_type(value: Any) -> str | None:
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "normalize_property_type"):
        try:
            normalised = nlp.normalize_property_type(_clean(value))
            if normalised:
                return str(normalised)
        except Exception:  # pragma: no cover - nlp defensive
            pass
    text = ascii_fold(_clean(value))
    mapping = {
        "flat": "flat",
        "apartment": "flat",
        "rowhouse": "rowhouse",
        "row house": "rowhouse",
        "villa": "villa",
        "bungalow": "bungalow",
        "plot": "plot",
        "land": "land",
        "agri": "agricultural_land",
        "shop": "shop",
        "office": "office",
        "showroom": "showroom",
        "warehouse": "warehouse",
        "godown": "warehouse",
        "shed": "industrial_shed",
        "pg": "pg",
    }
    for key, value_type in mapping.items():
        if key in text:
            return value_type
    return None


def _normalise_phone(value: Any) -> str | None:
    text = _clean(value)
    if not text or _is_blank(text):
        return None
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "normalize_phone"):
        try:
            normalised = nlp.normalize_phone(text)
            if normalised:
                return str(normalised)
        except Exception:  # pragma: no cover - nlp defensive
            logger.debug("nlp.normalize_phone failed", exc_info=True)
    digits = re.sub(r"\D", "", text)
    if not digits:
        return None
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+91{digits[1:]}"
    return f"+{digits}" if digits else None


def _find_locality(db: Session, raw: Any) -> tuple[str | None, int | None, str | None]:
    """Resolve a locality text to (canonical name, id, pincode)."""
    text = _clean(raw)
    if not text or _is_blank(text):
        return None, None, None
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "normalize_locality"):
        try:
            name, locality_id, _confidence = nlp.normalize_locality(db, text)
            if name:
                row = db.get(Locality, locality_id) if locality_id else None
                return str(name), locality_id, row.pincode if row else None
        except Exception:  # pragma: no cover - nlp defensive
            logger.debug("nlp.normalize_locality failed", exc_info=True)
    key = ascii_fold(text)
    rows = db.execute(select(Locality).where(Locality.is_active.is_(True))).scalars().all()
    for locality in rows:
        candidates = [locality.name, *(locality.aliases or [])]
        if any(ascii_fold(candidate) == key for candidate in candidates):
            return locality.name, locality.id, locality.pincode
    for locality in rows:
        if ascii_fold(locality.name) in key:
            return locality.name, locality.id, locality.pincode
    return title_case_locality(text), None, None


# ---------------------------------------------------------------------------
# header mapping
# ---------------------------------------------------------------------------

_PROPERTY_HEADER_ALIASES: dict[str, str] = {
    "title": "title",
    "project": "title",
    "project name": "title",
    "property title": "title",
    "listing title": "title",
    "property name": "title",
    "transaction type": "transaction_type",
    "transaction": "transaction_type",
    "deal type": "transaction_type",
    "purpose": "transaction_type",
    "sale rent": "transaction_type",
    "property type": "property_type",
    "type": "property_type",
    "category": "property_type",
    "status": "status",
    "city": "city",
    "locality": "locality",
    "location": "locality",
    "locality area": "locality",
    "area location": "locality",
    "area name": "locality",
    "society": "locality",
    "project location": "locality",
    "suburb": "locality",
    "place": "locality",
    "pincode": "pincode",
    "pin code": "pincode",
    "pin": "pincode",
    "address": "address",
    "full address": "address",
    "property address": "address",
    "area": "area_sqft",
    "carpet area": "carpet_area_sqft",
    "builtup area": "area_sqft",
    "built up area": "area_sqft",
    "builtup": "area_sqft",
    "built up": "area_sqft",
    "plot area": "plot_area_sqft",
    "size": "area_sqft",
    "sqft": "area_sqft",
    "square feet": "area_sqft",
    "area sqft": "area_sqft",
    "carpet": "carpet_area_sqft",
    "bhk": "bhk",
    "bedrooms": "bhk",
    "bedroom": "bhk",
    "beds": "bhk",
    "configuration": "bhk",
    "bhk type": "bhk",
    "bathrooms": "bathrooms",
    "bath": "bathrooms",
    "baths": "bathrooms",
    "toilets": "bathrooms",
    "floor": "floor_no",
    "floor no": "floor_no",
    "floor number": "floor_no",
    "total floors": "total_floors",
    "floors": "total_floors",
    "furnishing": "furnishing",
    "furnished": "furnishing",
    "furniture": "furnishing",
    "parking": "parking",
    "facing": "facing",
    "direction": "facing",
    "age": "age_years",
    "age years": "age_years",
    "availability": "availability",
    "possession": "possession_date",
    "possession date": "possession_date",
    "possession by": "possession_date",
    "price": "price_inr",
    "expected price": "price_inr",
    "rate": "price_inr",
    "budget": "price_inr",
    "asking price": "price_inr",
    "expected": "price_inr",
    "cost": "price_inr",
    "amount": "price_inr",
    "price inr": "price_inr",
    "sale price": "price_inr",
    "rent": "price_inr",
    "monthly rent": "price_inr",
    "rent amount": "price_inr",
    "deposit": "deposit_inr",
    "security deposit": "deposit_inr",
    "advance": "deposit_inr",
    "maintenance": "maintenance_inr",
    "maintenance charges": "maintenance_inr",
    "maintenance amount": "maintenance_inr",
    "price per sqft": "price_per_sqft",
    "ppsf": "price_per_sqft",
    "rate per sqft": "price_per_sqft",
    "negotiable": "price_negotiable",
    "rera": "rera_id",
    "rera id": "rera_id",
    "rera no": "rera_id",
    "survey number": "survey_number",
    "survey no": "survey_number",
    "cts": "cts_number",
    "cts number": "cts_number",
    "khata": "khata_number",
    "land use": "land_use",
    "notes": "notes",
    "remarks": "notes",
    "comments": "notes",
    "description": "description",
    "contact name": "contact_name",
    "owner name": "contact_name",
    "broker name": "contact_name",
    "seller name": "contact_name",
    "contact phone": "contact_phone",
    "owner phone": "contact_phone",
    "broker phone": "contact_phone",
    "phone": "contact_phone",
    "mobile": "contact_phone",
    "mobile number": "contact_phone",
    "contact number": "contact_phone",
    "phone number": "contact_phone",
    "whatsapp": "contact_phone",
    "verified": "verified",
}

_CONTACT_HEADER_ALIASES: dict[str, str] = {
    "name": "name",
    "full name": "name",
    "contact name": "name",
    "person": "name",
    "phone": "phone",
    "mobile": "phone",
    "mobile number": "phone",
    "phone number": "phone",
    "contact": "phone",
    "contact number": "phone",
    "whatsapp": "phone",
    "whatsapp number": "phone",
    "email": "email",
    "e mail": "email",
    "email id": "email",
    "company": "company",
    "firm": "company",
    "agency": "company",
    "roles": "roles",
    "role": "roles",
    "type": "roles",
    "category": "roles",
    "language": "language",
    "languages": "language",
    "notes": "notes",
    "remarks": "notes",
    "tags": "tags",
    "source": "source_ref",
}

_REQUIREMENT_HEADER_ALIASES: dict[str, str] = {
    "contact name": "contact_name",
    "name": "contact_name",
    "buyer name": "contact_name",
    "client name": "contact_name",
    "contact phone": "contact_phone",
    "phone": "contact_phone",
    "mobile": "contact_phone",
    "mobile number": "contact_phone",
    "contact number": "contact_phone",
    "whatsapp": "contact_phone",
    "intent": "intent",
    "requirement type": "intent",
    "buy rent": "intent",
    "purpose": "intent",
    "property type": "property_types",
    "property types": "property_types",
    "type": "property_types",
    "configurations": "property_types",
    "locality": "localities",
    "localities": "localities",
    "location": "localities",
    "area location": "localities",
    "preferred locality": "localities",
    "budget": "budget_max",
    "max budget": "budget_max",
    "budget max": "budget_max",
    "maximum budget": "budget_max",
    "budget min": "budget_min",
    "minimum budget": "budget_min",
    "min budget": "budget_min",
    "area": "area_min_sqft",
    "min area": "area_min_sqft",
    "area min": "area_min_sqft",
    "area max": "area_max_sqft",
    "max area": "area_max_sqft",
    "bhk": "bhk",
    "bedrooms": "bhk",
    "beds": "bhk",
    "furnishing": "furnishing",
    "urgency": "urgency",
    "timeline": "urgency",
    "notes": "notes",
    "remarks": "notes",
    "comments": "notes",
    "pincode": "pincodes",
    "pin code": "pincodes",
}

_ALIAS_BY_KIND: dict[str, dict[str, str]] = {
    ImportKinds.PROPERTIES: _PROPERTY_HEADER_ALIASES,
    ImportKinds.CONTACTS: _CONTACT_HEADER_ALIASES,
    ImportKinds.REQUIREMENTS: _REQUIREMENT_HEADER_ALIASES,
}


def _map_headers(headers: list[str], aliases: dict[str, str]) -> dict[str, str]:
    """Map raw CSV headers to canonical field names (exact, then contains)."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for header in headers:
        normalised = _norm_header(header)
        if not normalised:
            continue
        field_name = aliases.get(normalised)
        if field_name is None:
            for alias in sorted(aliases, key=len, reverse=True):
                if alias in normalised:
                    field_name = aliases[alias]
                    break
        if field_name is not None and field_name not in used:
            mapping[header] = field_name
            used.add(field_name)
    return mapping


def _row_get(row: dict[str, Any], mapping: dict[str, str], field_name: str) -> Any:
    for header, target in mapping.items():
        if target == field_name:
            value = row.get(header)
            if not _is_blank(value):
                return value
    return None


def _row_to_values(row: dict[str, Any], mapping: dict[str, str]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for header, target in mapping.items():
        value = row.get(header)
        if not _is_blank(value):
            values[target] = value
    return values


# ---------------------------------------------------------------------------
# entity resolution helpers
# ---------------------------------------------------------------------------


def _find_contact(
    db: Session, *, phone: str | None = None, name: str | None = None
) -> Contact | None:
    query = select(Contact).where(Contact.deleted_at.is_(None))
    if phone:
        row = db.execute(query.where(Contact.phone_e164 == phone).limit(1)).scalars().first()
        if row is not None:
            return row
    if name:
        normalised = normalize_name(name)
        if normalised:
            row = (
                db.execute(
                    query.where(
                        Contact.name_norm == normalised,
                        Contact.merged_into_id.is_(None),
                    )
                    .order_by(Contact.id)
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if row is not None:
                return row
    return None


def _upsert_import_contact(
    db: Session,
    *,
    phone: str | None,
    name: str | None,
    email: str | None = None,
    company: str | None = None,
    roles: list[str] | None = None,
    languages: list[str] | None = None,
    tags: list[str] | None = None,
    notes: str | None = None,
) -> tuple[Contact, bool]:
    """Find by phone/name and enrich, else create. Returns (contact, created)."""
    existing = _find_contact(db, phone=phone, name=name if not phone else None)
    roles = [role for role in (roles or []) if role]
    languages = [language for language in (languages or []) if language]
    tags = [tag for tag in (tags or []) if tag]
    if existing is not None:
        changed = False
        if name and not existing.name:
            existing.name = name
            existing.name_norm = normalize_name(name)
            changed = True
        for attr, value in (("email", email), ("company", company), ("notes", notes)):
            if value and not getattr(existing, attr):
                setattr(existing, attr, value)
                changed = True
        if roles:
            merged = list(existing.roles or [])
            for role in roles:
                if role not in merged:
                    merged.append(role)
                    changed = True
            existing.roles = merged
        if languages:
            merged_languages = list(existing.languages or [])
            for language in languages:
                if language not in merged_languages:
                    merged_languages.append(language)
                    changed = True
            existing.languages = merged_languages
        if tags:
            merged_tags = list(existing.tags or [])
            for tag in tags:
                if tag not in merged_tags:
                    merged_tags.append(tag)
                    changed = True
            existing.tags = merged_tags
        existing.last_seen_at = utcnow()
        db.flush()
        return existing, False

    catalog = _catalog()
    if catalog is not None and hasattr(catalog, "upsert_contact"):
        contact, created = catalog.upsert_contact(
            db, phone=phone, name=name, channel=Channels.IMPORT, roles=roles
        )
    else:  # pragma: no cover - catalog always available in the app
        contact = Contact(
            phone_e164=phone,
            phone_raw=phone,
            name=name,
            name_norm=normalize_name(name),
            roles=roles,
            languages=languages,
            tags=tags,
            source_channel=Channels.IMPORT,
            first_seen_at=utcnow(),
            last_seen_at=utcnow(),
        )
        db.add(contact)
        db.flush()
        created = True
    contact.roles = list(contact.roles or []) or roles
    if languages:
        contact.languages = languages
    if tags:
        contact.tags = tags
    for attr, value in (("email", email), ("company", company), ("notes", notes)):
        if value and not getattr(contact, attr):
            setattr(contact, attr, value)
    contact.last_seen_at = utcnow()
    db.flush()
    return contact, created


def _property_matches(existing: Property, data: dict[str, Any]) -> bool:
    """Duplicate heuristic: same locality + type with matching price/area/title."""
    if data.get("locality_norm") and existing.locality_norm:
        if data["locality_norm"].lower() != existing.locality_norm.lower():
            return False
    if data.get("transaction_type") and existing.transaction_type != data["transaction_type"]:
        return False
    if data.get("property_type") and existing.property_type != data["property_type"]:
        return False
    price, other_price = data.get("price_inr"), existing.price_inr
    area, other_area = data.get("area_sqft"), existing.area_sqft
    title_similar = similarity(data.get("title"), existing.title) if data.get("title") else 0.0
    price_matches = bool(
        price and other_price and abs(price - other_price) <= max(other_price * 0.03, 1)
    )
    area_matches = bool(
        area and other_area and abs(area - other_area) <= max(other_area * 0.05, 1)
    )
    address = _clean(data.get("address"))
    same_address = bool(address and existing.address and _clean(existing.address) == address)
    return (price_matches and area_matches) or title_similar >= 0.9 or same_address


def _find_duplicate_property(db: Session, data: dict[str, Any]) -> Property | None:
    query = select(Property).where(Property.deleted_at.is_(None))
    if data.get("locality_norm"):
        query = query.where(Property.locality_norm == data["locality_norm"])
    elif data.get("locality"):
        query = query.where(func.lower(Property.locality) == str(data["locality"]).lower())
    if data.get("transaction_type"):
        query = query.where(Property.transaction_type == data["transaction_type"])
    if data.get("property_type"):
        query = query.where(Property.property_type == data["property_type"])
    candidates = list(db.execute(query.order_by(Property.id.desc()).limit(30)).scalars().all())
    for candidate in candidates:
        if _property_matches(candidate, data):
            return candidate
    return None


# ---------------------------------------------------------------------------
# CSV import engine
# ---------------------------------------------------------------------------


def _new_batch(db: Session, *, kind: str, filename: str | None, total_rows: int) -> ImportBatch:
    batch = ImportBatch(
        kind=kind,
        filename=(filename or "")[:260] or None,
        status=ImportStatus.RUNNING,
        total_rows=total_rows,
        created_rows=0,
        updated_rows=0,
        skipped_rows=0,
        error_rows=0,
        errors=[],
    )
    db.add(batch)
    db.flush()
    return batch


def _finish_batch(
    db: Session, batch: ImportBatch, *, errors: list[dict], status: str = ImportStatus.COMPLETED
) -> None:
    batch.status = status
    batch.errors = to_jsonable(errors[:_ERROR_LIMIT])
    batch.finished_at = utcnow()
    db.add(batch)
    db.commit()


def _summary(
    batch: ImportBatch,
    *,
    message: str,
    errors: list[dict] | None = None,
) -> ImportSummary:
    return ImportSummary(
        batch_id=batch.id,
        kind=batch.kind,
        status=batch.status,
        total_rows=batch.total_rows,
        created_rows=batch.created_rows,
        updated_rows=batch.updated_rows,
        skipped_rows=batch.skipped_rows,
        error_rows=batch.error_rows,
        errors=(errors or batch.errors or [])[:_ERROR_LIMIT],
        message=message,
    )


def import_csv(
    db: Session,
    kind: str,
    content: bytes | str,
    filename: str | None = None,
) -> ImportSummary:
    """Import a CSV file of properties, contacts or requirements."""
    if kind not in (ImportKinds.PROPERTIES, ImportKinds.CONTACTS, ImportKinds.REQUIREMENTS):
        raise ValidationError(
            f"CSV import supports '{ImportKinds.PROPERTIES}', "
            f"'{ImportKinds.CONTACTS}' and '{ImportKinds.REQUIREMENTS}'."
        )
    text = _decode_bytes(content)
    if not text.strip():
        raise ValidationError("The uploaded file is empty.")
    try:
        reader = csv.DictReader(io.StringIO(text))
        headers = [str(header or "") for header in (reader.fieldnames or [])]
        raw_rows = list(reader)
    except csv.Error as exc:
        raise ValidationError(f"The CSV file could not be read: {exc}") from exc
    if not headers:
        raise ValidationError("The CSV file does not contain a header row.")

    mapping = _map_headers(headers, _ALIAS_BY_KIND[kind])
    if not mapping:
        expected = ", ".join(KIND_INFO[kind]["columns"])
        raise ValidationError(
            "Could not recognise any columns in the uploaded file. Expected headers such as: "
            f"{expected}."
        )

    rows = [
        row
        for row in raw_rows
        if any(not _is_blank(value) for value in row.values() if value is not None)
    ]
    if not rows:
        raise ValidationError("The CSV file does not contain any data rows.")
    total_rows = min(len(rows), MAX_CSV_ROWS)

    batch = _new_batch(db, kind=kind, filename=filename, total_rows=total_rows)
    errors: list[dict] = []
    created = updated = skipped = error_rows = 0

    for index, row in enumerate(rows[:MAX_CSV_ROWS]):
        try:
            if _is_blank_row(row):
                skipped += 1
                continue
            if kind == ImportKinds.PROPERTIES:
                outcome = _import_property_row(db, row, mapping)
            elif kind == ImportKinds.CONTACTS:
                outcome = _import_contact_row(db, row, mapping)
            else:
                outcome = _import_requirement_row(db, row, mapping)
            if outcome == "created":
                created += 1
                db.commit()
            elif outcome == "updated":
                updated += 1
                db.commit()
            else:
                skipped += 1
        except Exception as exc:  # noqa: BLE001 - per-row errors are collected
            db.rollback()
            error_rows += 1
            errors.append({"row": index + 2, "error": str(exc)[:400]})

    if len(rows) > MAX_CSV_ROWS:
        skipped += len(rows) - MAX_CSV_ROWS

    batch.created_rows = created
    batch.updated_rows = updated
    batch.skipped_rows = skipped
    batch.error_rows = error_rows
    message = (
        f"Imported {total_rows} row(s): {created} created, {updated} updated, "
        f"{skipped} skipped, {error_rows} with errors."
    )
    _finish_batch(db, batch, errors=errors)
    return _summary(batch, message=message, errors=errors)


def _is_blank_row(row: dict[str, Any]) -> bool:
    values = [value for value in row.values() if value is not None]
    return not any(not _is_blank(value) for value in values)


def _import_contact_row(db: Session, row: dict[str, Any], mapping: dict[str, str]) -> str:
    name = _clean(_row_get(row, mapping, "name")) or None
    phone = _normalise_phone(_row_get(row, mapping, "phone"))
    if not name and not phone:
        return "skipped"
    email = _clean(_row_get(row, mapping, "email")) or None
    if email and "@" not in email:
        raise ValidationError(f"Email '{email}' is not a valid email address.")
    company = _clean(_row_get(row, mapping, "company")) or None
    roles = [role.lower() for role in _parse_list(_row_get(row, mapping, "roles"))]
    languages = [language.lower() for language in _parse_list(_row_get(row, mapping, "language"))]
    tags = _parse_list(_row_get(row, mapping, "tags"))
    notes = _clean(_row_get(row, mapping, "notes")) or None
    contact, created = _upsert_import_contact(
        db,
        phone=phone,
        name=name,
        email=email,
        company=company,
        roles=roles,
        languages=languages,
        tags=tags,
        notes=notes,
    )
    source_ref = _clean(_row_get(row, mapping, "source_ref")) or None
    if source_ref and not contact.source_ref:
        contact.source_ref = source_ref
    if contact.status == "inactive":
        contact.status = "active"
    db.flush()
    return "created" if created else "updated"


def _import_property_row(db: Session, row: dict[str, Any], mapping: dict[str, str]) -> str:
    raw = _row_to_values(row, mapping)
    data: dict[str, Any] = {}
    title = _clean(raw.get("title")) or None
    if title:
        data["title"] = title
    description = _clean(raw.get("description")) or None
    if description:
        data["description"] = description

    transaction_type = _normalise_transaction(raw.get("transaction_type"))
    if transaction_type is None:
        # A "Rent" column (or the word rent in the header) implies a rental listing.
        for header in row:
            if _norm_header(header) in {"rent", "monthly rent", "rent amount"} and not _is_blank(
                row.get(header)
            ):
                transaction_type = "rent"
                break
    data["transaction_type"] = transaction_type or "sale"
    property_type = _normalise_property_type(raw.get("property_type"))
    if property_type:
        data["property_type"] = property_type

    locality_raw = raw.get("locality") or raw.get("city")
    locality, locality_id, locality_pincode = _find_locality(db, locality_raw)
    if locality:
        data["locality"] = locality
    if locality_id:
        data["locality_id"] = locality_id
    if locality:
        data["locality_norm"] = ascii_fold(locality)
    pincode = _clean(raw.get("pincode"))
    if pincode:
        digits = re.sub(r"\D", "", pincode)
        if len(digits) == 6:
            data["pincode"] = digits
    elif locality_pincode:
        data["pincode"] = locality_pincode
    city = _clean(raw.get("city"))
    if city and city.lower() not in {"pune", "pcmc", "pimpri chinchwad"}:
        data["city"] = title_case_locality(city)
    address = _clean(raw.get("address")) or None
    if address:
        data["address"] = address

    area_raw = raw.get("area_sqft")
    area = _parse_area(area_raw)
    if not _is_blank(area_raw) and area is None:
        raise ValidationError(f"Area '{_clean(area_raw)}' could not be read as square feet.")
    if area is not None:
        data["area_sqft"] = area
    carpet_raw = raw.get("carpet_area_sqft")
    carpet = _parse_area(carpet_raw)
    if not _is_blank(carpet_raw) and carpet is None:
        raise ValidationError(f"Carpet area '{_clean(carpet_raw)}' could not be read.")
    if carpet is not None:
        data["carpet_area_sqft"] = carpet
        if "area_sqft" not in data:
            # Broker sheets often only carry a carpet area; still fill the canonical
            # area so price-per-sqft, matching and quality checks keep working.
            data["area_sqft"] = carpet
    plot_raw = raw.get("plot_area_sqft")
    plot = _parse_area(plot_raw)
    if not _is_blank(plot_raw) and plot is None:
        raise ValidationError(f"Plot area '{_clean(plot_raw)}' could not be read.")
    if plot is not None:
        data["plot_area_sqft"] = plot
        if "area_sqft" not in data:
            data["area_sqft"] = plot

    bhk_raw = raw.get("bhk")
    bhk = _parse_number(bhk_raw)
    if not _is_blank(bhk_raw):
        if bhk is None or not 0 < bhk <= 20:
            raise ValidationError(f"BHK '{_clean(bhk_raw)}' is not a valid configuration.")
        data["bhk"] = bhk
    for field_name in ("bathrooms", "floor_no", "total_floors", "age_years"):
        number = _parse_number(raw.get(field_name))
        if number is not None:
            data[field_name] = int(round(number))

    price_raw = raw.get("price_inr")
    price = _parse_price(price_raw)
    if not _is_blank(price_raw) and price is None:
        raise ValidationError(f"Price '{_clean(price_raw)}' could not be read as rupees.")
    if price is not None and price > 0:
        data["price_inr"] = price
    deposit = _parse_price(raw.get("deposit_inr"))
    if deposit is not None:
        data["deposit_inr"] = deposit
    maintenance = _parse_price(raw.get("maintenance_inr"))
    if maintenance is not None:
        data["maintenance_inr"] = maintenance
    ppsf = _parse_number(raw.get("price_per_sqft"))
    if ppsf is not None:
        data["price_per_sqft"] = ppsf
    negotiable = _parse_bool(raw.get("price_negotiable"))
    if negotiable is not None:
        data["price_negotiable"] = negotiable
    verified = _parse_bool(raw.get("verified"))
    if verified is not None:
        data["verified"] = verified

    for field_name in ("furnishing", "parking", "facing", "availability", "land_use", "rera_id"):
        value = _clean(raw.get(field_name)) or None
        if value:
            data[field_name] = value
    occupation = _parse_date(raw.get("possession_date"))
    if occupation is not None:
        data["possession_date"] = occupation
    notes = _clean(raw.get("notes")) or None
    if notes:
        data["notes"] = notes

    contact_phone = _normalise_phone(_row_get(row, mapping, "contact_phone"))
    contact_name = _clean(_row_get(row, mapping, "contact_name")) or None
    if contact_phone or contact_name:
        contact, _created = _upsert_import_contact(
            db, phone=contact_phone, name=contact_name, roles=["broker"]
        )
        data["source_contact_id"] = contact.id

    if not any(
        key in data
        for key in ("title", "locality", "price_inr", "address", "area_sqft", "property_type")
    ):
        return "skipped"

    catalog = _catalog()
    existing = _find_duplicate_property(db, data)
    if existing is not None:
        if catalog is not None and hasattr(catalog, "update_property"):
            catalog.update_property(db, existing, data, actor="import")
        else:  # pragma: no cover - catalog always available in the app
            for key, value in data.items():
                if hasattr(existing, key):
                    setattr(existing, key, value)
        db.flush()
        return "updated"
    if catalog is not None and hasattr(catalog, "create_property"):
        catalog.create_property(
            db,
            data,
            source_channel=Channels.IMPORT,
            source_contact_id=data.get("source_contact_id"),
            actor="import",
        )
    else:  # pragma: no cover - catalog always available in the app
        property_row = Property(**{key: value for key, value in data.items() if hasattr(Property, key)})
        db.add(property_row)
        db.flush()
        property_row.code = f"MPK-P-{property_row.id:05d}"
        db.flush()
    return "created"


def _import_requirement_row(db: Session, row: dict[str, Any], mapping: dict[str, str]) -> str:
    raw = _row_to_values(row, mapping)
    contact_phone = _normalise_phone(_row_get(row, mapping, "contact_phone"))
    contact_name = _clean(_row_get(row, mapping, "contact_name")) or None
    if not contact_phone and not contact_name:
        return "skipped"
    contact, _created = _upsert_import_contact(
        db, phone=contact_phone, name=contact_name, roles=["buyer"]
    )

    intent = _normalise_transaction(raw.get("intent"))
    if intent == "sale":
        intent = "buy"
    data: dict[str, Any] = {"contact_id": contact.id, "intent": intent or "buy"}
    property_types = [
        normalised
        for normalised in (
            _normalise_property_type(part) for part in _parse_list(raw.get("property_types"))
        )
        if normalised
    ]
    if property_types:
        data["property_types"] = property_types
    localities: list[str] = []
    for part in _parse_list(raw.get("localities")):
        name, _locality_id, _pin = _find_locality(db, part)
        if name and name not in localities:
            localities.append(name)
    if localities:
        data["localities"] = localities
    pincodes = [
        re.sub(r"\D", "", part)
        for part in _parse_list(raw.get("pincodes"))
        if len(re.sub(r"\D", "", part)) == 6
    ]
    if pincodes:
        data["pincodes"] = pincodes
    budget_min_raw = raw.get("budget_min")
    budget_max_raw = raw.get("budget_max")
    budget_min = _parse_price(budget_min_raw)
    budget_max = _parse_price(budget_max_raw)
    if not _is_blank(budget_min_raw) and budget_min is None:
        raise ValidationError(f"Minimum budget '{_clean(budget_min_raw)}' could not be read.")
    if not _is_blank(budget_max_raw) and budget_max is None:
        raise ValidationError(f"Maximum budget '{_clean(budget_max_raw)}' could not be read.")
    if budget_min is not None and budget_min > 0:
        data["budget_min"] = budget_min
    if budget_max is not None and budget_max > 0:
        data["budget_max"] = budget_max
    area_min = _parse_area(raw.get("area_min_sqft"))
    area_max = _parse_area(raw.get("area_max_sqft"))
    if area_min is not None:
        data["area_min_sqft"] = area_min
    if area_max is not None:
        data["area_max_sqft"] = area_max
    bhk_values = _parse_bhk_list(raw.get("bhk"))
    if bhk_values:
        data["bhk"] = bhk_values
    furnishing = _clean(raw.get("furnishing"))
    if furnishing:
        data["furnishing"] = furnishing.lower()
    urgency = _clean(raw.get("urgency"))
    if urgency:
        data["urgency"] = urgency.lower().replace(" ", "_")
    notes = _clean(raw.get("notes")) or None
    if notes:
        data["notes"] = notes

    query = select(Requirement).where(
        Requirement.deleted_at.is_(None), Requirement.contact_id == contact.id
    )
    intent_value = data["intent"]
    query = query.where(Requirement.intent == intent_value)
    if data.get("budget_max") is not None:
        query = query.where(Requirement.budget_max == data["budget_max"])
    existing = db.execute(query.order_by(Requirement.id.desc()).limit(1)).scalars().first()

    catalog = _catalog()
    if existing is not None:
        if catalog is not None and hasattr(catalog, "update_requirement"):
            catalog.update_requirement(db, existing, data)
        else:  # pragma: no cover - catalog always available in the app
            for key, value in data.items():
                if hasattr(existing, key):
                    setattr(existing, key, value)
        db.flush()
        return "updated"
    if catalog is not None and hasattr(catalog, "create_requirement"):
        catalog.create_requirement(db, data, source_channel=Channels.IMPORT)
    else:  # pragma: no cover - catalog always available in the app
        requirement_row = Requirement(
            **{key: value for key, value in data.items() if hasattr(Requirement, key)}
        )
        db.add(requirement_row)
        db.flush()
    return "created"


# ---------------------------------------------------------------------------
# WhatsApp chat export
# ---------------------------------------------------------------------------

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_MERIDIEM = {
    "am": "am",
    "a.m.": "am",
    "a.m": "am",
    "pm": "pm",
    "p.m.": "pm",
    "p.m": "pm",
    "म.पू.": "am",
    "म.पू": "am",
    "मपू": "am",
    "म.उ.": "pm",
    "म.उ": "pm",
    "मउ": "pm",
}

_WA_LINE_RE = re.compile(
    r"^(?:(?:\[(?P<b_date>\d{1,2}/\d{1,2}/\d{2,4}),\s*(?P<b_time>\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]\.?m\.?|म\.?[पउ]\.?)?)\]\s*(?P<b_sender>[^:]{1,80}):\s?(?P<b_text>.*))"
    r"|(?:(?P<l_date>\d{1,2}/\d{1,2}/\d{2,4}),\s*(?P<l_time>\d{1,2}:\d{2}(?::\d{2})?\s*(?:[ap]\.?m\.?|म\.?[पउ]\.?)?)\s*-\s*(?P<l_sender>[^:]{1,80}):\s?(?P<l_text>.*)))$",
    re.IGNORECASE,
)
_SYSTEM_LINE_HINTS = (
    "end-to-end encrypted",
    "changed the group",
    "changed this group",
    "added you",
    "created group",
    "you changed",
    "joined using this group",
    "messages and calls are end-to-end",
)


def _parse_wa_datetime(date_text: str, time_text: str) -> datetime:
    date_text = date_text.translate(_DEVANAGARI_DIGITS)
    time_text = time_text.translate(_DEVANAGARI_DIGITS).strip().lower()
    parts = date_text.replace("-", "/").split("/")
    if len(parts) != 3:
        raise ValueError(f"Unrecognised date: {date_text}")
    day, month, year = (int(part) for part in parts)
    if year < 100:
        year = 2000 + year if year < 70 else 1900 + year
    meridiem = ""
    match = re.search(r"(म\.?[पउ]\.?|[ap]\.?m\.?)\s*$", time_text)
    if match:
        meridiem = _MERIDIEM.get(match.group(1), "")
        time_text = time_text[: match.start()].strip()
    time_parts = time_text.split(":")
    if len(time_parts) < 2:
        raise ValueError(f"Unrecognised time: {time_text}")
    hour = int(time_parts[0])
    minute = int(time_parts[1])
    second = int(time_parts[2]) if len(time_parts) > 2 else 0
    if meridiem:
        hour = hour % 12
        if meridiem == "pm":
            hour += 12
    local = datetime(year, month, day, hour, minute, second, tzinfo=LOCAL_TZ)
    return local.astimezone(timezone.utc)


def parse_whatsapp_export(text: str) -> list[dict[str, Any]]:
    """Parse a WhatsApp chat export into ``[{timestamp, sender, text}]``."""
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        # Devanagari digit dates/times are normalised before matching.
        stripped = line.strip()
        match = _WA_LINE_RE.match(stripped.translate(_DEVANAGARI_DIGITS))
        if match:
            groups = match.groupdict()
            date_text = groups.get("b_date") or groups.get("l_date") or ""
            time_text = groups.get("b_time") or groups.get("l_time") or ""
            sender = (groups.get("b_sender") or groups.get("l_sender") or "").strip()
            body = groups.get("b_text") if groups.get("b_date") else groups.get("l_text")
            try:
                timestamp = _parse_wa_datetime(date_text, time_text)
            except (ValueError, OverflowError):
                # Unrecognised timestamp: treat the line as continuation.
                if current is not None:
                    current["text"] = (current["text"] + "\n" + line.strip()).strip()
                continue
            current = {
                "timestamp": timestamp,
                "sender": sender,
                "text": (body or "").strip(),
            }
            entries.append(current)
            continue
        stripped = line.strip()
        if not stripped:
            continue
        lowered = stripped.lower()
        if any(hint in lowered for hint in _SYSTEM_LINE_HINTS):
            continue
        if current is None:
            continue  # header / "Messages and calls are end-to-end encrypted"
        current["text"] = (current["text"] + "\n" + stripped).strip()
    filtered = [
        entry for entry in entries if entry["sender"] and entry["text"].strip()
    ]
    return filtered


def _detect_owner_name(
    entries: list[dict[str, Any]], self_names: list[str]
) -> tuple[str | None, list[str]]:
    warnings: list[str] = []
    counts = Counter(entry["sender"] for entry in entries)
    senders = list(counts)
    self_keys = {ascii_fold(name) for name in self_names if name}
    for sender in senders:
        folded = ascii_fold(sender)
        if folded in {"you", "me"} or folded in self_keys:
            return sender, warnings
        if any(key and (key in folded or folded in key) for key in self_keys):
            return sender, warnings
    if len(senders) == 1:
        return None, warnings
    detected = max(counts, key=lambda name: counts[name])
    warnings.append(
        f"Could not identify the owner's own messages by name; assumed '{detected}' "
        "is the business owner (most active sender)."
    )
    return detected, warnings


def _conversation_thread_id(filename: str | None) -> str:
    digest = hashlib.sha1((filename or "whatsapp-export").encode("utf-8")).hexdigest()[:16]
    return f"wa-export:{digest}"


def _clean_wa_text(db: Session, text: str) -> str:
    nlp = _nlp()
    if nlp is not None and hasattr(nlp, "clean_message_text"):
        try:
            cleaned = str(nlp.clean_message_text(text) or "").strip()
            return cleaned or text.strip()
        except Exception:  # pragma: no cover - nlp defensive
            return text.strip()
    return text.strip()


def _reconcile_pipeline_message(
    db: Session,
    *,
    response: Any,
    contact: Contact,
    conversation: Conversation,
    keep_reply_draft: bool = False,
) -> Message | None:
    """Move pipeline-created rows onto the import's contact/conversation.

    ``handle_inbound_text`` creates its own contact (WhatsApp exports have no
    phone numbers) and conversation; the importer wants one contact per sender
    and one conversation per chat, so the pipeline rows are reassigned and the
    temporary duplicates are removed.  Extraction results (properties,
    requirements, review items ...) are kept and re-linked to our contact.
    """
    message = db.get(Message, response.message_id) if getattr(response, "message_id", None) else None
    if message is None:
        return None
    message.conversation_id = conversation.id
    message.contact_id = contact.id
    message.provider = Channels.IMPORT
    message.direction = Directions.INBOUND
    db.flush()

    other_contact_id = getattr(response, "contact_id", None)
    other_conversation_id = getattr(response, "conversation_id", None)
    draft_id = getattr(response, "reply_draft_id", None)
    if draft_id and not keep_reply_draft:
        draft = db.get(ReplyDraft, draft_id)
        if draft is not None:
            db.delete(draft)
            db.flush()

    if other_contact_id and other_contact_id != contact.id:
        from sqlalchemy import update as sql_update

        for model, attribute in (
            (Requirement, "contact_id"),
            (Requirement, "source_contact_id"),
            (Property, "source_contact_id"),
            (Extraction, "contact_id"),
            (ReplyDraft, "contact_id"),
        ):
            db.execute(
                sql_update(model)
                .where(getattr(model, attribute) == other_contact_id)
                .values({attribute: contact.id})
            )
        db.flush()
        other_contact = db.get(Contact, other_contact_id)
        if other_contact is not None:
            db.delete(other_contact)
            db.flush()

    if other_conversation_id and other_conversation_id != conversation.id:
        remaining = db.execute(
            select(func.count(Message.id)).where(Message.conversation_id == other_conversation_id)
        ).scalar_one()
        if not remaining:
            other_conversation = db.get(Conversation, other_conversation_id)
            if other_conversation is not None:
                db.delete(other_conversation)
                db.flush()
    return message


def _store_import_message(
    db: Session,
    *,
    conversation: Conversation,
    contact: Contact,
    direction: str,
    body: str,
    timestamp: datetime,
    external_id: str,
    sender: str,
) -> Message:
    message = Message(
        conversation_id=conversation.id,
        contact_id=contact.id,
        external_id=external_id,
        provider=Channels.IMPORT,
        direction=direction,
        kind=MessageKinds.TEXT,
        status=MessageStatus.RECEIVED if direction == Directions.INBOUND else MessageStatus.SENT,
        body=body,
        received_at=timestamp,
        raw={"import": True, "import_sender": sender},
    )
    db.add(message)
    db.flush()
    return message


def import_whatsapp_export(
    db: Session,
    content: bytes | str,
    filename: str | None = None,
    *,
    self_name: str | None = None,
) -> ImportSummary:
    """Import a WhatsApp chat export (.txt) into contacts, conversations and messages."""
    text = _decode_bytes(content)
    if not text.strip():
        raise ValidationError("The uploaded chat export is empty.")
    entries = parse_whatsapp_export(text)
    if not entries:
        raise ValidationError(
            "No chat messages could be recognised. Export the chat from WhatsApp as "
            "a .txt file ('Export chat' -> 'Without media') and upload it again."
        )

    self_names = [self_name or ""]
    try:
        from app.services import settings_store

        self_names.extend(
            [
                settings_store.business_name(db),
                settings_store.get_str(db, "owner_name", ""),
            ]
        )
    except Exception:  # pragma: no cover - settings store always available
        pass
    owner_sender, warnings = _detect_owner_name(entries, self_names)

    total_messages = min(len(entries), MAX_WHATSAPP_MESSAGES)
    selected = entries[:MAX_WHATSAPP_MESSAGES]
    skipped = max(0, len(entries) - MAX_WHATSAPP_MESSAGES)

    batch = _new_batch(db, kind=ImportKinds.WHATSAPP_EXPORT, filename=filename, total_rows=total_messages)
    errors: list[dict] = []
    created_messages = 0
    created_contacts = 0
    updated_contacts = 0
    extraction_runs = 0
    extraction_warnings: list[str] = []

    # Contact per sender (the business owner is not a CRM contact).
    sender_contacts: dict[str, Contact] = {}
    for entry in selected:
        sender = entry["sender"]
        if owner_sender is not None and sender == owner_sender:
            continue
        if sender in sender_contacts:
            continue
        contact, created = _upsert_import_contact(
            db, phone=None, name=sender, roles=["other"]
        )
        sender_contacts[sender] = contact
        if created:
            created_contacts += 1
        else:
            updated_contacts += 1
    inbound_count = Counter(
        entry["sender"]
        for entry in selected
        if owner_sender is None or entry["sender"] != owner_sender
    )
    if sender_contacts:
        primary_sender = inbound_count.most_common(1)[0][0]
        primary_contact = sender_contacts[primary_sender]
    else:
        primary_contact, created = _upsert_import_contact(
            db, phone=None, name=owner_sender or "Imported chat", roles=["other"]
        )
        sender_contacts[owner_sender or "Imported chat"] = primary_contact
        if created:
            created_contacts += 1

    thread_id = _conversation_thread_id(filename)
    conversation = db.execute(
        select(Conversation).where(
            Conversation.channel == Channels.WHATSAPP,
            Conversation.external_thread_id == thread_id,
        )
    ).scalar_one_or_none()
    if conversation is None:
        conversation = Conversation(
            contact_id=primary_contact.id,
            channel=Channels.WHATSAPP,
            external_thread_id=thread_id,
            subject=f"WhatsApp import: {Path(filename).name if filename else 'chat export'}",
            status="open",
            unread_count=0,
        )
        db.add(conversation)
        db.flush()
    else:
        conversation.contact_id = primary_contact.id
        db.flush()
    db.commit()

    pipeline = _pipeline()
    for index, entry in enumerate(selected):
        sender = entry["sender"]
        is_owner = owner_sender is not None and sender == owner_sender
        contact = primary_contact if is_owner else sender_contacts.get(sender, primary_contact)
        body = _clean_wa_text(db, entry["text"])
        if not body:
            skipped += 1
            continue
        timestamp = entry["timestamp"]
        # Deterministic id so re-importing the same export does not duplicate messages.
        digest = hashlib.sha1(
            f"{thread_id}|{timestamp.isoformat()}|{sender}|{body}".encode("utf-8")
        ).hexdigest()[:24]
        external_id = f"wa-import:{digest}"
        already_imported = db.execute(
            select(Message.id).where(Message.external_id == external_id)
        ).scalar_one_or_none()
        if already_imported is not None:
            skipped += 1
            continue
        if is_owner:
            try:
                _store_import_message(
                    db,
                    conversation=conversation,
                    contact=primary_contact,
                    direction=Directions.OUTBOUND,
                    body=body,
                    timestamp=timestamp,
                    external_id=external_id,
                    sender=sender,
                )
                created_messages += 1
                db.commit()
            except Exception as exc:  # noqa: BLE001 - row errors are collected
                db.rollback()
                errors.append({"row": index + 1, "error": f"outbound message: {str(exc)[:300]}"})
            continue

        pipeline_message = None
        if pipeline is not None and hasattr(pipeline, "handle_inbound_text"):
            try:
                from app.schemas.ingest import IngestTextPayload

                response = pipeline.handle_inbound_text(
                    db,
                    IngestTextPayload(
                        provider=Channels.IMPORT,
                        external_message_id=external_id,
                        from_number="",
                        contact_name=sender,
                        text=body,
                        timestamp=timestamp,
                        channel=Channels.WHATSAPP,
                    ),
                )
                extraction_runs += 1
                pipeline_message = _reconcile_pipeline_message(
                    db, response=response, contact=contact, conversation=conversation
                )
                for warning in getattr(response, "warnings", None) or []:
                    if warning not in extraction_warnings:
                        extraction_warnings.append(str(warning))
            except Exception as exc:  # noqa: BLE001 - extraction must not abort the import
                logger.warning("Pipeline extraction failed during WhatsApp import", exc_info=True)
                db.rollback()
                errors.append(
                    {"row": index + 1, "error": f"extraction: {str(exc)[:300]}"}
                )
                pipeline_message = None
        if pipeline_message is None:
            try:
                _store_import_message(
                    db,
                    conversation=conversation,
                    contact=contact,
                    direction=Directions.INBOUND,
                    body=body,
                    timestamp=timestamp,
                    external_id=external_id,
                    sender=sender,
                )
                created_messages += 1
                db.commit()
            except Exception as exc:  # noqa: BLE001 - row errors are collected
                db.rollback()
                errors.append({"row": index + 1, "error": f"inbound message: {str(exc)[:300]}"})
        else:
            created_messages += 1
            db.commit()

    # Conversation counters reflect the imported chat.
    inbound_messages = (
        db.execute(
            select(func.count(Message.id)).where(
                Message.conversation_id == conversation.id,
                Message.direction == Directions.INBOUND,
            )
        ).scalar_one()
        or 0
    )
    conversation.unread_count = int(inbound_messages)
    last_message = (
        db.execute(
            select(Message)
            .where(Message.conversation_id == conversation.id)
            .order_by(Message.received_at.desc(), Message.id.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    if last_message is not None:
        conversation.last_message_at = last_message.received_at
        conversation.last_message_preview = (last_message.body or "")[:280]
    db.flush()

    batch.created_rows = created_messages
    batch.updated_rows = 0
    batch.skipped_rows = skipped
    batch.error_rows = len(errors)
    extraction_note = (
        f" {extraction_runs} inbound message(s) went through AI extraction."
        if extraction_runs
        else " AI extraction was not available; messages were stored without extraction."
    )
    message = (
        f"Imported {created_messages} message(s) from {len(sender_contacts)} contact(s) in 1 "
        f"conversation. {created_contacts} contact(s) created, {updated_contacts} updated, "
        f"{skipped} skipped.{extraction_note}"
    )
    if warnings:
        message += " " + " ".join(warnings[:2])
    if extraction_warnings:
        message += " Warnings: " + "; ".join(extraction_warnings[:3])
    _finish_batch(db, batch, errors=errors)
    return _summary(batch, message=message, errors=errors)


__all__ = [
    "KIND_INFO",
    "MAX_CSV_ROWS",
    "MAX_WHATSAPP_MESSAGES",
    "import_csv",
    "import_whatsapp_export",
    "kinds",
    "parse_whatsapp_export",
    "template_columns",
    "template_csv",
]
