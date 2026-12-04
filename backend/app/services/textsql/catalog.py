"""Business-language schema catalogue for the "Ask your data" screen.

The catalogue is generated from the SQLAlchemy metadata so it can never drift
away from the real database schema.  Two audiences consume it:

* the LLM prompt builder (``catalog_text``) - compact table/column list,
  enums, join hints and few-shot examples;
* the frontend ``GET /ask/schema`` endpoint (``schema_catalog``) - the same
  information rendered as structured rows plus a column meaning (business
  language) for every column.

Only the tables listed in :data:`ALLOWED_TABLES` may ever be referenced by
generated SQL.  Everything else in the database (credentials, audit trails,
webhook payloads, AI ledgers ...) is invisible to Text-to-SQL.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import types as sat

from app.models import Base
from app.models.enums import (
    AVAILABILITY_VALUES,
    CALL_OUTCOME_VALUES,
    CHANNEL_VALUES,
    FURNISHING_VALUES,
    MATCH_STATUS_VALUES,
    MESSAGE_KIND_VALUES,
    OWNERSHIP_VALUES,
    PROPERTY_STATUS_VALUES,
    PROPERTY_TYPE_VALUES,
    REQUIREMENT_INTENT_VALUES,
    REQUIREMENT_STATUS_VALUES,
    REVIEW_KIND_VALUES,
    SEVERITY_VALUES,
    TRANSACTION_VALUES,
    URGENCY_VALUES,
)
from app.schemas.query import SchemaCatalogResponse, SchemaTable

#: The only tables generated SQL may read from, in prompt order.
ALLOWED_TABLES: tuple[str, ...] = (
    "properties",
    "requirements",
    "contacts",
    "matches",
    "calls",
    "conversations",
    "messages",
    "localities",
    "tasks",
    "review_items",
)

TABLE_PURPOSE: dict[str, str] = {
    "properties": (
        "Property listings the business is selling or renting out: flats, plots, "
        "land, shops, offices. One row per listing."
    ),
    "requirements": (
        "What a buyer or tenant is looking for: intent (buy/rent), budget, "
        "localities, BHK, area, urgency. One row per requirement."
    ),
    "contacts": (
        "People and businesses in the CRM: buyers, sellers, brokers, tenants, "
        "landlords, investors. One row per person."
    ),
    "matches": (
        "Scored matches between a property listing and a buyer requirement "
        "(score 0-100 with human-readable reasons)."
    ),
    "calls": (
        "Inbound and outbound phone / WhatsApp calls with duration, outcome, "
        "transcript and AI summary."
    ),
    "conversations": (
        "Chat threads, usually WhatsApp, between the business and one contact "
        "(unread_count > 0 means the owner has not replied yet)."
    ),
    "messages": (
        "Individual inbound/outbound chat messages with body text, timestamp and "
        "optional transcript for voice notes."
    ),
    "localities": (
        "Pune locality gazetteer with aliases, pincode, zone and indicative "
        "price-per-sqft (ppsf) benchmarks."
    ),
    "tasks": "Owner follow-up reminders (call back a buyer, collect documents ...).",
    "review_items": (
        "Data-quality review queue: duplicate candidates, integrity problems and "
        "low-confidence AI extractions waiting for a human decision."
    ),
}

#: Column meanings in plain business language.  Anything not listed here is
#: humanised from the column name by ``_humanize``.
COLUMN_MEANINGS: dict[str, dict[str, str]] = {
    "properties": {
        "id": "internal listing id",
        "code": "public listing reference, e.g. MPK-P-00042",
        "title": "short listing headline",
        "description": "free-text listing description",
        "transaction_type": "sale or rent",
        "property_type": "flat, plot, villa, shop ...",
        "status": "listing lifecycle status",
        "city": "city, normally Pune",
        "locality": "locality / area name as written",
        "locality_norm": "normalised locality name for matching",
        "locality_id": "reference to the localities gazetteer",
        "pincode": "PIN code",
        "address": "street address",
        "landmark": "nearby landmark",
        "latitude": "map latitude",
        "longitude": "map longitude",
        "area_sqft": "canonical built-up area in sq. ft. (always use this column)",
        "area_input_value": "area number exactly as the broker quoted it",
        "area_input_unit": "original area unit (sqft, guntha, acre, sqm ...)",
        "carpet_area_sqft": "carpet area in sq. ft.",
        "plot_area_sqft": "plot area in sq. ft.",
        "bhk": "configuration as bedrooms (3 = 3BHK, 2.5 = 2.5BHK)",
        "bathrooms": "number of bathrooms",
        "balconies": "number of balconies",
        "floor_no": "floor number",
        "total_floors": "total floors in the building",
        "floor_text": "floor as written (e.g. 'ground floor')",
        "age_years": "age of the property in years",
        "furnishing": "unfurnished / semi_furnished / furnished",
        "parking": "parking details",
        "facing": "facing direction",
        "ownership_type": "freehold / leasehold / society ...",
        "availability": "ready / under_construction / available_now / from_date",
        "possession_date": "possession date",
        "price_inr": "asking price in whole Indian rupees (₹)",
        "price_negotiable": "whether the price is negotiable",
        "price_per_sqft": "rate in ₹ per sq. ft. (PPSF)",
        "deposit_inr": "security deposit in ₹ (rental listings)",
        "maintenance_inr": "monthly maintenance in ₹",
        "brokerage": "brokerage terms",
        "price_notes": "notes about the price",
        "rera_id": "RERA registration id",
        "survey_number": "survey number (land/plot)",
        "cts_number": "CTS number",
        "khata_number": "khata number",
        "land_use": "land use classification",
        "title_clear": "whether the title is clear",
        "legal_notes": "legal notes",
        "amenities": "JSON list of amenities",
        "photos": "JSON list of photo references",
        "notes": "internal notes",
        "source_channel": "where the listing came from (whatsapp, voice, manual, import ...)",
        "source_contact_id": "contact who supplied the listing (→ contacts.id)",
        "source_message_id": "chat message the listing came from",
        "source_label": "free-text source description",
        "verified": "whether the owner verified the listing",
        "verification_notes": "verification notes",
        "confidence": "AI extraction confidence 0-1",
        "quality_score": "data quality score 0-100",
        "duplicate_of_id": "if merged, the master listing id",
        "dedupe_fingerprint": "fingerprint used by duplicate detection",
        "last_seen_at": "when the listing was last seen/refreshed",
        "deleted_at": "soft-delete timestamp; NULL = live row",
        "created_at": "when the listing was added",
        "updated_at": "when the listing was last edited",
    },
    "requirements": {
        "id": "requirement id",
        "contact_id": "buyer/tenant contact (→ contacts.id)",
        "intent": "buy or rent",
        "status": "requirement lifecycle status",
        "property_types": "JSON list of acceptable property types",
        "localities": "JSON list of preferred localities",
        "pincodes": "JSON list of acceptable PIN codes",
        "budget_min": "minimum budget in ₹",
        "budget_max": "maximum budget in ₹",
        "area_min_sqft": "minimum acceptable area in sq. ft.",
        "area_max_sqft": "maximum acceptable area in sq. ft.",
        "bhk": "JSON list of acceptable BHK configurations",
        "furnishing": "required furnishing",
        "floor_preference": "floor preference",
        "facing_preference": "facing preference",
        "parking_required": "parking required?",
        "loan_required": "home loan required?",
        "possession_by": "wants possession by this date",
        "urgency": "immediate / one_to_three_months / three_to_six_months / flexible",
        "purpose": "self_use / investment / both",
        "notes": "free-text notes",
        "language": "language of the original message",
        "confidence": "AI extraction confidence 0-1",
        "quality_score": "data quality score 0-100",
        "source_channel": "where the requirement came from",
        "source_message_id": "chat message the requirement came from",
        "source_contact_id": "contact who supplied the requirement",
        "dedupe_fingerprint": "fingerprint used by duplicate detection",
        "last_matched_at": "when matches were last recomputed",
        "converted_property_id": "listing the buyer converted on",
        "deleted_at": "soft-delete timestamp; NULL = live row",
        "created_at": "when the requirement was captured",
        "updated_at": "when the requirement was last edited",
    },
    "contacts": {
        "id": "contact id",
        "phone_e164": "normalised phone number in E.164, e.g. +919876543210",
        "phone_raw": "phone number as written",
        "whatsapp_id": "WhatsApp identifier",
        "name": "person or business name",
        "name_norm": "normalised name for matching",
        "company": "company / firm",
        "email": "email address",
        "roles": "JSON list of roles: buyer, seller, broker, tenant, landlord, investor",
        "languages": "JSON list of languages",
        "tags": "JSON list of free-text tags",
        "notes": "internal notes",
        "source_channel": "first channel the contact came from",
        "source_ref": "external reference",
        "status": "contact status (active ...)",
        "merged_into_id": "if merged, the surviving contact id",
        "dedupe_fingerprint": "fingerprint used by duplicate detection",
        "quality_score": "data quality score 0-100",
        "first_seen_at": "first contact",
        "last_seen_at": "most recent contact",
        "deleted_at": "soft-delete timestamp; NULL = live row",
        "created_at": "when the contact was created",
        "updated_at": "when the contact was last edited",
    },
    "matches": {
        "id": "match id",
        "property_id": "listing matched (→ properties.id)",
        "requirement_id": "buyer requirement matched (→ requirements.id)",
        "score": "match score 0-100",
        "reasons": "JSON list of human-readable match reasons",
        "status": "suggested / shared / interested / rejected / visited",
        "shared_at": "when the match was shared with the buyer",
        "owner_note": "owner note",
        "created_at": "when the match was computed",
        "updated_at": "when the match was last updated",
    },
    "calls": {
        "id": "call id",
        "contact_id": "person on the other end (→ contacts.id)",
        "conversation_id": "related chat thread (→ conversations.id)",
        "provider": "telephony provider",
        "provider_call_id": "provider call id",
        "direction": "inbound or outbound",
        "status": "ringing / in_progress / completed / no_answer / busy / failed",
        "outcome": "call outcome (connected, missed, interested ...)",
        "from_number": "caller number",
        "to_number": "callee number",
        "started_at": "call start time",
        "answered_at": "answer time",
        "ended_at": "end time",
        "duration_sec": "duration in seconds",
        "recording_path": "stored recording path",
        "recording_mime": "recording mime type",
        "transcript": "speech-to-text transcript",
        "language": "language of the call",
        "summary": "AI call summary",
        "next_action": "suggested next action",
        "message_id": "related chat message",
        "raw": "raw provider payload",
        "confidence": "AI confidence 0-1",
        "created_at": "row creation time",
        "updated_at": "row update time",
    },
    "conversations": {
        "id": "conversation id",
        "contact_id": "contact in the chat (→ contacts.id)",
        "channel": "whatsapp / voice / simulator ...",
        "external_thread_id": "provider thread id",
        "subject": "conversation subject",
        "status": "open or archived",
        "unread_count": "inbound messages the owner has not replied to yet",
        "last_message_at": "timestamp of the latest message",
        "last_message_preview": "first ~280 characters of the latest message",
        "language": "detected language",
        "owner_note": "owner note",
        "archived_at": "when the thread was archived",
        "created_at": "thread creation time",
        "updated_at": "thread update time",
    },
    "messages": {
        "id": "message id",
        "conversation_id": "chat thread (→ conversations.id)",
        "contact_id": "sender contact (→ contacts.id)",
        "external_id": "provider message id",
        "provider": "provider that delivered the message",
        "direction": "inbound or outbound",
        "kind": "text / audio / image / document ...",
        "status": "received / sent / delivered / read / failed",
        "body": "message text",
        "transcript": "speech-to-text transcript for voice notes",
        "transcript_language": "transcript language",
        "transcript_provider": "STT provider",
        "media_path": "stored media path",
        "media_mime": "media mime type",
        "media_size": "media size in bytes",
        "media_duration_sec": "media duration in seconds",
        "media_original_name": "original file name",
        "location": "JSON location payload",
        "language": "message language",
        "intent": "classified intent",
        "reply_to_message_id": "quoted message",
        "error": "processing error",
        "raw": "raw provider payload",
        "received_at": "when the message was received/sent",
        "created_at": "row creation time",
        "updated_at": "row update time",
    },
    "localities": {
        "id": "locality id",
        "city": "city name",
        "name": "canonical locality name",
        "name_norm": "normalised locality name",
        "aliases": "JSON list of alias spellings",
        "pincode": "PIN code",
        "zone": "city zone (central, west, pcmc ...)",
        "latitude": "map latitude",
        "longitude": "map longitude",
        "ppsf_min": "indicative price-per-sqft lower band",
        "ppsf_max": "indicative price-per-sqft upper band",
        "is_active": "whether the locality is offered in pickers",
        "created_at": "row creation time",
        "updated_at": "row update time",
    },
    "tasks": {
        "id": "task id",
        "title": "task title",
        "notes": "task notes",
        "status": "open / done / cancelled",
        "priority": "low / medium / high",
        "due_at": "due timestamp",
        "completed_at": "completion timestamp",
        "contact_id": "related contact",
        "property_id": "related listing",
        "requirement_id": "related requirement",
        "created_at": "when the task was created",
        "updated_at": "when the task was updated",
    },
    "review_items": {
        "id": "review item id",
        "kind": "duplicate_property / duplicate_contact / integrity / extraction ...",
        "severity": "low / medium / high",
        "status": "open / resolved / dismissed",
        "title": "short title",
        "detail": "explanation",
        "entity_type": "property / contact / requirement ...",
        "entity_id": "id of the affected row",
        "payload": "JSON details for the UI",
        "resolution": "JSON resolution data",
        "resolved_by": "who resolved it",
        "resolved_at": "when it was resolved",
        "source_extraction_id": "extraction that raised the item",
        "created_at": "when the item was created",
        "updated_at": "when the item was last updated",
    },
}

ENUM_VALUES: dict[str, tuple[str, ...]] = {
    "properties.transaction_type": TRANSACTION_VALUES,
    "properties.property_type": PROPERTY_TYPE_VALUES,
    "properties.status": PROPERTY_STATUS_VALUES,
    "properties.furnishing": FURNISHING_VALUES,
    "properties.availability": AVAILABILITY_VALUES,
    "properties.ownership_type": OWNERSHIP_VALUES,
    "requirements.intent": REQUIREMENT_INTENT_VALUES,
    "requirements.status": REQUIREMENT_STATUS_VALUES,
    "requirements.urgency": URGENCY_VALUES,
    "requirements.furnishing": FURNISHING_VALUES,
    "matches.status": MATCH_STATUS_VALUES,
    "calls.direction": ("inbound", "outbound"),
    "calls.outcome": CALL_OUTCOME_VALUES,
    "conversations.channel": CHANNEL_VALUES,
    "conversations.status": ("open", "archived"),
    "messages.direction": ("inbound", "outbound"),
    "messages.kind": MESSAGE_KIND_VALUES,
    "review_items.kind": REVIEW_KIND_VALUES,
    "review_items.severity": SEVERITY_VALUES,
    "tasks.status": ("open", "done", "cancelled"),
    "tasks.priority": ("low", "medium", "high"),
}

#: Columns that are useful for "today / this week / this month" filters.
DATE_COLUMNS: frozenset[tuple[str, str]] = frozenset(
    {
        ("properties", "created_at"),
        ("properties", "updated_at"),
        ("properties", "possession_date"),
        ("properties", "last_seen_at"),
        ("properties", "deleted_at"),
        ("requirements", "created_at"),
        ("requirements", "updated_at"),
        ("requirements", "possession_by"),
        ("requirements", "last_matched_at"),
        ("requirements", "deleted_at"),
        ("contacts", "created_at"),
        ("contacts", "first_seen_at"),
        ("contacts", "last_seen_at"),
        ("matches", "created_at"),
        ("calls", "started_at"),
        ("calls", "answered_at"),
        ("calls", "ended_at"),
        ("conversations", "last_message_at"),
        ("messages", "received_at"),
        ("tasks", "due_at"),
        ("tasks", "completed_at"),
        ("review_items", "resolved_at"),
    }
)

JOIN_HINTS: tuple[str, ...] = (
    "properties.source_contact_id -> contacts.id (the contact who supplied the listing)",
    "properties.locality_id -> localities.id; properties.locality_norm = localities.name_norm",
    "requirements.contact_id -> contacts.id (the buyer/tenant)",
    "matches.property_id -> properties.id; matches.requirement_id -> requirements.id",
    "conversations.contact_id -> contacts.id",
    "messages.conversation_id -> conversations.id; messages.contact_id -> contacts.id",
    "calls.contact_id -> contacts.id; calls.conversation_id -> conversations.id",
    "tasks.contact_id / tasks.property_id / tasks.requirement_id -> those tables",
    "review_items.entity_type + review_items.entity_id is a loose reference, not a FK",
    "Filter deleted_at IS NULL for live properties / requirements / contacts.",
)

PUNE_GLOSSARY: tuple[str, ...] = (
    "City is Pune (Maharashtra); localities are Baner, Wakad, Kharadi, Hinjawadi, "
    "Kothrud, Aundh, Viman Nagar ... Use the localities table for canonical names.",
    "transaction_type: 'sale' or 'rent'. 'buy' is only used on requirements.intent.",
    "Money: price_inr / budget_min / budget_max are whole rupees (never floats, never lakh). "
    "1 lakh = 100000 rupees, 1 crore = 10000000 rupees. PPSF means price_per_sqft (₹/sq.ft.).",
    "Area: always use area_sqft (canonical sq. ft.). 1 guntha = 1089 sq.ft., "
    "1 acre = 43560 sq.ft., 1 hectare = 107639 sq.ft., 1 sq.m = 10.764 sq.ft., 1 sq.yd = 9 sq.ft.",
    "BHK: properties.bhk is a number; requirements.bhk is a JSON list. 2.5 BHK is stored as 2.5.",
    "JSON list columns (requirements.localities, requirements.property_types, "
    "requirements.bhk, contacts.roles, ...) can be searched in PostgreSQL with "
    "CAST(column AS text) ILIKE '%...%'.",
    "Text search: use ILIKE '%term%' on PostgreSQL.",
    "Dates are stored in UTC. Use date_trunc('day'|'week'|'month', column) and "
    "CURRENT_DATE / NOW() for relative windows.",
    "An 'active listing' means properties.status = 'active' AND properties.deleted_at IS NULL.",
)

#: Few-shot NL -> SQL examples shown to the LLM and the UI.
EXAMPLES: list[dict[str, str]] = [
    {
        "question": "How many active sale listings are there?",
        "sql": (
            "SELECT COUNT(*) AS listing_count FROM properties "
            "WHERE transaction_type = 'sale' AND status = 'active' "
            "AND deleted_at IS NULL"
        ),
    },
    {
        "question": "Count active listings by locality",
        "sql": (
            "SELECT locality, COUNT(*) AS listings FROM properties "
            "WHERE status = 'active' AND deleted_at IS NULL "
            "GROUP BY locality ORDER BY listings DESC LIMIT 20"
        ),
    },
    {
        "question": "Average price per sqft by locality",
        "sql": (
            "SELECT locality, AVG(price_per_sqft) AS avg_price_per_sqft, "
            "COUNT(*) AS listings FROM properties "
            "WHERE deleted_at IS NULL AND price_per_sqft IS NOT NULL "
            "GROUP BY locality ORDER BY avg_price_per_sqft DESC LIMIT 20"
        ),
    },
    {
        "question": "Which listings were added this month?",
        "sql": (
            "SELECT code, title, locality, price_inr, created_at FROM properties "
            "WHERE created_at >= date_trunc('month', CURRENT_DATE) "
            "AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 50"
        ),
    },
    {
        "question": "Top requirements by budget",
        "sql": (
            "SELECT r.id, c.name AS contact_name, r.intent, r.budget_max, r.localities "
            "FROM requirements r LEFT JOIN contacts c ON c.id = r.contact_id "
            "WHERE r.deleted_at IS NULL ORDER BY r.budget_max DESC NULLS LAST LIMIT 20"
        ),
    },
    {
        "question": "Show matches above 70",
        "sql": (
            "SELECT m.id, p.code, p.locality, p.price_inr, m.requirement_id, m.score "
            "FROM matches m JOIN properties p ON p.id = m.property_id "
            "WHERE m.score >= 70 ORDER BY m.score DESC LIMIT 50"
        ),
    },
    {
        "question": "How many pending reviews by kind?",
        "sql": (
            "SELECT kind, COUNT(*) AS count FROM review_items "
            "WHERE status = 'open' GROUP BY kind ORDER BY count DESC"
        ),
    },
    {
        "question": "Calls today",
        "sql": (
            "SELECT id, direction, status, outcome, duration_sec, started_at FROM calls "
            "WHERE started_at >= date_trunc('day', NOW()) "
            "ORDER BY started_at DESC LIMIT 50"
        ),
    },
    {
        "question": "Which conversations are unanswered?",
        "sql": (
            "SELECT c.id, ct.name AS contact_name, c.unread_count, c.last_message_at "
            "FROM conversations c JOIN contacts ct ON ct.id = c.contact_id "
            "WHERE c.unread_count > 0 AND c.status = 'open' "
            "ORDER BY c.last_message_at DESC LIMIT 20"
        ),
    },
    {
        "question": "Cheapest 3BHK in Baner",
        "sql": (
            "SELECT code, title, locality, bhk, area_sqft, price_inr FROM properties "
            "WHERE bhk = 3 AND locality ILIKE '%Baner%' "
            "AND deleted_at IS NULL ORDER BY price_inr ASC LIMIT 5"
        ),
    },
    {
        "question": "Sale vs rent split",
        "sql": (
            "SELECT transaction_type, COUNT(*) AS listings FROM properties "
            "WHERE deleted_at IS NULL GROUP BY transaction_type ORDER BY listings DESC"
        ),
    },
    {
        "question": "Which broker has the most listings?",
        "sql": (
            "SELECT c.id, c.name, COUNT(p.id) AS listings FROM contacts c "
            "JOIN properties p ON p.source_contact_id = c.id "
            "WHERE p.deleted_at IS NULL GROUP BY c.id, c.name "
            "ORDER BY listings DESC LIMIT 10"
        ),
    },
    {
        "question": "Total expected budget of open buy requirements",
        "sql": (
            "SELECT SUM(budget_max) AS total_budget_inr, COUNT(*) AS requirements "
            "FROM requirements WHERE intent = 'buy' AND status NOT IN ('closed', 'converted') "
            "AND deleted_at IS NULL"
        ),
    },
    {
        "question": "Latest 10 messages",
        "sql": (
            "SELECT m.id, m.direction, m.body, m.received_at, ct.name AS contact_name "
            "FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            "JOIN contacts ct ON ct.id = c.contact_id "
            "ORDER BY m.received_at DESC LIMIT 10"
        ),
    },
]


def _humanize(name: str) -> str:
    return name.replace("_", " ").strip()


def _type_label(column: Any) -> str:
    column_type = column.type
    if isinstance(column_type, sat.Boolean):
        return "boolean"
    if isinstance(column_type, (sat.BigInteger, sat.Integer)):
        return "integer"
    if isinstance(column_type, (sat.Float, sat.Numeric)):
        return "number"
    if isinstance(column_type, sat.DateTime):
        return "datetime"
    if isinstance(column_type, sat.Date):
        return "date"
    if isinstance(column_type, sat.JSON):
        return "json"
    if isinstance(column_type, (sat.String, sat.Text)):
        return "text"
    return str(column_type).split("(")[0].strip().lower()


def _build_allowed_columns() -> dict[str, list[str]]:
    columns: dict[str, list[str]] = {}
    for table_name in ALLOWED_TABLES:
        table = Base.metadata.tables[table_name]
        columns[table_name] = [column.name for column in table.columns]
    return columns


#: table name -> ordered list of column names (built from the live metadata).
ALLOWED_COLUMNS: dict[str, list[str]] = _build_allowed_columns()


def _column_meaning(table_name: str, column: Any) -> str:
    meaning = COLUMN_MEANINGS.get(table_name, {}).get(column.name) or _humanize(column.name)
    enum = ENUM_VALUES.get(f"{table_name}.{column.name}")
    if enum:
        meaning += f" one of: {', '.join(enum)}"
    if column.primary_key:
        meaning += " [primary key]"
    foreign_keys = list(column.foreign_keys)
    if foreign_keys:
        targets = ", ".join(f"{fk.column.table.name}.{fk.column.name}" for fk in foreign_keys)
        meaning += f" [references {targets}]"
    if (table_name, column.name) in DATE_COLUMNS:
        meaning += " [date/time column - use for time filters]"
    return meaning


def schema_catalog(db: Any | None = None) -> SchemaCatalogResponse:
    """Structured catalogue for the API / UI.

    ``db`` is accepted for interface symmetry with the other service
    functions; the catalogue is static schema metadata, not row data.
    """
    tables: list[SchemaTable] = []
    for table_name in ALLOWED_TABLES:
        table = Base.metadata.tables[table_name]
        tables.append(
            SchemaTable(
                name=table_name,
                description=TABLE_PURPOSE.get(table_name, ""),
                columns=[
                    {
                        "name": column.name,
                        "type": _type_label(column),
                        "meaning": _column_meaning(table_name, column),
                    }
                    for column in table.columns
                ],
            )
        )
    return SchemaCatalogResponse(tables=tables, examples=examples())


def examples() -> list[dict[str, str]]:
    """Few-shot question -> SQL examples (a copy, safe to mutate)."""
    return [dict(item) for item in EXAMPLES]


def catalog_text(*, include_examples: bool = False) -> str:
    """Compact schema description embedded in the LLM prompt."""
    lines: list[str] = [
        "PostgreSQL database of a Pune real-estate CRM. Only the tables below may "
        "be queried; never use any other table.",
    ]
    for table_name in ALLOWED_TABLES:
        table = Base.metadata.tables[table_name]
        columns = ", ".join(
            f"{column.name} {_type_label(column)}" for column in table.columns
        )
        lines.append(f"\nTABLE {table_name} - {TABLE_PURPOSE.get(table_name, '')}")
        lines.append(f"  columns: {columns}")
        enum_parts = [
            f"{column} in ({', '.join(values)})"
            for (tbl, column), values in ENUM_VALUES.items()
            if tbl == table_name
        ]
        if enum_parts:
            lines.append(f"  enums: {'; '.join(enum_parts)}")
    lines.append("\nJOINS:")
    lines.extend(f"  - {hint}" for hint in JOIN_HINTS)
    lines.append("\nPUNE / DATA GLOSSARY:")
    lines.extend(f"  - {item}" for item in PUNE_GLOSSARY)
    if include_examples:
        lines.append("\nEXAMPLES:")
        for example in EXAMPLES:
            lines.append(f"  Q: {example['question']}\n  SQL: {example['sql']}")
    lines.append(
        "\nAlways: one single SELECT statement (WITH ... SELECT allowed), no comments, "
        "no INSERT/UPDATE/DELETE/DDL, qualify columns when more than one table is used, "
        "filter deleted_at IS NULL for live rows, and add LIMIT (<= 200) unless the "
        "query is a pure aggregate."
    )
    return "\n".join(lines)


__all__ = [
    "ALLOWED_COLUMNS",
    "ALLOWED_TABLES",
    "DATE_COLUMNS",
    "ENUM_VALUES",
    "EXAMPLES",
    "JOIN_HINTS",
    "PUNE_GLOSSARY",
    "TABLE_PURPOSE",
    "catalog_text",
    "examples",
    "schema_catalog",
]
