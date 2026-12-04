"""Duplicate detection and merge (data-engineering module).

Public interface (see docs/BUILD_CONTRACT.md §4.7):

* :func:`fingerprint_property` - stable SHA-256 blocking fingerprint.
* :func:`find_property_duplicates` - blocked + scored duplicate candidates.
* :func:`find_contact_duplicates` - phone-first fuzzy contact duplicates.
* :func:`merge_properties` / :func:`merge_contacts` - audited, atomic merges.

The properties/contacts/merge submodules hold the implementation; this package
re-exports the stable contract so callers never depend on file layout.
"""

from __future__ import annotations

from app.services.dedupe.contacts import find_contact_duplicates, score_contact_pair
from app.services.dedupe.fingerprints import (
    area_bucket,
    fingerprint_contact,
    fingerprint_property,
    normalize_identifier,
    price_bucket,
    proximity_band,
)
from app.services.dedupe.merge import choose_property_master, merge_contacts, merge_properties
from app.services.dedupe.properties import find_property_duplicates, score_property_pair

__all__ = [
    "area_bucket",
    "choose_property_master",
    "find_contact_duplicates",
    "find_property_duplicates",
    "fingerprint_contact",
    "fingerprint_property",
    "merge_contacts",
    "merge_properties",
    "normalize_identifier",
    "price_bucket",
    "proximity_band",
    "score_contact_pair",
    "score_property_pair",
]
