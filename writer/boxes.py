"""The new database's organization columns, seen from the agents' boxes (9 Dec 2026).

The Data Feed template and the organization readers (Light Pull, the Updating agent)
name their values by box (``ghus-backend/agents/collection/field_definitions.py``
STORAGE, read backwards). On the new database each box has one column. Where one box
serves two columns, the whole value goes to the one that can hold it as written: it is
never split by guessing (rule 7). A box with no column is reported, never dropped
silently. No database import here: the backend's agents use it too (the backend has a
``src`` of its own, so this lives with the writer).
"""
from __future__ import annotations

from typing import Any

# A box of the template -> the organization column it fills: the approved field
# definitions read backwards. Where one box serves two columns, the whole value goes to
# the one that can hold it as written (never split by guessing).
BOX_COLUMNS = {
    "recent_activity": "recent_activity", "funding_signal": "funding_signal",
    "international_connection": "international_connections",
    "um6p_ocp_connection": "um6p_ocp_connection",
    "topic_unit_and_work": "academic_units_programs", "institution_control": "institution_control",
    "land_grant_designation": "institutional_designations", "rankings": "rankings",
    "parent_and_center_type": "center_type", "main_funders": "main_funders",
    "sponsoring_agency": "sponsoring_agency", "formal_national_designation": "national_designation",
    "topic_program_area": "lab_program_area", "facility_type_operator": "facility_type",
    "testing_demonstration_scope": "testing_capabilities", "hospital_type_scale": "hospital_scale",
    "parent_academic_link": "academic_affiliation", "clinical_research_focus": "clinical_research_focus",
    "ownership_and_size": "company_size", "topic_business_segment_product": "products_segments",
    "mapped_geography_operations": "us_operations", "technology_and_problem": "technology_use_case",
    "founding_year_location": "founding_location", "funding_stage": "funding_stage",
    "pilot_customer_evidence": "commercial_validation", "platform_offerings": "platform_offerings",
    "scale_indicator": "platform_scale", "sector_stage_focus": "investment_sector_focus",
    "published_fund_size": "fund_size", "topic_investment_thesis": "investment_thesis",
    "geographic_focus": "geographic_focus", "jurisdiction_parent_agency": "jurisdiction",
    "topic_mandate_program": "mandates_programs", "visible_funding_programs": "government_funding_programs",
    "mission_sector_focus": "foundation_mission", "programs_grant_themes": "grant_programs",
    "network_scope_locations": "network_scope", "member_types": "member_types",
    "current_initiative_working_group": "initiatives_working_groups", "linked_members": "named_members",
}


def text_of(value) -> str | None:
    text = " ".join(str(value if value is not None else "").split())
    return text or None


def split_items(value, sep=";") -> list[str] | None:
    items = value if isinstance(value, list) else str(value or "").split(sep)
    out = [t for t in (text_of(v) for v in items if not isinstance(v, (dict, list))) if t]
    return out or None


def shape_value(kind: str | None, value) -> Any:
    """A value in its column's form, by the column's type (``udt_name``): a list column
    takes the ';' items, a number column only a whole number, jsonb keeps a dict, the
    rest is the text."""
    if isinstance(value, dict):
        if kind == "jsonb":
            return value
        value = value.get("description") or value.get("stage") or value.get("text")
    if kind == "_text":
        return split_items(value)
    if kind in ("int2", "int4"):
        text = text_of(value)
        return int(text) if text and text.isdigit() else None
    if isinstance(value, list) and kind != "jsonb":
        value = "; ".join(t for t in (text_of(v) for v in value if not isinstance(v, (dict, list))) if t)
    return text_of(value)
