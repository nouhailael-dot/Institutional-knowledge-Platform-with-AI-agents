"""Monitor's requests on the new database (schema ``directory``, 10 Dec 2026).

Both kinds of Monitor request are rows of ``directory.request`` with kind "Update request"
(the only request kind the new database has for them), told apart by ``scope.mode``:

    find    "Find New Records": search for organizations, events or people in a scope.
    update  "Update Existing Records": re-read chosen organizations, or a group of them.

What the old table kept as its own columns is kept where the new one has a place: the
title, the owner (the account that asked), the cadence, the end date, the spend ceiling
per run (``budget_usd``), the next run (``next_due_at``) and the status. Everything else
the request asked for - its sectors, place, focus words, the organizations, the update
options, its start date and the email for results - is kept in ``scope``, exactly as
asked: a run reads only that scope.

Status: Active, Paused or Ended. A cancelled request is Ended with ``scope.ended`` =
"cancelled"; one past its end date is shown as expired. The page keeps its old words
(active, paused, cancelled, expired), and the scheduling rules are the old ones
(``subscriptions.Subscription``: next run, why it is not running).

Runs are ``directory.run`` rows of the request, and what a run found is its ``run_item``
rows; both are read here in the shape the Monitor page already shows. Nothing here reads
a page or calls a model, and nothing writes a record: only request rows.
"""
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from agents.collection.subscriptions import (
    ACTIVE,
    ACTOR_UPDATES,
    CANCELLED,
    DISCOVERY_PAGE,
    EXPIRED,
    PAUSED,
    Subscription,
    SubscriptionError,
)

KIND = "Update request"
FIND, UPDATE = "find", "update"
MODES = (FIND, UPDATE)
VIA = {FIND: DISCOVERY_PAGE, UPDATE: ACTOR_UPDATES}
# A run still marked Running after this long stopped answering (as on the old tables).
STALLED_AFTER = timedelta(hours=3)
TRANSITIONS = {"pause": {"Active": "Paused"}, "resume": {"Paused": "Active"},
               "cancel": {"Active": "Ended", "Paused": "Ended"}}
ENTITY_RECORD = {"actor": "organization", "event": "event", "person": "person"}
STRENGTH_BAND = {"Strong": "auto_high", "Moderate": "review"}
RUN_STATUS = {"Finished": "succeeded", "Failed": "failed", "Stopped": "attention",
              "Waiting for budget": "attention", "Running": "running"}
# The run_item outcomes that are not a finding (the page lists them as excluded).
EXCLUDED = ("Duplicate", "Rejected", "Withdrawn")


def _today() -> date:
    return datetime.now(UTC).date()


def _date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def page_status(row: dict, today: date | None = None) -> str:
    """The old words: active, paused, cancelled or expired."""
    today = today or _today()
    if row["status"] == "Ended":
        return CANCELLED if (row.get("scope") or {}).get("ended") == CANCELLED else EXPIRED
    if _date(row.get("end_date")) and _date(row["end_date"]) < today:
        return EXPIRED
    return PAUSED if row["status"] == "Paused" else ACTIVE


def subscription_of(row: dict, today: date | None = None) -> Subscription:
    """The request as the old scheduling rules see it (next run, why it waits)."""
    scope = row.get("scope") or {}
    start = _date(scope.get("start_date")) or _date(row.get("created_at")) or _today()
    end = _date(row.get("end_date")) or start
    status = page_status(row, today)
    return Subscription(
        subscription_id=str(row["request_id"]), start_date=start, end_date=max(end, start),
        cadence=str(row.get("cadence") or "once"), requested_via=VIA[scope.get("mode", FIND)],
        status=status, last_run_at=_date(row.get("last_run_at")),
        title=row.get("title") or "request",
        sector_codes=tuple(scope.get("sector_codes") or ()),
        topic_ids=tuple(scope.get("topic_ids") or ()),
        focus_terms=tuple(scope.get("focus_terms") or ()),
        state_code=scope.get("state_code"), region_code=scope.get("region_code"),
        city=scope.get("city"), actor_ids=tuple(scope.get("actor_ids") or ()),
        requested_by=scope.get("requested_by"),
        max_new_actors_per_run=int(scope.get("max_new_actors_per_run") or 10),
        update_options=dict(scope.get("update_options") or {}),
        max_usd_per_run=float(row["budget_usd"]) if row.get("budget_usd") is not None else None,
        discovery_entity=str(scope.get("discovery_entity") or "actor"),
        discovery_options=dict(scope.get("discovery_options") or {}))


