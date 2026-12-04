"""HTTP surface for "Ask your data" (Text-to-SQL).

Reads are LLM-generated SQL that is validated and executed read-only; writes are
structured plans that must be previewed and explicitly confirmed.  Every
attempt (successful or not) is recorded in ``sql_query_log``.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Query
from fastapi.responses import Response

from app.deps import DbSession, Paging
from app.schemas.common import OkResponse, Page
from app.schemas.query import (
    AskRequest,
    AskResponse,
    SavedQueryCreate,
    SavedQueryRead,
    SchemaCatalogResponse,
    SqlQueryLogRead,
    WriteApplyResult,
    WriteConfirmRequest,
    WritePlanPreview,
    WritePlanRequest,
)
from app.services import textsql

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ask", tags=["Ask your data"])


@router.post("", response_model=AskResponse, summary="Ask a read-only question about the business data")
def ask_question(payload: AskRequest, db: DbSession) -> AskResponse:
    response = textsql.ask(db, payload.question, max_rows=payload.max_rows)
    if payload.save and response.blocked_reason is None and response.sql:
        saved_name = (payload.name or payload.question).strip()[:160] or "Saved query"
        try:
            textsql.save_query(
                db,
                name=saved_name,
                question=payload.question,
                sql_text=response.sql,
                chart=response.chart_hint,
            )
            response.warnings = [*response.warnings, f"Saved this question as '{saved_name}'."]
        except Exception:  # pragma: no cover - saving must never break the answer
            logger.warning("Could not save query", exc_info=True)
    return response


@router.post("/write-preview", response_model=WritePlanPreview)
def write_preview(payload: WritePlanRequest, db: DbSession) -> WritePlanPreview:
    """Validate a natural-language change request and return a preview (no writes)."""
    return textsql.preview_write(db, payload.question)


@router.post("/write-confirm", response_model=WriteApplyResult)
def write_confirm(payload: WriteConfirmRequest, db: DbSession) -> WriteApplyResult:
    """Apply a previously previewed write plan after explicit confirmation."""
    return textsql.apply_write(db, payload.preview_id)


@router.get("/history", response_model=Page[SqlQueryLogRead])
def query_history(
    db: DbSession,
    paging: Paging,
    mode: str | None = Query(
        None, pattern="^(read|write_preview|write)$", description="Filter by log mode"
    ),
) -> Page[SqlQueryLogRead]:
    return textsql.history(db, paging.page, paging.page_size, mode=mode)


@router.get("/schema", response_model=SchemaCatalogResponse)
def schema_catalog(db: DbSession) -> SchemaCatalogResponse:
    """Allow-listed tables, columns and example questions for the UI."""
    return textsql.schema_catalog(db)


@router.get("/examples", response_model=list[dict[str, str]])
def examples() -> list[dict[str, str]]:
    """Few-shot question -> SQL examples ("try asking ...")."""
    return textsql.examples()


@router.get("/saved", response_model=list[SavedQueryRead])
def saved_queries(db: DbSession) -> list[SavedQueryRead]:
    return textsql.list_saved(db)


@router.post("/saved", response_model=SavedQueryRead, status_code=201)
def save_saved_query(payload: SavedQueryCreate, db: DbSession) -> SavedQueryRead:
    return textsql.save_query(
        db,
        name=payload.name,
        question=payload.question,
        sql_text=payload.sql_text,
        chart=payload.chart,
    )


@router.delete("/saved/{saved_id}", response_model=OkResponse)
def remove_saved_query(saved_id: int, db: DbSession) -> OkResponse:
    textsql.delete_saved(db, saved_id)
    return OkResponse(message="Saved query deleted")


@router.get(
    "/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
    summary="Download the rows of an earlier read query as CSV",
)
def export_query(db: DbSession, log_id: int = Query(..., ge=1)) -> Response:
    filename, csv_text = textsql.export_csv(db, log_id)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
