"""Monitor's request runner on the new database (schema ``directory``, 10 Dec 2026).

    python -m agents.collection.directory_request_runner --request-id ID [--live]   Run now
    python -m agents.collection.directory_request_runner --due [--live]             the schedule

Without ``--live`` it only says what would run (dry run, rule 3). A live run outside a local
``*_test`` database needs ``--allow-shared-database`` (the platform's Run now on the team
database, as on the old tables).

One run of a request ("Update request" row, ``directory_request_store``) is a
``directory.run`` row of that request, Running until it ends Finished, Stopped (its spend
ceiling) or Failed, and one ``run_item`` per organization it looked at:

    update  each chosen organization (most gaps first, ``directory_updates.choose_organizations``)
            is checked and written exactly as a one-organization update: empty fields filled with
            their page, other values waiting in Review as "New value". Its run_item says what
            happened (Updated existing, Waiting in Review, Not saved).
    find    the request's searches run (the open-web pipeline, in memory: it writes nothing of its
            own); each organization it keeps is matched against the Directory by the one rule the
            map and Data Feed use (``src/datafeed/matching.py``):
              already there         -> run_item "Duplicate", nothing written
              maybe the same record -> "Possible duplicate" card in Review (``writer.agent.hold_possible``)
              new                   -> "New record" card in Review (``writer.agent.hold_new``)
            Its run_item keeps why it matched and how strongly (Strong / Moderate). Nothing is
            added to the Directory by the agent: a person verifies every record.
            A request for events or people (11 Dec 2026) searches that kind only and holds
            its records the same way, their values in the new tables' columns and a sponsor
            or employer linked when it is already in the Directory
            (``directory_found``).

Money is held before each paid step and settled after it (``directory.usage``: pending with
``reserved_usd``, then complete with ``cost_usd``), as the map does; a step that would go past
the run's ceiling is not started. After a run the request's next run is set by the old rules,
and whoever asked is emailed when there are findings (``notify.notify_findings``).
"""
from __future__ import annotations

import argparse
import re
import importlib.util
import json
import logging
import os
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from agents.collection import actor_updates as au
from agents.collection import directory_found as found
from agents.collection import directory_request_store as store
from agents.collection import directory_updates as du

_state_code = found.state_code      # _organization has its own local `found`

logger = logging.getLogger(__name__)
USAGE_KIND = "Update request"
AGENT = du.AGENT
ORIGIN = "Monitor and Update"              # migration 014
RUNS_DIR = du.ROOT / "agents" / "runs" / "directory-requests"
RECORD_TYPE = {"actor": "organization", "event": "event", "person": "person"}
NO_READER = ("Their own pages were not read: no AI service is set up here (ANTHROPIC_API_KEY). "
             "Their cards hold what the search found.")
STRONG = "auto_high"
KEPT = (STRONG, "review")


class RunRefused(RuntimeError):
    """A run that must not start: said in plain words, nothing written."""


# ------------------------------------------------------------------ the database

def _matcher_module():
    """The platform's matcher, loaded from its file (the backend has a ``src`` of its own):
    one duplicate rule for the map, Data Feed and Monitor."""
    path = du.REPO / "src" / "datafeed" / "matching.py"
    spec = importlib.util.spec_from_file_location("ghus_directory_matching", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def matcher_for(url: str | None = None):
    """A read-only matcher on its own connection (tuple rows, the directory schema first)."""
    import psycopg

    raw = str(url or os.environ.get("DATABASE_URL") or "").replace("postgresql+psycopg://",
                                                                    "postgresql://")
    conn = psycopg.connect(raw, autocommit=True, options="-c search_path=directory,public")
    return _matcher_module().Matcher(conn), conn


def due_requests(cur, now: datetime | None = None) -> list[dict]:
    """Active requests whose next run has come, oldest due first."""
    cur.execute("SELECT q.*, (SELECT max(u.started_at) FROM directory.run u "
                "WHERE u.request_id = q.request_id) AS last_run_at FROM directory.request q "
                "WHERE q.kind = %s AND q.status = 'Active' AND q.next_due_at <= %s "
                "AND (q.end_date IS NULL OR q.end_date >= %s::date) ORDER BY q.next_due_at",
                (store.KIND, now or datetime.now(UTC), (now or datetime.now(UTC)).date()))
    return list(cur.fetchall())


def load_request(cur, request_id: str) -> dict:
    cur.execute("SELECT q.*, (SELECT max(u.started_at) FROM directory.run u "
                "WHERE u.request_id = q.request_id) AS last_run_at FROM directory.request q "
                "WHERE q.request_id::text = %s AND q.kind = %s", (str(request_id), store.KIND))
    row = cur.fetchone()
    if row is None:
        raise RunRefused("No such request.")
    return row


def refusal(cur, row: dict, *, trigger: str) -> str | None:
    """Why this request must not run now, or None. Run now may run a request early."""
    status = store.page_status(row)
    if status != store.ACTIVE:
        return f"This request is {status}; only an active request runs."
    cur.execute("SELECT started_at FROM directory.run WHERE request_id = %s AND status = 'Running' "
                "AND started_at > now() - %s::interval", (row["request_id"], str(store.STALLED_AFTER)))
    if cur.fetchone():
        return "This request is already running."
    if trigger == "Scheduled":
        sub = store.subscription_of(row)
        reason = sub.skip_reason(datetime.now(UTC).date())
        if reason:
            return f"Not due: {reason}."
    return None


def _budget(row: dict, config: dict) -> float:
    if row.get("budget_usd") is not None:
        return float(row["budget_usd"])
    return float(config.get("request_max_usd_per_run", config.get("max_usd_per_run", 5.0)))


def start_run(conn, row: dict, *, trigger: str, started_by: str | None, budget: float) -> str:
    from psycopg.types.json import Jsonb

    with conn.transaction(), conn.cursor() as cur:
        # One run of a request at a time, whoever starts it (two Run now clicks, the schedule).
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"request:{row['request_id']}",))
        why = refusal(cur, row, trigger=trigger)
        if why:
            raise RunRefused(why)
        cur.execute(
            "INSERT INTO directory.run (request_id, status, trigger, started_by, budget_usd, "
            "budget_approved_usd, request_key, state) VALUES (%s, 'Running', %s, %s, %s, %s, %s, %s) "
            "RETURNING run_id::text AS run_id",
            (row["request_id"], trigger, started_by or row.get("owner_user_id"), budget, budget,
             str(row["request_id"]), Jsonb({"mode": (row.get("scope") or {}).get("mode")})))
        return cur.fetchone()["run_id"]


