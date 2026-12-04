"""ElevenLabs speech-to-text (Scribe) and text-to-speech providers.

STT: ``POST https://api.elevenlabs.io/v1/speech-to-text`` (multipart).
TTS: ``POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}`` returning
MP3 bytes.  The models and voice are configurable from Settings, with sensible
multilingual defaults so a single Scribe + multilingual voice works across
English, Hindi and Marathi.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.errors import ExternalServiceError, IntegrationNotConfigured
from app.services import settings_store
from app.services.ai.base import (
    DEFAULT_BACKOFF,
    DEFAULT_RETRIES,
    AudioResult,
    Transcript,
    elapsed_ms,
    ensure_success,
    guess_mime,
    record_ai_usage,
    request_with_retries,
)

logger = logging.getLogger(__name__)

API_BASE_URL = "https://api.elevenlabs.io/v1"
DEFAULT_STT_MODEL = "scribe_v1"
DEFAULT_TTS_MODEL = "eleven_multilingual_v2"
#: "Rachel" - one of ElevenLabs' default multilingual v2 voices.
DEFAULT_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"
DEFAULT_OUTPUT_FORMAT = "mp3_44100_128"
MAX_TTS_CHARS = 5000

_LANGUAGE_CODES = {"en": "en", "hi": "hi", "mr": "mr"}


def _language_code(language: str | None) -> str | None:
    """Map a language tag (``mr``, ``mr-IN``, ``Marathi``) to an ISO code."""
    if not language:
        return None
    code = str(language).strip().lower()[:2]
    return _LANGUAGE_CODES.get(code)


def _api_key(api_key: str) -> str:
    key = (api_key or "").strip()
    if not key:
        raise IntegrationNotConfigured(
            "ElevenLabs API key is not configured. Paste it in Settings to enable "
            "voice transcripts and spoken replies."
        )
    return key


class _ElevenLabsBase:
    name = "elevenlabs"

    def __init__(
        self,
        *,
        api_key: str,
        db: Session | None = None,
        purpose: str = "voice",
        timeout: float = 60.0,
        retries: int = DEFAULT_RETRIES,
        backoff: float = DEFAULT_BACKOFF,
        base_url: str = API_BASE_URL,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = _api_key(api_key)
        self.db = db
        self.purpose = purpose
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.base_url = (base_url or API_BASE_URL).rstrip("/")
        self._client = client

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout, follow_redirects=True)
        return self._client

    def _headers(self, *, accept: str = "application/json") -> dict[str, str]:
        return {"xi-api-key": self.api_key, "Accept": accept}

    def check(self) -> str:
        """Lightweight credential check used by ``test_provider``."""
        started = time.perf_counter()
        try:
            response = request_with_retries(
                self._http(),
                "GET",
                f"{self.base_url}/user",
                retries=self.retries,
                backoff=self.backoff,
                headers=self._headers(),
                timeout=self.timeout,
            )
            ensure_success(response, what="ElevenLabs credential check")
            latency = elapsed_ms(started)
            record_ai_usage(
                self.db,
                provider=self.name,
                purpose="provider_test",
                latency_ms=latency,
                ok=True,
            )
            return "API key verified"
        except Exception as exc:
            record_ai_usage(
                self.db,
                provider=self.name,
                purpose="provider_test",
                latency_ms=elapsed_ms(started),
                ok=False,
                error=str(exc),
            )
            raise


class ElevenLabsSTT(_ElevenLabsBase):
    """ElevenLabs Scribe speech-to-text."""

    name = "elevenlabs"

    def __init__(
        self,
        *,
        api_key: str,
        model: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(api_key=api_key, purpose="transcription", **kwargs)
        self.model = (model or DEFAULT_STT_MODEL).strip() or DEFAULT_STT_MODEL

    def transcribe(self, path: Path, *, language: str | None = None) -> Transcript:
        """Transcribe one audio file to text (records ``AiUsage``)."""
        started = time.perf_counter()
        file_path = Path(path)
        try:
            if not file_path.exists():
                raise ExternalServiceError(f"Audio file not found: {file_path}")
            try:
                content = file_path.read_bytes()
            except OSError as exc:
                raise ExternalServiceError(f"Could not read audio file: {exc}") from exc
            data: dict[str, str] = {"model_id": self.model}
            mapped = _language_code(language)
            if mapped:
                data["language_code"] = mapped
            response = request_with_retries(
                self._http(),
                "POST",
                f"{self.base_url}/speech-to-text",
                retries=self.retries,
                backoff=self.backoff,
                headers=self._headers(),
                files={"file": (file_path.name, content, guess_mime(file_path))},
                data=data,
                timeout=self.timeout,
            )
            ensure_success(response, what="ElevenLabs speech-to-text")
            payload = response.json()
            text = str(payload.get("text") or "").strip()
            if not text:
                raise ExternalServiceError("ElevenLabs returned an empty transcript")
            detected = payload.get("language_code") or payload.get("language") or mapped
            latency = elapsed_ms(started)
            record_ai_usage(
                self.db,
                provider=self.name,
                model=self.model,
                purpose=self.purpose,
                chars_in=len(content),
                chars_out=len(text),
                latency_ms=latency,
                ok=True,
            )
            return Transcript(
                text=text,
                language=(str(detected).split("-")[0].lower() if detected else None),
                provider=self.name,
                duration_ms=latency,
            )
        except Exception as exc:
            record_ai_usage(
                self.db,
                provider=self.name,
                model=self.model,
                purpose=self.purpose,
                latency_ms=elapsed_ms(started),
                ok=False,
                error=str(exc),
            )
            if isinstance(exc, (ExternalServiceError, IntegrationNotConfigured)):
                raise
            raise ExternalServiceError(f"ElevenLabs transcription failed: {exc}") from exc


class ElevenLabsTTS(_ElevenLabsBase):
    """ElevenLabs multilingual text-to-speech returning MP3 bytes."""

    name = "elevenlabs"

    def __init__(
        self,
        *,
        api_key: str,
        model: str | None = None,
        voice_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(api_key=api_key, purpose="tts", **kwargs)
        self.model = (model or DEFAULT_TTS_MODEL).strip() or DEFAULT_TTS_MODEL
        self.voice_id = (voice_id or "").strip() or DEFAULT_VOICE_ID

    def _resolve_voice(self, language: str, voice_id: str | None) -> str:
        if voice_id:
            return voice_id
        if self.db is not None:
            lang = (language or "en").lower()
            setting_key = {
                "hi": "elevenlabs_voice_id_hi",
                "mr": "elevenlabs_voice_id_mr",
            }.get(lang)
            if setting_key:
                configured = settings_store.get_str(self.db, setting_key).strip()
                if configured:
                    return configured
            configured = settings_store.get_str(self.db, "elevenlabs_voice_id").strip()
            if configured:
                return configured
        if self.voice_id:
            return self.voice_id
        return DEFAULT_VOICE_ID

    def synthesize(
        self, text: str, *, language: str = "en", voice_id: str | None = None
    ) -> AudioResult:
        """Synthesize speech and return the MP3 bytes (records ``AiUsage``)."""
        started = time.perf_counter()
        clean_text = (text or "").strip()
        try:
            if not clean_text:
                raise ExternalServiceError("Cannot synthesize an empty text")
            if len(clean_text) > MAX_TTS_CHARS:
                clean_text = clean_text[:MAX_TTS_CHARS].rstrip()
            voice = self._resolve_voice(language, voice_id)
            body: dict[str, Any] = {"text": clean_text, "model_id": self.model}
            lang_code = _language_code(language)
            if lang_code:
                body["language_code"] = lang_code
            response = request_with_retries(
                self._http(),
                "POST",
                f"{self.base_url}/text-to-speech/{voice}",
                retries=self.retries,
                backoff=self.backoff,
                headers=self._headers(accept="audio/mpeg"),
                params={"output_format": DEFAULT_OUTPUT_FORMAT},
                json=body,
                timeout=self.timeout,
            )
            ensure_success(response, what="ElevenLabs text-to-speech")
            content = response.content
            if not content:
                raise ExternalServiceError("ElevenLabs returned empty audio")
            latency = elapsed_ms(started)
            mime = response.headers.get("content-type", "audio/mpeg").split(";")[0]
            record_ai_usage(
                self.db,
                provider=self.name,
                model=self.model,
                purpose=self.purpose,
                chars_in=len(clean_text),
                chars_out=len(content),
                latency_ms=latency,
                ok=True,
            )
            return AudioResult(data=content, mime=mime or "audio/mpeg", provider=self.name)
        except Exception as exc:
            record_ai_usage(
                self.db,
                provider=self.name,
                model=self.model,
                purpose=self.purpose,
                chars_in=len(clean_text),
                latency_ms=elapsed_ms(started),
                ok=False,
                error=str(exc),
            )
            if isinstance(exc, (ExternalServiceError, IntegrationNotConfigured)):
                raise
            raise ExternalServiceError(f"ElevenLabs speech synthesis failed: {exc}") from exc
