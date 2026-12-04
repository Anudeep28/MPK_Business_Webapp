"""Read-only Text-to-SQL execution for "Ask your data".

Pipeline for one question::

    question -> generate_sql() -> safety.validate_read_sql() -> read-only session

The request's normal database session is only used to write the
``sql_query_log`` audit row; the query itself runs in a dedicated session from
:func:`app.db.read_only_session` (SET TRANSACTION READ ONLY on PostgreSQL /
``PRAGMA query_only`` on SQLite) with an 8 second statement timeout on
PostgreSQL.

Error policy (kept consistent everywhere): a bad question is **never** a 500
and never a 400.  ``ask()`` always returns an ``AskResponse``; when the query
could not be generated, was blocked by the guardrails or failed at the
database, the response carries ``blocked_reason`` and an explanatory warning
while the attempt is logged with status ``blocked`` or ``error``.  The HTTP
endpoint therefore returns HTTP 200 with a friendly answer (or a 400 only for
schema-invalid request bodies).
"""

from __future__ import annotations

import csv
import io
import logging
import re
import time
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db import read_only_session
from app.errors import NotFoundError, SQLGuardrailError, ValidationError
from app.models.ops import SavedQuery, SqlQueryLog
from app.schemas.common import Page
from app.schemas.query import AskResponse, QueryColumn, SavedQueryRead, SqlQueryLogRead
from app.services.textsql import generator
from app.services.textsql.safety import validate_read_sql
from app.utils.jsonable import to_jsonable

logger = logging.getLogger(__name__)

DEFAULT_MAX_ROWS = 200
MAX_ROWS = 2000
STATEMENT_TIMEOUT_MS = 8000
_CSV_EXPORT_MAX_ROWS = 2000

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}")

_CATEGORICAL_COLUMNS = {
    "transaction_type",
    "status",
    "kind",
    "property_type",
    "direction",
    "intent",
    "locality",
    "zone",
    "severity",
    "priority",
    "channel",
    "roles",
}


def _clamp_max_rows(max_rows: int | None) -> int:
    try:
        value = int(max_rows or DEFAULT_MAX_ROWS)
    except (TypeError, ValueError):
        value = DEFAULT_MAX_ROWS
    return max(1, min(value, MAX_ROWS))


