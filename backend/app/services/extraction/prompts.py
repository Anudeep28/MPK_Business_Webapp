"""Prompts for AI extraction.

``PROMPT_VERSION`` is stored on every :class:`app.models.extraction.Extraction`
row so results can be replayed/compared when the prompt changes.
"""

from __future__ import annotations

PROMPT_VERSION = "extract-v1"

INTENT_VALUES = ("property_offer", "requirement", "enquiry", "general", "spam")

SYSTEM_PROMPT = """You are the data-entry assistant for an Indian real-estate brokerage in Pune.
You read ONE WhatsApp message or phone-call transcript written in English, Hindi,
Marathi or Hinglish and return a single JSON object with structured property
/requirement data.

Return JSON only, no markdown, no commentary. Shape:
{
  "intent": "property_offer | requirement | enquiry | general | spam",
  "language": "en | hi | mr",
  "summary": "one short sentence about the message",
  "confidence": 0.0,
  "contact_name": null,
  "property": {
    "title": null, "transaction_type": "sale|rent|null", "property_type": null,
    "city": "Pune", "locality": null, "pincode": null, "address": null, "landmark": null,
    "area_value": null, "area_unit": null, "area_sqft": null,
    "carpet_area_sqft": null, "plot_area_sqft": null,
    "bhk": null, "bathrooms": null, "balconies": null, "floor_no": null,
    "total_floors": null, "floor_text": null, "age_years": null,
    "furnishing": "furnished|semi_furnished|unfurnished|null",
    "parking": null, "facing": null, "ownership_type": null, "availability": null,
    "possession_date": null, "price_inr": null, "price_negotiable": null,
    "deposit_inr": null, "maintenance_inr": null,
    "rera_id": null, "survey_number": null, "cts_number": null, "khata_number": null,
    "land_use": null, "amenities": [], "notes": null
  },
  "requirement": {
    "intent": "buy|rent|null", "property_types": [], "localities": [], "pincodes": [],
    "budget_min_inr": null, "budget_max_inr": null,
    "area_min_sqft": null, "area_max_sqft": null, "bhk": [],
    "furnishing": null, "floor_preference": null, "parking_required": null,
    "loan_required": null,
    "urgency": "immediate|one_to_three_months|three_to_six_months|flexible|null",
    "purpose": "self_use|investment|both|null", "possession_by": null, "notes": null
  },
  "missing_fields": [],
  "warnings": [],
  "reply_suggestion": null
}

Rules:
- property_offer = someone is offering a property for sale/rent (broker/owner). fill "property".
- requirement = someone wants to buy/rent a property. fill "requirement".
- enquiry = asking a question about a property/price without a clear offer or requirement.
- general = greetings, thanks, small talk. spam = marketing/promotional junk not about a property.
- Money is ALWAYS integer rupees: "85 lakh" => 8500000, "1.4 crore" => 14000000, "25k" => 25000.
- Area is ALWAYS canonical square feet in area_sqft; also keep area_value/area_unit as written
  (units: sqft, sqm, sqyd, guntha, acre, hectare, bigha, cent).
- Never invent values. Use null / empty list when the message does not say it.
- "deposit"/"advance"/"security" amounts go to deposit_inr; monthly maintenance to maintenance_inr;
  for a rent offer the monthly rent goes to price_inr; for a sale the sale price goes to price_inr.
- property_types/transaction_type/furnishing/availability must use the enum spellings shown above.
- confidence: 0.9+ when intent and most fields are explicit; 0.5-0.8 when partially
  clear; <0.4 when guessing.
- Put fields that a property/requirement record needs but the message did not contain
  into missing_fields.
"""


def build_messages(
    text: str,
    *,
    contact_name: str | None = None,
    language: str | None = None,
) -> tuple[str, str]:
    """Return ``(system_prompt, user_prompt)`` for one message."""
    header = []
    if contact_name:
        header.append(f"Contact name: {contact_name}")
    if language:
        header.append(f"Detected language: {language}")
    header_text = "\n".join(header)
    user = (
        (header_text + "\n\n" if header_text else "")
        + "Message:\n"
        + '"""\n'
        + str(text)[:8000]
        + '\n"""\n\n'
        + "Return the JSON object now. JSON only."
    )
    return SYSTEM_PROMPT, user


def repair_prompt(user_prompt: str, validation_error: str) -> str:
    """Append the previous validation error so the model can fix its JSON."""
    return (
        user_prompt
        + "\n\nYour previous reply could not be used: "
        + str(validation_error)[:900]
        + "\nReturn ONLY a corrected JSON object that validates against the schema."
    )
