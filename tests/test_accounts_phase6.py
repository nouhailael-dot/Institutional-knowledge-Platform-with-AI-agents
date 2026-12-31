"""Record deletion with 30-day retention and recovery (multi-user Compass, Phase 6).

The platform side: who may delete and restore, the confirmation, hiding a deleted
record from every active view at once, the Pending Deletion listing (Dashboard
card and page; separate from Review's Rejected), the deadline, refusal after it, two
people acting at once, the audit and ownership trail, and the scheduled cleanup.

The deletion table is migration 710's own compass section, applied to the
isolated local database GHUS_ACCOUNTS_TEST_DATABASE_URL. The backend's approved
writer is replaced by a stand-in with the same rules (the real writer, the purge
and the guards are tested in ghus-backend/tests/agent/test_record_deletion.py).
Expiry is simulated by back-dating a deletion. Nothing reaches Supabase.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.app as app_module
from backend import accounts_admin, accounts_routes
from backend.purge_scheduler import PurgeScheduler, purge_mode
from src.accounts.permissions import DEFAULT_ROLES, permission_for
from src.accounts.store import AccountsStore
from src.accounts.supabase_auth import AuthSettings, SupabaseAuth
from src.review import AdmissionBridgeError
from tests.accounts_fakes import JWT_SECRET, SERVICE_KEY, FakeGoTrue
from tests.test_accounts import _reset_schema

DB = os.environ.get("GHUS_ACCOUNTS_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB, reason="GHUS_ACCOUNTS_TEST_DATABASE_URL is required")
SITE = "http://testserver"
H = {"Origin": SITE}
PASSWORD = "a long passphrase for compass 7"
PG = (DB or "").replace("postgresql+psycopg://", "postgresql://")
MIGRATION_710 = (Path(__file__).resolve().parents[1] / "ghus-backend" / "migrations" / "proposed"
                 / "deferred" / "710_record_deletion_retention.sql")


def _sql(query, *params):
    with psycopg.connect(PG, autocommit=True) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else None


def _apply_710_compass_part() -> None:
    """Migration 710's compass section (table, indexes, guard), exactly as written. Its
    public part (the Architecture V2 guards, actor_read) needs the live-like schema
    and is tested on the backend's demo database."""
    body = MIGRATION_710.read_text(encoding="utf-8")
    start = body.index("CREATE TABLE compass.deleted_record")
    end = body.index("CREATE OR REPLACE FUNCTION public.ghus_guard_no_delete")
    with psycopg.connect(PG, autocommit=True) as conn:
        conn.execute(body[start:end])


class DeletionWriter:
    """Stand-in for decisions.delete_record / restore_record behind the admission bridge:
    the same table, the same rules, the account id the platform sends."""

    configured = True

    def __init__(self, names: dict[str, str]):
        self.names = names
        self.calls: list[dict] = []

    def apply(self, decision: dict) -> dict:
        self.calls.append(decision)
        user_id = str(uuid.UUID(decision["user_id"]))
        with psycopg.connect(PG, autocommit=True) as conn:
            if decision["decision_kind"] == "delete_record":
                entity_id = decision["entity_id"]
                try:
                    row = conn.execute("""
                        INSERT INTO compass.deleted_record (entity_type, entity_id, name, snapshot, reason,
                                                            deleted_by, purge_after)
                        VALUES (%s, %s::uuid, %s, %s::jsonb, %s, %s::uuid, now() + interval '30 days')
                        RETURNING deletion_id::text, deleted_at, purge_after
                    """, (decision["entity_type"], entity_id, self.names.get(entity_id, "Record"),
                          json.dumps({"row": {"country": "United States", "website": "https://lab.example.test"},
                                      "links": {"actor_fact.actor_id": 4, "hub_actor.actor_id": 1}}),
                          decision.get("reason") or None, user_id)).fetchone()
                except psycopg.errors.UniqueViolation as exc:
                    raise AdmissionBridgeError("GHUS rejected the decision; no local final decision was recorded. "
                                               "Already deleted; it can be restored from Review Results.") from exc
                return {"decision_kind": "delete_record", "status": "applied", "written": True,
                        "deletion_id": row[0], "name": self.names.get(entity_id, "Record"),
                        "deleted_at": str(row[1]), "purge_after": str(row[2])}
            row = conn.execute("""
                UPDATE compass.deleted_record SET restored_at = now(), restored_by = %s::uuid
                 WHERE deletion_id = %s::uuid AND restored_at IS NULL AND purged_at IS NULL
                   AND purge_after > now()
             RETURNING entity_type, entity_id::text, name
            """, (user_id, decision["deletion_id"])).fetchone()
            if row is None:
                raise AdmissionBridgeError("GHUS rejected the decision; no local final decision was recorded. "
                                           "The 30 days are over (or it was already restored).")
            return {"decision_kind": "restore_record", "status": "applied", "written": True,
                    "deletion_id": decision["deletion_id"], "entity_type": row[0], "entity_id": row[1],
                    "name": row[2]}


