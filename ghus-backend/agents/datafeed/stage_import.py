"""Stage records a GHUS person supplied through the Data Feed, for Review.

    python -m agents.datafeed.stage_import --batch BATCH.json            # check only
    python -m agents.datafeed.stage_import --batch BATCH.json --live     # stage

The platform's Data Feed page (spreadsheet upload or manual form) validates
and previews a batch, then hands it here. Nothing canonical is written: each
record is staged exactly where open-web discovery stages its finds -

    actor   -> search_candidate (score_band 'review')
    event   -> staged_record + event_review_queue
    person  -> staged_record + source + person_review_queue

- so it appears in Review, and only a GHUS reviewer's decision admits it,
through ``agents.review.admission`` and the approved writer
``agents.discovery.promote``. Admitted records are labelled with their origin
(``ghus_uploaded_doc`` or ``ghus_manual``) and start Parked; nothing here or
there makes a record Verified.

Check mode (the default) applies the backend's own rules to every row and
reads the database (records already waiting in Review, match targets), but
writes nothing. ``--live`` also needs ``DATAFEED_WRITES_ENABLED=true``; it
re-checks, refuses the whole batch if any row fails, and stages everything in
ONE transaction: an interrupted import leaves nothing behind and can simply be
sent again. Sending the same batch twice stages it once (``batch_key``), and a
row identical to one already waiting in Review from an earlier import is not
staged again.

Admission. Every live batch names its uploader and carries their attestation
that the records come from a GHUS source; that is recorded with the import.
``admission`` is "review" (the default: every record waits in Review) or
"verified": the uploader also attests they are authorized GHUS staff verifying
these records (policy of 2026-10-26, migration 590). Then each NEW actor with a
category type is admitted at once through ``agents.review.admission`` - the
approved path, entity resolution included - and verified by a labelled
``ghus_import`` event naming the uploader and the file and row. A record that
matches one on the map, lacks a type, or that admission refuses stays in
Review, and the result says why. Events and people always go to Review.

"directory" (GHUS decision of 2026-11-03: Data Feed records are stored in the
directory, nothing goes to Review): every staged record goes through the same
approved admission path. A record matching one already in the directory updates
that record (same_existing); every other one is created - an organization
verified by the labelled ``ghus_import`` event. People and events are admitted
at once. Organizations are admitted after the Light Pull completed their empty
boxes from their own pages (``--enrich-then-admit``), so they arrive with what
could be found; a record the writer refuses is reported, never guessed.

Output: one JSON object on stdout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text

from agents.common.topics import topic_rows

ROOT = Path(__file__).resolve().parents[2]

CONTRACT = "ghus-datafeed-batch/1"
SOURCE_NAME = "ghus_data_feed"
# An import taken back to be sent again (13 Nov 2026): every record it left waiting
# is rejected with this reason. A withdrawn import is not "already imported", and
# Import History no longer lists it (src/datafeed/service.py reads the same text).
WITHDRAWN_REASON = "Withdrawn from Import History to be imported again"
RECORD_TYPES = ("actor", "event", "person")
ADMISSIONS = ("review", "verified", "directory")
# "map": a result of the platform's Explore and Map that a GHUS reviewer checked
# and verified (28 Oct 2026). It was found by the mapping pipeline, so it keeps
# that origin (claude_discovered, shown as AI mapped), never "imported".
METHODS = {"upload": "ghus_uploaded_doc", "manual": "ghus_manual", "map": "claude_discovered"}
# Per-fact origin vocabulary (source_origin_definition, Architecture V2 190).
FACT_ORIGINS = {"upload": "uploaded_document", "manual": "ghus_manual", "map": "newly_found"}
MAX_ROWS = 1000
MAX_TEXT = 4000
REJECT_KEYS = re.compile(r"^_")          # no pipeline-internal key from outside
RECURRENCE = ("annual", "recurring", "one_time")
EVENT_FORMATS = ("in_person", "online", "hybrid")
PARENT_LINKS = ("unit_of", "operated_by")
SECTOR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Light Pull boxes a person may supply. Rankings need structured, published
# evidence and stay with the Light Pull reader; who/where/what boxes are the
# record's own columns. A startup's Stage or TRL (migration 860) comes as its
# published words with them as evidence, and the Light Pull rules check it.
SUPPLIED_LIGHT_BOXES = frozenset({
    "published_stage_or_trl",
    "recent_activity", "funding_signal", "international_connection", "um6p_ocp_connection",
    "topic_unit_and_work", "institution_control", "land_grant_designation",
    "relevant_centers_programs", "parent_and_center_type", "topic_research_focus",
    "active_recent_projects", "main_funders", "sponsoring_agency",
    "formal_national_designation", "topic_program_area", "facility_type_operator",
    "testing_demonstration_scope", "current_project", "clinical_research_focus",
    "parent_academic_link", "hospital_type_scale", "current_initiative",
    "ownership_and_size", "topic_business_segment_product", "mapped_geography_operations",
    "technology_and_problem", "founding_year_location", "funding_stage",
    "pilot_customer_evidence", "platform_type_operator", "sector_focus",
    "platform_offerings", "scale_indicator", "investor_type_headquarters",
    "sector_stage_focus", "geographic_focus", "published_fund_size",
    "topic_investment_thesis", "jurisdiction_parent_agency", "topic_mandate_program",
    "visible_funding_programs", "mission_sector_focus", "relevant_program",
    "programs_grant_themes", "association_type", "sector_geographic_scope", "member_types",
    "current_initiative_working_group", "linked_members", "network_scope_locations",
})
PERSON_FACTS = ("bio", "department", "expertise", "work_location", "relevant_work")


class DataFeedRefused(ValueError):
    """The batch cannot be staged; the message says why, in plain words."""


# ------------------------------------------------------------------ helpers
def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def slug(value: Any) -> str:
    text_ = unicodedata.normalize("NFKD", _clean(value).casefold())
    text_ = "".join(ch for ch in text_ if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", text_).strip("-")


def _url(value: Any) -> str | None:
    raw = _clean(value)
    if not raw:
        return None
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
        raise DataFeedRefused(f"{raw[:80]!r} is not a web address (http:// or https://)")
    return raw


def _day(value: Any, label: str) -> str | None:
    raw = _clean(value)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError as exc:
        raise DataFeedRefused(f"{label} {raw!r} is not a date (YYYY-MM-DD)") from exc


def domain_of(url: str | None) -> str | None:
    """The website: its whole host, never the university's domain (the one duplicate
    rule, 8 Dec 2026: two units of one university are two websites)."""
    from agents.common import same_record

    return same_record.site(url) or None


def natural_key(record_type: str, payload: Mapping[str, Any]) -> str:
    """One identity key per record, the same however often it is sent."""
    if record_type == "actor":
        from agents.common import same_record

        website = payload.get("website")
        if same_record.site(website):
            # A front page speaks for its whole site; a deeper page ("asu.edu/centers/
            # water") is one unit of it, and two units are two records.
            return (f"actor|{same_record.site(website)}" if same_record.is_front_page(website)
                    else f"actor|{same_record.page(website)}")
        return f"actor|{slug(payload.get('name'))}|{_clean(payload.get('state_code')).upper()}"
    if record_type == "event":
        return f"{slug(payload.get('name'))}|{payload.get('start_date') or 'undated'}"
    return f"{slug(payload.get('name'))}|{slug(payload.get('affiliation'))}"


def batch_key(batch: Mapping[str, Any]) -> str:
    """Same file (or same manual records) of the same type -> same key."""
    basis: dict[str, Any] = {
        "record_type": batch.get("record_type"),
        "template_version": batch.get("template_version"),
        "method": batch.get("method"),
    }
    if batch.get("method") == "upload" and batch.get("file_sha256"):
        basis["file_sha256"] = batch["file_sha256"]
    else:
        basis["rows"] = [row.get("payload") for row in batch.get("rows") or []]
    raw = json.dumps(basis, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ checks
def check_header(batch: Mapping[str, Any]) -> None:
    if batch.get("contract") != CONTRACT:
        raise DataFeedRefused(f"unsupported batch contract {batch.get('contract')!r}")
    if batch.get("record_type") not in RECORD_TYPES:
        raise DataFeedRefused("record_type must be actor, event or person")
    if batch.get("method") not in METHODS:
        raise DataFeedRefused("method must be upload, manual or map")
    if not _clean(batch.get("template_version")):
        raise DataFeedRefused("template_version is required")
    if not _clean(batch.get("import_name")) or len(_clean(batch.get("import_name"))) > 120:
        raise DataFeedRefused("an import name of 1-120 characters is required")
    if batch.get("method") == "upload" and not re.fullmatch(
            r"[0-9a-f]{64}", str(batch.get("file_sha256") or "")):
        raise DataFeedRefused("an uploaded batch needs the file's SHA-256")
    rows = batch.get("rows")
    if not isinstance(rows, list) or not rows:
        raise DataFeedRefused("the batch has no records")
    if len(rows) > MAX_ROWS:
        raise DataFeedRefused(f"at most {MAX_ROWS} records per import")
    admission = batch.get("admission") or "review"
    if admission not in ADMISSIONS:
        raise DataFeedRefused("admission must be review, verified or directory")
    if admission == "directory":
        attestation = batch.get("attestation") or {}
        if not (attestation.get("source") is True and attestation.get("authorized") is True):
            raise DataFeedRefused("storing records in the directory needs the uploader's "
                                  "attestation of the source and of their authority")
    if admission == "verified":
        attestation = batch.get("attestation") or {}
        if batch.get("record_type") != "actor":
            raise DataFeedRefused("only organizations can be imported as Verified; events and "
                                  "people go to Review")
        if not _clean(batch.get("uploaded_by")):
            raise DataFeedRefused("importing as Verified needs the uploader's name")
        if not (attestation.get("source") is True and attestation.get("authorized") is True):
            raise DataFeedRefused("importing as Verified needs the uploader's attestation of "
                                  "the source and of their authority")


def check_uploader(batch: Mapping[str, Any]) -> None:
    """A live import names who sends it, and they confirm where it comes from."""
    if not _clean(batch.get("uploaded_by")) or len(_clean(batch.get("uploaded_by"))) > 120:
        raise DataFeedRefused("the uploader's name (1-120 characters) is required")
    if (batch.get("attestation") or {}).get("source") is not True:
        raise DataFeedRefused("the uploader must confirm the records come from a GHUS source")


def _text_fields(payload: Mapping[str, Any]) -> None:
    for key, value in payload.items():
        if REJECT_KEYS.match(str(key)):
            raise DataFeedRefused(f"field {key!r} cannot be supplied")
        if isinstance(value, str) and len(value) > MAX_TEXT:
            raise DataFeedRefused(f"{key} is longer than {MAX_TEXT} characters")


def check_actor(payload: Mapping[str, Any], *, method: str, submitted_at: str) -> list[str]:
    from agents.collection.light_pull import _fact
    from agents.common.actor_classification import CATCH_ALL_TYPE_CODES, load_category_catalog

    problems: list[str] = []
    if not _clean(payload.get("name")):
        problems.append("Name is required.")
    category = _clean(payload.get("actor_category"))
    type_code = _clean(payload.get("category_type"))
    catalog = load_category_catalog()
    if category not in catalog.by_code:
        problems.append(f"Category {category or '(empty)'!r} is not one of the 12 categories.")
    elif type_code and not catalog.validates(category, type_code):
        problems.append(f"Category Type {type_code!r} is not a type of {category!r}.")
    if (type_code in CATCH_ALL_TYPE_CODES or payload.get("category_needs_review")) \
            and not _clean(payload.get("category_note")):
        problems.append("A 'Not Applicable' type or a flagged category needs a one-line note.")
    from agents.collection.light_pull import _sentence_count
    from agents.common.actor_classification import (
        ActorClassificationError,
        classification_from_payload,
    )

    description = _clean(payload.get("description"))
    if not description:
        problems.append("Description is required: it is the evidence of the organization's "
                        "main job.")
    elif not 1 <= _sentence_count(description) <= 3:
        problems.append("Description must be 1-3 sentences.")
    if description and type_code:
        # The same V2 classification rules admission applies (a national lab's
        # designation, a startup's stage and origin...), checked now rather than
        # at Review. Without a type the record waits for one in Review.
        try:
            classification_from_payload(
                {**payload, "classification_evidence": classification_evidence(payload)})
        except ActorClassificationError as exc:
            problems.append(f"Classification: {exc}.")
    try:
        website = _url(payload.get("website"))
        source = _url(payload.get("source_url"))
    except DataFeedRefused as exc:
        problems.append(str(exc))
        website = source = None
    if not (website or source):
        problems.append("A Website or a Source URL is required, so the record can be checked.")
    for code in [payload.get("primary_sector"), *(payload.get("sector_codes") or [])]:
        if _clean(code) and not SECTOR_CODE.match(_clean(code)):
            problems.append(f"{code!r} is not a sector code.")
    # Two copies of one record merged in one file or map: each copy's primary sector
    # (8 Dec 2026). Each must be one of the record's own sectors.
    copies = payload.get("primary_sector_codes")
    if copies is not None and (
            not isinstance(copies, list)
            or any(not SECTOR_CODE.match(_clean(c)) for c in copies)
            or not {_clean(c) for c in copies} <= {_clean(c) for c in payload.get("sector_codes") or []}):
        problems.append("primary_sector_codes must be codes of the record's own sectors.")
    topic = _clean(payload.get("topic_id"))
    if topic and not UUID_RE.match(topic):
        problems.append("topic_id must be a topic's id.")
    parent = payload.get("parent_connection")
    if parent is not None and (
            not isinstance(parent, Mapping) or parent.get("relationship_type") not in PARENT_LINKS
            or not UUID_RE.match(_clean(parent.get("actor_id")))):
        problems.append("A parent link needs an existing parent and 'unit_of' or 'operated_by'.")
    boxes = payload.get("light_pull_values") or {}
    if not isinstance(boxes, Mapping):
        problems.append("light_pull_values must be an object.")
        boxes = {}
    for key, value in boxes.items():
        if key not in SUPPLIED_LIGHT_BOXES:
            problems.append(f"{key!r} cannot be supplied in a spreadsheet.")
            continue
        try:
            _fact(key, _evidence(value, source or website or "", method, submitted_at),
                  base_url=source or website or "https://invalid.example",
                  date_read=datetime.fromisoformat(submitted_at),
                  actor_category=category, category_type=type_code)
        except (ValueError, TypeError) as exc:
            problems.append(f"{key}: {exc}")
    return problems


def check_event(payload: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    if not _clean(payload.get("name")):
        problems.append("Event name is required.")
    try:
        start = _day(payload.get("start_date"), "Start date")
        end = _day(payload.get("end_date"), "End date")
        # 12 Nov 2026: an event whose exact date is not known yet is still
        # recorded (its date is Not Found), never refused.
        if start and end and end < start:
            problems.append("End date is before the start date.")
    except DataFeedRefused as exc:
        problems.append(str(exc))
    try:
        if not (_url(payload.get("website")) or _url(payload.get("source_url"))):
            problems.append("A Website or a Source URL is required.")
        _url(payload.get("registration_url"))
    except DataFeedRefused as exc:
        problems.append(str(exc))
    if payload.get("recurring_pattern") and payload["recurring_pattern"] not in RECURRENCE:
        problems.append("Recurrence must be annual, recurring or one-time.")
    if payload.get("event_format") and payload["event_format"] not in EVENT_FORMATS:
        problems.append("Format must be in person, online or hybrid.")
    for code in payload.get("sector_codes") or []:
        if not SECTOR_CODE.match(_clean(code)):
            problems.append(f"{code!r} is not a sector code.")
    return problems


def check_person(payload: Mapping[str, Any]) -> list[str]:
    from agents.discovery.normalize import is_institution_affiliation

    problems: list[str] = []
    if not _clean(payload.get("name")):
        problems.append("Full name is required.")
    affiliation = _clean(payload.get("affiliation"))
    if not affiliation:
        problems.append("Organization is required: a person is always linked to one.")
    elif not is_institution_affiliation(affiliation):
        problems.append(f"Organization {affiliation!r} does not read as an institution's name "
                        "(e.g. 'University of Arizona', 'Tucuvi Inc.'). A department or a role "
                        "goes in its own column.")
    try:
        urls = [_url(payload.get(k)) for k in ("source_url", "public_profile_url",
                                              "bio_url", "linkedin_url")]
    except DataFeedRefused as exc:
        problems.append(str(exc))
        urls = []
    if not any(urls):
        problems.append("A Source URL, a Public Profile or a LinkedIn address is required.")
    linkedin = _clean(payload.get("linkedin_url"))
    if linkedin and "linkedin.com/" not in linkedin.casefold():
        problems.append("The LinkedIn URL is not a linkedin.com address.")
    for code in payload.get("sector_codes") or []:
        if not SECTOR_CODE.match(_clean(code)):
            problems.append(f"{code!r} is not a sector code.")
    return problems


def classification_evidence(payload: Mapping[str, Any]) -> dict[str, str]:
    """The evidence the V2 classification rules read, from what the person supplied.

    The main job is the record's own description (what it mainly does); a
    national laboratory's designation and a startup's published development
    stage are their own columns; a startup's origin is the type GHUS chose.
    Nothing is inferred.
    """
    from agents.common.actor_classification import STARTUP_ORIGIN_TYPES

    boxes = payload.get("light_pull_values") or {}
    evidence = {"main_job": _clean(payload.get("description"))}
    if _clean(boxes.get("formal_national_designation")):
        evidence["national_designation"] = _clean(boxes["formal_national_designation"])
    if _clean(payload.get("development_stage")):
        evidence["development_stage"] = _clean(payload["development_stage"])
    if payload.get("category_type") in STARTUP_ORIGIN_TYPES:
        evidence["startup_origin"] = str(payload["category_type"])
    return {k: v for k, v in evidence.items() if v}


def _evidence(value: Any, source_url: str, method: str, submitted_at: str) -> dict:
    return {"collection_state": "found", "value": value, "source_url": source_url,
            "date_read": submitted_at, "confidence": "medium",
            "source_origin": FACT_ORIGINS[method]}


# ------------------------------------------------------------------ database
def existing_batch(session, key: str) -> str | None:
    runs = session.execute(text(
        "SELECT run_id::text FROM scrape_run WHERE source_name = :source "
        "AND config->'datafeed'->>'batch_key' = :key ORDER BY started_at"
    ), {"source": SOURCE_NAME, "key": key}).scalars().all()
    return next((run for run in runs if not is_withdrawn(session, run)), None)


# Every record a Data Feed import staged, with the table Review decides it in.
_RUN_ITEMS = """
    SELECT c.candidate_id AS id, 'search_candidate' AS t, COALESCE(c.review_status::text, 'pending') AS status
    FROM search_candidate c WHERE c.run_id = CAST(:run AS uuid)
    UNION ALL
    SELECT q.event_review_id, 'event_review_queue', q.status FROM event_review_queue q
    JOIN staged_record s ON s.staged_record_id = q.staged_record_id WHERE s.run_id = CAST(:run AS uuid)
    UNION ALL
    SELECT q.person_review_id, 'person_review_queue', q.status FROM person_review_queue q
    JOIN staged_record s ON s.staged_record_id = q.staged_record_id WHERE s.run_id = CAST(:run AS uuid)
