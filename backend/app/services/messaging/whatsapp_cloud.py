"""WhatsApp Cloud API (Meta Graph API) adapter.

Covers the four things the app needs from Meta:

* sending text and audio messages (``POST /{phone_number_id}/messages``),
* downloading inbound media (media id -> temporary URL -> bytes),
* marking inbound messages as read,
* parsing the webhook envelope into typed events (messages, statuses and the
  WhatsApp Business Calling ``calls`` field), plus ``X-Hub-Signature-256``
  validation with the Meta app secret.

Everything network-facing is defensive: failures are logged and returned as
``OutboundResult(ok=False, ...)`` / ``None`` so a broken external API can never
take down the inbox or a webhook handler.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import mimetypes
from pathlib import Path
from typing import Any, Mapping

import httpx
from sqlalchemy.orm import Session

from app.models.enums import MessageStatus
from app.services.messaging.base import (
    InboundAudioEvent,
    InboundCallEvent,
    InboundStatusEvent,
    InboundTextEvent,
    OutboundResult,
    WebhookParseResult,
    header_value,
    parse_timestamp,
)
from app.services.settings_store import get_secret, get_str

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com"
TIMEOUT = httpx.Timeout(20.0, connect=8.0)

#: Meta webhook message types we understand.  Anything else is ignored so a new
#: WhatsApp feature cannot break the inbox.
_SUPPORTED_TYPES = {
    "text",
    "image",
    "audio",
    "document",
    "location",
    "contacts",
    "button",
    "interactive",
    "sticker",
    "video",
}

_STATUS_MAP = {
    "sent": MessageStatus.SENT,
    "delivered": MessageStatus.DELIVERED,
    "read": MessageStatus.READ,
    "failed": MessageStatus.FAILED,
    "deleted": MessageStatus.FAILED,
}


def _digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


class WhatsappCloudProvider:
    """Meta WhatsApp Cloud API transport (``name == "meta"``)."""

    name = "meta"

    # ------------------------------------------------------------------ config
    def _config(self, db: Session) -> dict[str, str]:
        version = get_str(db, "meta_api_version", "v23.0").strip() or "v23.0"
        return {
            "token": get_secret(db, "meta_access_token"),
            "phone_number_id": get_str(db, "meta_phone_number_id").strip(),
            "base": f"{GRAPH_BASE}/{version}",
            "version": version,
        }

    def _headers(self, config: dict[str, str]) -> dict[str, str]:
        return {"Authorization": f"Bearer {config['token']}"}

    def configured(self, db: Session) -> bool:
        config = self._config(db)
        return bool(config["token"] and config["phone_number_id"])

    # ------------------------------------------------------------------ send
    def send_text(self, db: Session, to_number: str, text: str) -> OutboundResult:
        config = self._config(db)
        if not self.configured(db):
            return OutboundResult(
                ok=False,
                error=(
                    "WhatsApp Cloud API is not configured (meta_access_token / "
                    "meta_phone_number_id). Configure it in Settings or use the Test Console."
                ),
            )
        if not _digits(to_number):
            return OutboundResult(ok=False, error="Recipient phone number is missing")
        url = f"{config['base']}/{config['phone_number_id']}/messages"
        body = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": _digits(to_number),
            "type": "text",
            "text": {"preview_url": False, "body": text},
        }
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                response = client.post(url, json=body, headers=self._headers(config))
            if response.status_code >= 400:
                return OutboundResult(
                    ok=False,
                    error=f"Meta API {response.status_code}: {response.text[:300]}",
                )
            payload = response.json()
            messages = payload.get("messages") or []
            external_id = messages[0].get("id") if messages else None
            return OutboundResult(ok=True, external_id=external_id)
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("Meta send_text failed: %s", exc)
            return OutboundResult(ok=False, error=f"Could not reach the Meta API: {exc}")

    def send_audio(self, db: Session, to_number: str, path: Path) -> OutboundResult:
        """Upload the file as media, then send it as an audio message.

        Meta accepts OGG/OPUS, MP3, AAC, AMR, M4A and WAV for voice messages.
        If the upload endpoint rejects the file we surface the error instead of
        crashing the caller.
        """
        config = self._config(db)
        if not self.configured(db):
            return OutboundResult(
                ok=False, error="WhatsApp Cloud API is not configured (media upload unavailable)"
            )
        if not path.exists():
            return OutboundResult(ok=False, error=f"Audio file not found: {path}")
        mime = mimetypes.guess_type(path.name)[0] or "audio/ogg"
        upload_url = f"{config['base']}/{config['phone_number_id']}/media"
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                with path.open("rb") as handle:
                    upload = client.post(
                        upload_url,
                        headers=self._headers(config),
                        data={"messaging_product": "whatsapp", "type": mime},
                        files={"file": (path.name, handle, mime)},
                    )
                if upload.status_code >= 400:
                    return OutboundResult(
                        ok=False,
                        error=(
                            "Audio upload is not supported by this Meta app or the file was "
                            f"rejected: {upload.text[:300]}"
                        ),
                    )
                media_id = (upload.json() or {}).get("id")
                if not media_id:
                    return OutboundResult(ok=False, error="Media upload returned no media id")
                send_url = f"{config['base']}/{config['phone_number_id']}/messages"
                response = client.post(
                    send_url,
                    headers=self._headers(config),
                    json={
                        "messaging_product": "whatsapp",
                        "to": _digits(to_number),
                        "type": "audio",
                        "audio": {"id": media_id},
                    },
                )
            if response.status_code >= 400:
                return OutboundResult(
                    ok=False,
                    error=f"Meta API {response.status_code}: {response.text[:300]}",
                )
            messages = (response.json() or {}).get("messages") or []
            return OutboundResult(ok=True, external_id=messages[0].get("id") if messages else None)
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("Meta send_audio failed: %s", exc)
            return OutboundResult(ok=False, error=f"Could not send audio via Meta: {exc}")

    def mark_read(self, db: Session, external_message_id: str) -> OutboundResult:
        config = self._config(db)
        if not self.configured(db) or not external_message_id:
            return OutboundResult(ok=False, error="Meta API not configured or no message id")
        url = f"{config['base']}/{config['phone_number_id']}/messages"
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                response = client.post(
                    url,
                    headers=self._headers(config),
                    json={
                        "messaging_product": "whatsapp",
                        "status": "read",
                        "message_id": external_message_id,
                    },
                )
            if response.status_code >= 400:
                return OutboundResult(
                    ok=False, error=f"Meta read receipt failed: {response.text[:200]}"
                )
            return OutboundResult(ok=True, external_id=external_message_id)
        except Exception as exc:  # pragma: no cover - network path
            return OutboundResult(ok=False, error=f"Could not send read receipt: {exc}")

    # ------------------------------------------------------------------ media
    def download_media(self, db: Session, ref: str) -> bytes | None:
        """Fetch media bytes: GET ``/{media_id}`` for the URL, then GET that URL."""
        config = self._config(db)
        if not self.configured(db) or not ref:
            logger.info("Meta media download skipped (provider not configured)")
            return None
        try:
            with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
                metadata = client.get(
                    f"{config['base']}/{ref.strip()}", headers=self._headers(config)
                )
                metadata.raise_for_status()
                info = metadata.json() or {}
                media_url = info.get("url")
                if not media_url:
                    logger.warning("Meta media %s has no download url", ref)
                    return None
                # The download URL needs the same bearer token but no JSON versioning.
                response = client.get(media_url, headers=self._headers(config))
                response.raise_for_status()
                return response.content
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("Meta media download failed for %s: %s", ref, exc)
            return None

    # -------------------------------------------------------------- signature
    def verify_signature(
        self,
        headers: Mapping[str, str],
        raw_body: bytes,
        db: Session | None = None,
    ) -> bool:
        """Validate ``X-Hub-Signature-256`` (skipped when no app secret is set)."""
        secret = get_secret(db, "meta_app_secret") if db is not None else ""
        if not secret:
            return True
        supplied = header_value(headers, "x-hub-signature-256")
        if not supplied.lower().startswith("sha256="):
            return False
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(supplied[7:].strip().lower(), expected)

    # ---------------------------------------------------------------- parsing
    def parse_webhook(self, payload: dict[str, Any]) -> WebhookParseResult:
        """Turn a Meta webhook body into typed events, tolerating schema drift."""
        result = WebhookParseResult()
        if not isinstance(payload, dict):
            return result
        entries = payload.get("entry")
        if not isinstance(entries, list):
            entries = []
        if not entries and any(key in payload for key in ("messages", "statuses", "calls")):
            # Some test harnesses post the inner ``value`` object directly.
            entries = [{"changes": [{"field": "messages", "value": payload}]}]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for change in entry.get("changes") or []:
                if not isinstance(change, dict):
                    continue
                value = change.get("value")
                if not isinstance(value, dict):
                    continue
                field = str(change.get("field") or "messages").lower()
                if field == "calls":
                    result.calls.extend(self._parse_call_value(value))
                elif field == "messages":
                    result.messages.extend(self._parse_message_value(value, audio=result.audio))
                    result.statuses.extend(self._parse_status_value(value))
                else:
                    # Unknown field: still try message parsing for forward compatibility.
                    result.messages.extend(self._parse_message_value(value, audio=result.audio))
        return result

    def _parse_message_value(
        self, value: dict[str, Any], *, audio: list[InboundAudioEvent]
    ) -> list[InboundTextEvent]:
        contacts = value.get("contacts") or []
        names: dict[str, str] = {}
        for contact in contacts:
            if not isinstance(contact, dict):
                continue
            wa_id = _digits(contact.get("wa_id") or contact.get("user_id"))
            profile = contact.get("profile") or {}
            name = profile.get("name") if isinstance(profile, dict) else None
            if wa_id and name:
                names[wa_id] = str(name)
        events: list[InboundTextEvent] = []
        for message in value.get("messages") or []:
            if not isinstance(message, dict):
                continue
            kind = str(message.get("type") or "text").lower()
            if kind not in _SUPPORTED_TYPES:
                continue
            from_number = str(message.get("from") or "")
            if not from_number:
                continue
            timestamp = parse_timestamp(message.get("timestamp"))
            external_id = message.get("id")
            contact_name = names.get(_digits(from_number))
            if kind == "audio":
                audio_payload = message.get("audio") or {}
                ref = audio_payload.get("id") if isinstance(audio_payload, dict) else None
                if ref:
                    audio.append(
                        InboundAudioEvent(
                            provider=self.name,
                            external_message_id=external_id,
                            from_number=from_number,
                            contact_name=contact_name,
                            media_ref=str(ref),
                            media_mime=(
                                audio_payload.get("mime_type")
                                if isinstance(audio_payload, dict)
                                else None
                            ),
                            duration_sec=_float(
                                audio_payload.get("duration")
                                if isinstance(audio_payload, dict)
                                else None
                            ),
                            timestamp=timestamp,
                            raw=message,
                        )
                    )
                continue
            text, media_ref, media_mime, filename, location = self._extract_content(message, kind)
            events.append(
                InboundTextEvent(
                    provider=self.name,
                    external_message_id=external_id,
                    from_number=from_number,
                    contact_name=contact_name,
                    text=text,
                    timestamp=timestamp,
                    kind=kind,
                    media_ref=media_ref,
                    media_mime=media_mime,
                    media_original_name=filename,
                    location=location,
                    raw=message,
                )
            )
        return events

    @staticmethod
    def _extract_content(
        message: dict[str, Any], kind: str
    ) -> tuple[str, str | None, str | None, str | None, dict | None]:
        """Return (text, media_ref, mime, filename, location) for a message."""
        if kind == "text":
            body = message.get("text") or {}
            return (str(body.get("body") or "") if isinstance(body, dict) else ""), None, None, None, None
        if kind in ("image", "document", "video", "sticker"):
            body = message.get(kind) or {}
            if not isinstance(body, dict):
                body = {}
            return (
                str(body.get("caption") or ""),
                str(body.get("id")) if body.get("id") else None,
                body.get("mime_type"),
                body.get("filename"),
                None,
            )
        if kind == "location":
            body = message.get("location") or {}
            if not isinstance(body, dict):
                return "[location shared]", None, None, None, None
            location = {
                "latitude": body.get("latitude"),
                "longitude": body.get("longitude"),
                "name": body.get("name"),
                "address": body.get("address"),
                "url": body.get("url"),
            }
            label = body.get("name") or body.get("address") or "location shared"
            return f"[location: {label}]", None, None, None, location
        if kind == "contacts":
            body = message.get("contacts") or []
            if isinstance(body, list) and body and isinstance(body[0], dict):
                person = body[0].get("name") or {}
                full_name = person.get("formatted_name") if isinstance(person, dict) else None
                phones = body[0].get("phones") or []
                phone = None
                if isinstance(phones, list) and phones and isinstance(phones[0], dict):
                    phone = phones[0].get("phone")
                label = full_name or phone or "contact shared"
                return f"[contact shared: {label}]", None, None, None, None
            return "[contact shared]", None, None, None, None
        for key in ("button", "interactive"):
            body = message.get(key) or {}
            if isinstance(body, dict):
                text = body.get("text") or body.get("title")
                if isinstance(text, dict):
                    text = text.get("body") or text.get("title")
                if text:
                    return str(text), None, None, None, None
        return "", None, None, None, None

    def _parse_status_value(self, value: dict[str, Any]) -> list[InboundStatusEvent]:
        events: list[InboundStatusEvent] = []
        for status in value.get("statuses") or []:
            if not isinstance(status, dict):
                continue
            external_id = status.get("id")
            if not external_id:
                continue
            raw_status = str(status.get("status") or "").lower()
            mapped = _STATUS_MAP.get(raw_status, raw_status or MessageStatus.SENT)
            error_text = None
            errors = status.get("errors") or []
            if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                first = errors[0]
                error_text = str(first.get("title") or first.get("message") or first.get("code") or "")
            events.append(
                InboundStatusEvent(
                    provider=self.name,
                    external_message_id=str(external_id),
                    status=mapped,
                    timestamp=parse_timestamp(status.get("timestamp")),
                    recipient=str(status.get("recipient_id") or "") or None,
                    error=error_text[:400] if error_text else None,
                    raw=status,
                )
            )
        return events

    def _parse_call_value(self, value: dict[str, Any]) -> list[InboundCallEvent]:
        """Extract call events from a ``calls`` webhook change (tolerant)."""
        candidates: list[dict[str, Any]] = []
        calls = value.get("calls")
        if isinstance(calls, list):
            candidates = [call for call in calls if isinstance(call, dict)]
        elif isinstance(value.get("call"), dict):
            candidates = [value["call"]]
        elif value.get("event") or value.get("call_event") or value.get("call_id"):
            candidates = [value]
        events: list[InboundCallEvent] = []
        for call in candidates:
            event = self._parse_call(call)
            if event is not None:
                events.append(event)
        return events

    def _parse_call(self, call: dict[str, Any]) -> InboundCallEvent | None:
        nested = call.get("call") if isinstance(call.get("call"), dict) else {}
        source = {**nested, **call}
        call_id = (
            source.get("id")
            or source.get("call_id")
            or source.get("callId")
            or source.get("wa_call_id")
            or source.get("sid")
        )
        if not call_id:
            return None
        raw_event = str(
            source.get("event")
            or source.get("call_event")
            or source.get("type")
            or source.get("status")
            or "connect"
        ).lower()
        if raw_event in {"connect", "connected", "accepted", "answer", "answered", "in_progress"}:
            event = "connect"
        elif raw_event in {
            "terminate",
            "terminated",
            "end",
            "ended",
            "hangup",
            "hung_up",
            "completed",
            "missed",
            "rejected",
        }:
            event = "terminate"
        else:
            event = raw_event or "connect"
        from_number = self._call_number(source.get("from") or source.get("caller"))
        to_number = self._call_number(source.get("to") or source.get("callee") or source.get("recipient"))
        direction = str(source.get("direction") or "inbound")
        duration = _float(source.get("duration") or source.get("duration_sec"))
        return InboundCallEvent(
            provider=self.name,
            call_id=str(call_id),
            event=event,
            from_number=from_number,
            to_number=to_number,
            direction=direction,
            status=source.get("status"),
            duration_sec=int(duration) if duration is not None else None,
            timestamp=parse_timestamp(
                source.get("timestamp") or source.get("start_time") or source.get("started_at")
            ),
            raw=call,
        )

    @staticmethod
    def _call_number(value: Any) -> str | None:
        if isinstance(value, dict):
            value = value.get("phone_number") or value.get("number") or value.get("id")
        if value is None:
            return None
        text = str(value)
        return text or None


def _float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


__all__ = ["WhatsappCloudProvider"]
