"""Follow-up task schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class TaskRead(ORMModel):
    id: int
    title: str
    notes: str | None = None
    status: str = "open"
    priority: str = "medium"
    due_at: datetime | None = None
    completed_at: datetime | None = None
    contact_id: int | None = None
    property_id: int | None = None
    requirement_id: int | None = None
    contact_name: str | None = None
    created_at: datetime | None = None


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    notes: str | None = None
    priority: str = "medium"
    due_at: datetime | None = None
    contact_id: int | None = None
    property_id: int | None = None
    requirement_id: int | None = None


class TaskUpdate(BaseModel):
    title: str | None = None
    notes: str | None = None
    status: str | None = None
    priority: str | None = None
    due_at: datetime | None = None
