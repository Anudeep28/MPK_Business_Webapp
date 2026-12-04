"""Natural-language -> SQL generation for "Ask your data".

Two modes, matching the rest of the application:

* **LLM mode** - when an AI provider is configured (``services.ai.registry``)
  the model receives the schema catalogue, join hints, the Pune glossary and
  few-shot examples, and must answer with a single PostgreSQL ``SELECT``.
* **Heuristic mode** - with no API key (or when the model output cannot be
  understood) a small rules engine maps common owner questions to SQL.  The
  answer is clearly marked ``provider="heuristic"`` and carries a warning, so
  the UI can tell the owner that it is a limited, rules-based answer rather
  than a general answer.

Generated SQL is never executed here; it is returned to
:mod:`app.services.textsql.executor`, which validates it with
:mod:`app.services.textsql.safety` first.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Locality
from app.services.textsql.catalog import catalog_text
from app.utils.text import ascii_fold
from app.utils.time import day_bounds, local_now, utcnow

logger = logging.getLogger(__name__)

HEURISTIC_WARNING = (
    "Answered with the built-in rules engine (no AI key configured). It only "
    "understands common question patterns - configure an AI key in Settings for "
    "free-form questions."
)

SYSTEM_PROMPT = (
    "You are a careful PostgreSQL analyst for a Pune real-estate business. "
    "Translate the owner's question into ONE read-only SQL SELECT statement.\n"
    "Hard rules:\n"
    "- Only use the tables and columns listed in the schema catalogue below.\n"
    "- Exactly one statement. Never use INSERT, UPDATE, DELETE, DROP, ALTER, "
    "CREATE or any DDL/DML, and never write multiple statements.\n"
    "- No SQL comments (no -- or /* */).\n"
    "- Always qualify columns with the table name/alias when more than one table "
    "is involved, and alias aggregate columns with readable names (snake_case).\n"
    "- Add LIMIT (<= 200) for row-returning queries; pure aggregates do not need one.\n"
    "- Use ILIKE for case-insensitive text searches on PostgreSQL.\n"
    "- Use date_trunc('day'|'week'|'month', column) and CURRENT_DATE / NOW() for "
    "time filters. Timestamps are stored in UTC.\n"
    "- Money columns are whole rupees; area columns are square feet.\n"
    "- Filter deleted_at IS NULL for live properties, requirements and contacts.\n"
    "- Never use SELECT *: name the columns you actually need.\n"
    "Return the SQL first, then one short sentence explaining it on a new line "
    "starting with 'EXPLANATION:'. Do not wrap the SQL in markdown fences unless "
    "you really must."
)

_WRITE_STRONG_VERBS = (
    "delete",
    "remove",
    "update",
    "insert",
    "rename",
    "merge",
    "archive",
    "assign",
    "promote",
    "mark",
)
_WRITE_WEAK_VERBS = ("change", "edit", "set", "add", "create", "move", "convert")
_READ_LEAD_WORDS = (
    "how many",
    "how much",
    "what",
    "which",
    "who",
    "show",
    "list",
    "count",
    "average",
    "avg",
    "total",
    "top",
    "latest",
    "cheapest",
    "most",
    "tell me",
)
_WRITE_OBJECTS = (
    "price",
    "status",
    "locality",
    "budget",
    "phone",
    "verify",
    "verified",
    "note",
    "listing",
    "property",
    "requirement",
    "contact",
    "code",
    "record",
    "data",
    "name",
    "address",
    "area",
    "bhk",
)

PROPERTY_WORDS = ("propert", "listing", "flat", "apartment", "plots", "plot", "villa", "shop", "office")
REQUIREMENT_WORDS = ("requirement", "buyer", "buyers", "tenant requirement", "looking for")
CONTACT_WORDS = ("contact", "broker", "brokers", "agent", "seller", "sellers", "tenant", "tenants")


@dataclass(slots=True)
class GeneratedSQL:
    """A candidate query plus provenance used by the executor/log."""

    sql: str
    provider: str
    model: str | None = None
    explanation: str | None = None
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# text helpers
# ---------------------------------------------------------------------------


def _has(text: str, *needles: str) -> bool:
    return any(needle in text for needle in needles)


def _sql_literal(value: str) -> str:
    """Safe single-quoted SQL string literal for internally generated values."""
    cleaned = re.sub(r"[\x00-\x1f]", " ", str(value)).replace("'", "''")
    return f"'{cleaned}'"


def _like_term(value: str) -> str:
    lowered = ascii_fold(value).replace("'", "").replace("%", "").replace("_", "")
    return lowered


def _dt_literal(moment: datetime) -> str:
    return _sql_literal(moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))


def _where(clauses: list[str]) -> str:
    clauses = [clause for clause in clauses if clause]
    return " WHERE " + " AND ".join(clauses) if clauses else ""


def looks_like_write_intent(question: str) -> bool:
    """True when the question asks to change data rather than read it."""
    text = ascii_fold(question)
    for verb in _WRITE_STRONG_VERBS:
        if re.search(rf"\b{verb}\b", text):
            return True
    if any(word in text for word in _READ_LEAD_WORDS):
        return False
    if not any(word in text for word in _WRITE_OBJECTS):
        return False
    return any(re.search(rf"\b{verb}\b", text) for verb in _WRITE_WEAK_VERBS)


# ---------------------------------------------------------------------------
# LLM mode
# ---------------------------------------------------------------------------


def _get_llm(db: Session) -> Any | None:
    try:
        from app.services.ai.registry import get_llm
    except Exception:  # module not installed / not ready -> heuristic mode
        return None
    try:
        return get_llm(db)
    except Exception:  # pragma: no cover - provider configuration issue
        logger.warning("LLM provider could not be initialised; using the rules engine", exc_info=True)
        return None


def build_user_prompt(question: str) -> str:
    return (
        f"{catalog_text(include_examples=True)}\n\n"
        f"OWNER QUESTION: {question.strip()}\n\n"
        "Write the single SELECT query now (SQL first, then 'EXPLANATION: ...')."
    )


def extract_sql(text: str) -> tuple[str | None, str | None]:
    """Pull the first SQL statement out of a model response, robustly."""
    if not text:
        return None, None
    raw = text.strip()
    fenced = re.search(r"```(?:sql)?\s*(.*?)```", raw, re.IGNORECASE | re.DOTALL)
    candidate = fenced.group(1).strip() if fenced else raw

    match = re.search(r"(?is)\b(select|with)\b", candidate)
    if not match:
        return None, None
    sql = candidate[match.start() :].strip()
    semicolon = sql.find(";")
    if semicolon != -1:
        sql = sql[:semicolon].strip()
    if not sql:
        return None, None

    explanation: str | None = None
    explanation_match = re.search(
        r"EXPLANATION\s*:\s*(.+?)(?:\n\s*\n|$)", text, re.IGNORECASE | re.DOTALL
    )
    if explanation_match:
        explanation = " ".join(explanation_match.group(1).split())[:500]
    return sql, explanation


def _generate_with_llm(db: Session, question: str) -> tuple[GeneratedSQL | None, bool]:
    """Return ``(generated, llm_available)``; ``generated`` is None on failure."""
    llm = _get_llm(db)
    if llm is None:
        return None, False
    try:
        result = llm.complete(
            system=SYSTEM_PROMPT,
            user=build_user_prompt(question),
            temperature=0.0,
            max_tokens=900,
        )
    except Exception as exc:  # pragma: no cover - network / provider failure
        logger.warning("LLM SQL generation failed: %s", exc)
        return None, True
    sql, explanation = extract_sql(getattr(result, "text", "") or "")
    if not sql:
        return None, True
    return (
        GeneratedSQL(
            sql=sql,
            provider=str(getattr(result, "provider", "llm")),
            model=getattr(result, "model", None),
            explanation=explanation,
        ),
        True,
    )


# ---------------------------------------------------------------------------
# heuristic rules engine
# ---------------------------------------------------------------------------


def _window(question: str) -> tuple[str | None, str | None, str]:
    """Return (start, end, label) SQL literals for a relative time window."""
    text = ascii_fold(question)
    if "today" in text:
        start, end = day_bounds(0)
        return _dt_literal(start), _dt_literal(end), "today"
    if "yesterday" in text:
        start, end = day_bounds(1)
        return _dt_literal(start), _dt_literal(end), "yesterday"
    if "this week" in text:
        from datetime import timedelta as _timedelta

        start_local = local_now().replace(hour=0, minute=0, second=0, microsecond=0)
        start_local = start_local - _timedelta(days=start_local.weekday())
        return _dt_literal(start_local), None, "this week"
    if "this month" in text:
        start_local = local_now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return _dt_literal(start_local), None, "this month"
    match = re.search(r"last\s+(\d{1,3})\s+days?", text)
    if match:
        start = utcnow() - timedelta(days=int(match.group(1)))
        return _dt_literal(start), None, f"the last {match.group(1)} days"
    if "last week" in text:
        start = utcnow() - timedelta(days=14)
        end = utcnow() - timedelta(days=7)
        return _dt_literal(start), _dt_literal(end), "last week"
    if "last month" in text:
        start = utcnow() - timedelta(days=60)
        end = utcnow() - timedelta(days=30)
        return _dt_literal(start), _dt_literal(end), "last month"
    return None, None, ""


def _window_clause(column: str, question: str) -> tuple[list[str], str]:
    start, end, label = _window(question)
    clauses: list[str] = []
    if start:
        clauses.append(f"{column} >= {start}")
    if end:
        clauses.append(f"{column} < {end}")
    return clauses, label


def _find_locality(db: Session, question: str) -> str | None:
    """Match a locality mention against the gazetteer (name + aliases)."""
    text = ascii_fold(question)
    try:
        rows = db.execute(select(Locality).where(Locality.is_active.is_(True))).scalars().all()
    except Exception:  # pragma: no cover - empty/missing table
        return None
    best: str | None = None
    best_length = 0
    for locality in rows:
        candidates = [locality.name, *(locality.aliases or [])]
        for candidate in candidates:
            key = ascii_fold(candidate)
            if len(key) < 3:
                continue
            if key in text and len(key) > best_length:
                best = locality.name
                best_length = len(key)
    return best


def _locality_clause(locality: str | None) -> str | None:
    if not locality:
        return None
    return f"LOWER(locality) LIKE '%{_like_term(locality)}%'"


def _bhk(question: str) -> float | None:
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:bhk|bedrooms?|beds?)", ascii_fold(question))
    if match:
        try:
            return float(match.group(1))
        except ValueError:  # pragma: no cover - regex guarantees a number
            return None
    return None


_PROPERTY_TYPE_WORDS: tuple[tuple[str, str], ...] = (
    ("ro who", "rowhouse"),
    ("rowhouse", "rowhouse"),
    ("row house", "rowhouse"),
    ("villa", "villa"),
    ("bungalow", "bungalow"),
    ("penthouse", "flat"),
    ("apartment", "flat"),
    ("flat", "flat"),
    ("agri", "agricultural_land"),
    ("agricultural", "agricultural_land"),
    ("plot", "plot"),
    ("land", "land"),
    ("showroom", "showroom"),
    ("warehouse", "warehouse"),
    ("godown", "warehouse"),
    ("shed", "industrial_shed"),
    ("office", "office"),
    ("shop", "shop"),
    ("pg", "pg"),
)


def _property_type(question: str) -> str | None:
    text = ascii_fold(question)
    for word, value in _PROPERTY_TYPE_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", text):
            return value
    return None


def _transaction(question: str) -> str | None:
    text = ascii_fold(question)
    if _has(text, "rent", "rental", "lease", "tenant"):
        return "rent"
    if _has(text, "sale", "sell", "resale", "purchase"):
        return "sale"
    return None


def _status(question: str) -> str | None:
    text = ascii_fold(question)
    for status in (
        "under_review",
        "on_hold",
        "sold",
        "rented",
        "expired",
        "inactive",
        "draft",
        "active",
    ):
        if re.search(rf"\b{status.replace('_', '[ _]')}\b", text):
            return status
    return None


def _is_count_question(question: str) -> bool:
    text = ascii_fold(question)
    return _has(text, "how many", "count of", "count ", "number of", "total number", "total")


def _wants_rows(question: str) -> bool:
    text = ascii_fold(question)
    return _has(
        text,
        "show",
        "list",
        "which",
        "what are",
        "give me",
        "display",
        "top ",
        "latest",
        "recent",
        "cheapest",
        "most expensive",
        "best",
    )


def _property_filters(
    question: str,
    *,
    locality: str | None,
    include_status: bool = True,
) -> list[str]:
    clauses: list[str] = ["deleted_at IS NULL"]
    transaction = _transaction(question)
    if transaction:
        clauses.append(f"transaction_type = {_sql_literal(transaction)}")
    if include_status:
        status = _status(question)
        if status:
            clauses.append(f"status = {_sql_literal(status)}")
    property_type = _property_type(question)
    if property_type:
        clauses.append(f"property_type = {_sql_literal(property_type)}")
    bhk = _bhk(question)
    if bhk is not None:
        clauses.append(f"bhk = {bhk:g}")
    locality_clause = _locality_clause(locality)
    if locality_clause:
        clauses.append(locality_clause)
    return clauses


def _heuristic(db: Session, question: str) -> GeneratedSQL | None:
    text = ascii_fold(question)
    locality = _find_locality(db, question)
    count_question = _is_count_question(question)

    # 1. Unanswered conversations -------------------------------------------------
    if _has(text, "unanswered", "not replied", "no reply", "unread", "pending reply") and _has(
        text, "conversation", "chat", "whatsapp"
    ):
        if count_question:
            sql = (
                "SELECT COUNT(*) AS unanswered_conversations FROM conversations "
                "WHERE unread_count > 0 AND status = 'open'"
            )
        else:
            sql = (
                "SELECT c.id, ct.name AS contact_name, c.unread_count, c.last_message_at "
                "FROM conversations c JOIN contacts ct ON ct.id = c.contact_id "
                "WHERE c.unread_count > 0 AND c.status = 'open' "
                "ORDER BY c.last_message_at DESC LIMIT 20"
            )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Conversations where the latest inbound messages have not been replied to.",
        )

    # 2. Calls --------------------------------------------------------------------
    if _has(text, "call", "calls", "phone call"):
        window, label = _window_clause("started_at", question)
        if count_question:
            sql = f"SELECT COUNT(*) AS calls FROM calls{_where(window)}"
        else:
            sql = (
                "SELECT id, direction, status, outcome, duration_sec, started_at "
                f"FROM calls{_where(window)} ORDER BY started_at DESC LIMIT 20"
            )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation=f"Calls {('from ' + label) if label else 'logged'} (most recent first).",
        )

    # 3. Review queue --------------------------------------------------------------
    if _has(text, "review", "reviews", "review queue") and _has(
        text, "pending", "open", "queue", "needs", "unresolved", "waiting", "to do", "todo"
    ):
        if count_question or not _wants_rows(question):
            sql = "SELECT COUNT(*) AS pending_reviews FROM review_items WHERE status = 'open'"
        else:
            sql = (
                "SELECT kind, COUNT(*) AS count FROM review_items "
                "WHERE status = 'open' GROUP BY kind ORDER BY count DESC LIMIT 20"
            )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Items waiting in the data-quality review queue.",
        )

    # 4. Matches -------------------------------------------------------------------
    if _has(text, "match", "matches", "matched"):
        threshold_match = re.search(
            r"(?:above|over|greater than|>=|at least|minimum|min)\s*(\d{1,3})", text
        )
        threshold = int(threshold_match.group(1)) if threshold_match else 60
        clauses = [f"m.score >= {threshold}"]
        sql = (
            "SELECT m.id, p.code AS property_code, p.locality, p.price_inr, "
            "m.requirement_id, m.score FROM matches m "
            "JOIN properties p ON p.id = m.property_id "
            f"{_where(clauses)} ORDER BY m.score DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation=f"Property/requirement matches scoring {threshold} or more.",
        )

    # 5. Brokers with the most listings ---------------------------------------------
    if _has(text, "broker", "brokers", "agent", "agents") and _has(
        text, "most", "top", "maximum", "highest", "many", "count", "number"
    ):
        sql = (
            "SELECT c.id, c.name, c.phone_e164, COUNT(p.id) AS listings "
            "FROM contacts c JOIN properties p ON p.source_contact_id = c.id "
            "WHERE p.deleted_at IS NULL GROUP BY c.id, c.name, c.phone_e164 "
            "ORDER BY listings DESC LIMIT 10"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Contacts whose listings are in the CRM, ranked by listing count.",
        )

    # 6. Cheapest listing(s) ---------------------------------------------------------
    if _has(text, "cheapest", "lowest price", "least expensive", "lowest cost", "minimum price"):
        clauses = _property_filters(question, locality=locality, include_status=False)
        sql = (
            "SELECT code, title, locality, bhk, area_sqft, price_inr FROM properties"
            f"{_where(clauses)} ORDER BY price_inr IS NULL, price_inr ASC LIMIT 10"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Listings sorted from the lowest asking price.",
        )

    # 7. Most expensive listing(s) ----------------------------------------------------
    if _has(text, "most expensive", "highest price", "costliest", "priciest", "top price"):
        clauses = _property_filters(question, locality=locality, include_status=False)
        sql = (
            "SELECT code, title, locality, bhk, area_sqft, price_inr FROM properties"
            f"{_where(clauses)} ORDER BY price_inr IS NULL, price_inr DESC LIMIT 10"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Listings sorted from the highest asking price.",
        )

    # 8. Average rate per sq.ft. by locality ------------------------------------------
    if _has(text, "per sqft", "per sq ft", "per square feet", "per square foot", "ppsf", "psf", "rate per"):
        clauses = ["deleted_at IS NULL", "price_per_sqft IS NOT NULL"]
        transaction = _transaction(question)
        if transaction:
            clauses.append(f"transaction_type = {_sql_literal(transaction)}")
        locality_clause = _locality_clause(locality)
        if locality_clause:
            clauses.append(locality_clause)
        sql = (
            "SELECT locality, AVG(price_per_sqft) AS avg_price_per_sqft, "
            "COUNT(*) AS listings FROM properties"
            f"{_where(clauses)} GROUP BY locality ORDER BY avg_price_per_sqft DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Average price per sq. ft. per locality (from listings that have a rate).",
        )

    # 9. Average price by locality ------------------------------------------------------
    if _has(text, "average price", "avg price", "mean price") and (
        _has(text, "locality", "locality-wise", "area-wise", "by area") or locality is None
    ):
        clauses = ["deleted_at IS NULL"]
        transaction = _transaction(question)
        if transaction:
            clauses.append(f"transaction_type = {_sql_literal(transaction)}")
        locality_clause = _locality_clause(locality)
        if locality_clause:
            clauses.append(locality_clause)
        sql = (
            "SELECT locality, AVG(price_inr) AS avg_price_inr, COUNT(*) AS listings "
            f"FROM properties{_where(clauses)} "
            "GROUP BY locality ORDER BY avg_price_inr DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Average asking price per locality.",
        )

    # 10. Sale vs rent split --------------------------------------------------------------
    if _has(text, "sale vs", "sale versus", "sale and rent", "rent and sale", "split between sale"):
        sql = (
            "SELECT transaction_type, COUNT(*) AS listings FROM properties "
            "WHERE deleted_at IS NULL GROUP BY transaction_type ORDER BY listings DESC"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Number of sale listings versus rental listings.",
        )

    # 11. Counts / grouping by locality -------------------------------------------------
    if _has(
        text,
        "by locality",
        "per locality",
        "each locality",
        "locality-wise",
        "locality wise",
        "which locality",
        "localities",
    ) and not _has(text, "requirement", "buyer"):
        clauses = _property_filters(question, locality=None)
        sql = (
            "SELECT locality, COUNT(*) AS listings FROM properties"
            f"{_where(clauses)} GROUP BY locality ORDER BY listings DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Listing counts grouped by locality.",
        )

    # 12. Counts / grouping by property type ----------------------------------------------
    if _has(text, "by type", "by property type", "per type", "each type", "property types"):
        clauses = _property_filters(question, locality=locality)
        sql = (
            "SELECT property_type, COUNT(*) AS listings FROM properties"
            f"{_where(clauses)} GROUP BY property_type ORDER BY listings DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Listing counts grouped by property type.",
        )

    # 13. Grouping by status ---------------------------------------------------------------
    if _has(text, "by status", "status-wise", "status wise", "status distribution", "status split"):
        clauses = ["deleted_at IS NULL"]
        transaction = _transaction(question)
        if transaction:
            clauses.append(f"transaction_type = {_sql_literal(transaction)}")
        sql = (
            "SELECT status, COUNT(*) AS listings FROM properties"
            f"{_where(clauses)} GROUP BY status ORDER BY listings DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Listing counts grouped by status.",
        )

    # 14. Requirements by budget / average budget -----------------------------------------
    if _has(text, "requirement", "requirements", "buyer", "buyers", "budget", "budgets") and (
        _has(text, "budget", "budgets") or _has(text, "top", "highest", "biggest", "largest")
    ):
        intent = "buy" if _has(text, "buy", "buyer", "purchase") else ("rent" if "rent" in text else None)
        locality_clause = None
        if locality:
            # requirements.localities is a JSON list; cast for a portable text search.
            locality_clause = f"LOWER(CAST(localities AS TEXT)) LIKE '%{_like_term(locality)}%'"
        if _has(text, "average", "avg", "mean"):
            clauses = ["deleted_at IS NULL"]
            if intent:
                clauses.append(f"intent = {_sql_literal(intent)}")
            if locality_clause:
                clauses.append(locality_clause)
            sql = (
                "SELECT AVG(budget_max) AS avg_budget_inr, COUNT(*) AS requirements "
                f"FROM requirements{_where(clauses)}"
            )
            return GeneratedSQL(
                sql=sql,
                provider="heuristic",
                explanation=f"Average requirement budget{f' in {locality}' if locality else ''}.",
            )
        clauses = ["r.deleted_at IS NULL"]
        if intent:
            clauses.append(f"r.intent = {_sql_literal(intent)}")
        if locality_clause:
            clauses.append(locality_clause.replace("localities", "r.localities"))
        sql = (
            "SELECT r.id, c.name AS contact_name, r.intent, r.budget_min, r.budget_max, "
            "r.localities FROM requirements r LEFT JOIN contacts c ON c.id = r.contact_id"
            f"{_where(clauses)} ORDER BY r.budget_max IS NULL, r.budget_max DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Buyer/tenant requirements ranked by maximum budget.",
        )

    # 15. Messages in a time window ----------------------------------------------------------
    if _has(text, "message", "messages", "chats") and _has(
        text, "today", "yesterday", "this week", "this month", "last "
    ):
        window, label = _window_clause("m.received_at", question)
        sql = (
            "SELECT m.id, m.direction, m.body, m.received_at, ct.name AS contact_name "
            "FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            "LEFT JOIN contacts ct ON ct.id = c.contact_id"
            f"{_where(window)} ORDER BY m.received_at DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation=f"Chat messages from {label or 'the requested period'}.",
        )

    # 16. Tasks / follow-ups -------------------------------------------------------------------
    if _has(text, "task", "tasks", "follow up", "follow-up", "followups", "reminder", "reminders"):
        clauses = ["status = 'open'"]
        sql = (
            "SELECT id, title, status, priority, due_at FROM tasks"
            f"{_where(clauses)} ORDER BY due_at IS NULL, due_at ASC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Open follow-up tasks, soonest due first.",
        )

    # 17. Recent additions ----------------------------------------------------------------------
    if _has(
        text,
        "latest",
        "recent",
        "newest",
        "new listings",
        "added",
        "this month",
        "this week",
        "today",
    ) and (_has(text, *PROPERTY_WORDS) or not _has(text, *CONTACT_WORDS, *REQUIREMENT_WORDS)):
        window, label = _window_clause("created_at", question)
        clauses = ["deleted_at IS NULL", *window]
        if not window:
            clauses.append("created_at IS NOT NULL")
        sql = (
            "SELECT code, title, locality, bhk, area_sqft, price_inr, created_at "
            f"FROM properties{_where(clauses)} ORDER BY created_at DESC LIMIT 20"
        )
        explanation = (
            f"Listings added {label}, newest first." if label else "Most recently added listings."
        )
        return GeneratedSQL(sql=sql, provider="heuristic", explanation=explanation)

    # 18. Requirements (count or list) ------------------------------------------------------------
    if _has(text, *REQUIREMENT_WORDS):
        clauses = ["deleted_at IS NULL"]
        intent = "buy" if _has(text, "buy", "buyer", "purchase") else ("rent" if "rent" in text else None)
        if intent:
            clauses.append(f"intent = {_sql_literal(intent)}")
        if count_question:
            sql = f"SELECT COUNT(*) AS requirements FROM requirements{_where(clauses)}"
        else:
            sql = (
                "SELECT r.id, c.name AS contact_name, r.intent, r.budget_min, r.budget_max, "
                "r.localities, r.status FROM requirements r "
                f"LEFT JOIN contacts c ON c.id = r.contact_id{_where(['r.deleted_at IS NULL', *clauses[1:]])} "
                "ORDER BY r.created_at DESC LIMIT 20"
            )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Buyer/tenant requirements in the CRM.",
        )

    # 19. Contacts (count or list) ----------------------------------------------------------------
    if _has(text, *CONTACT_WORDS):
        clauses = ["deleted_at IS NULL", "merged_into_id IS NULL"]
        for role in ("buyer", "seller", "broker", "tenant", "landlord", "investor"):
            if role in text:
                clauses.append(f"LOWER(CAST(roles AS TEXT)) LIKE '%{role}%'")
                break
        if count_question:
            sql = f"SELECT COUNT(*) AS contacts FROM contacts{_where(clauses)}"
        else:
            sql = (
                "SELECT id, name, phone_e164, roles, source_channel, last_seen_at "
                f"FROM contacts{_where(clauses)} ORDER BY created_at DESC LIMIT 20"
            )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Contacts stored in the CRM.",
        )

    # 20. Count properties ------------------------------------------------------------------------
    if count_question and (_has(text, *PROPERTY_WORDS) or locality):
        clauses = _property_filters(question, locality=locality)
        sql = f"SELECT COUNT(*) AS listing_count FROM properties{_where(clauses)}"
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Number of listings matching the question.",
        )

    # 21. Grouping / recent default for properties ------------------------------------------------
    if _has(text, *PROPERTY_WORDS) or locality:
        clauses = _property_filters(question, locality=locality)
        sql = (
            "SELECT code, title, locality, bhk, area_sqft, price_inr, status, created_at "
            f"FROM properties{_where(clauses)} ORDER BY created_at DESC LIMIT 20"
        )
        return GeneratedSQL(
            sql=sql,
            provider="heuristic",
            explanation="Listings matching the question, newest first.",
        )

    return None


def heuristic_sql(db: Session, question: str) -> GeneratedSQL | None:
    """Rules-based NL -> SQL fallback for common owner questions."""
    generated = _heuristic(db, question)
    if generated is not None:
        generated.warnings.append(HEURISTIC_WARNING)
    return generated


def generate_sql(db: Session, question: str) -> GeneratedSQL | None:
    """Generate candidate SQL for *question*.

    Prefers the configured LLM; falls back to the rules engine when no key is
    configured or the model output cannot be used.  Returns ``None`` when the
    question cannot be mapped to SQL at all (the executor then returns a
    friendly "I could not understand that" answer).
    """
    llm_result, llm_available = _generate_with_llm(db, question)
    if llm_result is not None:
        return llm_result

    heuristic = heuristic_sql(db, question)
    if heuristic is None:
        return None

    if llm_available:
        heuristic.warnings.insert(
            0,
            "The AI response could not be used, so a rules-based answer is shown instead.",
        )
    return heuristic


__all__ = [
    "HEURISTIC_WARNING",
    "GeneratedSQL",
    "build_user_prompt",
    "extract_sql",
    "generate_sql",
    "heuristic_sql",
    "looks_like_write_intent",
]
