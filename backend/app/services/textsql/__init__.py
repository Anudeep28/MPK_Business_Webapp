"""Text-to-SQL service package ("Ask your data").

Read path:  question -> generator -> safety guardrails -> read-only execution
            -> sql_query_log audit row.
Write path: question -> strict JSON plan -> validation -> preview (persisted,
            unconfirmed) -> explicit confirmation -> catalog writes + audit.

Public API
----------
``ask(db, question, *, max_rows=200) -> AskResponse``
    Read-only, validated, audited answer (LLM SQL or rules-based fallback).
``preview_write(db, question) -> WritePlanPreview``
    Validated, non-executed change plan (never touches business data).
``apply_write(db, preview_id) -> WriteApplyResult``
    Apply a preview after explicit confirmation, audited per change.
``history(db, page, page_size) -> Page[SqlQueryLogRead]``
    Paginated read/write-preview history.
``schema_catalog(db) -> SchemaCatalogResponse`` / ``examples()``
    The allow-listed schema and few-shot questions for the UI.
``save_query`` / ``list_saved`` / ``delete_saved``
    Saved owner questions.
``validate_read_sql``
    The guardrail used by the executor (also useful for tests/imports).
"""

from __future__ import annotations

from app.services.textsql import catalog, safety
from app.services.textsql.catalog import (
    ALLOWED_TABLES,
    catalog_text,
    examples,
    schema_catalog,
)
from app.services.textsql.executor import (
    DEFAULT_MAX_ROWS,
    MAX_ROWS,
    ask,
    delete_saved,
    export_csv,
    history,
    list_saved,
    save_query,
)
from app.services.textsql.generator import generate_sql
from app.services.textsql.safety import validate_read_sql
from app.services.textsql.write_planner import apply_write, preview_write

__all__ = [
    "ALLOWED_TABLES",
    "DEFAULT_MAX_ROWS",
    "MAX_ROWS",
    "apply_write",
    "ask",
    "catalog",
    "catalog_text",
    "delete_saved",
    "examples",
    "export_csv",
    "generate_sql",
    "history",
    "list_saved",
    "preview_write",
    "safety",
    "save_query",
    "schema_catalog",
    "validate_read_sql",
]