"""


def is_withdrawn(session, run_id: str) -> bool:
    """Every record of the import was withdrawn (none stored, none still waiting)."""
    return bool(session.execute(text(
        f"WITH items AS ({_RUN_ITEMS}) SELECT count(*) > 0 AND bool_and(EXISTS ("
        "SELECT 1 FROM review_admission_decision d WHERE d.source_row_id = i.id "
        "AND d.source_table = i.t AND d.decision_kind = 'reject' "
        "AND d.rejection_reason_other = :why)) FROM items i"),
        {"run": run_id, "why": WITHDRAWN_REASON}).scalar())


def withdraw_import(session, run_id: str, *, by: str, live: bool = False) -> dict[str, Any]:
    """Take back an import so the same file can be sent again (13 Nov 2026).

    Each record still waiting in Review is rejected through
    agents.review.admission.apply_review_decision (its own transaction) with
    WITHDRAWN_REASON; the decision stays in review_admission_decision. Records
    already stored in the directory are never touched, and an import with any
    is not withdrawn: it stays in Import History.
    """
    from agents.review.admission import apply_review_decision

    who = _clean(by)
    if not who:
        raise DataFeedRefused("a withdrawal names who withdrew the import")
    found = session.execute(text(
        "SELECT config->'datafeed'->>'import_name' FROM scrape_run "
        "WHERE run_id = CAST(:run AS uuid) AND source_name = :source"),
        {"run": run_id, "source": SOURCE_NAME}).first()
    if found is None:
        raise DataFeedRefused("unknown Data Feed import")
    items = session.execute(text(_RUN_ITEMS), {"run": run_id}).mappings().all()
    session.rollback()
    waiting = [i for i in items if i["status"] == "pending"]
    stored = [i for i in items if i["status"] == "approved"]
    out = {"run_id": run_id, "import_name": found[0], "records": len(items),
           "waiting": len(waiting), "stored": len(stored), "live": live, "withdrawn": 0}
    if stored:
        raise DataFeedRefused(f"{len(stored)} record(s) of this import are already in the "
                              "directory; an import with stored records is not withdrawn")
    if not live:
        return out
    for item in waiting:
        apply_review_decision(session, {
            "entity_type": {"search_candidate": "actor", "event_review_queue": "event",
                            "person_review_queue": "person"}[item["t"]],
            "decision_kind": "reject",
            "source_ref": {"table": item["t"], "id": str(item["id"])},
            "reviewer": who, "edited_payload": {},
            "idempotency_key": f"datafeed-withdraw:{run_id}:{item['id']}",
            "rejection_reason": "Other", "rejection_reason_other": WITHDRAWN_REASON,
            "notes": f"Data Feed import '{found[0]}' withdrawn by {who} to be imported again.",
        })
        out["withdrawn"] += 1
    out["is_withdrawn"] = is_withdrawn(session, run_id)
    session.rollback()
    return out


def pending_keys(session, record_type: str, keys: list[str]) -> dict[str, str]:
    """Natural key -> import name, for records an earlier import left waiting in Review."""
    if not keys:
        return {}
    if record_type == "actor":
        sql = ("SELECT c.record_preview->'data_feed'->>'natural_key' AS key, "
               "sr.config->'datafeed'->>'import_name' AS name FROM search_candidate c "
               "JOIN scrape_run sr ON sr.run_id = c.run_id WHERE sr.source_name = :source "
               "AND c.review_status IN ('pending', 'deferred') "
               "AND c.record_preview->'data_feed'->>'natural_key' = ANY(:keys)")
    else:
        queue = "event_review_queue" if record_type == "event" else "person_review_queue"
        sql = (f"SELECT s.natural_key AS key, sr.config->'datafeed'->>'import_name' AS name "
               f"FROM staged_record s JOIN scrape_run sr ON sr.run_id = s.run_id "
               f"JOIN {queue} q ON q.staged_record_id = s.staged_record_id "
               f"WHERE sr.source_name = :source AND q.status IN ('pending', 'deferred') "
               f"AND s.entity_type = :entity AND s.natural_key = ANY(:keys)")
    rows = session.execute(text(sql), {"source": SOURCE_NAME, "keys": keys,
                                       "entity": record_type}).mappings()
    return {str(r["key"]): str(r["name"] or "an earlier import") for r in rows}


def known_ids(session, table: str, ids: list[str]) -> set[str]:
    column = {"actor": "actor_id", "event": "event_id", "person": "person_id",
              "topic": "topic_id"}[table]
    ids = [i for i in ids if UUID_RE.match(i)]
    if not ids:
        return set()
    # Migration 820 removed the topic table; its ids are the sectors' now (29 Nov
    # 2026: every Verify with a topic failed on "relation topic does not exist").
    source = f"{topic_rows(session)} t" if table == "topic" else table
    return {str(v) for v in session.execute(text(
        f"SELECT {column}::text FROM {source} WHERE {column}::text = ANY(:ids)"), {"ids": ids}
    ).scalars()}


# ------------------------------------------------------------------ the batch
def check_batch(session, batch: Mapping[str, Any]) -> dict[str, Any]:
    """Every row against the backend's own rules, plus what the database holds. No writes."""
    check_header(batch)
    record_type, method = batch["record_type"], batch["method"]
    submitted_at = str(batch.get("submitted_at") or datetime.now(UTC).isoformat())
    datetime.fromisoformat(submitted_at)
    key = batch_key(batch)
    rows_out: list[dict[str, Any]] = []
    keys: list[str] = []
    for row in batch["rows"]:
        payload = dict(row.get("payload") or {})
        problems: list[str] = []
        try:
            _text_fields(payload)
            if record_type == "actor":
                problems += check_actor(payload, method=method, submitted_at=submitted_at)
            elif record_type == "event":
                problems += check_event(payload)
            else:
                problems += check_person(payload)
        except DataFeedRefused as exc:
            problems.append(str(exc))
        nkey = natural_key(record_type, payload) if not problems else None
        if nkey:
            keys.append(nkey)
        rows_out.append({"row_number": row.get("row_number"), "natural_key": nkey,
                         "errors": problems, "warnings": [], "outcome": None})
    # Two rows of one batch that are one record, by the one duplicate rule (8 Dec
    # 2026). The platform merges them before sending; anything else is refused here.
    from agents.common import same_record

    live = [(out, dict(row.get("payload") or {})) for row, out in zip(batch["rows"], rows_out)
            if out["natural_key"]]
    copies: set[int] = set()
    for left, right, verdict in same_record.pairs(record_type, [p for _, p in live]):
        if verdict.outcome == same_record.SAME and right not in copies and left not in copies:
            copies.add(right)
            live[right][0]["errors"].append(f"Same record as row {live[left][0]['row_number']}.")
    waiting = pending_keys(session, record_type, keys)
    match_table = record_type
    match_ids = [str((row.get("match") or {}).get("entity_id") or "") for row in batch["rows"]]
    parent_ids = [str(((row.get("payload") or {}).get("parent_connection") or {}).get("actor_id")
                      or "") for row in batch["rows"]]
    topic_ids = [str((row.get("payload") or {}).get("topic_id") or "") for row in batch["rows"]]
    known_match = known_ids(session, match_table, match_ids)
    known_parent = known_ids(session, "actor", parent_ids)
    known_topic = known_ids(session, "topic", topic_ids)
    for row, out, match_id, parent_id, topic_id in zip(batch["rows"], rows_out, match_ids,
                                                       parent_ids, topic_ids):
        if parent_id and parent_id not in known_parent:
            out["errors"].append("The parent organisation is not on the map.")
        if topic_id and topic_id not in known_topic:
            out["errors"].append("The topic is not one of the database's topics.")
        if match_id and match_id not in known_match:
            out["warnings"].append("The suggested existing record no longer exists; Review "
                                   "will check identity again.")
        if out["errors"]:
            out["outcome"] = "failed_validation"
        elif out["natural_key"] in waiting:
            out["outcome"] = "already_awaiting_review"
            out["warnings"].append(f"Already waiting in Review from “{waiting[out['natural_key']]}”;"
                                   " it is not staged again.")
        else:
            out["outcome"] = "would_stage"
    existing = existing_batch(session, key)
    return {"batch_key": key, "already_imported_run_id": existing, "rows": rows_out,
            "known_match_ids": sorted(known_match)}


