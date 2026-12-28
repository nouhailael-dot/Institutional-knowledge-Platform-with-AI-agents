"""Field definitions, category catalog and the JSON schemas the models answer in."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agents.common.geography import normalize_state, region_for_state

BACKEND = Path(__file__).resolve().parents[3]
DEFAULT_DEFINITIONS = BACKEND / "agents" / "collection" / "definitions" / "field_definitions.json"
DEFAULT_CATEGORIES = BACKEND / "config" / "actor_categories.yaml"
# Definitions this agent reads differently from field_definitions.json (8 Dec 2026,
# platform owner): a university's rankings are those of the whole university, and a
# university's sector is the field its work focuses on, as on the sheet (UC Davis:
# Agriculture; Stanford: AI), never Education.
DEFINITION_OVERRIDES = {
    "rankings": (
        "The university's overall position as a whole institution in the recognised "
        "world rankings: the Times Higher Education (THE) World University Rankings first, "
        "then the QS World University Rankings, U.S. News Best Global Universities and "
        "ARWU, each with publisher, ranking name, edition year and the exact position as "
        "published (a number, a tie such as '=25', or a band such as '201-250'), for "
        "example 'THE World University Rankings 2026: 2' for MIT. Used to compare "
        "academic partners. Only for the university itself (Main Institution). Not: "
        "subject, department, college or programme rankings, national or 'public "
        "university' lists, 'top-ranked' claims, a ranking without year or position, or "
        "the university's rank given to one of its units."),
}

# Never filled by the agent. match_reason and match_strength belong to topic
# mapping, not to this general enrichment.
NEVER_FILLED = {"name", "ghus_notes", "match_reason", "match_strength"}
# Zahra's and David's mappings (8 Dec 2026): who mapped the organization, from which
# workbook, hub and section, and what they called it. Kept as they are, separately; the
# agent never writes them, and never writes any sheet but the one it enriches.
MAPPING_FIELDS = {
    "reference_id", "mapping_owner", "source_workbook", "source_sheet", "source_rows",
    "source_composition_lines", "source_hub", "source_section", "original_category",
    "original_location", "review_note",
}
NEVER_FILLED |= MAPPING_FIELDS
# Set by code, not researched.
DERIVED = {"region", "source_urls", "is_multi_location"}
# Asked only in the classify step.
CLASSIFY_FIELDS = {"category", "category_type", "classification_note"}
# Not in the reader's answer: identity is fixed before reading, the rest is derived.
NOT_READ = NEVER_FILLED | DERIVED | CLASSIFY_FIELDS | {"website"}

# Fields Claude Opus 5.5 always checks, whatever the quote check says.
OPUS_CHECKED = {
    "rankings", "description", "category", "category_type", "parent_organization", "operated_by",
    "funding_signal", "funding_summary",
    "um6p_ocp_connection", "founding_year", "development_stage", "trl", "funding_stage",
    "fund_size", "assets_under_management", "company_public_private",
    "institution_control", "national_designation", "sponsoring_agency",
    "tax_exempt_status", "named_members", "website",
    # Sectors and places are where attribution goes wrong most (8 Dec 2026: sectors
    # taken from a hub, project sites taken for offices). Checked in the same call.
    "primary_sector", "other_sectors", "other_locations",
    # 28 Dec 2026 (quality audit): a funder is part of the funding fact, and a link abroad is
    # often a partner's or the parent's.
    "main_funders", "international_connections",
}
# Fields a record is not useful without: searched first when missing.
ESSENTIAL = ("description", "city", "state", "country", "parent_organization",
             "current_activities", "funding_signal")
# Important fields searched on the open web when the organization's own pages lack them.
FOLLOW_UP = (
    "description", "city", "state", "country", "parent_organization", "operated_by",
    "current_activities", "recent_activity", "funding_signal", "founding_year",
    "funding_stage", "company_public_private", "institution_control",
    "sponsoring_agency", "national_designation", "fund_size", "assets_under_management",
    "company_size",
    # 28 Dec 2026 (quality audit): what an organization works on is what GHUS compares.
    "technical_focus", "technical_approach", "international_connections", "main_funders",
)
# Searched right after the essential fields, in the same search (no extra call).
STRATEGIC = ("technical_focus", "technical_approach", "international_connections")
# Also searched when none of the organization's own pages could be read.
NO_PAGES_EXTRA = (
    "other_names", "primary_sector", "topics", "other_locations",
)
# Values that must contain a number taken from their quote.
NUMERIC = {"founding_year", "fund_size", "assets_under_management", "trl", "financial_scale"}
# Lists to which new, checked items are added after what the sheet already has: the
# existing items are kept as they are, and an item already there is not repeated.
LIST_FIELDS = ("other_names", "topics", "other_locations", "international_connections",
               "named_members")
# Fields where the same words may rightly appear in another field (a place, a label).
REPEATS_ALLOWED = {"city", "state", "country", "region", "founding_location", "category",
                   "category_type", "website", "source_urls", "is_multi_location",
                   "classification_note", "primary_sector", "other_sectors"}

REGION_LABELS = {
    "northeast": "Northeast",
    "mid_atlantic": "Mid-Atlantic",
    "southeast": "Southeast",
    "midwest_great_lakes": "Midwest / Great Lakes",
    "south_central_texas_gulf": "South Central / Texas Gulf",
    "mountain_west": "Mountain West / Rocky Mountain",
    "west_coast_pacific": "West Coast / Pacific",
}
NON_US_REGION = "Not Applicable (Non-US)"
US_NAMES = {"us", "usa", "u.s.", "u.s.a.", "united states", "united states of america"}


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    category: str  # "*" for common fields, else a category code
    definition: str


@dataclass
class Category:
    code: str
    label: str
    definition: str
    types: list[tuple[str, str]] = field(default_factory=list)  # (label, meaning)
    also: tuple[str, ...] = ()  # other labels read as this category

    @property
    def type_labels(self) -> list[str]:
        # Not Applicable is a reviewer's choice, never the agent's.
        return [label for label, _ in self.types if label.casefold() != "not applicable"]


@dataclass
class Catalog:
    fields: dict[str, FieldDef]
    categories: dict[str, Category]  # by code
    version: str = ""

    @classmethod
    def load(cls, definitions: Path = DEFAULT_DEFINITIONS,
             categories: Path = DEFAULT_CATEGORIES) -> Catalog:
        data = json.loads(Path(definitions).read_text(encoding="utf-8"))
        fields, sections = {}, {}
        for item in data["fields"]:
            if item.get("record_type") == "actor" and item.get("layer") == "light":
                sections.setdefault(item["category"], str(item.get("section") or ""))
                fields[item["doc_key"]] = FieldDef(
                    item["doc_key"], item["label"].strip(), item["category"],
                    " ".join((DEFINITION_OVERRIDES.get(item["doc_key"], item["definition"])
                              + DEFINITION_ADDITIONS.get(item["doc_key"], "")).split()))
        raw = yaml.safe_load(Path(categories).read_text(encoding="utf-8"))
        cats = {}
        for c in raw["categories"]:
            # The approved definitions, the platform and the sheets write "Company /
            # Corporate Organization"; the category list still says "Corporate Actor".
            # The approved name is written, both are read (28 Dec 2026).
            label, approved = c["label"], sections.get(c["code"], "")
            if approved.split("/")[0].strip() != label.split("/")[0].strip():
                approved = label
            cats[c["code"]] = Category(
                c["code"], approved, " ".join(str(c.get("definition", "")).split()),
                [(t["label"], " ".join(str(t.get("meaning", "")).split()))
                 for t in c.get("types", [])], (label,))
        return cls(fields, cats, str(raw.get("version", "")))

    # --- lookups -------------------------------------------------------------
    def category_by_label(self, label: str | None) -> Category | None:
        text = (label or "").strip().casefold()
        for c in self.categories.values():
            if text in {n.casefold() for n in (c.label, c.code, *c.also)}:
                return c
        return None

    def common_keys(self) -> list[str]:
        return [k for k, f in self.fields.items() if f.category == "*"]

    def category_keys(self, code: str | None) -> list[str]:
        return [k for k, f in self.fields.items() if code and f.category == code]

    def read_keys(self, code: str | None) -> list[str]:
        """Fields the reader is asked for: common plus the category's own."""
        keys = self.common_keys() + self.category_keys(code)
        return [k for k in keys if k not in NOT_READ]

    # --- prompt text ---------------------------------------------------------
    def definitions_text(self, keys: list[str]) -> str:
        return "\n".join(f"- {k} ({self.fields[k].label}): {self.fields[k].definition}"
                         for k in keys if k in self.fields)

    def catalog_text(self) -> str:
        lines = []
        for c in self.categories.values():
            lines.append(f"* {c.label}: {c.definition}")
            for label, meaning in c.types:
                if label.casefold() != "not applicable":
                    lines.append(f"    - {label}: {meaning}")
        return "\n".join(lines)


