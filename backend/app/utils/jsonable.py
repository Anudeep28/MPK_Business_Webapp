"""JSON-safe conversion + change helpers used by audit logging and endpoints."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import inspect


def to_jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v) for v in value]
    return str(value)


def model_to_dict(instance: Any, *, exclude: set[str] | None = None) -> dict[str, Any]:
    """Column values of a SQLAlchemy instance as a JSON-safe dict."""
    exclude = exclude or set()
    mapper = inspect(instance).mapper
    data: dict[str, Any] = {}
    for column in mapper.columns:
        key = column.key
        if key in exclude:
            continue
        data[key] = to_jsonable(getattr(instance, key, None))
    return data


def diff_dict(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, Any]:
    before = before or {}
    after = after or {}
    changes: dict[str, Any] = {}
    for key in set(before) | set(after):
        if key in {"updated_at", "created_at"}:
            continue
        if before.get(key) != after.get(key):
            changes[key] = {"from": before.get(key), "to": after.get(key)}
    return changes


def dumps(value: Any) -> str:
    return json.dumps(to_jsonable(value), ensure_ascii=False, separators=(",", ":"))