def stage_batch(session, batch: Mapping[str, Any]) -> dict[str, Any]:
    """Check, then stage every record in one transaction. Caller commits."""
    checked = check_batch(session, batch)
    if checked["already_imported_run_id"]:
        return {**checked, "status": "already_imported",
                "run_id": checked["already_imported_run_id"]}
    failed = [r for r in checked["rows"] if r["errors"]]
    if failed:
        raise DataFeedRefused(f"{len(failed)} record(s) failed the checks; nothing was staged")
    record_type, method = batch["record_type"], batch["method"]
    submitted_at = str(batch.get("submitted_at") or datetime.now(UTC).isoformat())
    run_id = str(uuid.uuid4())
    origin = METHODS[method]
    check_uploader(batch)
    provenance = {
        "batch_key": checked["batch_key"], "contract": CONTRACT,
        "admission": batch.get("admission") or "review",
        "attestation": {k: (batch.get("attestation") or {}).get(k)
                        for k in ("source", "authorized", "text")},
        "template_version": batch["template_version"], "record_type": record_type,
        "method": method, "import_name": _clean(batch["import_name"]),
        "file_name": _clean(batch.get("file_name")) or None,
        "file_sha256": batch.get("file_sha256"),
        # Only a signed-in identity is recorded; there is none yet, so NULL.
        "uploaded_by": _clean(batch.get("uploaded_by")) or None,
        "submitted_at": submitted_at,
    }
    session.execute(text(
        "INSERT INTO scrape_run (run_id, source_name, entity_type, mode, status, started_at, "
        "finished_at, stats, config, cost_usd, status_reason) VALUES (CAST(:run_id AS uuid), "
        ":source, :entity, 'live', 'running', now(), NULL, '{}'::jsonb, CAST(:config AS jsonb), "
        "0, NULL)"
    ), {"run_id": run_id, "source": SOURCE_NAME, "entity": record_type,
        "config": json.dumps({"datafeed": provenance}, sort_keys=True)})
    known_match = set(checked["known_match_ids"])
    staged = waiting = 0
    for row, out in zip(batch["rows"], checked["rows"]):
        if out["outcome"] == "already_awaiting_review":
            waiting += 1
            continue
        payload = {k: v for k, v in dict(row.get("payload") or {}).items()
                   if not REJECT_KEYS.match(str(k))}
        match = dict(row.get("match") or {})
        if str(match.get("entity_id") or "") not in known_match:
            match = {"kind": "new"}
        block = {**provenance, "row_number": row.get("row_number"),
                 "natural_key": out["natural_key"], "match": match,
                 "original_values": row.get("original") or {},
                 "warnings": list(row.get("warnings") or []) + out["warnings"]}
        payload["_record_origin"] = origin
        payload["data_feed"] = block
        if record_type == "actor":
            out["source_table"], out["source_id"] = "search_candidate", _stage_actor(
                session, run_id, payload, method=method, submitted_at=submitted_at)
        elif record_type == "event":
            out["source_table"], out["source_id"] = "event_review_queue", _stage_event(
                session, run_id, payload, out["natural_key"], match, submitted_at)
        else:
            out["source_table"], out["source_id"] = "person_review_queue", _stage_person(
                session, run_id, payload, out["natural_key"], match, method, submitted_at)
        out["outcome"] = "staged"
        staged += 1
    stats = {"datafeed": {**provenance, "rows_sent": len(batch["rows"]), "staged": staged,
                          "already_awaiting_review": waiting,
                          "rows_total": batch.get("rows_total"),
                          "rows_invalid": batch.get("rows_invalid")}}
    session.execute(text(
        "UPDATE scrape_run SET status = 'succeeded', finished_at = now(), "
        "stats = CAST(:stats AS jsonb) WHERE run_id = CAST(:run_id AS uuid)"
    ), {"run_id": run_id, "stats": json.dumps(stats, sort_keys=True, default=str)})
    return {**checked, "status": "staged", "run_id": run_id, "staged": staged,
            "already_awaiting_review": waiting}


