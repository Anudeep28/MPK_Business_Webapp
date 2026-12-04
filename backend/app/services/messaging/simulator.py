"""Local simulator transport.

The simulator is what makes the app fully usable on a laptop with no API keys:
every send "succeeds", nothing leaves the machine, and messages/calls are still
recorded with realistic external ids so idempotency, delivery receipts and the
inbox behave exactly like the real providers.
"""

from __future__ import annotations

import hashlib
import itertools
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.services.messaging.base import OutboundResult

logger = logging.getLogger(__name__)

_counter = itertools.count(1)


def _external_id(prefix: str, target: str, body: str) -> str:
    """Stable prefix + content digest + monotonic counter (never collides)."""
    digest = hashlib.sha1(f"{target}|{body}".encode("utf-8")).hexdigest()[:8]
    return f"sim-{prefix}-{digest}-{next(_counter):06d}"


class SimulatorProvider:
    """In-process WhatsApp transport used by the Test Console and offline demos."""

    name = "simulator"

    def configured(self, db: Session) -> bool:
        return True

    def send_text(self, db: Session, to_number: str, text: str) -> OutboundResult:
        external_id = _external_id("out", to_number or "", text or "")
        logger.info("Simulator sent text to %s (%s)", to_number, external_id)
        return OutboundResult(ok=True, external_id=external_id)

    def send_audio(self, db: Session, to_number: str, path: Path) -> OutboundResult:
        # Nothing is uploaded; the id still lets the UI show a sent message.
        external_id = _external_id("out-audio", to_number or "", str(path))
        logger.info("Simulator sent audio to %s (%s)", to_number, external_id)
        return OutboundResult(ok=True, external_id=external_id)

    def download_media(self, db: Session, ref: str) -> bytes | None:
        """The simulator has no remote media store, so downloads return nothing."""
        logger.info("Simulator cannot download media (%s)", ref)
        return None

    def mark_read(self, db: Session, external_message_id: str) -> OutboundResult:
        return OutboundResult(ok=True, external_id=external_message_id)


__all__ = ["SimulatorProvider"]
