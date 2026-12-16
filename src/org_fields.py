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

# Not listed among the fields: the sources are listed under the page, GHUS Notes has its own
# box (Edit's Review part), and the platform sets the rest.
NOT_LISTED = frozenset({"source_urls", "ghus_notes"})
# Columns the page knows by another name (src/directory_writes.PAGE_FIELDS, browse.py).
PAGE_KEYS = {"name": "name", "other_names": "alt_names", "category": "actor_type",
             "category_type": "category_type", "website": "website", "city": "city",
             "state": "state", "country": "country_raw", "region": "region",
             "description": "description", "technical_focus": "primary_technical_focus",
             "technical_approach": "technical_approach", "current_activities": "current_activities",
             "funding_summary": "funding_summary", "primary_sector": "primary_sector"}
# Kept as they are by the Edit form (changed elsewhere: the sectors on Review's cards).
READ_ONLY = frozenset({"primary_sector", "other_sectors"})


@lru_cache(maxsize=1)
def _rows() -> tuple[dict, ...]:
    data = json.loads(DEFINITIONS.read_text(encoding="utf-8"))
    return tuple(r for r in data["fields"] if r["record_type"] == "actor" and r["layer"] == "light")


def _label(text: str) -> str:
    # "Company: Company Size" -> "Company Size": the category is on the page already.
    return text.split(": ", 1)[1] if ": " in text else text


def _section(text: str) -> str:
    # "Common to every organization - Identity" -> "Identity"; a category's own section
    # keeps its name ("Company / Corporate Organization").
    return text.split(" - ", 1)[1] if text.startswith("Common to every organization - ") else text


def category_fields(category: str | None, columns) -> list[tuple[str, str, str]]:
    """[(column, label, section)] for this category, in the document's order: the fields
    every organization has, then its category's. Only columns the organization table has."""
    have = set(columns)
    out: list[tuple[str, str, str]] = []
    for row in _rows():
        key = row["doc_key"]
        if row["category"] not in ("*", category or "*") or key in NOT_LISTED:
            continue
        if key in have and key not in {k for k, _, _ in out}:
            out.append((key, _label(row["label"]), _section(row["section"])))
    return out


def every_category_column(columns) -> frozenset[str]:
    """The columns the Edit form saves by their own name: every listed field that the page
    does not know by another name and that is not read only."""
    have = set(columns)
    return frozenset(r["doc_key"] for r in _rows()
                     if r["doc_key"] in have and r["doc_key"] not in NOT_LISTED
                     and r["doc_key"] not in PAGE_KEYS and r["doc_key"] not in READ_ONLY)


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


# ---------------------------------------------------------------- saving an edit
#
# 16 Dec 2026 (GHUS): an edited field keeps its form. An entry field (Recent Activity,
# Current Activities...) is saved as its entries, one per line: a line the person left as
# it was keeps that entry with every part it had (dates, partners, its page); a new or
# changed line becomes an entry of its own. A field of parts (Company Size...) left as it
# was keeps its parts. Only free text is saved as text.

import re as _re

_DATED = _re.compile(r"^(?P<date>[^-:]{3,40}?(?:19|20)\d{2})\s+-\s+(?P<description>.+)$")
_PART = _re.compile(r"^\s*([a-z][a-z _]{1,40}):\s*(.+?)\s*$", _re.I)


def _lines(text: str) -> list[str]:
    out = []
    for line in str(text or "").splitlines():
        line = _re.sub(r"^\s*[-•*·]\s+", "", line).strip()
        if line:
            out.append(line)
    return out


def _new_entry(line: str):
    from writer.boxes import _NAMED_ENTRY

    named = _NAMED_ENTRY.match(line)
    if named:
        return {k: named.group(k).strip() for k in ("name", "kind", "description")}
    dated = _DATED.match(line)
    if dated:
        return {"date": dated.group("date").strip(), "description": dated.group("description").strip()}
    return {"description": line}


def _old_entries(current) -> list:
    from writer.boxes import split_entries

    if isinstance(current, dict) and isinstance(current.get("entries"), list):
        return current["entries"]
    if isinstance(current, list):
        return current
    if isinstance(current, str) and current.strip():
        return [p if isinstance(p, dict) else {"description": p} for p in split_entries(current)]
    return []


def edited_value(column: str, text: str, current=None):
    """What an edited json field is saved as (see above); None when it was emptied."""
    from writer.boxes import ENTRY_COLUMNS, split_entries

    text = str(text or "").strip()
    if not text:
        return None
    if column in ENTRY_COLUMNS:
        lines = _lines(text)
        if len(lines) == 1:
            parts = split_entries(lines[0])
            lines = [p if isinstance(p, str) else
                     f"{p['name']} ({p['kind']}): {p['description']}" for p in parts]
        kept = {_entry_line(e): e for e in _old_entries(current)}
        return {"entries": [kept.get(l) or _new_entry(l) for l in lines]}
    if isinstance(current, (dict, list)) and display(current, column) == text:
        return current                                   # left as it was: its parts stay
    if isinstance(current, dict):
        parts = [_PART.match(p) for p in text.split(";")]
        if parts and all(parts):
            wanted = {m.group(1).strip().replace(" ", "_"): m.group(2) for m in parts}
            if set(wanted) & set(current):
                return wanted
    return text
