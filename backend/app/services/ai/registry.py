"""Provider registry: resolve the configured LLM / STT / TTS implementation.

``get_*`` returns ``None`` when nothing is configured, which is a perfectly
normal mode for this app: the deterministic heuristic extractor and template
replies keep the product fully usable offline.  The registry never performs a
network call; providers only talk to the network when a method is invoked.
"""

from __future__ import annotations

import logging
import time
from typing import Literal

from sqlalchemy.orm import Session

from app.services import settings_store
from app.services.ai.base import LLMProvider, STTProvider, TTSProvider, elapsed_ms
from app.services.ai.deepseek import DeepSeekLLM
from app.services.ai.elevenlabs import ElevenLabsSTT, ElevenLabsTTS
from app.services.ai.local import local_stt, local_tts
from app.services.ai.openai_compatible import OpenAICompatibleLLM

logger = logging.getLogger(__name__)

ProviderKind = Literal["llm", "stt", "tts"]


def _normalised(value: str | None, default: str = "auto") -> str:
    text = (value or "").strip().lower().replace("-", "_")
    return text or default


# ---------------------------------------------------------------------------
# LLM
# ---------------------------------------------------------------------------


def _deepseek(db: Session, purpose: str) -> DeepSeekLLM | None:
    api_key = settings_store.get_secret(db, "deepseek_api_key")
    if not api_key:
        return None
    try:
        base_url = settings_store.get_str(db, "deepseek_base_url", "https://api.deepseek.com")
        model = settings_store.get_str(db, "llm_model", "deepseek-chat")
        return DeepSeekLLM(
            api_key=api_key,
            model=model or "deepseek-chat",
            base_url=base_url or "https://api.deepseek.com",
            db=db,
            purpose=purpose,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Could not build DeepSeek provider: %s", exc)
        return None


def _openai_compatible(db: Session, purpose: str) -> OpenAICompatibleLLM | None:
    base_url = settings_store.get_str(db, "openai_compatible_base_url").strip()
    if not base_url:
        return None
    try:
        api_key = settings_store.get_secret(db, "openai_compatible_api_key")
        model = settings_store.get_str(db, "openai_compatible_model").strip()
        if not model:
            model = settings_store.get_str(db, "llm_model", "deepseek-chat").strip()
        return OpenAICompatibleLLM(
            base_url=base_url,
            api_key=api_key,
            model=model or "local-model",
            db=db,
            purpose=purpose,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Could not build OpenAI-compatible provider: %s", exc)
        return None


def get_llm(db: Session, *, purpose: str = "extraction") -> LLMProvider | None:
    """Configured LLM, or ``None`` to use the heuristic extractor/replies.

    ``llm_provider`` accepts ``auto`` (DeepSeek if a key exists, else a
    compatible local server if a base URL is configured), ``deepseek``,
    ``openai_compatible``, ``heuristic`` or ``disabled``.
    """
    try:
        mode = _normalised(settings_store.get_str(db, "llm_provider", "auto"))
    except Exception:  # pragma: no cover - settings store failure degrades safely
        logger.warning("Could not read llm_provider; using heuristic mode", exc_info=True)
        return None
    if mode in ("heuristic", "disabled", "none", "off"):
        return None
    if mode == "deepseek":
        return _deepseek(db, purpose)
    if mode == "openai_compatible":
        return _openai_compatible(db, purpose)
    # auto / unknown: cloud key first, then a local OpenAI-compatible endpoint.
    llm = _deepseek(db, purpose)
    if llm is not None:
        return llm
    return _openai_compatible(db, purpose)


def llm_available(db: Session) -> bool:
    """True when a real LLM is configured (never raises)."""
    try:
        return get_llm(db) is not None
    except Exception:  # pragma: no cover - defensive
        return False


# ---------------------------------------------------------------------------
# STT / TTS
# ---------------------------------------------------------------------------


def get_stt(db: Session) -> STTProvider | None:
    """Configured speech-to-text provider, or ``None``."""
    try:
        mode = _normalised(settings_store.get_str(db, "stt_provider", "auto"))
    except Exception:  # pragma: no cover
        return None
    if mode in ("disabled", "none", "off"):
        return None
    if mode == "local":
        return local_stt(settings_store.get_str(db, "local_stt_engine", "whisper"))
    if mode == "elevenlabs":
        api_key = settings_store.get_secret(db, "elevenlabs_api_key")
        if not api_key:
            logger.info("stt_provider=elevenlabs but no ElevenLabs API key is set")
            return None
        return ElevenLabsSTT(
            api_key=api_key,
            model=settings_store.get_str(db, "elevenlabs_stt_model", "scribe_v1"),
            db=db,
        )
    # auto: ElevenLabs when a key exists, otherwise nothing (no local install).
    api_key = settings_store.get_secret(db, "elevenlabs_api_key")
    if api_key:
        return ElevenLabsSTT(
            api_key=api_key,
            model=settings_store.get_str(db, "elevenlabs_stt_model", "scribe_v1"),
            db=db,
        )
    return None


def get_tts(db: Session) -> TTSProvider | None:
    """Configured text-to-speech provider, or ``None``."""
    try:
        mode = _normalised(settings_store.get_str(db, "tts_provider", "auto"))
    except Exception:  # pragma: no cover
        return None
    if mode in ("disabled", "none", "off"):
        return None
    if mode == "local":
        return local_tts()
    if mode == "elevenlabs":
        api_key = settings_store.get_secret(db, "elevenlabs_api_key")
        if not api_key:
            logger.info("tts_provider=elevenlabs but no ElevenLabs API key is set")
            return None
        return ElevenLabsTTS(
            api_key=api_key,
            model=settings_store.get_str(db, "elevenlabs_tts_model", "eleven_multilingual_v2"),
            voice_id=settings_store.get_str(db, "elevenlabs_voice_id", ""),
            db=db,
        )
    api_key = settings_store.get_secret(db, "elevenlabs_api_key")
    if api_key:
        return ElevenLabsTTS(
            api_key=api_key,
            model=settings_store.get_str(db, "elevenlabs_tts_model", "eleven_multilingual_v2"),
            voice_id=settings_store.get_str(db, "elevenlabs_voice_id", ""),
            db=db,
        )
    return None


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def _report(
    ok: bool,
    provider: str,
    message: str,
    started: float,
    *,
    sample: str | None = None,
    latency_ms: int | None = None,
) -> dict:
    return {
        "ok": ok,
        "provider": provider,
        "message": message,
        "latency_ms": latency_ms if latency_ms is not None else elapsed_ms(started),
        "sample": sample,
    }


def _mode(db: Session, key: str) -> str:
    try:
        return _normalised(settings_store.get_str(db, key, "auto"))
    except Exception:  # pragma: no cover
        return "auto"


def _test_llm(db: Session, started: float) -> dict:
    provider = get_llm(db, purpose="provider_test")
    if provider is None:
        mode = _mode(db, "llm_provider")
        if mode == "disabled":
            message = "LLM is disabled in Settings. Extraction uses built-in rules."
        elif mode == "heuristic":
            message = "Rule-based mode is selected; no external LLM is used."
        else:
            message = (
                "No LLM API key configured. Extraction uses built-in rules until a "
                "DeepSeek key is added in Settings."
            )
        return _report(False, "heuristic", message, started)
    try:
        result = provider.complete(
            system="You are a connectivity test for a property CRM.",
            user="Reply with the single word OK.",
            temperature=0.0,
            max_tokens=8,
        )
        return _report(
            True,
            provider.name,
            f"{provider.name} responded with model {result.model}",
            started,
            sample=result.text[:120],
            latency_ms=result.latency_ms or None,
        )
    except Exception as exc:
        return _report(False, provider.name, _friendly_ai_error(exc, kind="llm"), started)


def _test_stt(db: Session, started: float) -> dict:
    provider = get_stt(db)
    if provider is None:
        return _report(
            False,
            "none",
            "No speech-to-text provider configured. Add an ElevenLabs API key or "
            "install a local engine (faster-whisper / IndicConformer).",
            started,
        )
    try:
        if isinstance(provider, ElevenLabsSTT):
            # GET /v1/user needs the `user_read` scope, which restricted keys may
            # not have.  A tiny silent-audio transcription proves the capability
            # the app actually uses (`speech_to_text`) without spending credits
            # on real audio.
            sample = _probe_stt_audio(provider)
        else:
            checker = getattr(provider, "check", None)
            sample = str(checker()) if callable(checker) else "provider constructed"
        return _report(
            True,
            getattr(provider, "name", "stt"),
            "Speech-to-text provider is reachable",
            started,
            sample=str(sample)[:160],
        )
    except Exception as exc:
        return _report(
            False,
            getattr(provider, "name", "stt"),
            _friendly_ai_error(exc, kind="stt"),
            started,
        )


def _probe_stt_audio(provider: STTProvider) -> str:
    """Transcribe half a second of silence to verify the STT capability."""
    import wave

    from app.config import settings

    settings.ensure_dirs()
    probe_dir = settings.data_dir / "tmp"
    probe_dir.mkdir(parents=True, exist_ok=True)
    path = probe_dir / "stt_capability_probe.wav"
    try:
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 8000)
        transcript = provider.transcribe(path)
        return (
            transcript.text
            or "Speech-to-text permission verified (silent probe: no speech detected)."
        )
    except Exception as exc:
        if "empty transcript" in str(exc).lower():
            return "Speech-to-text permission verified (silent probe: no speech detected)."
        raise
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:  # pragma: no cover - cleanup only
            pass


def _test_tts(db: Session, started: float) -> dict:
    provider = get_tts(db)
    if provider is None:
        return _report(
            False,
            "none",
            "No text-to-speech provider configured. Add an ElevenLabs API key or "
            "install a local IndicTTS engine.",
            started,
        )
    try:
        checker = getattr(provider, "check", None)
        if callable(checker) and not isinstance(provider, ElevenLabsTTS):
            sample = str(checker())
        else:
            audio = provider.synthesize("Namaste, MPK Property Desk test.")
            sample = f"{len(audio.data)} bytes of {audio.mime}"
        return _report(
            True,
            getattr(provider, "name", "tts"),
            "Text-to-speech synthesis works",
            started,
            sample=sample[:160],
        )
    except Exception as exc:
        return _report(False, getattr(provider, "name", "tts"), _friendly_ai_error(exc, kind="tts"), started)


def _friendly_ai_error(exc: Exception, *, kind: str) -> str:
    """Turn provider HTTP errors into actionable guidance for the business owner."""
    text = str(exc)
    low = text.lower()
    if "missing_permissions" in low or "missing permission" in low:
        if "speech_to_text" in low:
            return (
                "The ElevenLabs key is valid but it lacks the 'Speech to Text' permission. "
                "In ElevenLabs → API Keys, edit this key and enable Speech to Text (or create "
                "a new key with it), save, then click Test again."
            )
        if "text_to_speech" in low:
            return (
                "The ElevenLabs key is valid but it lacks the 'Text to Speech' permission. "
                "In ElevenLabs → API Keys, enable Text to Speech on this key (or create a new "
                "key with it), save, then click Test again."
            )
        if "user_read" in low:
            return (
                "The ElevenLabs key is valid but is restricted (missing 'user_read'). "
                "That is fine for speech features, but this check cannot read the account. "
                "Enable the service scopes or create a key with Speech to Text enabled."
            )
        return (
            "The ElevenLabs key is valid but is missing a required permission. "
            "Enable the Speech to Text / Text to Speech scopes on the key."
        )
    if "http 401" in low or "authentication fails" in low or "invalid" in low and "key" in low:
        if kind == "llm":
            return (
                "DeepSeek rejected the API key (invalid or expired). Create a new key at "
                "platform.deepseek.com → API keys and paste it in Settings → AI & voice."
            )
        return (
            "The provider rejected the API key (invalid or expired). Create a new key in the "
            "provider dashboard and paste it in Settings → AI & voice."
        )
    if "insufficient" in low or "quota" in low or "balance" in low:
        return "The provider account has insufficient balance/quota. Top up the account and test again."
    return text[:400]


def test_provider(db: Session, kind: ProviderKind = "llm") -> dict:
    """Test one integration and return ``{ok, provider, message, latency_ms, sample}``.

    This is what the Settings screen "Test" buttons call.  It performs a real
    (tiny) provider call so the owner knows the key and model actually work,
    and always returns a dictionary -- failures never raise.
    """
    started = time.perf_counter()
    normalised = str(kind or "llm").strip().lower()
    if normalised == "llm":
        return _test_llm(db, started)
    if normalised == "stt":
        return _test_stt(db, started)
    if normalised == "tts":
        return _test_tts(db, started)
    return _report(False, "unknown", f"Unknown provider kind: {kind!r}", started)
