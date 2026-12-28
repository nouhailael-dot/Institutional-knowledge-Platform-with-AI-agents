"""The Data Feed on the new database (9 Dec 2026).

The page, its checks and its matching are unchanged; what changes is where an import
goes. On the live database it is handed to the backend's staging command; here:

    an import       a request ("Data Feed import") and its run; each row a run_item
    its source      the file uploaded ("Uploaded document": where it is kept, its SHA-256),
                    or GHUS itself for records typed on the page; every record points to it
    each row        through the writer (AGENTS.md rule 1), as the uploader:
                      new       added, Verified, with its sources and its links to
                                organizations already in the Directory
                      existing  its empty fields filled, its sector added; nothing overwritten
                      possible  not added: a "Possible duplicate" waits in Review Results
    Withdraw        what still waits in Review is closed as Withdrawn (nothing stored
                    is touched); the same file can then be sent again

Values go to the new columns by the approved field definitions
(ghus-backend/agents/collection/field_definitions.py STORAGE, read backwards). A value
the new tables do not accept, or have no column for, is not guessed into one (rule 7):
the row keeps it, and the import's answer names it.

"Complete and Update" (15 Dec 2026): an organization import is stored first, then each
organization it stored is read in the background like an update run (every field, the
approved definitions; ``directory_request_runner --complete-import``). Completing an
import afterwards, from Import history, is not on the new database yet.
"""
from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.datafeed import reference
from src.datafeed.bridge import DataFeedBridgeError
from src.datafeed.matching import Matcher, domain
from src.datafeed.service import (DataFeedError, DataFeedService, WITHDRAWN_REASON, _UUID)
from src.db import get_connection, get_readonly_connection
from writer.boxes import BOX_COLUMNS, shape_value, split_items as _split, text_of as _text
from writer import WriterError, washington_dc
from writer import review as review_writer
from writer import save as w

KIND = "Data Feed import"
TYPE = {"actor": "organization", "event": "event", "person": "person"}
NOT_YET_PEOPLE_EVENTS = ("Complete and Update is for organizations on the new database for now. "
                         "Untick it to store these records as they are in the file.")
NOT_YET = ("Completing an import after it is stored is not on the new database yet. Tick "
           "Complete and Update when you store the file.")
# A row's outcome on the run, from what the writer did.
OUTCOME = {"add": "Saved", "fill": "Updated existing", "hold": "Waiting in Review",
           "waiting": "Duplicate"}

# The organization's columns that are written as they are in the sheet.
ORG_TEXT = {"description": "description", "category_note": "classification_note",
            "primary_technical_focus": "technical_focus", "technical_approach": "technical_approach",
            "current_activities": "current_activities", "funding_summary": "funding_summary",
            "ghus_notes": "ghus_notes", "development_stage": "development_stage"}
PARENT_LINKS = {"unit_of": ("unit of", "parent_organization"),
                "operated_by": ("operated by", "operated_by")}
EVENT_TYPES = {"conference", "summit", "workshop", "forum", "symposium", "expo", "webinar",
               "hackathon", "training"}
FORMATS = {"in_person": "In person", "online": "Online", "hybrid": "Hybrid"}
FREQUENCY = {"annual": "Annual", "one_time": "One-time"}       # "recurring" has no match: left empty
ACCESS = ("Open registration", "Members only", "Invitation only", "Paid", "Free")
_YEAR = re.compile(r"^\s*(1[89]\d\d|20\d\d|2100)\s*$")


