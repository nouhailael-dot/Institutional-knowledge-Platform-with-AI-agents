"""Explore and Map's map store on the new database (8 Dec 2026, migration 009).

The same functions as run_store.RunStore (the local SQLite file), so the map agent and
the page work unchanged, with the maps kept in the database instead of a file Render
empties on every deploy:

    a map           request (what was asked) + run (the map: map_status, stage, budget,
                    state = result, conversation, plan, uploaded text)
    a people search a run linked to its map (parent_run_id)
    saved work      run_cache
    each paid call  usage: money held first (reserved_usd, status pending), then settled
    each card       run_item, kept in step with the map's result

Money is held and settled under a lock on the map's run row, so two calls can never
both spend the last of the budget, and an operation is never paid twice
(usage.operation_key is unique per run). Amounts are integer micro-dollars in the code,
as in RunStore, and exact USD (numeric) in the database.

The map's id is its run id written as 32 hex characters, as RunStore's ids are.
"""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from decimal import Decimal
from threading import Lock
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.db import connect_resilient
from src.map_agent.review import PARKED
from src.map_agent.run_store import (ACTIVE, DEFAULT_BUDGET, MAX_BUDGET, MICRO, UNKNOWN_CHARGE,
                                     BudgetStopped, MapStopped, RunStore)

# The map's 12 states -> run.status's plain five.
PLAIN_STATUS = {"planning": "Running", "running": "Running", "verifying": "Running",
                "done": "Finished", "error": "Failed", "budget_stopped": "Waiting for budget"}
KIND = "Explore and Map"
CARD_TYPES = {"actor": "organization", "event": "event", "person": "person"}


def _json(value):
    return Jsonb(value, dumps=lambda v: json.dumps(v, default=str))


def _usd(micro) -> Decimal | None:
    return None if micro is None else Decimal(int(micro)) / MICRO


def _micro(usd) -> int | None:
    return None if usd is None else int(round(Decimal(usd) * MICRO))


def _epoch(when) -> float | None:
    return None if when is None else when.timestamp()


def _id(run_id) -> str:
    try:
        return str(UUID(str(run_id)))
    except ValueError as exc:
        raise KeyError(run_id) from exc


def card_key(kind: str, card: dict) -> str:
    name = card.get("full_name") if kind == "person" else card.get("name")
    return "|".join((kind, " ".join(str(name or "").split()).casefold(),
                     str(card.get("website") or "").strip().casefold()))