def _stage_actor(session, run_id: str, payload: dict, *, method: str, submitted_at: str) -> str:
    website = _url(payload.get("website"))
    source = _url(payload.get("source_url")) or website
    payload["classification_evidence"] = classification_evidence(payload)
    boxes = payload.pop("light_pull_values", None) or {}
    payload["light_pull_evidence"] = {
        key: _evidence(value, source, method, submitted_at) for key, value in boxes.items()}
    candidate_id = str(uuid.uuid4())
    session.execute(text(
        "INSERT INTO search_candidate (candidate_id, run_id, entity_type, query, provider, url, "
        "title, snippet, domain, triage_verdict, triage_reason, page_fetched, record_preview, "
        "score_band, qualification_paths, review_status) VALUES (CAST(:candidate_id AS uuid), "
        "CAST(:run_id AS uuid), 'actor', :query, :provider, :url, :title, :snippet, :domain, "
        ":verdict, :reason, false, CAST(:preview AS jsonb), 'review', '[]'::jsonb, 'pending')"
    ), {"candidate_id": candidate_id, "run_id": run_id,
        "query": f"Data Feed: {payload['data_feed']['import_name']}"[:500],
        "provider": SOURCE_NAME, "url": source, "title": _clean(payload.get("name")),
        "snippet": _clean(payload.get("description"))[:500] or None,
        "domain": domain_of(website or source) or "", "verdict": SOURCE_NAME,
        "reason": "Supplied by GHUS through the Data Feed; waits for a GHUS decision.",
        "preview": json.dumps(payload, sort_keys=True, default=str)})
    return candidate_id