def hold(conn, run_id: str, row: dict, amount: float, *, stage: str, reference: str,
         trigger: str) -> int | None:
    """Money held for one paid step; None when the run's ceiling cannot cover it."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT budget_usd FROM directory.run WHERE run_id = %s FOR UPDATE", (run_id,))
        budget = float(cur.fetchone()["budget_usd"] or 0)
        cur.execute("SELECT COALESCE(sum(CASE WHEN status IN ('pending', 'unknown') THEN reserved_usd "
                    "ELSE cost_usd END), 0) AS used FROM directory.usage WHERE run_id = %s", (run_id,))
        used = float(cur.fetchone()["used"])
        if amount < 0.01 or used + amount > budget + 1e-9:
            return None
        cur.execute(
            "INSERT INTO directory.usage (user_id, run_id, kind, trigger, reference, status, "
            "reserved_usd, stage) VALUES (%s, %s, %s, %s, %s, 'pending', %s, %s) RETURNING usage_id",
            (row.get("owner_user_id"), run_id, USAGE_KIND,
             "Run now" if trigger == "Manual" else "Scheduled", reference, round(amount, 4), stage))
        return int(cur.fetchone()["usage_id"])


def settle(conn, usage_id: int | None, cost: float | None, *, error: str | None = None) -> None:
    """What the step really cost; unknown (None) is counted at what was held."""
    if usage_id is None:
        return
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE directory.usage SET status = 'complete', cost_usd = COALESCE(%s, reserved_usd), "
            "error = %s, finished_at = now() WHERE usage_id = %s AND status = 'pending'",
            (None if cost is None else round(float(cost), 6), error, usage_id))


def remaining(conn, run_id: str) -> float:
    """What is left of the run's ceiling: held money counts as spent until settled."""
    with conn.cursor() as cur:
        cur.execute("SELECT r.budget_usd - COALESCE((SELECT sum(CASE WHEN u.status IN "
                    "('pending', 'unknown') THEN u.reserved_usd ELSE u.cost_usd END) "
                    "FROM directory.usage u WHERE u.run_id = r.run_id), 0) AS left "
                    "FROM directory.run r WHERE r.run_id = %s", (run_id,))
        return round(float(cur.fetchone()["left"] or 0), 4)


def spent(conn, run_id: str) -> float:
    with conn.cursor() as cur:
        cur.execute("SELECT COALESCE(sum(cost_usd), 0) AS spent FROM directory.usage "
                    "WHERE run_id = %s AND status = 'complete'", (run_id,))
        return float(cur.fetchone()["spent"])


def run_item(conn, run_id: str, *, record_type: str = "organization", payload: dict,
             outcome: str = "Not saved", note: str | None = None, saved: str | None = None,
             why: str | None = None, strength: str | None = None, scores: dict | None = None,
             key: str | None = None) -> str:
    from psycopg.types.json import Jsonb

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO directory.run_item (run_id, record_type, payload, why_matched, "
            "match_strength, scores, selected, outcome, outcome_note, saved_record_id, card_key) "
            "VALUES (%s, %s, %s, %s, %s, %s, true, %s, %s, %s, %s) RETURNING run_item_id::text AS id",
            (run_id, record_type, Jsonb(payload), why, strength, Jsonb(scores or {}), outcome, note,
             saved, key))
        return cur.fetchone()["id"]


def finish(conn, run_id: str, row: dict, *, status: str, counts: dict, state: dict,
           error: str | None = None) -> None:
    """The run's end, its cost, and the request's next run by the old rules."""
    from psycopg.types.json import Jsonb

    cost = spent(conn, run_id)
    today = datetime.now(UTC).date()
    sub = store.subscription_of({**row, "last_run_at": today})
    nxt = sub.next_due(today)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE directory.run SET status = %s, finished_at = now(), cost_usd = %s, counts = %s, "
            "error = %s, state = COALESCE(state, '{}'::jsonb) || %s, updated_at = now() "
            "WHERE run_id = %s", (status, cost, Jsonb(counts), error, Jsonb(state), run_id))
        cur.execute("UPDATE directory.request SET next_due_at = %s, updated_at = now() "
                    "WHERE request_id = %s AND status = 'Active'", (store._due_at(nxt), row["request_id"]))


