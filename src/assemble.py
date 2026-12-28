"""Assemble one searchable text (doc_text) per record, for Ask's index.

New database (directory schema, 4 Dec 2026): one text per live organization,
event, person and hub. "Live" means not deleted, not merged into another record
and not Rejected; Parked and Imported records are included, with their status.

Every data field of the record is included when it has a value, labelled with
its name from the approved field definitions: the label is read from the
column's comment in the database (migration 001), so a field added there
reaches Ask without a change here. Platform-only columns (ids, check states,
date precision, contact details, GHUS's private notes) are left out.

Run `python -m src.assemble` to print a sample of each kind.
"""

from __future__ import annotations

import datetime as dt
import json

from src.db import get_connection

# The page and the answer writer call organizations "actor" (the old word);
# the index keeps that word so nothing downstream changes.
ENTITY_TYPE = {"organization": "actor", "event": "event", "person": "person", "hub": "hub"}

# Columns that are not part of what a record says.
SKIP = {
    "record_id", "record_type", "name", "full_name", "city_id", "website_domain", "source_urls",
    "um6p_ocp_status", "match_strength", "classification_note", "start_date_precision",
    "registration_deadline_precision", "ghus_notes", "email", "phone",
    "center_latitude", "center_longitude", "radius_miles",
    # Shown together as Location.
    "city", "state", "region", "country", "venue",
}
# Category prefixes in the field definitions ("Startup: Founding Year: ...").
CATEGORY_PREFIXES = {
    "University", "Research Center", "National Lab", "Facility", "Hospital", "Company",
    "Startup", "Platform", "Investor", "Government", "Foundation", "Association",
    "Investor or Foundation", "Foundation or Association",
}
# Hubs carry no field definitions; their columns are named plainly.
HUB_LABELS = {"primary_sectors": "Primary sectors", "secondary_sectors": "Secondary sectors",
              "official_websites": "Official websites"}


def _label(column: str, comment: str | None) -> str:
    """The field's name from its column comment, else from the column name."""
    if comment and not comment.startswith(("Platform:", "GHUS event notes")):
        parts = comment.split(": ")
        if len(parts) >= 3 and parts[0] in CATEGORY_PREFIXES:
            return parts[1]
        return parts[0]
    if column in HUB_LABELS:
        return HUB_LABELS[column]
    return column.replace("_narrative", "").replace("_", " ").capitalize()


def _text(value) -> str:
    """A value as plain text: lists joined, JSON entries flattened, Yes/No for booleans."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()[:10]
    if isinstance(value, str):
        stripped = value.strip()
        if stripped[:1] in "[{\"":
            try:
                return _text(json.loads(stripped))
            except ValueError:
                pass
        return stripped
    if isinstance(value, dict):
        return ", ".join(f"{k.replace('_', ' ')}: {_text(v)}" for k, v in value.items() if _text(v))
    if isinstance(value, (list, tuple)):
        return "; ".join(t for t in (_text(v) for v in value) if t)
    return str(value).strip()


def _section(label: str, value) -> str:
    """'Label: value' and a new line, only when the value has content."""
    text = _text(value)
    return f"{label}: {text}\n" if text else ""


def _labels(cur, table: str) -> dict[str, str]:
    cur.execute("""
        SELECT a.attname, col_description(a.attrelid, a.attnum)
          FROM pg_attribute a
         WHERE a.attrelid = to_regclass(%s) AND a.attnum > 0 AND NOT a.attisdropped
         ORDER BY a.attnum""", (table,))
    return {col: _label(col, comment) for col, comment in cur.fetchall()}


LIVE = "r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected'"


def _assemble(cur, kind: str, title: str, extra_select: str = "") -> list[dict]:
    labels = _labels(cur, kind)
    cur.execute(f"""
        SELECT t.*, r.status AS record_status, s.name AS state_name {extra_select}
          FROM {kind} t
          JOIN record r ON r.record_id = t.record_id
          LEFT JOIN state s ON s.state_code = t.state
         WHERE {LIVE}
         ORDER BY r.name""")
    cols = [c.name for c in cur.description]
    docs = []
    for row in cur.fetchall():
        r = dict(zip(cols, row))
        name = r.get("name") or r.get("full_name")
        place = ", ".join(_text(p) for p in (r.get("venue"), r.get("city"),
                          r.get("state_name") or r.get("state"), r.get("region"),
                          r.get("country")) if _text(p))
        text = (_section(title, name) + _section("Record status", r["record_status"])
                + _section("Location", place))
        for col, label in labels.items():
            if col not in SKIP:
                text += _section(label, r.get(col))
        if r.get("hub_names"):
            text += _section("Part of hubs", r["hub_names"])
        docs.append({"entity_id": r["record_id"], "entity_type": ENTITY_TYPE[kind],
                     "name": name, "doc_text": text.strip()})
    return docs


def assemble_all() -> list[dict]:
    """Everything to be embedded, in one list. embed.py calls this."""
    with get_connection() as conn, conn.cursor() as cur:
        hubs = """, (SELECT string_agg(h.name, ', ' ORDER BY h.name)
                       FROM relationship m JOIN hub h ON h.record_id = m.to_record_id
                      WHERE m.from_record_id = t.record_id AND m.type = 'member of hub') AS hub_names"""
        return (_assemble(cur, "organization", "Name", hubs)
                + _assemble(cur, "hub", "Hub")
                + _assemble(cur, "event", "Event")
                + _assemble(cur, "person", "Person"))


if __name__ == "__main__":
    docs = assemble_all()
    by_type: dict[str, int] = {}
    for d in docs:
        by_type[d["entity_type"]] = by_type.get(d["entity_type"], 0) + 1
    print(f"Assembled {len(docs)} docs: {by_type}")
    for kind in ("actor", "event", "person", "hub"):
        sample = [d for d in docs if d["entity_type"] == kind]
        if sample:
            richest = max(sample, key=lambda d: len(d["doc_text"]))
            print(f"\n===== RICHEST {kind.upper()} =====\n{richest['doc_text'][:1200]}")