def _due_at(day: date | None) -> datetime | None:
    return datetime(day.year, day.month, day.day, tzinfo=UTC) if day else None


# ------------------------------------------------------------------ writes

def create(cur, *, mode: str, title: str, owner: str | None, scope: dict, cadence: str,
           start_date: date, end_date: date, budget_usd: float | None = None,
           live: bool = False) -> dict:
    """Save a request (live), or say what would be saved. Its first run is due on its start."""
    from psycopg.types.json import Jsonb

    if mode not in MODES:
        raise SubscriptionError(f"unknown request mode {mode!r}")
    if not title.strip():
        raise SubscriptionError("a request needs a title")
    stored = {**scope, "mode": mode, "start_date": start_date.isoformat()}
    # Checked by the old rules before anything is written (scope, dates, cadence, ceiling).
    subscription_of({"request_id": "new", "scope": stored, "cadence": cadence,
                     "end_date": end_date, "budget_usd": budget_usd, "status": "Active",
                     "title": title})
    values = {"kind": KIND, "title": title[:160], "owner_user_id": owner, "scope": stored,
              "cadence": cadence, "next_due_at": _due_at(start_date),
              "end_date": end_date, "budget_usd": budget_usd, "status": "Active"}
    if not live:
        return {"live": False, "subscription_id": None, "values": values}
    cur.execute(
        "INSERT INTO directory.request (kind, title, owner_user_id, scope, cadence, next_due_at, "
        "end_date, budget_usd, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Active') "
        "RETURNING request_id::text AS request_id",
        (KIND, values["title"], owner, Jsonb(stored), cadence, values["next_due_at"], end_date,
         budget_usd))
    return {"live": True, "subscription_id": cur.fetchone()["request_id"], "values": values}


def _mine(cur, request_id: str, mode: str, owner: str | None) -> dict:
    """The request, locked; refused when it is another kind or another person's."""
    cur.execute("SELECT q.*, (SELECT max(u.started_at) FROM directory.run u "
                "WHERE u.request_id = q.request_id) AS last_run_at "
                "FROM directory.request q WHERE q.request_id::text = %s AND q.kind = %s "
                "AND q.scope->>'mode' = %s FOR UPDATE OF q", (str(request_id), KIND, mode))
    row = cur.fetchone()
    if row is None:
        raise SubscriptionError(f"no request {request_id}")
    if owner and row.get("owner_user_id") and str(row["owner_user_id"]) != str(owner):
        # Personal pages (23 Nov 2026): a request is changed only by the person who asked.
        raise SubscriptionError(f"no request {request_id}")
    return row


def change_status(cur, request_id: str, action: str, *, mode: str, owner: str | None = None,
                  live: bool = False) -> dict:
    """Pause, resume or cancel. Refuses a change the current status does not allow."""
    from psycopg.types.json import Jsonb

    allowed = TRANSITIONS.get(action)
    if allowed is None:
        raise SubscriptionError(f"unknown action {action!r}; use pause, resume or cancel")
    row = _mine(cur, request_id, mode, owner)
    if page_status(row) == EXPIRED:
        raise SubscriptionError("an expired request cannot be changed")
    new = allowed.get(row["status"])
    if new is None:
        raise SubscriptionError(f"a {page_status(row)} request cannot be {action}d")
    scope = dict(row.get("scope") or {})
    if action == "cancel":
        scope["ended"] = CANCELLED
    due = None
    if new == "Active":
        due = _due_at(subscription_of({**row, "status": "Active"}).next_due(_today()))
    page = {"Active": ACTIVE, "Paused": PAUSED, "Ended": CANCELLED}[new]
    if not live:
        return {"live": False, "subscription_id": str(row["request_id"]), "status": page}
    cur.execute("UPDATE directory.request SET status = %s, scope = %s, next_due_at = %s, "
                "updated_at = now() WHERE request_id = %s",
                (new, Jsonb(scope), due, row["request_id"]))
    return {"live": True, "subscription_id": str(row["request_id"]), "status": page}


