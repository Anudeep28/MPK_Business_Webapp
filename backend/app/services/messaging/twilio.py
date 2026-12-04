"""Twilio adapter: WhatsApp messages, media download, voice calls and TwiML.

Twilio's WhatsApp API is form-encoded with HTTP Basic auth.  Inbound WhatsApp
messages arrive as a form post (``From=whatsapp:+91...``) while voice calls are
answered with TwiML.  Signatures use HMAC-SHA1 over the sorted form parameters
plus the public request URL, keyed with the auth token.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import mimetypes
import time
from pathlib import Path
from typing import Any, Mapping

import httpx
from sqlalchemy.orm import Session

from app.models.enums import Channels, MessageKinds
from app.services.messaging.base import (
    InboundAudioEvent,
    InboundStatusEvent,
    InboundTextEvent,
    OutboundResult,
    parse_timestamp,
)
from app.services.settings_store import get_secret, get_str

logger = logging.getLogger(__name__)

API_BASE = "https://api.twilio.com/2010-04-01"
TIMEOUT = httpx.Timeout(20.0, connect=8.0)


def _digits(value: str | None) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _whatsapp_address(value: str) -> str:
    """Normalise a phone number to ``whatsapp:+E164`` for the Twilio API."""
    text = (value or "").strip()
    if text.lower().startswith("whatsapp:"):
        return "whatsapp:" + ("+" + _digits(text) if _digits(text) else "")
    digits = _digits(text)
    return f"whatsapp:+{digits}" if digits else "whatsapp:"


def compute_twilio_signature(auth_token: str, url: str, params: Mapping[str, Any]) -> str:
    """Twilio request signature: HMAC-SHA1(url + sorted key/value pairs)."""
    payload = url
    for key in sorted(params):
        value = params[key]
        payload += str(key) + ("" if value is None else str(value))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(digest).decode("ascii")


def verify_twilio_signature(
    db: Session, url: str, params: Mapping[str, Any], signature: str | None
) -> bool:
    """Validate ``X-Twilio-Signature``; skipped when no auth token is configured."""
    token = get_secret(db, "twilio_auth_token")
    if not token:
        return True
    if not signature:
        return False
    expected = compute_twilio_signature(token, url, params)
    return hmac.compare_digest(expected, signature)


def parse_inbound_whatsapp(form: Mapping[str, Any]) -> InboundTextEvent | InboundAudioEvent | None:
    """Parse a Twilio inbound WhatsApp form post into a typed event."""
    from_raw = str(form.get("From") or form.get("WaId") or "")
    from_number = from_raw.split(":", 1)[1] if ":" in from_raw else from_raw
    if not from_number:
        return None
    message_sid = form.get("MessageSid") or form.get("SmsMessageSid") or form.get("Sid")
    body = str(form.get("Body") or "")
    profile = form.get("ProfileName")
    contact_name = str(profile) if profile else None
    timestamp = parse_timestamp(form.get("Timestamp") or time.time())
    try:
        num_media = int(str(form.get("NumMedia") or 0))
    except (TypeError, ValueError):
        num_media = 0
    media_ref = str(form.get("MediaUrl0")) if form.get("MediaUrl0") else None
    media_mime = str(form.get("MediaContentType0")) if form.get("MediaContentType0") else None
    if num_media and media_mime and media_mime.startswith("audio"):
        if not media_ref:
            return None
        return InboundAudioEvent(
            provider="twilio",
            external_message_id=str(message_sid) if message_sid else None,
            from_number=from_number,
            contact_name=contact_name,
            media_ref=media_ref,
            media_mime=media_mime,
            timestamp=timestamp,
            channel=Channels.WHATSAPP,
            text=body,
        )
    kind = MessageKinds.TEXT
    if media_mime:
        if media_mime.startswith("image"):
            kind = MessageKinds.IMAGE
        elif media_mime.startswith("audio"):
            kind = MessageKinds.AUDIO
        elif media_mime.startswith("video"):
            kind = MessageKinds.IMAGE
        elif media_ref:
            kind = MessageKinds.DOCUMENT
    return InboundTextEvent(
        provider="twilio",
        external_message_id=str(message_sid) if message_sid else None,
        from_number=from_number,
        contact_name=contact_name,
        text=body,
        timestamp=timestamp,
        channel=Channels.WHATSAPP,
        kind=kind,
        media_ref=media_ref,
        media_mime=media_mime,
        media_original_name=str(form.get("MediaFilename0")) if form.get("MediaFilename0") else None,
    )


def parse_status_form(form: Mapping[str, Any]) -> InboundStatusEvent | None:
    """Parse a Twilio message status callback."""
    message_sid = form.get("MessageSid") or form.get("SmsSid")
    if not message_sid:
        return None
    raw_status = str(form.get("MessageStatus") or form.get("SmsStatus") or "sent").lower()
    mapped = {
        "queued": "queued",
        "sending": "queued",
        "sent": "sent",
        "delivered": "delivered",
        "read": "read",
        "failed": "failed",
        "undelivered": "failed",
    }.get(raw_status, raw_status)
    error_text = None
    if form.get("ErrorCode"):
        error_text = f"{form.get('ErrorCode')}: {form.get('ErrorMessage') or ''}".strip()
    return InboundStatusEvent(
        provider="twilio",
        external_message_id=str(message_sid),
        status=mapped,
        timestamp=parse_timestamp(form.get("Timestamp") or time.time()),
        recipient=str(form.get("To")) if form.get("To") else None,
        error=error_text[:400] if error_text else None,
    )


class TwilioProvider:
    """Twilio transport for WhatsApp messages and voice calls."""

    name = "twilio"

    # ------------------------------------------------------------------ config
    def _auth(self, db: Session) -> tuple[str, str] | None:
        sid = get_str(db, "twilio_account_sid").strip()
        token = get_secret(db, "twilio_auth_token")
        if sid and token:
            return sid, token
        return None

    def configured(self, db: Session) -> bool:
        """True when WhatsApp messages can be sent (account + sender configured)."""
        return bool(self._auth(db) and get_str(db, "twilio_whatsapp_from").strip())

    def voice_configured(self, db: Session) -> bool:
        return bool(self._auth(db) and get_str(db, "twilio_voice_from").strip())

    # ------------------------------------------------------------------ send
    def send_text(self, db: Session, to_number: str, text: str) -> OutboundResult:
        auth = self._auth(db)
        sender = get_str(db, "twilio_whatsapp_from").strip()
        if not auth or not sender:
            return OutboundResult(
                ok=False,
                error=(
                    "Twilio WhatsApp is not configured (twilio_account_sid, "
                    "twilio_auth_token, twilio_whatsapp_from)."
                ),
            )
        url = f"{API_BASE}/Accounts/{auth[0]}/Messages.json"
        data = {
            "From": _whatsapp_address(sender),
            "To": _whatsapp_address(to_number),
            "Body": text,
        }
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                response = client.post(url, data=data, auth=auth)
            if response.status_code >= 400:
                return OutboundResult(
                    ok=False, error=f"Twilio API {response.status_code}: {response.text[:300]}"
                )
            payload = response.json() or {}
            return OutboundResult(ok=True, external_id=payload.get("sid"))
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("Twilio send_text failed: %s", exc)
            return OutboundResult(ok=False, error=f"Could not reach Twilio: {exc}")

    def send_audio(self, db: Session, to_number: str, path: Path) -> OutboundResult:
        """Twilio needs a publicly reachable ``MediaUrl``; local files are refused."""
        auth = self._auth(db)
        sender = get_str(db, "twilio_whatsapp_from").strip()
        if not auth or not sender:
            return OutboundResult(ok=False, error="Twilio WhatsApp is not configured")
        public_base = get_str(db, "public_base_url").strip().rstrip("/")
        if public_base and path.exists():
            try:
                relative = path.resolve().relative_to(_media_root())
                media_url = f"{public_base}/media/{relative.as_posix()}"
            except (ValueError, OSError):
                media_url = ""
            if media_url:
                return self._send_media_message(db, auth, sender, to_number, media_url)
        return OutboundResult(
            ok=False,
            error=(
                "Twilio cannot upload a local audio file. Publish it under public_base_url "
                "(served at /media/...) or use the Meta provider / Test Console for voice notes."
            ),
        )

    def _send_media_message(
        self,
        db: Session,
        auth: tuple[str, str],
        sender: str,
        to_number: str,
        media_url: str,
    ) -> OutboundResult:
        url = f"{API_BASE}/Accounts/{auth[0]}/Messages.json"
        data = {
            "From": _whatsapp_address(sender),
            "To": _whatsapp_address(to_number),
            "MediaUrl": media_url,
            "Body": "",
        }
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                response = client.post(url, data=data, auth=auth)
            if response.status_code >= 400:
                return OutboundResult(
                    ok=False, error=f"Twilio API {response.status_code}: {response.text[:300]}"
                )
            return OutboundResult(ok=True, external_id=(response.json() or {}).get("sid"))
        except Exception as exc:  # pragma: no cover - network path
            return OutboundResult(ok=False, error=f"Could not reach Twilio: {exc}")

    def download_media(self, db: Session, ref: str) -> bytes | None:
        """Fetch Twilio-hosted media (basic auth); returns None on any failure."""
        auth = self._auth(db)
        if not auth or not ref:
            logger.info("Twilio media download skipped (provider not configured)")
            return None
        try:
            with httpx.Client(timeout=TIMEOUT, follow_redirects=True) as client:
                response = client.get(ref.strip(), auth=auth)
                response.raise_for_status()
                return response.content
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("Twilio media download failed for %s: %s", ref, exc)
            return None

    def mark_read(self, db: Session, external_message_id: str) -> OutboundResult:
        return OutboundResult(
            ok=False, error="Twilio WhatsApp does not expose a mark-as-read API"
        )

    # ------------------------------------------------------------------ voice
    def build_twiml(
        self, db: Session, *, language: str | None = None, action_url: str | None = None
    ) -> str:
        """Greeting + voicemail recording TwiML for an inbound voice call."""
        from app.services.voice.twiml import build_greeting_twiml

        return build_greeting_twiml(db, language=language, action_url=action_url)

    def initiate_call(
        self,
        db: Session,
        *,
        to_number: str,
        twiml_url: str,
        from_number: str | None = None,
    ) -> OutboundResult:
        """Place an outbound call that plays our greeting + records the answer."""
        auth = self._auth(db)
        sender = (from_number or get_str(db, "twilio_voice_from")).strip()
        if not auth or not sender:
            return OutboundResult(ok=False, error="Twilio Voice is not configured")
        if not _digits(to_number):
            return OutboundResult(ok=False, error="Recipient phone number is missing")
        url = f"{API_BASE}/Accounts/{auth[0]}/Calls.json"
        data = {"From": sender, "To": to_number, "Url": twiml_url}
        try:
            with httpx.Client(timeout=TIMEOUT) as client:
                response = client.post(url, data=data, auth=auth)
            if response.status_code >= 400:
                return OutboundResult(
                    ok=False, error=f"Twilio API {response.status_code}: {response.text[:300]}"
                )
            return OutboundResult(ok=True, external_id=(response.json() or {}).get("sid"))
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("Twilio initiate_call failed: %s", exc)
            return OutboundResult(ok=False, error=f"Could not reach Twilio: {exc}")

    # -------------------------------------------------------------- signature
    def verify_signature(
        self, db: Session, url: str, params: Mapping[str, Any], signature: str | None
    ) -> bool:
        return verify_twilio_signature(db, url, params, signature)


def _media_root() -> Path:
    from app.config import settings

    return settings.media_dir.resolve()


def media_suffix(mime: str | None, default: str = ".ogg") -> str:
    """Pick a sensible file suffix for downloaded provider media."""
    if mime:
        guessed = mimetypes.guess_extension(mime.split(";")[0].strip())
        if guessed:
            return guessed
    return default


__all__ = [
    "TwilioProvider",
    "compute_twilio_signature",
    "media_suffix",
    "parse_inbound_whatsapp",
    "parse_status_form",
    "verify_twilio_signature",
]
