"""Guardrails for LLM-generated SQL.

Every SQL string produced by the AI (or by the rules-based fallback) passes
through :func:`validate_read_sql` before it reaches the database.  The
validator is deliberately strict:

* exactly **one** statement, and it must be a ``SELECT`` (a ``WITH ... SELECT``
  query parses to the same node; UNION/INTERSECT/EXCEPT of SELECTs is allowed);
* no DML / DDL / transaction-control / session-control nodes anywhere in the
  tree (also inside CTEs - PostgreSQL allows data-modifying CTEs);
* only allow-listed tables (``information_schema``, ``pg_catalog``,
  ``sqlite_master`` ... are rejected), and validated column references;
* no comments, no stacked statements, no dangerous functions
  (``pg_sleep``, ``pg_read_file``, ``set_config``, ``dblink``, ``lo_import``,
  ``generate_series``, ``load_extension`` ...), no ``SELECT ... INTO`` and no
  row-locking clauses;
* bounded complexity and a mandatory ``LIMIT`` (default 200, hard maximum
  2000); the AST is re-serialised, so the SQL that executes is exactly the
  SQL that was validated.

The public function returns ``(safe_sql, warnings)``.  Any rule violation
raises :class:`app.errors.SQLGuardrailError` with a message that is safe to
show to the business owner.  The executor converts that into an
``AskResponse.blocked_reason``; it never lets the statement near a connection.
"""

from __future__ import annotations

from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError
from sqlglot.tokens import Tokenizer

from app.errors import SQLGuardrailError
from app.services.textsql.catalog import ALLOWED_COLUMNS, ALLOWED_TABLES

#: Rows returned when the generated query does not specify a LIMIT.
DEFAULT_LIMIT = 200
#: Hard ceiling for any generated query, even if the model asks for more.
MAX_LIMIT = 2000
#: Generated queries longer than this many characters are rejected outright.
MAX_QUERY_CHARS = 8000
MAX_NODES = 500
MAX_SELECTS = 8
MAX_TABLES = 8
MAX_JOINS = 6
MAX_DEPTH = 14

_ALLOWED_TABLE_SET = frozenset(ALLOWED_TABLES)
_ALL_COLUMNS = frozenset(name for columns in ALLOWED_COLUMNS.values() for name in columns)

#: Statement / clause node types that must never appear in generated SQL.
_BLOCKED_NODE_NAMES = frozenset(
    {
        "Insert",
        "Update",
        "Delete",
        "Merge",
        "Create",
        "Drop",
        "Alter",
        "TruncateTable",
        "Grant",
        "Revoke",
        "Copy",
        "Command",
        "Transaction",
        "Commit",
        "Rollback",
        "Set",
        "Pragma",
        "Attach",
        "Detach",
        "Analyze",
        "Vacuum",
        "LoadData",
        "Export",
        "Lock",
        "Into",
        "MultitableInserts",
        "ConditionalInsert",
        "Fetch",
    }
)

#: Function names (lower-case) that are never allowed in a read query.
_BLOCKED_FUNCTIONS = frozenset(
    {
        "pg_sleep",
        "pg_sleep_for",
        "pg_sleep_until",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "set_config",
        "current_setting",
        "lo_import",
        "lo_export",
        "dblink",
        "dblink_exec",
        "query_to_xml",
        "query_to_xmlschema",
        "readfile",
        "writefile",
        "load_extension",
        "sqlite_readfile",
        "sqlite_writefile",
        "generate_series",
    }
)

_BLOCKED_SCHEMAS = frozenset(
    {
        "information_schema",
        "pg_catalog",
        "pg_toast",
        "pg_temp",
        "mysql",
        "performance_schema",
        "sys",
        "sqlite_master",
        "sqlite_schema",
        "sqlite_temp_master",
        "sqlite_temp_schema",
    }
)

_ALLOWED_STATEMENT_TYPES = (exp.Select, exp.SetOperation)


def _blocked(reason: str) -> SQLGuardrailError:
    return SQLGuardrailError(f"That query is not allowed: {reason}")


def _function_name(node: Any) -> str:
    """Best-effort lower-case function name for a sqlglot function node."""
    try:
        if isinstance(node, exp.Anonymous):
            return str(node.name or "").lower()
        sql_name = node.sql_name() if hasattr(node, "sql_name") else ""
        return str(sql_name or "").lower()
    except Exception:  # pragma: no cover - defensive
        return ""


