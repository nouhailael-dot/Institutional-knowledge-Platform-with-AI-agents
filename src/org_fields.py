"""An organization's fields for its category, from the approved field definitions (16 Dec 2026).

The Directory showed six fields whatever the category, and its Edit form only those. GHUS:
an organization's page shows every field its category has that holds something, and Edit
lists them all, empty ones too. The list is the "Field definitions" document
(ghus-backend agents/collection/definitions/field_definitions.json): the fields every
organization has and its own category's, each kept in the organization column of the same
name. Fields the page already shows elsewhere (name, place, description...) are left out.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

DEFINITIONS = (Path(__file__).resolve().parents[1] / "ghus-backend" / "agents" / "collection"
               / "definitions" / "field_definitions.json")

# Shown in the page's own places (heading, strip, description, Facts, Notes, sources) or
# set by the platform, not typed: not repeated among the category's fields.
SHOWN_ELSEWHERE = frozenset({
    "name", "other_names", "website", "description", "category", "category_type",
    "primary_sector", "other_sectors", "topics", "city", "state", "region", "country",
    "source_urls", "ghus_notes", "current_activities", "technical_focus", "technical_approach",
    "funding_summary",
    "parent_organization", "operated_by",
})


@lru_cache(maxsize=1)
def _rows() -> tuple[dict, ...]:
    data = json.loads(DEFINITIONS.read_text(encoding="utf-8"))
    return tuple(r for r in data["fields"] if r["record_type"] == "actor" and r["layer"] == "light")


def _label(text: str) -> str:
    # "Company: Company Size" -> "Company Size": the category is on the page already.
    return text.split(": ", 1)[1] if ": " in text else text


def category_fields(category: str | None, columns) -> list[tuple[str, str]]:
    """[(column, label)] for this category, in the document's order: the fields every
    organization has, then its category's. Only columns the organization table has."""
    have = set(columns)
    out: list[tuple[str, str]] = []
    for row in _rows():
        key = row["doc_key"]
        if row["category"] not in ("*", category or "*") or key in SHOWN_ELSEWHERE:
            continue
        if key in have and key not in {k for k, _ in out}:
            out.append((key, _label(row["label"])))
    return out


def every_category_column(columns) -> frozenset[str]:
    """Every column some category's field is kept in: what the Edit form may change."""
    have = set(columns)
    return frozenset(r["doc_key"] for r in _rows()
                     if r["doc_key"] in have and r["doc_key"] not in SHOWN_ELSEWHERE)


def organization_columns(cur) -> dict[str, str]:
    """{column: its type (udt_name)} of directory.organization."""
    cur.execute("SELECT column_name, udt_name FROM information_schema.columns "
                "WHERE table_schema = 'directory' AND table_name = 'organization'")
    rows = cur.fetchall()
    return {(r["column_name"] if isinstance(r, dict) else r[0]):
            (r["udt_name"] if isinstance(r, dict) else r[1]) for r in rows}


def _entry_line(entry) -> str:
    if not isinstance(entry, dict):
        return " ".join(str(entry or "").split())
    name, kind, words = entry.get("name"), entry.get("kind"), entry.get("description")
    when = entry.get("date") or entry.get("dates") or entry.get("year")
    head = (f"{name} ({kind})" if name and kind else name or "")
    text = ": ".join(t for t in (head, words) if t) if head else (
        " - ".join(str(t) for t in (when, words) if t) if words else "")
    if not text:
        text = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in entry.items()
                         if v not in (None, "", [], {}) and k not in ("page", "quotes", "status"))
    return " ".join(str(text).split())


def display(value, column: str | None = None) -> str | None:
    """A field's value as the page shows it: entries one per line (as bullets), lists
    with "; ", Yes or No, the rest as text. An entry field imported as one line of text
    ("A (kind): ...; B (kind): ...") is split as Review splits it."""
    from writer.boxes import ENTRY_COLUMNS, split_entries

    if value in (None, "", [], {}):
        return None
    if isinstance(value, str) and column in ENTRY_COLUMNS and value.strip()[:1] not in "[{":
        parts = split_entries(value)
        if len(parts) > 1:
            return display([p if isinstance(p, dict) else {"description": p} for p in parts])
    if isinstance(value, str):
        stripped = value.strip()
        if stripped[:1] in "[{":
            try:
                return display(json.loads(stripped))
            except ValueError:
                pass
        return stripped or None
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict) and isinstance(value.get("entries"), list):
        value = value["entries"]
    if isinstance(value, list):
        if any(isinstance(v, dict) for v in value):
            lines = [line for line in (_entry_line(v) for v in value) if line]
            return "\n".join(f"- {line}" for line in lines) or None
        return "; ".join(str(v).strip() for v in value if str(v or "").strip()) or None
    if isinstance(value, dict):
        return _entry_line(value) or None
    return str(value)
