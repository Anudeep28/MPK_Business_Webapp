"""Public website-enquiry form schemas (no authentication, hard rate limits)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class WebsiteEnquiry(BaseModel):
    """A lead submitted from the business's public website form.

    The ``website`` field is a honeypot: real users never see or fill it, bots
    usually do, so a non-empty value is silently accepted but not processed.
    """

    name: str | None = Field(None, max_length=160)
    phone: str | None = Field(None, max_length=30)
    email: str | None = Field(None, max_length=200)
    message: str = Field(min_length=2, max_length=4000)
    property_code: str | None = Field(None, max_length=40, description="Optional listing reference, e.g. MPK-P-00042")
    source: str | None = Field(None, max_length=80, description="Optional page/campaign identifier")
    consent: bool = True
    website: str | None = Field(None, max_length=200, description="Honeypot - must stay empty")


class WebsiteEnquiryResponse(BaseModel):
    ok: bool = True
    reference: str | None = None
    message: str = "Thank you for your enquiry. Our team will contact you shortly."