# ------------------------------------------------------------------ update runs

def run_update(conn, run_id: str, row: dict, *, trigger: str, config: dict, reader_factory=None,
               runs_dir: Path = du.RUNS_DIR) -> dict:
    """Check and write each chosen organization within the ceiling, one at a time."""
    limits = au.settings(config)
    prepared = au._prepared_from(store.subscription_of(row))
    with conn.cursor() as cur:
        choice = du.choose_organizations(cur, prepared, config=config, runs_dir=runs_dir)
    options, results, stopped = prepared["options"], [], None
    counts = {"found": 0, "review_items": 0, "failed": 0, "held": 0}
    for index, org in enumerate(choice["chosen"]):
        # Each read is capped at its own limit and at what is left of the run's ceiling.
        cap = min(float(limits["max_usd_per_actor"]), remaining(conn, run_id))
        usage = hold(conn, run_id, row, cap, stage="check", reference=org["actor_id"], trigger=trigger)
        if usage is None:
            stopped = (f"Stopped at the ${_budget(row, config):.2f} spend ceiling; "
                       f"{len(choice['chosen']) - index} organization(s) not reached this run.")
            break
        entry = {"actor_id": org["actor_id"], "name": org["name"], "topic": org["topic"],
                 "boxes": org["boxes"]}
        try:
            with conn.cursor() as cur:
                check = du.check_update(cur, actor_id=org["actor_id"], topic_code=org["topic"],
                                        scope=options["scope"], fields=options["fields"],
                                        categories=options["categories"], focus=options["focus"],
                                        max_usd=cap, config=config, reader_factory=reader_factory,
                                        runs_dir=runs_dir)
        except Exception as exc:  # noqa: BLE001 - one organization never stops the others
            check = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        settle(conn, usage, float(check.get("cost_usd") or 0) if "cost_usd" in check else None,
               error=None if check.get("ok") else str(check.get("error") or "")[:300])
        entry["spent_usd"] = round(float(check.get("cost_usd") or 0), 4)
        applied = {"ok": False, "error": check.get("error") or check.get("note")}
        if check.get("ok") and check.get("check_id"):
            try:
                applied = du.apply_check(conn, check["check_id"], owner=row.get("owner_user_id"),
                                         runs_dir=runs_dir, config=config)
            except Exception as exc:  # noqa: BLE001
                applied = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        written = applied.get("counts") or {}
        cards = int(applied.get("review_items") or 0)
        filled = int(written.get("new") or 0)
        entry.update(ok=bool(applied.get("ok")), error=applied.get("error"), counts=written,
                     review_items=cards)
        results.append(entry)
        if not applied.get("ok"):
            counts["failed"] += 1
        counts["found"] += filled + int(written.get("changed") or 0)
        counts["review_items"] += cards
        outcome = ("Updated existing" if filled else "Waiting in Review" if cards else "Not saved")
        run_item(conn, run_id, payload={"name": org["name"], "record_id": org["actor_id"],
                                        "check_id": check.get("check_id"),
                                        "check_run_id": applied.get("run_id")},
                 outcome=outcome, saved=org["actor_id"] if filled else None,
                 note=None if applied.get("ok") else str(applied.get("error") or "")[:300],
                 key=org["actor_id"])
    return {"counts": counts, "state": {"actor_results": results, "stopped": stopped,
                                        "waiting": choice["waiting"]},
            "status": "Stopped" if stopped else "Finished",
            "entity": "update", "findings": {"found": counts["found"],
                                             "review": counts["review_items"]}}


# ------------------------------------------------------------------ find runs

class DiscoverFailed(RuntimeError):
    """The pipeline stopped; ``spent_usd`` is what its cost meter had counted by then."""

    def __init__(self, message: str, spent_usd: float):
        super().__init__(message)
        self.spent_usd = spent_usd


def find_reference(conn) -> dict:
    """What the page scorer classifies against, from the new database itself (15 Dec 2026):
    its organization categories and its hubs. The pipeline reads these from a database
    session, which a new-database run does not have."""
    with conn.cursor() as cur:
        cur.execute("SELECT code FROM directory.category ORDER BY code")
        categories = [r["code"] for r in cur.fetchall()]
        cur.execute("SELECT name FROM directory.hub WHERE coalesce(name, '') <> '' ORDER BY name")
        hubs = [r["name"] for r in cur.fetchall()]
    return {"actor_type_enum": categories, "hub_names": hubs}


