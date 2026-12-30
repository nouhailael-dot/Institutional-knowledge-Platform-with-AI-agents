"""Review Results on the new database (9 Dec 2026).

The cards are ``review_item`` rows; there is no SQLite copy and nothing to synchronize.
This module reads them and gives the Review page the same card shape the live store
gives it (``src/review/store.py``), so the page itself does not change, and it sends
every button to the writer (``writer/review.py``, AGENTS.md rule 1).

    New record, Possible duplicate   a record to add, or the same as one already there
    New value                        "pending_update": use the new value or keep the current
    Category doubt                   "category_doubt": confirm a category
    Proposal                         a link ("relationship_review"), a hub membership
                                     ("hub_assignment"), a location ("geocode_failed"),
                                     "please verify" ("verify_actor")
    Hub proposal                     listed under Hub proposals

A person sees the cards of their own requests, imports and maps, and those from
before accounts (personal pages, 23 Nov 2026).
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from psycopg.rows import dict_row

from src.db import get_connection
from src.identity import current_user_id
from writer import NotFound, Who, WriterError
from writer import review as w

from .store import (EDITABLE_FIELDS, FIELD_LIMITS, LIST_STATUSES, NOT_RECORDED, REJECTION_REASONS,
                    TRIGGER_LABELS, VERIFIED_SHOWN_DAYS, ReviewConflict, ReviewValidationError,
                    _run_label, _run_trigger, _short_day, run_name, run_type_of)
from .taxonomy import region_for_state

PAGE_TYPE = {"organization": "actor", "event": "event", "person": "person"}
RECORD_TYPE = {v: k for k, v in PAGE_TYPE.items()}
STATUS = {"Waiting": "pending_review", "Parked": "pending_review", "Approved": "approved",
          "Rejected": "rejected_by_reviewer"}
PROPOSAL_KIND = {"link": "relationship_review", "hub membership": "hub_assignment",
                 "location": "geocode_failed", "verify": "verify_actor"}
MAP_CHECKS_RUN = "v2-review:agents"

# The page's field -> (the new table's column, how it is shown and saved).
#   text: as it is; list: "a; b"; json: text, kept as it was unless changed;
#   category / category_type / sector: the page's code <-> the list's name.
# How the duplicate rule (src/same_record) names each record type.
_RULE_TYPE = {"actor": "actor", "event": "event", "person": "person"}

PAGE_FIELDS = {
    "organization": {
        "name": ("name", "text"), "actor_category": ("category", "category"),
        "category_type": ("category_type", "category_type"),
        "category_note": ("classification_note", "text"), "description": ("description", "text"),
        "website": ("website", "text"), "primary_sector": ("primary_sector", "sector"),
        "location_city": ("city", "text"), "state": ("state", "text"), "region": ("region", "text"),
        "country": ("country", "text"), "primary_technical_focus": ("technical_focus", "text"),
        "technical_approach": ("technical_approach", "text"),
        "current_activities": ("current_activities", "json"),
        "funding_summary": ("funding_summary", "text"), "estimated_trl": ("trl", "int"),
    },
    "event": {
        "name": ("name", "text"), "event_type": ("event_type", "text"),
        "description": ("description", "text"), "website": ("website", "text"),
        "next_date": ("start_date", "date"), "end_date": ("end_date", "date"),
        "recurring_pattern": ("frequency", "text"), "sponsoring_orgs": ("sponsors", "list"),
        "thematic_focus": ("topics", "list"), "expected_attendance": ("attendance", "json"),
        "access_type": ("access_type", "list"), "event_format": ("event_format", "text"),
        "organizer": ("organizers", "list"), "audience": ("audience", "text"),
    },
    "person": {
        "name": ("full_name", "text"), "affiliation": ("organization", "text"),
        "role": ("title", "text"), "public_profile_url": ("public_profile_url", "text"),
        "relevant_work": ("relevant_work", "json"),
        "um6p_ocp_connection": ("um6p_ocp_connection", "json"),
    },
}


def _shown(column: str, value):
    """A value as the page lists it (15 Dec 2026): entries stay entries, one per line on the
    page, never their JSON; a line of text in an entry box is read as its entries."""
    from writer.boxes import ENTRY_COLUMNS, split_entries

    if isinstance(value, dict) and isinstance(value.get("entries"), list):
        value = value["entries"]
        if column not in ENTRY_COLUMNS:
            return {"entries": value}
    if column in ENTRY_COLUMNS:
        if isinstance(value, list):
            # An entry kept as a line of text holding several is listed one per line.
            return {"entries": [part for entry in value for part in (
                split_entries(entry) if isinstance(entry, str) else [entry])]}
        if isinstance(value, str) and value.strip():
            return {"entries": split_entries(value)}
    return _text(value)


def _epoch(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.timestamp()
    return None


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    if isinstance(value, list):
        if all(not isinstance(v, (dict, list)) for v in value):
            return "; ".join(str(v) for v in value if v not in (None, ""))
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        text = value.get("text") or value.get("summary") or value.get("value")
        return str(text) if isinstance(text, str) else json.dumps(value, ensure_ascii=False)
    return str(value)


# ------------------------------------------------------------------------ the lists
class _Lists:
    """Categories, types and sectors: the page's codes and the new tables' names."""

    def __init__(self, cur):
        cur.execute("SELECT code, name FROM directory.category")
        self.category = {r["code"]: r["name"] for r in cur.fetchall()}
        cur.execute("SELECT category, code, name FROM directory.category_type")
        self.types = {(r["category"], r["code"]): r["name"] for r in cur.fetchall()}
        cur.execute("SELECT code, name FROM directory.sector")
        self.sector = {r["code"]: r["name"] for r in cur.fetchall()}

    @staticmethod
    def _code(table: dict, name):
        return next((code for code, n in table.items() if n == name), name)

    def page(self, record_type: str, columns: dict) -> dict:
        out = {}
        for field, (column, how) in PAGE_FIELDS[record_type].items():
            value = columns.get(column)
            if how == "category":
                out[field] = self._code(self.category, value) or ""
            elif how == "category_type":
                kinds = {code: n for (cat, code), n in self.types.items() if cat == columns.get("category")}
                out[field] = self._code(kinds, value) or ""
            elif how == "sector":
                out[field] = self._code(self.sector, value) or ""
            elif how == "int":
                out[field] = value
            else:
                out[field] = _text(value)
        if record_type == "event":
            out["location"] = ", ".join(str(v) for v in (columns.get("venue"), columns.get("city"),
                                                          columns.get("state")) if v)
        return out

    def columns(self, record_type: str, fields: dict, before: dict) -> dict:
        """The page's values back in the new columns. A field the person did not change
        keeps the value it had (a list or a JSON value is not rewritten as text)."""
        shown = self.page(record_type, before)
        out = dict(before)
        category = before.get("category")
        for field, value in fields.items():
            if field not in PAGE_FIELDS[record_type]:
                if field == "location" and record_type == "event":
                    if str(value or "") != shown.get("location", ""):
                        raise ReviewValidationError("An event's place is now venue, city and state; "
                                                    "it can't be changed here yet.")
                    continue
                raise ReviewValidationError(f"{field} is not a field of this record.")
            column, how = PAGE_FIELDS[record_type][field]
            if value == shown.get(field) or (value in (None, "") and shown.get(field) in (None, "")):
                continue
            text = " ".join(str(value if value is not None else "").split())
            if how == "category":
                out[column] = self.category.get(text, text) or None
                category = out[column]
            elif how == "category_type":
                out[column] = self.types.get((category, text), text) or None
            elif how == "sector":
                out[column] = self.sector.get(text.upper(), text) or None
            elif how == "list":
                out[column] = [t.strip() for t in text.split(";") if t.strip()] or None
            elif how == "int":
                try:
                    out[column] = int(value) if text else None
                except (TypeError, ValueError) as exc:
                    raise ReviewValidationError(f"{field} must be a whole number.") from exc
            else:
                out[column] = text or None
        return out


# ------------------------------------------------------------------------- the cards
_CARDS = """
SELECT ri.*, r.name AS record_name, r.record_type AS rec_type, r.status AS rec_status,
       o.name AS other_name, o.record_type AS other_type, o.deleted_at AS other_deleted_at,
       o.purge_after AS other_purge_after, s.url AS source_url,
       rq.kind AS request_kind, rq.title AS request_title, rq.cadence AS request_cadence,
       rq.scope->>'mode' AS request_mode,
       rq.owner_user_id AS request_owner, ru.trigger AS run_trigger, ru.started_at AS run_started,
       ru_item.saved_record_id, d.by_name AS decided_by, d.reason AS decided_reason,
       d.record_id AS decided_record
  FROM directory.review_item ri
  LEFT JOIN directory.record r ON r.record_id = ri.record_id
  LEFT JOIN directory.record o ON o.record_id = ri.other_record_id
  LEFT JOIN directory.source s ON s.source_id = ri.source_id
  LEFT JOIN directory.run ru ON ru.run_id = ri.run_id
  LEFT JOIN directory.request rq ON rq.request_id = ru.request_id
  LEFT JOIN directory.run_item ru_item ON ru_item.run_item_id = ri.run_item_id
  LEFT JOIN LATERAL (
        SELECT coalesce(u.full_name, u.email) AS by_name, dd.reason, dd.record_id
          FROM directory.decision dd LEFT JOIN directory.app_user u ON u.user_id = dd.by_user_id
         WHERE dd.review_item_id = ri.review_item_id
         ORDER BY dd.decided_at DESC, dd.decision_id DESC LIMIT 1) d ON true
 WHERE ri.status <> 'Withdrawn' AND ri.kind <> 'Hub proposal'
   AND (ri.status IN ('Waiting', 'Parked') OR ri.decided_at >= now() - make_interval(days => %(days)s))
   AND (%(me)s::uuid IS NULL OR ri.owner_user_id IS NULL OR ri.owner_user_id = %(me)s::uuid
        OR rq.owner_user_id = %(me)s::uuid)
