"""Provider-neutral messaging types shared by every adapter.

The pipeline and the HTTP layer only ever deal with these small pydantic
models, so a new transport (Meta Cloud API, Twilio, the local simulator) only
has to translate its wire format into these shapes:

* :class:`InboundTextEvent` - a text / image / document / location / contact
  message received from a contact.
* :class:`InboundAudioEvent` - a voice note; the adapter exposes a media
  reference that :class:`MessagingProvider` can download.
* :class:`InboundStatusEvent` - a delivery/read receipt for one of our
  outbound messages.
* :class:`InboundCallEvent` - WhatsApp Business Calling connect/terminate
  events (the "calls" webhook field).
* :class:`OutboundResult` - the outcome of trying to send something.

``optional_import`` also lives here: several modules owned by other agents
(AI, NLP, extraction, replies, catalog) may not have landed yet while this
layer is developed and tested.  Every dependency is imported lazily through
that helper so the app still boots and degrades gracefully.
"""

from __future__ import annotations

import importlib
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, Mapping, Protocol

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.enums import Channels, MessageKinds
from app.schemas.ingest import IngestAudioPayload, IngestTextPayload

logger = logging.getLogger(__name__)

_missing_modules: set[str] = set()


def optional_import(module_name: str) -> ModuleType | None:
    """Import a sibling service module, tolerating one that is still landing.

    The failure is remembered for the rest of the process so we do not spam the
    log or pay the import cost on every message.  Production installs have all
    modules present, so the failure branch is only hit during development.
    """
    if module_name in _missing_modules:
        return None
    try:
        return importlib.import_module(module_name)
    except Exception as exc:  # pragma: no cover - depends on the integration state
        _missing_modules.add(module_name)
        logger.info("Optional module %s is not available yet: %s", module_name, exc)
        return None


_EPOCH_RE = re.compile(r"^\d+(\.\d+)?$")


def parse_timestamp(value: Any) -> datetime | None:
    """Parse Meta/Twilio timestamps (unix seconds as string, ISO-8601, datetime)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    if _EPOCH_RE.match(text):
        try:
            return datetime.fromtimestamp(float(text), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class InboundTextEvent(BaseModel):
    """A WhatsApp text-ish message.  Media kinds keep their reference here.

    ``text`` is the caption for image/document messages and a human readable
    placeholder for location/contact messages, so the extraction pipeline always
    has something to reason about.
    """

    provider: str = "meta"
    external_message_id: str | None = None
    from_number: str
    contact_name: str | None = None
    text: str = ""
    timestamp: datetime | None = None
    channel: str = Channels.WHATSAPP
    kind: str = MessageKinds.TEXT
    media_ref: str | None = None
    media_mime: str | None = None
    media_original_name: str | None = None
    location: dict | None = None
    raw: dict | None = None

    def effective_text(self) -> str:
        """Text to feed the pipeline; placeholders keep previews meaningful."""
        if self.text and self.text.strip():
            return self.text.strip()
        placeholders = {
            MessageKinds.IMAGE: "[photo received]",
            MessageKinds.DOCUMENT: "[document received]",
            MessageKinds.LOCATION: "[location shared]",
            MessageKinds.CONTACT: "[contact shared]",
        }
        return placeholders.get(self.kind, "")

    def to_payload(self) -> IngestTextPayload:
        return IngestTextPayload(
            provider=self.provider,
            external_message_id=self.external_message_id,
            from_number=self.from_number,
            contact_name=self.contact_name,
            text=self.effective_text(),
            timestamp=self.timestamp,
            channel=self.channel,
        )


class InboundAudioEvent(BaseModel):
    """A voice note.  ``media_ref`` is provider specific (media id or URL)."""

    provider: str = "meta"
    external_message_id: str | None = None
    from_number: str
    contact_name: str | None = None
    media_ref: str
    media_mime: str | None = None
    duration_sec: float | None = None
    timestamp: datetime | None = None
    channel: str = Channels.WHATSAPP
    text: str = ""
    raw: dict | None = None

    def to_payload(self, media_path: str) -> IngestAudioPayload:
        return IngestAudioPayload(
            provider=self.provider,
            external_message_id=self.external_message_id,
            from_number=self.from_number,
            contact_name=self.contact_name,
            media_path=media_path,
            mime_type=self.media_mime,
            duration_sec=self.duration_sec,
            timestamp=self.timestamp,
            channel=self.channel,
        )


class InboundStatusEvent(BaseModel):
    """Delivery receipt for an outbound message (sent/delivered/read/failed)."""

    provider: str = "meta"
    external_message_id: str
    status: str
    timestamp: datetime | None = None
    recipient: str | None = None
    error: str | None = None
    raw: dict | None = None


class InboundCallEvent(BaseModel):
    """One WhatsApp Business Calling event (``connect`` / ``terminate``)."""

    provider: str = "meta"
    call_id: str
    event: str = "connect"
    from_number: str | None = None
    to_number: str | None = None
    direction: str = "inbound"
    status: str | None = None
    duration_sec: int | None = None
    timestamp: datetime | None = None
    raw: dict | None = None


class WebhookParseResult(BaseModel):
    """Typed decomposition of one provider webhook payload."""

    messages: list[InboundTextEvent] = Field(default_factory=list)
    audio: list[InboundAudioEvent] = Field(default_factory=list)
    statuses: list[InboundStatusEvent] = Field(default_factory=list)
    calls: list[InboundCallEvent] = Field(default_factory=list)

    @property
    def event_count(self) -> int:
        return len(self.messages) + len(self.audio) + len(self.statuses) + len(self.calls)


class OutboundResult(BaseModel):
    """Result of a provider send attempt.  Never raises, always classifies."""

    ok: bool
    external_id: str | None = None
    error: str | None = None


class MessagingProvider(Protocol):
    """The contract every WhatsApp transport implements (see BUILD_CONTRACT 4.6)."""

    name: str

    def configured(self, db: Session) -> bool: ...

    def send_text(self, db: Session, to_number: str, text: str) -> OutboundResult: ...

    def send_audio(self, db: Session, to_number: str, path: Path) -> OutboundResult: ...

    def download_media(self, db: Session, ref: str) -> bytes | None: ...


def header_value(headers: Mapping[str, str], name: str) -> str:
    """Case-insensitive header lookup for starlette Headers and plain dicts."""
    lowered = name.lower()
    if hasattr(headers, "get"):
        direct = headers.get(name)  # type: ignore[attr-defined]
        if direct:
            return str(direct)
    for key, value in headers.items():
        if str(key).lower() == lowered and value is not None:
            return str(value)
    return ""
