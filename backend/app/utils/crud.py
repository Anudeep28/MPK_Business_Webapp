"""Query helpers shared by every list endpoint."""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.errors import ValidationError


def paginate(db: Session, stmt: Select, page: int, page_size: int) -> tuple[list[Any], int, int]:
    """Return (items, total, pages) applying limit/offset."""
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 25), 200))
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = int(db.execute(count_stmt).scalar_one() or 0)
    items = list(db.execute(stmt.limit(page_size).offset((page - 1) * page_size)).scalars().all())
    pages = math.ceil(total / page_size) if page_size else 0
    return items, total, pages


def apply_sort(
    stmt: Select,
    sort: str | None,
    allowed: dict[str, Any],
    default: str = "-created_at",
) -> Select:
    """Apply ``field`` / ``-field`` sorting with an allow-list."""
    raw = (sort or default).strip()
    if not raw:
        raw = default
    descending = raw.startswith("-")
    field = raw.lstrip("+-")
    column = allowed.get(field)
    if column is None:
        column = allowed.get(default.lstrip("+-"))
        if column is None:
            return stmt
        return stmt.order_by(column.desc() if default.startswith("-") else column.asc())
    return stmt.order_by(column.desc() if descending else column.asc())


def require_positive(value: int | float | None, field: str) -> None:
    if value is not None and value < 0:
        raise ValidationError(f"{field} cannot be negative")