"""


def _run_of(row: dict) -> tuple[str, str]:
    """(source_run_id, source_description) as the live store words them."""
    if row.get("run_id"):
        rid, kind, title = str(row["run_id"]), row.get("request_kind"), row.get("request_title") or ""
        if kind == "Data Feed import":
            return f"datafeed:{rid}", f"Data Feed import: {title}"
        if kind == "Update request" and row.get("request_mode") == "find":
            # Monitor's Find New Records (10 Dec 2026): a new request's findings.
            return f"discovery:{rid}", f"Discovery request: {title}"
        if kind in ("Update request", "Record check"):
            return f"actor-update:{rid}", f"Organization update: {title}"
        return f"map:{rid}", title or "Explore and Map"
    ref = str((row.get("payload") or {}).get("source_ref") or "")
    if ref.startswith("map:"):
        return ref, (row.get("payload") or {}).get("map_title") or "Explore and Map"
    if ref.startswith("datafeed:"):
        return ref, "Data Feed import: " + str((row.get("payload") or {}).get("import_name") or "")
    return MAP_CHECKS_RUN, "Architecture V2 checks"


class DirectoryReviewStore:
    """Review's cards from the new database, in the live store's shape."""

    path = None
    trial_cutoff = None
    admission_configured = True

    # -- reading ------------------------------------------------------------------------
    def _rows(self, cur, *, item_id: str | None = None) -> list[dict]:
        query, params = _CARDS, {"days": VERIFIED_SHOWN_DAYS, "me": current_user_id()}
        if item_id:
            query += " AND ri.review_item_id = %(id)s"
            params["id"] = item_id
        cur.execute(query + " ORDER BY ri.created_at, ri.review_item_id", params)
        return cur.fetchall()

    @staticmethod
    def _record_rows(cur, rows: list[dict]) -> dict[str, dict]:
        wanted: dict[str, list] = {}
        for row in rows:
            if row.get("record_id") and row.get("rec_type") in PAGE_FIELDS:
                wanted.setdefault(row["rec_type"], []).append(row["record_id"])
        out = {}
        for table, ids in wanted.items():
            cur.execute(f"SELECT * FROM directory.{table} WHERE record_id = ANY(%s)", (ids,))
            out.update({str(r["record_id"]): r for r in cur.fetchall()})
        return out

    def _card(self, row: dict, lists: _Lists, records: dict[str, dict]) -> dict | None:
        p = row.get("payload") or {}
        kind = row["kind"]
        run_id, description = _run_of(row)
        meta: dict[str, Any] = {"source_table": "review_item", "review_item_id": str(row["review_item_id"]),
                                "review_card": kind}
        evidence = []
        if kind in ("New record", "Possible duplicate"):
            record_type = p.get("record_type")
            if record_type not in PAGE_FIELDS:
                return None
            columns = dict(p.get("columns") or {})
            original_columns = dict(p.get("original_columns") or columns)
            if record_type == "organization" and p.get("sector"):
                # The writer files the card's sector as the primary one when it has none.
                columns.setdefault("primary_sector", p["sector"])
                original_columns.setdefault("primary_sector", p["sector"])
            reviewed = lists.page(record_type, columns)
            original = lists.page(record_type, original_columns)
            name = p.get("name") or reviewed.get("name") or "Unnamed"
            evidence = [{"url": s.get("url"), "supports": s.get("supports") or "", "evidence_type": ""}
                        for s in p.get("sources") or [] if isinstance(s, dict) and s.get("url")]
            meta.update({"origin": p.get("origin"), "sector": p.get("sector"), "note": p.get("note"),
                         # Parked earlier: its record is already in the Directory, Parked.
                         "parked_record": kind == "New record" and bool(row.get("record_id"))})
            if record_type == "organization":
                meta.update(_column_facts(columns, p.get("sources") or [], row.get("created_at")))
                if columns.get("other_names"):
                    meta["alt_names"] = list(columns["other_names"])
                # Hubs the agent matched on its pages, shown as suggestions (15 Dec 2026).
                if p.get("suggested_hubs"):
                    meta["hub_suggestions"] = [{"name": h, "reason": "matched on its pages"}
                                               for h in p["suggested_hubs"]]
                # Sectors the agent suggests adding to GHUS's list (16 Dec 2026).
                if p.get("new_other_sectors"):
                    meta["new_sectors"] = list(p["new_other_sectors"])
            if kind == "Possible duplicate":
                match = {"entity_id": str(row["other_record_id"]), "name": row.get("other_name"),
                         "reason": p.get("reason")}
                if row.get("other_deleted_at"):
                    match["pending_deletion"] = {
                        "deleted_at": row["other_deleted_at"].date().isoformat(),
                        "purge_after": (row["other_purge_after"].date().isoformat()
                                        if row.get("other_purge_after") else None),
                        "deleted_by": "someone"}
                meta["top_matches"] = [match]
                reason = "possible_duplicate"
            elif record_type == "person":
                reason = "new_person"
            else:
                reason = {"Data Feed": "data_feed", "Explore and Map": "map_agent"}.get(
                    p.get("origin"), "new_record")
        else:
            record_type = row.get("rec_type")
            if record_type not in PAGE_FIELDS:
                return None
            current = records.get(str(row["record_id"])) or {}
            reviewed = lists.page(record_type, current)
            original = dict(reviewed)
            name = row.get("record_name") or "Unnamed"
            meta["entity_id"] = str(row["record_id"])
            if record_type == "organization":
                # The record's own boxes and other names (15 Dec 2026): an update card showed
                # Not Found for what the record already holds (Illinois Soybean Association's
                # member types, network scope, "ISA").
                meta.update(_column_facts(current, [], None))
                if current.get("other_names"):
                    meta["alt_names"] = list(current["other_names"])
            if kind == "New value":
                field = next((f for f, (c, _h) in PAGE_FIELDS[record_type].items()
                              if c == row["field_name"]), row["field_name"])
                meta.update({"review_kind": "pending_update",
                             "pipeline": {"field_key": field, "state": "pending_update"},
                             "fact_change": {
                                 "field_key": field,
                                 "current": {"value": _shown(row["field_name"], row.get("current_value"))},
                                 "proposed": {"value": _shown(row["field_name"], row.get("proposed_value")),
                                              "source_url": row.get("source_url")},
                                 # What the agent says about it: a suggested new sector, its
                                 # definition, and that approving adds it (16 Dec 2026).
                                 "note": p.get("note")}})
                if p.get("new_sectors"):
                    meta["new_sectors"] = list(p["new_sectors"])
                if row.get("source_url"):
                    evidence = [{"url": row["source_url"], "supports": field, "evidence_type": ""}]
                reason = "pending_update"
            elif kind == "Category doubt":
                proposed = p.get("category")
                if proposed:
                    reviewed["actor_category"] = lists._code(lists.category, proposed)
                meta.update({"review_kind": "category_doubt", "pipeline": dict(p)})
                reason = "category_doubt"
            else:                                      # Proposal
                what = p.get("proposal")
                meta["review_kind"] = PROPOSAL_KIND.get(what, "proposal")
                pipeline = dict(p)
                if what == "link":
                    # The page words a link by the old names ("funded_by"); the table's are
                    # "funded by".
                    pipeline.update({"proposed_relationship_type": str(p.get("type") or "").replace(" ", "_"),
                                     "subject_actor_id": p.get("from_record_id")})
                    meta["candidate_name"] = p.get("other_name")
                if what == "hub membership":
                    pipeline["proposal"] = "membership"
                    pipeline["deterministic_evidence"] = {"sector_code": p.get("sector"),
                                                          "distance_miles": p.get("distance_miles"),
                                                          "radius_miles": p.get("radius_miles")}
                    meta["proposed_hub_name"] = p.get("hub_name")
                meta["pipeline"] = pipeline
                if p.get("source_url"):
                    evidence = [{"url": p["source_url"], "supports": what or "", "evidence_type": ""}]
                reason = {"location": "location_unplaced", "link": "relationship_check"}.get(what, what)
        status = STATUS.get(row["status"], "pending_review")
        page_type = PAGE_TYPE[record_type]
        created = _epoch(row.get("created_at")) or 0.0
        return {
            "candidate_id": str(row["review_item_id"]),
            "source_run_id": run_id, "source_index": str(row["review_item_id"]),
            "source_description": description,
            "entity_type": page_type, "display_name": name, "status": status,
            "decision_kind": ("defer" if row["status"] == "Parked" else
                              "new" if status == "approved" else
                              "reject" if status == "rejected_by_reviewer" else None),
            "reviewed_payload": reviewed, "original_payload": original, "evidence": evidence,
            "agent_metadata": meta, "duplicate_state": ("possible_duplicate" if kind == "Possible duplicate"
                                                        else "not_checked"),
            "created_at": created, "reviewed_at": _epoch(row.get("decided_at")),
            "reviewer": row.get("decided_by"), "review_notes": None,
            "rejection_reason": row.get("decided_reason") if status == "rejected_by_reviewer" else None,
            "canonical_entity_id": (str(row["saved_record_id"]) if row.get("saved_record_id")
                                    else str(row["decided_record"]) if row.get("decided_record") else None),
            "admission_state": "applied" if status != "pending_review" else None,
            "admission_error": None, "admission_outcome": None, "folded_into": None,
            "editable_fields": (list(PAGE_FIELDS[record_type]) if kind in ("New record", "Possible duplicate")
                                else []),
            "field_constraints": {f: {"max_length": n} for f, n in FIELD_LIMITS[page_type].items()
                                  if f in PAGE_FIELDS[record_type]},
            "rejection_reasons": list(REJECTION_REASONS),
            "top_matches": meta.get("top_matches") or [],
            "review_reason": reason,
            "record_status": row.get("rec_status"),
            "run_group_key": run_id,
            "run_label": _run_label(description, run_id, created),
            "run_trigger": _run_trigger(description, run_id,
                                        "scheduled_event" if row.get("run_trigger") == "Scheduled" else None),
            "run_cadence": row.get("request_cadence"),
            "run_initiated_by": NOT_RECORDED,
        }

    def _cards(self, item_id: str | None = None) -> list[dict]:
        with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            rows = self._rows(cur, item_id=item_id)
            lists = _Lists(cur)
            records = self._record_rows(cur, rows)
            cards = [c for c in (self._card(r, lists, records) for r in rows) if c]
            deep = _deep_facts(cur, {_organization_of(c) for c in cards} - {None})
        for card in cards:
            facts = deep.get(_organization_of(card))
            if facts:
                card["agent_metadata"]["facts"] = facts
        return cards

    def get(self, candidate_id: str) -> dict:
        try:
            from uuid import UUID
            candidate_id = str(UUID(str(candidate_id)))
        except ValueError as exc:
            raise KeyError(candidate_id) from exc
        cards = self._cards(candidate_id)
        if not cards:
            raise KeyError(candidate_id)
        return self._with_existing_values(_with_current_match(cards[0]))

    def _with_existing_values(self, card: dict) -> dict:
        """What each existing record holds, beside the card (30 Dec 2026: the comparison said
        "No value recorded" for everything the existing record had)."""
        kind = next((t for t, page in PAGE_TYPE.items() if page == card["entity_type"]), None)
        ids = [str(m["entity_id"]) for m in card["top_matches"] if m.get("entity_id") and not m.get("payload")]
        if card["status"] != "pending_review" or kind not in PAGE_FIELDS or not ids:
            return card
        with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            held = self._record_rows(cur, [{"record_id": i, "rec_type": kind} for i in ids])
            lists = _Lists(cur)
        for match in card["top_matches"]:
            record = held.get(str(match.get("entity_id")))
            if record:
                match["payload"] = lists.page(kind, record)
        return card

    def source_run_ids(self) -> list[str]:
        return []                                       # whose a card is: filtered in the query

    def source_run_of(self, candidate_id: str) -> str | None:
        return None

    def persistence_warnings(self) -> list[str]:
        return []

    def retire_run(self, source_run_id: str) -> int:
        """Nothing to retire: the cards are read from the database, where a withdrawn
        import's cards are already closed (writer.review.withdraw_run)."""
        return 0

    @staticmethod
    def _groups(cards: list[dict]) -> list[dict]:
        groups: dict[str, dict] = {}
        for c in cards:
            g = groups.setdefault(c["source_run_id"], {
                "key": c["source_run_id"], "description": c["source_description"],
                "candidate_count": 0, "pending_count": 0, "earliest": c["created_at"],
                "latest": c["created_at"], "types": set(), "status_counts": {}})
            g["candidate_count"] += 1
            g["pending_count"] += c["status"] == "pending_review"
            g["earliest"], g["latest"] = min(g["earliest"], c["created_at"]), max(g["latest"], c["created_at"])
            g["types"].add(c["entity_type"])
            g["status_counts"][c["status"]] = g["status_counts"].get(c["status"], 0) + 1
        out = []
        for key, g in groups.items():
            trigger = _run_trigger(g["description"], key)
            out.append({
                "key": key, "label": _run_label(g["description"], key, g["earliest"]),
                "trigger": trigger, "trigger_label": TRIGGER_LABELS[trigger],
                "initiated_by": NOT_RECORDED, "candidate_count": g["candidate_count"],
                "pending_count": g["pending_count"], "earliest": g["earliest"], "latest": g["latest"],
                "is_backlog": False, "source_run_ids": [key],
                "run_type": run_type_of(key, ",".join(sorted(g["types"])), g["description"]),
                "run_name": run_name(g["description"], key), "run_date": _short_day(g["earliest"]),
                "status_counts": g["status_counts"]})
        out.sort(key=lambda g: (-g["latest"], str(g["key"])))
        return out

    def list(self, *, status: str | None = "pending_review", entity_type: str | None = None,
             source_run_id: str | None = None, search: str | None = None,
             run_group: str | None = None, actor_category: str | None = None,
             review_reason: str | None = None, region: str | None = None,
             hidden_runs=frozenset()) -> dict:
        if status not in (*LIST_STATUSES, None, "all"):
            raise ReviewValidationError("Unsupported review status.")
        cards = self._cards()
        parked = lambda c: c["decision_kind"] == "defer"  # noqa: E731
        counts = {s: 0 for s in LIST_STATUSES}
        for c in cards:
            key = "parked" if parked(c) else c["status"]
            counts[key] = counts.get(key, 0) + 1
        groups = self._groups(cards)
        maps = [{"source_run_id": g["key"], "description": g["label"],
                 "candidate_count": g["candidate_count"]} for g in groups]
        shown = cards
        if status == "parked":
            shown = [c for c in shown if parked(c)]
        elif status == "pending_review":
            shown = [c for c in shown if c["status"] == "pending_review" and not parked(c)]
        elif status not in (None, "all"):
            shown = [c for c in shown if c["status"] == status]
        if entity_type not in (None, "all"):
            shown = [c for c in shown if c["entity_type"] == entity_type]
        for wanted in (source_run_id, run_group if run_group != "all" else None):
            if wanted:
                shown = [c for c in shown if c["source_run_id"] == wanted]
        if search and search.strip():
            needle = search.strip().casefold()
            shown = [c for c in shown if needle in c["display_name"].casefold()
                     or needle in json.dumps(c["reviewed_payload"], default=str).casefold()]
        if actor_category and actor_category != "all":
            shown = [c for c in shown if c["reviewed_payload"].get("actor_category") == actor_category]
        reasons: dict[str, int] = {}
        for c in shown:
            if c.get("review_reason"):
                reasons[c["review_reason"]] = reasons.get(c["review_reason"], 0) + 1
        if review_reason and review_reason != "all":
            shown = [c for c in shown if c.get("review_reason") == review_reason]
        if region and region != "all":
            shown = [c for c in shown if region_for_state(c["reviewed_payload"].get("state"),
                                                         c["reviewed_payload"].get("country")) == region]
        order = {"pending_review": 0, "approved": 1}
        shown.sort(key=lambda c: (order.get(c["status"], 2), c["created_at"]))
        return {"candidates": shown, "counts": counts, "source_maps": maps, "run_groups": groups,
                "reason_counts": dict(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))),
                "review_redesign_cutoff": 0.0, "admission_configured": True, "last_sync": []}

    def pending_by_run(self, run_ids: list[str]) -> dict[str, int]:
        wanted = set(run_ids or [])
        out: dict[str, int] = {}
        for c in self._cards():
            if c["status"] == "pending_review" and c["source_run_id"] in wanted:
                out[c["source_run_id"]] = out.get(c["source_run_id"], 0) + 1
        return out

    def hub_proposals(self) -> list[dict]:
        with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""SELECT ri.review_item_id, ri.status, ri.payload, r.name, h.city, h.state, h.country,
                                  h.radius_miles,
                                  ARRAY(SELECT l.from_record_id::text FROM directory.relationship l
                                         WHERE l.to_record_id = ri.record_id AND l.type = 'member of hub')
                                      AS joined
                             FROM directory.review_item ri
                             LEFT JOIN directory.record r ON r.record_id = ri.record_id
                             LEFT JOIN directory.hub h ON h.record_id = ri.record_id
                            WHERE ri.kind = 'Hub proposal' AND ri.status IN ('Waiting', 'Parked', 'Approved')
                            ORDER BY ri.created_at DESC""")
            rows = cur.fetchall()
        out = []
        for row in rows:
            p = row["payload"] or {}
            out.append({**p, "proposed_hub_id": str(row["review_item_id"]),
                        "name": row["name"] or p.get("name") or "Proposed hub",
                        "primary_city": row["city"] or p.get("primary_city"),
                        "state": row["state"] or p.get("state"),
                        "country": row["country"] or p.get("country"),
                        "rationale": p.get("rationale") or "",
                        "radius_miles": (float(row["radius_miles"]) if row["radius_miles"] is not None
                                         else p.get("radius_miles")),
                        "members": [{**m, "joined": str(m.get("actor_id")) in set(row["joined"] or [])}
                                    for m in p.get("members") or []],
                        "status": row["status"], "decidable": row["status"] in ("Waiting", "Parked"),
                        "created_hub": row["status"] == "Approved"})
        return out


# ----------------------------------------------------------------------- the buttons
def _organization_of(card: dict) -> str | None:
    if card.get("entity_type") != "actor":
        return None
    return card["agent_metadata"].get("entity_id") or card.get("canonical_entity_id")


def _column_facts(columns: dict, sources: list, created) -> dict:
    """A held organization card's boxes, from its own columns (11 Dec 2026), so the
    profile shows what the card holds instead of Not Found. A box filled by the Light
    Pull names the page it was read on ("Light Pull: recent_activity, main_funders");
    a card that was never read keeps its empty boxes Not Yet Checked."""
    from writer.boxes import BOX_COLUMNS

    pages: dict[str, str] = {}
    read = False
    for s in sources:
        said = str((s or {}).get("supports") or "") if isinstance(s, dict) else ""
        if said.startswith("Light Pull:") and s.get("url"):
            read = True
            for box in said.split(":", 1)[1].split(","):
                pages.setdefault(box.strip(), s["url"])
    facts = []
    for box, column in BOX_COLUMNS.items():
        value = columns.get(column)
        if value in (None, "", []):
            continue
        facts.append({"fact_type": "light_pull", "layer": 1, "fact_key": box, "collection_state": "found",
                      "value": "; ".join(map(str, value)) if isinstance(value, list) else value,
                      "source_url": pages.get(box)})
    out: dict = {"from_columns": True}
    if facts:
        out["facts"] = facts
    if read:
        out["light_pull_read"] = {"read_at": created.isoformat() if hasattr(created, "isoformat") else created}
    return out


def _deep_facts(cur, record_ids: set[str]) -> dict[str, list[dict]]:
    """Each organization's verified Deep Pull boxes, in the form the profile shows them.
    The new database has no column for them yet: a verified Deep Pull is kept with its
    run (``agents.collection.directory_updates``), and the newest run holding a box wins."""
    if not record_ids:
        return {}
    cur.execute(
        "SELECT q.scope->>'record_id' AS record_id, i.payload->'deep_pull' AS boxes "
        "FROM directory.run u JOIN directory.request q ON q.request_id = u.request_id "
        "JOIN directory.run_item i ON i.run_id = u.run_id "
        "WHERE q.kind = 'Record check' AND q.scope->>'depth' = 'deep' AND u.status = 'Finished' "
        "AND i.payload ? 'deep_pull' AND q.scope->>'record_id' = ANY(%s) "
        "ORDER BY u.finished_at DESC", (sorted(record_ids),))
    seen: dict[str, dict[str, dict]] = {}
    for row in cur.fetchall():
        boxes = seen.setdefault(row["record_id"], {})
        for box, fact in (row["boxes"] or {}).items():
            if box not in boxes and isinstance(fact, dict):
                boxes[box] = {"fact_type": "deep_pull", "layer": 2, "fact_key": box,
                              "collection_state": fact.get("collection_state") or "not_found",
                              "value": fact.get("value"), "source_url": fact.get("source_url")}
    return {rid: list(boxes.values()) for rid, boxes in seen.items()}


def _call(fn, *args, **kwargs):
    """The writer, as the signed-in person; the database's refusals as sentences."""
    from src.directory_writes import _run
    return _run(fn, *args, **kwargs)