def default_discover(*, runs_dir: Path = RUNS_DIR, conn=None) -> Callable:
    """The open-web pipeline, in memory: it searches, reads and scores, and writes nothing.
    Its search provider and its model calls share one cost meter capped at the ceiling."""
    def discover(request, *, max_usd: float) -> dict:
        from agents.common.cost import CostMeter
        from agents.discovery.search.providers import build_search_provider
        from agents.discovery.search.run import load_open_web_config, run_search_triage

        config = load_open_web_config(du.ROOT)
        reference = find_reference(conn) if conn is not None else None
        meter = CostMeter(max_usd=max_usd)
        stem = f"directory-request-{request.subscription_id[:8]}"
        runs_dir.mkdir(parents=True, exist_ok=True)
        args = SimpleNamespace(entity=request.entity, live=True, offline=True,
                               # offline: write nothing; the search itself is real.
                               real_search=True,
                               discovery_request=request,
                               report_out=str(runs_dir / f"{stem}-report.md"),
                               audit_out=str(runs_dir / f"{stem}-audit.csv"),
                               rejection_report_out=None,
                               spreadsheet_out=str(runs_dir / f"{stem}-candidates.xlsx"),
                               preview_person_create=False,
                               # A people request searches people (rule 4: each one still waits
                               # in Review for a person's decision).
                               enable_people_for_run=request.entity == "person")
        try:
            result = run_search_triage(args, session=None, root=du.ROOT, cost_meter=meter,
                                       search_provider=build_search_provider(config, cost_meter=meter),
                                       reference=reference)
        except Exception as exc:  # noqa: BLE001 - re-raised with what the meter counted
            raise DiscoverFailed(f"{type(exc).__name__}: {exc}", float(meter.spent_usd)) from exc
        return {**result, "cost_usd": meter.spent_usd}

    return discover


def outside_request(candidate) -> str | None:
    """Why a kept page is not what the request asked for (the page scorer's own checks)."""
    from agents.discovery.search.discovery_request import page_outside_request

    return page_outside_request(candidate)


def known_in_directory(matcher, entity: str) -> Callable[[object], bool]:
    """Is what the search kept already a record? By the one duplicate rule. A question that
    cannot be answered counts as new: the run compares every record again before holding it."""
    def known(candidate) -> bool:
        p = dict(_get(candidate, "record_preview") or {})
        name = p.get("name") or p.get("full_name") or p.get("title")
        if not name:
            return False
        try:
            return getattr(matcher, entity)({
                "name": name, "website": p.get("website"), "start_date": p.get("start_date"),
                "state_code": p.get("state") or p.get("state_code"), "alternate_names": [], "parents": [],
                "affiliation": p.get("affiliation") or p.get("organization")}).get("kind") == "existing"
        except Exception:  # noqa: BLE001 - only the order depends on it
            logger.exception("Could not compare %s with the Directory", name)
            return False
    return known


def _get(candidate, key, default=None):
    if isinstance(candidate, dict):
        return candidate.get(key, default)
    return getattr(candidate, key, default)


def _why_it_matches(preview: dict) -> str | None:
    """What the page itself shows of the request, or nothing. The search's own remarks
    ("Score 0.75 is below the accept threshold") were put here and would have been kept on
    the record as Match Reason (31 Dec 2026); they stay on the run and the card's note."""
    if preview.get("match_reason"):
        return preview["match_reason"]
    met = [" ".join(str(r["evidence"]).split()) for r in (preview.get("request_checks") or {}).get("requirements") or []
           if isinstance(r, dict) and r.get("met") == "yes" and str(r.get("evidence") or "").strip()]
    return "; ".join(dict.fromkeys(met))[:600] or None


def _organization(cur, candidate, row: dict) -> tuple[dict, dict]:
    """The card's columns and the run_item's payload, from what the search found."""
    preview = dict(_get(candidate, "record_preview") or {})
    scope = row.get("scope") or {}
    name = " ".join(str(preview.get("name") or _get(candidate, "title") or "").split())
    website = preview.get("website") or _get(candidate, "url")
    category = None
    if preview.get("actor_category"):
        cur.execute("SELECT name FROM directory.category WHERE code = %s", (preview["actor_category"],))
        found = cur.fetchone()
        category = found["name"] if found else None
    sector = None
    codes = [*(_get(candidate, "sector_codes") or ()), *(scope.get("sector_codes") or [])]
    if codes:
        cur.execute("SELECT name FROM directory.sector WHERE upper(code) = ANY(%s) AND active "
                    "ORDER BY array_position(%s, upper(code)) LIMIT 1",
                    ([c.upper() for c in codes], [c.upper() for c in codes]))
        found = cur.fetchone()
        sector = found["name"] if found else None
    # Its two-letter code, as for events and people (14 Dec 2026: a full name such as
    # "California" reached Review and failed there when approved).
    state = _state_code(cur, preview.get("state") or preview.get("state_code"))
    # Its category type, by the classifier's code or name within its category (15 Dec 2026:
    # every card from a New Request reached Review with no category type).
    category_type = None
    if category and preview.get("category_type"):
        cur.execute("SELECT name FROM directory.category_type WHERE category = %s AND active "
                    "AND (code = %s OR lower(name) = lower(%s)) LIMIT 1",
                    (category, str(preview["category_type"]), str(preview["category_type"])))
        found = cur.fetchone()
        category_type = found["name"] if found else None
    # What the page scorer read on its page: technical focus and approach, current
    # activities (15 Dec 2026: read for all seven cards, put on none of them).
    read = {column: value for column, value in (
        ("technical_focus", preview.get("primary_technical_focus")),
        ("technical_approach", preview.get("technical_approach")),
        ("current_activities", preview.get("current_activities"))) if value not in (None, "", [])}
    if read:
        from writer.boxes import shape_value
        kinds = du.column_kinds(cur)
        read = {column: shape_value(kinds[column], value) for column, value in read.items()
                if column in kinds}
    columns = {"name": name, "website": website, "description": preview.get("description"),
               "city": preview.get("location_city") or preview.get("city"),
               "state": state, "country": preview.get("country"), "category": category,
               "category_type": category_type,
               "classification_note": preview.get("category_note") if category_type else None,
               "primary_sector": sector, **read,
               "match_reason": _why_it_matches(preview)}
    payload = {"name": name, "website": website, "url": _get(candidate, "url"),
               "description": preview.get("description"), "city": columns["city"], "state": state,
               "country": preview.get("country"), "category": category,
               "category_type": category_type,
               "primary_technical_focus": preview.get("primary_technical_focus"),
               "current_activities": preview.get("current_activities")}
    return {k: v for k, v in columns.items() if v not in (None, "", [])}, payload


