"""placeholder router for the ask API - implemented by the owning module."""

from fastapi import APIRouter

router = APIRouter(prefix="/ask", tags=["Ask your data"])