def _payload_columns(store: DirectoryReviewStore, candidate: dict, fields: dict) -> dict:
    """The page's edited fields as the card's new columns."""
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT payload FROM directory.review_item WHERE review_item_id = %s",
                    (candidate["candidate_id"],))
        row = cur.fetchone()
        lists = _Lists(cur)
    before = (row or {}).get("payload", {}).get("columns") or {}
    record_type = RECORD_TYPE[candidate["entity_type"]]
    return lists.columns(record_type, fields, before)


def _changed(candidate_id: str, candidate: dict, columns: dict) -> dict:
    """What the page's form really changes on a card. The page sends its whole form, with
    what it shows without it being on the card - the sector, and for a US state its
    country and region - so those count as unchanged (Nouhaila, 9 Dec 2026)."""
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT payload FROM directory.review_item WHERE review_item_id = %s", (candidate_id,))
        payload = (cur.fetchone() or {}).get("payload") or {}
    current = dict(payload.get("columns") or {})
    if RECORD_TYPE[candidate["entity_type"]] == "organization":
        if payload.get("sector"):
            current.setdefault("primary_sector", payload["sector"])
        if current.get("state"):
            current.setdefault("country", "United States")
            current.setdefault("region", region_for_state(current["state"]))
    empty = (None, "", [], {})
    return {k: v for k, v in columns.items()
            if not (current.get(k) == v or (v in empty and current.get(k) in empty))}


