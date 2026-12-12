"""Application configuration.

Infrastructure-level settings only (paths, database, server).  Business and
integration settings (API keys, business identity, AI toggles) are stored in
the database and edited from the Settings screen so the business owner never
has to touch a config file.

Environment variables / `.env` values always win over database settings, which
makes it possible for an IT admin to pin a value in production.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

# Pydantic Settings only maps the fields it declares; integration credentials in
# .env (DeepSeek/ElevenLabs/Meta/Twilio) are read directly from the process
# environment by ``services.settings_store``.  Load .env into os.environ here so
# both mechanisms see the same values.  Real environment variables win.
try:  # pragma: no cover - trivial import guard
    from dotenv import load_dotenv

    for _env_file in (REPO_ROOT / ".env", BACKEND_DIR / ".env"):
        if _env_file.exists():
            load_dotenv(_env_file, override=False)
except ImportError:  # dotenv ships with pydantic-settings, but never fail hard
    pass


def _sanitize_certificate_env() -> None:
    """Drop CA-bundle variables that point at missing files.

    Some Windows machines keep a stale user-level ``SSL_CERT_FILE`` from an old
    virtualenv; OpenSSL then fails every outbound HTTPS call with
    ``[Errno 2] No such file or directory``.  The AI/messaging clients rely on
    httpx's bundled CA store, so removing the broken override is the safe fix.
    """
    for name in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"):
        value = os.environ.get(name)
        if value and not Path(value).exists():
            os.environ.pop(name, None)


_sanitize_certificate_env()


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        env_prefix="MPK_",
    )

    # --- identity -----------------------------------------------------
    app_name: str = "MPK Property Desk"
    app_version: str = "0.1.0"
    environment: str = "development"  # development | production | test

    # --- server -------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = 8787
    timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    # Comma separated list. In production the backend serves the built SPA
    # from the same origin, so CORS is only needed for `vite dev`.
    allow_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # --- storage ------------------------------------------------------
    data_dir: Path = REPO_ROOT / "data"
    database_url: str = ""  # empty -> sqlite under data_dir
    # Optional dedicated read-only connection used by Text-to-SQL.
    database_readonly_url: str = ""
    db_echo: bool = False

    # --- behaviour ----------------------------------------------------
    seed_demo_data: bool = True
    allow_simulator: bool = True
    auto_create_schema: bool = True
    public_base_url: str = ""
    # Shared secret for webhook signing fallbacks / external API access.
    # Empty means "loopback only" for the simulator endpoints.
    access_token: str = ""
    # Max rows returned by the Text-to-SQL / query endpoints.
    query_max_rows: int = 500
    api_page_size_max: int = 200

    # --- files --------------------------------------------------------
    max_upload_mb: int = 25

    # --- derived paths ------------------------------------------------
    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def export_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def backup_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def secret_key_file(self) -> Path:
        return self.data_dir / ".secret.key"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        sqlite_path = (self.data_dir / "mpk.sqlite3").resolve()
        return f"sqlite:///{sqlite_path.as_posix()}"

    @property
    def is_sqlite(self) -> bool:
        return self.resolved_database_url.startswith("sqlite")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allow_origins.split(",") if o.strip()]

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.media_dir,
            self.export_dir,
            self.backup_dir,
            self.log_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings


# Convenience alias used across modules.
settings = get_settings()


def env_flag(name: str, default: bool = False) -> bool:
    """Read a raw boolean environment flag without the MPK_ prefix."""
    return _bool(os.environ.get(name), default)
