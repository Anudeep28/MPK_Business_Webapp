"""Offline STT/TTS placeholders (faster-whisper, AI4Bharat Indic models).

Local inference is a *future* option, not the default: the model files are
large and the bundled application ships as a single pip install.  These stubs
exist so the provider interface is complete and so the Settings screen can tell
the owner exactly what to install.  They raise
:class:`app.errors.IntegrationNotConfigured` with concrete instructions and are
only ever selected when ``stt_provider``/``tts_provider`` is explicitly set to
``local`` -- never by ``auto``.
"""

from __future__ import annotations

from pathlib import Path

from app.errors import IntegrationNotConfigured
from app.services.ai.base import AudioResult, Transcript

WHISPER_HINT = (
    "Local speech-to-text is not installed. Install faster-whisper "
    "(`.venv\\Scripts\\pip.exe install faster-whisper`) and download a small "
    "multilingual model, or paste an ElevenLabs API key in Settings instead."
)
INDIC_CONFORMER_HINT = (
    "AI4Bharat IndicConformer is not installed. Install it from "
    "https://github.com/AI4Bharat/IndicConformer and set the model directory in "
    "the environment, or paste an ElevenLabs API key in Settings instead."
)
INDIC_TTS_HINT = (
    "Local text-to-speech is not installed. Install AI4Bharat IndicTTS "
    "(https://github.com/AI4Bharat/IndicTTS) for Marathi/Hindi voices, or paste "
    "an ElevenLabs API key in Settings instead."
)


class LocalWhisperSTT:
    """faster-whisper (CTranslate2) speech-to-text placeholder."""

    name = "faster-whisper"

    def transcribe(self, path: Path, *, language: str | None = None) -> Transcript:
        raise IntegrationNotConfigured(WHISPER_HINT)

    def check(self) -> str:
        raise IntegrationNotConfigured(WHISPER_HINT)


class IndicConformerSTT:
    """AI4Bharat IndicConformer speech-to-text placeholder."""

    name = "indicconformer"

    def transcribe(self, path: Path, *, language: str | None = None) -> Transcript:
        raise IntegrationNotConfigured(INDIC_CONFORMER_HINT)

    def check(self) -> str:
        raise IntegrationNotConfigured(INDIC_CONFORMER_HINT)


class LocalIndicTTS:
    """AI4Bharat IndicTTS text-to-speech placeholder."""

    name = "indic_tts"

    def synthesize(
        self, text: str, *, language: str = "en", voice_id: str | None = None
    ) -> AudioResult:
        raise IntegrationNotConfigured(INDIC_TTS_HINT)

    def check(self) -> str:
        raise IntegrationNotConfigured(INDIC_TTS_HINT)


def local_stt(kind: str = "whisper") -> LocalWhisperSTT | IndicConformerSTT:
    """Factory for the configured local STT engine (always a stub today)."""
    return IndicConformerSTT() if str(kind).lower().startswith("indic") else LocalWhisperSTT()


def local_tts() -> LocalIndicTTS:
    """Factory for the local TTS engine (always a stub today)."""
    return LocalIndicTTS()
