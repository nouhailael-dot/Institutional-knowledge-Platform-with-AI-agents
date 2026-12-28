"""The approved field definitions, as the agents read them (GHUS, 2 Dec 2026).

The wording comes from GHUS's "Field definitions" document, copied unchanged by
``scripts.import_field_definitions`` into ``definitions/field_definitions.json``.
The document already uses the names of the coming database (``technical_focus``,
``match_reason``, ``academic_units_programs``...); today's database stores most of
these fields under older names, and some not at all. ``STORAGE`` is the one
translation: document field -> where it is stored today. When the database takes
the document's names, ``STORAGE`` becomes the identity and nothing else changes.

A document field with no storage today is still read and reported (Complete and
Update shows it), but nothing is written for it - never invented, never lost.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DEFINITIONS_FILE = Path(__file__).resolve().parent / "definitions" / "field_definitions.json"
ALL = "*"

# document field -> today's storage key, per record type. Organization boxes are
# the Light Pull box keys (actor_fact); the others are the Data Feed's columns.
STORAGE: dict[str, dict[str, str]] = {
    "actor": {
        # Identity and classification: columns, checked but never replaced (IDENTITY).
        "name": "name", "other_names": "alternate_names", "website": "website",
        "description": "description", "category": "actor_category",
        "category_type": "category_type", "classification_note": "category_note",
        "primary_sector": "primary_sector", "other_sectors": "additional_sectors",
        "parent_organization": "parent_name", "operated_by": "parent_name",
        "city": "city", "state": "state_code", "region": "region", "country": "country",
        "source_urls": "source_url", "ghus_notes": "ghus_notes",
        # Boxes every organization has.
        "match_reason": "why_matched", "current_activities": "current_activities",
        "recent_activity": "recent_activity", "funding_signal": "funding_signal",
        "funding_summary": "funding_summary", "technical_focus": "primary_technical_focus",
        "technical_approach": "technical_approach",
        "international_connections": "international_connection",
        "um6p_ocp_connection": "um6p_ocp_connection",
        # Category boxes (several document fields can share one box today).
        "academic_units_programs": "topic_unit_and_work",
        "institution_control": "institution_control",
        "institutional_designations": "land_grant_designation", "rankings": "rankings",
        "center_type": "parent_and_center_type", "main_funders": "main_funders",
        "sponsoring_agency": "sponsoring_agency", "national_designation": "formal_national_designation",
        "lab_program_area": "topic_program_area",
        "facility_type": "facility_type_operator", "testing_capabilities": "testing_demonstration_scope",
        "hospital_type": "hospital_type_scale", "hospital_scale": "hospital_type_scale",
        "academic_affiliation": "parent_academic_link", "clinical_research_focus": "clinical_research_focus",
        "company_public_private": "ownership_and_size", "company_size": "ownership_and_size",
        "products_segments": "topic_business_segment_product", "us_operations": "mapped_geography_operations",
        "technology_use_case": "technology_and_problem", "founding_year": "founding_year_location",
        "founding_location": "founding_year_location", "trl": "published_stage_or_trl",
        "development_stage": "published_stage_or_trl", "funding_stage": "funding_stage",
        "commercial_validation": "pilot_customer_evidence",
        "platform_offerings": "platform_offerings", "platform_scale": "scale_indicator",
        "investment_sector_focus": "sector_stage_focus", "investment_stage_focus": "sector_stage_focus",
        "fund_size": "published_fund_size", "assets_under_management": "published_fund_size",
        "investment_thesis": "topic_investment_thesis", "geographic_focus": "geographic_focus",
        "jurisdiction": "jurisdiction_parent_agency", "mandates_programs": "topic_mandate_program",
        "government_funding_programs": "visible_funding_programs",
        "foundation_mission": "mission_sector_focus", "grant_programs": "programs_grant_themes",
        "network_scope": "network_scope_locations", "member_types": "member_types",
        "initiatives_working_groups": "current_initiative_working_group",
        "named_members": "linked_members",
        # 16 Dec 2026: agreed nonprofit fields that had no box, read from IRS filings.
        "financial_scale": "financial_scale", "tax_exempt_status": "tax_exempt_status",
    },
    "event": {
        "name": "name", "event_type": "event_type", "description": "description",
        "sectors": "sectors", "topics": "themes", "start_date": "start_date",
        "end_date": "end_date", "frequency": "recurring_pattern", "event_format": "event_format",
        "venue": "venue", "city": "city", "state": "state_code", "country": "country",
        "website": "website", "registration_url": "registration_url",
        "access_type": "access_type", "attendance": "expected_attendance",
        "organizers": "organizer", "sponsors": "sponsoring_orgs",
    },
    "person": {
        "title": "role", "organization": "affiliation", "city": "city", "state": "state_code",
        "country": "country", "topics": "expertise", "bio": "bio",
        "public_profile_url": "bio_url", "linkedin_url": "linkedin_url", "email": "email",
    },
}

# Fields a completion reads and compares but never replaces: changing them would
# change WHICH record this is (a person decides), or they are GHUS's own words.
IDENTITY: dict[str, frozenset[str]] = {
    "actor": frozenset({"name", "website", "actor_category", "category_type", "ghus_notes"}),
    "event": frozenset({"name", "start_date", "end_date", "ghus_notes"}),
    "person": frozenset({"first_name", "last_name", "ghus_notes"}),
}
# Fields that hold several values: new ones are added, none is removed.
LISTS: dict[str, frozenset[str]] = {
    "actor": frozenset({"alternate_names", "additional_sectors"}),
    "event": frozenset({"sectors", "themes", "sponsoring_orgs", "organizer"}),
    "person": frozenset({"expertise"}),
}


@dataclass(frozen=True)
class Definition:
    record_type: str
    layer: str
    category: str
    section: str
    label: str
    doc_key: str
    definition: str

    @property
    def storage(self) -> str | None:
        return STORAGE.get(self.record_type, {}).get(self.doc_key)


@lru_cache(maxsize=4)
def _load(path: str = str(DEFINITIONS_FILE)) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def document() -> dict:
    """The imported document's name, checksum and import date."""
    data = _load()
    return {k: data.get(k) for k in ("source_file", "source_sha256", "imported_at")}


