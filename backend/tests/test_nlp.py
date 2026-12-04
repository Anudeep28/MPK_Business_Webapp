"""NLP tests: phones, prices, areas, language, localities and vocabulary.

Runs fully offline against an isolated in-memory SQLite database; only the
locality gazetteer is seeded so resolution can be exercised.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault(
    "MPK_DATABASE_URL",
    "sqlite:///" + str(Path(tempfile.gettempdir()) / "mpk_test_a_nlp.sqlite3").replace("\\", "/"),
)
os.environ["MPK_SEED_DEMO_DATA"] = "false"

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.models import Base, Locality  # noqa: E402
from app.services import nlp  # noqa: E402


@pytest.fixture()
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    session.add_all(
        [
            Locality(
                city="Pune",
                name="Kothrud",
                name_norm="kothrud",
                aliases=["Kothrudh", "Kothrud Pune"],
                pincode="411038",
            ),
            Locality(
                city="Pune",
                name="Hinjawadi",
                name_norm="hinjawadi",
                aliases=["Hinjewadi", "Hinjawdi"],
                pincode="411057",
            ),
            Locality(city="Pune", name="Baner", name_norm="baner", aliases=[], pincode="411045"),
            Locality(city="Pune", name="Wakad", name_norm="wakad", aliases=[], pincode="411057"),
        ]
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


# ---------------------------------------------------------------------------
# Phones
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+91 98220 12345", "+919822012345"),
        ("09822012345", "+919822012345"),
        ("91-9822012345", "+919822012345"),
        ("9822012345", "+919822012345"),
        ("tel: 98220-12345", "+919822012345"),
        ("+919822012345", "+919822012345"),
        ("020 2555 1234", "+912025551234"),
        ("+91-20-2555-1234", "+912025551234"),
        ("+971 50 123 4567", "+971501234567"),
        ("98220 12345 ext 12", "+919822012345"),
    ],
)
def test_normalize_phone_valid(raw, expected):
    assert nlp.normalize_phone(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   ", "12345", "98220xxxxx", "abcdef", "9999999999"])
def test_normalize_phone_invalid(raw):
    assert nlp.normalize_phone(raw) is None


def test_extract_phones_from_message():
    found = nlp.extract_phones(
        "Call me on 9822012345 or 020 2555 1234, price is 75,00,000, pincode 411038"
    )
    assert found == ["+919822012345", "+912025551234"]


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1.25 Cr", 12_500_000),
        ("1.25 crore", 12_500_000),
        ("85 lakh", 8_500_000),
        ("85L", 8_500_000),
        ("75,00,000", 7_500_000),
        ("₹75,00,000", 7_500_000),
        ("Rs 75,00,000", 7_500_000),
        ("35k", 35_000),
        ("35 thousand", 35_000),
        ("2.5 कोटी", 25_000_000),
        ("१.२५ कोटी", 12_500_000),
        ("85 लाख", 8_500_000),
        ("12 हजार", 12_000),
        ("sava lakh", 125_000),
        ("do crore", 20_000_000),
        ("teen lakh", 300_000),
        ("ek crore", 10_000_000),
        ("1 करोड़", 10_000_000),
        ("7500000", 7_500_000),
        ("budget around 1.4 cr", 14_000_000),
    ],
)
def test_parse_price_inr(raw, expected):
    assert nlp.parse_price_inr(raw) == expected


@pytest.mark.parametrize(
    "raw", [None, "", "no amount here", "2 BHK", "950 sqft", "3rd floor", "survey no 123/4"]
)
def test_parse_price_inr_empty(raw):
    assert nlp.parse_price_inr(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("85 lakh", {"price_inr": 8_500_000}),
        ("deposit 1 lakh", {"deposit_inr": 100_000}),
        ("rent 25k", {"rent_inr": 25_000}),
        ("maintenance 3k", {"maintenance_inr": 3_000}),
        (
            "2bhk rent available wakad 25k per month deposit 1 lakh maintenance 3k",
            {"rent_inr": 25_000, "deposit_inr": 100_000, "maintenance_inr": 3_000},
        ),
        (
            "shop 400 sqft kharadi 45k rent",
            {"rent_inr": 45_000},
        ),
    ],
)
def test_extract_price_fields(raw, expected):
    fields = nlp.extract_price_fields(raw)
    for key, value in expected.items():
        assert fields.get(key) == value


def test_parse_price_range():
    assert nlp.parse_price_range("budget 1.2 to 1.4 crore") == (12_000_000, 14_000_000)
    assert nlp.parse_price_range("1.2-1.4 cr") == (12_000_000, 14_000_000)
    assert nlp.parse_price_range("85 lakh") is None


def test_format_inr():
    assert nlp.format_inr(8_500_000) == "₹85,00,000"
    assert nlp.format_inr(14_000_000) == "₹1,40,00,000"
    assert nlp.format_inr(45_000) == "₹45,000"
    assert nlp.format_inr(None) == ""


# ---------------------------------------------------------------------------
# Areas
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "value", "unit"),
    [
        ("950 sqft", 950.0, "sqft"),
        ("950 sq ft", 950.0, "sqft"),
        ("2 BHK 950 square feet", 950.0, "sqft"),
        ("1200 चौ.फूट", 1200.0, "sqft"),
        ("2.5 guntha", 2.5, "guntha"),
        ("2.5 गुंठा", 2.5, "guntha"),
        ("गुंठा २.५", 2.5, "guntha"),
        ("एकर १", 1.0, "acre"),
        ("1 acre", 1.0, "acre"),
        ("1 एकर", 1.0, "acre"),
        ("100 sqm", 100.0, "sqm"),
        ("3 bigha", 3.0, "bigha"),
        ("2 gaj", 2.0, "gaj"),
    ],
)
def test_extract_area_mention(raw, value, unit):
    assert nlp.extract_area_mention(raw) == (value, unit)


@pytest.mark.parametrize(
    ("value", "unit", "sqft"),
    [
        (1, "guntha", 1089.0),
        (1, "acre", 43560.0),
        (1, "hectare", 107639.0),
        (1, "sqm", 10.76),
        (1, "gaj", 9.0),
        (1, "bigha", 17424.0),
        (1, "cent", 435.6),
        (2.5, "गुंठा", 2722.5),
        (950, "sqft", 950.0),
        (1200, "चौ.फूट", 1200.0),
    ],
)
def test_convert_area(value, unit, sqft):
    assert nlp.convert_area(value, unit) == sqft


def test_parse_area_sqft_defaults_and_invalid():
    assert nlp.parse_area_sqft(800, None) == 800.0
    assert nlp.parse_area_sqft(None, "sqft") is None
    assert nlp.convert_area(0, "acre") is None
    assert nlp.convert_area(2, "unobtainium") is None


# ---------------------------------------------------------------------------
# Language
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2 BHK flat available for sale in Kothrud, 950 sqft, 85 lakh", "en"),
        ("हे फ्लॅट खरेदीसाठी आहे, किंमत 85 लाख", "mr"),
        ("मला कोथरूडमध्ये 2 बीएचके फ्लॅट पाहिजे", "mr"),
        ("यह फ्लैट बेचना है, कीमत 85 लाख", "hi"),
        ("मुझे बनर में फ्लैट चाहिए", "hi"),
        ("2bhk chahiye hai budget 1 crore", "hi"),
        ("2 bhk flat aahe ka? mala pahije", "mr"),
        ("", "unknown"),
        (None, "unknown"),
        ("9822012345", "unknown"),
    ],
)
def test_detect_language(raw, expected):
    assert nlp.detect_language(raw) == expected


# ---------------------------------------------------------------------------
# Localities
# ---------------------------------------------------------------------------


def test_normalize_locality_exact(db):
    name, locality_id, confidence = nlp.normalize_locality(db, "Kothrud")
    assert name == "Kothrud"
    assert locality_id is not None
    assert confidence == 1.0


def test_normalize_locality_alias(db):
    name, _locality_id, confidence = nlp.normalize_locality(db, "hinjewadi")
    assert name == "Hinjawadi"
    assert confidence >= 0.9


def test_normalize_locality_with_noise_and_fuzzy(db):
    name, _locality_id, _confidence = nlp.normalize_locality(db, "near kothrud, pune")
    assert name == "Kothrud"
    name, _locality_id, _confidence = nlp.normalize_locality(db, "kothrudh")
    assert name == "Kothrud"


def test_normalize_locality_devanagari_alias(db):
    name, locality_id, confidence = nlp.normalize_locality(db, "कोथरूड")
    assert name == "Kothrud"
    assert locality_id is not None
    assert confidence >= 0.9
    assert nlp.normalize_locality(db, "हिंजवडी")[0] == "Hinjawadi"


def test_normalize_locality_pincode_only(db):
    name, locality_id, confidence = nlp.normalize_locality(db, "411038")
    assert (name, locality_id) == ("Kothrud", 1)
    assert confidence >= 0.9
    assert nlp.normalize_locality(db, "999999")[:2] == (None, None)


def test_normalize_locality_unknown(db):
    name, locality_id, confidence = nlp.normalize_locality(db, "Nowhereville")
    assert name == "Nowhereville"
    assert locality_id is None
    assert confidence < 0.5
    assert nlp.normalize_locality(db, None) == (None, None, 0.0)


def test_find_locality_mentions():
    text = "2 BHK flat in Kothrud and one plot near Hinjawadi"
    assert nlp.find_locality_mentions(text) == ["Kothrud", "Hinjawadi"]
    assert nlp.find_locality_mentions("हिंजवडी मध्ये प्लॉट") == ["Hinjawadi"]
    assert nlp.find_locality_mentions("no place here") == []


# ---------------------------------------------------------------------------
# Vocabulary / text cleaning
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2 BHK flat for sale", "flat"),
        ("फ्लॅट भाड्याने", "flat"),
        ("plot 2.5 guntha", "plot"),
        ("शेतजमिन विक्री", "agricultural_land"),
        ("dukan available", "shop"),
        ("office space", "office"),
        ("1 acre agricultural land", "agricultural_land"),
        ("random text", None),
    ],
)
def test_normalize_property_type(raw, expected):
    assert nlp.normalize_property_type(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("flat available for sale", "sale"),
        ("भाड्याने देणे", "rent"),
        ("shop for rent", "rent"),
        ("vikri karaychi aahe", "sale"),
        ("no transaction word", None),
    ],
)
def test_normalize_transaction_type(raw, expected):
    assert nlp.normalize_transaction_type(raw) == expected


def test_normalize_furnishing_availability_urgency():
    assert nlp.normalize_furnishing("semi furnished flat") == "semi_furnished"
    assert nlp.normalize_furnishing("fully furnished") == "furnished"
    assert nlp.normalize_furnishing("unfurnished") == "unfurnished"
    assert nlp.normalize_availability("ready possession") == "ready"
    assert nlp.normalize_availability("under construction") == "under_construction"
    assert nlp.normalize_urgency("urgent requirement") == "immediate"
    assert nlp.normalize_purpose("investment ke liye") == "investment"


def test_extract_bhk_values():
    assert nlp.extract_bhk_values("2 BHK flat, 3bhk also") == [2.0, 3.0]
    assert nlp.extract_bhk_values("१.५ बीएचके फ्लॅट") == [1.5]
    assert nlp.extract_bhk_values("1 rk flat") == [1.0]
    assert nlp.extract_bhk_values("no config") == []


def test_clean_message_text():
    raw = "Forwarded\n*2 BHK* flat available!!! https://wa.me/123\nSent from my iPhone"
    cleaned = nlp.clean_message_text(raw)
    assert "Forwarded" not in cleaned
    assert "https://" not in cleaned
    assert "Sent from" not in cleaned
    assert "*" not in cleaned
    assert cleaned.startswith("2 BHK flat available")
    assert nlp.clean_message_text(None) == ""
