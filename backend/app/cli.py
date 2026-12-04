"""Command line utilities for MPK Property Desk.

Usage (from the backend directory):
    ..\\.venv\\Scripts\\python.exe -m app.cli init-db
    ..\\.venv\\Scripts\\python.exe -m app.cli seed
    ..\\.venv\\Scripts\\python.exe -m app.cli reset-demo --yes
    ..\\.venv\\Scripts\\python.exe -m app.cli stats
    ..\\.venv\\Scripts\\python.exe -m app.cli scan
    ..\\.venv\\Scripts\\python.exe -m app.cli backup
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

from sqlalchemy import func, select, text

from app.config import settings
from app.db import get_engine, init_db, session_scope
from app.models import (
    AppSetting,
    Call,
    Contact,
    Conversation,
    Match,
    Message,
    Property,
    Requirement,
    ReviewItem,
    Task,
)
from app.services import settings_store

BUSINESS_TABLES = [
    "matches",
    "reply_drafts",
    "extractions",
    "property_media",
    "calls",
    "messages",
    "conversations",
    "requirements",
    "properties",
    "review_items",
    "merge_records",
    "tasks",
    "data_quality_runs",
    "webhook_events",
    "import_batches",
    "contacts",
    "ai_usage",
    "sql_query_log",
    "saved_queries",
    "audit_log",
]


def cmd_init_db(_args: argparse.Namespace) -> int:
    init_db()
    dialect = get_engine().dialect.name
    print(f"Database ready ({dialect}): {_masked_url(settings.resolved_database_url)}")
    return 0


def cmd_stats(_args: argparse.Namespace) -> int:
    with session_scope() as session:
        counts = {
            "properties": session.scalar(select(func.count(Property.id))),
            "requirements": session.scalar(select(func.count(Requirement.id))),
            "contacts": session.scalar(select(func.count(Contact.id))),
            "conversations": session.scalar(select(func.count(Conversation.id))),
            "messages": session.scalar(select(func.count(Message.id))),
            "calls": session.scalar(select(func.count(Call.id))),
            "matches": session.scalar(select(func.count(Match.id))),
            "review_items_open": session.scalar(
                select(func.count(ReviewItem.id)).where(ReviewItem.status == "open")
            ),
            "tasks_open": session.scalar(select(func.count(Task.id)).where(Task.status == "open")),
            "demo_mode": settings_store.get_bool(session, "demo_mode", False),
        }
    print(json.dumps(counts, indent=2))
    return 0


def cmd_seed(_args: argparse.Namespace) -> int:
    init_db()
    with session_scope() as session:
        from app.services import seed_data

        if not seed_data.database_is_empty(session):
            print("Database already contains data; demo data was not added.")
            return 0
        counts = seed_data.seed_demo_data(session)
        settings_store.set_value(session, "demo_mode", True)
    print("Demo data created:", json.dumps(counts, indent=2))
    return 0


def cmd_reset_demo(args: argparse.Namespace) -> int:
    if not args.yes:
        print("Refusing to delete data without --yes.")
        return 2
    init_db()
    with session_scope() as session:
        if not settings_store.get_bool(session, "demo_mode", False):
            print("This database is not in demo mode; refusing to delete business data.")
            return 2
        for table in BUSINESS_TABLES:
            try:
                session.execute(text(f"DELETE FROM {table}"))
            except Exception as exc:  # pragma: no cover - defensive
                print(f"Skipping {table}: {exc}")
        session.query(AppSetting).filter(AppSetting.key == "demo_mode").delete()
        from app.services import seed_data

        counts = seed_data.seed_demo_data(session)
        settings_store.set_value(session, "demo_mode", True)
    print("Demo workspace reset:", json.dumps(counts, indent=2))
    return 0


def cmd_scan(_args: argparse.Namespace) -> int:
    with session_scope() as session:
        from app.services.quality import run_scan

        result = run_scan(session, auto_merge=False, triggered_by="cli")
    print(json.dumps(result.model_dump() if hasattr(result, "model_dump") else result, indent=2, default=str))
    return 0


def cmd_backup(_args: argparse.Namespace) -> int:
    settings.ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if settings.is_sqlite:
        source = Path(settings.resolved_database_url.replace("sqlite:///", ""))
        target = settings.backup_dir / f"mpk-sqlite-{stamp}.sqlite3"
        if not source.exists():
            print(f"SQLite database not found at {source}")
            return 1
        shutil.copy2(source, target)
    else:
        parsed = urlparse(settings.resolved_database_url.replace("postgresql+psycopg://", "postgresql://"))
        password = unquote(parsed.password or "")
        pg_dump = shutil.which("pg_dump")
        if not pg_dump:
            for base in (r"C:\Program Files\PostgreSQL",):
                root = Path(base)
                if root.exists():
                    for candidate in sorted(root.glob("*/bin/pg_dump.exe"), reverse=True):
                        pg_dump = str(candidate)
                        break
        if not pg_dump:
            print("pg_dump was not found; install PostgreSQL client tools or backup from the Settings screen.")
            return 1
        target = settings.backup_dir / f"mpk-postgres-{stamp}.sql"
        env = dict(**{k: v for k, v in __import__("os").environ.items()})
        env["PGPASSWORD"] = password
        command = [
            pg_dump,
            "-h", parsed.hostname or "127.0.0.1",
            "-p", str(parsed.port or 5432),
            "-U", parsed.username or "postgres",
            "-d", parsed.path.lstrip("/"),
            "-f", str(target),
            "--no-owner",
            "--clean",
        ]
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            print("pg_dump failed:", result.stderr)
            return 1
    print(f"Backup written to {target} ({target.stat().st_size:,} bytes)")
    return 0


def _masked_url(url: str) -> str:
    if "@" not in url:
        return url
    scheme, rest = url.split("://", 1) if "://" in url else ("", url)
    creds, host = rest.split("@", 1)
    user = creds.split(":", 1)[0]
    return f"{scheme}://{user}:****@{host}" if scheme else f"{user}:****@{host}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="mpk", description="MPK Property Desk admin CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="create tables and seed localities").set_defaults(func=cmd_init_db)
    sub.add_parser("seed", help="load demo data into an empty database").set_defaults(func=cmd_seed)
    reset = sub.add_parser("reset-demo", help="wipe demo data and reseed (demo mode only)")
    reset.add_argument("--yes", action="store_true")
    reset.set_defaults(func=cmd_reset_demo)
    sub.add_parser("stats", help="print row counts").set_defaults(func=cmd_stats)
    sub.add_parser("scan", help="run the data-quality scan").set_defaults(func=cmd_scan)
    sub.add_parser("backup", help="backup the database into data/backups").set_defaults(func=cmd_backup)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
