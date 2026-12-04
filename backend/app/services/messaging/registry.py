"""Provider selection and connectivity checks.

Exactly one WhatsApp transport is active at a time, chosen from the
``whatsapp_provider`` setting (``auto | meta | twilio | simulator``).  When a
credential-driven provider is requested but not configured we degrade to the
simulator instead of crashing, so the app always has a working inbox.
"""

from __future__ import annotations

import logging
import time

import httpx
from sqlalchemy.orm import Session

from app.services.messaging.base import MessagingProvider
from app.services.messaging.simulator import SimulatorProvider
from app.services.messaging.twilio import TwilioProvider
from app.services.messaging.whatsapp_cloud import GRAPH_BASE, WhatsappCloudProvider
from app.services.settings_store import get_secret, get_str

logger = logging.getLogger(__name__)

SIMULATOR_MESSAGE = (
    "Test Console is active: messages are simulated locally and nothing is sent "
    "externally. Configure Meta or Twilio credentials in Settings for real delivery."
)


def get_whatsapp_provider(db: Session) -> MessagingProvider:
    """Return the active provider; never returns ``None``."""
    preference = (get_str(db, "whatsapp_provider", "auto").strip().lower()) or "auto"
    meta = WhatsappCloudProvider()
    twilio = TwilioProvider()
    simulator = SimulatorProvider()

    if preference == "simulator":
        return simulator
    if preference == "meta":
        if meta.configured(db):
            return meta
        logger.warning("whatsapp_provider=meta but Meta credentials are missing; using simulator")
        return simulator
    if preference == "twilio":
        if twilio.configured(db):
            return twilio
        logger.warning("whatsapp_provider=twilio but Twilio is not configured; using simulator")
        return simulator
    # auto (and any unknown value)
    if meta.configured(db):
        return meta
    if twilio.configured(db):
        return twilio
    return simulator


def get_voice_provider(db: Session) -> dict:
    """Describe the active voice transport: ``{name, configured, label}``."""
    preference = (get_str(db, "voice_provider", "auto").strip().lower()) or "auto"
    twilio = TwilioProvider()
    ready = twilio.voice_configured(db)
    if preference == "disabled":
        return {"name": "disabled", "configured": False, "label": "Voice calls disabled"}
    if preference == "simulator":
        return {
            "name": "simulator",
            "configured": False,
            "label": "Simulated calls (Test Console)",
        }
    if preference == "twilio":
        return {
            "name": "twilio",
            "configured": ready,
            "label": "Twilio Voice" if ready else "Twilio Voice (missing credentials)",
        }
    if ready:
        return {"name": "twilio", "configured": True, "label": "Twilio Voice"}
    return {"name": "simulator", "configured": False, "label": "Simulated calls (Test Console)"}


def test_provider(db: Session) -> dict:
    """Check the active WhatsApp provider: ``{ok, provider, message, latency_ms}``.

    Simulator reports success immediately.  For Meta/Twilio we only do a small
    credential-check request (no message is actually sent) so the owner gets a
    truthful answer without spamming a customer.
    """
    started = time.perf_counter()
    provider = get_whatsapp_provider(db)
    name = provider.name
    if name == "simulator":
        return {
            "ok": True,
            "provider": "simulator",
            "message": SIMULATOR_MESSAGE,
            "latency_ms": _elapsed_ms(started),
        }
    if not provider.configured(db):
        return {
            "ok": False,
            "provider": name,
            "message": f"{name.title()} credentials are incomplete. Add them in Settings.",
            "latency_ms": _elapsed_ms(started),
        }
    ok, message = _check_credentials(db, name)
    return {"ok": ok, "provider": name, "message": message, "latency_ms": _elapsed_ms(started)}


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))


def _check_credentials(db: Session, name: str) -> tuple[bool, str]:
    timeout = httpx.Timeout(8.0, connect=5.0)
    try:
        with httpx.Client(timeout=timeout) as client:
            if name == "meta":
                token = get_secret(db, "meta_access_token")
                phone_id = get_str(db, "meta_phone_number_id").strip()
                version = get_str(db, "meta_api_version", "v23.0").strip() or "v23.0"
                response = client.get(
                    f"{GRAPH_BASE}/{version}/{phone_id}",
                    params={"fields": "id"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                if response.status_code >= 400:
                    return False, f"Meta rejected the credentials ({response.status_code})."
                return True, f"Meta Cloud API reachable; phone number id {phone_id} is valid."
            if name == "twilio":
                sid = get_str(db, "twilio_account_sid").strip()
                token = get_secret(db, "twilio_auth_token")
                response = client.get(
                    f"https://api.twilio.com/2010-04-01/Accounts/{sid}.json",
                    auth=(sid, token),
                )
                if response.status_code >= 400:
                    return False, f"Twilio rejected the credentials ({response.status_code})."
                return True, "Twilio API reachable; account credentials are valid."
    except Exception as exc:  # pragma: no cover - network path
        logger.warning("Provider credential check failed for %s: %s", name, exc)
        return False, f"Could not reach the provider: {exc}"
    return True, "Credentials are configured."


__all__ = ["SIMULATOR_MESSAGE", "get_voice_provider", "get_whatsapp_provider", "test_provider"]
