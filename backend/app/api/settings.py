"""Settings, integrations, system information and locality management API.

The Settings screen is the only place the business owner edits business
identity and API credentials.  Secrets are stored encrypted (see
``services/settings_store.py``); this module never returns their value - only a
masked status.  All writes are whitelisted, type-coerced and sanity checked so
a typo in the UI cannot put the app into a broken configuration.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select
from sqlalchemy.engine import make_url

from app.config import settings
from app.db import get_engine
from app.deps import DbSession
from app.errors import ConflictError, NotFoundError, ValidationError
from app.models import Base, Locality, Property
from app.schemas.contact import LocalityCreate, LocalityRead, LocalityUpdate
from app.schemas.settings import (
    BackupResult,
    IntegrationStatus,
    ProviderTestRequest,
    ProviderTestResult,
    SecretStatus,
    SettingsResponse,
    SettingsUpdateRequest,
    SystemInfo,
)
from app.services import settings_store
from app.utils.time import LOCAL_TZ, utcnow

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["Settings"])

# Optional integrations may be built by other modules; they are imported lazily.
_PROVIDER_OPTIONS: dict[str, set[str]] = {
    "llm_provider": {"auto", "deepseek", "openai_compatible", "heuristic", "disabled"},
    "stt_provider": {"auto", "elevenlabs", "local", "disabled"},
    "tts_provider": {"auto", "elevenlabs", "local", "disabled"},
    "whatsapp_provider": {"auto", "meta", "twilio", "simulator"},
    "voice_provider": {"auto", "twilio", "simulator", "disabled"},
}
_UNIT_INTERVAL_KEYS = {
    "ai_confidence_threshold",
    "dedupe_review_threshold",
    "dedupe_auto_merge_threshold",
    "price_sanity_pct",
}
_SUPPORTED_LANGUAGES = {"en", "hi", "mr"}
_SECRET_MASK = settings_store.MASK


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _database_dialect() -> str:
    try:
        return get_engine().dialect.name
    except Exception:  # pragma: no cover - engine always available in the app
        return "unknown"


def _masked_database_url() -> str:
    try:
        url = make_url(settings.resolved_database_url)
    except Exception:  # pragma: no cover - malformed URL
        return "(unavailable)"
    if url.get_backend_name() == "sqlite":
        return f"sqlite:///{url.database}"
    return url.render_as_string(hide_password=True)


def _env_override_keys() -> list[str]:
    """Settings that are pinned by an environment variable (ops overrides)."""
    checker = getattr(settings_store, "_env_value", None)
    if not callable(checker):  # pragma: no cover - private helper always present
        return []
    keys = list(settings_store.DEFAULTS) + list(settings_store.SECRET_KEYS)
    overrides: list[str] = []
    for key in keys:
        try:
            if checker(key):
                overrides.append(key)
        except Exception:  # pragma: no cover - defensive
            continue
    return overrides


def _settings_response(db: DbSession) -> SettingsResponse:
    public = dict(settings_store.public_settings(db))
    secret_data = dict(public.pop("_secrets", {}) or {})
    integration_data = dict(public.pop("_integration_status", {}) or {})

    secrets: dict[str, SecretStatus] = {}
    for key, info in secret_data.items():
        if not isinstance(info, dict):
            continue
        secrets[key] = SecretStatus(
            label=str(info.get("label", key)),
            is_set=bool(info.get("is_set")),
            masked=str(info.get("masked", "")),
            source=str(info.get("source", "")),
            hint=str(info.get("hint", "")),
        )
    integrations: dict[str, IntegrationStatus] = {}
    for key, info in integration_data.items():
        if not isinstance(info, dict):
            continue
        integrations[key] = IntegrationStatus(
            configured=bool(info.get("configured")),
            provider=str(info.get("provider", "")),
            label=str(info.get("label", "")),
        )
    return SettingsResponse(
        values=public,
        secrets=secrets,
        integrations=integrations,
        env_overrides=_env_override_keys(),
        app_version=settings.app_version,
        database=_database_dialect(),
    )


def _coerce_setting(key: str, value: Any) -> Any:
    """Type-coerce a setting to the type of its default and sanity check it."""
    default = settings_store.DEFAULTS[key]
    if isinstance(default, bool):
        if isinstance(value, bool):
            coerced = value
        elif isinstance(value, (int, float)):
            coerced = bool(value)
        else:
            text = str(value).strip().lower()
            if text in {"1", "true", "yes", "on", "y"}:
                coerced = True
            elif text in {"0", "false", "no", "off", "n"}:
                coerced = False
            else:
                raise ValidationError(f"'{key}' must be true or false.")
    elif isinstance(default, int) and not isinstance(default, bool):
        try:
            coerced = int(float(str(value).strip()))
        except (TypeError, ValueError):
            raise ValidationError(f"'{key}' must be a whole number.") from None
    elif isinstance(default, float):
        try:
            coerced = float(str(value).strip())
        except (TypeError, ValueError):
            raise ValidationError(f"'{key}' must be a number.") from None
    elif isinstance(default, list):
        if isinstance(value, (list, tuple, set)):
            items = [str(item).strip() for item in value if str(item).strip()]
        elif isinstance(value, str):
            items = [part.strip() for part in value.replace(";", ",").split(",") if part.strip()]
        else:
            raise ValidationError(f"'{key}' must be a list of values.")
        coerced = items
    else:
        if value is None:
            coerced = ""
        elif isinstance(value, (dict, list)):
            raise ValidationError(f"'{key}' must be plain text.")
        else:
            coerced = str(value).strip()

    if key in _PROVIDER_OPTIONS and coerced not in _PROVIDER_OPTIONS[key]:
        options = ", ".join(sorted(_PROVIDER_OPTIONS[key]))
        raise ValidationError(f"'{key}' must be one of: {options}.")
    if key in _UNIT_INTERVAL_KEYS and not 0.0 <= float(coerced) <= 1.0:
        raise ValidationError(f"'{key}' must be between 0 and 1.")
    if key == "match_min_score" and not 0.0 <= float(coerced) <= 100.0:
        raise ValidationError("'match_min_score' must be between 0 and 100.")
    if key == "auto_archive_stale_days" and int(coerced) < 0:
        raise ValidationError("'auto_archive_stale_days' cannot be negative.")
    if key == "default_language" and coerced not in _SUPPORTED_LANGUAGES:
        raise ValidationError("'default_language' must be one of: en, hi, mr.")
    if key == "reply_languages":
        unsupported = [item for item in coerced if item not in _SUPPORTED_LANGUAGES]
        if unsupported:
            raise ValidationError(
                f"'reply_languages' contains unsupported language(s): {', '.join(unsupported)}."
            )
        if not coerced:
            raise ValidationError("'reply_languages' cannot be empty.")
    if key == "business_name" and not str(coerced).strip():
        raise ValidationError("'business_name' cannot be empty.")
    return coerced


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------


@router.get("", response_model=SettingsResponse)
def get_settings(db: DbSession) -> SettingsResponse:
    """All settings + masked secrets + integration readiness."""
    return _settings_response(db)


@router.put("", response_model=SettingsResponse)
def update_settings(payload: SettingsUpdateRequest, db: DbSession) -> SettingsResponse:
    """Whitelisted, type-coerced settings update (secrets are write-only)."""
    known_keys = set(settings_store.DEFAULTS) | set(settings_store.SECRET_KEYS)
    unknown = sorted(set(payload.values) - known_keys)
    if unknown:
        raise ValidationError(
            "Unknown setting(s): " + ", ".join(unknown) + ". Only settings listed in "
            "GET /api/settings can be changed.",
            details={"unknown": unknown},
        )
    secret_values = sorted(set(payload.secrets) - set(settings_store.SECRET_KEYS))
    if secret_values:
        raise ValidationError(
            "Unknown secret(s): " + ", ".join(secret_values) + ".",
            details={"unknown": secret_values},
        )
    clear_values = sorted(set(payload.clear_secrets) - set(settings_store.SECRET_KEYS))
    if clear_values:
        raise ValidationError(
            "Unknown secret(s): " + ", ".join(clear_values) + ".",
            details={"unknown": clear_values},
        )

    # Validate everything first so a bad value cannot leave a half-applied update.
    normalised: dict[str, Any] = {}
    for key, value in payload.values.items():
        if key in settings_store.SECRET_KEYS:
            raise ValidationError(
                f"'{key}' is a secret: send it in 'secrets' so it is stored encrypted."
            )
        normalised[key] = _coerce_setting(key, value)

    secret_updates: dict[str, str] = {}
    for key, value in payload.secrets.items():
        text = str(value or "").strip()
        if not text or text == _SECRET_MASK or set(text) == {"*"}:
            continue  # the UI sent back the mask: keep the stored secret untouched
        secret_updates[key] = text

    try:
        for key, value in normalised.items():
            settings_store.set_value(db, key, value)
        for key, value in secret_updates.items():
            settings_store.set_value(db, key, value, is_secret=True)
        for key in payload.clear_secrets:
            settings_store.delete_value(db, key)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _settings_response(db)


@router.post("/test", response_model=ProviderTestResult)
def test_provider(payload: ProviderTestRequest, db: DbSession) -> ProviderTestResult:
    """Run a tiny live check of one integration (llm / stt / tts / whatsapp)."""
    kind = (payload.kind or "").strip().lower()
    if kind not in {"llm", "stt", "tts", "whatsapp"}:
        raise ValidationError("kind must be one of: llm, stt, tts, whatsapp.")
    try:
        if kind == "whatsapp":
            from app.services.messaging import registry as messaging_registry

            result = messaging_registry.test_provider(db)
        else:
            from app.services.ai import registry as ai_registry

            result = ai_registry.test_provider(db, kind)  # type: ignore[arg-type]
    except ImportError as exc:
        return ProviderTestResult(
            ok=False,
            kind=kind,
            provider=None,
            message=f"That integration is not available in this build ({exc}).",
        )
    except Exception as exc:  # pragma: no cover - providers must never crash Settings
        logger.warning("Provider test failed", exc_info=True)
        return ProviderTestResult(
            ok=False, kind=kind, provider=None, message=f"Provider test failed: {str(exc)[:400]}"
        )
    data: dict[str, Any] = dict(result or {})
    details = {
        key: value
        for key, value in data.items()
        if key not in {"ok", "provider", "message", "latency_ms", "sample"}
    }
    return ProviderTestResult(
        ok=bool(data.get("ok")),
        kind=kind,
        provider=data.get("provider"),
        message=str(data.get("message") or ""),
        latency_ms=data.get("latency_ms"),
        sample=data.get("sample"),
        details=details or None,
    )


# ---------------------------------------------------------------------------
# system info / backup
# ---------------------------------------------------------------------------


@router.get("/system", response_model=SystemInfo)
def system_info(db: DbSession) -> SystemInfo:
    """Version, database, data directories, row counts and free disk space."""
    tables: dict[str, int] = {}
    for table_name, table in Base.metadata.tables.items():
        try:
            tables[table_name] = int(
                db.execute(select(func.count()).select_from(table)).scalar_one() or 0
            )
        except Exception:  # pragma: no cover - a missing table must not break the page
            continue
    disk_free_mb: float | None = None
    try:
        disk_free_mb = round(shutil.disk_usage(str(settings.data_dir)).free / (1024 * 1024), 1)
    except OSError:  # pragma: no cover - unusual filesystem
        disk_free_mb = None
    return SystemInfo(
        app_version=settings.app_version,
        environment=settings.environment,
        database_dialect=_database_dialect(),
        database_url_masked=_masked_database_url(),
        data_dir=str(settings.data_dir),
        media_dir=str(settings.media_dir),
        tables=tables,
        disk_free_mb=disk_free_mb,
        python_version=platform.python_version(),
    )


@router.post("/backup", response_model=BackupResult)
def backup_database() -> BackupResult:
    """Back up the database into ``data/backups`` (SQLite copy or ``pg_dump``)."""
    settings.ensure_dirs()
    stamp = datetime.now(LOCAL_TZ).strftime("%Y%m%d-%H%M%S")
    try:
        url = make_url(settings.resolved_database_url)
    except Exception as exc:
        return BackupResult(ok=False, message=f"Could not read the database URL: {exc}")
    try:
        if url.get_backend_name() == "sqlite":
            database_path = Path(url.database) if url.database else None
            if database_path is None or not database_path.exists():
                return BackupResult(ok=False, message="SQLite database file was not found.")
            target = settings.backup_dir / f"mpk-backup-{stamp}.sqlite3"
            try:
                with get_engine().connect() as connection:
                    connection.exec_driver_sql("PRAGMA wal_checkpoint(FULL)")
                    connection.commit()
            except Exception:  # pragma: no cover - checkpoint is best effort
                logger.warning("SQLite WAL checkpoint before backup failed", exc_info=True)
            shutil.copy2(database_path, target)
            return BackupResult(
                ok=True,
                path=str(target),
                bytes=target.stat().st_size,
                message="SQLite database copied into data/backups.",
            )
        if url.get_backend_name() == "postgresql":
            pg_dump = shutil.which("pg_dump")
            if not pg_dump:
                return BackupResult(
                    ok=False,
                    message=(
                        "pg_dump was not found on PATH. Install the PostgreSQL client tools "
                        "or back up the database with your normal server tooling."
                    ),
                )
            target = settings.backup_dir / f"mpk-backup-{stamp}.dump"
            command = [
                pg_dump,
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                f"--file={target}",
                f"--dbname={url.database}",
            ]
            if url.host:
                command.append(f"--host={url.host}")
            if url.port:
                command.append(f"--port={url.port}")
            if url.username:
                command.append(f"--username={url.username}")
            environment = os.environ.copy()
            if url.password:
                environment["PGPASSWORD"] = url.password
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=300,
                env=environment,
                check=False,
            )
            if result.returncode != 0:
                return BackupResult(
                    ok=False,
                    message=f"pg_dump failed: {(result.stderr or result.stdout).strip()[:400]}",
                )
            return BackupResult(
                ok=True,
                path=str(target),
                bytes=target.stat().st_size,
                message="PostgreSQL backup created with pg_dump.",
            )
        return BackupResult(
            ok=False,
            message=f"Backups are not supported for the '{url.get_backend_name()}' database.",
        )
    except subprocess.TimeoutExpired:
        return BackupResult(ok=False, message="pg_dump timed out after 5 minutes.")
    except Exception as exc:  # pragma: no cover - filesystem / pg_dump failure
        logger.warning("Database backup failed", exc_info=True)
        return BackupResult(ok=False, message=f"Backup failed: {str(exc)[:400]}")


# ---------------------------------------------------------------------------
# localities
# ---------------------------------------------------------------------------


def _locality_norm(name: str) -> str:
    return " ".join(str(name).strip().lower().replace("-", " ").split())


def _get_locality(db: DbSession, locality_id: int) -> Locality:
    locality = db.get(Locality, locality_id)
    if locality is None:
        raise NotFoundError(f"Locality {locality_id} was not found.")
    return locality


def _validate_ppsf(ppsf_min: float | None, ppsf_max: float | None) -> None:
    if ppsf_min is not None and ppsf_max is not None and ppsf_min > ppsf_max:
        raise ValidationError("ppsf_min cannot be greater than ppsf_max.")


@router.get("/localities", response_model=list[LocalityRead])
def list_localities(
    db: DbSession,
    city: str | None = Query(None, description="Filter by city"),
    q: str | None = Query(None, description="Search locality name"),
    active_only: bool = Query(False),
) -> list[LocalityRead]:
    stmt = select(Locality)
    if city:
        stmt = stmt.where(func.lower(Locality.city) == city.strip().lower())
    if q:
        term = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(func.lower(Locality.name).like(term), func.lower(Locality.name_norm).like(term))
        )
    if active_only:
        stmt = stmt.where(Locality.is_active.is_(True))
    rows = db.execute(stmt.order_by(Locality.name.asc())).scalars().all()
    return [LocalityRead.model_validate(row) for row in rows]


@router.post("/localities", response_model=LocalityRead, status_code=201)
def create_locality(payload: LocalityCreate, db: DbSession) -> LocalityRead:
    name = payload.name.strip()
    if len(name) < 2:
        raise ValidationError("Locality name is too short.")
    city = (payload.city or "Pune").strip() or "Pune"
    normalized = _locality_norm(name)
    existing = (
        db.execute(
            select(Locality).where(
                func.lower(Locality.city) == city.lower(),
                Locality.name_norm == normalized,
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        raise ConflictError(f"Locality '{name}' already exists in {city}.")
    _validate_ppsf(payload.ppsf_min, payload.ppsf_max)
    locality = Locality(
        city=city,
        name=name,
        name_norm=normalized,
        aliases=[alias.strip() for alias in payload.aliases if alias and alias.strip()],
        pincode=payload.pincode,
        zone=payload.zone,
        ppsf_min=payload.ppsf_min,
        ppsf_max=payload.ppsf_max,
        is_active=True,
    )
    db.add(locality)
    db.commit()
    db.refresh(locality)
    return LocalityRead.model_validate(locality)


@router.patch("/localities/{locality_id}", response_model=LocalityRead)
def update_locality(locality_id: int, payload: LocalityUpdate, db: DbSession) -> LocalityRead:
    locality = _get_locality(db, locality_id)
    data = payload.model_dump(exclude_unset=True)
    ppsf_min = data.get("ppsf_min", locality.ppsf_min)
    ppsf_max = data.get("ppsf_max", locality.ppsf_max)
    _validate_ppsf(ppsf_min, ppsf_max)
    for key, value in data.items():
        if key == "aliases" and value is not None:
            value = [alias.strip() for alias in value if alias and alias.strip()]
        setattr(locality, key, value)
    locality.updated_at = utcnow()
    db.commit()
    db.refresh(locality)
    return LocalityRead.model_validate(locality)


@router.delete("/localities/{locality_id}", response_model=LocalityRead)
def delete_locality(locality_id: int, db: DbSession) -> LocalityRead:
    """Delete a locality; if listings use it, deactivate it instead."""
    locality = _get_locality(db, locality_id)
    snapshot = LocalityRead.model_validate(locality)
    referenced = int(
        db.execute(
            select(func.count(Property.id)).where(
                or_(
                    Property.locality_id == locality.id,
                    Property.locality_norm == locality.name_norm,
                )
            )
        ).scalar_one()
        or 0
    )
    if referenced:
        locality.is_active = False
        locality.updated_at = utcnow()
        db.commit()
        snapshot.is_active = False
        return snapshot
    db.delete(locality)
    db.commit()
    return snapshot
