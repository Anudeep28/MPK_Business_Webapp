"""AI provider tests: HTTP behaviour, retries, usage ledger, registry fallbacks.

All network calls are mocked with ``httpx.MockTransport``; nothing leaves the
machine and no API keys are required.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import httpx
import pytest

os.environ.setdefault(
    "MPK_DATABASE_URL",
    "sqlite:///"
    + str(Path(tempfile.gettempdir()) / "mpk_test_a_ai.sqlite3").replace("\\", "/"),
)
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.errors import ExternalServiceError, IntegrationNotConfigured  # noqa: E402
from app.models import AiUsage, Base  # noqa: E402
from app.services import settings_store  # noqa: E402
from app.services.ai import registry  # noqa: E402
from app.services.ai.base import LLMResult  # noqa: E402
from app.services.ai.deepseek import DeepSeekLLM  # noqa: E402
from app.services.ai.elevenlabs import (  # noqa: E402
    DEFAULT_VOICE_ID,
    ElevenLabsSTT,
    ElevenLabsTTS,
)
from app.services.ai.local import (  # noqa: E402
    IndicConformerSTT,
    LocalIndicTTS,
    LocalWhisperSTT,
    local_stt,
    local_tts,
)
from app.services.ai.openai_compatible import OpenAICompatibleLLM  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Remove any machine-level provider env vars so tests are deterministic."""
    for key in (
        "DEEPSEEK_API_KEY",
        "MPK_DEEPSEEK_API_KEY",
        "ELEVENLABS_API_KEY",
        "MPK_ELEVENLABS_API_KEY",
        "OPENAI_COMPATIBLE_API_KEY",
        "MPK_OPENAI_COMPATIBLE_API_KEY",
        "MPK_LLM_PROVIDER",
        "LLM_PROVIDER",
        "MPK_STT_PROVIDER",
        "STT_PROVIDER",
        "MPK_TTS_PROVIDER",
        "TTS_PROVIDER",
        "MPK_LLM_MODEL",
        "MPK_DEEPSEEK_BASE_URL",
        "MPK_OPENAI_COMPATIBLE_BASE_URL",
        "MPK_ELEVENLABS_STT_MODEL",
        "MPK_ELEVENLABS_TTS_MODEL",
        "MPK_ELEVENLABS_VOICE_ID",
    ):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def usage_rows(db) -> list[AiUsage]:
    return db.execute(select(AiUsage)).scalars().all()


def chat_response(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


# ---------------------------------------------------------------------------
# DeepSeek (OpenAI-compatible)
# ---------------------------------------------------------------------------


def test_deepseek_complete_success_records_usage(db):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return chat_response('```json\n{"intent": "general"}\n```')

    provider = DeepSeekLLM(
        api_key="test-key",
        db=db,
        purpose="extraction",
        client=mock_client(handler),
        backoff=0.0,
    )
    result = provider.complete(system="sys", user="user", json_mode=True)

    assert result.text == '{"intent": "general"}'
    assert result.provider == "deepseek"
    assert result.model == "deepseek-chat"
    assert result.latency_ms >= 0
    assert seen["url"].endswith("/chat/completions")
    assert seen["body"]["model"] == "deepseek-chat"
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["messages"][0]["role"] == "system"
    assert seen["headers"]["authorization"] == "Bearer test-key"

    rows = usage_rows(db)
    assert len(rows) == 1
    assert (rows[0].provider, rows[0].model, rows[0].purpose, rows[0].ok) == (
        "deepseek",
        "deepseek-chat",
        "extraction",
        True,
    )
    assert rows[0].chars_out == len(result.text)


def test_deepseek_json_mode_can_be_disabled(db):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return chat_response("plain text answer")

    provider = DeepSeekLLM(api_key="k", db=db, client=mock_client(handler), backoff=0.0)
    result = provider.complete(system="s", user="u", json_mode=False)
    assert result.text == "plain text answer"
    assert "response_format" not in seen["body"]


def test_deepseek_requires_api_key():
    with pytest.raises(IntegrationNotConfigured):
        DeepSeekLLM(api_key="")


@pytest.mark.parametrize("status", [429, 500, 503])
def test_deepseek_retries_then_succeeds(db, status):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 2:
            return httpx.Response(status, text="temporarily unavailable")
        return chat_response("OK")

    provider = DeepSeekLLM(api_key="k", db=db, client=mock_client(handler), backoff=0.0)
    assert provider.complete(system="s", user="u").text == "OK"
    assert calls["n"] == 3


def test_deepseek_raises_after_retries_and_logs_failure(db):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, text="down")

    provider = DeepSeekLLM(api_key="k", db=db, client=mock_client(handler), backoff=0.0)
    with pytest.raises(ExternalServiceError):
        provider.complete(system="s", user="u")
    assert calls["n"] == 3
    rows = usage_rows(db)
    assert len(rows) == 1
    assert rows[0].ok is False
    assert rows[0].error


