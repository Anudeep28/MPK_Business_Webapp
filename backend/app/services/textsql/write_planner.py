"""Write plans for "Ask your data": preview -> explicit confirmation -> apply.

The owner can *change* data with natural language, but never through generated
SQL.  Instead:

1. :func:`preview_write` asks the LLM for a **strict JSON plan** (or uses a
   small rules parser when no AI key is configured), resolves ids/codes against
   the database, validates every operation with the same Pydantic schemas the
   REST API uses, and persists the plan in ``sql_query_log`` with
   ``mode='write_preview'`` and ``confirmed=False``.  Nothing is written.
2. :func:`apply_write` re-validates the stored plan against the *current* data,
   then applies each operation through :mod:`app.services.catalog` (falling
   back to direct ORM writes if that module is unavailable), records an audit
   entry per change and marks the preview confirmed.

Guard rails: at most 20 operations per plan, only allow-listed entities/fields,
no writes to deleted or merged rows, price/area/date values are normalised and
range-checked, and previews expire after 30 minutes.  The plan JSON stored in
the log is data, never executable SQL, and it is re-validated before apply.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import func, select, update as sql_update
from sqlalchemy.orm import Session

from app.errors import AppError, ConflictError, NotFoundError, ValidationError
from app.models import Contact, Property, Requirement
from app.models.ops import SqlQueryLog
from app.schemas.contact import ContactCreate, ContactUpdate
from app.schemas.property import PropertyCreate, PropertyUpdate
from app.schemas.query import WriteApplyResult, WriteOperation, WritePlanPreview
from app.schemas.requirement import RequirementCreate, RequirementUpdate
from app.services import audit
from app.utils.jsonable import to_jsonable
from app.utils.text import ascii_fold, normalize_name, title_case_locality
from app.utils.time import utcnow

logger = logging.getLogger(__name__)

PREVIEW_TTL_MINUTES = 30
MAX_OPERATIONS = 20

ENTITY_LABELS = {
    "property": "property",
    "requirement": "requirement",
    "contact": "contact",
}

_INSERT_SCHEMAS: dict[str, Any] = {
    "property": PropertyCreate,
    "requirement": RequirementCreate,
    "contact": ContactCreate,
}
_UPDATE_SCHEMAS: dict[str, Any] = {
    "property": PropertyUpdate,
    "requirement": RequirementUpdate,
    "contact": ContactUpdate,
}
_INSERT_FIELDS: dict[str, frozenset[str]] = {
    entity: frozenset(schema.model_fields) for entity, schema in _INSERT_SCHEMAS.items()
}
_UPDATE_FIELDS: dict[str, frozenset[str]] = {
    entity: frozenset(schema.model_fields) for entity, schema in _UPDATE_SCHEMAS.items()
}

_PRICE_FIELDS = frozenset(
    {"price_inr", "deposit_inr", "maintenance_inr", "price_per_sqft", "budget_min", "budget_max"}
)
_AREA_FIELDS = frozenset(
    {"area_sqft", "carpet_area_sqft", "plot_area_sqft", "area_min_sqft", "area_max_sqft"}
)
_DATE_FIELDS = frozenset({"possession_date", "possession_by"})
_BOOL_FIELDS = frozenset(
    {"price_negotiable", "verified", "title_clear", "parking_required", "loan_required"}
)
_LIST_FIELDS = frozenset(
    {
        "amenities",
        "roles",
        "languages",
        "tags",
        "property_types",
        "localities",
        "pincodes",
        "bhk",
        "photos",
    }
)

_VALUE_ALIASES: dict[str, dict[str, str]] = {
    "property": {
        "price": "price_inr",
        "rent": "price_inr",
        "rate": "price_inr",
        "cost": "price_inr",
        "amount": "price_inr",
        "expected_price": "price_inr",
        "ask_price": "price_inr",
        "asking_price": "price_inr",
        "area": "area_sqft",
        "builtup_area": "area_sqft",
        "built_up_area": "area_sqft",
        "built_up": "area_sqft",
        "carpet": "carpet_area_sqft",
        "carpet_area": "carpet_area_sqft",
        "plot": "plot_area_sqft",
        "plot_area": "plot_area_sqft",
        "bedrooms": "bhk",
        "bedroom": "bhk",
        "rooms": "bhk",
        "location": "locality",
        "area_name": "locality",
        "deposit": "deposit_inr",
        "security_deposit": "deposit_inr",
        "maintenance": "maintenance_inr",
        "rate_per_sqft": "price_per_sqft",
        "ppsf": "price_per_sqft",
        "transaction": "transaction_type",
        "txn": "transaction_type",
        "deal_type": "transaction_type",
        "type": "property_type",
        "possession": "possession_date",
        "negotiable": "price_negotiable",
        "verify": "verified",
        "owner_contact_id": "source_contact_id",
    },
    "requirement": {
        "price": "budget_max",
        "max_price": "budget_max",
        "max_budget": "budget_max",
        "budget": "budget_max",
        "min_budget": "budget_min",
        "location": "localities",
        "locality": "localities",
        "area": "localities",
        "type": "property_types",
        "property_type": "property_types",
        "bedrooms": "bhk",
        "min_area": "area_min_sqft",
        "max_area": "area_max_sqft",
        "possession": "possession_by",
        "pincode": "pincodes",
    },
    "contact": {
        "phone": "phone_e164",
        "mobile": "phone_e164",
        "phone_number": "phone_e164",
        "mobile_number": "phone_e164",
        "whatsapp": "phone_e164",
        "contact_number": "phone_e164",
        "full_name": "name",
        "person": "name",
    },
}

WRITE_SYSTEM_PROMPT = (
    "You are a careful database assistant for a Pune real-estate CRM. Convert the "
    "owner's change request into a JSON write plan and return ONLY that JSON - no "
    "markdown, no explanation outside the JSON.\n"
    'JSON shape: {"summary": "one sentence", "operations": [{"op": "insert|update|delete", '
    '"entity": "property|requirement|contact", "id": 12, "code": "MPK-P-00042", '
    '"values": {"field": value}}]}\n'
    "Rules:\n"
    "- update/delete must reference an existing row by id or code exactly as the owner "
    "gave it; never invent ids or codes.\n"
    "- insert must not include id/code; put the business values in values.\n"
    "- Only use the allowed fields listed below.\n"
    "- Money is whole rupees (convert '85 lakh' -> 8500000, '1.2 crore' -> 12000000).\n"
    "- Area is square feet (convert guntha/acre/sqm if needed). Dates are ISO "
    "(YYYY-MM-DD). BHK is a number.\n"
    "- Do not plan more than 20 operations and never plan a bulk update of many rows.\n"
    "- If the request is ambiguous or unsafe, return {\"summary\": \"...\", \"operations\": []}."
)

_HEURISTIC_PLAN_WARNING = (
    "This change plan was created by the built-in rules engine (no AI key configured). "
    "Please review every change carefully before confirming."
)


@dataclass(slots=True)
class GeneratedPlan:
    """Raw plan candidate before database resolution/validation."""

    summary: str
    operations: list[dict[str, Any]]
    provider: str
    model: str | None = None
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# lazy integration helpers (catalog is owned by another module)
# ---------------------------------------------------------------------------


def _get_catalog() -> Any | None:
    try:
        from app.services import catalog
    except Exception:  # module not ready / import error -> ORM fallback
        return None
    return catalog


def _get_llm(db: Session) -> Any | None:
    try:
        from app.services.ai.registry import get_llm
    except Exception:
        return None
    try:
        return get_llm(db)
    except Exception:  # pragma: no cover - provider configuration issue
        logger.warning("LLM unavailable for write planning", exc_info=True)
        return None


def _get_nlp() -> Any | None:
    try:
        from app.services import nlp
    except Exception:
        return None
    return nlp


# ---------------------------------------------------------------------------
# value parsing / validation
# ---------------------------------------------------------------------------

_AMOUNT_RE = re.compile(r"([\d][\d,]*(?:\.\d+)?)\s*(cr(?:ore)?|करोड|कोटी|lakh|lac|लाख|k)?", re.I)
_AREA_UNIT_FACTORS = {
    "sqft": 1.0,
    "sq ft": 1.0,
    "sft": 1.0,
    "square feet": 1.0,
    "square foot": 1.0,
    "वर्गफूट": 1.0,
    "guntha": 1089.0,
    "गुंठा": 1089.0,
    "acre": 43560.0,
    "एकर": 43560.0,
    "hectare": 107639.0,
    "ha": 107639.0,
    "sqm": 10.764,
    "sq m": 10.764,
    "square meter": 10.764,
    "square metre": 10.764,
    "sqyd": 9.0,
    "sq yd": 9.0,
    "square yard": 9.0,
}


def _parse_amount_inr(value: Any) -> int | None:
    """Parse "85 lakh", "1.2 Cr", "75,00,000", "₹2.5 कोटी" into rupees."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return int(round(value))
    nlp = _get_nlp()
    if nlp is not None:
        try:
            parsed = nlp.parse_price_inr(str(value))
            if parsed is not None:
                return int(parsed)
        except Exception:  # pragma: no cover - nlp defensive
            pass
    text = ascii_fold(str(value)).replace("₹", " ").replace("rs", " ").replace(",", "")
    match = _AMOUNT_RE.search(text)
    if not match:
        return None
    try:
        number = float(match.group(1).replace(",", "").strip())
    except ValueError:  # pragma: no cover - regex guarantees a number
        return None
    unit = (match.group(2) or "").lower()
    if unit.startswith("cr") or unit in {"करोड", "कोटी"}:
        number *= 10_000_000
    elif unit.startswith("lakh") or unit.startswith("lac") or unit == "लाख":
        number *= 100_000
    elif unit == "k":
        number *= 1_000
    return int(round(number))