def set_end_date(cur, request_id: str, end_date: date, *, mode: str, max_days: int,
                 owner: str | None = None, live: bool = False) -> dict:
    """Extend or shorten an active or paused recurring request."""
    row = _mine(cur, request_id, mode, owner)
    if page_status(row) not in (ACTIVE, PAUSED):
        raise SubscriptionError(f"a {page_status(row)} request is read-only")
    if (row.get("cadence") or "once") == "once":
        raise SubscriptionError("a one-time request has no monitoring period to change")
    start = subscription_of(row).start_date
    if end_date < start:
        raise SubscriptionError("the end date is before the request starts")
    if end_date < _today():
        raise SubscriptionError("the end date is in the past")
    if (end_date - start).days > max_days:
        raise SubscriptionError(f"a request may run for at most {max_days} days from its start")
    due = None
    if row["status"] == "Active":
        due = _due_at(subscription_of({**row, "end_date": end_date}).next_due(_today()))
    if live:
        cur.execute("UPDATE directory.request SET end_date = %s, next_due_at = %s, "
                    "updated_at = now() WHERE request_id = %s", (end_date, due, row["request_id"]))
    return {"live": live, "subscription_id": str(row["request_id"]),
            "end_date": end_date.isoformat()}


# ------------------------------------------------------------------ reads

def load(cur, mode: str) -> list[dict]:
    """Every request of one kind, newest first, with when it last ran."""
    cur.execute("SELECT q.*, (SELECT max(u.started_at) FROM directory.run u "
                "WHERE u.request_id = q.request_id) AS last_run_at "
                "FROM directory.request q WHERE q.kind = %s AND q.scope->>'mode' = %s "
                "ORDER BY q.created_at DESC", (KIND, mode))
    return list(cur.fetchall())


def runs_for(cur, request_ids, *, limit: int = 20) -> dict[str, list[dict]]:
    """Each request's runs, newest first, in the page's shape (one query for all)."""
    ids = [str(i) for i in request_ids if i]
    if not ids:
        return {}
    cur.execute(
        "SELECT * FROM (SELECT u.*, row_number() OVER (PARTITION BY u.request_id "
        "ORDER BY u.started_at DESC) AS position FROM directory.run u "
        "WHERE u.request_id::text = ANY(%s)) ranked WHERE position <= %s "
        "ORDER BY started_at DESC", (ids, limit))
    now = datetime.now(UTC)
    out: dict[str, list[dict]] = {i: [] for i in ids}
    for row in cur.fetchall():
        counts, state = row.get("counts") or {}, row.get("state") or {}
        ended = row.get("finished_at") or now
        running = row["status"] == "Running"
        out[str(row["request_id"])].append({
            "collection_run_id": str(row["run_id"]), "search_run_id": str(row["run_id"]),
            "status": RUN_STATUS.get(row["status"], str(row["status"]).lower()),
            "dry_run": False, "started_at": row["started_at"], "finished_at": row["finished_at"],
            "found_count": int(counts.get("found") or 0),
            "deduplicated_count": int(counts.get("duplicates") or 0),
            # Every organization a run keeps waits in Review: none is staged on its own.
            "staged_count": 0,
            "review_item_count": int(counts.get("review_items") or 0),
            "status_reason": row.get("error") or state.get("stopped"),
            "spent_usd": float(row.get("cost_usd") or 0),
            "actor_results": state.get("actor_results"), "stopped": state.get("stopped"),
            "stalled": bool(running and now - row["started_at"] > STALLED_AFTER),
            "interrupted": False, "trigger": row.get("trigger"),
            "elapsed_seconds": int((ended - row["started_at"]).total_seconds())})
    return out


_RESULT_SQL = """
SELECT i.run_item_id::text AS run_item_id, i.run_id::text AS search_run_id, i.record_type,
       i.payload, i.why_matched, i.match_strength, i.scores, i.outcome, i.outcome_note,
       i.saved_record_id::text AS saved_record_id, i.created_at,
       (SELECT c.review_item_id::text FROM directory.review_item c
         WHERE c.run_item_id = i.run_item_id ORDER BY c.created_at DESC LIMIT 1) AS review_item_id
  FROM directory.run_item i WHERE i.run_id::text = ANY(%s)
 ORDER BY (i.match_strength = 'Strong') DESC NULLS LAST, (i.scores->>'fit')::float DESC NULLS LAST,
          i.created_at
"""


def items_for(cur, run_ids) -> list[dict]:
    ids = [str(i) for i in dict.fromkeys(run_ids) if i]
    if not ids:
        return []
    cur.execute(_RESULT_SQL, (ids,))
    return list(cur.fetchall())