def _current_match(card: dict) -> dict | None:
    """The record already in the Directory that a waiting card may be, by the one duplicate
    rule (the Data Feed's and Explore and Map's own matcher)."""
    from src.datafeed.matching import Matcher

    kind = _RULE_TYPE.get(card["entity_type"])
    if kind is None:
        return None
    p = card["reviewed_payload"]
    fields = {"name": p.get("name"), "website": p.get("website"), "country": p.get("country"),
              "state_code": p.get("state"), "alternate_names": card["agent_metadata"].get("alt_names"),
              "start_date": p.get("next_date"), "end_date": p.get("end_date"),
              "affiliation": p.get("affiliation")}
    fields = {k: str(v) if isinstance(v, date) else v for k, v in fields.items() if v not in (None, "", [])}
    if not fields.get("name"):
        return None
    with get_connection() as conn:
        conn.execute("SET LOCAL search_path TO directory, extensions, public")   # the matcher's tables
        matcher = Matcher(conn)
        found = matcher.flag(kind, getattr(matcher, kind)(fields))
    return found if found.get("entity_id") and found.get("kind") in ("existing", "possible") else None


def _with_current_match(card: dict) -> dict:
    """A waiting card that carries a record, with the existing record it may be.

    30 Dec 2026: two cards of one request were the same center ("... & Research", "... and
    Research"). The first was verified; the second still showed no match, because a card was
    compared only when it was raised, and Verify added it a second time."""
    meta = card["agent_metadata"]
    if (card["status"] != "pending_review" or meta.get("parked_record")
            or meta.get("review_card") not in ("New record", "Possible duplicate")):
        return card
    found = _current_match(card)
    if found is None or found["entity_id"] in {str(m.get("entity_id")) for m in card["top_matches"]}:
        return card
    match = {k: found[k] for k in ("entity_id", "name", "reason", "pending_deletion") if found.get(k)}
    match["found_since"] = True
    card["top_matches"] = meta["top_matches"] = [match, *card["top_matches"]]
    card["duplicate_state"] = "already_exists" if found["kind"] == "existing" else "possible_duplicate"
    return card