def _staged_row(session, run_id: str, entity: str, nkey: str, source_url: str,
                payload: dict, submitted_at: str) -> str:
    staged_id = str(uuid.uuid4())
    session.execute(text(
        "INSERT INTO staged_record (staged_record_id, run_id, entity_type, natural_key, "
        "source_url, prompt_version, extracted_at, payload, normalized_payload, sector_codes, "
        "sector_match, route, status) VALUES (CAST(:id AS uuid), CAST(:run_id AS uuid), "
        ":entity, :nkey, :source_url, :version, :at, CAST(:original AS jsonb), "
        "CAST(:payload AS jsonb), :sectors, 'in_sector', '{}'::jsonb, 'staged')"
    ), {"id": staged_id, "run_id": run_id, "entity": entity, "nkey": nkey,
        "source_url": source_url, "version": f"datafeed:{payload['data_feed']['template_version']}",
        "at": submitted_at,
        "original": json.dumps(payload["data_feed"]["original_values"], sort_keys=True,
                               default=str),
        "payload": json.dumps(payload, sort_keys=True, default=str),
        "sectors": [str(c) for c in payload.get("sector_codes") or []]})
    return staged_id


def _stage_event(session, run_id: str, payload: dict, nkey: str, match: dict,
                 submitted_at: str) -> str:
    source = _url(payload.get("source_url")) or _url(payload.get("website"))
    payload.setdefault("title", payload.get("name"))
    payload["next_date"] = payload.get("start_date")
    staged_id = _staged_row(session, run_id, "event", nkey, source, payload, submitted_at)
    queue_id = str(uuid.uuid4())
    candidate = match.get("entity_id") if match.get("kind") in ("existing", "possible") else None
    session.execute(text(
        "INSERT INTO event_review_queue (event_review_id, staged_record_id, candidate_event_id, "
        "similarity_score, staged_title, candidate_title, shared_start_date, status, "
        "review_kind, notes) VALUES (CAST(:id AS uuid), CAST(:staged AS uuid), "
        "CAST(:candidate AS uuid), :score, :title, :candidate_title, CAST(:start AS date), "
        "'pending', :kind, :notes)"
    ), {"id": queue_id, "staged": staged_id, "candidate": candidate,
        "score": match.get("score") if candidate else None, "title": _clean(payload["name"]),
        "candidate_title": match.get("name") if candidate else None,
        "start": payload.get("start_date"),
        "kind": "fuzzy_match" if candidate else "rubric_band",
        "notes": f"Data Feed import: {payload['data_feed']['import_name']}"})
    return queue_id


def _stage_person(session, run_id: str, payload: dict, nkey: str, match: dict, method: str,
                  submitted_at: str) -> str:
    from agents.common.provenance import insert_source

    source = (_url(payload.get("source_url")) or _url(payload.get("bio_url"))
              or _url(payload.get("linkedin_url")))
    payload["public_profile_url"] = (_url(payload.get("linkedin_url"))
                                     or _url(payload.get("bio_url")))
    facts = {k: payload[k] for k in PERSON_FACTS if payload.get(k) not in (None, "", [])}
    payload["facts"] = {**facts, "evidence": {
        k: {"source_url": source, "date_read": submitted_at,
            "source_origin": FACT_ORIGINS[method], "quote": None} for k in facts}}
    staged_id = _staged_row(session, run_id, "person", nkey, source, payload, submitted_at)
    block = payload["data_feed"]
    source_id = insert_source(
        session, source_url=source, fetched_at=submitted_at, source_type=(
            "spreadsheet" if method == "upload" else "ghus_manual_entry"),
        trust_tier="candidate",
        description=(f"GHUS Data Feed {'upload' if method == 'upload' else 'manual entry'}: "
                     f"{block['import_name']}"
                     + (f" ({block['file_name']}, row {block['row_number']})"
                        if block.get("file_name") else "")))
    queue_id = str(uuid.uuid4())
    candidate = match.get("entity_id") if match.get("kind") in ("existing", "possible") else None
    session.execute(text(
        "INSERT INTO person_review_queue (person_review_id, staged_record_id, source_id, "
        "candidate_person_id, score, staged_name, affiliation, role, public_profile_url, "
        "research_area, candidate_name, source_url, status, notes, review_kind, "
        "identity_outcome, affiliation_raw) VALUES (CAST(:id AS uuid), CAST(:staged AS uuid), "
        "CAST(:source_id AS uuid), CAST(:candidate AS uuid), :score, :name, :affiliation, "
        ":role, :profile, :research, :candidate_name, :source_url, 'pending', :notes, "
        "'identity', :outcome, :affiliation)"
    ), {"id": queue_id, "staged": staged_id, "source_id": source_id, "candidate": candidate,
        "score": match.get("score") if candidate else None, "name": _clean(payload["name"]),
        "affiliation": _clean(payload.get("affiliation")) or None,
        "role": _clean(payload.get("role"))[:255] or None,
        "profile": payload.get("public_profile_url"),
        "research": _clean(payload.get("research_area")) or None,
        "candidate_name": match.get("name") if candidate else None, "source_url": source,
        "notes": f"Data Feed import: {block['import_name']}",
        "outcome": "possible_duplicate" if candidate else None})
    return queue_id


# ------------------------------------------------------------------ command
def import_reason(batch: Mapping[str, Any], row_number: Any) -> str:
    if batch.get("method") == "map":
        return (f"Verified by {_clean(batch.get('uploaded_by'))} from an Explore and Map result "
                f"(map '{_clean(batch.get('import_name'))}', record {row_number}). The verifier "
                "attested that they are authorized GHUS staff and checked the record's sources.")
    where = (f"file {_clean(batch.get('file_name'))}, row {row_number}, SHA-256 "
             f"{str(batch.get('file_sha256') or '')[:12]}" if batch.get("file_name")
             else f"manual entry, record {row_number}")
    return (f"Imported as Verified by {_clean(batch.get('uploaded_by'))} through the GHUS Data "
            f"Feed (import '{_clean(batch.get('import_name'))}', {where}). The uploader attested "
            "that they are authorized GHUS staff and that the record comes from a GHUS source.")


