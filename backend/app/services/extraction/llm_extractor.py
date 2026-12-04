"""LLM-backed extraction with strict validation and heuristic fallback.

The contract with the pipeline is simple: :func:`extract_message` never raises
and always returns an :class:`ExtractionOutcome`.  If the configured LLM is
missing, slow, returns invalid JSON or fails schema validation, the
deterministic heuristic extractor takes over and the error is recorded.

Persisting the outcome is the caller's job (``apply_extraction``).
"""

from __future__ import annotations

import json
import logging

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.schemas.extraction import ExtractionPayload
from app.services.ai.base import strip_code_fences
from app.services.ai.registry import get_llm
from app.services.extraction import prompts
from app.services.extraction.heuristic import (
    INTENT_GENERAL,
    INTENT_REQUIREMENT,
    heuristic_extract,
    missing_fields_for,
    normalize_intent,
)
from app.services.nlp import clean_message_text, detect_language

logger = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 8000
MAX_TOKENS = 1400


class ExtractionOutcome(BaseModel):
    """Result of extracting one message, with provenance for the audit row."""

    payload: ExtractionPayload
    provider: str
    model: str | None = None
    raw_output: str | None = None
    error: str | None = None


class LLMValidationFailure(Exception):
    """Both model attempts failed validation; keeps the raw output for audit."""

    def __init__(
        self,
        message: str,
        *,
        raw_output: str | None = None,
        model: str | None = None,
    ) -> None:
        super().__init__(message)
        self.raw_output = raw_output
        self.model = model


def _parse_json_object(raw: str | None) -> dict:
    """Tolerant JSON extraction: strip fences, then take the outer {...}."""
    text = strip_code_fences(raw or "")
    if not text:
        raise ValueError("The model returned an empty response")
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The model response did not contain a JSON object")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("The model response JSON must be an object")
    return data


def validate_output(raw: str | None) -> ExtractionPayload:
    """Parse + validate one raw model response into ``ExtractionPayload``."""
    payload = ExtractionPayload.model_validate(_parse_json_object(raw))
    payload.intent = normalize_intent(payload.intent)
    payload.confidence = round(min(1.0, max(0.0, float(payload.confidence or 0.0))), 2)
    return payload


def _postprocess(
    payload: ExtractionPayload,
    cleaned: str,
    detected: str,
    contact_name: str | None,
) -> ExtractionPayload:
    """Fill safe defaults and compute missing fields after validation."""
    if payload.language not in ("en", "hi", "mr"):
        payload.language = detected if detected in ("en", "hi", "mr") else None
    if not payload.contact_name:
        payload.contact_name = contact_name
    if not payload.summary:
        payload.summary = cleaned[:200]
    if payload.intent == "property_offer" and payload.property is None:
        if payload.requirement is None:
            payload.warnings.append("Model returned no property object for a property offer.")
        payload.missing_fields = ["property"]
    if payload.intent == INTENT_REQUIREMENT and payload.requirement is None:
        if payload.property is None:
            payload.warnings.append("Model returned no requirement object for a requirement.")
        payload.missing_fields = ["requirement"]
    payload.missing_fields = missing_fields_for(payload)
    return payload


def _call_llm(
    llm: object,
    cleaned: str,
    contact_name: str | None,
    language: str | None,
) -> tuple[ExtractionPayload, str, str | None]:
    """One LLM extraction attempt with a single schema-repair retry.

    Returns ``(payload, raw_output, model)`` and raises the last exception when
    both attempts fail.
    """
    system, user = prompts.build_messages(
        cleaned, contact_name=contact_name, language=language
    )
    raw_output = ""
    model: str | None = getattr(llm, "model", None)
    last_error: Exception | None = None
    for attempt in (1, 2):
        result = llm.complete(  # type: ignore[attr-defined]
            system=system,
            user=user,
            temperature=0.1,
            max_tokens=MAX_TOKENS,
            json_mode=True,
        )
        raw_output = getattr(result, "text", "") or ""
        model = getattr(result, "model", model)
        try:
            payload = validate_output(raw_output)
            return payload, raw_output, model
        except (ValueError, ValidationError) as exc:
            last_error = exc
            if attempt == 1:
                logger.info("LLM extraction output invalid; retrying with repair prompt")
                user = prompts.repair_prompt(user, f"{type(exc).__name__}: {exc}")
                continue
    raise LLMValidationFailure(
        str(last_error or "LLM extraction produced invalid output"),
        raw_output=raw_output,
        model=model,
    ) from last_error


def extract_message(
    db: Session,
    *,
    text: str | None,
    contact_name: str | None = None,
    language: str | None = None,
) -> ExtractionOutcome:
    """Extract one message; never raises.  Uses the LLM when configured."""
    cleaned = clean_message_text(text)
    detected = language if language in ("en", "hi", "mr") else detect_language(cleaned)

    if not cleaned:
        payload = heuristic_extract(cleaned, contact_name=contact_name, language=detected)
        payload.intent = INTENT_GENERAL
        return ExtractionOutcome(payload=payload, provider="heuristic")

    llm = None
    try:
        llm = get_llm(db, purpose="extraction")
    except Exception:  # pragma: no cover - registry is defensive already
        logger.warning(
            "Could not resolve an LLM provider; using heuristic extraction", exc_info=True
        )

    if llm is not None:
        raw_output: str | None = None
        try:
            payload, raw_output, model = _call_llm(
                llm, cleaned, contact_name, detected
            )
            payload = _postprocess(payload, cleaned, detected, contact_name)
            return ExtractionOutcome(
                payload=payload,
                provider=getattr(llm, "name", "llm"),
                model=model,
                raw_output=raw_output,
            )
        except Exception as exc:
            message = f"LLM extraction failed: {type(exc).__name__}: {exc}"
            logger.warning(
                "%s - falling back to the heuristic extractor for this message", message
            )
            fallback = _safe_heuristic(cleaned, contact_name, detected)
            return ExtractionOutcome(
                payload=fallback,
                provider="heuristic",
                model=getattr(exc, "model", None) or getattr(llm, "model", None),
                raw_output=getattr(exc, "raw_output", None) or raw_output or None,
                error=message[:400],
            )

    payload = _safe_heuristic(cleaned, contact_name, detected)
    return ExtractionOutcome(payload=payload, provider="heuristic")


def _safe_heuristic(
    cleaned: str, contact_name: str | None, detected: str
) -> ExtractionPayload:
    """Heuristic extraction that cannot take the pipeline down."""
    try:
        payload = heuristic_extract(cleaned, contact_name=contact_name, language=detected)
        if payload.language not in ("en", "hi", "mr"):
            payload.language = detected if detected in ("en", "hi", "mr") else None
        return payload
    except Exception:  # pragma: no cover - deterministic extractor should not fail
        logger.exception("Heuristic extraction failed")
        return ExtractionPayload(
            intent=INTENT_GENERAL,
            language=detected if detected in ("en", "hi", "mr") else None,
            confidence=0.0,
            contact_name=contact_name,
            summary=(cleaned or "")[:200],
            warnings=["Heuristic extraction failed; message kept for manual review."],
        )