@pytest.fixture
def world(monkeypatch):
    _reset_schema(DB)
    _apply_710_compass_part()
    gotrue = FakeGoTrue()
    store = AccountsStore(DB)
    accounts_routes.configure(
        auth=SupabaseAuth(AuthSettings(url="https://auth.example.test", anon_key="anon-test-key",
                                       service_role_key=SERVICE_KEY, jwt_secret=JWT_SECRET),
                          transport=gotrue.transport()),
        store=store)
    ids = {name: str(uuid.uuid4()) for name in ("Water Lab", "Delta Summit", "Ada Byron", "Desert Hub")}
    names = {v: k for k, v in ids.items()}
    writer = DeletionWriter(names)
    monkeypatch.setattr(app_module, "review_admission_bridge", lambda: writer)
    monkeypatch.setattr(app_module.browse, "load_actors", lambda: [
        {"id": ids["Water Lab"], "name": "Water Lab", "hubs": [], "status": "verified"}])
    monkeypatch.setattr(app_module.browse, "load_events", lambda: [
        {"id": ids["Delta Summit"], "name": "Delta Summit", "event_type": "conference"}])
    monkeypatch.setattr(app_module.browse, "load_people", lambda: [
        {"id": ids["Ada Byron"], "name": "Ada Byron", "topics": [], "states": [], "organizations": []}])
    monkeypatch.setattr(app_module.browse, "load_hubs", lambda: [{"hub_id": ids["Desert Hub"], "name": "Desert Hub"}])
    monkeypatch.setattr(app_module.browse, "hub_columns", lambda: ["hub_id", "name"])
    monkeypatch.setattr(app_module.browse, "actor_filter_options", lambda rows: {})
    monkeypatch.setattr(app_module.browse, "people_filter_options", lambda rows: {})
    monkeypatch.setattr(app_module, "_sectors_by_hub", lambda: {})
    for cached in (app_module._actors, app_module._events, app_module._people, app_module._hubs):
        cached.cache_clear()
    app = FastAPI()
    app.include_router(accounts_routes.router)
    app.include_router(accounts_admin.router)
    for method, path, handler in [
        ("POST", "/api/browse/{kind}/{record_id}/delete", app_module.directory_delete),
        ("GET", "/api/review/deleted", app_module.review_deleted),
        ("POST", "/api/review/deleted/{deletion_id}/restore", app_module.review_restore_deleted),
        ("GET", "/api/browse/actors", app_module.browse_actors),
        ("GET", "/api/browse/actors/{actor_id}/profile", app_module.browse_actor_profile),
        ("GET", "/api/browse/events", app_module.browse_events),
        ("GET", "/api/browse/people", app_module.browse_people),
        ("GET", "/api/browse/hubs", app_module.browse_hubs),
    ]:
        app.add_api_route(path, handler, methods=[method])
    app.middleware("http")(accounts_routes.require_account)
    yield SimpleNamespace(app=app, gotrue=gotrue, store=store, ids=ids, writer=writer)
    accounts_routes.configure()
    for cached in (app_module._actors, app_module._events, app_module._people, app_module._hubs):
        cached.cache_clear()