def _result(row: dict) -> dict:
    """A run_item as the page's result row (the old search_candidate keys)."""
    p, scores = row.get("payload") or {}, row.get("scores") or {}
    return {
        "candidate_id": row.get("review_item_id") or row["run_item_id"],
        "run_item_id": row["run_item_id"], "search_run_id": row["search_run_id"],
        "url": p.get("url") or p.get("website"), "name": p.get("name") or p.get("title"),
        "website": p.get("website") or p.get("public_profile_url"),
        "description": p.get("description"), "fit_score": scores.get("fit"),
        "score_band": STRENGTH_BAND.get(row.get("match_strength") or "", None),
        "city": p.get("city"), "state": p.get("state"), "country": p.get("country"),
        "category": p.get("category"), "focus": p.get("primary_technical_focus"),
        "activities": p.get("recent_activity"), "funding": p.get("funding_signal"),
        "why_matched": row.get("why_matched"), "start_date": p.get("start_date"),
        "end_date": p.get("end_date"), "event_type": p.get("event_type"),
        "role": p.get("role"), "affiliation": p.get("affiliation"),
        "completeness": scores.get("completeness"), "priority": scores.get("priority"),
        "verified_by_compass": False, "triage_reason": row.get("outcome_note"),
        "outcome": row.get("outcome"), "saved_record_id": row.get("saved_record_id"),
        "created_at": row.get("created_at")}


def results_from(items: list[dict], run_ids, *, entity: str = "actor",
                 limit: int = 50) -> list[dict]:
    """What a request's runs found: matched items not set aside, Strong first."""
    runs, kind = {str(i) for i in run_ids if i}, ENTITY_RECORD.get(entity, "organization")
    rows = [r for r in items if r["search_run_id"] in runs and r["record_type"] == kind
            and r.get("match_strength") and r.get("outcome") not in EXCLUDED]
    return [_result(r) for r in rows[:limit]]


def exclusions_from(items: list[dict], run_ids, *, entity: str = "actor",
                    limit: int = 300) -> list[dict]:
    """What the runs looked at and set aside, with the reason (already in the Directory...)."""
    runs, kind = {str(i) for i in run_ids if i}, ENTITY_RECORD.get(entity, "organization")
    rows = [r for r in items if r["search_run_id"] in runs and r["record_type"] == kind
            and (not r.get("match_strength") or r.get("outcome") in EXCLUDED)]
    out = []
    for r in rows[:limit]:
        full = _result(r)
        out.append({"url": full["url"], "name": full["name"], "score_band": full["score_band"],
                    "fit_score": full["fit_score"],
                    "triage_verdict": "duplicate" if r.get("outcome") == "Duplicate" else "rejected",
                    "outcome": r.get("outcome"),
                    "triage_reason": r.get("outcome_note")})
    return out


def listed(row: dict, runs: list[dict], today: date | None = None) -> dict:
    """The request as the page lists it (the old row's keys)."""
    today = today or _today()
    scope = row.get("scope") or {}
    item = {
        "subscription_id": str(row["request_id"]), "request_id": str(row["request_id"]),
        "title": row.get("title"), "status": page_status(row, today),
        "cadence": row.get("cadence"), "start_date": scope.get("start_date"),
        "end_date": row["end_date"].isoformat() if row.get("end_date") else None,
        "created_at": row.get("created_at"), "last_run_at": row.get("last_run_at"),
        "next_due_at": row.get("next_due_at"),
        "owner_user_id": str(row["owner_user_id"]) if row.get("owner_user_id") else None,
        "requested_by": scope.get("requested_by"), "requested_via": VIA[scope.get("mode", FIND)],
        "sector_codes": list(scope.get("sector_codes") or []),
        "topic_ids": list(scope.get("topic_ids") or []),
        "focus_terms": list(scope.get("focus_terms") or []),
        "region_code": scope.get("region_code"), "state_code": scope.get("state_code"),
        "city": scope.get("city"), "country": None,
        "max_new_actors_per_run": int(scope.get("max_new_actors_per_run") or 10),
        "discovery_entity": scope.get("discovery_entity") or "actor",
        "discovery_options": dict(scope.get("discovery_options") or {}),
        "actor_ids": list(scope.get("actor_ids") or []),
        "update_options": dict(scope.get("update_options") or {}),
        "max_usd_per_run": float(row["budget_usd"]) if row.get("budget_usd") is not None else None,
        "runs": runs}
    try:
        sub = subscription_of(row, today)
        item["next_run"] = sub.next_due(today)
        item["skip_reason"] = sub.skip_reason(today)
    except (SubscriptionError, ValueError) as exc:
        item["next_run"], item["skip_reason"] = None, f"invalid: {exc}"
    return item