# ---------------------------------------------------------------------- the columns
class Lists:
    """The new database's lists, by the codes the Data Feed checks rows against."""

    def __init__(self, cur):
        cur.execute("SELECT code, name FROM directory.category")
        self.category = {r["code"]: r["name"] for r in cur.fetchall()}
        cur.execute("SELECT category, code, name FROM directory.category_type")
        self.types = {(r["category"], r["code"]): r["name"] for r in cur.fetchall()}
        cur.execute("SELECT code, name FROM directory.sector")
        self.sector = {r["code"].upper(): r["name"] for r in cur.fetchall()}
        cur.execute("SELECT state_code FROM directory.state")
        self.states = {r["state_code"] for r in cur.fetchall()}
        cur.execute("SELECT column_name, data_type, udt_name FROM information_schema.columns "
                    "WHERE table_schema = 'directory' AND table_name IN ('organization', 'event', 'person')")
        self.kinds = {r["column_name"]: r["udt_name"] for r in cur.fetchall()}

    def sector_name(self, code) -> str | None:
        return self.sector.get(str(code or "").upper())

    def state(self, code) -> str | None:
        code = str(code or "").strip().upper()
        if washington_dc(code):
            return "DC"                   # Washington DC: state DC, city "Washington, DC" (migration 017)
        return code if code in self.states else None

    def shaped(self, column: str, value) -> Any:
        """A sheet's value in the column's own form (``writer.boxes.shape_value``)."""
        return shape_value(self.kinds.get(column), value)


def columns(lists: Lists, record_type: str, p: dict) -> tuple[dict, list[str]]:
    """A checked row's payload in the new table's columns, and what had nowhere to go."""
    from src.directory_writes import full_country
    from src.map_agent.actor_profile import region_for

    left: list[str] = []
    if record_type == "actor":
        category = lists.category.get(p.get("actor_category") or "")
        kind = lists.types.get((category, p.get("category_type") or "")) if category else None
        state = lists.state(p.get("state_code") or p.get("state"))
        country = full_country(_text(p.get("country")))
        sectors = [n for n in (lists.sector_name(c) for c in p.get("sector_codes") or
                               [p.get("primary_sector")]) if n]
        cols: dict[str, Any] = {
            "name": _text(p.get("name")), "other_names": _split(p.get("alternate_names")),
            "website": _text(p.get("website")), "website_domain": domain(p.get("website")) or None,
            "category": category, "category_type": kind,
            "primary_sector": sectors[0] if sectors else None, "other_sectors": sectors[1:] or None,
            "city": _text(p.get("city") or p.get("location_city")), "state": state,
            "country": country, "region": region_for(country, state) or None,
            "source_urls": [p["source_url"]] if p.get("source_url") else None,
        }
        for key, column in ORG_TEXT.items():
            if p.get(key):
                cols[column] = lists.shaped(column, p[key])
        link = PARENT_LINKS.get(p.get("parent_relationship") or "")
        if link and p.get("parent_name"):
            cols[link[1]] = _text(p["parent_name"])
        for box, value in (p.get("light_pull_values") or {}).items():
            if box == "published_stage_or_trl":
                cols.setdefault("development_stage", lists.shaped("development_stage", value))
                continue
            column = BOX_COLUMNS.get(box)
            if column == "founding_location" and _YEAR.match(str(value)):
                column = "founding_year"
            if column is None:
                left.append(box)
                continue
            cols[column] = lists.shaped(column, value)
        if p.get("actor_category") and not category:
            left.append("actor_category")
    elif record_type == "event":
        access = _split(p.get("access_type")) or []
        known = [a for a in ACCESS if any(a.casefold() == x.casefold() for x in access)]
        if len(known) < len(access):
            left.append("access_type")
        frequency = FREQUENCY.get(p.get("recurring_pattern") or "")
        if p.get("recurring_pattern") and not frequency:
            left.append("recurring_pattern")
        cols = {
            "name": _text(p.get("name")),
            "event_type": (p.get("event_type") or "").capitalize() if p.get("event_type") in EVENT_TYPES else None,
            "description": _text(p.get("description")), "topics": _split(p.get("thematic_focus")),
            "sectors": [n for n in (lists.sector_name(c) for c in p.get("sector_codes") or []) if n] or None,
            "start_date": p.get("start_date"), "end_date": p.get("end_date"),
            "frequency": frequency, "event_format": FORMATS.get(p.get("event_format") or ""),
            "venue": _text(p.get("venue")), "city": _text(p.get("city")),
            "state": lists.state(p.get("state")), "country": full_country(_text(p.get("country"))),
            "website": _text(p.get("website")), "registration_url": _text(p.get("registration_url")),
            "access_type": known or None, "attendance": _text(p.get("expected_attendance")),
            "organizers": _split(p.get("organizer")), "sponsors": _split(p.get("sponsoring_orgs")),
            "ghus_notes": _text(p.get("ghus_notes")),                 # migration 015
        }
    else:
        cols = {
            "full_name": _text(p.get("name")), "title": _text(p.get("role")),
            "organization": _text(p.get("affiliation")), "bio": _text(p.get("bio")),
            "public_profile_url": _text(p.get("bio_url")), "linkedin_url": _text(p.get("linkedin_url")),
            "email": _text(p.get("email")), "topics": _split(p.get("expertise")),
            "ghus_notes": _text(p.get("ghus_notes")),                 # migration 015
            "city": _text(p.get("city")), "state": lists.state(p.get("state_code") or p.get("state")),
            "country": full_country(_text(p.get("country"))),
        }
    return {k: v for k, v in cols.items() if v not in (None, "", [], {})}, left