def definitions(record_type: str, *, layer: str = "light",
                category: str | None = None) -> list[Definition]:
    """The document's fields for this record type, in the document's order; for an
    organization, the common fields and its own category's fields only."""
    out = []
    for row in _load()["fields"]:
        if row["record_type"] != record_type or row["layer"] != layer:
            continue
        if record_type == "actor" and row["category"] not in (ALL, category or ALL):
            continue
        out.append(Definition(**{k: row[k] for k in Definition.__dataclass_fields__}))
    return out


def criteria(record_type: str, *, category: str | None = None,
             layer: str = "light") -> dict[str, str]:
    """{storage key: the approved instruction}. Two document fields stored in one
    box today are both given, each under its own label."""
    grouped: dict[str, list[Definition]] = {}
    for d in definitions(record_type, layer=layer, category=category):
        if d.storage:
            grouped.setdefault(d.storage, []).append(d)
    return {key: (items[0].definition if len(items) == 1 else
                  " ".join(f"{d.label}: {d.definition}" for d in items))
            for key, items in grouped.items()}


def not_stored(record_type: str, *, category: str | None = None,
               layer: str = "light") -> list[Definition]:
    """Document fields with no place in today's database: read and reported only."""
    return [d for d in definitions(record_type, layer=layer, category=category) if not d.storage]


def is_identity(record_type: str, key: str) -> bool:
    return key in IDENTITY.get(record_type, frozenset())


def is_list(record_type: str, key: str) -> bool:
    return key in LISTS.get(record_type, frozenset())
