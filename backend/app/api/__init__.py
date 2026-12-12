"""API router registry.

Every feature area owns one module under ``app/api/``.  Keeping the registry
explicit makes the HTTP surface easy to audit.
"""

from fastapi import APIRouter

from app.api import (
    ask,
    calls,
    contacts,
    dashboard,
    health,
    imports,
    inbox,
    matches,
    media,
    properties,
    public,
    quality,
    requirements,
    simulator,
    tasks,
    webhooks,
)
from app.api import settings as settings_api

api_router = APIRouter()
for _module in (
    health,
    dashboard,
    contacts,
    properties,
    requirements,
    matches,
    inbox,
    calls,
    quality,
    ask,
    settings_api,
    simulator,
    webhooks,
    public,
    imports,
    tasks,
    media,
):
    api_router.include_router(_module.router)

__all__ = ["api_router"]
