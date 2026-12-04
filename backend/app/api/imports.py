"""HTTP surface for CSV / WhatsApp chat-export imports."""

from __future__ import annotations

import logging

from fastapi import APIRouter, File, Form, Query, Response, UploadFile
from sqlalchemy import func, select

from app.deps import DbSession, Paging
from app.errors import ValidationError
from app.models import ImportBatch
from app.schemas.common import Page
from app.schemas.imports import ImportBatchRead, ImportKindInfo, ImportSummary
from app.services import importers

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/imports", tags=["Imports"])

_MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def _read_upload(file: UploadFile) -> bytes:
    data = file.file.read(_MAX_UPLOAD_BYTES + 1)
    if len(data) > _MAX_UPLOAD_BYTES:
        raise ValidationError("The uploaded file is larger than 20 MB.")
    if not data:
        raise ValidationError("The uploaded file is empty.")
    return data


@router.get("/kinds", response_model=list[ImportKindInfo])
def import_kinds() -> list[ImportKindInfo]:
    """Import types supported by the app, with their template columns."""
    return importers.kinds()


@router.post("/csv", response_model=ImportSummary)
def import_csv(
    db: DbSession,
    kind: str = Query(..., description="properties | contacts | requirements"),
    file: UploadFile = File(...),
) -> ImportSummary:
    """Import properties, contacts or requirements from a CSV file."""
    if kind not in {"properties", "contacts", "requirements"}:
        raise ValidationError(
            "kind must be one of: properties, contacts, requirements "
            "(use /imports/whatsapp-export for a WhatsApp chat)."
        )
    content = _read_upload(file)
    return importers.import_csv(db, kind, content, filename=file.filename)


@router.post("/whatsapp-export", response_model=ImportSummary)
def import_whatsapp_export(
    db: DbSession,
    file: UploadFile = File(...),
    self_name: str | None = Form(
        None, description="The owner's display name in the exported chat (optional)"
    ),
) -> ImportSummary:
    """Import a WhatsApp chat export (.txt) with contacts, conversation and messages."""
    content = _read_upload(file)
    return importers.import_whatsapp_export(
        db, content, filename=file.filename, self_name=self_name
    )


@router.get("/history", response_model=Page[ImportBatchRead])
def import_history(db: DbSession, paging: Paging) -> Page[ImportBatchRead]:
    stmt = select(ImportBatch).order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
    total = int(
        db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one()
        or 0
    )
    items = list(
        db.execute(stmt.limit(paging.page_size).offset(paging.offset)).scalars().all()
    )
    pages = (total + paging.page_size - 1) // paging.page_size if paging.page_size else 0
    return Page[ImportBatchRead](
        items=[ImportBatchRead.model_validate(item) for item in items],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        pages=pages,
    )


@router.get(
    "/template/{kind}",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}}},
)
def import_template(kind: str) -> Response:
    """Download a CSV template (header row + one example row) for an import kind."""
    content = importers.template_csv(kind)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="mpk-{kind}-template.csv"'},
    )
