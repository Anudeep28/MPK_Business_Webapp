"""Time helpers (the business runs on Asia/Kolkata)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.config import settings

LOCAL_TZ = ZoneInfo(settings.timezone)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def local_now() -> datetime:
    return datetime.now(LOCAL_TZ)


def to_local(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(LOCAL_TZ)


def day_bounds(days_ago: int = 0) -> tuple[datetime, datetime]:
    """UTC bounds for a local calendar day (used by dashboard charts)."""
    start_local = local_now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def start_of_today_utc() -> datetime:
    return day_bounds(0)[0]


def days_ago_utc(days: int) -> datetime:
    return utcnow() - timedelta(days=days)
