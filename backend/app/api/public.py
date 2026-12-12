"""Public website enquiry endpoint.

This is the only data-writing endpoint intentionally reachable from the
internet through the webhook tunnel (``/api/public/*``).  It is therefore kept
deliberately narrow and defensive:

* honeypot field for bots,
* per-IP rate limiting (in-memory, per process),
* strict payload size/length validation,
* no data is returned beyond a reference number,
* the enquiry is stored as a normal conversation/message and goes through the
  same extraction pipeline as WhatsApp (the owner sees it in the Inbox).

If ``website_form_enabled`` is false in Settings the endpoint returns 404.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.deps import client_ip, DbSession
from app.errors import AppError, NotFoundError, ValidationError
from app.models import Contact
from app.models.enums import Channels
from app.schemas.ingest import IngestTextPayload
from app.schemas.public import WebsiteEnquiry, WebsiteEnquiryResponse
from app.services import pipeline, settings_store

router = APIRouter(prefix="/public", tags=["Website form"])

# --- very small in-memory rate limiter (single-user local app) --------------
_RATE_LIMIT: dict[str, list[float]] = {}
_RATE_WINDOW_SECONDS = 10 * 60
_RATE_MAX_REQUESTS = 5


def reset_rate_limits() -> None:
    """Testing/ops helper: clear the in-memory counters."""
    _RATE_LIMIT.clear()


def _rate_limited(ip: str) -> bool:
    now = time.time()
    window_start = now - _RATE_WINDOW_SECONDS
    entries = [stamp for stamp in _RATE_LIMIT.get(ip, []) if stamp >= window_start]
    if len(entries) >= _RATE_MAX_REQUESTS:
        _RATE_LIMIT[ip] = entries
        return True
    entries.append(now)
    _RATE_LIMIT[ip] = entries
    return False


@router.post("/enquiry", response_model=WebsiteEnquiryResponse)
def website_enquiry(payload: WebsiteEnquiry, request: Request, db: DbSession) -> WebsiteEnquiryResponse:
    """Accept an enquiry from the business website and create a CRM lead."""
    if not settings_store.get_bool(db, "website_form_enabled", True):
        raise NotFoundError("The website enquiry form is disabled.")

    # Honeypot: pretend success so bots do not learn the field worked.
    if (payload.website or "").strip():
        return WebsiteEnquiryResponse(ok=True, reference=None)

    ip = client_ip(request) or "unknown"
    if _rate_limited(ip):
        raise AppError(
            "Too many enquiries from this address. Please try again later.",
            code="rate_limited",
            status_code=429,
        )

    phone = pipeline.normalize_phone(payload.phone)
    email = (payload.email or "").strip().lower() or None
    if email and "@" not in email:
        email = None
    if not phone and not email:
        raise ValidationError("Please provide a phone number or an email address.")

    parts = [payload.message.strip()]
    if payload.property_code:
        parts.append(f"Property of interest: {payload.property_code.strip()}")
    if payload.name:
        parts.append(f"Website enquiry from {payload.name.strip()}")
    if payload.source:
        parts.append(f"Source: {payload.source.strip()}")
    text = "\n".join(part for part in parts if part)

    response = pipeline.handle_inbound_text(
        db,
        IngestTextPayload(
            provider="website",
            from_number=phone or "",
            contact_name=(payload.name or "").strip() or None,
            text=text,
            channel=Channels.WEBSITE,
        ),
    )

    if response.contact_id:
        contact = db.get(Contact, response.contact_id)
        if contact is not None:
            if email and not contact.email:
                contact.email = email
            tags = list(contact.tags or [])
            for tag in ("website", "lead"):
                if tag not in tags:
                    tags.append(tag)
            contact.tags = tags
            db.flush()

    reference = f"WEB-{response.message_id:06d}" if response.message_id else None
    return WebsiteEnquiryResponse(ok=True, reference=reference)