def default_reader(config: dict):
    """The reader update runs use (one organization's own pages), or None without an AI key:
    a run never fails for it, its cards then hold what the search found."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None

    def factory(cap: float):
        from agents.collection.light_pull_candidates import _reader
        from agents.collection.update_reader import DefinitionsUpdateReader

        return _reader(config, cap, reader_class=DefinitionsUpdateReader)
    return factory


def pull_light(conn, run_id: str, row: dict, columns: dict, candidate, *, trigger: str, config: dict,
               reader_factory, sector: str | None) -> tuple[dict, list, dict]:
    """Light Pull of one organization found, within the run's ceiling. Never stops the run."""
    limits = au.settings(config)
    cap = min(float(limits["max_usd_per_actor"]), remaining(conn, run_id))
    usage = hold(conn, run_id, row, cap, stage="light pull", reference=columns.get("website") or "",
                 trigger=trigger)
    if usage is None:
        return columns, [], {"error": "the run's spend ceiling was reached before its pages were read"}
    meter = None
    try:
        reader, meter, _model = reader_factory(cap)
        with conn.cursor() as cur:
            preview = dict(_get(candidate, "record_preview") or {})
            pulled = found.light_pull(cur, columns, category_code=preview.get("actor_category"),
                                      reader=reader, topic_terms=[sector] if sector else [])
    except Exception as exc:  # noqa: BLE001 - the card is still held with what the search found
        settle(conn, usage, float(getattr(meter, "spent_usd", 0) or 0) if meter else None,
               error=f"{type(exc).__name__}: {exc}"[:300])
        return columns, [], {"error": f"its pages could not be read ({type(exc).__name__})"}
    settle(conn, usage, float(getattr(meter, "spent_usd", 0) or 0))
    return pulled["columns"], pulled["sources"], {"filled": pulled["filled"], "pages": pulled["pages"],
                                                  "new_sectors": pulled.get("new_sectors") or []}