def update(store: DirectoryReviewStore, candidate_id: str, fields: dict) -> dict:
    """Save the page's edits to a waiting card (nothing is decided)."""
    candidate = store.get(candidate_id)
    if candidate["status"] != "pending_review":
        raise ReviewConflict("This card has already been decided.")
    if candidate["agent_metadata"].get("review_card") not in ("New record", "Possible duplicate"):
        raise ReviewValidationError("Only a card that carries a new record can be edited.")
    _call(w.edit_card, candidate_id, _payload_columns(store, candidate, fields or {}))
    return store.get(candidate_id)


def decide_hub(store: DirectoryReviewStore, proposed_hub_id: str, *, approve: bool, confirmed: bool = False,
               name: str | None = None, radius_miles: float | None = None,
               members: list[str] | None = None, reason: str | None = None,
               notes: str | None = None) -> dict:
    """Hub Recommendations' buttons (11 Dec 2026): approve a proposed hub - its name, its
    radius and the proposed members the person ticked - or reject it with a reason."""
    if confirmed is not True:
        raise ReviewValidationError("Explicit confirmation is required.")
    if not approve and not " ".join(str(reason or "").split()):
        raise ReviewValidationError("Say why this hub is not approved.")
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT status FROM directory.review_item WHERE review_item_id::text = %s "
                    "AND kind = 'Hub proposal'", (str(proposed_hub_id),))
        row = cur.fetchone()
    if row is None:
        raise KeyError(proposed_hub_id)                  # the page's "Unknown review candidate."
    if row["status"] not in ("Waiting", "Parked"):
        raise ReviewConflict("This hub proposal has already been decided.")
    return _call(w.decide_hub, str(proposed_hub_id), approve=approve, name=name,
                 radius_miles=radius_miles, members=members, reason=reason, notes=notes)