def _check_comments(raw: str) -> None:
    try:
        tokens = Tokenizer().tokenize(raw)
    except Exception:  # pragma: no cover - tokenizer rarely fails
        return
    if any(token.comments for token in tokens):
        raise _blocked("SQL comments are not allowed. Please ask the question in plain English.")


def _check_statement(stmt: Any) -> None:
    statement_type = type(stmt).__name__
    if statement_type in _BLOCKED_NODE_NAMES:
        raise _blocked("only read-only SELECT queries are allowed (no INSERT, UPDATE or DELETE).")
    if not isinstance(stmt, _ALLOWED_STATEMENT_TYPES):
        raise _blocked(
            f"only a SELECT query is allowed, but the generated statement was {statement_type}."
        )


def _walk_and_check_nodes(stmt: Any) -> None:
    node_count = 0
    for node in stmt.walk():
        node_count += 1
        node_name = type(node).__name__
        if node_name in _BLOCKED_NODE_NAMES:
            raise _blocked(f"the query uses a forbidden '{node_name}' operation.")
        if isinstance(node, exp.Func):
            function_name = _function_name(node)
            if function_name in _BLOCKED_FUNCTIONS or "generate_series" in function_name:
                raise _blocked(f"the function '{function_name}' is not allowed.")
        if isinstance(node, exp.Anonymous):
            function_name = _function_name(node)
            if function_name in _BLOCKED_FUNCTIONS:
                raise _blocked(f"the function '{function_name}' is not allowed.")
    if node_count > MAX_NODES:
        raise _blocked("the query is too complex. Please ask a simpler question.")


def _depth(node: Any, current: int = 0) -> int:
    """Maximum nesting depth of a sqlglot expression tree."""
    deepest = current
    for value in node.args.values():
        if isinstance(value, exp.Expression):
            deepest = max(deepest, _depth(value, current + 1))
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, exp.Expression):
                    deepest = max(deepest, _depth(item, current + 1))
    return deepest


def _check_tables_and_columns(stmt: Any) -> None:
    cte_names = {cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE) if cte.alias_or_name}
    derived_aliases = {
        subquery.alias.lower()
        for subquery in stmt.find_all(exp.Subquery)
        if subquery.alias
    }
    tables = list(stmt.find_all(exp.Table))
    if len(tables) > MAX_TABLES:
        raise _blocked(f"the query joins too many tables (maximum {MAX_TABLES}).")

    alias_to_table: dict[str, str] = {}
    for table in tables:
        name = (table.name or "").lower()
        if not name:
            continue
        if name in cte_names:
            continue
        schema_name = (table.db or "").lower()
        catalog_name = (table.catalog or "").lower()
        if schema_name and schema_name not in {"public", "main"}:
            raise _blocked(f"the schema '{schema_name}' is not available for Text-to-SQL.")
        if catalog_name:
            raise _blocked(f"the database '{catalog_name}' is not available for Text-to-SQL.")
        if (
            name in _BLOCKED_SCHEMAS
            or name.startswith("pg_")
            or name.startswith("sqlite_")
            or name.startswith("information_schema")
        ):
            raise _blocked(f"the system table '{name}' is not available for Text-to-SQL.")
        if name not in _ALLOWED_TABLE_SET:
            allowed = ", ".join(ALLOWED_TABLES)
            raise _blocked(f"the table '{name}' is not available. Allowed tables: {allowed}.")
        alias_to_table[(table.alias or name).lower()] = name
        alias_to_table[name] = name

    if (
        len(list(stmt.find_all(exp.Select))) > MAX_SELECTS
        or len(list(stmt.find_all(exp.Join))) > MAX_JOINS
        or _depth(stmt) > MAX_DEPTH
    ):
        raise _blocked("the query is too complex. Please ask a simpler question.")

    projection_aliases: set[str] = set()
    for select in stmt.find_all(exp.Select):
        for projection in select.expressions:
            if isinstance(projection, exp.Star) or (
                isinstance(projection, exp.Column) and isinstance(projection.this, exp.Star)
            ):
                raise _blocked(
                    "SELECT * is not supported. Please name the columns needed for the answer."
                )
            if projection.alias:
                projection_aliases.add(str(projection.alias).lower())

    for column in stmt.find_all(exp.Column):
        column_name = (column.name or "").lower()
        if not column_name:
            continue
        qualifier = (column.table or "").lower()
        if qualifier:
            table_name = alias_to_table.get(qualifier)
            if table_name is None:
                # Alias of a subquery / CTE / table function: cannot verify.
                continue
            allowed = ALLOWED_COLUMNS.get(table_name, ())
            if column_name not in allowed:
                raise _blocked(
                    f"the column '{qualifier}.{column_name}' does not exist on table "
                    f"'{table_name}'."
                )
            continue
        if column_name in projection_aliases:
            continue
        if column_name in _ALL_COLUMNS:
            continue
        if cte_names or derived_aliases:
            # Column may come from a CTE / derived table alias; execute and let
            # the database report a precise error instead of false-positives.
            continue
        raise _blocked(f"the column '{column_name}' does not exist.")