def run_find(conn, run_id: str, row: dict, *, trigger: str, config: dict, discover: Callable,
             matcher, reader_factory=None) -> dict:
    """Search the request's scope once, then match and hold each record it keeps."""
    from agents.discovery.search.discovery_request import DiscoveryRequest

    du._repo_on_path()
    from writer import Who
    from writer import agent as wa
    from writer.save import Card, Source

    sub = store.subscription_of(row)
    entity = sub.discovery_entity if sub.discovery_entity in RECORD_TYPE else "actor"
    record_type = RECORD_TYPE[entity]
    counts = {"found": 0, "duplicates": 0, "held": 0, "review_items": 0, "failed": 0}
    with conn.cursor() as cur:
        cur.execute("SELECT sector_id::text AS id, code FROM directory.sector WHERE active")
        codes = {r["id"]: r["code"] for r in cur.fetchall()}
    request = replace(DiscoveryRequest.from_subscription(sub, topic_codes=codes),
                      already_known=known_in_directory(matcher, entity))
    budget = _budget(row, config)
    usage = hold(conn, run_id, row, budget, stage="search", reference=str(row["request_id"]),
                 trigger=trigger)
    if usage is None:
        return {"counts": counts, "state": {}, "status": "Stopped", "entity": entity,
                "error": "The run's spend ceiling cannot cover a search.",
                "findings": {"staged": 0, "review": 0}}
    try:
        result = discover(request, max_usd=budget)
    except Exception as exc:  # noqa: BLE001 - said on the run, never a traceback on the page
        # What the pipeline's own meter counted when it knows it (15 Dec 2026: a run that
        # never reached the service was booked at its whole $3.00 hold); otherwise the hold.
        spent = getattr(exc, "spent_usd", None)
        settle(conn, usage, None if spent is None else float(spent),
               error=(str(exc) if spent is not None else f"{type(exc).__name__}: {exc}")[:300])
        raise
    settle(conn, usage, float(result.get("cost_usd") or 0))
    stats = dict(result.get("stats") or {})
    counts["found"] = int(stats.get("search_results_unique") or 0)
    who = Who.named_agent(AGENT)
    light = entity == "actor" and (sub.discovery_options or {}).get("pull_depth", "light") == "light"
    reader_factory = reader_factory or (default_reader(config) if light else None)
    pulls = {"read": 0, "filled": 0, "not_read": []}
    kept = [c for c in result.get("candidates") or []
            if _get(c, "entity_type") == entity and _get(c, "score_band") in KEPT]
    # The request's cap counts what it asked for; pages set aside are only recorded.
    kept = ([c for c in kept if not outside_request(c)][: sub.max_new_actors_per_run]
            + [c for c in kept if outside_request(c)])
    for candidate in kept:
        links, missing = [], []
        with conn.cursor() as cur:
            if entity == "actor":
                columns, payload = _organization(cur, candidate, row)
                sector = columns.get("primary_sector")
            else:
                builder = found.event if entity == "event" else found.person
                columns, payload, wanted = builder(cur, candidate, row.get("scope") or {})
                sector = found.sector_name(cur, candidate, row.get("scope") or {})
        outside = outside_request(candidate)
        strong = _get(candidate, "score_band") == STRONG
        why = columns.get("match_reason") or _get(candidate, "triage_reason")
        item = dict(record_type=record_type, payload=payload, why=why,
                    strength="Strong" if strong else "Moderate",
                    scores={"fit": _get(candidate, "fit_score"),
                            "priority": (_get(candidate, "score_breakdown") or {}).get("priority_score")},
                    key=_get(candidate, "url"))
        name = columns.get("full_name" if entity == "person" else "name")
        if not name:
            run_item(conn, run_id, **item, note="It has no name.")
            continue
        if entity == "actor":
            match = matcher.flag("actor", matcher.actor({
                "name": columns["name"], "website": columns.get("website"),
                "state_code": columns.get("state"), "alternate_names": [], "parents": []}))
        else:
            match = found.match(matcher, entity, columns)
            links, missing = found.links(matcher, wanted)
        if outside:
            # Set aside before its pages are paid for: Review gets only what was asked.
            counts["outside_request"] = counts.get("outside_request", 0) + 1
            run_item(conn, run_id, **item, outcome="Rejected", note=outside)
            continue
        if match.get("pending_deletion"):
            d = match["pending_deletion"]
            run_item(conn, run_id, **item, note=(
                f"It matches {match['name']}, deleted by {d['deleted_by']} on {d['deleted_at']} and "
                "waiting to be removed for good. Restore it from Pending Deletion to keep it."))
            continue
        if match.get("kind") == "existing":
            counts["duplicates"] += 1
            run_item(conn, run_id, **item, outcome="Duplicate",
                     note=f"Already in the Directory as {match['name']} ({match['reason']}).")
            continue
        extra_sources, new_sectors = [], []
        if light and reader_factory and columns.get("website"):
            columns, extra_sources, pulled = pull_light(
                conn, run_id, row, columns, candidate, trigger=trigger, config=config,
                reader_factory=reader_factory, sector=sector)
            if pulled.get("error"):
                pulls["not_read"].append(f"{columns['name']}: {pulled['error']}")
            else:
                pulls["read"] += 1
                pulls["filled"] += len(pulled["filled"])
                item["payload"] = {**item["payload"], "light_pull": pulled}
                new_sectors = pulled.get("new_sectors") or []
        note = f"Monitor request: {row['title']}"
        if missing:
            note += f". Not in the Directory yet, kept as text: {'; '.join(missing)}"
        if new_sectors:
            note += ". " + du.new_sector_note(new_sectors)
        card = Card(record_type=record_type, columns=columns, origin=ORIGIN, sector=sector,
                    sources=[Source(url=_get(candidate, "url"), supports="found by the request's search",
                                    title=_get(candidate, "title")), *extra_sources],
                    links=links, source_ref=f"request:{row['request_id']}", note=note,
                    suggested_hubs=list(_get(candidate, "hub_matches") or ()),
                    new_other_sectors=new_sectors)
        item_id = run_item(conn, run_id, **item)
        try:
            if match.get("kind") == "possible":
                held = wa.hold_possible(conn, who, match["entity_id"], card, run_id=run_id,
                                        run_item_id=item_id, owner_user_id=row.get("owner_user_id"),
                                        reason=f"It may be {match['name']}, already in the Directory "
                                               f"({match['reason']}).")
            else:
                held = wa.hold_new(conn, who, card, run_id=run_id, run_item_id=item_id,
                                   owner_user_id=row.get("owner_user_id"),
                                   reason=why)
        except Exception as exc:  # noqa: BLE001 - one organization never stops the others
            counts["failed"] += 1
            with conn.cursor() as cur:
                cur.execute("UPDATE directory.run_item SET outcome_note = %s WHERE run_item_id = %s",
                            (f"Not held: {type(exc).__name__}: {exc}"[:300], item_id))
            continue
        if held.get("outcome") == "already_waiting":
            with conn.cursor() as cur:
                cur.execute("UPDATE directory.run_item SET outcome = 'Duplicate', outcome_note = %s "
                            "WHERE run_item_id = %s", ("Already waiting in Review Results.", item_id))
            counts["duplicates"] += 1
            continue
        counts["held"] += 1
        counts["review_items"] += 1
    note = None
    if light and counts["held"]:
        note = (NO_READER if reader_factory is None else
                f"Own pages read for {pulls['read']} of {counts['held']} organizations held: "
                f"{pulls['filled']} empty fields filled."
                + (" Not read: " + "; ".join(pulls["not_read"]) + "." if pulls["not_read"] else ""))
    stopped, pages_note = run_stop(result)
    return {"counts": counts, "state": {"stopped": stopped, "light_pull": note,
                                        "pages_not_read": pages_note,
                                        "queries": _queries(result.get("queries"))},
            "status": "Stopped" if stopped else "Finished", "entity": entity,
            "findings": {"staged": sum(1 for c in kept if _get(c, "score_band") == STRONG),
                         "review": counts["review_items"]}}


