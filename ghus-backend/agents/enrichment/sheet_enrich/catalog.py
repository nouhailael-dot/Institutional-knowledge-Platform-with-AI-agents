"""Field definitions, category catalog and the JSON schemas the models answer in."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from agents.common.geography import normalize_state, region_for_state

BACKEND = Path(__file__).resolve().parents[3]
DEFAULT_DEFINITIONS = BACKEND / "agents" / "collection" / "definitions" / "field_definitions.json"
DEFAULT_CATEGORIES = BACKEND / "config" / "actor_categories.yaml"

# Never filled by the agent. match_reason and match_strength belong to topic
# mapping, not to this general enrichment.
NEVER_FILLED = {"name", "ghus_notes", "match_reason", "match_strength"}
# Set by code, not researched.
DERIVED = {"region", "source_urls", "is_multi_location"}
# Asked only in the classify step.
CLASSIFY_FIELDS = {"category", "category_type", "classification_note"}
# Not in the reader's answer: identity is fixed before reading, the rest is derived.
NOT_READ = NEVER_FILLED | DERIVED | CLASSIFY_FIELDS | {"website"}

# Fields Claude Opus 5.5 always checks, whatever the quote check says.
OPUS_CHECKED = {
    "description", "category", "category_type", "parent_organization", "operated_by",
    "funding_signal", "funding_summary",
    "um6p_ocp_connection", "founding_year", "development_stage", "trl", "funding_stage",
    "fund_size", "assets_under_management", "company_public_private",
    "institution_control", "national_designation", "sponsoring_agency",
    "tax_exempt_status", "named_members", "website",
}
# Important fields searched on the open web when the organization's own pages lack them.
FOLLOW_UP = (
    "description", "city", "state", "country", "parent_organization", "operated_by",
    "current_activities", "recent_activity", "funding_signal", "founding_year",
    "funding_stage", "company_public_private", "institution_control",
    "sponsoring_agency", "national_designation", "fund_size", "assets_under_management",
    "company_size",
)
# Also searched when none of the organization's own pages could be read.
NO_PAGES_EXTRA = (
    "other_names", "primary_sector", "topics", "technical_focus", "other_locations",
    "international_connections",
)
# Values that must contain a number taken from their quote.
NUMERIC = {"founding_year", "fund_size", "assets_under_management", "trl", "financial_scale"}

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
        fields = {}
        for item in data["fields"]:
            if item.get("record_type") == "actor" and item.get("layer") == "light":
                fields[item["doc_key"]] = FieldDef(
                    item["doc_key"], item["label"].strip(), item["category"],
                    " ".join(item["definition"].split()))
        raw = yaml.safe_load(Path(categories).read_text(encoding="utf-8"))
        cats = {}
        for c in raw["categories"]:
            cats[c["code"]] = Category(
                c["code"], c["label"], " ".join(str(c.get("definition", "")).split()),
                [(t["label"], " ".join(str(t.get("meaning", "")).split()))
                 for t in c.get("types", [])])
        return cls(fields, cats, str(raw.get("version", "")))

    # --- lookups -------------------------------------------------------------
    def category_by_label(self, label: str | None) -> Category | None:
        text = (label or "").strip().casefold()
        for c in self.categories.values():
            if text in (c.label.casefold(), c.code.casefold()):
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


CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["keep", "correct", "reject"]},
                    "corrected_value": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["key", "verdict", "corrected_value", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["verdicts"],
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
