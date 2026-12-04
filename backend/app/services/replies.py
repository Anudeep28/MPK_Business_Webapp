"""AI-assisted reply drafting for WhatsApp conversations (en / hi / mr).

``generate_reply`` can use the configured LLM, but the product must work with
no API key at all, so deterministic WhatsApp-style templates per language are
the fallback.  Replies only ever mention facts that came from the extraction --
prices, availability or possession dates are never invented.

``draft_for_message`` creates a :class:`~app.models.conversation.ReplyDraft`
row that the owner can approve, edit or discard.  When ``enable_ai_replies`` is
off no content is generated and the draft is immediately discarded.  Whether a
draft must be approved before sending is exposed by :func:`approval_required`.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Contact, Conversation, Message, ReplyDraft
from app.models.enums import PROPERTY_TYPE_LABELS, ReplyStatus
from app.models.extraction import Extraction
from app.schemas.extraction import ExtractionPayload
from app.services import settings_store
from app.services.ai.base import strip_code_fences
from app.services.ai.registry import get_llm
from app.services.nlp import (
    clean_message_text,
    detect_language,
    format_inr,
    language_name,
    normalize_language,
)

logger = logging.getLogger(__name__)

MAX_REPLY_CHARS = 700

_MARKDOWN_RE = re.compile(r"[*#`_>]+")
_SPACE_RE = re.compile(r"\s+")
_AI_DISCLAIMER_RE = re.compile(
    r"(?i)as an ai[^.]*\.|i am an ai[^.]*\.|as a language model[^.]*\."
)

_TRANSACTION_LABELS = {"sale": "for sale", "rent": "for rent"}
_TRANSACTION_LABELS_BY_LANG = {
    "en": {"sale": "for sale", "rent": "for rent"},
    "hi": {"sale": "बिक्री के लिए", "rent": "किराये के लिए"},
    "mr": {"sale": "विक्रीसाठी", "rent": "भाड्याने"},
}


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def business_context(db: Session) -> dict[str, str]:
    """Business identity used in prompts and templates."""
    return {
        "business_name": settings_store.get_str(db, "business_name", "MPK Realty")
        or "MPK Realty",
        "owner_name": settings_store.get_str(db, "owner_name", "").strip(),
        "business_city": settings_store.get_str(db, "business_city", "Pune") or "Pune",
        "owner_phone": settings_store.get_str(db, "owner_phone", "").strip(),
    }


def reply_system_prompt(db: Session) -> str:
    """System prompt that fixes the business identity and WhatsApp style."""
    context = business_context(db)
    owner = context["owner_name"] or "the owner"
    return (
        f"You are the WhatsApp assistant for {context['business_name']}, a real-estate "
        f"business in {context['business_city']} run by {owner}. "
        "Write short WhatsApp messages (1-3 sentences), plain text with no markdown, "
        "no bullet points and no emojis unless completely natural. "
        "Sound like a helpful local broker: warm, precise, no hype. "
        "Use ONLY the facts in the EXTRACTED JSON. Never invent prices, availability, "
        "possession dates, RERA numbers or localities. If something important is missing, "
        "ask ONE short question. Do not mention AI, models or automation. "
        "Reply in the requested language only."
    )


def reply_user_prompt(
    db: Session,
    *,
    message_text: str,
    language: str,
    tone: str,
    contact_name: str | None,
    payload: dict[str, Any] | None,
) -> str:
    """User prompt with the customer message and extracted facts."""
    facts = _compact_facts(payload)
    return (
        f"Customer name: {contact_name or 'unknown'}\n"
        f"Their message:\n\"\"\"\n{message_text[:4000]}\n\"\"\"\n\n"
        f"EXTRACTED JSON:\n{facts}\n\n"
        f"Tone: {tone}. Write the reply in {language_name(language)}. "
        "Plain WhatsApp text only."
    )


def _compact_facts(payload: dict[str, Any] | None) -> str:
    if not payload:
        return "{}"
    try:
        return json.dumps(payload, ensure_ascii=False, default=str)[:1800]
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return "{}"


# ---------------------------------------------------------------------------
# Payload / language helpers
# ---------------------------------------------------------------------------


def _payload_dict(
    db: Session, message: Message | None, extraction_payload: Any
) -> dict[str, Any] | None:
    """Normalise the extraction payload argument to a plain dict."""
    if isinstance(extraction_payload, ExtractionPayload):
        return extraction_payload.model_dump(mode="json")
    if isinstance(extraction_payload, dict):
        return extraction_payload
    if message is not None:
        extraction = db.execute(
            select(Extraction)
            .where(Extraction.message_id == message.id)
            .order_by(Extraction.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        if extraction is not None and extraction.parsed:
            return dict(extraction.parsed)
    return None


def _message_text(db: Session, message: Message | None) -> str:
    if message is None:
        return ""
    return clean_message_text(message.body or message.transcript or "")


def resolve_language(
    db: Session,
    message: Message | None,
    payload: dict[str, Any] | None,
) -> str:
    """Pick the reply language: extraction -> message -> detection -> setting."""
    candidates: list[str | None] = []
    if payload:
        candidates.append(payload.get("language"))
    if message is not None:
        candidates.append(message.language)
        candidates.append(detect_language(message.body or message.transcript))
    for candidate in candidates:
        if candidate in ("en", "hi", "mr"):
            return str(candidate)
    try:
        default = settings_store.get_str(db, "default_language", "en")
    except Exception:  # pragma: no cover
        default = "en"
    return normalize_language(default)


# ---------------------------------------------------------------------------
# Deterministic templates
# ---------------------------------------------------------------------------


def _contact_name(
    db: Session, conversation: Conversation | None, message: Message | None
) -> str | None:
    contact_id = None
    if conversation is not None:
        contact_id = conversation.contact_id
    elif message is not None:
        contact_id = message.contact_id
    if not contact_id:
        return None
    contact = db.get(Contact, contact_id)
    if contact is None:
        return None
    name = (contact.name or "").strip()
    return name.split()[0].title() if name else None


def _greeting(language: str, name: str | None) -> str:
    if language == "en":
        return f"Hello {name}," if name else "Hello,"
    if language == "mr":
        return f"नमस्कार {name}," if name else "नमस्कार,"
    return f"नमस्ते {name}," if name else "नमस्ते,"


def _property_detail(payload: dict[str, Any], *, language: str = "en", short: bool = False) -> str:
    prop = payload.get("property") or {}
    if not prop:
        return ""
    parts: list[str] = []
    bhk = prop.get("bhk")
    if bhk:
        parts.append(f"{float(bhk):g} BHK")
    type_label = PROPERTY_TYPE_LABELS.get(str(prop.get("property_type") or ""), "")
    if type_label:
        parts.append(type_label.split(" /")[0])
    transaction = _TRANSACTION_LABELS_BY_LANG.get(language, _TRANSACTION_LABELS).get(
        str(prop.get("transaction_type") or ""), ""
    )
    if transaction:
        parts.append(transaction)
    locality = prop.get("locality")
    if locality:
        parts.append(f"in {locality}" if language == "en" else str(locality))
    area = prop.get("area_sqft")
    if area and not short:
        parts.append(f"({float(area):,.0f} sq ft)")
    return " ".join(parts).strip()


def _property_price_line(payload: dict[str, Any], language: str) -> str:
    prop = payload.get("property") or {}
    price = prop.get("price_inr")
    deposit = prop.get("deposit_inr")
    maintenance = prop.get("maintenance_inr")
    rent = prop.get("transaction_type") == "rent"
    lines: list[str] = []
    if price:
        if language == "en":
            lines.append(("Rent" if rent else "Asking price") + f" is {format_inr(price)}.")
        elif language == "mr":
            lines.append(("भाडे" if rent else "किंमत") + f" {format_inr(price)} आहे.")
        else:
            lines.append(("किराया" if rent else "कीमत") + f" {format_inr(price)} है।")
    if deposit and rent:
        if language == "en":
            lines.append(f"Deposit is {format_inr(deposit)}.")
        elif language == "mr":
            lines.append(f"डिपॉझिट {format_inr(deposit)} आहे.")
        else:
            lines.append(f"डिपॉजिट {format_inr(deposit)} है।")
    if maintenance:
        if language == "en":
            lines.append(f"Maintenance is {format_inr(maintenance)}.")
        elif language == "mr":
            lines.append(f"मेंटेनन्स {format_inr(maintenance)} आहे.")
        else:
            lines.append(f"मेंटेनेंस {format_inr(maintenance)} है।")
    return " ".join(lines)


def _requirement_detail(payload: dict[str, Any], *, language: str = "en") -> str:
    req = payload.get("requirement") or {}
    if not req:
        return ""
    parts: list[str] = []
    for bhk in req.get("bhk") or []:
        try:
            parts.append(f"{float(bhk):g} BHK")
        except (TypeError, ValueError):
            continue
    types = req.get("property_types") or []
    if types:
        labels = [PROPERTY_TYPE_LABELS.get(str(item), str(item)) for item in types]
        parts.append(", ".join(label.split(" /")[0] for label in labels))
    is_rent = str(req.get("intent") or "buy") == "rent"
    if language == "en":
        parts.append("to rent" if is_rent else "to buy")
    localities = req.get("localities") or []
    if localities:
        joined = ", ".join(str(item) for item in localities)
        if language == "en":
            parts.append(f"in {joined}")
        elif language == "mr":
            parts.append(f"{joined} मध्ये")
        else:
            parts.append(f"{joined} में")
    budget = req.get("budget_max_inr")
    if budget:
        if language == "en":
            parts.append(f"with a budget of {format_inr(budget)}")
        elif language == "mr":
            parts.append(f"बजेट {format_inr(budget)}")
        else:
            parts.append(f"बजट {format_inr(budget)}")
    if is_rent and language != "en":
        parts.append("(भाड्याने)" if language == "mr" else "(किराये के लिए)")
    return " ".join(parts).strip()


def _ask_next_step(language: str, payload: dict[str, Any] | None) -> str:
    intent = (payload or {}).get("intent")
    if intent == "property_offer":
        if language == "en":
            return "Would you like the photos, exact location and a site-visit slot?"
        if language == "mr":
            return "फोटो, नक्की लोकेशन आणि भेटीची वेळ पाठवू का?"
        return "फोटो, सटीक लोकेशन और विज़िट का समय भेजें?"
    if intent == "requirement":
        if language == "en":
            return "Which possession date works for you?"
        if language == "mr":
            return "ताबा कधी अपेक्षित आहे?"
        return "आपको कब तक पजेशन चाहिए?"
    if language == "en":
        return "Please share the location, budget and configuration you need."
    if language == "mr":
        return "कृपया लोकेशन, बजेट आणि कोणत्या प्रकारचे घर हवे ते सांगा."
    return "कृपया लोकेशन, बजट और किस तरह का घर चाहिए बताइए."


def template_reply(
    db: Session,
    *,
    language: str,
    contact_name: str | None,
    payload: dict[str, Any] | None,
) -> str:
    """Deterministic WhatsApp reply that only references extracted facts."""
    context = business_context(db)
    greeting = _greeting(language, contact_name)
    payload = payload or {}
    intent = payload.get("intent")

    if intent == "property_offer":
        detail = _property_detail(payload, language=language)
        price_line = _property_price_line(payload, language)
        if language == "en":
            body = (
                f"{greeting} thanks for your message. We noted the {detail}. "
                f"{price_line} {_ask_next_step(language, payload)}"
            )
        elif language == "mr":
            body = (
                f"{greeting} आपल्या संदेशाबद्दल धन्यवाद. आम्ही {detail} नोंदवले आहे. "
                f"{price_line} {_ask_next_step(language, payload)}"
            )
        else:
            body = (
                f"{greeting} आपके संदेश के लिए धन्यवाद। हमने {detail} नोट किया है। "
                f"{price_line} {_ask_next_step(language, payload)}"
            )
    elif intent == "requirement":
        detail = _requirement_detail(payload, language=language)
        ask = _ask_next_step(language, payload)
        if language == "en":
            body = (
                f"{greeting} thank you for sharing your requirement. We noted: {detail}. "
                f"Our team will share matching options shortly. {ask}"
            )
        elif language == "mr":
            body = (
                f"{greeting} तुमची गरज नोंदवून घेतली आहे: {detail}. "
                f"आमची टीम लवकरच जुळणारे पर्याय पाठवेल. {ask}"
            )
        else:
            body = (
                f"{greeting} आपकी आवश्यकता नोट कर ली है: {detail}. "
                f"हमारी टीम जल्द ही मैचिंग विकल्प भेजेगी। {ask}"
            )
    elif intent == "enquiry":
        if language == "en":
            body = (
                f"{greeting} thank you for contacting {context['business_name']}. "
                f"Please share the property/locality you are asking about so we can send "
                f"the latest details. {_ask_next_step(language, payload)}"
            )
        elif language == "mr":
            body = (
                f"{greeting} {context['business_name']} शी संपर्क केल्याबद्दल धन्यवाद. "
                "कृपया कोणत्या मालमत्तेबद्दल विचारत आहात ते सांगा, म्हणजे अद्ययावत माहिती पाठवू. "
                f"{_ask_next_step(language, payload)}"
            )
        else:
            body = (
                f"{greeting} {context['business_name']} से संपर्क करने के लिए धन्यवाद। "
                "कृपया किस प्रॉपर्टी के बारे में पूछ रहे हैं बताइए, ताकि हम ताज़ा "
                f"जानकारी भेज सकें। {_ask_next_step(language, payload)}"
            )
    else:
        if language == "en":
            body = (
                f"{greeting} thank you for contacting {context['business_name']} in "
                f"{context['business_city']}. {_ask_next_step(language, payload)}"
            )
        elif language == "mr":
            body = (
                f"{greeting} {context['business_name']}, {context['business_city']} शी संपर्क "
                f"केल्याबद्दल धन्यवाद. {_ask_next_step(language, payload)}"
            )
        else:
            body = (
                f"{greeting} {context['business_name']}, {context['business_city']} से संपर्क "
                f"करने के लिए धन्यवाद। {_ask_next_step(language, payload)}"
            )

    if context.get("owner_phone"):
        if language == "en":
            body += f" You can also call {context['owner_phone']}."
        elif language == "mr":
            body += f" तुम्ही {context['owner_phone']} वरही कॉल करू शकता."
        else:
            body += f" आप {context['owner_phone']} पर भी कॉल कर सकते हैं।"
    return _sanitize_reply(body)


def _sanitize_reply(text: str) -> str:
    """WhatsApp-safe text: no markdown, single paragraph, bounded length."""
    value = strip_code_fences(text or "")
    value = _AI_DISCLAIMER_RE.sub("", value)
    value = _MARKDOWN_RE.sub("", value)
    value = value.replace("\r", " ").replace("\n", " ")
    value = _SPACE_RE.sub(" ", value).strip()
    if len(value) > MAX_REPLY_CHARS:
        value = value[: MAX_REPLY_CHARS - 1].rstrip() + "…"
    return value


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def generate_reply(
    db: Session,
    conversation: Conversation | None,
    message: Message | None,
    extraction_payload: Any = None,
    tone: str = "professional",
) -> tuple[str, str, str]:
    """Draft one reply.  Returns ``(body, language, provider)``.

    Uses the configured LLM when possible; otherwise (or on any LLM failure)
    falls back to the deterministic per-language template.  Never raises for
    provider problems.
    """
    payload = _payload_dict(db, message, extraction_payload)
    language = resolve_language(db, message, payload)
    contact_name = _contact_name(db, conversation, message)
    message_text = _message_text(db, message) or clean_message_text(
        str((payload or {}).get("summary") or "")
    )
    llm = None
    try:
        llm = get_llm(db, purpose="reply")
    except Exception:  # pragma: no cover - registry is defensive
        logger.warning("Could not resolve an LLM for reply drafting", exc_info=True)
    if llm is not None:
        try:
            result = llm.complete(
                system=reply_system_prompt(db),
                user=reply_user_prompt(
                    db,
                    message_text=message_text,
                    language=language,
                    tone=tone,
                    contact_name=contact_name,
                    payload=payload,
                ),
                temperature=0.6,
                max_tokens=350,
                json_mode=False,
            )
            body = _sanitize_reply(result.text)
            if body:
                return body, language, getattr(llm, "name", "llm")
            logger.info("LLM returned an empty reply; using template")
        except Exception as exc:
            logger.warning("LLM reply drafting failed (%s); using template", exc)

    body = template_reply(
        db,
        language=language,
        contact_name=contact_name,
        payload=payload,
    )
    return body, language, "template"


def approval_required(db: Session) -> bool:
    """True when drafted replies must be approved before sending."""
    return settings_store.get_bool(db, "require_reply_approval", True)


def ai_replies_enabled(db: Session) -> bool:
    return settings_store.get_bool(db, "enable_ai_replies", True)


def draft_for_message(
    db: Session,
    message: Message,
    extraction_payload: Any = None,
) -> ReplyDraft:
    """Create a draft reply row for one inbound message.

    The draft always starts in ``draft`` status; the pipeline sends it only
    after approval (or immediately when ``require_reply_approval`` is off).
    When AI replies are disabled the row is created as ``discarded`` so the
    inbox shows why nothing was generated.
    """
    conversation: Conversation | None = None
    if message.conversation_id:
        conversation = db.get(Conversation, message.conversation_id)
    payload = _payload_dict(db, message, extraction_payload)
    language = resolve_language(db, message, payload)

    draft = ReplyDraft(
        conversation_id=message.conversation_id,
        contact_id=message.contact_id,
        in_reply_to_message_id=message.id,
        body="",
        language=language,
        status=ReplyStatus.DRAFT,
    )
    db.add(draft)
    db.flush()

    if not ai_replies_enabled(db):
        draft.status = ReplyStatus.DISCARDED
        draft.error = "AI replies are disabled in Settings."
        db.flush()
        return draft

    try:
        body, language, provider = generate_reply(
            db, conversation, message, extraction_payload
        )
    except Exception as exc:  # pragma: no cover - generate_reply is defensive
        logger.warning("Reply generation failed", exc_info=True)
        draft.status = ReplyStatus.DISCARDED
        draft.error = f"Reply generation failed: {exc}"[:400]
        db.flush()
        return draft

    if not body:
        draft.status = ReplyStatus.DISCARDED
        draft.error = "No reply could be generated."
        db.flush()
        return draft

    draft.body = body
    draft.language = language
    draft.provider = provider
    draft.status = ReplyStatus.DRAFT
    db.flush()
    return draft