# A page that refused the reader or timed out is skipped and the run goes on: it is a
# note, never a stop (16 Dec 2026: two such pages labelled a finished run "Stopped").
_PAGE_FAILURES = re.compile(r"^open-web \w+ (fetch/rubric|fetch/extract) failures: \d+ page\(s\)$")
# A request that found more than it asked for is finished, not stopped (30 Dec 2026).
_LIMIT_REACHED = re.compile(r"^request cap: (\d+) further candidate\(s\) held back beyond (\d+)$")


def _queries(found) -> list[str]:
    """The searches made. The search gives them by record type; only the types' names were
    kept ("actor"), so no run could say what it had searched for (30 Dec 2026)."""
    if isinstance(found, dict):
        return [q for listed in found.values() for q in listed or []]
    return list(found or [])


def run_stop(result) -> tuple[str | None, str | None]:
    """(why the run stopped, what to note on a finished run) from the search's own report."""
    if result.get("status") != "attention":
        return None, None
    reasons = [r.strip() for r in str(result.get("status_reason") or "").split(";") if r.strip()]
    notes = [r for r in reasons if _PAGE_FAILURES.match(r) or _LIMIT_REACHED.match(r)]
    other = [r for r in reasons if r not in notes]
    said = [_LIMIT_REACHED.sub(r"\1 more found than the request's limit of \2", r) for r in notes]
    return ("; ".join(other) or None), ("; ".join(said) or None)


# ------------------------------------------------------------------ one run

def run_request(conn, request_id: str, *, trigger: str = "Manual", started_by: str | None = None,
                config: dict | None = None, discover: Callable | None = None, matcher=None,
                reader_factory=None, runs_dir: Path = du.RUNS_DIR, notify: bool = True,
                environ=None, smtp_factory=None) -> dict:
    """One live run of one request, from its run row to its next run and its email."""
    if config is None:
        from agents.discovery.search.run import load_open_web_config
        config = dict(load_open_web_config(du.ROOT))
    with conn.cursor() as cur:
        row = load_request(cur, request_id)
    mode = (row.get("scope") or {}).get("mode")
    run_id = start_run(conn, row, trigger=trigger, started_by=started_by,
                       budget=_budget(row, config))
    own = None
    try:
        if mode == store.UPDATE:
            out = run_update(conn, run_id, row, trigger=trigger, config=config,
                             reader_factory=reader_factory, runs_dir=runs_dir)
        else:
            if matcher is None:
                matcher, own = matcher_for()
            matcher.forget()            # the Directory as it is now, not as an earlier run read it
            out = run_find(conn, run_id, row, trigger=trigger, config=config,
                           discover=discover or default_discover(conn=conn), matcher=matcher,
                           reader_factory=reader_factory)
    except Exception as exc:  # noqa: BLE001 - the run says it failed; the next one is still set
        logger.exception("Request %s failed", request_id)
        finish(conn, run_id, row, status="Failed", counts={}, state={},
               error=f"{type(exc).__name__}: {exc}"[:400])
        return {"ok": False, "run_id": run_id, "status": "Failed", "error": str(exc)[:400]}
    finally:
        if own is not None:
            own.close()
    finish(conn, run_id, row, status=out["status"], counts=out["counts"], state=out["state"],
           # A finished run keeps its note of pages it could not read, shown under it.
           error=(out.get("error") or out["state"].get("stopped")
                  or out["state"].get("pages_not_read")))
    answer = {"ok": True, "run_id": run_id, "status": out["status"], "counts": out["counts"],
              "spent_usd": spent(conn, run_id)}
    scope = row.get("scope") or {}
    if notify and scope.get("requested_by"):
        from agents.collection.notify import notify_findings
        outcome = SimpleNamespace(title=row.get("title"), entity=out["entity"],
                                  counts=out["findings"])
        answer["notified"] = notify_findings(outcome, scope["requested_by"], environ=environ,
                                             smtp_factory=smtp_factory)
    return answer


# ------------------------------------------------------------------ Data Feed: Complete and Update

def import_organizations(cur, import_run_id: str) -> tuple[list[str], dict]:
    """The organizations a Data Feed import stored or updated, and the import's request."""
    cur.execute("SELECT q.owner_user_id, q.title, q.kind FROM directory.run u "
                "JOIN directory.request q ON q.request_id = u.request_id WHERE u.run_id = %s",
                (import_run_id,))
    head = cur.fetchone()
    if head is None:
        raise RunRefused("That import was not found.")
    cur.execute("SELECT DISTINCT i.saved_record_id::text AS record_id FROM directory.run_item i "
                "JOIN directory.organization o ON o.record_id = i.saved_record_id "
                "WHERE i.run_id = %s AND i.outcome IN ('Saved', 'Updated existing') ORDER BY 1",
                (import_run_id,))
    return [r["record_id"] for r in cur.fetchall()], head