def admit_verified(session, batch: Mapping[str, Any], result: Mapping[str, Any]) -> list[dict]:
    """Admit each eligible new actor of a staged batch as Verified, one at a time.

    Each goes through agents.review.admission.apply_review_decision (its own
    transaction, idempotent on the batch and row), so a refusal leaves that
    record waiting in Review and the others stand.
    """
    from agents.review.admission import apply_review_decision

    uploader = _clean(batch.get("uploaded_by"))
    by_row = {row.get("row_number"): row for row in batch["rows"]}
    outcomes = []
    for row in result.get("rows") or []:
        if row.get("outcome") != "staged" or row.get("source_table") != "search_candidate":
            continue
        sent = by_row.get(row.get("row_number")) or {}
        payload = sent.get("payload") or {}
        kind = (sent.get("match") or {}).get("kind") or "new"
        item = {"row_number": row.get("row_number"), "source_id": row.get("source_id")}
        if kind != "new":
            outcomes.append({**item, "outcome": "awaiting_review",
                             "reason": "It may already be on the map; a reviewer decides."})
            continue
        if not _clean(payload.get("category_type")):
            outcomes.append({**item, "outcome": "awaiting_review",
                             "reason": "No Category Type; a reviewer chooses one in Review."})
            continue
        try:
            done = apply_review_decision(session, {
                "entity_type": "actor", "decision_kind": "new",
                "source_ref": {"table": "search_candidate", "id": row["source_id"]},
                "reviewer": uploader, "edited_payload": {},
                "idempotency_key": f"datafeed-import:{result['batch_key']}:{row.get('row_number')}",
                "notes": "Data Feed import admitted as Verified on the uploader's attestation.",
                "ghus_notes": _clean(payload.get("ghus_notes")) or None,
            }, import_verification={"by": uploader,
                                    "reason": import_reason(batch, row.get("row_number"))})
            outcomes.append({**item, "outcome": "approved_verified",
                             "entity_id": done.get("canonical_entity_id"),
                             "promotion_action": done.get("promotion_action")})
        except Exception as exc:  # noqa: BLE001 - one record must not stop the others
            session.rollback()
            outcomes.append({**item, "outcome": "awaiting_review",
                             "reason": f"Admission refused: {exc}"[:300]})
    return outcomes


_PREVIEW = object()


def directory_decision(batch: Mapping[str, Any], batch_key: str, row: Mapping[str, Any],
                       sent: Mapping[str, Any], same_as: Any = _PREVIEW) -> tuple[dict, dict | None]:
    """The admission decision storing one staged record in the directory.

    A record the final check calls the same as one already in the directory
    (``same_as``, its id) updates it (same_existing); any other one (``same_as``
    None) is created. A new organization is verified as a labelled GHUS import.
    Left out, ``same_as`` is the preview's match.
    """
    entity = batch["record_type"]
    uploader = _clean(batch.get("uploaded_by"))
    match = sent.get("match") or {}
    if same_as is _PREVIEW:
        same_as = (str(match.get("entity_id") or "").strip() or None
                   if match.get("kind") == "existing" else None)
    same = bool(same_as)
    decision = {
        "entity_type": entity, "decision_kind": "same_existing" if same else "new",
        "source_ref": {"table": row["source_table"], "id": row["source_id"]},
        "reviewer": uploader, "edited_payload": {},
        "idempotency_key": f"datafeed-directory:{batch_key}:{row.get('row_number')}",
        "notes": "Data Feed import stored in the directory (GHUS decision, 3 Nov 2026).",
        # The spreadsheet's GHUS Notes column (12 Nov 2026) goes on the record.
        "ghus_notes": _clean((sent.get("payload") or {}).get("ghus_notes")) or None,
    }
    if same:
        decision["target_id"] = str(same_as)
    verification = ({"by": uploader, "reason": import_reason(batch, row.get("row_number"))}
                    if entity == "actor" and not same else None)
    return decision, verification


HELD_FOR_A_PERSON = ("It may already be in the directory, so it was not added twice; it "
                     "waits for a person to confirm which record it is.")


def admit_directory(session, batch: Mapping[str, Any], result: Mapping[str, Any]) -> list[dict]:
    """Store every staged record of a "directory" import, one at a time.

    Each goes through agents.review.admission.apply_review_decision (its own
    transaction, idempotent on the batch and row): a record the writer refuses is
    reported with the reason and the others stand.
    """
    from agents.review.admission import apply_review_decision, directory_route

    by_row = {row.get("row_number"): row for row in batch["rows"]}
    outcomes = []
    for row in result.get("rows") or []:
        if row.get("outcome") != "staged":
            continue
        sent = by_row.get(row.get("row_number")) or {}
        item = {"row_number": row.get("row_number"), "source_id": row.get("source_id")}
        try:
            # The one duplicate rule decides here, not the preview (8 Dec 2026): the
            # same record updates it, maybe-the-same waits for a person.
            verdict, target = directory_route(session, batch["record_type"],
                                              row["source_table"], row["source_id"])
            session.rollback()  # the check only read; the writer opens its own transaction
            if verdict == "possible":
                outcomes.append({**item, "outcome": "possible_duplicate",
                                 "reason": HELD_FOR_A_PERSON})
                continue
            decision, verification = directory_decision(
                batch, result["batch_key"], row, sent, same_as=target if verdict == "same" else None)
            done = apply_review_decision(session, decision, import_verification=verification)
            if done.get("promotion_action") == "queued_for_review":
                # The writer held it for a person: nothing was stored or updated. Its id is
                # the record it may match, not this one (30 Nov 2026: the Everglades REC,
                # held as a possible duplicate of University of Florida, was reported as
                # matched and its map card said "In the directory").
                outcomes.append({**item, "outcome": "possible_duplicate",
                                 "reason": HELD_FOR_A_PERSON})
                continue
            outcomes.append({**item, "outcome": "matched_existing"
                             if decision["decision_kind"] == "same_existing" else "stored",
                             "entity_id": done.get("canonical_entity_id"),
                             "promotion_action": done.get("promotion_action"),
                             # Its organization is not in the directory yet: the team looks it up.
                             "organization_missing": done.get("organization_missing")})
        except Exception as exc:  # noqa: BLE001 - one record must not stop the others
            session.rollback()
            if "existing or ambiguous match" in str(exc):
                # Never merged by guess: a person decides which record it is (the one case
                # that still waits, so the directory gets no second copy).
                outcomes.append({**item, "outcome": "possible_duplicate",
                                 "reason": HELD_FOR_A_PERSON})
            else:
                outcomes.append({**item, "outcome": "not_stored",
                                 "reason": f"The directory writer refused it: {exc}"[:300]})
    return outcomes


QUEUES = {"event": ("event_review_queue", "event_review_id"),
          "person": ("person_review_queue", "person_review_id")}