def _sources(record_type: str, p: dict, import_source: str | None) -> list[w.Source]:
    out = [w.Source(url=None, source_id=import_source, supports="Data Feed import")] if import_source else []
    for key in ("source_url", "website", "bio_url", "linkedin_url"):
        url = str(p.get(key) or "")
        if url.startswith("http") and all(s.url != url for s in out):
            out.append(w.Source(url=url, supports="Given in the Data Feed import"))
    return out


def _links(matcher: Matcher, record_type: str, p: dict) -> tuple[list[w.Link], list[str]]:
    """Links to organizations already in the Directory, and the names not found (kept as text)."""
    links, missing = [], []
    if record_type == "actor":
        link = PARENT_LINKS.get(p.get("parent_relationship") or "")
        parent = (p.get("parent_connection") or {}).get("actor_id")
        if link and parent:
            links.append(w.Link(type=link[0], other_record_id=parent))
    elif record_type == "person" and p.get("affiliation"):
        if p.get("affiliation_actor_id"):
            links.append(w.Link(type="affiliated with", other_record_id=p["affiliation_actor_id"],
                                role=_text(p.get("role"))))
        else:
            missing.append(_text(p["affiliation"]))
    elif record_type == "event":
        for name in _split(p.get("organizer")) or []:
            found = matcher.parent(name)
            if found.get("actor_id"):
                links.append(w.Link(type="organizes", other_record_id=found["actor_id"], outgoing=False))
            else:
                missing.append(name)
    return links, [m for m in missing if m]