def _member(world, role="editor", name=None) -> dict:
    email = f"{uuid.uuid4().hex[:10]}@example.test"
    uid = world.gotrue.add_user(email, PASSWORD)
    _sql("INSERT INTO auth.users (id, email) VALUES (%s, %s)", uid, email)
    name = name or f"Synthetic {role} {email[:4]}"
    _sql("INSERT INTO compass.user_profile (user_id, email, full_name, role_code, status) "
         "VALUES (%s, %s, %s, %s, 'active')", uid, email, name, role)
    return {"id": uid, "email": email, "name": name}


def _client(world, person) -> TestClient:
    client = TestClient(world.app, base_url=SITE)
    assert client.post("/api/auth/login", json={"email": person["email"], "password": PASSWORD},
                       headers=H).status_code == 200
    return client


def _delete(client, kind, record_id, reason="", confirm=True):
    return client.post(f"/api/browse/{kind}/{record_id}/delete", json={"reason": reason, "confirm": confirm},
                       headers=H)


def _restore(client, deletion_id, confirm=True):
    return client.post(f"/api/review/deleted/{deletion_id}/restore", json={"confirm": confirm}, headers=H)


# ------------------------------------------------------------------ permissions
# ------------------------------------------------------------------ hiding
def test_the_database_refuses_a_restore_after_the_deadline_and_any_rewrite(world):
    deleter = _member(world)
    deletion_id = _sql("""
        INSERT INTO compass.deleted_record (entity_type, entity_id, name, snapshot, deleted_by, deleted_at, purge_after)
        VALUES ('event', %s::uuid, 'Delta Summit', '{}'::jsonb, %s::uuid, now() - interval '40 days',
                now() - interval '10 days') RETURNING deletion_id::text
    """, world.ids["Delta Summit"], deleter["id"])[0][0]
    with pytest.raises(psycopg.errors.CheckViolation):
        _sql("UPDATE compass.deleted_record SET restored_at = now(), restored_by = %s::uuid WHERE deletion_id = %s",
             deleter["id"], deletion_id)
    with pytest.raises(psycopg.errors.RaiseException):
        _sql("UPDATE compass.deleted_record SET purge_after = now() + interval '60 days' WHERE deletion_id = %s",
             deletion_id)
    with pytest.raises(psycopg.errors.RaiseException):
        _sql("DELETE FROM compass.deleted_record WHERE deletion_id = %s", deletion_id)
    with pytest.raises(psycopg.errors.CheckViolation):           # a deadline shorter than 30 days
        _sql("INSERT INTO compass.deleted_record (entity_type, entity_id, name, snapshot, deleted_by, purge_after) "
             "VALUES ('hub', %s::uuid, 'Desert Hub', '{}'::jsonb, %s::uuid, now() + interval '5 days')",
             world.ids["Desert Hub"], deleter["id"])


# ------------------------------------------------------------------ concurrency
# ------------------------------------------------------------------ scheduled cleanup
class FakeBackend:
    def __init__(self, configured=True):
        self.configured = configured
        self.database_url = "postgresql://ghus_test@127.0.0.1:55432/ghus_v2_demo_test"
        self.project_root = Path("ghus-backend")
        self.python_executable = "python"


def _runner(report, calls):
    def run(command, **kwargs):
        calls.append({"command": command, "env": kwargs["env"]})
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(report), stderr="")
    return run


