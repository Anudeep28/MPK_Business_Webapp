"""Settings / integration schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SecretStatus(BaseModel):
    label: str
    is_set: bool = False
    masked: str = ""
    source: str = ""
    hint: str = ""


class IntegrationStatus(BaseModel):
    configured: bool = False
    provider: str = ""
    label: str = ""


class SettingsResponse(BaseModel):
    values: dict[str, Any] = {}
    secrets: dict[str, SecretStatus] = {}
    integrations: dict[str, IntegrationStatus] = {}
    env_overrides: list[str] = []
    app_version: str = ""
    database: str = ""


class SettingsUpdateRequest(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, str] = Field(default_factory=dict)
    clear_secrets: list[str] = Field(default_factory=list)


class ProviderTestRequest(BaseModel):
    kind: str = "llm"  # llm | stt | tts | whatsapp


class ProviderTestResult(BaseModel):
    ok: bool
    kind: str
    provider: str | None = None
    message: str = ""
    latency_ms: int | None = None
    sample: str | None = None
    details: dict[str, Any] | None = None


class BackupResult(BaseModel):
    ok: bool
    path: str | None = None
    bytes: int | None = None
    message: str = ""


class SystemInfo(BaseModel):
    app_version: str
    environment: str
    database_dialect: str
    database_url_masked: str
    data_dir: str
    media_dir: str
    tables: dict[str, int] = {}
    disk_free_mb: float | None = None
    python_version: str = ""
