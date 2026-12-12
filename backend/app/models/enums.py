"""Domain vocabulary.

Values are stored as plain strings in the database so the schema stays
portable (PostgreSQL + SQLite) and new values never require a migration.
Pydantic request schemas validate against these tuples.
"""

from __future__ import annotations


class Roles:
    BUYER = "buyer"
    SELLER = "seller"
    BROKER = "broker"
    TENANT = "tenant"
    LANDLORD = "landlord"
    INVESTOR = "investor"
    OTHER = "other"


ROLE_VALUES = (
    Roles.BUYER,
    Roles.SELLER,
    Roles.BROKER,
    Roles.TENANT,
    Roles.LANDLORD,
    Roles.INVESTOR,
    Roles.OTHER,
)


class TransactionTypes:
    SALE = "sale"
    RENT = "rent"


TRANSACTION_VALUES = (TransactionTypes.SALE, TransactionTypes.RENT)


class PropertyTypes:
    FLAT = "flat"
    ROWHOUSE = "rowhouse"
    VILLA = "villa"
    BUNGALOW = "bungalow"
    PLOT = "plot"
    LAND = "land"
    AGRICULTURAL_LAND = "agricultural_land"
    SHOP = "shop"
    OFFICE = "office"
    SHOWROOM = "showroom"
    WAREHOUSE = "warehouse"
    INDUSTRIAL_SHED = "industrial_shed"
    PG = "pg"
    OTHER = "other"


PROPERTY_TYPE_VALUES = (
    PropertyTypes.FLAT,
    PropertyTypes.ROWHOUSE,
    PropertyTypes.VILLA,
    PropertyTypes.BUNGALOW,
    PropertyTypes.PLOT,
    PropertyTypes.LAND,
    PropertyTypes.AGRICULTURAL_LAND,
    PropertyTypes.SHOP,
    PropertyTypes.OFFICE,
    PropertyTypes.SHOWROOM,
    PropertyTypes.WAREHOUSE,
    PropertyTypes.INDUSTRIAL_SHED,
    PropertyTypes.PG,
    PropertyTypes.OTHER,
)

PROPERTY_TYPE_LABELS = {
    PropertyTypes.FLAT: "Flat / Apartment",
    PropertyTypes.ROWHOUSE: "Rowhouse",
    PropertyTypes.VILLA: "Villa",
    PropertyTypes.BUNGALOW: "Bungalow",
    PropertyTypes.PLOT: "Residential Plot",
    PropertyTypes.LAND: "Land",
    PropertyTypes.AGRICULTURAL_LAND: "Agricultural Land",
    PropertyTypes.SHOP: "Shop",
    PropertyTypes.OFFICE: "Office",
    PropertyTypes.SHOWROOM: "Showroom",
    PropertyTypes.WAREHOUSE: "Warehouse",
    PropertyTypes.INDUSTRIAL_SHED: "Industrial Shed",
    PropertyTypes.PG: "PG / Hostel",
    PropertyTypes.OTHER: "Other",
}


class PropertyStatus:
    DRAFT = "draft"
    ACTIVE = "active"
    UNDER_REVIEW = "under_review"
    ON_HOLD = "on_hold"
    SOLD = "sold"
    RENTED = "rented"
    EXPIRED = "expired"
    DUPLICATE = "duplicate"
    INACTIVE = "inactive"


PROPERTY_STATUS_VALUES = (
    PropertyStatus.DRAFT,
    PropertyStatus.ACTIVE,
    PropertyStatus.UNDER_REVIEW,
    PropertyStatus.ON_HOLD,
    PropertyStatus.SOLD,
    PropertyStatus.RENTED,
    PropertyStatus.EXPIRED,
    PropertyStatus.DUPLICATE,
    PropertyStatus.INACTIVE,
)

LIVE_PROPERTY_STATUSES = (
    PropertyStatus.DRAFT,
    PropertyStatus.ACTIVE,
    PropertyStatus.UNDER_REVIEW,
    PropertyStatus.ON_HOLD,
)


class Availability:
    READY = "ready"
    UNDER_CONSTRUCTION = "under_construction"
    AVAILABLE_NOW = "available_now"
    FROM_DATE = "from_date"


AVAILABILITY_VALUES = (
    Availability.READY,
    Availability.UNDER_CONSTRUCTION,
    Availability.AVAILABLE_NOW,
    Availability.FROM_DATE,
)


class Furnishing:
    UNFURNISHED = "unfurnished"
    SEMI_FURNISHED = "semi_furnished"
    FURNISHED = "furnished"


FURNISHING_VALUES = (Furnishing.UNFURNISHED, Furnishing.SEMI_FURNISHED, Furnishing.FURNISHED)


class OwnershipType:
    FREEHOLD = "freehold"
    LEASEHOLD = "leasehold"
    SOCIETY = "society"
    POWER_OF_ATTORNEY = "power_of_attorney"
    UNKNOWN = "unknown"


OWNERSHIP_VALUES = (
    OwnershipType.FREEHOLD,
    OwnershipType.LEASEHOLD,
    OwnershipType.SOCIETY,
    OwnershipType.POWER_OF_ATTORNEY,
    OwnershipType.UNKNOWN,
)


class RequirementIntent:
    BUY = "buy"
    RENT = "rent"


REQUIREMENT_INTENT_VALUES = (RequirementIntent.BUY, RequirementIntent.RENT)


class RequirementStatus:
    NEW = "new"
    MATCHING = "matching"
    SHARED = "shared"
    CONVERTED = "converted"
    CLOSED = "closed"
    ON_HOLD = "on_hold"


REQUIREMENT_STATUS_VALUES = (
    RequirementStatus.NEW,
    RequirementStatus.MATCHING,
    RequirementStatus.SHARED,
    RequirementStatus.CONVERTED,
    RequirementStatus.CLOSED,
    RequirementStatus.ON_HOLD,
)