def complete_import(conn, import_run_id: str, *, max_usd: float, config: dict | None = None,
                    reader_factory=None, runs_dir: Path = du.RUNS_DIR) -> dict:
    """Complete and Update a Data Feed import on the new database (GHUS, 15 Dec 2026).

    The import is already stored. Each organization it stored is then read like an update
    run - every field, with the approved definitions: empty fields are filled with their
    page as source, and a field that holds something else waits in Review Results as a new
    value. It is an update request of its own ("Complete and Update: <import>"), so its
    spending, its cards and its history are those of any update run. ``max_usd`` is the
    whole import's limit; at most ``max_actors_per_request`` organizations per request."""
    if config is None:
        from agents.discovery.search.run import load_open_web_config
        config = dict(load_open_web_config(du.ROOT))
    limits = au.settings(config)
    most = int(limits["max_actors_per_request"])
    with conn.cursor() as cur:
        ids, head = import_organizations(cur, import_run_id)
    if not ids:
        return {"ok": True, "import_run_id": import_run_id, "runs": [],
                "note": "The import stored no organization: nothing to complete."}
    owner = str(head["owner_user_id"]) if head.get("owner_user_id") else None
    left, runs = round(float(max_usd), 4), []
    for start in range(0, len(ids), most):
        chunk = ids[start:start + most]
        if left < 0.01:
            runs.append({"ok": False, "error": f"The ${float(max_usd):.2f} limit was reached; "
                                               f"{len(ids) - start} organization(s) not completed."})
            break
        ceiling = round(min(left, float(limits["max_usd_per_request_run"])), 2)
        with conn.cursor() as cur:
            created = du.create_request(cur, {
                "title": f"Complete and Update: {head['title']}"[:160], "actor_ids": chunk,
                "scope": "general", "cadence": "once", "max_actors_per_run": len(chunk),
                "max_usd_per_run": ceiling}, owner=owner, config=config, live=True,
                runs_dir=runs_dir)
        answer = run_request(conn, created["subscription_id"], started_by=owner, config=config,
                             reader_factory=reader_factory, runs_dir=runs_dir, notify=False)
        left = round(left - float(answer.get("spent_usd") or 0), 4)
        runs.append({**answer, "request_id": created["subscription_id"], "organizations": chunk})
    return {"ok": all(r.get("ok") for r in runs), "import_run_id": import_run_id,
            "organizations": len(ids), "max_usd": float(max_usd),
            "spent_usd": round(float(max_usd) - left, 4), "runs": runs}


# ------------------------------------------------------------------ CLI

def _local_test_database(url: str) -> bool:
    from urllib.parse import urlsplit
    parts = urlsplit(url.replace("postgresql+psycopg://", "postgresql://"))
    return parts.hostname in ("127.0.0.1", "localhost", "::1") and parts.path.endswith("_test")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--request-id", help="Run now: this request, even before it is due")
    which.add_argument("--due", action="store_true", help="every request whose next run has come")
    which.add_argument("--complete-import", metavar="RUN_ID",
                       help="Complete and Update the organizations a Data Feed import stored")
    parser.add_argument("--max-usd", type=float, default=None,
                        help="--complete-import: the whole import's spending limit")
    parser.add_argument("--started-by", default=None, help="the account that pressed Run now")
    parser.add_argument("--live", action="store_true", help="run for real (paid searches and reads)")
    parser.add_argument("--allow-shared-database", action="store_true")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(du.ROOT))
    from dotenv import load_dotenv

    load_dotenv(du.ROOT / ".env", override=False)    # API keys only; the caller's DATABASE_URL wins
    url = os.environ.get("DATABASE_URL", "")
    if args.live and not _local_test_database(url) and not args.allow_shared_database:
        print(json.dumps({"ok": False, "error": "A live run outside a local *_test database needs "
                                                "--allow-shared-database."}))
        return 2
    if args.complete_import:
        if not args.live or not args.max_usd:
            print(json.dumps({"ok": False, "error": "Complete and Update needs --live and --max-usd."}))
            return 2
        with du.connect() as conn:
            print(json.dumps(complete_import(conn, args.complete_import, max_usd=args.max_usd),
                             default=str))
        return 0
    with du.connect() as conn:
        with conn.cursor() as cur:
            rows = ([load_request(cur, args.request_id)] if args.request_id else due_requests(cur))
            plan = [{"request_id": str(r["request_id"]), "title": r["title"],
                     "mode": (r.get("scope") or {}).get("mode"),
                     "refused": refusal(cur, r, trigger="Manual" if args.request_id else "Scheduled")}
                    for r in rows]
        if not args.live:
            print(json.dumps({"ok": True, "live": False, "would_run": plan}, default=str))
            return 0
        results = []
        for item in plan:
            if item["refused"]:
                results.append({**item, "ok": False, "error": item["refused"]})
                continue
            try:
                results.append({**item, **run_request(
                    conn, item["request_id"], trigger="Manual" if args.request_id else "Scheduled",
                    started_by=args.started_by)})
            except RunRefused as exc:
                results.append({**item, "ok": False, "error": str(exc)})
    print(json.dumps({"ok": all(r.get("ok") for r in results) if results else True, "live": True,
                      "runs": results}, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
