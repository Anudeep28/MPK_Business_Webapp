"""Webhook endpoints for Meta (WhatsApp Cloud API) and Twilio.

Design rules:

* never 500 because of one malformed event - each event is processed in its own
  guard and reported in :class:`WebhookAck`;
* idempotent - every event is stored in ``webhook_events`` with a unique
  ``event_key`` before processing (duplicates are acknowledged but skipped), and
  the pipeline itself is idempotent on message/call external ids;
* signatures are verified when a secret is configured (Meta app secret,
  Twilio auth token) and skipped in local demo mode where there are none;
* no public URL is needed for the simulator, which never uses these routes.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.media import save_bytes
from app.deps import DbSession, is_loopback_request
from app.errors import ForbiddenError, UnauthorizedError, ValidationError
from app.models.call import Call
from app.models.conversation import Conversation, Message
from app.models.enums import (
    MESSAGE_KIND_VALUES,
    Channels,
    Directions,
    MessageKinds,
    MessageStatus,
)
from app.models.ops import WebhookEvent
from app.schemas.ingest import IngestTextPayload, WebhookAck
from app.services import media_library, pipeline
from app.services.messaging.base import (
    InboundAudioEvent,
    InboundCallEvent,
    InboundStatusEvent,
    InboundTextEvent,
    WebhookParseResult,
)
from app.services.messaging.twilio import (
    TwilioProvider,
    media_suffix,
    parse_inbound_whatsapp,
    parse_status_form,
    verify_twilio_signature,
)
from app.services.messaging.whatsapp_cloud import WhatsappCloudProvider
from app.services.settings_store import get_secret, get_str
from app.services.voice.recordings import save_recording
from app.services.voice.twiml import recording_action_url
from app.utils.text import truncate
from app.utils.time import utcnow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


# --------------------------------------------------------------------- helpers
async def _form_dict(request: Request) -> dict[str, str]:
    try:
        form = await request.form()
    except Exception as exc:  # pragma: no cover - malformed body
        raise ValidationError(f"Expected a form-encoded body: {exc}") from exc
    values: dict[str, str] = {}
    for key, value in form.multi_items():
        if isinstance(value, str):
            values[str(key)] = value
    return values


def _parse_json(raw: bytes) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationError("Webhook body must be valid JSON") from exc
    if not isinstance(payload, dict):
        raise ValidationError("Webhook body must be a JSON object")
    return payload


def _verify_twilio(db: Session, request: Request, form: dict[str, str]) -> None:
    signature = request.headers.get("x-twilio-signature") or ""
    if not verify_twilio_signature(db, str(request.url), form, signature):
        raise UnauthorizedError("Invalid X-Twilio-Signature")


def _store_event(
    db: Session, *, provider: str, event_key: str, kind: str, payload: Any
) -> WebhookEvent | None:
    """Persist an event for replay/debugging; ``None`` means it is a duplicate."""
    existing = db.execute(
        select(WebhookEvent.id).where(WebhookEvent.event_key == event_key)
    ).scalar_one_or_none()
    if existing is not None:
        return None
    event = WebhookEvent(
        provider=provider,
        event_key=event_key,
        kind=kind,
        payload=payload,
        status="received",
    )
    db.add(event)
    db.flush()
    return event


def _finish_event(db: Session, event: WebhookEvent, *, error: str | None = None) -> None:
    event.status = "error" if error else "processed"
    event.error = error[:2000] if error else None
    event.processed_at = utcnow()
    db.flush()


def _fail_event(db: Session, event_key: str, error: str) -> None:
    try:
        event = db.execute(
            select(WebhookEvent).where(WebhookEvent.event_key == event_key)
        ).scalar_one_or_none()
        if event is not None:
            _finish_event(db, event, error=error)
    except Exception:  # pragma: no cover - never fail the webhook for bookkeeping
        logger.warning("Could not mark webhook event %s as failed", event_key, exc_info=True)


def _require_public_webhook_credentials(db: Session, request: Request, provider: str) -> None:
    """Fail closed for public webhook traffic.

    Locally (or through a loopback proxy on a trusted machine) unsigned webhook
    calls are fine for testing.  Once a tunnel exposes the endpoint to the
    internet, the provider secret must be configured so every request is
    signature-verified — otherwise anyone could inject messages into the CRM.
    """
    if is_loopback_request(request):
        return
    secret_key = "meta_app_secret" if provider == "meta" else "twilio_auth_token"
    if not get_secret(db, secret_key):
        raise ForbiddenError(
            f"Public webhooks are disabled until {secret_key} is configured in "
            "Settings. This prevents unauthenticated senders from injecting messages."
        )


def _download_and_store(
    db: Session,
    provider: Any,
    ref: str,
    *,
    mime: str | None = None,
    default_suffix: str = ".ogg",
) -> tuple[str | None, str | None, str | None]:
    """Download provider media into ``data/media/inbound``; returns (path, mime, error)."""
    try:
        data = provider.download_media(db, ref)
    except Exception as exc:  # pragma: no cover - defensive
        return None, None, str(exc)
    if not data:
        return None, None, "Media could not be downloaded (provider not configured or URL expired)"
    suffix = media_suffix(mime, default=default_suffix)
    path, size = save_bytes(
        data, filename=f"webhook-{uuid.uuid4().hex[:12]}{suffix}", subdir="inbound"
    )
    return path, mime, None


def _post_media_to_message(
    db: Session,
    *,
    message: Message | None,
    event: InboundTextEvent,
    path: str | None,
    mime: str | None,
    error: str | None,
    provider_configured: bool,
) -> None:
    if message is None:
        return
    if event.kind in MESSAGE_KIND_VALUES:
        message.kind = event.kind
    if event.location:
        message.location = event.location
    if path:
        message.media_path = path
        message.media_mime = mime or event.media_mime
        message.media_original_name = event.media_original_name
        if not (message.body or "").strip():
            # WhatsApp image/document messages usually have no text; show a
            # useful preview in the conversation list instead of "[message]".
            conversation = db.get(Conversation, message.conversation_id)
            if conversation is not None:
                conversation.last_message_preview = (
                    "Photo" if event.kind == MessageKinds.IMAGE else "Document"
                    if event.kind == MessageKinds.DOCUMENT else "[attachment]"
                )
                if message.received_at is not None:
                    conversation.last_message_at = message.received_at
    elif error and provider_configured:
        message.error = truncate(error, 400)
    db.flush()


# --------------------------------------------------------------- Meta messages
def _handle_meta_text(
    db: Session, provider: WhatsappCloudProvider, event: InboundTextEvent
) -> bool:
    key = f"meta:message:{event.external_message_id}" if event.external_message_id else None
    stored = (
        _store_event(
            db,
            provider="meta",
            event_key=key,
            kind="message",
            payload=event.raw or {},
        )
        if key
        else None
    )
    if key and stored is None:
        return False
    response = pipeline.handle_inbound_text(db, event.to_payload())
    message = db.get(Message, response.message_id) if response.message_id else None
    if message is not None and (event.kind != MessageKinds.TEXT or event.media_ref):
        path = mime = error = None
        if event.media_ref:
            path, mime, error = _download_and_store(
                db,
                provider,
                event.media_ref,
                mime=event.media_mime,
                default_suffix=".jpg",
            )
        _post_media_to_message(
            db,
            message=message,
            event=event,
            path=path,
            mime=mime,
            error=error,
            provider_configured=provider.configured(db),
        )
        if message is not None:
            # Attach inbound photos/PDFs to a property when the conversation
            # just produced one (caption offers, or photos following details).
            try:
                media_library.auto_attach_inbound_media(db, message)
            except Exception:  # pragma: no cover - best-effort linking
                logger.warning("Auto-attaching inbound media failed", exc_info=True)
    if event.external_message_id and provider.configured(db):
        try:
            provider.mark_read(db, event.external_message_id)
        except Exception:  # pragma: no cover - read receipts are best effort
            logger.debug("Meta mark_read failed", exc_info=True)
    if stored is not None:
        _finish_event(db, stored)
    return True


def _handle_meta_audio(
    db: Session, provider: WhatsappCloudProvider, event: InboundAudioEvent
) -> bool:
    key = f"meta:message:{event.external_message_id}" if event.external_message_id else None
    stored = (
        _store_event(
            db,
            provider="meta",
            event_key=key,
            kind="audio",
            payload=event.raw or {},
        )
        if key
        else None
    )
    if key and stored is None:
        return False
    path, _mime, download_error = _download_and_store(
        db, provider, event.media_ref, mime=event.media_mime, default_suffix=".ogg"
    )
    if path:
        pipeline.handle_inbound_audio(db, event.to_payload(path))
    else:
        # Keep the message even when the provider cannot serve the audio.
        fallback = IngestTextPayload(
            provider=event.provider,
            external_message_id=event.external_message_id,
            from_number=event.from_number,
            contact_name=event.contact_name,
            text=event.text or "",
            timestamp=event.timestamp,
            channel=event.channel,
        )
        response = pipeline.handle_inbound_text(db, fallback)
        message = db.get(Message, response.message_id) if response.message_id else None
        if message is not None:
            message.kind = MessageKinds.AUDIO
            message.media_mime = event.media_mime
            if download_error:
                message.error = truncate(download_error, 400)
            db.flush()
    if event.external_message_id and provider.configured(db):
        try:
            provider.mark_read(db, event.external_message_id)
        except Exception:  # pragma: no cover
            logger.debug("Meta mark_read failed", exc_info=True)
    if stored is not None:
        _finish_event(db, stored)
    return True


def _handle_meta_status(db: Session, provider: WhatsappCloudProvider, event: InboundStatusEvent) -> bool:
    timestamp = int(event.timestamp.timestamp()) if event.timestamp else 0
    key = f"meta:status:{event.external_message_id}:{event.status}:{timestamp}"
    stored = _store_event(db, provider="meta", event_key=key, kind="status", payload=event.raw or {})
    if stored is None:
        return False
    message = db.execute(
        select(Message).where(Message.external_id == event.external_message_id)
    ).scalar_one_or_none()
    if message is not None:
        message.status = event.status
        if event.error:
            message.error = truncate(event.error, 400)
        db.flush()
    _finish_event(db, stored)
    return True


def _handle_meta_call(db: Session, provider: WhatsappCloudProvider, event: InboundCallEvent) -> bool:
    timestamp = int(event.timestamp.timestamp()) if event.timestamp else 0
    key = f"meta:call:{event.call_id}:{event.event}:{timestamp}"
    stored = _store_event(db, provider="meta", event_key=key, kind="call", payload=event.raw or {})
    if stored is None:
        return False
    phone = pipeline.normalize_phone(event.from_number)
    contact, _created = pipeline.ensure_contact(
        db, phone=phone, channel=Channels.WHATSAPP_CALL
    )
    conversation = pipeline.ensure_conversation(
        db, contact, Channels.WHATSAPP_CALL, phone=phone
    )
    call = db.execute(
        select(Call).where(Call.provider_call_id == event.call_id)
    ).scalar_one_or_none()
    if call is None:
        call = Call(
            contact_id=contact.id,
            conversation_id=conversation.id,
            provider="meta",
            provider_call_id=event.call_id,
            direction=event.direction or Directions.INBOUND,
            status="in_progress" if event.event == "connect" else "completed",
            outcome=None if event.event == "connect" else "connected",
            from_number=phone or event.from_number,
            to_number=event.to_number,
            started_at=event.timestamp or utcnow(),
            duration_sec=event.duration_sec,
            raw=event.raw,
        )
        db.add(call)
    elif event.event == "terminate":
        call.status = "completed"
        call.ended_at = event.timestamp or utcnow()
        if event.duration_sec is not None:
            call.duration_sec = event.duration_sec
        if not call.outcome:
            call.outcome = "connected"
    elif event.event == "connect":
        call.status = "in_progress"
        call.answered_at = event.timestamp or utcnow()
    db.flush()
    _finish_event(db, stored)
    return True


def _process_meta_events(
    db: Session, provider: WhatsappCloudProvider, parsed: WebhookParseResult
) -> WebhookAck:
    ack = WebhookAck(ok=True, received=parsed.event_count, processed=0)
    handlers: list[tuple[str, Any]] = (
        [("message", event) for event in parsed.messages]
        + [("message", event) for event in parsed.audio]
        + [("status", event) for event in parsed.statuses]
        + [("call", event) for event in parsed.calls]
    )
    for kind, event in handlers:
        event_key = _event_key("meta", kind, event)
        try:
            if kind == "message" and isinstance(event, InboundAudioEvent):
                processed = _handle_meta_audio(db, provider, event)
            elif kind == "message":
                processed = _handle_meta_text(db, provider, event)
            elif kind == "status":
                processed = _handle_meta_status(db, provider, event)
            else:
                processed = _handle_meta_call(db, provider, event)
            if processed:
                ack.processed += 1
        except Exception as exc:  # pragma: no cover - defensive, exercised by tests
            logger.exception("WhatsApp webhook event failed")
            ack.errors.append(f"{kind}: {exc}")
            if event_key:
                _fail_event(db, event_key, str(exc))
    return ack


def _event_key(provider: str, kind: str, event: Any) -> str:
    timestamp = getattr(event, "timestamp", None)
    stamp = int(timestamp.timestamp()) if timestamp else 0
    if kind == "message":
        return f"{provider}:message:{getattr(event, 'external_message_id', '') or ''}"
    if kind == "status":
        return (
            f"{provider}:status:{getattr(event, 'external_message_id', '')}:"
            f"{getattr(event, 'status', '')}:{stamp}"
        )
    return f"{provider}:call:{getattr(event, 'call_id', '')}:{getattr(event, 'event', '')}:{stamp}"


# ------------------------------------------------------------- Meta endpoints
@router.get("/whatsapp")
def whatsapp_verify(
    request: Request,
    db: DbSession,
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(None, alias="hub.challenge"),
) -> PlainTextResponse:
    """Meta webhook verification handshake (returns the challenge as plain text)."""
    # Meta's console (and monitoring tools) may probe the callback URL without
    # handshake parameters first; answer that gracefully instead of returning an
    # error, which can make "Verify and save" fail.  A real handshake always has
    # hub.mode=subscribe.
    if not hub_mode:
        return PlainTextResponse("MPK Property Desk webhook endpoint ready")
    if hub_mode != "subscribe":
        raise ForbiddenError("Unsupported WhatsApp verification mode")
    expected = get_str(db, "meta_verify_token").strip()
    if not is_loopback_request(request) and not expected:
        raise ForbiddenError(
            "Configure the Meta verify token in Settings before exposing the webhook publicly."
        )
    if expected and hub_verify_token != expected:
        raise ForbiddenError("Invalid WhatsApp verify token")
    return PlainTextResponse(hub_challenge or "")


@router.post("/whatsapp", response_model=WebhookAck)
async def whatsapp_webhook(request: Request, db: DbSession) -> WebhookAck:
    """Receive Meta message/status/calling events."""
    raw = await request.body()
    payload = _parse_json(raw)
    provider = WhatsappCloudProvider()
    _require_public_webhook_credentials(db, request, "meta")
    if not provider.verify_signature(request.headers, raw, db=db):
        raise UnauthorizedError("Invalid X-Hub-Signature-256 signature")
    parsed = provider.parse_webhook(payload)
    return _process_meta_events(db, provider, parsed)


@router.post("/whatsapp/calls", response_model=WebhookAck)
async def whatsapp_calls_webhook(request: Request, db: DbSession) -> WebhookAck:
    """Receive WhatsApp Business Calling events (``field == "calls"``)."""
    raw = await request.body()
    payload = _parse_json(raw)
    provider = WhatsappCloudProvider()
    _require_public_webhook_credentials(db, request, "meta")
    if not provider.verify_signature(request.headers, raw, db=db):
        raise UnauthorizedError("Invalid X-Hub-Signature-256 signature")
    parsed = provider.parse_webhook(payload)
    if not parsed.calls:
        synthetic = {"entry": [{"changes": [{"field": "calls", "value": payload}]}]}
        parsed = provider.parse_webhook(synthetic)
    ack = WebhookAck(ok=True, received=len(parsed.calls), processed=0)
    for event in parsed.calls:
        event_key = _event_key("meta", "call", event)
        try:
            if _handle_meta_call(db, provider, event):
                ack.processed += 1
        except Exception as exc:  # pragma: no cover
            logger.exception("WhatsApp calls webhook event failed")
            ack.errors.append(f"call: {exc}")
            _fail_event(db, event_key, str(exc))
    return ack


# ----------------------------------------------------------- Twilio endpoints
@router.post("/twilio/voice")
async def twilio_voice(request: Request, db: DbSession) -> Response:
    """Answer an inbound call with greeting + voicemail recording TwiML."""
    form = await _form_dict(request)
    _require_public_webhook_credentials(db, request, "twilio")
    _verify_twilio(db, request, form)
    call_sid = (form.get("CallSid") or "").strip()
    from_raw = (form.get("From") or "").strip()
    phone = pipeline.normalize_phone(from_raw)
    language = request.query_params.get("lang") or get_str(db, "default_language", "en")
    contact, _created = pipeline.ensure_contact(
        db, phone=phone, name=form.get("CallerName"), channel=Channels.VOICE
    )
    conversation = pipeline.ensure_conversation(db, contact, Channels.VOICE, phone=phone)
    call = (
        db.execute(select(Call).where(Call.provider_call_id == call_sid)).scalar_one_or_none()
        if call_sid
        else None
    )
    if call is None:
        call = Call(
            contact_id=contact.id,
            conversation_id=conversation.id,
            provider="twilio",
            provider_call_id=call_sid or f"twilio-voice-{uuid.uuid4().hex[:12]}",
            direction=form.get("Direction") or Directions.INBOUND,
            status=(
                "in_progress"
                if (form.get("CallStatus") or "").lower() in {"in-progress", "answered"}
                else "ringing"
            ),
            from_number=phone or from_raw or None,
            to_number=form.get("To"),
            started_at=utcnow(),
            raw=form,
        )
        db.add(call)
        db.flush()
    else:
        call.status = "in_progress"
        call.contact_id = contact.id
        call.conversation_id = conversation.id
        if not call.raw:
            call.raw = form
        db.flush()
    twiml = TwilioProvider().build_twiml(
        db, language=language, action_url=recording_action_url(db)
    )
    return Response(content=twiml, media_type="application/xml")


@router.post("/twilio/voice/recording")
async def twilio_recording(request: Request, db: DbSession):
    """Twilio recording callback: download the audio, save it, transcribe and extract."""
    from app.schemas.common import OkResponse

    form = await _form_dict(request)
    _require_public_webhook_credentials(db, request, "twilio")
    _verify_twilio(db, request, form)
    recording_sid = (form.get("RecordingSid") or "").strip()
    call_sid = (form.get("CallSid") or "").strip()
    event_key = f"twilio:recording:{recording_sid or call_sid or uuid.uuid4().hex}"
    stored = _store_event(
        db, provider="twilio", event_key=event_key, kind="recording", payload=form
    )
    if stored is None:
        return OkResponse(ok=True, message="Duplicate recording callback ignored")
    if (form.get("RecordingStatus") or "").lower() == "failed":
        _finish_event(db, stored, error="Twilio reported a failed recording")
        return OkResponse(ok=False, message="Twilio reported a failed recording")
    call = (
        db.execute(select(Call).where(Call.provider_call_id == call_sid)).scalar_one_or_none()
        if call_sid
        else None
    )
    if call is None:
        from_raw = (form.get("From") or "").strip()
        phone = pipeline.normalize_phone(from_raw)
        contact, _created = pipeline.ensure_contact(
            db, phone=phone, name=form.get("CallerName"), channel=Channels.VOICE
        )
        conversation = pipeline.ensure_conversation(
            db, contact, Channels.VOICE, phone=phone
        )
        call = Call(
            contact_id=contact.id,
            conversation_id=conversation.id,
            provider="twilio",
            provider_call_id=call_sid or f"twilio-rec-{uuid.uuid4().hex[:12]}",
            direction=Directions.INBOUND,
            status="completed",
            from_number=phone or from_raw or None,
            to_number=form.get("To"),
            started_at=utcnow(),
            raw=form,
        )
        db.add(call)
        db.flush()
    duration = form.get("RecordingDuration") or form.get("CallDuration")
    if duration:
        try:
            seconds = int(float(duration))
            call.duration_sec = seconds
            if call.started_at is not None and call.ended_at is None:
                call.ended_at = call.started_at + timedelta(seconds=seconds)
        except (TypeError, ValueError):
            pass
    recording_url = (form.get("RecordingUrl") or "").strip()
    if not recording_url:
        _finish_event(db, stored, error="RecordingUrl missing")
        return OkResponse(ok=False, message="RecordingUrl is missing from the callback")
    provider = TwilioProvider()
    data = provider.download_media(db, recording_url)
    if not data:
        message = (
            "Recording callback received but the audio could not be downloaded. "
            "Check the Twilio credentials in Settings."
        )
        _finish_event(db, stored, error=message)
        return OkResponse(ok=False, message=message)
    recording_format = (form.get("RecordingFormat") or "wav").lstrip(".") or "wav"
    filename = f"call-{call.id or 'new'}-{recording_sid or uuid.uuid4().hex[:8]}.{recording_format}"
    save_recording(db, call, data, filename=filename)
    try:
        response = pipeline.handle_call_recording(db, call, call.recording_path or "")
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Recording pipeline failed")
        _finish_event(db, stored, error=str(exc))
        return OkResponse(ok=False, message=f"Recording saved but processing failed: {exc}")
    _finish_event(db, stored)
    warnings = len(response.warnings)
    return OkResponse(
        ok=True,
        message=(
            f"Recording processed for call {call.id}"
            + (f" with {warnings} warning(s)" if warnings else "")
        ),
    )


@router.post("/twilio/status", response_model=WebhookAck)
async def twilio_status(request: Request, db: DbSession) -> WebhookAck:
    """Twilio outbound-message delivery status callback."""
    form = await _form_dict(request)
    _require_public_webhook_credentials(db, request, "twilio")
    _verify_twilio(db, request, form)
    event = parse_status_form(form)
    if event is None:
        return WebhookAck(ok=False, errors=["Missing MessageSid"])
    event_key = f"twilio:message_status:{event.external_message_id}:{event.status}"
    stored = _store_event(
        db, provider="twilio", event_key=event_key, kind="status", payload=form
    )
    if stored is None:
        return WebhookAck(ok=True, received=1, processed=0)
    message = db.execute(
        select(Message).where(Message.external_id == event.external_message_id)
    ).scalar_one_or_none()
    if message is not None:
        message.status = event.status if event.status in {
            MessageStatus.QUEUED,
            MessageStatus.SENT,
            MessageStatus.DELIVERED,
            MessageStatus.READ,
            MessageStatus.FAILED,
        } else MessageStatus.SENT
        if event.error:
            message.error = truncate(event.error, 400)
        db.flush()
    _finish_event(db, stored)
    return WebhookAck(ok=True, received=1, processed=1)


@router.post("/twilio/whatsapp", response_model=WebhookAck)
async def twilio_whatsapp(request: Request, db: DbSession) -> WebhookAck:
    """Inbound Twilio WhatsApp message (form-encoded)."""
    form = await _form_dict(request)
    _require_public_webhook_credentials(db, request, "twilio")
    _verify_twilio(db, request, form)
    event = parse_inbound_whatsapp(form)
    if event is None:
        return WebhookAck(ok=False, errors=["Unsupported Twilio WhatsApp payload"])
    event_key = f"twilio:message:{event.external_message_id or uuid.uuid4().hex}"
    stored = _store_event(
        db, provider="twilio", event_key=event_key, kind="message", payload=form
    )
    if stored is None:
        return WebhookAck(ok=True, received=1, processed=0)
    provider = TwilioProvider()
    try:
        if isinstance(event, InboundAudioEvent):
            path, mime, error = _download_and_store(
                db, provider, event.media_ref, mime=event.media_mime, default_suffix=".ogg"
            )
            if path:
                pipeline.handle_inbound_audio(db, event.to_payload(path))
            else:
                response = pipeline.handle_inbound_text(
                    db,
                    IngestTextPayload(
                        provider=event.provider,
                        external_message_id=event.external_message_id,
                        from_number=event.from_number,
                        contact_name=event.contact_name,
                        text=event.text or "",
                        timestamp=event.timestamp,
                        channel=event.channel,
                    ),
                )
                message = db.get(Message, response.message_id) if response.message_id else None
                if message is not None:
                    message.kind = MessageKinds.AUDIO
                    if error:
                        message.error = truncate(error, 400)
                    db.flush()
        else:
            response = pipeline.handle_inbound_text(db, event.to_payload())
            if event.kind != MessageKinds.TEXT or event.media_ref:
                message = db.get(Message, response.message_id) if response.message_id else None
                path = mime = error = None
                if event.media_ref:
                    path, mime, error = _download_and_store(
                        db, provider, event.media_ref, mime=event.media_mime, default_suffix=".jpg"
                    )
                _post_media_to_message(
                    db,
                    message=message,
                    event=event,
                    path=path,
                    mime=mime,
                    error=error,
                    provider_configured=provider.configured(db),
                )
                if message is not None:
                    try:
                        media_library.auto_attach_inbound_media(db, message)
                    except Exception:  # pragma: no cover - best-effort linking
                        logger.warning("Auto-attaching inbound media failed", exc_info=True)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Twilio WhatsApp webhook failed")
        _finish_event(db, stored, error=str(exc))
        return WebhookAck(ok=False, received=1, processed=0, errors=[str(exc)])
    _finish_event(db, stored)
    return WebhookAck(ok=True, received=1, processed=1)