def staged_run(session, run_id: str) -> tuple[dict, dict]:
    """A staged import, read back as (batch, result) to complete and store it later.

    Organizations wait as search candidates; events and people as staged records
    behind their review queue. Each batch row carries its working payload.
    """
    meta = session.execute(text(
        "SELECT config->'datafeed' FROM scrape_run WHERE run_id = CAST(:id AS uuid) "
        "AND source_name = :source"), {"id": run_id, "source": SOURCE_NAME}).scalar_one_or_none()
    if not meta:
        raise DataFeedRefused("unknown Data Feed import")
    meta = json.loads(meta) if isinstance(meta, str) else dict(meta)
    record_type = meta.get("record_type") or "actor"
    if record_type == "actor":
        rows = session.execute(text(
            "SELECT candidate_id::text, record_preview->'data_feed', NULL::text, NULL::jsonb "
            "FROM search_candidate WHERE run_id = CAST(:id AS uuid) AND entity_type = 'actor' "
            "AND COALESCE(review_status, 'pending') = 'pending' ORDER BY candidate_id"),
            {"id": run_id}).all()
        table = "search_candidate"
    else:
        table, key = QUEUES[record_type]
        rows = session.execute(text(
            f"SELECT q.{key}::text, s.normalized_payload->'data_feed', s.staged_record_id::text, "
            f"s.normalized_payload FROM staged_record s JOIN {table} q "
            "ON q.staged_record_id = s.staged_record_id WHERE s.run_id = CAST(:id AS uuid) "
            "AND q.status = 'pending' ORDER BY s.created_at, q." + key),
            {"id": run_id}).all()
    sent, staged = [], []
    for source_id, block, staged_record_id, payload in rows:
        block = json.loads(block) if isinstance(block, str) else dict(block or {})
        payload = json.loads(payload) if isinstance(payload, str) else dict(payload or {})
        sent.append({"row_number": block.get("row_number"), "match": block.get("match") or {},
                     "payload": payload})
        staged.append({"row_number": block.get("row_number"), "outcome": "staged",
                       "source_table": table, "source_id": source_id,
                       "staged_record_id": staged_record_id})
    batch = {"record_type": record_type, "method": meta.get("method"),
             "import_name": meta.get("import_name"), "file_name": meta.get("file_name"),
             "file_sha256": meta.get("file_sha256"), "uploaded_by": meta.get("uploaded_by"),
             "rows": sent}
    return batch, {"batch_key": meta.get("batch_key") or run_id, "rows": staged}


# What an import's Complete and Update may spend, per record (GHUS, 2 Dec 2026: "very
# good and reliable data"; an organization is read like an update - own site,
# registers, searches - so it costs more than an event or a person).
# Set by GHUS on 3 Dec 2026: $1 per organization (below the update agent's $1.50,
# which was more than an import needs) and $0.60 per event or person (room for eight
# pages and two searches). Each record gets at most its own share.
COMPLETION_USD = {"actor": 1.00, "event": 0.60, "person": 0.60}
COMPLETION_MAX_USD = 20.0  # GHUS, 3 Dec 2026


def completion_cap(record_type: str, count: int) -> float:
    """The ceiling for one import's Complete and Update: at least $0.50, at most $20."""
    return round(min(COMPLETION_MAX_USD,
                     max(0.5, count * COMPLETION_USD.get(record_type, 0.60))), 2)


def _record_reader(config: dict, max_usd: float):
    """The event / person reader with its client, pages and search, capped."""
    # 7 Dec 2026: plan, fetch, read in field groups, check against the definitions.
    from agents.collection.complete_update import PlannedRecordReader
    from agents.collection.light_pull_candidates import _fallback, _reader

    pages_reader, meter, _model = _reader(config, max_usd)
    fallback = _fallback(config, meter)
    return PlannedRecordReader(pages_reader.client, pages_reader.fetch,
                               search=fallback.search), meter


def _existing_values(session, record_type: str, entity_id: str | None) -> dict:
    """The matched directory record's current values, under the Data Feed's names."""
    if not entity_id:
        return {}
    table, key = ("event", "event_id") if record_type == "event" else ("person", "person_id")
    row = session.execute(text(f"SELECT to_jsonb(t) FROM {table} t WHERE t.{key} = CAST(:id AS uuid)"),
                          {"id": entity_id}).scalar_one_or_none()
    row = json.loads(row) if isinstance(row, str) else dict(row or {})
    aliases = {"event": {"title": "name", "next_date": "start_date", "format": "event_format",
                         "organizer_name": "organizer", "url": "website"},
               "person": {"title": "role", "current_title": "role", "organization": "affiliation",
                          "public_profile_url": "bio_url", "biography": "bio"}}[record_type]
    out = dict(row)
    for old, new in aliases.items():
        if old in row and new not in out:
            out[new] = row[old]
    return out


def _complete_staged(session, batch: dict, result: dict, *, max_usd: float, config: dict) -> list[dict]:
    """Complete and Update each staged event or person before it is stored."""
    from agents.collection.complete_update import complete_record

    reader, meter = _record_reader(config, max_usd)
    reports = []
    for sent, row in zip(batch["rows"], result["rows"]):
        payload = dict(sent.get("payload") or {})
        match = sent.get("match") or {}
        entity_id = match.get("entity_id") if match.get("kind") == "existing" else None
        if float(getattr(meter, "spent_usd", 0.0) or 0.0) >= max_usd - 0.01:
            reports.append({"row_number": row["row_number"], "status": "not_reached",
                            "reason": f"The ${max_usd:.2f} ceiling was reached."})
            continue
        try:
            completed, done = complete_record(
                batch["record_type"], payload, reader,
                existing=_existing_values(session, batch["record_type"], entity_id),
                typed_by_ghus=batch.get("method") == "manual")
        except Exception as exc:  # noqa: BLE001 - one record must not stop the others
            session.rollback()
            reports.append({"row_number": row["row_number"], "status": "failed",
                            "reason": f"{type(exc).__name__}: {exc}"[:300]})
            continue
        completed.setdefault("data_feed", payload.get("data_feed") or {})
        completed["data_feed"] = {**completed["data_feed"], "completion": done}
        with session.begin_nested():
            session.execute(text(
                "UPDATE staged_record SET normalized_payload = CAST(:payload AS jsonb) "
                "WHERE staged_record_id = CAST(:id AS uuid)"),
                {"payload": json.dumps(completed, sort_keys=True, default=str),
                 "id": row["staged_record_id"]})
        session.commit()
        sent["payload"] = completed
        reports.append({"row_number": row["row_number"], "status": "completed",
                        "counts": done["counts"], "cost_usd": done["cost_usd"],
                        # What it proposed but did not write: raised in Review once the
                        # record is stored (``_raise_completion_reviews``).
                        "for_review": [f for f in done.get("fields") or []
                                       if f.get("action") in ("conflict", "protected")],
                        "identity": done.get("identity") or {}})
    return reports


def _raise_completion_reviews(session, record_type: str, completion: list[dict],
                              admissions: list[dict], run_id: str) -> None:
    """Each stored event or person: what Complete and Update could not settle goes to
    Review (GHUS, 7 Dec 2026) - before, it stayed in the import's report, where no one
    decided it. A record not stored (held for a person, refused) has nothing to attach
    to: its report keeps them, as before. One record's failure never stops the others."""
    from agents.enrichment.decisions import raise_record_field_reviews

    stored = {a.get("row_number"): a.get("entity_id") for a in admissions
              if a.get("outcome") in ("stored", "matched_existing") and a.get("entity_id")}
    for report in completion:
        changes = report.pop("for_review", None) or []
        entity_id = stored.get(report.get("row_number"))
        if not changes:
            continue
        if not entity_id:
            report["review"] = "not raised: the record was not stored"
            continue
        try:
            with session.begin_nested():
                raised = raise_record_field_reviews(
                    session, entity_type=record_type, entity_id=entity_id, changes=changes,
                    run_id=run_id, identity=report.get("identity"), live=True)
            session.commit()
            report["review_items"] = sum(r["action"] == "raised" for r in raised)
        except Exception as exc:  # noqa: BLE001 - the record stays stored
            session.rollback()
            report["review"] = f"not raised: {type(exc).__name__}: {exc}"[:300]


