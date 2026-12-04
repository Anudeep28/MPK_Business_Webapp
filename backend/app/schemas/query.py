"""Text-to-SQL ("Ask your data") schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    max_rows: int = Field(200, ge=1, le=2000)
    save: bool = False
    name: str | None = None


class QueryColumn(BaseModel):
    name: str
    type: str | None = None


class AskResponse(BaseModel):
    question: str
    sql: str
    explanation: str | None = None
    columns: list[QueryColumn] = []
    rows: list[dict[str, Any]] = []
    row_count: int = 0
    truncated: bool = False
    duration_ms: int = 0
    log_id: int | None = None
    provider: str | None = None
    chart_hint: str | None = None  # table | bar | line | pie | number
    warnings: list[str] = []
    blocked_reason: str | None = None


class WritePlanRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)


class WriteOperation(BaseModel):
    op: str  # insert | update | delete
    entity: str  # property | requirement | contact
    id: int | None = None
    values: dict[str, Any] = Field(default_factory=dict)


class WritePlanPreview(BaseModel):
    preview_id: int
    question: str
    plan: list[WriteOperation] = []
    preview_rows: list[dict[str, Any]] = []
    summary: str
    warnings: list[str] = []
    requires_confirmation: bool = True
    expires_at: datetime | None = None


class WriteConfirmRequest(BaseModel):
    preview_id: int


class WriteApplyResult(BaseModel):
    ok: bool
    applied: int
    results: list[dict[str, Any]] = []
    message: str = ""
    log_id: int | None = None


class SqlQueryLogRead(ORMModel):
    id: int
    question: str
    sql_text: str | None = None
    mode: str
    status: str
    row_count: int | None = None
    duration_ms: int | None = None
    error: str | None = None
    explanation: str | None = None
    created_at: datetime | None = None


class SavedQueryRead(ORMModel):
    id: int
    name: str
    question: str | None = None
    sql_text: str
    chart: str | None = None
    created_at: datetime | None = None


class SavedQueryCreate(BaseModel):
    name: str
    question: str | None = None
    sql_text: str
    chart: str | None = None


class SchemaTable(BaseModel):
    name: str
    description: str | None = None
    columns: list[dict[str, str]] = []


class SchemaCatalogResponse(BaseModel):
    tables: list[SchemaTable] = []
    examples: list[dict[str, str]] = []