# --------------------------------------------------------------------- the stager
class DirectoryStager:
    """Stands where the live database's staging bridge stands: the service asks it to
    check, store and withdraw an import, and it does so in the new database."""

    configured = True
    local_database = True
    database_url = ""

    def __init__(self, connect=None, start=None):
        import subprocess
        self._connect = connect or get_connection
        self.start = start or subprocess.Popen        # tests give their own: no real run

    @staticmethod
    def _who():
        from src.directory_writes import acting
        return acting()

    def already_imported(self, cur, sha: str | None) -> str | None:
        """The import of this exact file still standing (not all withdrawn or refused)."""
        if not sha:
            return None
        cur.execute(
            "SELECT ru.run_id::text FROM directory.request rq JOIN directory.run ru USING (request_id) "
            "WHERE rq.kind = %s AND rq.scope->>'file_sha256' = %s AND EXISTS (SELECT 1 FROM "
            "directory.run_item ri WHERE ri.run_id = ru.run_id AND ri.outcome NOT IN ('Withdrawn', 'Not saved')) "
            "ORDER BY ru.started_at DESC LIMIT 1", (KIND, sha))
        row = cur.fetchone()
        return row["run_id"] if row else None

    last_admissions: list[dict] = []

    @staticmethod
    def _waiting(cur, batch: dict) -> set[str]:
        """The rows' names a card already waits for in Review (not sent twice)."""
        names = [str((r.get("payload") or {}).get("name") or "") for r in batch.get("rows") or []]
        cur.execute("SELECT DISTINCT payload->>'name' AS name FROM directory.review_item "
                    "WHERE status IN ('Waiting', 'Parked') AND kind IN ('New record', 'Possible duplicate') "
                    "AND payload->>'name' = ANY(%s)", (names,))
        return {r["name"] for r in cur.fetchall()}

    def check(self, batch: dict) -> dict:
        """Writes nothing: whether this file is already in, and which rows already wait in Review."""
        with self._connect() as conn, conn.cursor(row_factory=dict_row) as cur:
            already = self.already_imported(cur, batch.get("file_sha256"))
            waiting = self._waiting(cur, batch)
        rows = [{"row_number": r["row_number"], "errors": [], "warnings": [],
                 "outcome": "already_awaiting_review" if (r.get("payload") or {}).get("name") in waiting else "ok"}
                for r in batch.get("rows") or []]
        return {"rows": rows, "already_imported_run_id": already}

    def stage(self, batch: dict) -> dict:
        """Store the import: its request, run and rows, then each row through the writer,
        each in its own transaction (one refused row never stops the others)."""
        if batch.get("admission") != "directory":
            raise DataFeedBridgeError("On the new database an import is stored in the Directory.",
                                      rejected=True)
        try:
            who = self._who()
        except WriterError as exc:
            raise DataFeedBridgeError(str(exc), rejected=True) from exc
        record_type = batch["record_type"]
        with self._connect() as conn:
            with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
                already = self.already_imported(cur, batch.get("file_sha256"))
                if already:
                    return {"status": "already_imported", "run_id": already, "staged": 0, "rows": [],
                            "admissions": []}
                scope = {k: batch.get(k) for k in ("record_type", "method", "import_name", "file_name",
                                                   "file_sha256", "uploaded_by", "admission",
                                                   "rows_total", "rows_invalid", "attestation",
                                                   "template_version")}
                cur.execute("INSERT INTO directory.request (kind, title, owner_user_id, scope, status) "
                            "VALUES (%s, %s, %s, %s, 'Ended') RETURNING request_id",
                            (KIND, batch["import_name"][:500], who.user_id, Jsonb(scope)))
                request_id = cur.fetchone()["request_id"]
                cur.execute("INSERT INTO directory.run (request_id, status, trigger, started_by) "
                            "VALUES (%s, 'Running', 'Manual', %s) RETURNING run_id", (request_id, who.user_id))
                run_id = str(cur.fetchone()["run_id"])
                items = {}
                for row in batch.get("rows") or []:
                    cur.execute("INSERT INTO directory.run_item (run_id, record_type, payload, card_key) "
                                "VALUES (%s, %s, %s, %s) RETURNING run_item_id",
                                (run_id, TYPE[record_type],
                                 Jsonb({k: row.get(k) for k in ("row_number", "payload", "original",
                                                                 "match", "warnings")}, dumps=_dumps),
                                 f"row-{row['row_number']}"))
                    items[row["row_number"]] = str(cur.fetchone()["run_item_id"])
            file_name = batch.get("file_name")
            source_id = w.add_import_source(
                conn, who, run_id=run_id,
                title=f"{batch['import_name']}" + (f" ({file_name})" if file_name else ""),
                file_path=original_path(run_id, file_name) if batch.get("method") == "upload" else None,
                sha256=batch.get("file_sha256"))
            with conn.cursor(row_factory=dict_row) as cur:
                lists, matcher = Lists(cur), Matcher(conn)
                waiting = self._waiting(cur, batch)
            conn.commit()
            admissions = [self._row(conn, who, record_type, row, run_id, items[row["row_number"]],
                                    source_id, lists, matcher, waiting)
                          for row in batch.get("rows") or []]
            self.last_admissions = admissions
            counts = {o: sum(a["run_outcome"] == o for a in admissions)
                      for o in ("Saved", "Updated existing", "Waiting in Review", "Not saved")}
            with conn.transaction():
                conn.execute("UPDATE directory.run SET status = 'Finished', finished_at = now(), counts = %s "
                             "WHERE run_id = %s", (Jsonb(counts), run_id))
        # Complete and Update (15 Dec 2026): the organizations just stored are read next,
        # in the background (start_enrich_then_admit).
        completing = (bool(batch.get("ai_enrichment")) and record_type == "actor"
                      and any(a["run_outcome"] in ("Saved", "Updated existing") for a in admissions))
        return {"status": "staged", "run_id": run_id, "staged": len(admissions),
                "rows": [{"row_number": a["row_number"], "outcome": a["outcome"]} for a in admissions],
                "admissions": admissions, "admissions_pending": completing,
                "already_awaiting_review": sum(a["outcome"] == "already_waiting" for a in admissions)}

    def _row(self, conn, who, record_type: str, row: dict, run_id: str, run_item_id: str,
             source_id: str, lists: Lists, matcher: Matcher, waiting: set[str]) -> dict:
        p, match = row.get("payload") or {}, row.get("match") or {"kind": "new"}
        number = row["row_number"]
        if str(p.get("name") or "") in waiting:
            note = "Already waiting in Review Results: not sent twice."
            self._mark(conn, run_item_id, "Duplicate", None, note)
            return {"row_number": number, "outcome": "already_waiting", "run_outcome": "Duplicate",
                    "entity_id": None, "reason": note, "organization_missing": None, "not_kept": []}
        try:
            cols, left = columns(lists, record_type, p)
            links, missing = _links(matcher, record_type, p)
            conn.commit()
            card = w.Card(record_type=TYPE[record_type], columns=cols, origin="Data Feed",
                          sources=_sources(record_type, p, source_id), links=links,
                          source_ref=f"datafeed:{run_id}",
                          note=f"Data Feed import, row {number}")
            if match.get("kind") == "existing" and match.get("entity_id"):
                action, done = "fill", w.fill_record(conn, who, match["entity_id"], card, run_id=run_id)
                outcome = "matched_existing"
            elif match.get("kind") == "possible" and match.get("entity_id"):
                done = w.hold_possible(conn, who, match["entity_id"], card,
                                       reason=f"It may be {match.get('name')}, already in the Directory "
                                              f"({match.get('reason')}).",
                                       run_id=run_id, run_item_id=run_item_id)
                action = "hold" if done["outcome"] == "held" else "waiting"
                outcome = "possible_duplicate" if done["outcome"] == "held" else "already_waiting"
            else:
                action, done = "add", w.add_record(conn, who, card, run_id=run_id)
                outcome = "stored"
            note = "; ".join(filter(None, [
                f"Not kept (no column for it on the new database): {', '.join(sorted(left))}" if left else "",
                f"Not in the Directory yet, kept as text: {'; '.join(missing)}" if missing else ""])) or None
            saved = done.get("record_id") if action in ("add", "fill") else None
            self._mark(conn, run_item_id, OUTCOME[action], saved, note)
            return {"row_number": number, "outcome": outcome, "run_outcome": OUTCOME[action],
                    "entity_id": saved, "reason": note or "",
                    "organization_missing": missing[0] if record_type == "person" and missing else None,
                    "not_kept": sorted(left)}
        except (WriterError, psycopg.Error) as exc:
            conn.rollback()
            reason = str(exc) if isinstance(exc, WriterError) else (
                "The database did not accept it: "
                + str(getattr(exc.diag, "message_primary", "") or exc).split("\n")[0][:200])
            self._mark(conn, run_item_id, "Not saved", None, reason)
            return {"row_number": number, "outcome": "not_stored", "run_outcome": "Not saved",
                    "entity_id": None, "reason": reason, "organization_missing": None, "not_kept": []}

    @staticmethod
    def _mark(conn, run_item_id: str, outcome: str, record_id: str | None, note: str | None) -> None:
        with conn.transaction():
            conn.execute("UPDATE directory.run_item SET outcome = %s, saved_record_id = %s, outcome_note = %s "
                         "WHERE run_item_id = %s", (outcome, record_id, note, run_item_id))

    def withdraw(self, run_id: str, by: str) -> dict:
        """Close what this import left waiting in Review, when none of it was stored."""
        with self._connect() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("SELECT count(*) FILTER (WHERE ri.outcome IN ('Saved', 'Updated existing')) AS stored, "
                            "count(*) FILTER (WHERE ri.outcome = 'Waiting in Review') AS waiting "
                            "FROM directory.run ru JOIN directory.request rq USING (request_id) "
                            "LEFT JOIN directory.run_item ri ON ri.run_id = ru.run_id "
                            "WHERE ru.run_id = %s AND rq.kind = %s GROUP BY ru.run_id", (run_id, KIND))
                row = cur.fetchone()
            conn.commit()
            if row is None:
                raise DataFeedBridgeError("Unknown import.", rejected=True)
            if row["stored"]:
                raise DataFeedBridgeError("Part of this import is already in the Directory, so it cannot "
                                          "be withdrawn.", rejected=True)
            if not row["waiting"]:
                raise DataFeedBridgeError("Nothing of this import waits in Review.", rejected=True)
            try:
                done = review_writer.withdraw_run(conn, self._who(), run_id, reason=WITHDRAWN_REASON)
            except WriterError as exc:
                raise DataFeedBridgeError(str(exc), rejected=True) from exc
        return {"status": "withdrawn", "run_id": run_id, "withdrawn": done["withdrawn"], "by": by}

    def completion_estimate(self, run_id: str) -> dict:
        raise DataFeedBridgeError(NOT_YET)

    def start_completion(self, run_id, max_usd, log_path) -> int:
        raise DataFeedBridgeError(NOT_YET)

    def start_enrich_then_admit(self, run_id, max_usd, log_path) -> int:
        """Complete and Update the organizations an import stored, in the background
        (minutes): the backend's update run on each (``directory_request_runner
        --complete-import``), within ``max_usd`` for the whole import. Returns its process id."""
        import os
        import subprocess
        import sys

        backend = Path(__file__).resolve().parents[2] / "ghus-backend"
        command = [sys.executable, "-m", "agents.collection.directory_request_runner",
                   "--complete-import", str(run_id), "--live", "--max-usd", f"{float(max_usd):.2f}"]
        if not _local_test_database(os.environ.get("DATABASE_URL", "")):
            # The person pressed Store with Complete and Update ticked: the explicit dispatch.
            command.append("--allow-shared-database")
        if not os.environ.get("DATABASE_URL"):
            raise DataFeedBridgeError("Complete and Update could not start: no database is set "
                                      "for it. The records are stored as they are in the file.")
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as log:
            process = self.start(command, cwd=backend, env=dict(os.environ),
                                 stdout=log, stderr=subprocess.STDOUT)
        return int(getattr(process, "pid", 0) or 0)


