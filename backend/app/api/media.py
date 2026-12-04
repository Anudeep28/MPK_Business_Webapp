"""Media upload + serving helpers.

Files are stored under ``data/media`` and served read-only at ``/media/<path>``.
"""

from __future__ import annotations

import mimetypes
import uuid
from pathlib import Path

from fastapi import APIRouter, File, UploadFile

from app.config import settings
from app.errors import ValidationError
from app.schemas.ingest import MediaUploadResponse

router = APIRouter(prefix="/media", tags=["media"])

ALLOWED_IMAGE = {"image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf"}
ALLOWED_AUDIO = {"audio/ogg", "audio/mpeg", "audio/mp4", "audio/wav", "audio/x-m4a", "audio/webm", "audio/amr"}
ALLOWED_DOC = {
    "application/pdf",
    "text/plain",
    "text/csv",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def save_bytes(data: bytes, *, filename: str, subdir: str = "uploads") -> tuple[str, int]:
    """Persist raw bytes to the media directory and return (relative path, size)."""
    settings.ensure_dirs()
    suffix = Path(filename).suffix.lower()[:10] or ""
    target_dir = settings.media_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{suffix}"
    target = target_dir / name
    target.write_bytes(data)
    return f"{subdir}/{name}", len(data)


def save_upload(file: UploadFile, *, subdir: str = "uploads", max_mb: int | None = None) -> tuple[str, str, int]:
    limit = (max_mb or settings.max_upload_mb) * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise ValidationError(f"File is larger than {max_mb or settings.max_upload_mb} MB")
    if not data:
        raise ValidationError("Empty file")
    path, size = save_bytes(data, filename=file.filename or "upload.bin", subdir=subdir)
    mime = file.content_type or mimetypes.guess_type(file.filename or "")[0] or "application/octet-stream"
    return path, mime, size


def public_url(path: str) -> str:
    return f"/media/{path}"


def resolve_media_path(path: str) -> Path:
    """Resolve a stored relative media path, refusing traversal."""
    root = settings.media_dir.resolve()
    candidate = (root / path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValidationError("Invalid media path") from exc
    return candidate


@router.post("/upload", response_model=MediaUploadResponse)
def upload(file: UploadFile = File(...)) -> MediaUploadResponse:
    path, mime, size = save_upload(file)
    return MediaUploadResponse(ok=True, path=path, url=public_url(path), mime_type=mime, size=size)