class PgRunStore:
    """RunStore on the new database. ``namespace`` keeps test stores apart (None: all maps)."""

    MAX_IDLE = 4

    def __init__(self, conninfo: str | None = None, *, namespace: str | None = None):
        from src.db import psycopg_database_url
        self.conninfo = psycopg_database_url(conninfo or os.environ.get("DATABASE_URL"))
        self.namespace = namespace
        self.path = namespace                 # RunStore(store.path) in the tests
        self._idle: list[psycopg.Connection] = []
        self._lock = Lock()

    # ------------------------------------------------------------------ connections
    @contextmanager
    def _db(self):
        conn = None
        with self._lock:
            while self._idle and conn is None:
                c = self._idle.pop()
                conn = c if not c.closed and not c.broken else None
        if conn is None:
            # Through a DNS blip or a pooler's slow start, like every platform connection
            # (Saved Maps timed out once from this computer, 14 Dec 2026).
            conn = connect_resilient(self.conninfo, connect_timeout=15, row_factory=dict_row)
        try:
            with conn.transaction():
                yield conn.cursor()
        finally:
            ok = not conn.closed and not conn.broken and \
                conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
            with self._lock:
                if ok and len(self._idle) < self.MAX_IDLE:
                    self._idle.append(conn)
                    conn = None
            if conn is not None and not conn.closed:
                conn.close()

    @contextmanager
    def connect(self):
        """RunStore's raw SQLite connection: not offered here. The cost pages read the
        new usage table instead (their callers already leave map costs out on error)."""
        raise NotImplementedError("Maps are in the new database: read directory.usage.")
        yield  # pragma: no cover

    def _scope(self, alias="q") -> tuple[str, tuple]:
        if self.namespace is None:
            return "", ()
        return f" AND {alias}.scope->>'store' = %s", (self.namespace,)

    def _run(self, cur, run_id, *, lock=False) -> dict:
        scope, args = self._scope()
        cur.execute(
            "SELECT r.*, q.title, q.scope, q.owner_user_id, q.request_id AS q_id FROM directory.run r "
            "JOIN directory.request q ON q.request_id = r.request_id "
            f"WHERE r.run_id = %s AND q.kind = %s{scope}" + (" FOR UPDATE OF r" if lock else ""),
            (_id(run_id), KIND, *args))
        row = cur.fetchone()
        if row is None:
            raise KeyError(run_id)
        return row

    @staticmethod
    def _row(r) -> dict:
        """The run as RunStore's row: id, description, status, budget (micro)..."""
        state = r["state"] or {}
        description = state["description"] if "description" in state else \
            (r["scope"] or {}).get("description", r["title"])
        return {"id": r["run_id"].hex, "description": description, "status": r["map_status"],
                "stage": r["stage"], "error": r["error"], "budget": _micro(r["budget_usd"]),
                "cancelled": int(bool(r["cancelled"])), "created": _epoch(r["started_at"]),
                "updated": _epoch(r["updated_at"]), "result": state.get("result"),
                "messages": state.get("messages") or [], "plan": state.get("plan"),
                "doc_text": state.get("doc_text"), "attempt": r["attempt"]}

    def _set(self, cur, run_id, **fields):
        """Change run columns and state keys; map_status keeps status in step."""
        cols, state = {}, {}
        for k, v in fields.items():
            if k in ("result", "messages", "plan", "doc_text", "description"):
                state[k] = v
            else:
                cols[k] = v
        if "map_status" in cols:
            cols["status"] = PLAIN_STATUS.get(cols["map_status"], "Stopped")
            if cols["map_status"] in ("done", "error", "cancelled", "budget_stopped",
                                      "interrupted", "cost_unknown"):
                cols.setdefault("finished_at", "now")
        sets, args = ["updated_at = now()"], []
        for k, v in cols.items():
            if v == "now":
                sets.append(f"{k} = now()")
            else:
                sets.append(f"{k} = %s")
                args.append(v)
        if state:
            sets.append("state = state || %s")
            args.append(_json(state))
        cur.execute(f"UPDATE directory.run SET {', '.join(sets)} WHERE run_id = %s",
                    (*args, _id(run_id)))
        if "result" in state:
            self._sync_cards(cur, run_id, state["result"])

    def _calls(self, cur, run_id) -> list[dict]:
        cur.execute("SELECT usage_id, stage, model, status, reserved_usd, cost_usd, detail, pricing, "
                    "response, error, occurred_at, finished_at, operation_key FROM directory.usage "
                    "WHERE run_id = %s ORDER BY occurred_at, usage_id", (_id(run_id),))
        return [{"id": str(c["usage_id"]), "stage": c["stage"], "model": c["model"],
                 "status": c["status"], "reserved": _micro(c["reserved_usd"]),
                 "cost": _micro(c["cost_usd"]) if c["status"] == "complete" else None,
                 "usage": c["detail"], "pricing": c["pricing"], "response": c["response"],
                 "error": c["error"], "started": _epoch(c["occurred_at"]),
                 "finished": _epoch(c["finished_at"]), "operation_key": c["operation_key"]}
                for c in cur.fetchall()]

    def _cache(self, cur, run_id, key):
        cur.execute("SELECT value FROM directory.run_cache WHERE run_id = %s AND key = %s",
                    (_id(run_id), key))
        row = cur.fetchone()
        return row["value"] if row else None

    def _put_cache(self, cur, run_id, key, value):
        cur.execute("INSERT INTO directory.run_cache (run_id, key, value) VALUES (%s, %s, %s) "
                    "ON CONFLICT (run_id, key) DO UPDATE SET value = EXCLUDED.value",
                    (_id(run_id), key, _json(value)))

    # ---------------------------------------------------------------- the map's cards
    def _sync_cards(self, cur, run_id, result):
        """run_item keeps one row per card: what it is, why it matched, what saving did."""
        cards = {}
        for kind, group in ((result or {}).get("entities") or {}).items():
            if kind not in CARD_TYPES or not isinstance(group, list):
                continue
            for card in group:
                if isinstance(card, dict):
                    cards[card_key(kind, card)] = (kind, card)
        cur.execute("SELECT card_key, outcome, outcome_note, saved_record_id FROM directory.run_item "
                    "WHERE run_id = %s", (_id(run_id),))
        rows = cur.fetchall()
        have = {r["card_key"]: r["outcome"] for r in rows}
        settled = {r["card_key"]: r for r in rows
                   if r["outcome"] in ("Saved", "Updated existing", "Rejected")}
        for key, (kind, card) in cards.items():
            saved = card.get("_db_save") or {}
            record_id = saved.get("record_id") if saved.get("outcome") == "directory" else None
            if record_id:
                outcome = "Saved"
            elif saved.get("outcome") == "review" or "Review Results" in str(saved.get("reason") or ""):
                outcome = "Waiting in Review"
            elif card.get("_review") == "rejected":
                outcome = "Rejected"
            else:
                outcome = "Not saved"
            note = saved.get("reason") or (PARKED if card.get("_review") == PARKED else None)
            if outcome == "Waiting in Review" and key in settled:
                # Decided in Review Results since (9 Dec 2026): the map keeps that outcome.
                outcome, note = settled[key]["outcome"], settled[key]["outcome_note"]
                record_id = settled[key]["saved_record_id"]
            strength = str(card.get("match_strength") or "").strip().capitalize()
            values = (CARD_TYPES[kind], _json({k: v for k, v in card.items() if k != "_db_save"}),
                      card.get("match_explanation") or card.get("_why"),
                      strength if strength in ("Strong", "Moderate") else None,
                      card.get("_selected") not in (False, "False", "false"),
                      outcome, note, record_id)
            if key in have:
                cur.execute("UPDATE directory.run_item SET record_type = %s, payload = %s, why_matched = %s, "
                            "match_strength = %s, selected = %s, outcome = %s, outcome_note = %s, "
                            "saved_record_id = %s WHERE run_id = %s AND card_key = %s",
                            (*values, _id(run_id), key))
            else:
                cur.execute("INSERT INTO directory.run_item (record_type, payload, why_matched, match_strength, "
                            "selected, outcome, outcome_note, saved_record_id, run_id, card_key) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", (*values, _id(run_id), key))
        gone = [k for k, outcome in have.items() if k not in cards and outcome != "Saved"]
        if gone:
            cur.execute("DELETE FROM directory.run_item WHERE run_id = %s AND card_key = ANY(%s)",
                        (_id(run_id), gone))

    # -------------------------------------------------------------- RunStore's functions
    def create(self, description="", budget=DEFAULT_BUDGET):
        if type(budget) is not int or not 0 < budget <= DEFAULT_BUDGET:
            raise ValueError("Initial map budget must be positive integer micro-dollars and at most $2.")
        from src.identity import current_user_id
        owner = current_user_id()
        scope = {"description": description, **({"store": self.namespace} if self.namespace else {})}
        with self._db() as cur:
            cur.execute("INSERT INTO directory.request (kind, title, owner_user_id, scope, budget_usd) "
                        "VALUES (%s, %s, %s, %s, %s) RETURNING request_id",
                        (KIND, (description or "Untitled map")[:500], owner, _json(scope), _usd(budget)))
            request_id = cur.fetchone()["request_id"]
            cur.execute("INSERT INTO directory.run (request_id, status, map_status, stage, started_by, "
                        "budget_usd, state) VALUES (%s, 'Stopped', 'draft', 'Ready', %s, %s, %s) "
                        "RETURNING run_id", (request_id, owner, _usd(budget), _json({})))
            return cur.fetchone()["run_id"].hex

    _can_extend = staticmethod(RunStore._can_extend)
    _settled = staticmethod(RunStore._settled)
    _can_resume = classmethod(RunStore._can_resume.__func__)
    _can_reopen = classmethod(RunStore._can_reopen.__func__)

    def approve_extension(self, run_id):
        with self._db() as cur:
            row = self._row(self._run(cur, run_id, lock=True))
            if row["budget"] == MAX_BUDGET:
                return
            if not self._can_extend(row, self._calls(cur, run_id)):
                raise MapStopped("Budget cannot be extended while work or charges are unresolved, "
                                 "after a manual stop, or for a legacy budget.")
            self._put_cache(cur, run_id, "budget_approval",
                            {"previous_budget": row["budget"], "approved_budget": MAX_BUDGET,
                             "approved_at": time.time()})
            self._set(cur, run_id, budget_usd=_usd(MAX_BUDGET), budget_approved_usd=_usd(MAX_BUDGET))

    def update(self, run_id, **fields):
        allowed = {"description", "status", "stage", "error", "result", "messages", "plan", "doc_text"}
        if not fields.keys() <= allowed:
            raise ValueError("Unsupported run fields")
        if "status" in fields:
            fields["map_status"] = fields.pop("status")
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)
            if "description" in fields and r["parent_run_id"] is None:
                cur.execute("UPDATE directory.request SET title = %s, scope = scope || %s, "
                            "updated_at = now() WHERE request_id = %s",
                            ((fields["description"] or "Untitled map")[:500],
                             _json({"description": fields["description"]}), r["q_id"]))
                fields.pop("description")
            self._set(cur, run_id, **fields)

    def cached(self, run_id, key):
        with self._db() as cur:
            return self._cache(cur, run_id, key)

    def cache(self, run_id, key, value):
        with self._db() as cur:
            self._put_cache(cur, run_id, key, value)

    def checkpoint_workflow(self, run_id, state, result, attempt=None):
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)
            if attempt is not None and r["attempt"] != attempt:
                raise MapStopped("An older worker cannot overwrite continued research.")
            self._put_cache(cur, run_id, "workflow", state)
            self._set(cur, run_id, result=result)

    def operation(self, run_id, key):
        with self._db() as cur:
            cur.execute("SELECT status, cost_usd, response FROM directory.usage "
                        "WHERE run_id = %s AND operation_key = %s", (_id(run_id), key))
            row = cur.fetchone()
        if row is None:
            return None
        if row["status"] != "complete":
            raise MapStopped("This operation has unresolved usage; it will not be retried.")
        return row["response"]

    def edit_result(self, run_id, change):
        with self._db() as cur:
            row = self._row(self._run(cur, run_id, lock=True))
            if row["status"] in ACTIVE:
                raise MapStopped("Wait until the map has finished or been stopped.")
            result, workflow = change(row["result"], self._cache(cur, run_id, "workflow"))
            self._set(cur, run_id, result=result)
            if workflow is not None:
                self._put_cache(cur, run_id, "workflow", workflow)

    def parked_records(self):
        out = []
        for row in self._all_rows():
            for kind in ("actor", "person", "event"):
                for record in ((row["result"] or {}).get("entities") or {}).get(kind) or []:
                    if record.get("_review") == PARKED:
                        out.append((row["id"], row["description"], {**record, "_entity_type": kind}))
        return out

    def _all_rows(self, *, maps_only=False):
        scope, args = self._scope()
        with self._db() as cur:
            cur.execute("SELECT r.*, q.title, q.scope, q.owner_user_id, q.request_id AS q_id "
                        "FROM directory.run r JOIN directory.request q ON q.request_id = r.request_id "
                        f"WHERE q.kind = %s{scope}" + (" AND r.parent_run_id IS NULL" if maps_only else "")
                        + " ORDER BY r.started_at DESC", (KIND, *args))
            return [self._row(r) | {"_parent": r["parent_run_id"]} for r in cur.fetchall()]

    def reopen(self, run_id):
        with self._db() as cur:
            row = self._row(self._run(cur, run_id, lock=True))
            if not self._can_reopen(row, self._calls(cur, run_id), self._cache(cur, run_id, "workflow")):
                raise MapStopped("This map can't be reopened: a request may still be finishing, "
                                 "or its unfinished research can be continued instead.")
            if row["result"]:
                status = "done"
            elif (row["plan"] or {}).get("tasks"):
                status = "ready"
            else:
                status = "awaiting_reply" if row["messages"] else "draft"
            self._set(cur, run_id, cancelled=False, map_status=status, stage="Reopened", error=None)

    def resume(self, run_id):
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)
            row = self._row(r)
            needed = self._cache(cur, run_id, "required_allowance")
            if not self._can_resume(row, self._calls(cur, run_id), self._cache(cur, run_id, "workflow"),
                                    needed if needed is not None else 1):
                raise MapStopped("No safe unfinished research to continue. Check the budget and saved status.")
            self._set(cur, run_id, map_status="running", cancelled=False, attempt=r["attempt"] + 1,
                      stage="Continuing saved research", error=None, finished_at=None)

    def _decided_in_review(self, cur, run_id, result):
        """A card held for Review that a person has since decided there shows that
        decision (9 Dec 2026): saved to the Directory, or rejected. Read only."""
        cur.execute("SELECT card_key, outcome, outcome_note, saved_record_id FROM directory.run_item "
                    "WHERE run_id = %s AND outcome IN ('Saved', 'Updated existing', 'Rejected')",
                    (_id(run_id),))
        settled = {r["card_key"]: r for r in cur.fetchall()}
        if not settled:
            return result
        for kind, group in ((result or {}).get("entities") or {}).items():
            for card in group if kind in CARD_TYPES and isinstance(group, list) else []:
                saved = card.get("_db_save") if isinstance(card, dict) else None
                row = settled.get(card_key(kind, card)) if saved else None
                if not row or saved.get("outcome") == "directory" or \
                        "Review Results" not in str(saved.get("reason") or ""):
                    continue
                if row["outcome"] in ("Saved", "Updated existing"):
                    card["_db_save"] = {**saved, "outcome": "directory",
                                        "record_id": str(row["saved_record_id"]),
                                        "reason": "Decided in Review Results: "
                                                  + (row["outcome_note"] or "saved to the Directory.")}
                else:
                    card["_db_save"] = {**saved, "outcome": "not_saved",
                                        "reason": "Rejected in Review Results"
                                                  + (f": {row['outcome_note']}" if row["outcome_note"] else ".")}
        return result

    def get(self, run_id):
        with self._db() as cur:
            r = self._run(cur, run_id)
            out = self._row(r)
            out["result"] = self._decided_in_review(cur, run_id, out["result"])
            calls = self._calls(cur, run_id)
            workflow = self._cache(cur, run_id, "workflow")
            needed = self._cache(cur, run_id, "required_allowance")
        for c in calls:
            c.pop("response", None)
            c.pop("operation_key", None)
        spent = sum(c["cost"] or 0 for c in calls)
        held = sum(c["reserved"] for c in calls if c["status"] in ("pending", "unknown"))
        stages = {}
        for call in calls:
            call["estimated_usd"] = None if call["cost"] is None else call["cost"] / MICRO
            call["reserved_usd"] = call["reserved"] / MICRO
            call["duration_seconds"] = (call["finished"] - call["started"] if call["finished"] else None)
            stages[call["stage"]] = stages.get(call["stage"], 0) + (call["cost"] or 0) / MICRO
        out["cost"] = {"estimated_usd": spent / MICRO, "reserved_usd": held / MICRO,
                       "budget_usd": out["budget"] / MICRO,
                       "remaining_usd": max(0, out["budget"] - spent - held) / MICRO,
                       "usage_complete": not any(c["status"] == "unknown" for c in calls),
                       "can_extend": self._can_extend(out, calls),
                       "can_resume": self._can_resume(out, calls, workflow, needed if needed is not None else 1),
                       "can_reopen": self._can_reopen(out, calls, workflow),
                       "by_stage": stages, "calls": calls}
        return out

    def undecided(self, run_ids) -> dict:
        wanted = {str(i) for i in run_ids or []}
        counts = {}
        for row in self._all_rows():
            if row["id"] not in wanted:
                continue
            cards = [card for group in ((row["result"] or {}).get("entities") or {}).values()
                     if isinstance(group, list) for card in group if isinstance(card, dict)]
            waiting = sum(1 for card in cards if not card.get("_review")
                          and (card.get("_db_save") or {}).get("outcome") not in ("directory", "review"))
            if waiting:
                counts[row["id"]] = waiting
        return counts

    def recent(self):
        scope, args = self._scope()
        with self._db() as cur:
            cur.execute(
                "SELECT r.run_id, r.map_status, r.stage, r.started_at, r.updated_at, r.state, q.title, q.scope, "
                "r.state->'plan'->>'map_type' AS map_type, "
                "(SELECT COALESCE(sum(u.cost_usd) FILTER (WHERE u.status = 'complete'), 0) FROM directory.usage u "
                " WHERE u.run_id = r.run_id OR u.run_id IN (SELECT c.run_id FROM directory.run c "
                "  WHERE c.parent_run_id = r.run_id)) AS spent "
                "FROM directory.run r JOIN directory.request q ON q.request_id = r.request_id "
                f"WHERE q.kind = %s AND r.parent_run_id IS NULL{scope} ORDER BY r.started_at DESC LIMIT 200",
                (KIND, *args))
            rows = cur.fetchall()
        return [{"id": r["run_id"].hex,
                 "description": (r["scope"] or {}).get("description", r["title"]),
                 "status": r["map_status"], "stage": r["stage"], "created": _epoch(r["started_at"]),
                 "updated": _epoch(r["updated_at"]), "map_type": r["map_type"],
                 "spent_usd": float(r["spent"] or 0)} for r in rows]

    def create_people_task(self, parent_id, actor_key, request_key, description, plan):
        with self._db() as cur:
            parent = self._run(cur, parent_id, lock=True)
            cur.execute("SELECT run_id FROM directory.run WHERE parent_run_id = %s AND request_key = %s",
                        (parent["run_id"], request_key))
            prior = cur.fetchone()
            if prior:
                return prior["run_id"].hex, False
            cur.execute("SELECT 1 FROM directory.run WHERE parent_run_id = %s AND people_key = %s "
                        "AND map_status IN ('running', 'planning', 'verifying')", (parent["run_id"], actor_key))
            if cur.fetchone():
                raise MapStopped("A people search is already running for this organization.")
            cur.execute("INSERT INTO directory.run (request_id, status, map_status, stage, started_by, "
                        "budget_usd, parent_run_id, people_key, request_key, state) "
                        "VALUES (%s, 'Running', 'running', 'People search', %s, %s, %s, %s, %s, %s) "
                        "RETURNING run_id",
                        (parent["request_id"], parent["started_by"], _usd(3 * MICRO), parent["run_id"],
                         actor_key, request_key, _json({"description": description, "plan": plan})))
            return cur.fetchone()["run_id"].hex, True

    def people_tasks(self, parent_id, actor_key):
        with self._db() as cur:
            parent = self._run(cur, parent_id)
            cur.execute("SELECT run_id FROM directory.run WHERE parent_run_id = %s AND people_key = %s "
                        "ORDER BY started_at", (parent["run_id"], actor_key))
            ids = [r["run_id"].hex for r in cur.fetchall()]
        return [self.get(i) for i in ids]

    def claim(self, run_id, status, stage, expected):
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)
            if r["cancelled"] or r["map_status"] not in expected:
                raise MapStopped("This map is already active or stopped. Open its saved results.")
            self._set(cur, run_id, map_status=status, stage=stage, error=None, attempt=r["attempt"] + 1,
                      finished_at=None)

    def stop(self, run_id, status="cancelled", reason="Stopped by user. Results have been saved."):
        with self._db() as cur:
            self._run(cur, run_id, lock=True)
            self._set(cur, run_id, cancelled=True, map_status=status, stage="Stopped", error=reason)

    def check(self, run_id, attempt=None):
        row = self.get(run_id)
        if attempt is not None and row["attempt"] != attempt:
            raise MapStopped("This worker has been superseded by an explicit continuation.")
        if row["cancelled"] or row["status"] in ("interrupted", "cost_unknown", "budget_stopped"):
            raise MapStopped(row["error"] or "Map stopped.")

    def finish(self, run_id, status="done", error=None, attempt=None):
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)
            # A late response must not erase cancellation or an unknown charge.
            if r["cancelled"] or r["map_status"] not in ACTIVE or (attempt is not None and r["attempt"] != attempt):
                return
            self._set(cur, run_id, map_status=status, stage="Complete" if status == "done" else status,
                      error=error)

    def reserve(self, run_id, stage, model, amount, pricing, operation_key=None, attempt=None):
        if amount <= 0:
            raise ValueError("Reservation must be positive")
        denied = False
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)          # one reservation at a time per map
            if attempt is not None and r["attempt"] != attempt:
                raise MapStopped("An older worker cannot dispatch new paid calls.")
            if r["cancelled"] or r["map_status"] not in ACTIVE:
                raise MapStopped(r["error"] or "Map is not active.")
            cur.execute("SELECT COALESCE(sum(CASE WHEN status IN ('pending', 'unknown') THEN reserved_usd "
                        "ELSE cost_usd END), 0) AS used FROM directory.usage WHERE run_id = %s",
                        (r["run_id"],))
            used = _micro(cur.fetchone()["used"])
            if used + amount > _micro(r["budget_usd"]):
                self._put_cache(cur, run_id, "required_allowance", amount)
                self._set(cur, run_id, cancelled=True, map_status="budget_stopped", stage="Budget reached",
                          error="Remaining budget cannot cover the next call.")
                denied = True
            else:
                if operation_key:
                    cur.execute("SELECT 1 FROM directory.usage WHERE run_id = %s AND operation_key = %s",
                                (r["run_id"], operation_key))
                    if cur.fetchone():
                        raise MapStopped("Operation already recorded; duplicate dispatch blocked.")
                cur.execute("INSERT INTO directory.usage (user_id, run_id, kind, trigger, reference, status, "
                            "reserved_usd, stage, model, pricing, operation_key) "
                            "VALUES (%s, %s, %s, 'Manual', %s, 'pending', %s, %s, %s, %s, %s) RETURNING usage_id",
                            (r["started_by"], r["run_id"], KIND, r["run_id"].hex, _usd(amount), stage, model,
                             _json(pricing), operation_key))
                call_id = str(cur.fetchone()["usage_id"])
                self._set(cur, run_id, stage=stage)
        if denied:
            raise BudgetStopped("Remaining budget cannot cover the next call. Collected results are saved.")
        return call_id

    def settle(self, call_id, cost, usage, response, error=None):
        with self._db() as cur:
            cur.execute("SELECT * FROM directory.usage WHERE usage_id = %s FOR UPDATE", (int(call_id),))
            row = cur.fetchone()
            if row is None or row["status"] != "pending":
                return
            unknown = cost is None
            tokens = usage if isinstance(usage, dict) else {}
            cur.execute("UPDATE directory.usage SET status = %s, cost_usd = %s, detail = %s, response = %s, "
                        "error = %s, finished_at = now(), input_tokens = %s, output_tokens = %s "
                        "WHERE usage_id = %s",
                        ("unknown" if unknown else "complete", _usd(cost) or 0, _json(usage), _json(response),
                         error, tokens.get("input_tokens"), tokens.get("output_tokens"), row["usage_id"]))
            if error == "Cancelled before dispatch":
                cur.execute("UPDATE directory.usage SET operation_key = NULL WHERE usage_id = %s", (row["usage_id"],))
            if unknown or cost > _micro(row["reserved_usd"]):
                self._set(cur, row["run_id"], cancelled=True, stage="Stopped",
                          map_status="cost_unknown" if unknown else "budget_stopped",
                          error=UNKNOWN_CHARGE if unknown else
                          "Usage exceeded its reserved allowance; further calls are blocked.")

    def settle_unknown(self, run_id) -> float:
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)
            if r["map_status"] in ACTIVE and not r["cancelled"]:
                raise MapStopped("This map is still working; wait for it to finish or stop.")
            cur.execute("UPDATE directory.usage SET status = 'complete', cost_usd = reserved_usd, "
                        "error = trim(coalesce(error, '') || ' (counted at its reserved maximum)') "
                        "WHERE run_id = %s AND status = 'unknown' RETURNING reserved_usd", (r["run_id"],))
            counted = sum(_micro(x["reserved_usd"]) for x in cur.fetchall())
            if r["map_status"] in ("cost_unknown", "interrupted"):
                self._set(cur, run_id, map_status="cancelled", cancelled=True, stage="Stopped",
                          error="A step's cost was counted at its maximum. Continue or reopen the map to go on.")
        return counted / MICRO

    def recover(self):
        scope, args = self._scope()
        with self._db() as cur:
            cur.execute("UPDATE directory.usage u SET status = 'unknown', finished_at = now(), "
                        "error = 'Server restarted before usage was saved' FROM directory.run r "
                        "JOIN directory.request q ON q.request_id = r.request_id "
                        f"WHERE u.run_id = r.run_id AND u.status = 'pending' AND q.kind = %s{scope}",
                        (KIND, *args))
            cur.execute("UPDATE directory.run r SET map_status = 'interrupted', status = 'Stopped', "
                        "stage = 'Interrupted', cancelled = true, updated_at = now(), finished_at = now(), "
                        "error = 'Server restarted. Saved results are available; no paid work was resumed.' "
                        "FROM directory.request q WHERE q.request_id = r.request_id AND q.kind = %s"
                        f"{scope} AND r.map_status IN ('planning', 'running', 'verifying')", (KIND, *args))

    def _checkpoint(self, run_id, attempt, result):
        """RunContext.checkpoint: save returned evidence even after Stop was pressed."""
        with self._db() as cur:
            r = self._run(cur, run_id, lock=True)
            if r["attempt"] == attempt:
                self._set(cur, run_id, result=result)