def _local_test_database(url: str) -> bool:
    from urllib.parse import urlsplit
    parts = urlsplit(str(url).replace("postgresql+psycopg://", "postgresql://"))
    return parts.hostname in ("127.0.0.1", "localhost", "::1") and parts.path.endswith("_test")


def _dumps(value) -> str:
    import json
    return json.dumps(value, ensure_ascii=False, default=str)


def original_path(run_id: str, file_name: str | None) -> str:
    """Where an import's file is kept: the same name locally and in storage."""
    safe = re.sub(r"[^\w.\- ]", "_", Path(file_name or "import").name)
    return f"datafeed/{run_id}__{safe}"


# --------------------------------------------------------------------- the service
STATUS = {"Saved": "Added to the Directory", "Updated existing": "Matched to existing record",
          "Rejected": "Rejected", "Withdrawn": "Withdrawn", "Duplicate": "Already waiting in Review"}


class DirectoryDataFeedService(DataFeedService):
    """The Data Feed page's service on the new database."""

    _vocab: tuple[float, dict] | None = None

    def __init__(self, *, connect=None, preview_dir: Path | None = None):
        super().__init__(bridge=DirectoryStager(connect), connect=connect or get_readonly_connection,
                         preview_dir=preview_dir)
        self._write = connect or get_connection

    def vocabularies(self) -> dict[str, Any]:
        """The template's lists, with the new database's sectors (topics are kept as text
        on the record there; there is no topic list to check against)."""
        if self._vocab and time.monotonic() - self._vocab[0] < reference.CACHE_SECONDS:
            return self._vocab[1]
        value = dict(reference.vocabularies(None))
        try:
            with self.connect() as conn:
                rows = conn.execute("SELECT code, name FROM directory.sector WHERE active "
                                    "ORDER BY is_thematic DESC, name").fetchall()
            value.update(sectors=[{"code": c, "label": n} for c, n in rows], topics=[], source="database")
        except Exception:  # noqa: BLE001 - the taxonomy's list, as on the live page
            pass
        self._vocab = (time.monotonic(), value)
        return value

    def _match(self, record_type, results, notes) -> None:
        super()._match(record_type, results, notes)
        # On the new database a person is added with their organization kept as text
        # until it is in the Directory (as Explore and Map does, 7 Dec 2026).
        for result in results:
            result["warnings"] = [
                (f"Row {result['row_number']}: the organization is not in the Directory as written; "
                 "the person is added with it kept as text.")
                if "A person is added only once their organization is" in str(w_) else w_
                for w_ in result.get("warnings") or []]

    def _backend_check(self, record_type, method, results, file_info) -> dict[str, Any]:
        answer = super()._backend_check(record_type, method, results, file_info)
        answer.pop("message", None)
        return answer

    def confirm(self, preview_id: str, **kwargs) -> dict[str, Any]:
        # Complete and Update only when the box is ticked (never the shared default), and
        # on the new database for organizations only (15 Dec 2026).
        kwargs["ai_enrichment"] = bool(kwargs.get("ai_enrichment"))
        if kwargs["ai_enrichment"] and self.preview(preview_id).get("record_type") != "actor":
            raise DataFeedError(NOT_YET_PEOPLE_EVENTS)
        if kwargs.get("admission", "directory") != "directory":
            raise DataFeedError("On the new database an import is stored in the Directory.")
        self.bridge.last_admissions = []
        answer = super().confirm(preview_id, **kwargs)
        # What a row had that the new tables have no column for: named, never dropped silently.
        answer["not_kept"] = [{"row_number": a["row_number"], "fields": a["not_kept"]}
                              for a in self.bridge.last_admissions if a.get("not_kept")]
        return answer

    @staticmethod
    def _claim_ownership(preview, run_id, admitted) -> None:
        """Nothing to claim: the writer made the uploader the owner of what was added."""

    def _keep_original(self, preview: dict[str, Any], run_id: object, import_name: str = "") -> None:
        super()._keep_original(preview, run_id, import_name)
        from src.datafeed import originals
        kept = self._kept_here(str(run_id or ""))
        if kept is not None:
            originals.upload(kept, f"datafeed/{kept.name}")      # the name original_path gives

    def _kept_here(self, run_id: str) -> Path | None:
        if not _UUID.match(run_id or "") or not self.originals_dir.is_dir():
            return None
        return next(iter(sorted(self.originals_dir.glob(f"{run_id}__*"))), None)

    def original_file(self, run_id: str, sha256: str | None = None) -> Path | None:
        if not _UUID.match(run_id or ""):
            return None
        kept = self._kept_here(run_id)
        if kept is not None:
            return kept
        from src.datafeed import originals
        with self.connect() as conn:
            row = conn.execute("SELECT s.file_path FROM directory.source s WHERE s.run_id = %s "
                               "AND s.kind = 'Uploaded document' LIMIT 1", (run_id,)).fetchone()
        if row and row[0]:
            return originals.download(row[0], self.originals_dir)
        return self._file_by_sha(sha256) if sha256 else None

    # -- Import History -----------------------------------------------------------------
    def history(self, limit: int = 100) -> list[dict[str, Any]]:
        from src.identity import current_user_id
        with self.connect() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(HISTORY_SQL, {"kind": KIND, "limit": limit, "me": current_user_id()})
            rows = cur.fetchall()
        out = []
        for r in rows:
            scope = r["scope"] or {}
            if scope.get("method") not in ("upload", "manual"):
                continue
            if r["withdrawn"] and not (r["stored_new"] or r["stored_existing"] or r["waiting"] or r["parked"]):
                continue                             # withdrawn to be sent again
            counts = {"pending": 0, "approved_new": r["stored_new"], "matched_existing": r["stored_existing"],
                      "rejected": r["rejected"], "deferred": r["parked"], "in_review": r["waiting"]}
            out.append({
                "run_id": r["run_id"], "record_type": scope.get("record_type"),
                "uploaded_at": r["started_at"].isoformat() if r["started_at"] else None,
                "import_name": scope.get("import_name") or r["title"], "method": scope.get("method"),
                "file_name": scope.get("file_name"), "uploaded_by": scope.get("uploaded_by"),
                "admission": "directory", "rows_total": scope.get("rows_total"),
                "rows_invalid": scope.get("rows_invalid"), "staged": r["items"],
                "already_awaiting_review": 0, "counts": counts,
                "status": "Partly in Review" if r["waiting"] or r["parked"] else "Stored",
                "light_pull_read": 0, "has_file": bool(r["has_file"]) or self._kept_here(r["run_id"]) is not None,
                "organizations_missing": list(r["missing"] or []),
                "can_withdraw": bool(r["waiting"]) and not (r["stored_new"] or r["stored_existing"]),
            })
        return out

    def import_records(self, run_id: str) -> list[dict[str, Any]]:
        if not _UUID.match(run_id or ""):
            raise DataFeedError("Unknown import.")
        with self.connect() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute(RECORDS_SQL, {"run": run_id, "kind": KIND})
            rows = cur.fetchall()
        if not rows:
            raise DataFeedError("Unknown import.")
        out = []
        for r in rows:
            if r["outcome"] == "Waiting in Review":
                status = "Deferred in Review" if r["card_status"] == "Parked" else "Awaiting Review"
            elif r["outcome"] == "Not saved":
                status = "Not stored" + (f": {r['outcome_note']}" if r["outcome_note"] else "")
            else:
                status = STATUS.get(r["outcome"], r["outcome"])
            out.append({"row_number": r["row_number"], "name": r["name"], "status": status,
                        "entity_id": r["saved_record_id"], "light_pull_read": False})
        return out

    def created_entities(self, run_id: str) -> list[str]:
        if not _UUID.match(run_id or ""):
            return []
        with self.connect() as conn:
            rows = conn.execute("SELECT saved_record_id::text FROM directory.run_item WHERE run_id = %s "
                                "AND outcome = 'Saved'", (run_id,)).fetchall()
        return [r[0] for r in rows if r[0]]

    def _actor_import(self, run_id: str) -> None:
        raise DataFeedError(NOT_YET)


