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

import importlib.util
import re
from functools import lru_cache
from pathlib import Path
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
    # 16 Dec 2026: two boxes whose agreed fields had columns but no choice made, so their
    # values were read and dropped. The whole value goes to the column that holds it as
    # written: Parent Organization (a text name), Development Stage (TRL takes a number only).
    "parent_name": "parent_organization", "published_stage_or_trl": "development_stage",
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


# The boxes that hold several dated or named entries, by their column (15 Dec 2026). Their
# values are {"entries": [...]}; one imported from a spreadsheet may be a line of text.
ENTRY_COLUMNS = frozenset({"recent_activity", "funding_signal", "international_connections",
                           "commercial_validation", "initiatives_working_groups",
                           "current_activities"})

_ENTRY_SPLIT = re.compile(r";\s+(?=[A-Z0-9])")
_NAMED_ENTRY = re.compile(r"^(?P<name>[^():;]{2,120}?)\s*\((?P<kind>[^()]{1,40})\)\s*:\s*(?P<description>.+)$",
                          re.S)


def split_entries(text: str) -> list:
    """One line of text holding several entries, as a spreadsheet writes them: split at
    "; " before a capital or a figure, "Name (kind): description" read as those parts.
    Twin: ghus-backend agents/common/fact_parts.py split_entries."""
    out: list = []
    for part in _ENTRY_SPLIT.split(str(text or "").strip()):
        part = part.strip().rstrip(";").strip()
        if not part:
            continue
        named = _NAMED_ENTRY.match(part)
        out.append({key: named.group(key).strip() for key in ("name", "kind", "description")}
                   if named else part)
    return out


# ------------------------------------------------- the agreed field list (16 Dec 2026)
# Which fields an organization is read for comes from GHUS's agreed fields file
# (``ghus-backend/agents/collection/definitions/field_definitions.json``), for Explore and
# Map and for Monitor and Update alike: a field added to the file is looked for by both,
# with no code change. Before, each page had its own list in code and the file gave only
# the wording, so Description and Parent Organization were never asked.

_DEFINITIONS_MODULE = (Path(__file__).resolve().parents[1] / "ghus-backend" / "agents"
                       / "collection" / "field_definitions.py")

# Agreed fields that are not read from an organization's pages, by the file's own key:
NOT_FROM_PAGES = frozenset({
    # set by the search or the card itself
    "name", "website", "category", "category_type", "classification_note", "primary_sector",
    "source_urls", "topics", "match_strength",
    # written by people
    "ghus_notes",
    # built from other fields: the region from the state, the summary from the
    # Funding Signal entries
    "region", "funding_summary",
})
# Not read yet: the Location box reads one address (city, state, country).
NOT_READ_YET = frozenset({"is_multi_location", "other_locations"})
ADDRESS = frozenset({"city", "state", "country"})
# Agreed fields the old database kept in one box with another, which the new database
# keeps in their own column: read in their own box here. Operated By shared Parent
# Organization's box, so a national laboratory's operator would have been saved as its
# parent.
OWN_BOX = {"operated_by": "operated_by"}

# Old per-category boxes that read into one agreed field (GHUS, 16 Dec 2026): Current
# Activities is the one list of projects for every category; a research centre's research
# focus is its Technical Focus.
READ_AS = {"current_project": "current_activities", "current_initiative": "current_activities",
           "relevant_program": "current_activities",
           "active_recent_projects": "current_activities",
           "relevant_centers_programs": "current_activities",
           "topic_research_focus": "primary_technical_focus"}


@lru_cache(maxsize=1)
def _definitions():
    """The backend's ``field_definitions`` module, loaded from its file: the one place the
    agreed fields file and its storage names (``STORAGE``) are read. It uses only the
    standard library, so the platform and the backend load the same code."""
    import sys

    name = "ghus_field_definitions"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, _DEFINITIONS_MODULE)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module            # a dataclass needs its module registered
        spec.loader.exec_module(module)
    return sys.modules[name]


def column_of(box: str) -> str | None:
    """The organization column a box is kept in on the new database: the agreed field's
    own name (the file uses the new database's names), or, where one box serves two
    agreed fields, the column ``BOX_COLUMNS`` names."""
    if box in OWN_BOX.values():
        return next(c for c, b in OWN_BOX.items() if b == box)
    columns = [c for c, b in _definitions().STORAGE["actor"].items()
               if b == box and c not in OWN_BOX]
    if len(columns) == 1:
        return columns[0]
    return BOX_COLUMNS.get(box) if columns else None


def agreed_boxes(category: str | None) -> list[dict]:
    """The boxes an organization of this category is read for, in the file's order:
    ``{"box", "label", "definition", "common"}``. The address fields are read together as
    the "location" box; ``NOT_FROM_PAGES`` and ``NOT_READ_YET`` are left out; two agreed
    fields kept in one box are asked together, each under its own label."""
    fd = _definitions()
    grouped: dict[str, list] = {}
    for d in fd.definitions("actor", layer="light", category=category or None):
        if d.doc_key in NOT_FROM_PAGES or d.doc_key in NOT_READ_YET:
            continue
        if d.doc_key in ADDRESS:
            box = "location"
        elif d.doc_key in OWN_BOX:
            box = OWN_BOX[d.doc_key]
        elif d.storage:
            box = READ_AS.get(d.storage, d.storage)
        else:
            continue                      # an agreed field with no box: see unread_fields
        grouped.setdefault(box, []).append(d)
    out = []
    for box, items in grouped.items():
        label = " / ".join(dict.fromkeys(d.label for d in items))
        definition = (items[0].definition if len(items) == 1 else
                      " ".join(f"{d.label}: {d.definition}" for d in items))
        out.append({"box": box, "label": "Location" if box == "location" else label,
                    "definition": definition,
                    "common": all(d.category == fd.ALL for d in items)})
    return out


def unread_fields(category: str | None) -> list[str]:
    """Agreed fields of this category that no box reads: said, never silently dropped."""
    fd = _definitions()
    return [d.label for d in fd.definitions("actor", layer="light", category=category or None)
            if d.doc_key not in NOT_FROM_PAGES and d.doc_key not in NOT_READ_YET
            and d.doc_key not in ADDRESS and not d.storage]