def _node_count(stmt: Any) -> int:
    return sum(1 for _ in stmt.walk())


def _parse_single_statement(raw: str) -> Any:
    try:
        parsed = [statement for statement in sqlglot.parse(raw, read="postgres") if statement]
    except ParseError as exc:
        raise _blocked(f"the generated SQL could not be parsed ({exc}).") from exc
    except Exception as exc:  # pragma: no cover - sqlglot defensive branch
        raise _blocked(f"the generated SQL could not be parsed ({exc}).") from exc
    if not parsed:
        raise SQLGuardrailError("The generated query was empty.")
    if len(parsed) > 1:
        raise _blocked("only one SQL statement can run at a time; stacked statements are forbidden.")
    return parsed[0]


def _enforce_limit(stmt: Any, max_rows: int, warnings: list[str]) -> None:
    limit_node = stmt.args.get("limit")
    if limit_node is None:
        stmt.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
        return
    expression = limit_node.expression
    if not isinstance(expression, exp.Literal) or not expression.is_int:
        raise _blocked("the LIMIT must be a simple whole number.")
    try:
        limit_value = int(expression.this)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        raise _blocked("the LIMIT must be a simple whole number.") from None
    if limit_value <= 0:
        raise _blocked("the LIMIT must be a positive number.")
    if limit_value > MAX_LIMIT:
        raise _blocked(f"LIMIT {limit_value} is too large (maximum {MAX_LIMIT}).")
    if limit_value > max_rows:
        stmt.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
        warnings.append(
            f"Limited the answer to {max_rows} rows (the generated query asked for {limit_value})."
        )


def validate_read_sql(
    sql: str,
    *,
    max_rows: int = DEFAULT_LIMIT,
    max_limit: int = MAX_LIMIT,
) -> tuple[str, list[str]]:
    """Validate a generated read-only SQL statement.

    Returns ``(safe_sql, warnings)`` where ``safe_sql`` is the AST re-rendered
    as PostgreSQL SQL with an enforced ``LIMIT``.  Raises
    :class:`app.errors.SQLGuardrailError` when any rule is violated.
    """
    raw = (sql or "").strip()
    if not raw:
        raise SQLGuardrailError("The generated query was empty.")
    if len(raw) > MAX_QUERY_CHARS:
        raise SQLGuardrailError(
            "The generated query was too long. Please ask a simpler question."
        )

    effective_max_rows = max(1, min(int(max_rows or DEFAULT_LIMIT), max_limit))
    _check_comments(raw)
    stmt = _parse_single_statement(raw)
    _check_statement(stmt)
    _walk_and_check_nodes(stmt)
    _check_tables_and_columns(stmt)
    if _node_count(stmt) > MAX_NODES:
        raise _blocked("the query is too complex. Please ask a simpler question.")

    warnings: list[str] = []
    _enforce_limit(stmt, effective_max_rows, warnings)

    try:
        safe_sql = stmt.sql(dialect="postgres")
    except Exception as exc:  # pragma: no cover - sqlglot defensive branch
        raise _blocked(f"the validated query could not be rendered ({exc}).") from exc
    if not safe_sql or not safe_sql.strip():
        raise SQLGuardrailError("The generated query was empty.")
    return safe_sql, warnings


__all__ = [
    "DEFAULT_LIMIT",
    "MAX_LIMIT",
    "validate_read_sql",
]