def decide(store: DirectoryReviewStore, candidate_id: str, *, decision_kind: str,
           target_id: str | None = None, notes: str | None = None, edited_payload: dict | None = None,
           rejection_reason: str | None = None, rejection_reason_other: str | None = None,
           confirmed: bool = False, ghus_notes: str | None = None, keep_both: bool = False,
           matches_seen: list[str] | None = None, **_ignored) -> dict:
    """One of Review's buttons on a card: verify as new, same as an existing record,
    reject, or park - in what each kind of card means by them."""
    if confirmed is not True:
        raise ReviewValidationError("Explicit confirmation is required.")
    if decision_kind not in ("new", "same_existing", "reject", "defer"):
        raise ReviewValidationError("Unsupported review decision.")
    if keep_both:
        raise ReviewValidationError("Keep both is not available on the new database: a field holds one value.")
    candidate = store.get(candidate_id)
    if candidate["status"] != "pending_review":
        raise ReviewConflict("This card has already been decided.")
    meta = candidate["agent_metadata"]
    card, kind = meta.get("review_card"), meta.get("review_kind")
    reason = rejection_reason if rejection_reason != "Other" else (
        "Other: " + " ".join(str(rejection_reason_other or "").split()))
    if decision_kind == "defer":
        _call(w.park, candidate_id, reason=notes)
    elif decision_kind == "reject" and kind != "verify_actor":
        _call(w.reject, candidate_id, reason=reason, notes=notes)
    elif card in ("New record", "Possible duplicate"):
        # GHUS Notes: organizations, events and people (migration 015, 11 Dec 2026).
        if ghus_notes and candidate["entity_type"] not in ("actor", "event", "person"):
            raise ReviewValidationError("GHUS Notes are kept for organizations, events and people only.")
        if edited_payload is not None or ghus_notes:
            columns = _payload_columns(store, candidate, edited_payload or {})
            if ghus_notes:
                columns["ghus_notes"] = " ".join(ghus_notes.split())
            if not meta.get("parked_record"):
                _call(w.edit_card, candidate_id, columns)
            elif _changed(candidate_id, candidate, columns):
                # Its record is already in the Directory: the page's unchanged form is fine,
                # a change is made on the record itself (Nouhaila, 9 Dec 2026).
                raise ReviewValidationError("This record was parked into the Directory: verify or "
                                            "reject it here, and edit it in the Directory.")
        if decision_kind == "same_existing":
            if meta.get("parked_record"):
                raise ReviewValidationError("This card was parked as its own record: verify or reject "
                                            "it here, or merge the two in the Directory.")
            if not str(target_id or "").strip():
                raise ReviewValidationError("Select the existing record for a same-existing decision.")
            _call(w.same_as, candidate_id, str(target_id).strip(), notes=notes)
        else:
            if edited_payload:                      # the name or website may be new: ask again
                candidate = store.get(candidate_id)
            unseen = [m for m in candidate["top_matches"] if m.get("found_since")
                      and str(m["entity_id"]) not in {str(s) for s in matches_seen or []}]
            if unseen:
                raise ReviewConflict(
                    f"Not saved: “{unseen[0]['name']}” is already in the Ecosystem Directory and looks like the "
                    f"same record ({unseen[0].get('reason') or 'same name'}). It is shown on the card now: mark "
                    "it Same record to merge, or press Verify again to add this one as a new record.")
            _call(w.add_new, candidate_id, notes=notes)
    elif kind == "pending_update":
        _call(w.decide_value, candidate_id, use_new=decision_kind == "new", notes=notes)
    elif kind == "category_doubt":
        category = candidate["reviewed_payload"].get("actor_category")
        _call(w.confirm_category, [{"review_item_id": candidate_id, "category": category,
                                    "category_type": candidate["reviewed_payload"].get("category_type")}],
              notes=notes)
    elif kind in ("relationship_review", "hub_assignment", "verify_actor"):
        approve = decision_kind in ("new", "same_existing")
        _call(w.decide_proposal, candidate_id, approve=approve, notes=notes,
              values={"reason": reason} if not approve else None)
    else:
        raise ReviewValidationError("This card is decided with its own buttons.")
    return store.get(candidate_id)