class Urgency:
    IMMEDIATE = "immediate"
    ONE_TO_THREE_MONTHS = "one_to_three_months"
    THREE_TO_SIX_MONTHS = "three_to_six_months"
    FLEXIBLE = "flexible"


URGENCY_VALUES = (
    Urgency.IMMEDIATE,
    Urgency.ONE_TO_THREE_MONTHS,
    Urgency.THREE_TO_SIX_MONTHS,
    Urgency.FLEXIBLE,
)


class Purpose:
    SELF_USE = "self_use"
    INVESTMENT = "investment"
    BOTH = "both"


PURPOSE_VALUES = (Purpose.SELF_USE, Purpose.INVESTMENT, Purpose.BOTH)


class Channels:
    WHATSAPP = "whatsapp"
    VOICE = "voice"
    WHATSAPP_CALL = "whatsapp_call"
    SIMULATOR = "simulator"
    MANUAL = "manual"
    IMPORT = "import"
    WEBSITE = "website"


CHANNEL_VALUES = (
    Channels.WHATSAPP,
    Channels.VOICE,
    Channels.WHATSAPP_CALL,
    Channels.SIMULATOR,
    Channels.MANUAL,
    Channels.IMPORT,
    Channels.WEBSITE,
)


class Directions:
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageKinds:
    TEXT = "text"
    AUDIO = "audio"
    IMAGE = "image"
    DOCUMENT = "document"
    LOCATION = "location"
    CONTACT = "contact"
    CALL = "call"
    TEMPLATE = "template"
    SYSTEM = "system"


MESSAGE_KIND_VALUES = (
    MessageKinds.TEXT,
    MessageKinds.AUDIO,
    MessageKinds.IMAGE,
    MessageKinds.DOCUMENT,
    MessageKinds.LOCATION,
    MessageKinds.CONTACT,
    MessageKinds.CALL,
    MessageKinds.TEMPLATE,
    MessageKinds.SYSTEM,
)


class MessageStatus:
    RECEIVED = "received"
    QUEUED = "queued"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class ConversationStatus:
    OPEN = "open"
    ARCHIVED = "archived"


class CallStatus:
    RINGING = "ringing"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    NO_ANSWER = "no_answer"
    BUSY = "busy"
    FAILED = "failed"


class CallOutcome:
    CONNECTED = "connected"
    MISSED = "missed"
    VOICEMAIL = "voicemail"
    WRONG_NUMBER = "wrong_number"
    NOT_INTERESTED = "not_interested"
    INTERESTED = "interested"
    FOLLOW_UP = "follow_up"


CALL_OUTCOME_VALUES = (
    CallOutcome.CONNECTED,
    CallOutcome.MISSED,
    CallOutcome.VOICEMAIL,
    CallOutcome.WRONG_NUMBER,
    CallOutcome.NOT_INTERESTED,
    CallOutcome.INTERESTED,
    CallOutcome.FOLLOW_UP,
)


class ExtractionKinds:
    PROPERTY = "property"
    REQUIREMENT = "requirement"
    CALL_SUMMARY = "call_summary"
    REPLY = "reply"
    GENERAL = "general"


EXTRACTION_KIND_VALUES = (
    ExtractionKinds.PROPERTY,
    ExtractionKinds.REQUIREMENT,
    ExtractionKinds.CALL_SUMMARY,
    ExtractionKinds.REPLY,
    ExtractionKinds.GENERAL,
)


class ExtractionStatus:
    APPLIED = "applied"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"
    SKIPPED = "skipped"


class ReplyStatus:
    DRAFT = "draft"
    APPROVED = "approved"
    SENT = "sent"
    DISCARDED = "discarded"


class ReviewKinds:
    DUPLICATE_PROPERTY = "duplicate_property"
    DUPLICATE_CONTACT = "duplicate_contact"
    INTEGRITY = "integrity"
    EXTRACTION = "extraction"
    MATCHING = "matching"
    CALL = "call"
    IMPORT = "import"


REVIEW_KIND_VALUES = (
    ReviewKinds.DUPLICATE_PROPERTY,
    ReviewKinds.DUPLICATE_CONTACT,
    ReviewKinds.INTEGRITY,
    ReviewKinds.EXTRACTION,
    ReviewKinds.MATCHING,
    ReviewKinds.CALL,
    ReviewKinds.IMPORT,
)


class ReviewStatus:
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class Severities:
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


SEVERITY_VALUES = (Severities.LOW, Severities.MEDIUM, Severities.HIGH)


class MatchStatus:
    SUGGESTED = "suggested"
    SHARED = "shared"
    INTERESTED = "interested"
    REJECTED = "rejected"
    VISITED = "visited"


MATCH_STATUS_VALUES = (
    MatchStatus.SUGGESTED,
    MatchStatus.SHARED,
    MatchStatus.INTERESTED,
    MatchStatus.REJECTED,
    MatchStatus.VISITED,
)


class MergeEntity:
    PROPERTY = "property"
    CONTACT = "contact"


class SqlModes:
    READ = "read"
    WRITE_PREVIEW = "write_preview"
    WRITE = "write"


class SqlStatuses:
    OK = "ok"
    ERROR = "error"
    BLOCKED = "blocked"


class ImportKinds:
    PROPERTIES = "properties"
    CONTACTS = "contacts"
    REQUIREMENTS = "requirements"
    WHATSAPP_EXPORT = "whatsapp_export"


class ImportStatus:
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class TaskStatus:
    OPEN = "open"
    DONE = "done"
    CANCELLED = "cancelled"


class Reviewer:
    SYSTEM = "system"
    OWNER = "owner"
    AI = "ai"
