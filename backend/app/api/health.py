"""Health / readiness endpoint."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import select

from app.config import settings
from app.db import db_health
from app.deps import DbSession
from app.models.ops import AppSetting
from app.schemas.common import HealthResponse
from app.services import settings_store

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health(db: DbSession) -> HealthResponse:
    demo_row = db.execute(
        select(AppSetting).where(AppSetting.key == "demo_mode")
    ).scalar_one_or_none()
    demo = bool(demo_row and demo_row.value == "true")
    integrations = settings_store.integration_status(db)
    ai_mode = integrations["llm"].get("provider", "heuristic")
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        database=db_health(),
        ai_mode=str(ai_mode),
        time=settings_store.__dict__.get("_now")() if False else __import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        demo_data=demo,
    )