def test_deepseek_retries_without_json_mode_when_server_rejects_it(db):
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(400, text="response_format is not supported")
        return chat_response('{"ok": true}')

    provider = DeepSeekLLM(api_key="k", db=db, client=mock_client(handler), backoff=0.0)
    result = provider.complete(system="s", user="u", json_mode=True)
    assert result.text == '{"ok": true}'
    assert len(bodies) == 2
    assert "response_format" in bodies[0]
    assert "response_format" not in bodies[1]


def test_deepseek_network_error_becomes_external_error(db):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    provider = DeepSeekLLM(api_key="k", db=db, client=mock_client(handler), backoff=0.0)
    with pytest.raises(ExternalServiceError):
        provider.complete(system="s", user="u")
    assert usage_rows(db)[0].ok is False


def test_openai_compatible_endpoint_without_key(db):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        return chat_response("local answer")

    provider = OpenAICompatibleLLM(
        base_url="http://127.0.0.1:11434/v1",
        model="llama3",
        db=db,
        client=mock_client(handler),
        backoff=0.0,
    )
    assert provider.complete(system="s", user="u").text == "local answer"
    assert seen["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert "authorization" not in seen["headers"]
    assert usage_rows(db)[0].provider == "openai_compatible"


# ---------------------------------------------------------------------------
# ElevenLabs STT / TTS
# ---------------------------------------------------------------------------


def test_elevenlabs_stt_sends_multipart_and_returns_transcript(db, tmp_path):
    audio = tmp_path / "note.ogg"
    audio.write_bytes(b"fake-ogg-bytes")
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["content"] = request.content
        return httpx.Response(
            200,
            json={"text": "2 बीएचके फ्लॅट पाहिजे", "language_code": "mr"},
        )

    provider = ElevenLabsSTT(api_key="el-key", db=db, client=mock_client(handler))
    result = provider.transcribe(audio, language="mr")

    assert result.text == "2 बीएचके फ्लॅट पाहिजे"
    assert result.language == "mr"
    assert result.provider == "elevenlabs"
    assert seen["url"].endswith("/v1/speech-to-text")
    assert seen["headers"]["xi-api-key"] == "el-key"
    assert b'name="model_id"' in seen["content"]
    assert b"scribe_v1" in seen["content"]
    assert b'name="language_code"' in seen["content"]
    assert b"fake-ogg-bytes" in seen["content"]
    row = usage_rows(db)[0]
    assert (row.provider, row.purpose, row.ok) == ("elevenlabs", "transcription", True)


def test_elevenlabs_stt_missing_file(db, tmp_path):
    provider = ElevenLabsSTT(api_key="k", db=db, client=mock_client(lambda r: chat_response("")))
    with pytest.raises(ExternalServiceError):
        provider.transcribe(tmp_path / "nope.ogg")
    assert usage_rows(db)[0].ok is False


def test_elevenlabs_tts_returns_audio_bytes(db):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, content=b"ID3-fake-mp3", headers={"content-type": "audio/mpeg"}
        )

    provider = ElevenLabsTTS(
        api_key="el-key", db=db, voice_id=DEFAULT_VOICE_ID, client=mock_client(handler)
    )
    result = provider.synthesize("नमस्कार, कृपया संपर्क करा.", language="mr")

    assert result.data == b"ID3-fake-mp3"
    assert result.mime == "audio/mpeg"
    assert result.provider == "elevenlabs"
    assert seen["url"].startswith(
        f"https://api.elevenlabs.io/v1/text-to-speech/{DEFAULT_VOICE_ID}"
    )
    assert "output_format=mp3_44100_128" in seen["url"]
    assert seen["body"]["model_id"] == "eleven_multilingual_v2"
    assert seen["headers"]["xi-api-key"] == "el-key"
    row = usage_rows(db)[0]
    assert (row.provider, row.purpose, row.ok) == ("elevenlabs", "tts", True)


def test_elevenlabs_tts_uses_language_voice_setting(db):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=b"audio", headers={"content-type": "audio/mpeg"})

    provider = ElevenLabsTTS(api_key="k", db=db, client=mock_client(handler))
    settings_store.set_value(db, "elevenlabs_voice_id_mr", "marathi-voice")
    db.commit()
    provider.synthesize("नमस्कार", language="mr")
    assert "/text-to-speech/marathi-voice" in calls[0]


