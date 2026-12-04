"""Apply an extraction to the CRM: create/update entities, run the data-quality pipeline.

This is the bridge between AI and the business schema.  It:

1. writes an :class:`~app.models.extraction.Extraction` audit row,
2. creates or updates a ``Property`` / ``Requirement`` through
   :mod:`app.services.catalog`,
3. runs dedupe, integrity checks and matching (guarded imports -- the pipeline
   must never crash while those modules are mid-build),
4. creates a review item when the extraction is uncertain or incomplete,
5. records intent/language on the source message.

Returns :class:`ApplyOutcome`; nothing here commits -- the caller's session
owns the transaction.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Contact, Conversation, Extraction, Message, Property, Requirement, ReviewItem
from app.models.enums import (
    ExtractionKinds,
    ExtractionStatus,
    ReviewKinds,
    Severities,
)
from app.schemas.extraction import ExtractionPayload
from app.services import settings_store
from app.services.extraction import normalizer, prompts
from app.services.extraction.heuristic import (
    INTENT_PROPERTY_OFFER,
    INTENT_REQUIREMENT,
    summarize,
)
from app.services.extraction.llm_extractor import ExtractionOutcome
from app.services.nlp import clean_message_text, detect_language
from app.utils.time import days_ago_utc

logger = logging.getLogger(__name__)

_OPEN_REQUIREMENT_STATUSES = ("new", "matching", "shared")


class ApplyOutcome(BaseModel):
    """Everything the pipeline needs to know after applying one extraction."""

    property_id: int | None = None
    requirement_id: int | None = None
    review_item_ids: list[int] = Field(default_factory=list)
    duplicates: list[dict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def source_text(message: Message | None, call: Any | None) -> str:
    """The message body / call transcript that produced this extraction."""
    for candidate in (
        getattr(message, "body", None),
        getattr(message, "transcript", None),
        getattr(call, "transcript", None),
        getattr(call, "summary", None),
    ):
        if candidate:
            return str(candidate)
    return ""


def _source_channel(db: Session, message: Message | None, call: Any | None) -> str | None:
    if call is not None:
        return "voice"
    if message is not None and message.conversation_id:
        conversation = db.get(Conversation, message.conversation_id)
        if conversation is not None and conversation.channel:
            return conversation.channel
    return "whatsapp" if message is not None else None


def _kind_for(payload: ExtractionPayload) -> str:
    if payload.intent == INTENT_PROPERTY_OFFER:
        return ExtractionKinds.PROPERTY
    if payload.intent == INTENT_REQUIREMENT:
        return ExtractionKinds.REQUIREMENT
    return ExtractionKinds.GENERAL


def _confidence_threshold(db: Session) -> float:
    try:
        return settings_store.get_float(db, "ai_confidence_threshold", 0.6)
    except Exception:  # pragma: no cover - settings store failure
        return 0.6


def _dedupe_threshold(db: Session) -> float:
    try:
        return settings_store.get_float(db, "dedupe_review_threshold", 0.75)
    except Exception:  # pragma: no cover
        return 0.75


def _guarded(
    result: ApplyOutcome,
    label: str,
    module_name: str,
    function_name: str,
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Call an optional data-engineering function; failures become warnings.

    Dedupe / integrity / matching modules are written by a different owner and
    may not exist yet (or may be partially written).  The ingestion pipeline
    must keep working, so import and attribute problems are logged and surfaced
    on the outcome instead of propagating.
    """
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        message = f"{label} unavailable ({exc.__class__.__name__}: {exc}); skipped."
        logger.info(message)
        result.warnings.append(message)
        return None
    function = getattr(module, function_name, None)
    if function is None:
        message = f"{label} not implemented on {module_name}; skipped."
        logger.info(message)
        result.warnings.append(message)
        return None
    try:
        return function(*args, **kwargs)
    except Exception as exc:
        message = f"{label} failed: {exc}"
        logger.warning("%s", message, exc_info=True)
        result.warnings.append(message)
        return None


def _property_mini(prop: Property) -> dict:
    return {
        "id": prop.id,
        "code": prop.code,
        "title": prop.title,
        "transaction_type": prop.transaction_type,
        "property_type": prop.property_type,
        "locality": prop.locality,
        "price_inr": prop.price_inr,
        "area_sqft": prop.area_sqft,
        "bhk": prop.bhk,
        "status": prop.status,
    }


def _format_duplicates(duplicates: Any) -> list[dict]:
    """Normalise whatever dedupe returns into ``DuplicateCandidate``-like dicts."""
    out: list[dict] = []
    for item in duplicates or []:
        prop: Any = None
        score: Any = None
        reasons: list[str] = []
        if isinstance(item, tuple):
            prop = item[0] if item else None
            score = item[1] if len(item) > 1 else None
            reasons = [str(reason) for reason in (item[2] if len(item) > 2 else []) or []]
        elif isinstance(item, dict):
            prop = item.get("property")
            score = item.get("score")
            reasons = [str(reason) for reason in item.get("reasons") or []]
        else:
            prop = getattr(item, "property", None) or (
                item if isinstance(item, Property) else None
            )
            score = getattr(item, "score", None)
            reasons = [str(reason) for reason in getattr(item, "reasons", []) or []]
        if prop is None:
            continue
        try:
            duplicate_score = round(float(score), 3) if score is not None else 0.0
        except (TypeError, ValueError):
            duplicate_score = 0.0
        out.append(
            {
                "property": _property_mini(prop),
                "score": duplicate_score,
                "reasons": reasons[:8],
            }
        )
    return out


