"""placeholder router for the webhooks API - implemented by the owning module."""

from fastapi import APIRouter

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])