def _parse_area_sqft(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    nlp = _get_nlp()
    if nlp is not None:
        try:
            parsed = nlp.extract_area_mention(str(value))
            if isinstance(parsed, tuple) and parsed[0] is not None:
                converted = nlp.convert_area(float(parsed[0]), parsed[1])
                if converted is not None:
                    return float(converted)
        except Exception:  # pragma: no cover - nlp defensive
            pass
    text = ascii_fold(str(value)).replace(",", "")
    match = re.search(r"(\d+(?:\.\d+)?)", text)
    if not match:
        return None
    number = float(match.group(1))
    unit = text[match.end() :].strip()
    for name, factor in _AREA_UNIT_FACTORS.items():
        if unit.startswith(name):
            return round(number * factor, 2)
    return number


def _parse_date_value(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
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


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return ascii_fold(str(value)) in {"1", "true", "yes", "y", "haan", "ha", "on", "sahi"}


def _coerce_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, (tuple, set)):
        return list(value)
    if isinstance(value, str):
        parts = re.split(r"[,;/|]+", value)
        return [part.strip() for part in parts if part.strip()]
    return [value]


def _phone_e164(value: Any) -> str | None:
    nlp = _get_nlp()
    if nlp is not None:
        try:
            normalised = nlp.normalize_phone(str(value))
            if normalised:
                return normalised
        except Exception:  # pragma: no cover - nlp defensive
            pass
    digits = re.sub(r"\D", "", str(value or ""))
    if not digits:
        return None
    if len(digits) == 10:
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91"):
        return f"+{digits}"
    if len(digits) >= 10:
        return f"+{digits}"
    return None


def _normalise_key(key: Any) -> str:
    return re.sub(r"[\s\-]+", "_", ascii_fold(str(key or ""))).strip("_")


def _coerce_field_value(entity: str, field_name: str, value: Any) -> Any:
    if value is None:
        return None
    if field_name in _PRICE_FIELDS:
        parsed = _parse_amount_inr(value)
        if parsed is None:
            raise ValidationError(f"'{value}' is not a valid amount for {field_name}.")
        if parsed < 0:
            raise ValidationError(f"{field_name} cannot be negative.")
        return parsed
    if field_name in _AREA_FIELDS:
        parsed_area = _parse_area_sqft(value)
        if parsed_area is None:
            raise ValidationError(f"'{value}' is not a valid area for {field_name}.")
        if parsed_area < 0:
            raise ValidationError(f"{field_name} cannot be negative.")
        return parsed_area
    if field_name in _DATE_FIELDS:
        parsed_date = _parse_date_value(value)
        if parsed_date is None:
            raise ValidationError(f"'{value}' is not a valid date for {field_name}.")
        return parsed_date
    if field_name in _BOOL_FIELDS:
        return _coerce_bool(value)
    if field_name == "bhk":
        # Property BHK is a single number; requirement BHK is a JSON list.
        if entity == "property":
            try:
                return float(value)
            except (TypeError, ValueError):
                raise ValidationError(f"'{value}' is not a valid BHK value.") from None
        cleaned: list[float] = []
        for item in _coerce_list(value):
            try:
                cleaned.append(float(item))
            except (TypeError, ValueError):
                raise ValidationError(f"'{item}' is not a valid BHK value.") from None
        return cleaned
    if field_name in _LIST_FIELDS:
        items = _coerce_list(value)
        if field_name == "photos":
            return items
        return [str(item).strip() for item in items if str(item).strip()]
    return value


def _normalise_values(
    db: Session,
    entity: str,
    operation: str,
    values: dict[str, Any],
    *,
    existing: Any | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate raw values for one operation.

    Returns ``(schema_values, apply_values)``: the first is the Pydantic
    validated payload (used for re-validation/display), the second is the
    catalogue-normalised payload handed to ``services.catalog``.
    """
    if not isinstance(values, dict):
        raise ValidationError("The 'values' of an operation must be an object.")
    allowed_fields = _INSERT_FIELDS[entity] if operation == "insert" else _UPDATE_FIELDS[entity]
    schema = _INSERT_SCHEMAS[entity] if operation == "insert" else _UPDATE_SCHEMAS[entity]
    aliases = _VALUE_ALIASES.get(entity, {})

    cleaned: dict[str, Any] = {}
    for raw_key, raw_value in values.items():
        key = _normalise_key(raw_key)
        key = aliases.get(key, key)
        if key not in allowed_fields:
            allowed = ", ".join(sorted(allowed_fields))
            raise ValidationError(
                f"Field '{raw_key}' cannot be set on a {entity}. Allowed fields: {allowed}."
            )
        cleaned[key] = _coerce_field_value(entity, key, raw_value)

    if not cleaned:
        raise ValidationError("An operation needs at least one value to change.")

    try:
        validated = schema(**cleaned)
    except PydanticValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        location = ".".join(str(part) for part in first.get("loc", ())) or "value"
        raise ValidationError(
            f"Invalid value for {entity} field '{location}': {first.get('msg', 'invalid value')}."
        ) from None

    if operation == "insert":
        schema_values = validated.model_dump(exclude_none=True)
    else:
        schema_values = validated.model_dump(exclude_unset=True)
        schema_values = {key: value for key, value in schema_values.items() if key != "status_note" or value}
        if not schema_values:
            raise ValidationError("An update operation needs at least one value to change.")

    _check_business_rules(entity, operation, schema_values, existing)

    apply_values = dict(schema_values)
    normalised_by_catalog = False
    catalog = _get_catalog()
    if catalog is not None:
        try:
            if entity == "property":
                if existing is not None:
                    # ``partial=True`` normalisation needs the current values to
                    # recalculate derived fields (title, price_per_sqft ...).
                    db.info["_property_defaults"] = {
                        "price_inr": getattr(existing, "price_inr", None),
                        "area_sqft": getattr(existing, "area_sqft", None),
                        "transaction_type": getattr(existing, "transaction_type", "sale"),
                        "bhk": getattr(existing, "bhk", None),
                        "property_type": getattr(existing, "property_type", "flat"),
                        "locality": getattr(existing, "locality", None),
                        "city": getattr(existing, "city", "Pune"),
                        "title": getattr(existing, "title", None),
                    }
                apply_values = dict(
                    catalog.normalise_property_payload(
                        db, schema_values, partial=operation == "update"
                    )
                )
                normalised_by_catalog = True
            elif entity == "requirement":
                apply_values = dict(
                    catalog.normalise_requirement_payload(
                        db, schema_values, partial=operation == "update"
                    )
                )
                normalised_by_catalog = True
        except AppError:
            raise
        except Exception:  # pragma: no cover - catalog defensive
            logger.warning("catalog normalisation failed; using fallback", exc_info=True)
            normalised_by_catalog = False
    if not normalised_by_catalog:
        apply_values = _fallback_normalise(db, entity, apply_values)
    return schema_values, apply_values


def _check_business_rules(
    entity: str,
    operation: str,
    values: dict[str, Any],
    existing: Any | None,
) -> None:
    if entity == "requirement":
        budget_min = values.get("budget_min", getattr(existing, "budget_min", None))
        budget_max = values.get("budget_max", getattr(existing, "budget_max", None))
        if budget_min is not None and budget_max is not None and budget_min > budget_max:
            raise ValidationError("budget_min cannot be greater than budget_max.")
        if operation == "insert" and not any(
            key in values
            for key in (
                "contact_id",
                "localities",
                "budget_min",
                "budget_max",
                "property_types",
                "bhk",
                "intent",
            )
        ):
            raise ValidationError(
                "A new requirement needs at least a contact, locality, budget, type or BHK."
            )
    if entity == "property":
        price = values.get("price_inr")
        if price is not None and int(price) < 0:
            raise ValidationError("price_inr cannot be negative.")
        if operation == "insert" and not any(
            key in values
            for key in ("title", "locality", "price_inr", "address", "area_sqft", "property_type")
        ):
            raise ValidationError(
                "A new property needs at least a title, locality, price, area or property type."
            )
    if entity == "contact" and operation == "insert":
        if not any(key in values for key in ("name", "phone_e164", "phone_raw")):
            raise ValidationError("A new contact needs at least a name or a phone number.")


def _fallback_normalise(db: Session, entity: str, values: dict[str, Any]) -> dict[str, Any]:
    """Normalise locality/phone when ``services.catalog`` is not available."""
    result = dict(values)
    if entity in {"property", "requirement"}:
        try:
            from app.models import Locality

            def canonical_locality(raw: str) -> str:
                name = title_case_locality(raw)
                normalised = ascii_fold(name)
                row = (
                    db.execute(
                        select(Locality).where(func.lower(Locality.name) == normalised).limit(1)
                    )
                    .scalars()
                    .first()
                )
                return row.name if row else name

            if entity == "property":
                if isinstance(result.get("locality"), str) and result["locality"]:
                    result["locality"] = canonical_locality(result["locality"])
                if result.get("locality"):
                    result["locality_norm"] = ascii_fold(str(result["locality"]))
            else:
                if isinstance(result.get("localities"), list):
                    result["localities"] = [
                        canonical_locality(str(item)) for item in result["localities"] if str(item).strip()
                    ]
                elif isinstance(result.get("localities"), str):
                    result["localities"] = [canonical_locality(result["localities"])]
        except Exception:  # pragma: no cover - defensive
            pass
    if entity == "contact":
        if result.get("phone_e164"):
            result["phone_e164"] = _phone_e164(result["phone_e164"])
        if result.get("name"):
            result["name_norm"] = normalize_name(str(result["name"]))
    return result


# ---------------------------------------------------------------------------
# resolution against the database
# ---------------------------------------------------------------------------


def _resolve_target(
    db: Session,
    entity: str,
    *,
    identifier: int | None,
    code: str | None,
) -> Any:
    if entity == "property":
        if code:
            candidate = str(code).strip()
            row = (
                db.execute(
                    select(Property).where(func.upper(Property.code) == candidate.upper()).limit(1)
                )
                .scalars()
                .first()
            )
            if row is not None:
                return row
        if identifier is not None:
            row = db.get(Property, int(identifier))
            if row is not None:
                return row
        raise ValidationError(f"Property '{code or identifier}' was not found.")
    if entity == "requirement":
        if identifier is not None:
            row = db.get(Requirement, int(identifier))
            if row is not None:
                return row
        raise ValidationError(f"Requirement '{identifier or code}' was not found.")
    if entity == "contact":
        if identifier is not None:
            row = db.get(Contact, int(identifier))
            if row is not None:
                return row
        if code:
            phone = _phone_e164(code)
            if phone:
                row = (
                    db.execute(select(Contact).where(Contact.phone_e164 == phone).limit(1))
                    .scalars()
                    .first()
                )
                if row is not None:
                    return row
        raise ValidationError(f"Contact '{identifier or code}' was not found.")
    raise ValidationError(f"Unknown entity '{entity}'.")


def _assert_writable(db: Session, entity: str, obj: Any) -> None:
    if entity == "property":
        if getattr(obj, "deleted_at", None) is not None:
            raise ValidationError("That property has been deleted and cannot be changed.")
        if getattr(obj, "duplicate_of_id", None) is not None or getattr(obj, "status", "") == "duplicate":
            raise ValidationError(
                "That property was merged into another listing; edit the master listing instead."
            )
    elif entity == "requirement":
        if getattr(obj, "deleted_at", None) is not None:
            raise ValidationError("That requirement has been deleted and cannot be changed.")
    elif entity == "contact":
        if getattr(obj, "deleted_at", None) is not None:
            raise ValidationError("That contact has been deleted and cannot be changed.")
        if getattr(obj, "merged_into_id", None) is not None:
            raise ValidationError("That contact was merged into another contact; edit the master contact.")


def _entity_label(entity: str, obj: Any) -> str:
    if entity == "property":
        code = getattr(obj, "code", None) or f"#{obj.id}"
        title = getattr(obj, "title", None) or getattr(obj, "locality", None) or "listing"
        return f"{code}: {title}"[:160]
    if entity == "requirement":
        return (
            f"Requirement #{obj.id} ({getattr(obj, 'intent', 'buy')}"
            f", budget {getattr(obj, 'budget_max', None) or 'not set'})"
        )
    name = getattr(obj, "name", None) or getattr(obj, "phone_e164", None) or f"#{obj.id}"
    return f"Contact #{obj.id}: {name}"[:160]


def _insert_label(entity: str, values: dict[str, Any]) -> str:
    if entity == "property":
        bhk = values.get("bhk")
        parts = [
            f"{bhk:g} BHK" if isinstance(bhk, (int, float)) and bhk else "",
            str(values.get("property_type") or "property"),
            "in " + str(values["locality"]) if values.get("locality") else "",
        ]
        text = " ".join(part for part in parts if part)
        price = values.get("price_inr")
        if price:
            text += f" at ₹{int(price):,}"
        return f"New {text}".strip()
    if entity == "requirement":
        return f"New {values.get('intent', 'buy')} requirement"
    name = values.get("name") or values.get("phone_e164") or "contact"
    return f"New contact: {name}"


def _model_columns(model: Any) -> set[str]:
    return set(model.__table__.columns.keys())


def _resolve_plan(
    db: Session, operations: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate and resolve a raw JSON plan against the current database."""
    resolved: list[dict[str, Any]] = []
    preview_rows: list[dict[str, Any]] = []
    for index, raw in enumerate(operations):
        if not isinstance(raw, dict):
            raise ValidationError(f"Operation {index + 1} is not an object.")
        operation = str(raw.get("op") or "").strip().lower()
        entity = str(raw.get("entity") or "").strip().lower()
        if operation not in {"insert", "update", "delete"}:
            raise ValidationError(
                f"Operation {index + 1} has an invalid 'op' (use insert, update or delete)."
            )
        if entity not in ENTITY_LABELS:
            raise ValidationError(
                f"Operation {index + 1} has an invalid 'entity' (use property, requirement or contact)."
            )
        raw_values = raw.get("values") or {}
        identifier = raw.get("id")
        if identifier is not None:
            try:
                identifier = int(identifier)
            except (TypeError, ValueError):
                raise ValidationError(f"Operation {index + 1} has an invalid id.") from None
        code = raw.get("code") if raw.get("code") else None

        if operation == "insert":
            if not raw_values:
                raise ValidationError(f"Operation {index + 1} (insert) has no values.")
            schema_values, apply_values = _normalise_values(db, entity, "insert", raw_values)
            label = _insert_label(entity, apply_values)
            resolved.append(
                {
                    "op": "insert",
                    "entity": entity,
                    "id": None,
                    "schema_values": schema_values,
                    "apply_values": apply_values,
                    "label": label,
                }
            )
            preview_rows.append(
                {
                    "op": "insert",
                    "entity": entity,
                    "label": label,
                    "values": to_jsonable(apply_values),
                }
            )
            continue

        target = _resolve_target(db, entity, identifier=identifier, code=code)
        _assert_writable(db, entity, target)
        label = _entity_label(entity, target)
        if operation == "delete":
            resolved.append(
                {
                    "op": "delete",
                    "entity": entity,
                    "id": target.id,
                    "schema_values": {},
                    "apply_values": {},
                    "label": label,
                }
            )
            preview_rows.append(
                {"op": "delete", "entity": entity, "id": target.id, "label": label}
            )
            continue

        if not raw_values:
            raise ValidationError(f"Operation {index + 1} (update) has no values to change.")
        schema_values, apply_values = _normalise_values(
            db, entity, "update", raw_values, existing=target
        )
        changes: dict[str, Any] = {}
        model_columns = _model_columns({"property": Property, "requirement": Requirement, "contact": Contact}[entity])
        for key, new_value in apply_values.items():
            if key not in model_columns or key == "last_seen_at":
                continue
            old_value = getattr(target, key, None)
            if old_value == new_value:
                continue
            changes[key] = {"from": to_jsonable(old_value), "to": to_jsonable(new_value)}
        resolved.append(
            {
                "op": "update",
                "entity": entity,
                "id": target.id,
                "schema_values": schema_values,
                "apply_values": apply_values,
                "label": label,
            }
        )
        preview_rows.append(
            {
                "op": "update",
                "entity": entity,
                "id": target.id,
                "label": label,
                "changes": changes,
            }
        )
    if len(resolved) > MAX_OPERATIONS:
        raise ValidationError(
            f"That plan changes {len(resolved)} rows, which is more than the limit of "
            f"{MAX_OPERATIONS}. Please split it into smaller confirmations."
        )
    return resolved, preview_rows


# ---------------------------------------------------------------------------
# plan generation (LLM first, rules engine fallback)
# ---------------------------------------------------------------------------


def _allowed_fields_text() -> str:
    lines: list[str] = []
    for entity in ("property", "requirement", "contact"):
        lines.append(f"{entity} insert fields: {', '.join(sorted(_INSERT_FIELDS[entity]))}")
        lines.append(f"{entity} update fields: {', '.join(sorted(_UPDATE_FIELDS[entity]))}")
    return "\n".join(lines)


def build_write_prompt(question: str) -> str:
    return (
        "Allowed fields per entity:\n"
        f"{_allowed_fields_text()}\n\n"
        "Example: {\"summary\": \"Mark MPK-P-00001 as sold\", \"operations\": "
        "[{\"op\": \"update\", \"entity\": \"property\", \"code\": \"MPK-P-00001\", "
        "\"values\": {\"status\": \"sold\"}}]}\n"
        "Example: {\"summary\": \"Add a 3BHK flat in Baner\", \"operations\": "
        "[{\"op\": \"insert\", \"entity\": \"property\", \"values\": {\"title\": "
        "\"3BHK flat in Baner\", \"transaction_type\": \"sale\", \"bhk\": 3, "
        "\"locality\": \"Baner\", \"price_inr\": 12000000}}]}\n\n"
        f"OWNER CHANGE REQUEST: {question.strip()}\n\n"
        "Return the JSON plan now."
    )


def _parse_plan_json(text: str) -> tuple[str, list[dict[str, Any]]] | None:
    if not text:
        return None
    raw = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", raw, re.IGNORECASE | re.DOTALL)
    candidate = fenced.group(1).strip() if fenced else raw
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        payload = json.loads(candidate[start : end + 1])
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    operations = payload.get("operations")
    if not isinstance(operations, list):
        return None
    summary = str(payload.get("summary") or "").strip() or "Requested changes"
    return summary, operations


def _generate_with_llm(db: Session, question: str) -> tuple[GeneratedPlan | None, bool]:
    """Return ``(plan, llm_available)``; ``plan`` is None when unusable."""
    llm = _get_llm(db)
    if llm is None:
        return None, False
    try:
        result = llm.complete(
            system=WRITE_SYSTEM_PROMPT,
            user=build_write_prompt(question),
            temperature=0.0,
            max_tokens=1200,
            json_mode=True,
        )
    except Exception as exc:  # pragma: no cover - network / provider failure
        logger.warning("LLM write plan generation failed: %s", exc)
        return None, True
    parsed = _parse_plan_json(getattr(result, "text", "") or "")
    if parsed is None:
        return None, True
    summary, operations = parsed
    return (
        GeneratedPlan(
            summary=summary,
            operations=operations,
            provider=str(getattr(result, "provider", "llm")),
            model=getattr(result, "model", None),
        ),
        True,
    )


_STATUS_ALIASES = {
    "on hold": "on_hold",
    "on-hold": "on_hold",
    "under review": "under_review",
    "under-review": "under_review",
    "sold": "sold",
    "rented": "rented",
    "active": "active",
    "inactive": "inactive",
    "expired": "expired",
    "draft": "draft",
}


def _heuristic_plan(question: str) -> GeneratedPlan | None:
    """Rules parser for simple commands such as "set price of MPK-P-0001 to 85 lakh"."""
    text = question.strip()
    folded = ascii_fold(text)
    code_match = re.search(r"(MPK-P-\d{3,6})", text, re.IGNORECASE)
    requirement_match = re.search(r"requirement\s*#?\s*(\d+)", folded)

    if code_match:
        code = code_match.group(1).upper()
        values: dict[str, Any] = {}
        if re.search(r"\b(delete|remove|discard|cancel)\b", folded):
            return GeneratedPlan(
                summary=f"Delete listing {code}",
                operations=[{"op": "delete", "entity": "property", "code": code}],
                provider="heuristic",
                warnings=[_HEURISTIC_PLAN_WARNING],
            )
        status_match = re.search(
            r"(?:mark|set|change|make)\b[^.]*?\b(?:as\s+)?("
            + "|".join(sorted(_STATUS_ALIASES, key=len, reverse=True))
            + r")\b",
            folded,
        )
        if status_match:
            values["status"] = _STATUS_ALIASES.get(status_match.group(1))
        if re.search(r"\bprice\b|\brate\b|\bcost\b|\bamount\b", folded):
            price_match = re.search(
                r"(?:to|at|is|=)\s*(?:rs\.?\s*)?([\d][\d,]*(?:\.\d+)?\s*(?:cr(?:ore)?|lakh|lac|k)?)",
                folded,
            ) or re.search(r"(₹\s*[\d][\d,]*(?:\s*(?:cr(?:ore)?|lakh|lac))?)", folded)
            if price_match:
                values["price_inr"] = _parse_amount_inr(price_match.group(1))
        if re.search(r"\barea\b|\bsqft\b|\bsq\.?\s*ft\b", folded):
            area_match = re.search(
                r"(?:to|at|is|=)\s*([\d][\d,]*(?:\.\d+)?\s*(?:sq\.?\s*ft|sqft|sft|guntha|acre|sqm)?)",
                folded,
            )
            if area_match:
                values["area_sqft"] = _parse_area_sqft(area_match.group(1))
        if re.search(r"\bverify\b|\bverified\b", folded):
            values["verified"] = not bool(re.search(r"\bunverified|not verified\b", folded))
        note_match = re.search(r"(?:note|notes|remark)\s*[:\-]\s*(.+)$", text, re.IGNORECASE)
        if note_match:
            values["notes"] = note_match.group(1).strip()[:500]
        values = {key: value for key, value in values.items() if value is not None}
        if values:
            return GeneratedPlan(
                summary=f"Update listing {code}",
                operations=[
                    {"op": "update", "entity": "property", "code": code, "values": values}
                ],
                provider="heuristic",
                warnings=[_HEURISTIC_PLAN_WARNING],
            )

    if requirement_match:
        requirement_id = int(requirement_match.group(1))
        values = {}
        if re.search(r"\bbudget\b|\bprice\b", folded):
            budget_match = re.search(
                r"(?:to|at|is|=)\s*(?:rs\.?\s*)?([\d][\d,]*(?:\.\d+)?\s*(?:cr(?:ore)?|lakh|lac|k)?)",
                folded,
            )
            if budget_match:
                amount = _parse_amount_inr(budget_match.group(1))
                if amount is not None:
                    field = "budget_min" if re.search(r"\bmin(?:imum)?\b", folded) else "budget_max"
                    values[field] = amount
        if re.search(r"\bstatus\b", folded):
            status_match = re.search(
                r"(?:mark|set|change|make)\b[^.]*?\b(?:as\s+)?(new|matching|shared|converted|closed|on[ _]hold)\b",
                folded,
            )
            if status_match:
                values["status"] = status_match.group(1).replace(" ", "_")
        if values:
            return GeneratedPlan(
                summary=f"Update requirement #{requirement_id}",
                operations=[
                    {
                        "op": "update",
                        "entity": "requirement",
                        "id": requirement_id,
                        "values": values,
                    }
                ],
                provider="heuristic",
                warnings=[_HEURISTIC_PLAN_WARNING],
            )
    return None


def generate_plan(db: Session, question: str) -> GeneratedPlan:
    """Produce a raw write plan; raises ValidationError when none can be made."""
    llm_plan, llm_available = _generate_with_llm(db, question)
    if llm_plan is not None and llm_plan.operations:
        return llm_plan

    heuristic = _heuristic_plan(question)
    if heuristic is not None:
        if llm_available:
            heuristic.warnings.insert(
                0,
                "The AI response was not a usable plan, so a rules-based plan is shown instead.",
            )
        return heuristic

    if not llm_available:
        raise ValidationError(
            "Write plans need a configured AI model, or a simple command such as "
            "'Set price of MPK-P-00001 to 85 lakh'. Configure an AI key in Settings "
            "or use the normal edit forms."
        )
    raise ValidationError(
        "The AI response was not a usable write plan, so nothing was changed. "
        "Please rephrase the request, for example: 'Set price of MPK-P-00001 to 85 lakh'."
    )


# ---------------------------------------------------------------------------
# preview / apply
# ---------------------------------------------------------------------------


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _expire_stale_previews(db: Session) -> None:
    cutoff = utcnow() - timedelta(minutes=PREVIEW_TTL_MINUTES)
    db.execute(
        sql_update(SqlQueryLog)
        .where(
            SqlQueryLog.mode == "write_preview",
            SqlQueryLog.confirmed.is_(False),
            SqlQueryLog.status == "ok",
            SqlQueryLog.created_at < cutoff,
        )
        .values(
            status="error",
            error="Preview expired before confirmation; nothing was changed. Please create a new preview.",
        )
    )
    db.commit()


def preview_write(db: Session, question: str) -> WritePlanPreview:
    """Build and persist a validated, non-executed write plan."""
    question = (question or "").strip()
    if len(question) < 2:
        raise ValidationError("Please describe the change you want to make.")
    _expire_stale_previews(db)

    generated = generate_plan(db, question)
    if not generated.operations:
        raise ValidationError(
            "I could not find a concrete change in that request. Nothing was changed."
        )
    if len(generated.operations) > MAX_OPERATIONS:
        raise ValidationError(
            f"That request changes {len(generated.operations)} rows, more than the limit of "
            f"{MAX_OPERATIONS}. Please split it into smaller confirmations."
        )

    resolved, preview_rows = _resolve_plan(db, generated.operations)
    if not resolved:
        raise ValidationError("I could not find a concrete change in that request. Nothing was changed.")

    now = utcnow()
    expires_at = now + timedelta(minutes=PREVIEW_TTL_MINUTES)
    plan_operations = [
        {
            "op": operation["op"],
            "entity": operation["entity"],
            "id": operation["id"],
            "values": operation["schema_values"],
        }
        for operation in resolved
    ]
    log = SqlQueryLog(
        question=question,
        sql_text=None,
        mode="write_preview",
        status="ok",
        row_count=None,
        explanation=generated.summary,
        confirmed=False,
        params=to_jsonable(
            {
                "operations": generated.operations,
                "plan": plan_operations,
                "preview_rows": preview_rows,
                "provider": generated.provider,
                "model": generated.model,
                "summary": generated.summary,
                "warnings": generated.warnings,
                "created_at": now.isoformat(),
                "expires_at": expires_at.isoformat(),
            }
        ),
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    warnings = [
        *generated.warnings,
        f"Nothing has been changed yet. Confirm within {PREVIEW_TTL_MINUTES} minutes to apply.",
    ]
    return WritePlanPreview(
        preview_id=log.id,
        question=question,
        plan=[
            WriteOperation(
                op=operation["op"],
                entity=operation["entity"],
                id=operation["id"],
                values=to_jsonable(operation["schema_values"]),
            )
            for operation in resolved
        ],
        preview_rows=preview_rows,
        summary=generated.summary,
        warnings=warnings,
        requires_confirmation=True,
        expires_at=expires_at,
    )


def _apply_operation(db: Session, operation: dict[str, Any], summary: str) -> dict[str, Any]:
    entity = operation["entity"]
    action = operation["op"]
    schema_values = dict(operation.get("schema_values") or {})
    apply_values = dict(operation.get("apply_values") or {})
    catalog = _get_catalog()
    model = {"property": Property, "requirement": Requirement, "contact": Contact}[entity]
    model_columns = _model_columns(model)
    # ``services.catalog`` owns normalisation, so it receives the validated schema
    # payload; the ORM fallback uses the catalogue-normalised values.
    catalog_values = {key: value for key, value in schema_values.items() if key in model_columns}
    filtered = {key: value for key, value in apply_values.items() if key in model_columns}

    if action == "insert":
        created_entity = None
        extra: dict[str, Any] = {}
        if entity == "property":
            if catalog is not None:
                created_entity = catalog.create_property(
                    db, schema_values, source_channel="textsql", actor="owner"
                )
                if created_entity is not None and created_entity.id is None:
                    db.flush()
            else:
                created_entity = Property(**filtered)
                db.add(created_entity)
                db.flush()
                if not created_entity.code:
                    created_entity.code = f"MPK-P-{created_entity.id:05d}"
                db.flush()
            entity_id = created_entity.id
        elif entity == "requirement":
            if catalog is not None:
                created_entity = catalog.create_requirement(
                    db, schema_values, source_channel="textsql"
                )
                if created_entity is not None and created_entity.id is None:
                    db.flush()
            else:
                created_entity = Requirement(**filtered)
                db.add(created_entity)
                db.flush()
            entity_id = created_entity.id
        else:  # contact
            phone = schema_values.get("phone_e164") or schema_values.get("phone_raw")
            contact_name = schema_values.get("name")
            roles = schema_values.get("roles") or []
            if catalog is not None:
                created_entity, created = catalog.upsert_contact(
                    db,
                    phone=phone,
                    name=contact_name,
                    channel="textsql",
                    roles=roles if isinstance(roles, list) else None,
                )
                extra["created"] = created
            else:
                created_entity, extra["created"] = _fallback_upsert_contact(
                    db, phone=phone, name=contact_name, roles=roles
                )
            entity_id = created_entity.id
            # ``upsert_contact`` handles name/phone/roles; fill in the rest.
            for key, value in schema_values.items():
                if key in {"phone_e164", "phone_raw", "name", "roles"} or value is None:
                    continue
                if key in model_columns:
                    setattr(created_entity, key, value)
            if schema_values.get("name"):
                created_entity.name_norm = normalize_name(str(schema_values["name"]))
            db.flush()
        after = _compact_snapshot(created_entity, model_columns)
        audit.record_audit(
            db,
            entity_type=entity,
            entity_id=entity_id,
            action="ask_write_created",
            after=after,
            actor="owner",
            note=f"Text-to-SQL insert: {summary}"[:400],
        )
        db.flush()
        return {
            "op": action,
            "entity": entity,
            "id": entity_id,
            "action": "created" if extra.get("created", True) else "updated",
            "label": operation.get("label"),
        }

    entity_id = int(operation["id"])
    target = db.get(model, entity_id)
    if target is None:
        raise ValidationError(f"The {entity} #{entity_id} no longer exists; nothing was changed.")
    before = _compact_snapshot(target, model_columns)

    if action == "update":
        if catalog is not None:
            updater = getattr(catalog, f"update_{entity}", None)
            if callable(updater):
                if entity == "property":
                    updater(db, target, catalog_values, actor="owner")
                else:
                    updater(db, target, catalog_values)
            else:  # contacts have no catalog updater yet
                for key, value in catalog_values.items():
                    setattr(target, key, value)
                if target.__tablename__ == "contacts":
                    if catalog_values.get("name"):
                        target.name_norm = normalize_name(str(catalog_values["name"]))
                    if catalog_values.get("phone_e164"):
                        target.phone_e164 = _phone_e164(catalog_values["phone_e164"])
                db.flush()
        else:
            for key, value in filtered.items():
                setattr(target, key, value)
            db.flush()
        after = _compact_snapshot(target, model_columns)
        audit.record_audit(
            db,
            entity_type=entity,
            entity_id=entity_id,
            action="ask_write_updated",
            before={key: before.get(key) for key in filtered if key in before},
            after={key: after.get(key) for key in filtered if key in after},
            actor="owner",
            note=f"Text-to-SQL update: {summary}"[:400],
        )
        db.flush()
        return {
            "op": action,
            "entity": entity,
            "id": entity_id,
            "action": "updated",
            "label": operation.get("label"),
        }

    # delete = soft delete (never physically destroys business data)
    catalog_deleter = getattr(catalog, f"delete_{entity}", None) if catalog is not None else None
    if callable(catalog_deleter):
        if entity == "property":
            catalog_deleter(db, target, actor="owner")
        else:  # pragma: no cover - only properties have a catalog deleter today
            catalog_deleter(db, target)
    else:
        target.deleted_at = utcnow()
        if hasattr(target, "status"):
            target.status = "inactive"
        db.flush()
    after = _compact_snapshot(target, model_columns)
    audit.record_audit(
        db,
        entity_type=entity,
        entity_id=entity_id,
        action="ask_write_deleted",
        before=before,
        after=after,
        actor="owner",
        note=f"Text-to-SQL soft delete: {summary}"[:400],
    )
    db.flush()
    return {
        "op": action,
        "entity": entity,
        "id": entity_id,
        "action": "deleted",
        "label": operation.get("label"),
    }


def _compact_snapshot(obj: Any, allowed: set[str]) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    for key in allowed:
        if key in {"photos"}:
            continue
        snapshot[key] = to_jsonable(getattr(obj, key, None))
    return snapshot


def _fallback_upsert_contact(
    db: Session, *, phone: Any, name: Any, roles: Any
) -> tuple[Contact, bool]:
    phone_e164 = _phone_e164(phone) if phone else None
    existing = None
    if phone_e164:
        existing = (
            db.execute(select(Contact).where(Contact.phone_e164 == phone_e164).limit(1))
            .scalars()
            .first()
        )
    if existing is not None:
        return existing, False
    contact = Contact(
        phone_e164=phone_e164,
        phone_raw=str(phone) if phone else None,
        name=str(name) if name else None,
        name_norm=normalize_name(str(name)) if name else None,
        roles=[str(role) for role in roles] if isinstance(roles, list) else [],
        source_channel="textsql",
    )
    db.add(contact)
    db.flush()
    return contact, True


def _mark_preview_failed(db: Session, preview_id: int, message: str) -> None:
    try:
        log = db.get(SqlQueryLog, preview_id)
        if log is not None:
            log.status = "error"
            log.error = message[:1000]
            db.add(log)
            db.commit()
    except Exception:  # pragma: no cover - best effort
        logger.warning("Could not mark preview %s as failed", preview_id, exc_info=True)
        db.rollback()


def apply_write(db: Session, preview_id: int, *, actor: str = "owner") -> WriteApplyResult:
    """Apply a previously previewed plan after explicit confirmation."""
    log = db.get(SqlQueryLog, preview_id)
    if log is None:
        raise NotFoundError(f"Write preview {preview_id} was not found.")
    if log.mode != "write_preview":
        raise ValidationError("That record is not a write preview.")
    if log.confirmed:
        raise ConflictError("This write plan was already applied.")
    if log.status == "error":
        raise ValidationError(
            log.error or "This write preview is no longer valid. Please create a new preview."
        )

    params = log.params or {}
    raw_operations = params.get("operations") or []
    if not isinstance(raw_operations, list) or not raw_operations:
        raise ValidationError("This write preview does not contain any operations.")
    if len(raw_operations) > MAX_OPERATIONS:
        raise ValidationError(
            f"This preview contains {len(raw_operations)} operations, more than the limit of "
            f"{MAX_OPERATIONS}."
        )

    created_at = _as_utc(log.created_at)
    if created_at is not None and utcnow() - created_at > timedelta(minutes=PREVIEW_TTL_MINUTES):
        _mark_preview_failed(
            db,
            preview_id,
            "Preview expired before confirmation; nothing was changed. Please create a new preview.",
        )
        raise ValidationError(
            "This preview expired. Nothing was changed - please create a new preview."
        )

    summary = str(params.get("summary") or log.explanation or "Requested changes")
    resolved, _preview_rows = _resolve_plan(db, raw_operations)

    results: list[dict[str, Any]] = []
    try:
        for operation in resolved:
            results.append(_apply_operation(db, operation, summary))
        log.confirmed = True
        log.status = "ok"
        log.row_count = len(results)
        log.error = None
        log.params = to_jsonable(
            {
                **params,
                "applied": results,
                "applied_at": utcnow().isoformat(),
                "applied_by": actor,
            }
        )
        db.add(log)
        db.commit()
    except AppError as exc:
        db.rollback()
        _mark_preview_failed(db, preview_id, exc.message)
        return WriteApplyResult(
            ok=False,
            applied=0,
            results=results,
            message=f"Nothing was changed: {exc.message}",
            log_id=preview_id,
        )
    except Exception as exc:  # pragma: no cover - unexpected database failure
        db.rollback()
        logger.exception("Write plan %s failed while applying", preview_id)
        _mark_preview_failed(
            db,
            preview_id,
            "The database rejected the change; nothing was written. Check data/logs/app.log.",
        )
        return WriteApplyResult(
            ok=False,
            applied=0,
            results=results,
            message=(
                "Nothing was changed because the database rejected the change. "
                "Check data/logs/app.log for details."
            ),
            log_id=preview_id,
        )

    return WriteApplyResult(
        ok=True,
        applied=len(results),
        results=results,
        message=f"Applied {len(results)} change(s) successfully.",
        log_id=preview_id,
    )


__all__ = [
    "MAX_OPERATIONS",
    "PREVIEW_TTL_MINUTES",
    "apply_write",
    "build_write_prompt",
    "generate_plan",
    "preview_write",
]