# ---------------------------------------------------------------------------
# Entity creation / updates
# ---------------------------------------------------------------------------


def _replied_property(db: Session, message: Message | None) -> Property | None:
    """The property a quoted/replied-to message was applied to, if any."""
    if message is None or not message.reply_to_message_id:
        return None
    extraction = db.execute(
        select(Extraction)
        .where(
            Extraction.message_id == message.reply_to_message_id,
            Extraction.applied_property_id.isnot(None),
        )
        .order_by(Extraction.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if extraction is None or extraction.applied_property_id is None:
        return None
    return db.get(Property, extraction.applied_property_id)


def _recent_requirement(
    db: Session, contact: Contact | None, intent: str
) -> Requirement | None:
    """A requirement from the same buyer in the last two weeks, if any."""
    if contact is None:
        return None
    return db.execute(
        select(Requirement)
        .where(
            Requirement.contact_id == contact.id,
            Requirement.intent == intent,
            Requirement.deleted_at.is_(None),
            Requirement.status.in_(_OPEN_REQUIREMENT_STATUSES),
            Requirement.created_at >= days_ago_utc(14),
        )
        .order_by(Requirement.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _apply_property(
    db: Session,
    outcome: ExtractionOutcome,
    contact: Contact | None,
    message: Message | None,
    call: Any | None,
    result: ApplyOutcome,
) -> Property | None:
    payload = outcome.payload
    if payload.property is None:
        result.warnings.append(
            "Extraction flagged a property offer but contained no property data."
        )
        return None
    catalog = normalizer.get_catalog()
    if catalog is None:
        result.warnings.append("Property catalogue unavailable; extraction saved for review.")
        return None
    text = source_text(message, call)
    data = normalizer.build_property_payload(db, payload.property, raw_text=text)
    existing = _replied_property(db, message)
    try:
        if existing is not None:
            prop = catalog.update_property(db, existing, data)
        else:
            prop = catalog.create_property(
                db,
                data,
                source_channel=_source_channel(db, message, call),
                source_contact_id=contact.id if contact else None,
                source_message_id=message.id if message else None,
                confidence=payload.confidence,
            )
    except Exception as exc:
        logger.warning("Could not save extracted property", exc_info=True)
        result.warnings.append(f"Could not save property: {exc}")
        return None
    _run_property_checks(db, prop, result)
    return prop


def _run_property_checks(db: Session, prop: Property, result: ApplyOutcome) -> None:
    duplicates = _guarded(
        result,
        "duplicate check",
        "app.services.dedupe",
        "find_property_duplicates",
        db,
        prop,
        threshold=_dedupe_threshold(db),
        limit=5,
    )
    if duplicates:
        result.duplicates = _format_duplicates(duplicates)

    findings = _guarded(
        result, "integrity check", "app.services.integrity", "check_property", db, prop
    )
    if findings:
        review_items = _guarded(
            result,
            "integrity findings",
            "app.services.integrity",
            "record_findings",
            db,
            "property",
            prop.id,
            findings,
        )
        result.review_item_ids.extend(_review_item_ids(review_items))

    _guarded(
        result, "property matching", "app.services.matching", "match_property", db, prop, limit=8
    )


def _apply_requirement(
    db: Session,
    outcome: ExtractionOutcome,
    contact: Contact | None,
    message: Message | None,
    call: Any | None,
    result: ApplyOutcome,
) -> Requirement | None:
    payload = outcome.payload
    if payload.requirement is None:
        result.warnings.append(
            "Extraction flagged a requirement but contained no requirement data."
        )
        return None
    catalog = normalizer.get_catalog()
    if catalog is None:
        result.warnings.append("Property catalogue unavailable; extraction saved for review.")
        return None
    text = source_text(message, call)
    data = normalizer.build_requirement_payload(db, payload.requirement, raw_text=text)
    if contact is not None:
        data["contact_id"] = contact.id
    intent = str(data.get("intent") or "buy")
    existing = _recent_requirement(db, contact, intent)
    try:
        if existing is not None:
            req = catalog.update_requirement(db, existing, data)
        else:
            req = catalog.create_requirement(
                db,
                data,
                source_channel=_source_channel(db, message, call),
                source_contact_id=contact.id if contact else None,
                source_message_id=message.id if message else None,
                confidence=payload.confidence,
            )
    except Exception as exc:
        logger.warning("Could not save extracted requirement", exc_info=True)
        result.warnings.append(f"Could not save requirement: {exc}")
        return None
    _run_requirement_checks(db, req, result)
    return req


def _run_requirement_checks(db: Session, req: Requirement, result: ApplyOutcome) -> None:
    findings = _guarded(
        result, "integrity check", "app.services.integrity", "check_requirement", db, req
    )
    if findings:
        review_items = _guarded(
            result,
            "integrity findings",
            "app.services.integrity",
            "record_findings",
            db,
            "requirement",
            req.id,
            findings,
        )
        result.review_item_ids.extend(_review_item_ids(review_items))
    _guarded(
        result,
        "requirement matching",
        "app.services.matching",
        "match_requirement",
        db,
        req,
        limit=8,
    )


def _review_item_ids(items: Any) -> list[int]:
    ids: list[int] = []
    for item in items or []:
        identifier = getattr(item, "id", None)
        if identifier is not None:
            ids.append(int(identifier))
    return ids


# ---------------------------------------------------------------------------
# Review queue
# ---------------------------------------------------------------------------


def _needs_review(payload: ExtractionPayload, threshold: float, saved: bool) -> bool:
    if payload.intent not in (INTENT_PROPERTY_OFFER, INTENT_REQUIREMENT):
        return False
    if not saved:
        return True
    if payload.confidence < threshold:
        return True
    return bool(payload.missing_fields)


def _create_extraction_review(
    db: Session,
    extraction: Extraction,
    payload: ExtractionPayload,
    *,
    entity_type: str | None,
    entity_id: int | None,
    threshold: float,
) -> ReviewItem:
    missing = ", ".join(payload.missing_fields) if payload.missing_fields else "none"
    summary = summarize(payload) or (payload.summary or "")
    title = f"Review extracted {payload.intent.replace('_', ' ')}: {summary or 'message'}"
    detail = (
        f"Confidence {payload.confidence:.2f} (threshold {threshold:.2f}). "
        f"Missing fields: {missing}."
    )
    severity = (
        Severities.HIGH
        if payload.confidence < threshold * 0.6
        else Severities.MEDIUM
    )
    item = ReviewItem(
        kind=ReviewKinds.EXTRACTION,
        severity=severity,
        status="open",
        title=title[:240],
        detail=detail[:2000],
        entity_type=entity_type,
        entity_id=entity_id,
        payload={
            "intent": payload.intent,
            "confidence": payload.confidence,
            "missing_fields": list(payload.missing_fields),
            "summary": payload.summary,
            "language": payload.language,
            "warnings": list(payload.warnings),
            "extracted": payload.model_dump(mode="json"),
        },
        source_extraction_id=extraction.id,
    )
    db.add(item)
    db.flush()
    return item


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def apply_extraction(
    db: Session,
    *,
    outcome: ExtractionOutcome,
    contact: Contact,
    message: Message | None = None,
    call: Any | None = None,
) -> ApplyOutcome:
    """Persist one extraction and run the data-quality pipeline around it."""
    result = ApplyOutcome()
    payload = outcome.payload
    text = clean_message_text(source_text(message, call))
    kind = _kind_for(payload)

    extraction = Extraction(
        message_id=message.id if message is not None else None,
        call_id=getattr(call, "id", None) if call is not None else None,
        contact_id=getattr(contact, "id", None) if contact is not None else None,
        kind=kind,
        provider=outcome.provider,
        model=outcome.model,
        prompt_version=prompts.PROMPT_VERSION,
        source_text=text[:8000] if text else None,
        raw_output=outcome.raw_output,
        parsed=payload.model_dump(mode="json"),
        confidence=payload.confidence,
        status=ExtractionStatus.APPLIED,
        error=outcome.error,
    )
    db.add(extraction)
    db.flush()
    if outcome.error:
        result.warnings.append(f"Extraction fallback: {outcome.error}")

    saved = False
    if payload.intent == INTENT_PROPERTY_OFFER:
        prop = _apply_property(db, outcome, contact, message, call, result)
        if prop is not None:
            result.property_id = prop.id
            extraction.applied_property_id = prop.id
            saved = True
    elif payload.intent == INTENT_REQUIREMENT:
        req = _apply_requirement(db, outcome, contact, message, call, result)
        if req is not None:
            result.requirement_id = req.id
            extraction.applied_requirement_id = req.id
            saved = True

    threshold = _confidence_threshold(db)
    if _needs_review(payload, threshold, saved):
        if result.property_id:
            entity_type: str | None = "property"
            entity_id: int | None = result.property_id
        elif result.requirement_id:
            entity_type = "requirement"
            entity_id = result.requirement_id
        else:
            entity_type = None
            entity_id = None
        review_item = _create_extraction_review(
            db,
            extraction,
            payload,
            entity_type=entity_type,
            entity_id=entity_id,
            threshold=threshold,
        )
        result.review_item_ids.append(review_item.id)
        extraction.status = ExtractionStatus.NEEDS_REVIEW

    if message is not None:
        message.intent = payload.intent[:40]
        if payload.language in ("en", "hi", "mr"):
            language = payload.language
        else:
            language = detect_language(text)
        message.language = language if language in ("en", "hi", "mr") else None

    db.flush()
    return result