def _log_query(
    db: Session,
    *,
    question: str,
    sql_text: str | None,
    status: str,
    row_count: int | None = None,
    duration_ms: int | None = None,
    error: str | None = None,
    explanation: str | None = None,
    params: dict[str, Any] | None = None,
    mode: str = "read",
    confirmed: bool = False,
) -> SqlQueryLog:
    entry = SqlQueryLog(
        question=question,
        sql_text=sql_text,
        mode=mode,
        status=status,
        row_count=row_count,
        duration_ms=duration_ms,
        error=error,
        explanation=explanation,
        params=to_jsonable(params) if params is not None else None,
        confirmed=confirmed,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def _blocked_response(
    db: Session,
    *,
    question: str,
    sql: str | None,
    reason: str,
    provider: str | None = None,
    warnings: list[str] | None = None,
    duration_ms: int = 0,
    status: str = "blocked",
) -> AskResponse:
    log = _log_query(
        db,
        question=question,
        sql_text=sql,
        status=status,
        duration_ms=duration_ms,
        error=reason,
        params={"provider": provider, "warnings": warnings or []},
    )
    return AskResponse(
        question=question,
        sql=sql or "",
        row_count=0,
        duration_ms=duration_ms,
        log_id=log.id,
        provider=provider,
        warnings=list(warnings or []),
        blocked_reason=reason,
    )


def _infer_column_type(name: str, values: list[Any]) -> str | None:
    for value in values:
        if value is None:
            continue
        if isinstance(value, bool):
            return "boolean"
        if isinstance(value, int):
            return "integer"
        if isinstance(value, float):
            return "number"
        if isinstance(value, datetime):
            return "datetime"
        if isinstance(value, date):
            return "date"
        if isinstance(value, (dict, list)):
            return "json"
        if isinstance(value, bytes):
            return "text"
        if isinstance(value, str):
            if _DATETIME_RE.match(value):
                return "datetime"
            if _DATE_ONLY_RE.match(value):
                return "date"
            return "text"
        return "text"
    if name.endswith("_at"):
        return "datetime"
    if name.endswith("_date") or name.endswith("_by"):
        return "date"
    return None


def _chart_hint(columns: list[QueryColumn], rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "table"
    numeric = {"integer", "number"}
    if len(rows) == 1 and len(columns) >= 1:
        if len(columns) == 1 and columns[0].type not in numeric:
            return "table"
        return "number"
    if len(columns) == 2:
        first, second = columns
        if second.type in numeric and first.type in {"text", "datetime", "date"}:
            if first.type in {"datetime", "date"}:
                return "line"
            if first.name.lower() in _CATEGORICAL_COLUMNS and len(rows) <= 8:
                return "pie"
            return "bar"
    if (
        len(columns) >= 2
        and columns[0].type in {"datetime", "date"}
        and any(column.type in numeric for column in columns[1:])
    ):
        return "line"
    return "table"


def _execute_read(sql: str, max_rows: int) -> tuple[list[QueryColumn], list[dict[str, Any]], bool]:
    """Run validated SQL in the read-only session and return typed rows."""
    with read_only_session() as session:
        dialect = session.get_bind().dialect.name
        try:
            if dialect == "postgresql":
                try:
                    session.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
                except Exception:  # pragma: no cover - timeout setting is best effort
                    logger.warning("Could not set statement_timeout", exc_info=True)
            result = session.execute(text(sql))
            column_names = [str(name) for name in result.keys()]
            raw_rows = result.fetchmany(max_rows + 1)
            truncated = len(raw_rows) > max_rows
            if truncated:
                raw_rows = raw_rows[:max_rows]
        finally:
            if dialect == "sqlite":
                # ``db.read_only_session`` sets ``PRAGMA query_only`` on a pooled
                # connection; clear it before the connection goes back to the pool
                # so normal request sessions can still write to the same SQLite DB.
                try:
                    session.execute(text("PRAGMA query_only = OFF"))
                except Exception:  # pragma: no cover - defensive
                    logger.warning("Could not reset SQLite query_only pragma", exc_info=True)

    records = [{str(key): to_jsonable(value) for key, value in row._mapping.items()} for row in raw_rows]
    columns: list[QueryColumn] = []
    for index, name in enumerate(column_names):
        values = [record.get(name) for record in records]
        columns.append(QueryColumn(name=name, type=_infer_column_type(name, values)))
    return columns, records, truncated


def ask(db: Session, question: str, *, max_rows: int | None = DEFAULT_MAX_ROWS) -> AskResponse:
    """Answer an owner question with validated, read-only, generated SQL."""
    started = time.perf_counter()
    question = (question or "").strip()
    limit = _clamp_max_rows(max_rows)

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    if len(question) < 2:
        return _blocked_response(
            db,
            question=question,
            sql=None,
            reason="Please type a full question, for example: 'How many active listings are there?'",
            provider="heuristic",
            duration_ms=elapsed(),
        )

    if generator.looks_like_write_intent(question):
        return _blocked_response(
            db,
            question=question,
            sql=None,
            reason=(
                "That sounds like a data change. This box only reads data. Use the "
                "'Preview changes' flow - nothing is written until you confirm the preview."
            ),
            provider="heuristic",
            warnings=["Read questions cannot modify data."],
            duration_ms=elapsed(),
        )

    generated = generator.generate_sql(db, question)
    if generated is None:
        return _blocked_response(
            db,
            question=question,
            sql=None,
            reason=(
                "I could not understand that question yet. Try asking about listing counts, "
                "prices per locality, requirements, matches, calls, messages or pending "
                "reviews - or configure an AI key in Settings for free-form questions."
            ),
            provider="heuristic",
            duration_ms=elapsed(),
        )

    try:
        safe_sql, validation_warnings = validate_read_sql(generated.sql, max_rows=limit)
    except SQLGuardrailError as exc:
        return _blocked_response(
            db,
            question=question,
            sql=generated.sql,
            reason=exc.message,
            provider=generated.provider,
            warnings=[*generated.warnings, *([exc.message] if exc.message else [])],
            duration_ms=elapsed(),
        )

    warnings = [*generated.warnings, *validation_warnings]
    try:
        columns, rows, truncated = _execute_read(safe_sql, limit)
    except Exception as exc:
        logger.warning("Generated SQL failed on the database: %s", exc)
        technical = str(exc).splitlines()[0][:300] if str(exc) else type(exc).__name__
        return _blocked_response(
            db,
            question=question,
            sql=safe_sql,
            reason=(
                "The generated query could not run against the database, so no data was "
                "returned. Try rephrasing the question."
            ),
            provider=generated.provider,
            warnings=[*warnings, f"Database error: {technical}"],
            duration_ms=elapsed(),
            status="error",
        )

    duration_ms = elapsed()
    if truncated:
        warnings.append(f"Showing the first {limit} rows. Ask a more specific question to narrow it down.")
    chart_hint = _chart_hint(columns, rows)
    explanation = generated.explanation or f"Generated from the database: {question}"
    log = _log_query(
        db,
        question=question,
        sql_text=safe_sql,
        status="ok",
        row_count=len(rows),
        duration_ms=duration_ms,
        explanation=explanation,
        params={
            "provider": generated.provider,
            "model": generated.model,
            "warnings": warnings,
            "truncated": truncated,
            "max_rows": limit,
            "chart_hint": chart_hint,
        },
    )
    return AskResponse(
        question=question,
        sql=safe_sql,
        explanation=explanation,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
        duration_ms=duration_ms,
        log_id=log.id,
        provider=generated.provider,
        chart_hint=chart_hint,
        warnings=warnings,
        blocked_reason=None,
    )


def history(
    db: Session,
    page: int = 1,
    page_size: int = 25,
    *,
    mode: str | None = None,
) -> Page[SqlQueryLogRead]:
    """Paginated query history (newest first)."""
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 25), 200))
    stmt = select(SqlQueryLog).order_by(SqlQueryLog.created_at.desc(), SqlQueryLog.id.desc())
    if mode:
        stmt = stmt.where(SqlQueryLog.mode == mode)
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one() or 0)
    items = list(
        db.execute(stmt.limit(page_size).offset((page - 1) * page_size)).scalars().all()
    )
    pages = (total + page_size - 1) // page_size if page_size else 0
    return Page[SqlQueryLogRead](
        items=[SqlQueryLogRead.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


def save_query(
    db: Session,
    *,
    name: str,
    sql_text: str,
    question: str | None = None,
    chart: str | None = None,
) -> SavedQueryRead:
    """Save a query the owner wants to keep (re-run later)."""
    clean_name = (name or "").strip()[:160]
    if not clean_name:
        clean_name = (question or "Saved query").strip()[:160] or "Saved query"
    entry = SavedQuery(
        name=clean_name,
        question=(question or "").strip() or None,
        sql_text=sql_text,
        chart=chart,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return SavedQueryRead.model_validate(entry)


def list_saved(db: Session) -> list[SavedQueryRead]:
    stmt = select(SavedQuery).order_by(SavedQuery.created_at.desc(), SavedQuery.id.desc())
    return [SavedQueryRead.model_validate(item) for item in db.execute(stmt).scalars().all()]


def delete_saved(db: Session, saved_id: int) -> None:
    entry = db.get(SavedQuery, saved_id)
    if entry is None:
        raise NotFoundError(f"Saved query {saved_id} was not found.")
    db.delete(entry)
    db.commit()


def export_csv(db: Session, log_id: int) -> tuple[str, str]:
    """Re-run a logged read query and return ``(filename, csv_text)``."""
    log = db.get(SqlQueryLog, log_id)
    if log is None:
        raise NotFoundError(f"Query log {log_id} was not found.")
    if log.mode != "read" or not log.sql_text:
        raise ValidationError("Only read-only query results can be exported.")
    safe_sql, _warnings = validate_read_sql(log.sql_text, max_rows=_CSV_EXPORT_MAX_ROWS)
    columns, rows, _truncated = _execute_read(safe_sql, _CSV_EXPORT_MAX_ROWS)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=[column.name for column in columns], extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    filename = f"mpk-query-{log.id}.csv"
    return filename, buffer.getvalue()


__all__ = [
    "DEFAULT_MAX_ROWS",
    "MAX_ROWS",
    "ask",
    "delete_saved",
    "export_csv",
    "history",
    "list_saved",
    "save_query",
]