def _update_organizations(session, admissions: list[dict], *, max_usd: float,
                          config: dict) -> list[dict]:
    """Complete and Update each stored organization: every box read with the approved
    definitions. Empty boxes are filled and new entries added; a recorded value is kept,
    and a different value is proposed in Review beside it (``actor_updates`` with
    replace_policy="preserve": Complete and Update V3, GHUS 8 Dec 2026, replacing the
    2 Dec rule that replaced old or outside values)."""
    from agents.collection import actor_updates
    from agents.collection.light_pull_candidates import _reader
    from agents.collection.update_reader import DefinitionsUpdateReader

    limits = actor_updates.settings(config)
    spent, reports = 0.0, []
    for item in admissions:
        actor_id = item.get("entity_id")
        if item.get("outcome") not in ("stored", "matched_existing") or not actor_id:
            continue
        left = round(max_usd - spent, 4)
        if left < 0.01:
            reports.append({"row_number": item.get("row_number"), "status": "not_reached",
                            "reason": f"The ${max_usd:.2f} ceiling was reached."})
            continue
        # Each organization gets at most its own share, so one cannot use up the others'.
        cap = min(COMPLETION_USD["actor"], float(limits["max_usd_per_actor"]), left)
        try:
            check = actor_updates.check_update(
                session, actor_id=actor_id, scope="general", max_usd=cap, config=config,
                reader_factory=lambda c: _reader(config, c, reader_class=DefinitionsUpdateReader),
                replace_policy="preserve", improve_description=True)
        except Exception as exc:  # noqa: BLE001 - one organization must not stop the others
            session.rollback()
            check = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        spent += float(check.get("cost_usd") or 0)
        if not check.get("ok") or not check.get("check_id"):
            reports.append({"row_number": item.get("row_number"), "actor_id": actor_id,
                            "status": "not_updated",
                            "reason": check.get("error") or check.get("note")})
            continue
        try:
            applied = actor_updates.apply_check(session, check["check_id"], config=config)
            session.commit()
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            applied = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        record_check = check.get("record_check") or {}
        identity = record_check.get("identity") or {}
        held = identity.get("writable") is False
        row = {"row_number": item.get("row_number"), "actor_id": actor_id,
               "status": ("held" if held and applied.get("ok")
                          else "updated" if applied.get("ok") else "not_updated"),
               "counts": applied.get("counts") or {},
               "reason": applied.get("error") or (identity.get("held_because") if held else None),
               "cost_usd": round(float(check.get("cost_usd") or 0), 4)}
        # 8 Dec 2026: what the check found about the record itself.
        if record_check:
            row["identity"] = identity.get("status")
            row["website"] = (record_check.get("website") or {}).get("status")
            # V3: what it is, apart from whether COMPASS keeps it; and the category's fit.
            if identity.get("entity_kind"):
                row["entity_kind"] = identity.get("entity_kind")
                row["compass_eligibility"] = identity.get("compass_eligibility")
            category = record_check.get("category") or {}
            if category.get("status"):
                row["category_status"] = category["status"]
                if category["status"] == "uncertain" and category.get("reason"):
                    row["category_reason"] = category["reason"]
        proposal = check.get("category_proposal")
        if proposal:
            row["category_proposal"] = {"category": proposal.get("category"),
                                        "category_type": proposal.get("category_type"),
                                        "reason": proposal.get("reason")}
        reports.append(row)
    return reports


def _keep_completion(session, run_id: str, summary: dict) -> None:
    """The import keeps what Complete and Update did (Import History reads it)."""
    session.execute(text(
        "UPDATE scrape_run SET stats = jsonb_set(COALESCE(stats, '{}'::jsonb), '{completion}', "
        "CAST(:summary AS jsonb), true), cost_usd = COALESCE(cost_usd, 0) + :cost "
        "WHERE run_id = CAST(:id AS uuid)"),
        {"summary": json.dumps(summary, default=str), "cost": float(summary.get("cost_usd") or 0),
         "id": run_id})
    session.commit()


def complete_and_update(run_id: str, *, max_usd: float, allow_shared: bool) -> dict[str, Any]:
    """Complete and Update an import, then store it (GHUS, 2 Dec 2026).

    Events and people are completed from their pages before they are stored.
    Organizations are stored first, then each is read like an update - every box,
    with the approved field definitions - and old or outside values are replaced,
    new entries added, GHUS's own values proposed. A read that fails or runs out of
    budget never stops the import: the records are stored with what they have.
    """
    from agents.collection.discovery_requests import open_session
    from agents.discovery.search.run import load_open_web_config

    config = load_open_web_config(ROOT)
    with open_session() as session:
        batch, result = staged_run(session, run_id)
        session.rollback()
        record_type = batch["record_type"]
        completion: list[dict] = []
        if record_type in QUEUES:
            completion = _complete_staged(session, batch, result, max_usd=max_usd, config=config)
        outcomes = admit_directory(session, batch, result)
        if record_type in QUEUES:
            _raise_completion_reviews(session, record_type, completion, outcomes, run_id)
        if record_type == "actor":
            completion = _update_organizations(session, outcomes, max_usd=max_usd, config=config)
        summary = {"record_type": record_type, "max_usd": max_usd, "rows": completion,
                   "cost_usd": round(sum(float(r.get("cost_usd") or 0) for r in completion), 4)}
        _keep_completion(session, run_id, summary)
    return {"run_id": run_id, "completion": summary, "admissions": outcomes}


def enrich_then_admit(run_id: str, *, max_usd: float, allow_shared: bool) -> dict[str, Any]:
    """The 5 Nov name of ``complete_and_update`` (kept for imports started before)."""
    return complete_and_update(run_id, max_usd=max_usd, allow_shared=allow_shared)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--batch", help="the batch JSON file")
    parser.add_argument("--live", action="store_true", help="stage; absent means check only")
    parser.add_argument("--complete-and-update", "--enrich-then-admit", dest="enrich_then_admit",
                        metavar="RUN_ID",
                        help="Complete and Update a staged import (any record type), then store it")
    parser.add_argument("--withdraw", metavar="RUN_ID",
                        help="take back an import so the same file can be sent again "
                             "(with --by; a check unless --live)")
    parser.add_argument("--by", help="who withdraws the import")
    parser.add_argument("--max-usd", type=float, default=1.0)
    parser.add_argument("--allow-shared-database", action="store_true")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    if (args.live or args.enrich_then_admit) and \
            os.environ.get("DATAFEED_WRITES_ENABLED", "").lower() != "true":
        print(json.dumps({"status": "refused",
                          "error": "Data Feed writes are not enabled for this database."}))
        return 2
    from agents.collection.discovery_requests import open_session

    if args.withdraw:
        try:
            with open_session() as session:
                print(json.dumps(withdraw_import(session, args.withdraw, by=args.by or "",
                                                 live=args.live), default=str))
        except DataFeedRefused as exc:
            print(json.dumps({"status": "refused", "error": str(exc)}))
            return 2
        return 0
    if args.enrich_then_admit:
        try:
            print(json.dumps(enrich_then_admit(args.enrich_then_admit, max_usd=args.max_usd,
                                               allow_shared=args.allow_shared_database),
                             default=str))
        except DataFeedRefused as exc:
            print(json.dumps({"status": "refused", "error": str(exc)}))
            return 2
        return 0
    if not args.batch:
        parser.error("--batch is required")
    batch = json.loads(Path(args.batch).read_text(encoding="utf-8"))
    try:
        with open_session() as session:
            if args.live:
                with session.begin():
                    result = stage_batch(session, batch)
                if result.get("status") == "staged" and batch.get("admission") == "verified":
                    result["admissions"] = admit_verified(session, batch, result)
                elif result.get("status") == "staged" and batch.get("admission") == "directory":
                    if batch.get("ai_enrichment", True):
                        # Complete and Update (2 Dec 2026), for every record type: stored
                        # by --complete-and-update, which completes and updates them.
                        result["admissions_pending"] = True
                    else:
                        result["admissions"] = admit_directory(session, batch, result)
            else:
                result = {**check_batch(session, batch), "status": "checked"}
                session.rollback()
    except DataFeedRefused as exc:
        print(json.dumps({"status": "refused", "error": str(exc)}))
        return 2
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