def test_cleanup_is_off_by_default_and_runs_dry_unless_live(world, monkeypatch):
    monkeypatch.delenv("GHUS_PURGE_MODE", raising=False)
    assert purge_mode() == "off"
    monkeypatch.setenv("GHUS_PURGE_MODE", "sometimes")
    assert purge_mode() == "off"                                   # unknown values never purge
    assert app_module._start_purge_scheduler() is None              # never started when off

    calls = []
    off = PurgeScheduler(bridge=FakeBackend(), store=world.store, mode="off", run_command=_runner({}, calls))
    assert off.run_once() == {"skipped": "GHUS_PURGE_MODE is off"} and calls == [] and off.start() is False

    monkeypatch.setenv("REVIEW_ADMISSION_WRITES_ENABLED", "true")  # a dry run must not inherit it
    report = {"live": False, "due": 1, "outcomes": {"would_purge": 1},
              "results": [{"deletion_id": "d1", "entity_type": "actor", "entity_id": "a1", "outcome": "would_purge",
                           "rows": {"actor": 1}}]}
    dry = PurgeScheduler(bridge=FakeBackend(), store=world.store, mode="dry-run", run_command=_runner(report, calls))
    assert dry.run_once()["outcomes"] == {"would_purge": 1}
    assert calls[-1]["command"][-1] == "agents.review.purge"
    assert "REVIEW_ADMISSION_WRITES_ENABLED" not in calls[-1]["env"]

    live = PurgeScheduler(bridge=FakeBackend(), store=world.store, mode="live",
                          run_command=_runner({**report, "live": True, "outcomes": {"purged": 1}}, calls))
    live.run_once()
    assert calls[-1]["command"][-1] == "--live" and calls[-1]["env"]["REVIEW_ADMISSION_WRITES_ENABLED"] == "true"
    audits = _sql("SELECT user_label, detail->>'mode', detail->'outcomes' FROM compass.audit_event "
                  "WHERE action = 'cleanup.purge' ORDER BY audit_id")
    assert audits == [("Scheduled cleanup", "dry-run", {"would_purge": 1}),
                      ("Scheduled cleanup", "live", {"purged": 1})]


def test_cleanup_failures_are_recorded_and_never_raise(world):
    def broken(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="Traceback...\nOperationalError: timeout")
    scheduler = PurgeScheduler(bridge=FakeBackend(), store=world.store, mode="live", run_command=broken)
    assert "OperationalError" in scheduler.run_once()["error"]

    def missing(command, **kwargs):
        raise FileNotFoundError("python")
    assert "FileNotFoundError" in PurgeScheduler(bridge=FakeBackend(), store=world.store, mode="live",
                                                 run_command=missing).run_once()["error"]
    assert "not configured" in PurgeScheduler(bridge=FakeBackend(configured=False), store=world.store,
                                              mode="live").run_once()["error"]
    errors = _sql("SELECT detail->>'error' FROM compass.audit_event WHERE action = 'cleanup.purge'")
    assert len(errors) == 3 and all(e[0] for e in errors)


def test_the_cleanup_timer_runs_on_the_server_not_in_a_browser(world):
    ran = threading.Event()
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        ran.set()
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps({"live": False, "due": 0,
                                                                          "outcomes": {}, "results": []}), stderr="")
    scheduler = PurgeScheduler(bridge=FakeBackend(), store=world.store, mode="dry-run", run_command=run,
                               interval_hours=24, first_delay_minutes=0)
    assert scheduler.start() is True and scheduler.start() is False      # one timer per server
    assert ran.wait(5)
    scheduler.stop()
    scheduler._thread.join(5)                                         # its audit entry is written
    assert not scheduler._thread.is_alive()
    assert len(calls) == 1


# ------------------------------------------------------------------ isolation
def test_these_tests_never_touch_production(world):
    assert re.search(r"@(127\.0\.0\.1|localhost):\d+/\w+_test$", PG), "local *_test database only"
    assert "supabase" not in PG.lower()
    assert isinstance(world.writer, DeletionWriter)
