"""NOT USED (merge of 10 Dec 2026): Review Results on the new database runs on
``src/review/directory_review.py`` with ``writer/review.py``, which cover every card kind
the agents raise. This store (Nouhaila, 9 Dec 2026) is kept for reference only; it was
written for her version of ``writer/review.py`` (approve_new, edit_waiting), which the
merge replaced, so it no longer runs as it is. Her decisions live on in the merged
writer: Park adds the record Parked and Verify or Reject later decides that same record;
the page's unchanged form is not an edit; a run's card gets its outcome.

Review Results on the new database (9 Dec 2026): the same store, kept in the database.

``PgReviewStore`` has the functions of ``ReviewStore`` (src/review/store.py) that the
page's routes call, so the page, its cards and the routes stay as they are. What is
different is underneath:

- the cards are the new database's ``review_item`` rows, read directly: there is no
  copy on the server's disk, nothing to synchronize, and nothing lost on a redeploy;
- every decision goes through the writer (``writer.review``), never the old
  admission bridge;
- a card's values are kept in the new tables' columns and shown with the page's own
  field names and codes (actor_category, location_city, next_date...).

Card kinds the agents create on the old tables only (a link between organizations,
hub membership, a location not placed, "please verify") have no place here yet: they
come with the agents' move.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row

from src.db import get_connection
from writer import NotAllowed, NotFound, Who, WriterError
from writer import review as w

from .store import (EDITABLE_FIELDS, FIELD_LIMITS, LIST_STATUSES, NOT_RECORDED, REJECTION_REASONS,
                    TRIGGER_LABELS, VERIFIED_SHOWN_DAYS, ReviewConflict, ReviewValidationError,
                    _run_trigger, _short_day, review_redesign_cutoff, run_type_of)
from .taxonomy import CATEGORIES, CATEGORY_LABELS, REGIONS, TYPE_LABELS, region_for_state

PAGE_TYPE = {"organization": "actor", "event": "event", "person": "person"}
RECORD_TYPE = {v: k for k, v in PAGE_TYPE.items()}
STATUS = {"Waiting": "pending_review", "Approved": "approved", "Rejected": "rejected_by_reviewer"}

# Page field -> (column, how). ``how`` as in src/directory_writes.py (text, list, names,
# state, country, frequency, access, region), plus the codes the Review page uses:
# category, type, sector, region_code; and int, date, format, event_type.
FIELDS = {
    "organization": {
        "name": ("name", "text"), "actor_category": ("category", "category"),
        "category_type": ("category_type", "type"), "category_note": ("classification_note", "text"),
        "description": ("description", "text"), "website": ("website", "text"),
        "primary_sector": ("primary_sector", "sector"), "location_city": ("city", "text"),
        "state": ("state", "state"), "region": ("region", "region_code"),
        "country": ("country", "country"), "primary_technical_focus": ("technical_focus", "text"),
        "technical_approach": ("technical_approach", "text"),
        "current_activities": ("current_activities", "text"),
        "funding_summary": ("funding_summary", "text"), "estimated_trl": ("trl", "int"),
    },
    "event": {
        "name": ("name", "text"), "event_type": ("event_type", "event_type"),
        "description": ("description", "text"), "website": ("website", "text"),
        "next_date": ("start_date", "date"), "end_date": ("end_date", "date"),
        "recurring_pattern": ("frequency", "frequency"), "sponsoring_orgs": ("sponsors", "names"),
        "thematic_focus": ("topics", "list"), "expected_attendance": ("attendance", "text"),
        "access_type": ("access_type", "access"), "event_format": ("event_format", "format"),
        "organizer": ("organizers", "names"), "audience": ("audience", "text"),
        "um6p_ocp_involvement": ("um6p_ocp_connection", "text"),
    },
    "person": {
        "name": ("full_name", "text"), "affiliation": ("organization", "text"),
        "role": ("title", "text"), "public_profile_url": ("public_profile_url", "text"),
        "research_area": ("topics", "list"), "relevant_work": ("bio", "text"),
        "um6p_ocp_connection": ("um6p_ocp_connection", "text"),
    },
}
# Shown on the card, not editable here: the new tables keep it in several columns.
READ_ONLY = {("event", "location"): "Location is now venue, city and state; it can't be edited here yet."}
REGION_CODE = {label: code for code, label, _states in REGIONS}
REGION_LABEL = {code: label for code, label, _states in REGIONS}
CATEGORY_CODE = {label: code for code, label in CATEGORY_LABELS.items()}
TYPE_CODE = {(CATEGORY_LABELS[c], label): t for (c, t), label in TYPE_LABELS.items()}
TYPE_NAME = {(c, t): label for (c, t), label in TYPE_LABELS.items()}
FORMATS = ("In person", "Online", "Hybrid")
EVENT_TYPES = ("Conference", "Summit", "Workshop", "Forum", "Symposium", "Expo", "Webinar",
               "Hackathon", "Training")
DATA_FEED = "Data Feed import"
DECISION_KIND = {"Verify": "new", "Park": "defer", "Merge": "same_existing", "Reject": "reject"}


def _who() -> Who:
    from src.directory_writes import acting
    try:
        return acting()
    except WriterError as exc:
        raise ReviewValidationError(str(exc)) from exc


def _text(value) -> str:
    if isinstance(value, list):
        return "; ".join(str(v) for v in value if v not in (None, ""))
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    if isinstance(value, dict):
        return "; ".join(f"{k}: {v}" for k, v in value.items() if v not in (None, ""))
    return "" if value is None else str(value)


def _stamp(value) -> float | None:
    return value.timestamp() if isinstance(value, datetime) else None


# ----------------------------------------------------------- columns <-> page fields
def page_fields(record_type: str, columns: dict, sectors: dict[str, str]) -> dict:
    """A card's columns with the page's field names and codes."""
    out: dict[str, Any] = {}
    for field, (column, how) in FIELDS[record_type].items():
        value = columns.get(column)
        if value in (None, "", []):
            continue
        if how == "category":
            value = CATEGORY_CODE.get(value, value)
        elif how == "type":
            value = TYPE_CODE.get((columns.get("category"), value), value)
        elif how == "sector":
            value = sectors.get(value, value)
        elif how == "region_code":
            value = REGION_CODE.get(value, value)
        elif how == "int":
            pass
        else:
            value = _text(value)
        out[field] = value
    if record_type == "event":
        place = ", ".join(p for p in (columns.get("venue"), columns.get("city"), columns.get("state"),
                                      columns.get("country")) if p)
        if place:
            out["location"] = place
    if record_type == "organization" and columns.get("state"):
        out["state_code"] = columns["state"]
    return out


def _one_of(value: str, allowed, label: str) -> str:
    match = {a.casefold(): a for a in allowed}.get(value.casefold())
    if match is None:
        raise ReviewValidationError(f"{label} must be one of: {', '.join(allowed)}.")
    return match


def columns_from(cur, record_type: str, fields: dict, current: dict,
                 sectors_by_code: dict[str, str]) -> dict:
    """The page's edited fields as the new table's columns (an empty value clears)."""
    from src.directory_writes import _value
    mapping = FIELDS[record_type]
    out: dict[str, Any] = {}
    category = current.get("category")
    if "actor_category" in fields:
        code = str(fields.get("actor_category") or "").strip()
        if code and code not in CATEGORY_LABELS:
            raise ReviewValidationError("Pick a category from the list.")
        category = CATEGORY_LABELS.get(code) or None
        out["category"] = category
    for field, value in fields.items():
        if field == "actor_category":
            continue
        if (record_type, field) in READ_ONLY:
            if value not in (None, "") and _text(value) != page_fields(record_type, current, {}).get(field):
                raise ReviewValidationError(READ_ONLY[(record_type, field)])
            continue
        if field not in mapping:
            if value in (None, ""):
                continue
            raise ReviewValidationError(f"{field.replace('_', ' ').capitalize()} is not kept in "
                                        "the new database; leave it empty.")
        column, how = mapping[field]
        text = " ".join(str(value if value is not None else "").split())
        limit = FIELD_LIMITS.get(PAGE_TYPE[record_type], {}).get(field)
        if limit and len(text) > limit:
            raise ReviewValidationError(f"{field.replace('_', ' ').capitalize()} is {len(text)} "
                                        f"characters; the limit is {limit}.")
        if not text:
            out[column] = None
        elif how == "type":
            cat_code = CATEGORY_CODE.get(category or "")
            name = TYPE_NAME.get((cat_code, text))
            if name is None:
                raise ReviewValidationError("Pick a type that belongs to the category.")
            out[column] = name
        elif how == "sector":
            name = sectors_by_code.get(text.upper())
            if name is None:
                raise ReviewValidationError("Pick a sector from the list.")
            out[column] = name
        elif how == "region_code":
            out[column] = REGION_LABEL.get(text) or _value(cur, "region", text)
        elif how == "int":
            try:
                number = int(text)
            except ValueError as exc:
                raise ReviewValidationError("TRL is a whole number from 1 to 9.") from exc
            if not 1 <= number <= 9:
                raise ReviewValidationError("TRL is a whole number from 1 to 9.")
            out[column] = number
        elif how == "date":
            try:
                out[column] = date.fromisoformat(text[:10]).isoformat()
            except ValueError as exc:
                raise ReviewValidationError("A date is written YYYY-MM-DD.") from exc
        elif how == "format":
            out[column] = _one_of(text, FORMATS, "Format")
        elif how == "event_type":
            out[column] = _one_of(text, EVENT_TYPES, "Event type")
        else:
            try:
                out[column] = _value(cur, how, value)
            except WriterError as exc:
                raise ReviewValidationError(str(exc)) from exc
    if "category" in out and "category_type" not in out and current.get("category_type") \
            and out["category"] != current.get("category"):
        out["category_type"] = None                 # a type belongs to its category
    if out.get("state") and "region" not in out:
        from src.map_agent.actor_profile import region_for
        # A state is one of the US states' list, so the region follows from it.
        country = out.get("country", current.get("country")) or "United States"
        out["region"] = region_for(country, out["state"]) or None
    return out


# ------------------------------------------------------------------------------ store
class PgReviewStore:
    """Review Results' store on the new database (see the module's docstring)."""

    enable_test_canonical = False
    trial_cutoff = None
    admission_configured = True

    @contextmanager
    def _cursor(self):
        with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            yield cur

    def persistence_warnings(self) -> list[str]:
        return []                                   # kept in the database, not on disk

    def sync_state(self) -> list[dict]:
        return []

    def _sectors(self, cur) -> tuple[dict[str, str], dict[str, str]]:
        cur.execute("SELECT code, name FROM directory.sector")
        rows = cur.fetchall()
        return {r["name"]: r["code"] for r in rows}, {r["code"]: r["name"] for r in rows}

    # -- reading ------------------------------------------------------------------
    _SELECT = """
        SELECT ri.*, run.state->>'name' AS run_name, rq.title AS request_title, rq.kind AS request_kind,
               rec.status AS record_status, rec.name AS record_name,
               other.name AS other_name, other.status AS other_status,
               other.deleted_at AS other_deleted_at,
               (SELECT d.action FROM directory.decision d WHERE d.review_item_id = ri.review_item_id
                 ORDER BY d.decided_at DESC LIMIT 1) AS last_action,
               (SELECT u.full_name FROM directory.decision d JOIN directory.app_user u
                    ON u.user_id = d.by_user_id WHERE d.review_item_id = ri.review_item_id
                 ORDER BY d.decided_at DESC LIMIT 1) AS decided_by,
               (SELECT d.reason FROM directory.decision d WHERE d.review_item_id = ri.review_item_id
                 ORDER BY d.decided_at DESC LIMIT 1) AS last_reason
          FROM directory.review_item ri
          LEFT JOIN directory.run run ON run.run_id = ri.run_id
          LEFT JOIN directory.request rq ON rq.request_id = run.request_id
          LEFT JOIN directory.record rec ON rec.record_id = ri.record_id
          LEFT JOIN directory.record other ON other.record_id = ri.other_record_id
         WHERE ri.kind = ANY(%s) AND ri.status <> 'Withdrawn'"""

    def _rows(self, cur, where: str = "", params: tuple = ()) -> list[dict]:
        cur.execute(self._SELECT + where + " ORDER BY ri.created_at", (list(w.SETTLES), *params))
        return cur.fetchall()

    @staticmethod
    def _source_run(row: dict) -> str:
        payload = row["payload"] or {}
        if row["run_id"]:
            return str(row["run_id"])
        return str(payload.get("source_ref") or f"review:{str(row['kind']).lower().replace(' ', '-')}")

    @staticmethod
    def _description(row: dict) -> str:
        payload = row["payload"] or {}
        if row.get("request_title"):
            return f"{row['request_kind']}: {row['request_title']}"
        return str(payload.get("note") or payload.get("origin") or row["kind"])

    @staticmethod
    def _where_from(row: dict) -> tuple[str, str]:
        """(where the card came from, its name), in the page's words: never guessed from
        the wording, as the old labels were. "Manual" is a card someone added by hand."""
        payload = row["payload"] or {}
        source = row.get("request_kind") or payload.get("origin") or "Manual"
        source = {"Manual": "Added by hand", "Data Feed import": DATA_FEED,
                  "Data Feed": DATA_FEED}.get(source, source)
        name = row.get("request_title") or payload.get("note") or ""
        name = name.removeprefix(f"{source}:").removeprefix("Explore and Map:").strip()
        return source, name

    def _status(self, row: dict) -> tuple[str, str | None]:
        """(page status, decision kind). A parked card waits with its Parked record."""
        if row["status"] == "Waiting" and row["record_id"]:
            if row["record_status"] == "Verified":
                return "approved", "new"
            if row["record_status"] == "Rejected":
                return "rejected_by_reviewer", "reject"
            return "pending_review", "defer"
        return STATUS[row["status"]], DECISION_KIND.get(row["last_action"])

    def _decode(self, row: dict, sectors: dict[str, str]) -> dict:
        payload = row["payload"] or {}
        record_type = payload.get("record_type") or "organization"
        kind = PAGE_TYPE.get(record_type, "actor")
        columns = payload.get("columns") or {}
        fields = page_fields(record_type, columns, sectors)
        if record_type == "organization" and payload.get("sector") and "primary_sector" not in fields:
            fields["primary_sector"] = sectors.get(payload["sector"], payload["sector"])
        status, decision_kind = self._status(row)
        source_run = self._source_run(row)
        description = self._description(row)
        created = _stamp(row["created_at"]) or time.time()
        matches = []
        if row["other_record_id"]:
            matches.append({"entity_id": str(row["other_record_id"]), "name": row["other_name"],
                            "website": None, "status": row["other_status"],
                            "reason": payload.get("reason")})
        metadata = {
            # Not "review_item": the page keeps that word for the old agents' cards.
            "source_table": "new_database", "review_item_id": str(row["review_item_id"]),
            "card_kind": row["kind"], "record_status": row["record_status"],
            "top_matches": matches, "_why": columns.get("match_reason"),
            "initiated_by": row.get("decided_by") or None,
            "origin": payload.get("origin"), "source_ref": payload.get("source_ref"),
            "sector_codes": [sectors[payload["sector"]]] if payload.get("sector") in sectors else [],
            **({"duplicate_reason": payload.get("reason")} if row["kind"] == "Possible duplicate" else {}),
        }
        evidence = [{"url": s.get("url"), "title": s.get("title") or s.get("url"),
                     "snippet": s.get("supports")} for s in payload.get("sources") or []
                    if isinstance(s, dict) and s.get("url")]
        item = {
            "candidate_id": str(row["review_item_id"]),
            "source_run_id": source_run, "source_index": str(row["review_item_id"]),
            "source_description": description, "entity_type": kind,
            "display_name": payload.get("name") or "(no name)",
            "original_payload": dict(fields), "reviewed_payload": fields,
            "evidence": evidence, "agent_metadata": metadata,
            "duplicate_state": "possible_duplicate" if row["kind"] == "Possible duplicate" else "none",
            "status": status, "created_at": created, "reviewed_at": _stamp(row["decided_at"]),
            "reviewer": row.get("decided_by"), "review_notes": None,
            "rejection_reason": row["last_reason"] if status == "rejected_by_reviewer" else None,
            "canonical_entity_id": str(row["record_id"]) if row["record_id"] else None,
            "decision_kind": decision_kind, "admission_state": "applied" if row["decided_at"] else "not_applied",
            "admission_error": None, "admission_outcome": None, "folded_into": None,
            "editable_fields": [f for f in EDITABLE_FIELDS[kind] if f in FIELDS[record_type]],
            "field_constraints": {f: {"max_length": n} for f, n in FIELD_LIMITS.get(kind, {}).items()},
            "rejection_reasons": list(REJECTION_REASONS), "top_matches": matches,
            "review_reason": ("possible_duplicate" if row["kind"] == "Possible duplicate"
                              else "map_agent" if payload.get("origin") == "Explore and Map"
                              else "new_person" if kind == "person" else "new_record"),
            "record_status": row["record_status"],
            "run_group_key": source_run,
            "run_label": " · ".join(p for p in (*self._where_from(row), _short_day(created)) if p),
            "run_name": self._where_from(row)[1] or self._where_from(row)[0],
            "run_source": self._where_from(row)[0],
            "run_trigger": _run_trigger(description, source_run),
            "run_cadence": None,
            "run_initiated_by": NOT_RECORDED,
        }
        return item

    def get(self, candidate_id: str) -> dict:
        with self._cursor() as cur:
            rows = self._rows(cur, " AND ri.review_item_id::text = %s", (str(candidate_id),))
            by_name, _ = self._sectors(cur)
        if not rows:
            raise KeyError(candidate_id)
        return self._decode(rows[0], by_name)

    def source_run_ids(self) -> list[str]:
        with self._cursor() as cur:
            return sorted({self._source_run(r) for r in self._rows(cur)})

    def source_run_of(self, candidate_id: str) -> str | None:
        try:
            return self.get(candidate_id)["source_run_id"]
        except KeyError:
            return None

    def _all(self, hidden_runs=frozenset()) -> list[dict]:
        with self._cursor() as cur:
            rows = self._rows(cur)
            by_name, _ = self._sectors(cur)
        items = [self._decode(r, by_name) for r in rows]
        return [i for i in items if i["source_run_id"] not in hidden_runs]

    def list(self, *, status: str | None = "pending_review", entity_type: str | None = None,
             source_run_id: str | None = None, search: str | None = None,
             run_group: str | None = None, actor_category: str | None = None,
             review_reason: str | None = None, region: str | None = None,
             hidden_runs: frozenset[str] = frozenset()) -> dict:
        if status not in (*LIST_STATUSES, None, "all"):
            raise ReviewValidationError("Unsupported review status.")
        if entity_type not in ("actor", "person", "event", None, "all"):
            raise ReviewValidationError("Unsupported entity type.")
        since = time.time() - VERIFIED_SHOWN_DAYS * 86400
        everything = self._all(hidden_runs)
        shown = [i for i in everything
                 if i["status"] == "pending_review" or (i["reviewed_at"] or 0) >= since]

        def bucket(item):
            return "parked" if item["status"] == "pending_review" and item["decision_kind"] == "defer" \
                else item["status"]

        counts = {key: sum(1 for i in shown if bucket(i) == key) for key in LIST_STATUSES}
        items = shown if status in (None, "all") else [i for i in shown if bucket(i) == status]
        if entity_type not in (None, "all"):
            items = [i for i in items if i["entity_type"] == entity_type]
        if source_run_id:
            items = [i for i in items if i["source_run_id"] == source_run_id]
        if run_group and run_group != "all":
            items = [i for i in items if i["run_group_key"] == run_group]
        if search and search.strip():
            needle = search.strip().casefold()
            items = [i for i in items if needle in i["display_name"].casefold()
                     or needle in str(i["reviewed_payload"]).casefold()]
        if actor_category and actor_category != "all":
            if actor_category not in CATEGORY_LABELS:
                raise ReviewValidationError("Unsupported organization category.")
            items = [i for i in items if i["reviewed_payload"].get("actor_category") == actor_category]
        reason_counts: dict[str, int] = {}
        for i in items:
            if i.get("review_reason"):
                reason_counts[i["review_reason"]] = reason_counts.get(i["review_reason"], 0) + 1
        if review_reason and review_reason != "all":
            items = [i for i in items if i.get("review_reason") == review_reason]
        if region and region != "all":
            items = [i for i in items if region_for_state(
                i["reviewed_payload"].get("state_code") or i["reviewed_payload"].get("state"),
                i["reviewed_payload"].get("country")) == region]
        order = {"pending_review": 0, "approved": 1}
        items.sort(key=lambda i: (order.get(i["status"], 2), i["created_at"]))
        groups = self._groups(everything)
        return {
            "candidates": items,
            "counts": counts,
            "source_maps": [{"source_run_id": g["key"], "description": g["run_name"],
                             "candidate_count": g["candidate_count"]} for g in groups],
            "run_groups": groups,
            "reason_counts": dict(sorted(reason_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
            "review_redesign_cutoff": review_redesign_cutoff(),
            "admission_configured": True,
            "last_sync": [],
        }

    def run_groups(self, hidden_runs: frozenset[str] = frozenset()) -> list[dict]:
        return self._groups(self._all(hidden_runs))

    @staticmethod
    def _groups(items: list[dict]) -> list[dict]:
        groups: dict[str, dict] = {}
        for i in items:
            g = groups.setdefault(i["source_run_id"], {
                "key": i["source_run_id"], "description": i["source_description"],
                "label": i["run_label"], "name": i["run_name"], "source": i["run_source"],
                "earliest": i["created_at"], "latest": i["created_at"], "types": set(),
                "candidate_count": 0, "pending_count": 0, "status_counts": {}})
            g["earliest"] = min(g["earliest"], i["created_at"])
            g["latest"] = max(g["latest"], i["created_at"])
            g["types"].add(i["entity_type"])
            g["candidate_count"] += 1
            g["pending_count"] += i["status"] == "pending_review"
            g["status_counts"][i["status"]] = g["status_counts"].get(i["status"], 0) + 1
        out = []
        for key, g in groups.items():
            trigger = _run_trigger(g["description"], key)
            out.append({
                "key": key, "label": g["label"],
                "trigger": trigger, "trigger_label": TRIGGER_LABELS[trigger],
                "initiated_by": NOT_RECORDED, "candidate_count": g["candidate_count"],
                "pending_count": g["pending_count"], "earliest": g["earliest"], "latest": g["latest"],
                "is_backlog": False, "source_run_ids": [key],
                "run_type": ("data_feed" if g["source"] == DATA_FEED
                             else run_type_of(key, ",".join(sorted(g["types"])))),
                "run_name": g["name"], "run_date": _short_day(g["earliest"]),
                "status_counts": g["status_counts"],
            })
        out.sort(key=lambda g: (-g["latest"], g["key"]))
        return out

    # -- writing (through the writer) -------------------------------------------------
    def _writer(self, action, *args, **kwargs):
        try:
            with get_connection() as conn:
                return action(conn, *args, **kwargs)
        except NotFound as exc:
            raise KeyError(str(exc)) from exc
        except NotAllowed as exc:
            raise ReviewValidationError(str(exc)) from exc
        except WriterError as exc:
            message = str(exc)
            if "already decided" in message:
                raise ReviewConflict(message) from exc
            raise ReviewValidationError(message) from exc
        except psycopg.errors.ForeignKeyViolation as exc:
            raise ReviewValidationError("A value is not on its list (a state, category or "
                                        "sector): pick one from the list.") from exc
        except psycopg.errors.CheckViolation as exc:
            raise ReviewValidationError("A value is not one of the allowed ones.") from exc
        except psycopg.errors.DataException as exc:
            raise ReviewValidationError("A value has the wrong form (a number, a date or a list).") from exc

    def _changes(self, candidate_id: str, record_type: str, fields: dict, *,
                 implied: bool = False) -> dict:
        """The columns the page's fields would really change. The page sends its whole form,
        values it only displays differently included ("USA", a region it filled in), so
        what is already on the card is left out."""
        with self._cursor() as cur:
            cur.execute("SELECT payload FROM directory.review_item WHERE review_item_id::text = %s",
                        (str(candidate_id),))
            payload = cur.fetchone()["payload"] or {}
            current = dict(payload.get("columns") or {})
            _, by_code = self._sectors(cur)
            columns = columns_from(cur, record_type, fields or {}, current, by_code)
        # ``implied``: also count as unchanged what the page shows without it being on the
        # card (its sector; for a US state, its country and region). An ordinary card keeps
        # them as columns, so they are saved with the record.
        if implied and record_type == "organization":
            from src.map_agent.actor_profile import region_for
            if payload.get("sector"):
                current.setdefault("primary_sector", payload["sector"])
            if current.get("state"):
                current.setdefault("country", "United States")
                current.setdefault("region", region_for(current["country"], current["state"]) or None)
        empty = (None, "", [], {})
        return {k: v for k, v in columns.items()
                if not (current.get(k) == v or (v in empty and current.get(k) in empty))}

    def _edit(self, candidate_id: str, fields: dict, *, ghus_notes: str | None = None) -> None:
        item = self.get(candidate_id)
        if item["status"] != "pending_review" or item["decision_kind"] == "defer":
            raise ReviewConflict("Only pending candidates can be edited.")
        record_type = RECORD_TYPE[item["entity_type"]]
        columns = self._changes(candidate_id, record_type, fields)
        if ghus_notes:
            if record_type != "organization":
                raise ReviewValidationError("Analyst notes are kept for organizations only "
                                            "in the new database.")
            columns["ghus_notes"] = ghus_notes
        if columns:
            self._writer(w.edit_waiting, _who(), candidate_id, columns)

    def update(self, candidate_id: str, fields: dict) -> dict:
        self._edit(candidate_id, fields)
        return self.get(candidate_id)

    def admission_request(self, candidate_id: str, *, decision_kind: str, reviewer: str,
                          idempotency_key: str, target_id: str | None = None,
                          keep_both: bool = False, notes: str | None = None,
                          edited_payload: dict | None = None, hub_ids=None, proposed_hub=None,
                          rejection_reason: str | None = None,
                          rejection_reason_other: str | None = None, confirmed: bool = False,
                          ghus_notes: str | None = None) -> dict:
        """Checks the decision and says what the writer is to do; writes nothing."""
        if decision_kind not in DECISION_KIND.values():
            raise ReviewValidationError("Unsupported review decision.")
        if confirmed is not True:
            raise ReviewValidationError("Explicit confirmation is required.")
        if keep_both:
            raise ReviewValidationError("Keep both is available only for a location fact review.")
        if hub_ids or proposed_hub:
            raise ReviewValidationError("Hubs are not chosen in Review on the new database yet.")
        item = self.get(candidate_id)
        parked = item["decision_kind"] == "defer" and item["status"] == "pending_review"
        if item["status"] != "pending_review":
            raise ReviewConflict("This candidate has already been decided.")
        if decision_kind == "defer" and parked:
            raise ReviewConflict("This record is already parked.")
        if decision_kind == "same_existing":
            if not str(target_id or "").strip():
                raise ReviewValidationError("Select the existing record for a same-existing decision.")
            if parked:
                raise ReviewValidationError("This card was parked as its own record: verify or reject "
                                            "it here, or merge the two in the Directory.")
        if (edited_payload or ghus_notes) and decision_kind in ("reject", "defer"):
            edited_payload, ghus_notes = None, None
        if parked and edited_payload:
            # Its record is in the Directory: the form's unchanged values are not edits.
            edited_payload = self._changes(candidate_id, RECORD_TYPE[item["entity_type"]],
                                           edited_payload, implied=True) and edited_payload
        if (edited_payload or ghus_notes) and parked:
            raise ReviewValidationError("This record is parked in the Directory: edit it there.")
        reason = None
        if decision_kind == "reject":
            reason = str(rejection_reason or "").strip()
            if reason == "Other":
                reason = f"Other: {str(rejection_reason_other or '').strip()}".rstrip(": ")
        return {"new_database": True, "candidate_id": str(candidate_id),
                "decision_kind": decision_kind, "target_id": str(target_id or "").strip() or None,
                "notes": notes, "edited_payload": edited_payload or None,
                "ghus_notes": ghus_notes or None, "rejection_reason": reason,
                "record_id": item["canonical_entity_id"], "idempotency_key": idempotency_key}

    def apply(self, decision: dict) -> dict:
        """The decision, through the writer (a card parked earlier: see writer.review)."""
        who = _who()
        cid, kind, notes = decision["candidate_id"], decision["decision_kind"], decision["notes"]
        if decision.get("edited_payload") or decision.get("ghus_notes"):
            self._edit(cid, decision.get("edited_payload") or {}, ghus_notes=decision.get("ghus_notes"))
        record_id = decision.get("record_id")
        if kind == "new":
            done = self._writer(w.approve_new, who, cid, notes=notes)
        elif kind == "defer":
            done = self._writer(w.park, who, cid, notes=notes)
        elif kind == "same_existing":
            done = self._writer(w.same_as, who, cid, decision["target_id"], notes=notes)
        else:
            done = self._writer(w.reject, who, cid, reason=decision.get("rejection_reason"), notes=notes)
        return {"status": "applied", "canonical_entity_id": done.get("record_id"), **done}

    def record_admission_success(self, candidate_id: str, **_ignored) -> dict:
        return self.get(candidate_id)                 # the writer already saved it all

    def record_admission_failure(self, *_args, **_kwargs) -> None:
        return None                                   # nothing was saved: nothing to note

    def approve(self, candidate_id: str, *, reviewer: str, idempotency_key: str,
                confirmed: bool = False, notes: str | None = None,
                edited_payload: dict | None = None) -> dict:
        self.apply(self.admission_request(candidate_id, decision_kind="new", reviewer=reviewer,
                                          idempotency_key=idempotency_key, confirmed=confirmed,
                                          notes=notes, edited_payload=edited_payload))
        return self.get(candidate_id)

    def reject(self, candidate_id: str, *, reviewer: str, rejection_reason: str,
               idempotency_key: str, confirmed: bool = False, notes: str | None = None) -> dict:
        self.apply(self.admission_request(candidate_id, decision_kind="reject", reviewer=reviewer,
                                          idempotency_key=idempotency_key, confirmed=confirmed,
                                          notes=notes, rejection_reason=rejection_reason))
        return self.get(candidate_id)

    # -- what has no place on the new database yet --------------------------------------
    def _not_yet(self, *_args, **_kwargs):
        raise ReviewValidationError("This kind of review comes with the agents' move to the "
                                    "new database; it can't be decided here yet.")

    change_request = review_item_decision_request = category_decision_request = _not_yet

    def pending_by_run(self, run_ids: list[str]) -> dict[str, int]:
        wanted = {str(r) for r in run_ids}
        out: dict[str, int] = {}
        for i in self._all():
            if i["source_run_id"] in wanted and i["status"] == "pending_review":
                out[i["source_run_id"]] = out.get(i["source_run_id"], 0) + 1
        return out

    def retire_run(self, source_run_id: str, reason: str = "") -> int:
        return 0                                      # Data Feed's withdraw comes with Data Feed