HISTORY_SQL = """
SELECT ru.run_id::text, ru.started_at, rq.title, rq.scope,
       count(ri.run_item_id) AS items,
       count(*) FILTER (WHERE ri.outcome = 'Saved') AS stored_new,
       count(*) FILTER (WHERE ri.outcome = 'Updated existing') AS stored_existing,
       count(*) FILTER (WHERE ri.outcome = 'Rejected') AS rejected,
       count(*) FILTER (WHERE ri.outcome = 'Withdrawn') AS withdrawn,
       count(*) FILTER (WHERE ri.outcome = 'Waiting in Review' AND card.status = 'Waiting') AS waiting,
       count(*) FILTER (WHERE ri.outcome = 'Waiting in Review' AND card.status = 'Parked') AS parked,
       array_remove(array_agg(DISTINCT CASE WHEN ri.record_type = 'person'
             AND ri.outcome_note LIKE 'Not in the Directory yet%%' THEN ri.payload->'payload'->>'affiliation' END), NULL)
           AS missing,
       bool_or(src.source_id IS NOT NULL) AS has_file
  FROM directory.request rq
  JOIN directory.run ru USING (request_id)
  LEFT JOIN directory.run_item ri ON ri.run_id = ru.run_id
  LEFT JOIN directory.review_item card ON card.run_item_id = ri.run_item_id
  LEFT JOIN directory.source src ON src.run_id = ru.run_id AND src.kind = 'Uploaded document'
 WHERE rq.kind = %(kind)s
   AND (%(me)s::uuid IS NULL OR rq.owner_user_id IS NULL OR rq.owner_user_id = %(me)s::uuid)
 GROUP BY ru.run_id, ru.started_at, rq.title, rq.scope
 ORDER BY ru.started_at DESC
 LIMIT %(limit)s
"""

RECORDS_SQL = """
SELECT (ri.payload->>'row_number')::int AS row_number,
       coalesce(ri.payload->'payload'->>'name', '') AS name,
       ri.outcome, ri.outcome_note, ri.saved_record_id::text, card.status AS card_status
  FROM directory.run_item ri
  JOIN directory.run ru USING (run_id)
  JOIN directory.request rq USING (request_id)
  LEFT JOIN directory.review_item card ON card.run_item_id = ri.run_item_id
 WHERE ri.run_id = %(run)s AND rq.kind = %(kind)s
 ORDER BY 1
"""