def decide_item(store: DirectoryReviewStore, candidate_id: str, *, decision_kind: str,
                notes: str | None = None, city: str | None = None, state: str | None = None,
                country: str | None = None, keep_unlocated: bool = False, approve: bool = False,
                confirmed: bool = False, **_ignored) -> dict:
    """A location to place (or leave unlocated, with why), or a link to confirm."""
    if confirmed is not True:
        raise ReviewValidationError("Explicit confirmation is required.")
    candidate = store.get(candidate_id)
    kind = candidate["agent_metadata"].get("review_kind")
    if decision_kind == "resolve_location":
        if kind != "geocode_failed":
            raise ReviewValidationError("This is not a location review.")
        _call(w.decide_proposal, candidate_id, approve=not keep_unlocated, notes=notes,
              values={"city": city, "state": state, "country": country})
    elif decision_kind == "resolve_relationship":
        if kind != "relationship_review":
            raise ReviewValidationError("This is not a relationship review.")
        _call(w.decide_proposal, candidate_id, approve=bool(approve), notes=notes)
    else:
        raise ReviewValidationError("Unsupported review item decision.")
    return store.get(candidate_id)


def confirm_categories(store: DirectoryReviewStore, candidate_ids: list[str], *,
                       categories: dict[str, str] | None = None, notes: str | None = None,
                       confirmed: bool = False, **_ignored) -> dict:
    if confirmed is not True:
        raise ReviewValidationError("Explicit confirmation is required.")
    choices = []
    for cid in dict.fromkeys(candidate_ids or []):
        candidate = store.get(cid)
        if candidate["agent_metadata"].get("review_kind") != "category_doubt":
            raise ReviewValidationError(f"{candidate['display_name']} is not a category review.")
        payload = candidate["reviewed_payload"]
        choices.append({"review_item_id": cid,
                        "category": (categories or {}).get(cid) or payload.get("actor_category"),
                        "category_type": None if (categories or {}).get(cid) else payload.get("category_type")})
    outcome = _call(w.confirm_category, choices, notes=notes)
    return {"outcome": outcome, "candidates": [store.get(c["review_item_id"]) for c in choices]}


def sectors() -> list[dict]:
    """The sector dropdown on the new database: its own list (codes and names)."""
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM directory.sector ORDER BY sector_id")
        rows = cur.fetchall()
    return [{"code": r["code"], "name": r["name"],
             "is_thematic": bool(r.get("is_thematic", True)), "is_priority": bool(r.get("is_priority")),
             "status": r.get("status") or "Approved"} for r in rows]


def http_status(error: Exception) -> int:
    from src.directory_writes import http_status as writer_status
    if isinstance(error, WriterError):
        return writer_status(error)
    return 422
