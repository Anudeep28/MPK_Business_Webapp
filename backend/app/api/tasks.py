"""placeholder router for the tasks API - implemented by the owning module."""

from fastapi import APIRouter

router = APIRouter(prefix="/tasks", tags=["Tasks"])
