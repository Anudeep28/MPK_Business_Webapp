"""Extraction pipeline tests: heuristic, LLM validation/fallback, apply, replies.

Fully offline: the LLM is faked at the registry boundary, no HTTP client is
created, and the database is an isolated in-memory SQLite schema.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault(
    "MPK_DATABASE_URL",
    "sqlite:///"
    + str(Path(tempfile.gettempdir()) / "mpk_test_a_extraction.sqlite3").replace("\\", "/"),
)
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from pydantic import ValidationError  # noqa: E402
from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.models import (  # noqa: E402
    Base,
    Contact,
    Conversation,
    Extraction,
    Locality,
    Message,
    Property,
    Requirement,
    ReviewItem,
    ReplyDraft,
)
from app.models.enums import ReplyStatus  # noqa: E402
from app.schemas.extraction import ExtractionPayload  # noqa: E402
from app.services import replies, settings_store  # noqa: E402
from app.services.ai.base import LLMResult  # noqa: E402
from app.services.extraction import llm_extractor  # noqa: E402
from app.services.extraction.apply import ApplyOutcome, apply_extraction  # noqa: E402
from app.services.extraction.heuristic import heuristic_extract  # noqa: E402
from app.services.extraction.llm_extractor import (  # noqa: E402
    ExtractionOutcome,
    extract_message,
    validate_output,
)
from app.services.extraction.normalizer import build_title  # noqa: E402

EXAMPLE_FLAT = (
    "2 BHK flat available for sale in Kothrud, 950 sqft, 85 lakh, 3rd floor, "
    "semi furnished, good society, contact 98220xxxxx"
)
EXAMPLE_PLOT = "plot 2.5 guntha in Hinjawadi 45 lakh negotiable, survey no 123/4"
EXAMPLE_REQUIREMENT = "requirement 3BHK Baner budget 1.4 crore ready possession"
EXAMPLE_RENT = "2bhk rent available wakad 25k per month deposit 1 lakh"
EXAMPLE_LAND = "1 acre agricultural land near Saswad 60 lakh"
EXAMPLE_SHOP = "shop 400 sqft kharadi 45k rent"


@pytest.fixture(autouse=True)
def _clean_provider_env(monkeypatch):
    """Keep LLM/STT env overrides from leaking into tests; they must stay offline."""
    for key in (
        "DEEPSEEK_API_KEY",
        "MPK_DEEPSEEK_API_KEY",
        "ELEVENLABS_API_KEY",
        "MPK_ELEVENLABS_API_KEY",
        "MPK_LLM_PROVIDER",
        "LLM_PROVIDER",
        "MPK_STT_PROVIDER",
        "MPK_TTS_PROVIDER",
        "MPK_OPENAI_COMPATIBLE_BASE_URL",
        "OPENAI_COMPATIBLE_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    session.add_all(
        [
            Locality(
                city="Pune", name="Kothrud", name_norm="kothrud", pincode="411038",
                aliases=["Kothrudh"],
            ),
            Locality(
                city="Pune", name="Hinjawadi", name_norm="hinjawadi", pincode="411057",
                aliases=["Hinjewadi"],
            ),
            Locality(city="Pune", name="Baner", name_norm="baner", pincode="411045"),
            Locality(city="Pune", name="Wakad", name_norm="wakad", pincode="411057"),
            Locality(city="Pune", name="Saswad", name_norm="saswad", pincode="412301"),
            Locality(city="Pune", name="Kharadi", name_norm="kharadi", pincode="411014"),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def inbound(db, text: str, *, name: str = "Ramesh Patil"):
    contact = Contact(phone_e164="+919822012345", name=name, roles=["broker"])
    db.add(contact)
    db.flush()
    conversation = Conversation(contact_id=contact.id, channel="whatsapp")
    db.add(conversation)
    db.flush()
    message = Message(
        conversation_id=conversation.id,
        contact_id=contact.id,
        direction="inbound",
        kind="text",
        body=text,
        status="received",
    )
    db.add(message)
    db.flush()
    return contact, conversation, message


class FakeLLM:
    """Minimal LLMProvider stand-in; returns canned texts in order."""

    name = "deepseek"
    model = "deepseek-chat"

    def __init__(self, responses: list[str | Exception]):
        self.responses = list(responses)
        self.calls = 0

    def complete(self, **kwargs) -> LLMResult:
        self.calls += 1
        if not self.responses:
            raise RuntimeError("no more canned responses")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMResult(text=item, provider=self.name, model=self.model, latency_ms=5)


VALID_LLM_JSON = (
    '{"intent": "property_offer", "language": "en", "confidence": 0.9,'
    ' "property": {"transaction_type": "sale", "property_type": "flat",'
    ' "locality": "Kothrud", "bhk": 2, "area_value": 950, "area_unit": "sqft",'
    ' "price_inr": 8500000}}'
)


# ---------------------------------------------------------------------------
# Heuristic extraction of typical broker messages
# ---------------------------------------------------------------------------


def test_heuristic_flat_offer():
    payload = heuristic_extract(EXAMPLE_FLAT, contact_name="Ramesh")
    assert payload.intent == "property_offer"
    assert payload.language == "en"
    assert payload.confidence >= 0.6
    assert payload.missing_fields == []
    prop = payload.property
    assert prop.transaction_type == "sale"
    assert prop.property_type == "flat"
    assert prop.locality == "Kothrud"
    assert prop.bhk == 2
    assert prop.area_value == 950
    assert prop.area_unit == "sqft"
    assert prop.area_sqft == 950.0
    assert prop.price_inr == 8_500_000
    assert prop.floor_no == 3
    assert prop.furnishing == "semi_furnished"


def test_heuristic_plot_offer():
    payload = heuristic_extract(EXAMPLE_PLOT)
    assert payload.intent == "property_offer"
    prop = payload.property
    assert prop.property_type == "plot"
    assert prop.locality == "Hinjawadi"
    assert prop.area_value == 2.5
    assert prop.area_unit == "guntha"
    assert prop.area_sqft == 2722.5
    assert prop.plot_area_sqft == 2722.5
    assert prop.price_inr == 4_500_000
    assert prop.price_negotiable is True
    assert prop.survey_number == "123/4"
    assert payload.missing_fields == []


def test_heuristic_requirement():
    payload = heuristic_extract(EXAMPLE_REQUIREMENT)
    assert payload.intent == "requirement"
    assert payload.confidence >= 0.6
    req = payload.requirement
    assert req.intent == "buy"
    assert req.property_types == ["flat"]
    assert req.localities == ["Baner"]
    assert req.bhk == [3.0]
    assert req.budget_max_inr == 14_000_000
    assert payload.missing_fields == []


def test_heuristic_rent_offer_keeps_deposit_separate():
    payload = heuristic_extract(EXAMPLE_RENT)
    assert payload.intent == "property_offer"
    prop = payload.property
    assert prop.transaction_type == "rent"
    assert prop.property_type == "flat"
    assert prop.locality == "Wakad"
    assert prop.price_inr == 25_000
    assert prop.deposit_inr == 100_000


def test_heuristic_agricultural_land():
    payload = heuristic_extract(EXAMPLE_LAND)
    assert payload.intent == "property_offer"
    prop = payload.property
    assert prop.property_type == "agricultural_land"
    assert prop.locality == "Saswad"
    assert prop.area_unit == "acre"
    assert prop.area_sqft == 43_560.0
    assert prop.price_inr == 6_000_000


def test_heuristic_shop_rent():
    payload = heuristic_extract(EXAMPLE_SHOP)
    assert payload.intent == "property_offer"
    prop = payload.property
    assert prop.transaction_type == "rent"
    assert prop.property_type == "shop"
    assert prop.locality == "Kharadi"
    assert prop.area_sqft == 400.0
    assert prop.price_inr == 45_000


@pytest.mark.parametrize(
    ("text", "intent"),
    [
        ("Pre-approved personal loan! Click here to apply", "spam"),
        ("Hello, good morning sir", "general"),
        ("Is the 2 BHK flat in Baner still available? kya price hai?", "enquiry"),
        ("3BHK chahiye Baner me budget 1.5 crore", "requirement"),
        ("फ्लॅट भाड्याने आहे, २५ हजार", "property_offer"),
        ("मला फ्लॅट भाड्याने हवा आहे कोथरूड मध्ये २ बीएचके २० हजार", "requirement"),
        ("looking for 1000 sqft office space in Kharadi budget 60k per month", "requirement"),
        ("plot 45 lakh negotiable survey no 12/3", "property_offer"),
        ("12345", "general"),
    ],
)
def test_heuristic_classification(text, intent):
    assert heuristic_extract(text).intent == intent


def test_heuristic_marathi_message_fields():
    payload = heuristic_extract("फ्लॅट भाड्याने आहे, २५ हजार")
    assert payload.language == "mr"
    prop = payload.property
    assert prop.property_type == "flat"
    assert prop.transaction_type == "rent"
    assert prop.price_inr == 25_000


def test_heuristic_marathi_requirement():
    text = "मला फ्लॅट भाड्याने हवा आहे कोथरूड मध्ये २ बीएचके २० हजार"
    payload = heuristic_extract(text)
    assert payload.intent == "requirement"
    assert payload.language == "mr"
    req = payload.requirement
    assert req.intent == "rent"
    assert req.property_types == ["flat"]
    assert req.localities == ["Kothrud"]
    assert req.bhk == [2.0]
    assert req.budget_max_inr == 20_000


def test_heuristic_monthly_rent_requirement():
    text = "looking for 1000 sqft office space in Kharadi budget 60k per month"
    payload = heuristic_extract(text)
    assert payload.intent == "requirement"
    req = payload.requirement
    assert req.intent == "rent"
    assert req.property_types == ["office"]
    assert req.localities == ["Kharadi"]
    assert req.budget_max_inr == 60_000


def test_heuristic_never_invents_price():
    payload = heuristic_extract("2 BHK flat available in Kothrud")
    assert payload.intent == "property_offer"
    assert payload.property.price_inr is None
    assert "price_inr" in payload.missing_fields


# ---------------------------------------------------------------------------
# LLM extraction: validation, retry, fallback
# ---------------------------------------------------------------------------


def test_validate_output_accepts_fenced_json():
    raw = "```json\n" + VALID_LLM_JSON + "\n```"
    payload = validate_output(raw)
    assert payload.intent == "property_offer"
    assert payload.property.price_inr == 8_500_000


def test_validate_output_maps_intent_aliases():
    payload = validate_output(
        '{"intent": "listing", "confidence": 0.8,'
        ' "property": {"property_type": "apartment"}}'
    )
    assert payload.intent == "property_offer"
    assert payload.property.property_type == "flat"


@pytest.mark.parametrize(
    "raw",
    [
        "not json at all",
        "[1, 2, 3]",
        '{"intent": "property_offer", "property": {"price_inr": "eighty lakh"}}',
        '{"intent": "property_offer", "confidence": 2.0, "property": {"bhk": "two"}}',
    ],
)
def test_validate_output_rejects_invalid(raw):
    with pytest.raises((ValueError, ValidationError)):
        validate_output(raw)


def test_extract_message_without_llm_uses_heuristic(db):
    outcome = extract_message(db, text=EXAMPLE_FLAT, contact_name="Ramesh")
    assert isinstance(outcome, ExtractionOutcome)
    assert outcome.provider == "heuristic"
    assert outcome.model is None
    assert outcome.error is None
    assert outcome.payload.intent == "property_offer"
    assert outcome.payload.property.locality == "Kothrud"


def test_extract_message_retries_then_succeeds(db, monkeypatch):
    fake = FakeLLM(["this is not json", VALID_LLM_JSON])
    monkeypatch.setattr(llm_extractor, "get_llm", lambda db, purpose="extraction": fake)

    outcome = extract_message(db, text=EXAMPLE_FLAT)
    assert fake.calls == 2
    assert outcome.provider == "deepseek"
    assert outcome.model == "deepseek-chat"
    assert outcome.error is None
    assert outcome.payload.intent == "property_offer"
    assert outcome.payload.property.price_inr == 8_500_000
    assert outcome.raw_output == VALID_LLM_JSON


def test_extract_message_falls_back_after_two_invalid_outputs(db, monkeypatch):
    fake = FakeLLM(["garbage", "still garbage"])
    monkeypatch.setattr(llm_extractor, "get_llm", lambda db, purpose="extraction": fake)

    outcome = extract_message(db, text=EXAMPLE_FLAT)
    assert fake.calls == 2
    assert outcome.provider == "heuristic"
    assert outcome.error is not None
    assert "LLM extraction failed" in outcome.error
    # The heuristic result is still useful, not an empty payload.
    assert outcome.payload.intent == "property_offer"
    assert outcome.payload.property.price_inr == 8_500_000
    assert outcome.raw_output == "still garbage"


def test_extract_message_falls_back_on_provider_exception(db, monkeypatch):
    fake = FakeLLM([RuntimeError("network down"), RuntimeError("network down")])
    monkeypatch.setattr(llm_extractor, "get_llm", lambda db, purpose="extraction": fake)

    outcome = extract_message(db, text=EXAMPLE_PLOT)
    assert outcome.provider == "heuristic"
    assert outcome.error is not None
    assert "network down" in outcome.error
    assert outcome.payload.property.price_inr == 4_500_000


# ---------------------------------------------------------------------------
# Normalizer / apply
# ---------------------------------------------------------------------------


def test_build_title_example():
    payload = heuristic_extract(EXAMPLE_FLAT)
    assert build_title(payload.property, city="Pune") == "2 BHK Flat in Kothrud, Pune"


def test_apply_property_creates_rows(db):
    contact, _conversation, message = inbound(db, EXAMPLE_FLAT)
    outcome = extract_message(db, text=EXAMPLE_FLAT)
    result = apply_extraction(db, outcome=outcome, contact=contact, message=message)
    db.commit()

    assert isinstance(result, ApplyOutcome)
    assert result.property_id is not None
    prop = db.get(Property, result.property_id)
    assert prop is not None
    assert prop.title == "2 BHK Flat in Kothrud, Pune"
    assert prop.locality == "Kothrud"
    assert prop.locality_id is not None
    assert prop.pincode == "411038"
    assert prop.price_inr == 8_500_000
    assert prop.area_sqft == 950.0
    assert prop.area_input_value == 950.0
    assert prop.area_input_unit == "sqft"
    assert prop.price_per_sqft == pytest.approx(8947.37, rel=1e-3)

    extraction = db.execute(select(Extraction)).scalar_one()
    assert extraction.kind == "property"
    assert extraction.provider == "heuristic"
    assert extraction.status == "applied"
    assert extraction.source_text == EXAMPLE_FLAT
    assert extraction.parsed["intent"] == "property_offer"
    assert extraction.applied_property_id == prop.id

    assert message.intent == "property_offer"
    assert message.language == "en"


def test_apply_requirement_creates_and_updates(db):
    contact, _conversation, message = inbound(db, EXAMPLE_REQUIREMENT)
    outcome = extract_message(db, text=EXAMPLE_REQUIREMENT)
    result = apply_extraction(db, outcome=outcome, contact=contact, message=message)
    db.commit()
    requirement = db.get(Requirement, result.requirement_id)
    assert requirement is not None
    assert requirement.intent == "buy"
    assert requirement.contact_id == contact.id
    assert requirement.budget_max == 14_000_000
    assert requirement.localities == ["Baner"]
    assert requirement.property_types == ["flat"]
    extraction = db.execute(select(Extraction)).scalar_one()
    assert extraction.kind == "requirement"

    # A second message from the same buyer updates the same requirement.
    message2 = Message(
        conversation_id=message.conversation_id,
        contact_id=contact.id,
        direction="inbound",
        kind="text",
        body="requirement 4bhk baner budget 2 crore",
        status="received",
    )
    db.add(message2)
    db.flush()
    outcome2 = extract_message(db, text=message2.body)
    result2 = apply_extraction(db, outcome=outcome2, contact=contact, message=message2)
    db.commit()
    assert result2.requirement_id == result.requirement_id
    count = db.execute(select(func.count(Requirement.id))).scalar_one()
    assert count == 1


def test_apply_low_confidence_creates_review_item(db):
    text = "2 bhk flat available in kothrud"
    contact, _conversation, message = inbound(db, text)
    outcome = extract_message(db, text=text)
    result = apply_extraction(db, outcome=outcome, contact=contact, message=message)
    db.commit()

    assert result.property_id is not None
    review_items = db.execute(select(ReviewItem)).scalars().all()
    extraction_reviews = [item for item in review_items if item.kind == "extraction"]
    assert extraction_reviews, "low confidence extraction must land in the review queue"
    assert extraction_reviews[0].id in result.review_item_ids
    extraction = db.execute(select(Extraction)).scalar_one()
    assert extraction.status == "needs_review"


def test_apply_general_message_creates_no_business_row(db):
    text = "Hello, good morning sir"
    contact, _conversation, message = inbound(db, text)
    outcome = extract_message(db, text=text)
    result = apply_extraction(db, outcome=outcome, contact=contact, message=message)
    db.commit()
    assert result.property_id is None
    assert result.requirement_id is None
    assert result.review_item_ids == []
    extraction = db.execute(select(Extraction)).scalar_one()
    assert extraction.kind == "general"
    assert extraction.status == "applied"
    assert message.intent == "general"


def test_apply_survives_missing_data_engineering_modules(db, monkeypatch):
    for name in ("app.services.dedupe", "app.services.integrity", "app.services.matching"):
        monkeypatch.setitem(sys.modules, name, None)

    contact, _conversation, message = inbound(db, EXAMPLE_FLAT)
    outcome = extract_message(db, text=EXAMPLE_FLAT)
    result = apply_extraction(db, outcome=outcome, contact=contact, message=message)
    db.commit()

    assert result.property_id is not None
    assert result.duplicates == []
    assert any("unavailable" in warning for warning in result.warnings)
    extraction = db.execute(select(Extraction)).scalar_one()
    assert extraction.status == "applied"


def test_apply_reviews_offer_without_property_data(db):
    contact, _conversation, message = inbound(db, "property offer bhejo")
    outcome = ExtractionOutcome(
        payload=ExtractionPayload(intent="property_offer", confidence=0.9, language="en"),
        provider="deepseek",
        model="deepseek-chat",
        raw_output="{}",
    )
    result = apply_extraction(db, outcome=outcome, contact=contact, message=message)
    db.commit()
    assert result.property_id is None
    assert any("no property data" in warning for warning in result.warnings)
    extraction = db.execute(select(Extraction)).scalar_one()
    assert extraction.kind == "property"
    assert extraction.status == "needs_review"
    assert db.execute(select(func.count(ReviewItem.id))).scalar_one() >= 1


# ---------------------------------------------------------------------------
# Replies
# ---------------------------------------------------------------------------


def test_generate_reply_english_template(db):
    contact, conversation, message = inbound(db, EXAMPLE_FLAT, name="Ramesh Patil")
    payload = heuristic_extract(EXAMPLE_FLAT)
    body, language, provider = replies.generate_reply(db, conversation, message, payload)
    assert provider == "template"
    assert language == "en"
    assert body.startswith("Hello Ramesh")
    assert "2 BHK" in body
    assert "₹85,00,000" in body
    assert "*" not in body


def test_generate_reply_hindi_requirement(db):
    text = "2bhk chahiye baner me budget 1.5 crore"
    _contact, conversation, message = inbound(db, text)
    payload = heuristic_extract(text)
    body, language, provider = replies.generate_reply(db, conversation, message, payload)
    assert language == "hi"
    assert provider == "template"
    assert "नमस्ते" in body
    assert "₹1,50,00,000" in body


def test_generate_reply_marathi(db):
    text = "हे फ्लॅट भाड्याने आहे, किंमत 25 हजार"
    _contact, conversation, message = inbound(db, text)
    payload = heuristic_extract(text)
    body, language, _provider = replies.generate_reply(db, conversation, message, payload)
    assert language == "mr"
    assert "नमस्कार" in body


def test_generate_reply_does_not_invent_price(db):
    text = "2 BHK flat available in Kothrud"
    _contact, conversation, message = inbound(db, text)
    payload = heuristic_extract(text)
    body, _language, _provider = replies.generate_reply(db, conversation, message, payload)
    assert "₹" not in body


def test_generate_reply_uses_llm_when_available(db, monkeypatch):
    class FakeReplyLLM:
        name = "deepseek"
        model = "deepseek-chat"

        def complete(self, **kwargs) -> LLMResult:
            return LLMResult(
                text="**Hello** there, we have received your message.",
                provider="deepseek",
                model="deepseek-chat",
                latency_ms=9,
            )

    monkeypatch.setattr(replies, "get_llm", lambda db, purpose="reply": FakeReplyLLM())
    _contact, conversation, message = inbound(db, EXAMPLE_FLAT)
    payload = heuristic_extract(EXAMPLE_FLAT)
    body, language, provider = replies.generate_reply(db, conversation, message, payload)
    assert provider == "deepseek"
    assert language == "en"
    assert body == "Hello there, we have received your message."


def test_draft_for_message_persists_draft(db):
    contact, conversation, message = inbound(db, EXAMPLE_FLAT)
    payload = heuristic_extract(EXAMPLE_FLAT)
    draft = replies.draft_for_message(db, message, payload)
    db.commit()
    assert isinstance(draft, ReplyDraft)
    assert draft.id is not None
    assert draft.status == ReplyStatus.DRAFT
    assert draft.in_reply_to_message_id == message.id
    assert draft.conversation_id == conversation.id
    assert draft.contact_id == contact.id
    assert draft.language == "en"
    assert draft.body
    assert replies.approval_required(db) is True


def test_draft_for_message_respects_disabled_ai_replies(db):
    settings_store.set_value(db, "enable_ai_replies", False)
    db.commit()
    _contact, _conversation, message = inbound(db, EXAMPLE_FLAT)
    draft = replies.draft_for_message(db, message)
    assert draft.status == ReplyStatus.DISCARDED
    assert draft.error
    assert draft.body == ""


def test_approval_setting_is_respected(db):
    assert replies.approval_required(db) is True
    settings_store.set_value(db, "require_reply_approval", False)
    db.commit()
    assert replies.approval_required(db) is False
