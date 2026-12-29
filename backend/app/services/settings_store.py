"""Runtime settings store.

Business identity and integration credentials live in the database so the
business owner can paste API keys in the Settings screen instead of editing
files.  Secrets are encrypted at rest with Fernet using a key generated on
first launch (``data/.secret.key``).

Resolution order for every key:
    1. environment variable  (``MPK_<KEY>`` or ``<KEY>``)  -> ops override
    2. database value
    3. code default
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.ops import AppSetting

logger = logging.getLogger(__name__)

SECRET_PREFIX = "enc:v1:"
MASK = "********"

#: Non-secret defaults.  Secrets default to "".
DEFAULTS: dict[str, Any] = {
    # Business identity
    "business_name": "MPK Realty",
    "business_tagline": "Property consultants - Pune",
    "business_city": "Pune",
    "owner_name": "",
    "owner_phone": "",
    "owner_email": "",
    "office_address": "",
    # Language
    "default_language": "en",
    "reply_languages": ["en", "hi", "mr"],
    "auto_detect_language": True,
    # AI
    "llm_provider": "auto",  # auto | deepseek | openai_compatible | heuristic | disabled
    "llm_model": "deepseek-chat",
    "deepseek_base_url": "https://api.deepseek.com",
    "openai_compatible_base_url": "",
    "openai_compatible_model": "",
    "stt_provider": "auto",  # auto | elevenlabs | local | disabled
    "tts_provider": "auto",  # auto | elevenlabs | local | disabled
    "elevenlabs_stt_model": "scribe_v1",
    "elevenlabs_tts_model": "eleven_multilingual_v2",
    "elevenlabs_voice_id": "",
    "elevenlabs_voice_id_hi": "",
    "elevenlabs_voice_id_mr": "",
    "ai_confidence_threshold": 0.6,
    "ai_extraction_enabled": True,
    # Opt-in cost/privacy saver: skip the LLM for messages that contain no
    # property-related keyword, no Pune locality and no price/area pattern
    # (unless the contact already has a property/requirement on file).
    "business_keyword_prefilter": False,
    "enable_ai_replies": True,
    "require_reply_approval": True,
    # Public website enquiry form (exposed through the tunnel at /api/public/enquiry)
    "website_form_enabled": True,
    # Property gallery: inbound photos/PDFs from the same conversation are
    # automatically saved to the property created/updated by a recent property
    # offer.  The owner can still attach or remove any photo manually.
    "auto_attach_inbound_media": True,
    # Automatic reply drafting is limited to business conversations; personal
    # chat is stored but never turned into a draft.  Enquiries additionally need
    # a business keyword or a confident extraction before a draft is created.
    "draft_reply_intents": ["property_offer", "requirement", "enquiry"],
    "draft_reply_min_confidence": 0.6,
    # Contacts tagged with any of these are treated as personal: messages are
    # stored and searchable, but no AI extraction or reply drafts are created.
    "ignored_contact_tags": ["personal", "ignore", "friend", "family"],
    # Messaging
    "whatsapp_provider": "auto",  # auto | meta | twilio | simulator
    "voice_provider": "auto",  # auto | twilio | simulator | disabled
    "meta_api_version": "v23.0",
    "meta_phone_number_id": "",
    "meta_waba_id": "",
    "meta_verify_token": "",
    "twilio_account_sid": "",
    "twilio_whatsapp_from": "",
    "twilio_voice_from": "",
    "public_base_url": "",
    # Data engineering
    "dedupe_review_threshold": 0.75,
    "dedupe_auto_merge_threshold": 0.92,
    "match_min_score": 55.0,
    "price_sanity_pct": 0.30,
    "auto_merge_duplicates": False,
    "auto_archive_stale_days": 90,
    # Calls
    "call_greeting_en": "Hello, thank you for calling {business}. How may I help you with your property requirement?",
    "call_greeting_hi": "Namaste, {business} mein aapka swagat hai. Aap kis property ke baare mein baat karna chahte hain?",
    "call_greeting_mr": "Namaskar, {business} madhe aaple swagat aahe. Aaplya property baddal kase madat karu shakto?",
}

SECRET_KEYS: dict[str, str] = {
    "deepseek_api_key": "DeepSeek API key",
    "openai_compatible_api_key": "Local / compatible LLM API key",
    "elevenlabs_api_key": "ElevenLabs API key",
    "meta_access_token": "WhatsApp Cloud API access token",
    "meta_app_secret": "Meta app secret (webhook signature)",
    "twilio_auth_token": "Twilio auth token",
}

#: Environment overrides are read from MPK_<KEY> first, then <KEY>.
_ENV_ALIASES = {
    "deepseek_api_key": ("DEEPSEEK_API_KEY",),
    "elevenlabs_api_key": ("ELEVENLABS_API_KEY",),
    "meta_access_token": ("WHATSAPP_ACCESS_TOKEN", "META_ACCESS_TOKEN"),
    "twilio_auth_token": ("TWILIO_AUTH_TOKEN",),
}

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        path = settings.secret_key_file
        if not path.exists():
            settings.ensure_dirs()
            key = Fernet.generate_key()
            path.write_bytes(key)
            try:  # best effort on Windows; the file lives in the user profile
                os.chmod(path, 0o600)
            except OSError:  # pragma: no cover
                pass
        _fernet = Fernet(path.read_bytes().strip())
    return _fernet


def encrypt(value: str) -> str:
    if not value:
        return ""
    if value.startswith(SECRET_PREFIX):
        return value
    return SECRET_PREFIX + _get_fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(value: str | None) -> str:
    if not value:
        return ""
    if not value.startswith(SECRET_PREFIX):
        return value
    try:
        return _get_fernet().decrypt(value[len(SECRET_PREFIX) :].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):  # pragma: no cover - corrupt key
        logger.warning("Could not decrypt a stored secret; re-enter it in Settings")
        return ""


def _env_value(key: str) -> str | None:
    for name in (f"MPK_{key.upper()}", *_ENV_ALIASES.get(key, ()), key.upper()):
        raw = os.environ.get(name)
        if raw:
            return raw
    return None


def _coerce(default: Any, value: str | None) -> Any:
    if value is None:
        return default
    if isinstance(default, bool):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(default, int) and not isinstance(default, bool):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default
    if isinstance(default, float):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default
    if isinstance(default, (list, dict)):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, type(default)) else default
        except (TypeError, ValueError):
            return default
    return value


def _read_row(session: Session, key: str) -> AppSetting | None:
    return session.execute(select(AppSetting).where(AppSetting.key == key)).scalar_one_or_none()


def get_value(session: Session, key: str, default: Any = None) -> Any:
    """Return a decoded setting with env override and sensible coercion."""
    base = DEFAULTS.get(key, default)
    env = _env_value(key)
    if env is not None:
        return _coerce(base, env)
    row = _read_row(session, key)
    if row is None or row.value is None:
        return base
    raw = decrypt(row.value) if row.is_secret else row.value
    return _coerce(base, raw)


def get_str(session: Session, key: str, default: str = "") -> str:
    value = get_value(session, key, default)
    return "" if value is None else str(value)


def get_bool(session: Session, key: str, default: bool = False) -> bool:
    return bool(get_value(session, key, default))


def get_float(session: Session, key: str, default: float = 0.0) -> float:
    try:
        return float(get_value(session, key, default))
    except (TypeError, ValueError):
        return default


def get_int(session: Session, key: str, default: int = 0) -> int:
    try:
        return int(get_value(session, key, default))
    except (TypeError, ValueError):
        return default


def get_json(session: Session, key: str, default: Any = None) -> Any:
    return get_value(session, key, default)


def get_secret(session: Session, key: str) -> str:
    """Secrets are never coerced and never masked here."""
    env = _env_value(key)
    if env:
        return env.strip()
    row = _read_row(session, key)
    if row is None or not row.value:
        return ""
    return decrypt(row.value).strip()


def set_value(session: Session, key: str, value: Any, *, is_secret: bool | None = None) -> None:
    secret = key in SECRET_KEYS if is_secret is None else is_secret
    if isinstance(value, (list, dict)):
        raw = json.dumps(value)
    elif isinstance(value, bool):
        raw = "true" if value else "false"
    elif value is None:
        raw = ""
    else:
        raw = str(value)
    stored = encrypt(raw) if secret else raw
    row = _read_row(session, key)
    if row is None:
        session.add(AppSetting(key=key, value=stored, is_secret=secret))
    else:
        row.value = stored
        row.is_secret = secret
    session.flush()


def delete_value(session: Session, key: str) -> None:
    row = _read_row(session, key)
    if row is not None:
        session.delete(row)
        session.flush()


def public_settings(session: Session) -> dict[str, Any]:
    """Everything the Settings screen needs: values, masked secrets, env status."""
    out: dict[str, Any] = {}
    for key, default in DEFAULTS.items():
        out[key] = get_value(session, key, default)
    secrets_info: dict[str, dict[str, Any]] = {}
    for key, label in SECRET_KEYS.items():
        value = get_secret(session, key)
        secrets_info[key] = {
            "label": label,
            "is_set": bool(value),
            "masked": MASK if value else "",
            "source": "environment" if _env_value(key) else ("database" if value else ""),
            "hint": (value[:4] + "..." + value[-3:]) if len(value) > 10 else (MASK if value else ""),
        }
    out["_secrets"] = secrets_info
    out["_integration_status"] = integration_status(session)
    return out


def integration_status(session: Session) -> dict[str, Any]:
    """Human readable readiness for each external integration."""
    llm_provider = get_str(session, "llm_provider", "auto")
    deepseek_key = bool(get_secret(session, "deepseek_api_key"))
    eleven_key = bool(get_secret(session, "elevenlabs_api_key"))
    meta_ready = bool(get_secret(session, "meta_access_token")) and bool(
        get_str(session, "meta_phone_number_id")
    )
    twilio_ready = bool(get_str(session, "twilio_account_sid")) and bool(
        get_secret(session, "twilio_auth_token")
    )
    return {
        "llm": {
            "configured": deepseek_key or llm_provider == "heuristic",
            "provider": "deepseek" if deepseek_key and llm_provider in ("auto", "deepseek") else ("heuristic" if llm_provider in ("auto", "heuristic") else llm_provider),
            "label": "DeepSeek" if deepseek_key else "Built-in rules (no key needed)",
        },
        "stt": {
            "configured": eleven_key or get_str(session, "stt_provider") in ("local", "disabled"),
            "provider": "elevenlabs" if eleven_key else "local",
            "label": "ElevenLabs Scribe" if eleven_key else "Local STT (not installed)",
        },
        "tts": {
            "configured": eleven_key or get_str(session, "tts_provider") in ("local", "disabled"),
            "provider": "elevenlabs" if eleven_key else "local",
            "label": "ElevenLabs" if eleven_key else "Local TTS (not installed)",
        },
        "whatsapp": {
            "configured": meta_ready or twilio_ready,
            "provider": "meta" if meta_ready else ("twilio" if twilio_ready else "simulator"),
            "label": "WhatsApp Cloud API" if meta_ready else ("Twilio WhatsApp" if twilio_ready else "Test Console only"),
        },
        "voice": {
            "configured": twilio_ready,
            "provider": "twilio" if twilio_ready else "simulator",
            "label": "Twilio Voice" if twilio_ready else "Simulated calls",
        },
    }


def business_name(session: Session) -> str:
    return get_str(session, "business_name", "MPK Realty") or "MPK Realty"


def owner_display(session: Session) -> str:
    return get_str(session, "owner_name") or "Business Owner"
