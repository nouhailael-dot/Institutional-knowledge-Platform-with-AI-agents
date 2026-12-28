"""Dashboard reads (GHUS Dashboard Design, 2026-11-02): read only, nothing invented."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from src import dashboard
from src.map_agent.run_store import MICRO, RunStore
from src.review.store import ReviewStore


class FakeCursor:
    def __init__(self, rows, cols):
        self.rows, self.description, self.executed = rows, [SimpleNamespace(name=c) for c in cols], []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_nobody_signed_in_has_no_activity_and_no_spending(monkeypatch):
    calls = []
    monkeypatch.setattr(dashboard, "_readonly", lambda: calls.append(1))
    assert dashboard.directory_activity(None) == []
    assert dashboard.my_spending(None)["total_usd"] == 0.0
    assert calls == []


def test_the_dashboard_reads_only():
    import re
    for sql in (dashboard._ACTIVITY_SQL, dashboard._MONTH_SQL, dashboard._BY_MONTH_SQL):
        assert not re.search(r"\b(INSERT|UPDATE|DELETE)\b", sql.upper())


def test_recent_maps_carry_type_and_spend(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite3")
    run_id = store.create()
    with store.connect() as db:
        db.execute("UPDATE runs SET plan=? WHERE id=?", (json.dumps({"map_type": "people"}), run_id))
        db.execute("INSERT INTO calls(id,run_id,stage,model,status,reserved,cost,pricing,started) "
                   "VALUES('c1',?,'plan','m','done',0,?,'{}',?)", (run_id, int(0.42 * MICRO), time.time()))
    [row] = store.recent()
    assert row["map_type"] == "people"
    assert abs(row["spent_usd"] - 0.42) < 1e-9


def test_pending_by_run_counts_listed_undecided_records(tmp_path):
    store = ReviewStore(tmp_path / "review.sqlite3")
    assert store.pending_by_run([]) == {}
    now = time.time()
    with store.connect() as db:
        for cid, run, status, folded in (("c1", "m1", "pending_review", None), ("c2", "m1", "pending_review", None),
                                         ("c3", "m1", "approved", None), ("c4", "m1", "pending_review", "set_aside:x"),
                                         ("c5", "m2", "pending_review", None)):
            db.execute("INSERT INTO review_candidate(candidate_id,source_run_id,source_index,entity_type,"
                       "display_name,original_payload,reviewed_payload,evidence,agent_metadata,duplicate_state,"
                       "status,created_at,folded_into) VALUES(?,?,?,'actor','N','{}','{}','[]','{}','none',?,?,?)",
                       (cid, run, cid, status, now, folded))
    assert store.pending_by_run(["m1", "m3"]) == {"m1": 2}


def test_directory_activity_is_the_accounts_never_a_typed_name(monkeypatch):
    from fastapi.testclient import TestClient

    from backend import app as app_module
    from src import dashboard

    seen = []
    monkeypatch.setattr(dashboard, "directory_activity",
                        lambda who, days=30: seen.append(who) or [{"name": "X"}])
    monkeypatch.delenv("COMPASS_LOCAL_TEST_USER_ID", raising=False)
    client = TestClient(app_module.app)
    body = client.get("/api/dashboard/directory-activity?reviewer=Someone&days=7").json()
    assert body == {"activity": [], "signed_in": False} and seen == []
    monkeypatch.setattr("src.identity.current_user_id", lambda: "11111111-2222-3333-4444-555555555555")
    body = client.get("/api/dashboard/directory-activity?reviewer=Someone&days=7").json()
    assert body["signed_in"] is True and seen == ["11111111-2222-3333-4444-555555555555"]
