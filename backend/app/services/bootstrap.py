"""First-run database bootstrap: localities, settings sanity, demo data."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.contact import Locality

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def _normalize(name: str) -> str:
    return " ".join(name.strip().lower().replace("-", " ").split())


def seed_localities(session: Session) -> int:
    """Load the Pune locality gazetteer once (idempotent)."""
    if session.execute(select(func.count(Locality.id))).scalar_one() > 0:
        return 0
    path = DATA_DIR / "pune_localities.json"
    if not path.exists():  # pragma: no cover - packaging issue
        logger.warning("Locality gazetteer not found at %s", path)
        return 0
    entries = json.loads(path.read_text(encoding="utf-8"))
    created = 0
    for entry in entries:
        session.add(
            Locality(
                city=entry.get("city", "Pune"),
                name=entry["name"],
                name_norm=_normalize(entry["name"]),
                aliases=entry.get("aliases", []),
                pincode=entry.get("pincode"),
                zone=entry.get("zone"),
                latitude=entry.get("lat"),
                longitude=entry.get("lng"),
                ppsf_min=entry.get("ppsf_min"),
                ppsf_max=entry.get("ppsf_max"),
                is_active=True,
            )
        )
        created += 1
    logger.info("Seeded %s Pune localities", created)
    return created


def bootstrap_database(session: Session) -> None:
    """Called once per process start; everything inside is idempotent."""
    seed_localities(session)
    session.commit()

    if not settings.seed_demo_data:
        return
    try:
        from app.services import seed_data
    except ImportError:  # demo data module optional during development
        return
    if seed_data.database_is_empty(session):
        logger.info("Empty database - creating demo data set")
        seed_data.seed_demo_data(session)
        session.commit()
