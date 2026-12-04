"""Import every model so SQLAlchemy registers the full metadata."""

from app.models.base import Base, TimestampMixin, json_type, utcnow
from app.models.call import Call
from app.models.contact import Contact, Locality
from app.models.conversation import Conversation, Message, ReplyDraft
from app.models.extraction import Extraction
from app.models.ops import (
    AiUsage,
    AppSetting,
    AuditLog,
    ImportBatch,
    SavedQuery,
    SqlQueryLog,
    Task,
    WebhookEvent,
)
from app.models.property import Property, PropertyMedia
from app.models.quality import DataQualityRun, MergeRecord, ReviewItem
from app.models.requirement import Match, Requirement

__all__ = [
    "AiUsage",
    "AppSetting",
    "AuditLog",
    "Base",
    "Call",
    "Contact",
    "Conversation",
    "DataQualityRun",
    "Extraction",
    "ImportBatch",
    "Locality",
    "Match",
    "MergeRecord",
    "Message",
    "Property",
    "PropertyMedia",
    "ReplyDraft",
    "Requirement",
    "ReviewItem",
    "SavedQuery",
    "SqlQueryLog",
    "Task",
    "TimestampMixin",
    "WebhookEvent",
    "json_type",
    "utcnow",
]
