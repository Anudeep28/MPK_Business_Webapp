"""Import schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.schemas.common import ORMModel


class ImportSummary(BaseModel):
    batch_id: int
    kind: str
    status: str
    total_rows: int = 0
    created_rows: int = 0
    updated_rows: int = 0
    skipped_rows: int = 0
    error_rows: int = 0
    errors: list[dict] = []
    message: str = ""


class ImportBatchRead(ORMModel):
    id: int
    kind: str
    filename: str | None = None
    status: str
    total_rows: int = 0
    created_rows: int = 0
    updated_rows: int = 0
    skipped_rows: int = 0
    error_rows: int = 0
    errors: list | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None


class ImportKindInfo(BaseModel):
    kind: str
    label: str
    description: str
    template_columns: list[str] = []