# Sentences added after an approved definition (8 Dec 2026, platform owner).
DEFINITION_ADDITIONS = {
    "primary_sector": (
        " Never Sustainability (GHUS may remove it): name the field the work is in, for "
        "example Energy, Water or Environment. For a university or one of its units, it is "
        "the field its research and programmes focus on most (for example Agriculture for UC "
        "Davis, AI for Stanford), never Education: every university teaches."),
    "other_sectors": " Never Sustainability (GHUS may remove it).",
}


# --- JSON schemas (structured outputs) -------------------------------------
EVIDENCE = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"url": {"type": "string"}, "quote": {"type": "string"}},
        "required": ["url", "quote"],
        "additionalProperties": False,
    },
}


def reader_schema(keys: list[str]) -> dict:
    """Only found fields are listed; a field left out is not found."""
    return {
        "type": "object",
        "properties": {
            "fields": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "key": {"type": "string", "enum": list(keys)},
                        "value": {"type": "string"},
                        "evidence": EVIDENCE,
                    },
                    "required": ["key", "value", "evidence"],
                    "additionalProperties": False,
                },
            },
            "pages_are_about_this_organization": {"type": "boolean"},
        },
        "required": ["fields", "pages_are_about_this_organization"],
        "additionalProperties": False,
    }


