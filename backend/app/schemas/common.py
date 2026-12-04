"""Shared API schemas: paging, errors, health."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    page_size: int = 25
    pages: int = 0


class OkResponse(BaseModel):
    ok: bool = True
    message: str = "Done"


class IdResponse(BaseModel):
    id: int


class ErrorBody(BaseModel):
    code: str
    message: str
    details: Any | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class HealthResponse(BaseModel):
    status: str = "ok"
    app: str
    version: str
    environment: str
    database: dict
    ai_mode: str
    time: datetime
    demo_data: bool = False


class TimeSeriesPoint(BaseModel):
    label: str
    value: float


class NamedCount(BaseModel):
    name: str
    count: int
    value: float | None = None


class PipelineError(BaseModel):
    code: str
    message: str
    details: dict | None = None


class TagRef(BaseModel):
    id: int
    label: str


class Pagination(BaseModel):
    page: int = Field(1, ge=1)
    page_size: int = Field(25, ge=1, le=200)
