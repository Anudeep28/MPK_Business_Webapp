"""FastAPI dependencies and small request helpers."""

from __future__ import annotations

import ipaddress
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, Query, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.errors import ForbiddenError, UnauthorizedError

DbSession = Annotated[Session, Depends(get_db)]


class Pagination:
    def __init__(
        self,
        page: int = Query(1, ge=1),
        page_size: int = Query(25, ge=1, le=settings.api_page_size_max),
    ) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


Paging = Annotated[Pagination, Depends()]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def is_loopback_request(request: Request) -> bool:
    ip = client_ip(request)
    if not ip:
        return False
    try:
        return ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return ip in {"localhost", "testclient"}


def require_local_or_token(request: Request) -> None:
    """Protect privileged endpoints (webhooks/imports/settings) when exposed."""
    if is_loopback_request(request):
        return
    if settings.access_token:
        supplied = request.headers.get("x-api-token") or request.query_params.get("token")
        if supplied == settings.access_token:
            return
        raise UnauthorizedError("A valid API token is required for remote access")
    raise ForbiddenError(
        "This endpoint is only available from the local machine. "
        "Set MPK_ACCESS_TOKEN to allow remote access."
    )


LocalOnly = Depends(require_local_or_token)


def api_meta() -> dict[str, str]:
    return {"app": settings.app_name, "version": settings.app_version}