def classify_schema(catalog: Catalog) -> dict:
    labels = [c.label for c in catalog.categories.values()] + ["not_found"]
    return {
        "type": "object",
        "properties": {
            "category": {"type": "string", "enum": labels},
            "category_type": {"type": "string"},
            "classification_note": {"type": "string"},
            "evidence": EVIDENCE,
        },
        "required": ["category", "category_type", "classification_note", "evidence"],
        "additionalProperties": False,
    }


# What the checker must establish about each funding entry, besides its verdict: a quote
# with the right name and the right amount passed as funding received although the money
# was a consortium's, a department's or only authorized (28 Dec 2026, quality audit).
FUNDING_ROLES = ("recipient", "shares_award", "participant", "beneficiary", "administrator",
                 "funder", "unclear")
FUNDING_STATUS = ("received", "awarded", "announced", "pledged", "authorized", "unclear")
FUNDING_FACTS = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "entry": {"type": "string"},
            "recipient": {"type": "string"},
            "role": {"type": "string", "enum": list(FUNDING_ROLES)},
            "own_amount": {"type": "string", "enum": ["stated", "not_stated"]},
            "status": {"type": "string", "enum": list(FUNDING_STATUS)},
        },
        "required": ["entry", "recipient", "role", "own_amount", "status"],
        "additionalProperties": False,
    },
}

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "funding": FUNDING_FACTS,
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "verdict": {"type": "string",
                                "enum": ["keep", "correct", "reject", "review"]},
                    "corrected_value": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["key", "verdict", "corrected_value", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["funding", "verdicts"],
    "additionalProperties": False,
}


# --- derived fields ---------------------------------------------------------
def is_us(country: str | None) -> bool:
    return (country or "").strip().casefold() in US_NAMES


def derive_region(country: str | None, state: str | None) -> str | None:
    """Region from the state (US), Not Applicable outside the US, else None."""
    if not (country or "").strip():
        # A US state name alone still places the organization.
        code = region_for_state(state) if normalize_state(state) else None
        return REGION_LABELS.get(code or "")
    if not is_us(country):
        return NON_US_REGION
    return REGION_LABELS.get(region_for_state(state) or "")


# --- checks made by code, without a model (8 Dec 2026) ------------------------------
SHEET_US = "United States"   # how the COMPASS sheet writes the country
_WEBSITE = re.compile(r"^https?://[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?(/\S*)?$", re.IGNORECASE)


def valid_website(url: str | None) -> bool:
    """A full web address: http(s), a host with a dot, no spaces."""
    return bool(_WEBSITE.match((url or "").strip()))


def normalize_geo(key: str, value: str, country: str | None = None) -> str:
    """The sheet's own form: a US state as its two-letter code, the US as United States."""
    if key == "country":
        return SHEET_US if is_us(value) else value
    if key == "state" and (not (country or "").strip() or is_us(country)):
        return normalize_state(value) or value
    return value


def geography_issues(city: Any, state: Any, region: Any, country: Any) -> list[str]:
    """Where city, state, region and country disagree with each other."""
    city, state, region, country = (str(v or "").strip() for v in (city, state, region, country))
    code = normalize_state(state) if state else None
    issues = []
    if code and country and not is_us(country):
        issues.append(f"state {state} is a US state but the country is {country}")
    if state and is_us(country) and not code:
        issues.append(f"state {state} is not a US state but the country is {country}")
    if region:
        expected = derive_region(country, state) if (state or country) else None
        if expected and region != expected:
            issues.append(f"region {region} does not match {state or country} ({expected})")
    tail = re.search(r",\s*([A-Za-z .]+)$", city)
    other = normalize_state(tail.group(1)) if tail else None
    if other and code and other != code:
        issues.append(f"city {city} is in {other}, but the state is {state}")
    return issues


def category_issue(catalog: Catalog, category: Any, category_type: Any) -> str | None:
    """A category outside the approved list, or a type that is not one of its types."""
    category, ctype = str(category or "").strip(), str(category_type or "").strip()
    if not category:
        return None
    cat = catalog.category_by_label(category)
    if cat is None:
        return f"category {category} is not in the approved list"
    if ctype and ctype.casefold() != "not applicable" \
            and not any(t.casefold() == ctype.casefold() for t, _ in cat.types):
        return f"{ctype} is not a type of {cat.label}"
    return None