def test_elevenlabs_check_verifies_key(db):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/v1/user")
        return httpx.Response(200, json={"user_id": "u1"})

    provider = ElevenLabsSTT(api_key="k", db=db, client=mock_client(handler))
    assert provider.check() == "API key verified"
    assert usage_rows(db)[0].purpose == "provider_test"


# ---------------------------------------------------------------------------
# Local stubs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "provider",
    [LocalWhisperSTT(), IndicConformerSTT(), LocalIndicTTS()],
)
def test_local_providers_raise_with_install_hint(provider, tmp_path):
    with pytest.raises(IntegrationNotConfigured) as excinfo:
        if hasattr(provider, "transcribe"):
            provider.transcribe(tmp_path / "a.wav")
        else:
            provider.synthesize("test")
    assert "install" in str(excinfo.value).lower()
    assert "pip" in str(excinfo.value).lower() or "github" in str(excinfo.value).lower()


def test_local_factories():
    assert isinstance(local_stt("whisper"), LocalWhisperSTT)
    assert isinstance(local_stt("indicconformer"), IndicConformerSTT)
    assert isinstance(local_tts(), LocalIndicTTS)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_registry_returns_none_without_credentials(db):
    assert registry.get_llm(db) is None
    assert registry.get_stt(db) is None
    assert registry.get_tts(db) is None
    assert registry.llm_available(db) is False


def test_registry_heuristic_and_disabled_modes(db):
    settings_store.set_value(db, "llm_provider", "heuristic")
    db.commit()
    assert registry.get_llm(db) is None
    settings_store.set_value(db, "llm_provider", "disabled")
    db.commit()
    assert registry.get_llm(db) is None
    assert registry.llm_available(db) is False


def test_registry_builds_deepseek_provider_from_key(db, monkeypatch):
    def fake_secret(_db, key: str) -> str:
        return "test-key" if key == "deepseek_api_key" else ""

    monkeypatch.setattr(settings_store, "get_secret", fake_secret)
    provider = registry.get_llm(db)
    assert isinstance(provider, DeepSeekLLM)
    assert provider.name == "deepseek"
    assert provider.model == "deepseek-chat"
    assert registry.llm_available(db) is True


def test_registry_builds_openai_compatible_provider(db, monkeypatch):
    def fake_secret(_db, key: str) -> str:
        return ""

    monkeypatch.setattr(settings_store, "get_secret", fake_secret)
    settings_store.set_value(db, "openai_compatible_base_url", "http://127.0.0.1:11434/v1")
    settings_store.set_value(db, "openai_compatible_model", "llama3")
    db.commit()
    provider = registry.get_llm(db)
    assert isinstance(provider, OpenAICompatibleLLM)
    assert provider.name == "openai_compatible"
    assert provider.model == "llama3"


def test_registry_local_engines_only_when_explicit(db):
    settings_store.set_value(db, "stt_provider", "local")
    settings_store.set_value(db, "tts_provider", "local")
    db.commit()
    assert isinstance(registry.get_stt(db), LocalWhisperSTT)
    assert isinstance(registry.get_tts(db), LocalIndicTTS)


def test_test_provider_without_configuration(db):
    report = registry.test_provider(db, "llm")
    assert report["ok"] is False
    assert report["provider"] == "heuristic"
    assert isinstance(report["latency_ms"], int)
    assert report["sample"] is None
    stt_report = registry.test_provider(db, "stt")
    assert stt_report["ok"] is False
    assert "ElevenLabs" in stt_report["message"]
    tts_report = registry.test_provider(db, "tts")
    assert tts_report["ok"] is False
    assert "Text-to-speech" in tts_report["message"] or "text-to-speech" in tts_report["message"]


def test_test_provider_local_stt_reports_install_hint(db):
    settings_store.set_value(db, "stt_provider", "local")
    db.commit()
    report = registry.test_provider(db, "stt")
    assert report["ok"] is False
    assert "install" in report["message"].lower()


def test_test_provider_unknown_kind(db):
    report = registry.test_provider(db, "bogus")  # type: ignore[arg-type]
    assert report["ok"] is False
    assert report["provider"] == "unknown"


def test_test_provider_llm_success_with_mocked_provider(db, monkeypatch):
    class FakeLLM:
        name = "deepseek"
        model = "deepseek-chat"

        def complete(self, **kwargs) -> LLMResult:
            return LLMResult(
                text="OK", provider="deepseek", model="deepseek-chat", latency_ms=12
            )

    monkeypatch.setattr(registry, "get_llm", lambda _db, purpose="extraction": FakeLLM())
    report = registry.test_provider(db, "llm")
    assert report["ok"] is True
    assert report["provider"] == "deepseek"
    assert report["sample"] == "OK"
    assert report["latency_ms"] == 12
