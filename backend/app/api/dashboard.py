"""Dashboard summary endpoint.

The heavy lifting lives in ``app.services.quality.build_dashboard`` (owned by
the data-engineering module).  This router keeps a defensive fallback so the
home screen still renders while that module is unavailable.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter
from sqlalchemy import func, select

from app.deps import DbSession
from app.models import Call, Contact, Message, Property, Requirement
from app.schemas.common import NamedCount
from app.schemas.dashboard import DashboardSummary, Kpi
from app.schemas.quality import QualitySnapshot
from app.utils.time import start_of_today_utc

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])
logger = logging.getLogger(__name__)


@router.get("/summary", response_model=DashboardSummary)
def dashboard_summary(db: DbSession) -> DashboardSummary:
    try:
        from app.services.quality import build_dashboard

        return build_dashboard(db)
    except Exception:  # pragma: no cover - resilience while modules load
        logger.warning("Dashboard aggregation unavailable, using fallback", exc_info=True)

    active = db.scalar(
        select(func.count(Property.id)).where(Property.deleted_at.is_(None), Property.status == "active")
    ) or 0
    requirements = db.scalar(
        select(func.count(Requirement.id)).where(Requirement.deleted_at.is_(None))
    ) or 0
    contacts = db.scalar(select(func.count(Contact.id)).where(Contact.merged_into_id.is_(None))) or 0
    messages_today = db.scalar(
        select(func.count(Message.id)).where(Message.created_at >= start_of_today_utc())
    ) or 0
    calls_today = db.scalar(select(func.count(Call.id)).where(Call.created_at >= start_of_today_utc())) or 0
    return DashboardSummary(
        kpis=[
            Kpi(key="active_listings", label="Active listings", value=active, tone="positive"),
            Kpi(key="requirements", label="Buyer requirements", value=requirements),
            Kpi(key="contacts", label="Contacts", value=contacts),
            Kpi(key="messages_today", label="Messages today", value=messages_today),
            Kpi(key="calls_today", label="Calls today", value=calls_today),
        ],
        quality=QualitySnapshot(),
        generated_at=datetime.now(timezone.utc),
    )
