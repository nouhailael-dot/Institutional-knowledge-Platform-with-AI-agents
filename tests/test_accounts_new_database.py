"""Individual accounts on the new database (31 Dec 2026): the real app, its real sign-in
middleware and routes, on the ``directory`` tables. Only Supabase Auth is a stand-in
(tests/accounts_fakes.py). Synthetic people on a throwaway local database
(WRITER_TEST_DATABASE_URL) only; nothing reaches Supabase.

Written when the accounts moved from the live platform's ``compass`` tables, and replaces the
tests of Delete, Restore and owners that ran on those.
"""
from __future__ import annotations

import io
import json
import os
import threading
import uuid
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.app as app_module
from backend import accounts_admin, accounts_routes
from src.accounts import usage
from src.accounts.directory_store import DirectoryAccountsStore
from src.accounts.permissions import DEFAULT_ROLES
from src.accounts.supabase_auth import AuthSettings, SupabaseAuth
from tests.accounts_fakes import JWT_SECRET, SERVICE_KEY, FakeGoTrue
from writer import Who
from writer import agent as wa
from writer import save as ws

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="WRITER_TEST_DATABASE_URL is not set")
SITE = "http://testserver"
H = {"Origin": SITE}
PASSWORD = "a long passphrase for compass 7"


def sql(query, *params):
    with psycopg.connect(URL, autocommit=True) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else None


@pytest.fixture
def world(monkeypatch):
    if "supabase" in URL:
        raise RuntimeError("These tests run on a local throwaway database only.")
    import src.db
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.delenv("GHUS_ACCOUNTS_DATABASE_URL", raising=False)
    monkeypatch.setattr(src.db, "DATABASE_URL", URL)
    monkeypatch.setattr(src.db, "DATABASE_SCHEMA", "directory")
    caches = [getattr(app_module, n) for n in ("review_store", "map_store", "_actors", "_events", "_people", "_hubs")
              if hasattr(getattr(app_module, n), "cache_clear")]
    for cached in caches:
        cached.cache_clear()
    gotrue = FakeGoTrue(on_create=lambda uid, email: sql(
        "INSERT INTO auth.users (id) VALUES (%s) ON CONFLICT DO NOTHING", uid))
    accounts_routes.configure(auth=SupabaseAuth(
        AuthSettings(url="https://auth.example.test", anon_key="anon-test-key", service_role_key=SERVICE_KEY,
                     jwt_secret=JWT_SECRET), transport=gotrue.transport()))
    for limiter in (accounts_admin.RECOVERY_PER_CLIENT, accounts_admin.LINK_ATTEMPTS):
        limiter._seen.clear()
    app = FastAPI()
    app.include_router(accounts_routes.router)
    app.include_router(accounts_admin.router)
    app.router.routes.extend(r for r in app_module.app.routes if getattr(r, "path", "").startswith("/api/"))
    app.exception_handlers.update(app_module.app.exception_handlers)
    app.middleware("http")(accounts_routes.require_account)
    store = accounts_routes.accounts_store()               # chosen by the server itself
    assert isinstance(store, DirectoryAccountsStore)
    yield SimpleNamespace(app=app, gotrue=gotrue, store=store)
    accounts_routes.configure()
    for cached in caches:
        cached.cache_clear()


def member(world, role="editor", name=None, status="Active"):
    email = f"{uuid.uuid4().hex[:10]}@example.test"
    uid = world.gotrue.add_user(email, PASSWORD)
    sql("INSERT INTO auth.users (id) VALUES (%s)", uid)
    name = name or f"Synthetic {role}"
    sql("INSERT INTO directory.app_user (user_id, email, full_name, role, status) VALUES (%s, %s, %s, %s, %s)",
        uid, email, name, role, status)
    return SimpleNamespace(id=uid, email=email, name=name)


def signed_in(world, person, password=PASSWORD):
    client = TestClient(world.app, base_url=SITE)
    answer = client.post("/api/auth/login", json={"email": person.email, "password": password}, headers=H)
    assert answer.status_code == 200, answer.text
    return client


def add_record(owner, name=None, record_type="organization", **columns):
    """A record this person added, through the writer."""
    name = name or f"Accounts Lab {uuid.uuid4().hex[:8]}"
    card = ws.Card(record_type=record_type, origin="Explore and Map", sector="Water",
                   columns={"full_name" if record_type == "person" else "name": name, **columns})
    with psycopg.connect(URL) as conn:
        return ws.add_record(conn, Who.person(owner.id), card)["record_id"], name


def start(owner, kind="Update request", *, title="A request", mode="find", status="Finished", trigger="Manual",
          counts=None, error=None):
    """A request of this person and one run of it: (request id, run id)."""
    rid = sql("INSERT INTO directory.request (kind, title, owner_user_id, scope) VALUES (%s, %s, %s, %s) "
              "RETURNING request_id::text", kind, title, owner.id if owner else None, json.dumps({"mode": mode}))[0][0]
    run = sql("INSERT INTO directory.run (request_id, status, trigger, started_by, finished_at, counts, error, "
              "map_status) VALUES (%s, %s, %s, %s, CASE WHEN %s = 'Running' THEN NULL ELSE now() END, %s, %s, %s) "
              "RETURNING run_id::text", rid, status, trigger, owner.id if owner else None, status,
              json.dumps(counts or {}), error, "done" if kind == "Explore and Map" else None)[0][0]
    return rid, run


def names(client, kind="actors"):
    return {r["name"] for r in client.get(f"/api/browse/{kind}").json()[kind]}


# ------------------------------------------------------------------------- people and sign-in
def test_each_role_gets_exactly_its_permissions(world):
    for role in ("admin", "editor", "viewer"):
        client = signed_in(world, member(world, role))
        me = client.get("/api/auth/me").json()["account"]
        assert set(me["permissions"]) == set(DEFAULT_ROLES[role]), role
        assert client.get("/api/browse/actors").status_code == 200
        assert client.get("/api/admin/users").status_code == (200 if role == "admin" else 403)
        refused = client.post(f"/api/browse/actors/{uuid.uuid4()}/delete", json={"confirm": True}, headers=H)
        assert refused.status_code == (403 if role == "viewer" else 404)
    assert TestClient(world.app, base_url=SITE).get("/api/browse/actors").status_code == 401


@pytest.mark.parametrize("status", ["Invited", "Revoked", "Deactivated"])
def test_only_an_active_account_signs_in(world, status):
    person = member(world, status=status)
    answer = TestClient(world.app, base_url=SITE).post(
        "/api/auth/login", json={"email": person.email, "password": PASSWORD}, headers=H)
    assert answer.status_code == 403 and "not active" in answer.json()["detail"]


def test_an_invitation_is_sent_accepted_once_and_gives_its_role(world):
    admin = signed_in(world, member(world, "admin", "Ana Admin"))
    email = f"{uuid.uuid4().hex[:8]}@example.test"
    sent = admin.post("/api/admin/invitations", headers=H,
                      json={"email": email, "full_name": "Nora New", "role": "editor"})
    assert sent.status_code == 200, sent.text
    user = sent.json()["user"]
    assert (user["status"], user["role"], user["invitation"]["state"], user["invitation"]["role"],
            user["invitation"]["invited_by"]) == ("invited", None, "open", "editor", "Ana Admin")
    again = admin.post("/api/admin/invitations", headers=H, json={"email": email, "full_name": "N", "role": "viewer"})
    assert again.status_code == 409 and "still open" in again.json()["detail"]

    body = {"token_hash": world.gotrue.last_link(email, "invite"), "password": PASSWORD, "full_name": "Nora New",
            "email": email}
    client = TestClient(world.app, base_url=SITE)
    accepted = client.post("/api/auth/accept", json=body, headers=H)
    assert accepted.status_code == 200 and accepted.json()["account"]["role"] == "editor"
    assert client.get("/api/browse/actors").status_code == 200           # signed in at once
    with pytest.raises(Exception, match="already used"):
        world.store.accept_invitation(user["user_id"], full_name="Again")
    row = next(u for u in admin.get("/api/admin/users").json()["users"] if u["user_id"] == user["user_id"])
    assert (row["status"], row["role"], row["invitation"]["state"]) == ("active", "editor", "accepted")


def test_an_invitation_expires_is_withdrawn_and_sent_again(world):
    admin = signed_in(world, member(world, "admin"))
    email = f"{uuid.uuid4().hex[:8]}@example.test"
    uid = admin.post("/api/admin/invitations", headers=H, json={
        "email": email, "full_name": "Late Person", "role": "viewer"}).json()["user"]["user_id"]
    body = {"password": PASSWORD, "full_name": "Late Person", "email": email}
    accept = lambda kind="invite": TestClient(world.app, base_url=SITE).post(  # noqa: E731
        "/api/auth/accept", headers=H, json={**body, "token_hash": world.gotrue.last_link(email, kind)})
    sql("UPDATE directory.app_user SET invitation_expires_at = now() - interval '1 minute' WHERE user_id = %s", uid)
    late = accept()
    assert late.status_code == 403 and "expired" in late.json()["detail"]
    assert world.store.user(uid)["status_label"] == "invitation expired"
    assert admin.post(f"/api/admin/invitations/{uid}/resend", headers=H).status_code == 200
    assert world.store.user(uid)["invitation"]["state"] == "open"
    assert admin.post(f"/api/admin/invitations/{uid}/revoke", headers=H).status_code == 200
    assert world.store.user(uid)["status_label"] == "invitation revoked"
    assert admin.post(f"/api/admin/invitations/{uid}/revoke", headers=H).status_code == 409
    with pytest.raises(Exception, match="withdrawn"):
        world.store.check_invitation_open(uid)
    assert sql("SELECT status FROM directory.app_user WHERE user_id = %s", uid) == [("Revoked",)]


def test_a_role_change_and_a_deactivation_apply_at_once_and_can_be_undone(world):
    admin, person = signed_in(world, member(world, "admin")), member(world, "viewer")
    client = signed_in(world, person)
    assert client.get("/api/review/candidates").status_code == 403
    assert admin.post(f"/api/admin/users/{person.id}/role", json={"role": "editor"}, headers=H).status_code == 200
    assert client.get("/api/review/candidates").status_code == 200
    off = admin.post(f"/api/admin/users/{person.id}/deactivate", json={"reason": "left"}, headers=H)
    assert off.status_code == 200 and off.json()["user"]["status"] == "deactivated"
    assert client.get("/api/browse/actors").status_code in (401, 403)
    assert admin.post(f"/api/admin/users/{person.id}/activate", headers=H).status_code == 200
    assert signed_in(world, person).get("/api/browse/actors").status_code == 200


def test_compass_always_keeps_an_administrator(world):
    everyone = sql("SELECT user_id FROM directory.app_user WHERE role = 'admin' AND status = 'Active'")
    try:
        sql("UPDATE directory.app_user SET status = 'Deactivated' WHERE role = 'admin' AND status = 'Active'")
        last = member(world, "admin")
        for change in (lambda: world.store.set_role(last.id, "viewer"),
                       lambda: world.store.deactivate(last.id, by=last.id)):
            with pytest.raises(Exception, match="at least one active administrator"):
                change()
        assert world.store.active_manager_count() == 1
        second = member(world, "admin")
        world.store.set_role(last.id, "viewer")                       # someone else can manage now
        assert world.store.active_manager_count() == 1
        world.store.record_invitation(user_id=_auth_user(world), email=f"{uuid.uuid4().hex}@example.test",
                                      full_name="First", role_code="admin", invited_by=None, days=3, bootstrap=True)
        assert world.store.open_bootstrap_invitations() >= 1 and second.id
    finally:
        sql("UPDATE directory.app_user SET status = 'Active' WHERE user_id = ANY(%s)", [r[0] for r in everyone])


def _auth_user(world):
    uid = str(uuid.uuid4())
    sql("INSERT INTO auth.users (id) VALUES (%s)", uid)
    return uid


def test_password_reset_ends_other_sessions_and_people_change_their_own(world):
    person = member(world)
    old = signed_in(world, person)
    world.gotrue.shift = 5                                              # the reset comes later
    TestClient(world.app, base_url=SITE).post("/api/auth/recover", json={"email": person.email}, headers=H)
    fresh, new = TestClient(world.app, base_url=SITE), "another long passphrase 8"
    link = world.gotrue.last_link(person.email, "recovery")
    assert fresh.post("/api/auth/reset", json={"token_hash": link, "password": new}, headers=H).status_code == 200
    assert old.get("/api/browse/actors").status_code == 401 and fresh.get("/api/browse/actors").status_code == 200
    assert TestClient(world.app, base_url=SITE).post(
        "/api/auth/reset", json={"token_hash": link, "password": new}, headers=H).status_code >= 400   # once
    assert fresh.patch("/api/account/profile", json={"full_name": "New Name"}, headers=H).status_code == 200
    assert fresh.get("/api/account/profile").json()["profile"]["full_name"] == "New Name"


def test_two_people_at_the_same_time_each_act_as_themselves(world):
    people = [member(world, name=f"Person {i}") for i in range(4)]
    records = [add_record(p)[0] for p in people]
    clients = [signed_in(world, p) for p in people]

    def edit(i):
        for n in range(3):
            answer = clients[i].post(f"/api/browse/actors/{records[i]}/edit", headers=H,
                                     json={"changes": {"description": f"by {i}, {n}"}, "reviewer": "Somebody Else"})
            assert answer.status_code == 200, answer.text
    threads = [threading.Thread(target=edit, args=(i,)) for i in range(4)]
    [t.start() for t in threads], [t.join() for t in threads]
    for person, record in zip(people, records):
        assert sql("SELECT DISTINCT changed_by_user_id::text FROM directory.change_log WHERE record_id = %s "
                   "AND field_name = 'description'", record) == [(person.id,)]


# ------------------------------------------------------------------------- owners and personal pages
def test_the_directory_shows_who_brought_a_record_in_and_the_trail_keeps_three_people_apart(world):
    ana, bob, cleo = (member(world, "editor", n) for n in ("Ana Owner", "Bob Verifier", "Cleo Editor"))
    record, name = add_record(ana)
    b, c = signed_in(world, bob), signed_in(world, cleo)
    shown = next(r for r in c.get("/api/browse/actors").json()["actors"] if r["id"] == record)
    assert (shown["owner"], shown["owner_origin"]) == ("Ana Owner", "mapped")
    b.post(f"/api/browse/actors/{record}/park", json={"confirm": True}, headers=H)
    assert b.post(f"/api/browse/actors/{record}/verify", json={"verified": True, "confirm": True},
                  headers=H).status_code == 200
    c.post(f"/api/browse/actors/{record}/edit", json={"changes": {"city": "Fresno", "state": "CA"}}, headers=H)
    trail = c.get(f"/api/account/record-trail?entity_type=actor&entity_id={record}").json()
    assert (trail["owner"]["name"], trail["reviewed_by"]["name"], trail["last_edited_by"]["name"]) == (
        "Ana Owner", "Bob Verifier", "Cleo Editor")
    assert world.store.owner_of("actor", record) == ana.id                # never becomes the editor's
    assert not world.store.claim_owner(entity_type="actor", entity_id=record, owner_user_id=cleo.id, origin="created")
    told = {n["title"] for n in signed_in(world, ana).get("/api/account/notifications").json()["items"]}
    assert {f"'{name}' you brought in was edited", f"'{name}' you brought in was verified"} <= told
    assert not c.get("/api/account/notifications").json()["items"]       # never told about oneself
    world.store.deactivate(ana.id, by=bob.id)                              # a deactivated name is shown nowhere
    assert "owner_user_id" not in next(r for r in c.get("/api/browse/actors").json()["actors"] if r["id"] == record)


def test_my_work_lists_what_i_brought_in_and_nobody_elses(world):
    ana, bob = member(world), member(world, "admin")
    record, name = add_record(ana)
    request, _ = start(ana, title="Water labs")
    _, map_run = start(ana, "Explore and Map", title="Map of labs")
    _, import_run = start(ana, "Data Feed import", title="My sheet")
    mine = signed_in(world, ana).get("/api/account/mine").json()
    assert {(r["entity_id"], r["name"]) for r in mine["records"]} == {(record, name)}
    assert [r["entity_id"] for r in mine["requests"]] == [request]
    assert [m["entity_id"] for m in mine["maps"]] == [map_run.replace("-", "")]
    assert [i["entity_id"] for i in mine["imports"]] == [import_run]
    assert not any(signed_in(world, bob).get("/api/account/mine").json()[k] for k in ("records", "requests", "maps"))


def test_someone_elses_map_request_and_deletion_are_not_found_admins_included(world):
    ana, boss = member(world), signed_in(world, member(world, "admin"))
    a = signed_in(world, ana)
    job = a.post("/api/map/session", headers=H).json()["job_id"]
    request, _ = start(ana)
    assert a.get(f"/api/map/{job}").status_code == 200 and boss.get(f"/api/map/{job}").status_code == 404
    assert job in {m["id"] for m in a.get("/api/maps").json()["maps"]}
    assert job not in {m["id"] for m in boss.get("/api/maps").json()["maps"]}
    assert boss.post(f"/api/discovery/requests/{request}/pause", headers=H).status_code == 404
    record, _ = add_record(ana)
    deletion = a.post(f"/api/browse/actors/{record}/delete", json={"confirm": True}, headers=H).json()["deletion_id"]
    assert boss.get("/api/review/deleted").json()["deleted"] == []
    assert boss.post(f"/api/review/deleted/{deletion}/restore", json={"confirm": True}, headers=H).status_code == 404


def test_review_cards_belong_to_whoever_asked_for_them(world):
    ana, bob = member(world), member(world)
    card = ws.Card(record_type="organization", columns={"name": f"Card Lab {uuid.uuid4().hex[:8]}"},
                   origin="Monitor and Update")
    with psycopg.connect(URL) as conn:
        item = wa.hold_new(conn, Who.named_agent("Updating agent"), card, owner_user_id=ana.id)["review_item_id"]
    a, b = signed_in(world, ana), signed_in(world, bob)
    listed = lambda c: {x["candidate_id"] for x in c.get("/api/review/candidates").json()["candidates"]}  # noqa: E731
    assert item in listed(a) and item not in listed(b)
    body = {"idempotency_key": "k", "confirmed": True, "decision_kind": "new"}
    assert b.get(f"/api/review/candidates/{item}").status_code == 404
    assert b.post(f"/api/review/candidates/{item}/decision", json=body, headers=H).status_code == 404
    added = a.post(f"/api/review/candidates/{item}/decision", json=body, headers=H)
    assert added.status_code == 200 and world.store.owner_of("actor", added.json()["canonical_entity_id"]) == ana.id


def test_owners_that_cannot_be_read_refuse_rather_than_show_everyone(world, monkeypatch):
    a = signed_in(world, member(world))
    monkeypatch.setattr(world.store, "owner_ids", lambda *_: (_ for _ in ()).throw(RuntimeError("down")))
    assert a.get("/api/maps").status_code == 503


def test_nothing_the_site_wrote_about_a_person_outlives_their_removal(world):
    """Through the real routes: the audit and the owner's notices are written there, not by the
    writer (tests/test_remove_deleted_records.py covers the rest)."""
    from writer import purge
    ana, bob = member(world, "editor", "Ana Owner"), member(world, "editor", "Bob Deleter")
    t = uuid.uuid4().hex[:8]
    record, name = add_record(ana, name=f"Quillon Vantreight{t}", record_type="person", email=f"{t}@lab.example")
    a, b = signed_in(world, ana), signed_in(world, bob)
    for step, body in (("edit", {"changes": {"title": f"Dean {t}"}}), ("park", {"reason": f"ask {name}"}),
                       ("verify", {"verified": False, "rejection_reason": f"{name} left"}),
                       ("delete", {"reason": f"{name} asked us to"})):
        answer = b.post(f"/api/browse/people/{record}/{step}", json={**body, "confirm": True}, headers=H)
        assert answer.status_code == 200, (step, answer.text)
    about = "SELECT count(*) FROM directory.notification WHERE user_id = %s AND body LIKE %s"
    assert sql(about, ana.id, f"%{name}%")[0][0] == 2                     # the reasons, told to the owner
    assert sql("SELECT count(*) FROM directory.audit WHERE detail::text LIKE %s", f"%{t}%") == [(0,)]
    entries = sql("SELECT count(*) FROM directory.audit WHERE detail->>'entity_id' = %s", record)[0][0]
    assert entries >= 4                                                   # who did what is still there
    sql("UPDATE directory.record SET purge_after = now() - interval '1 second' WHERE record_id = %s", record)
    with psycopg.connect(URL, autocommit=True) as conn:
        assert purge.remove(conn, record, live=True)["outcome"] == "removed"
    for table in (r[0] for r in sql("SELECT relname FROM pg_class WHERE relnamespace = 'directory'::regnamespace "
                                    "AND relkind = 'r'")):
        assert sql(f"SELECT count(*) FROM directory.{table} x WHERE x::text LIKE %s", f"%{t}%") == [(0,)], table
    assert a.get("/api/account/notifications").json()["items"] == []
    # The history pages still open, and restoring is refused.
    trail = a.get(f"/api/account/record-trail?entity_type=person&entity_id={record}")
    assert trail.status_code in (200, 404) and name not in trail.text
    deletion = sql("SELECT decision_id::text FROM directory.decision WHERE record_id = %s AND action = 'Delete'", record)
    refused = b.post(f"/api/review/deleted/{deletion[0][0]}/restore", json={"confirm": True}, headers=H)
    assert refused.status_code in (404, 409) and name not in refused.text
    admin = signed_in(world, member(world, "admin"))
    for page in ("/api/review/deleted", "/api/review/candidates?limit=50", "/api/admin/audit"):
        answer = admin.get(page)
        assert answer.status_code == 200 and t not in answer.text, page


# ------------------------------------------------------------------------- Delete and Restore
@pytest.mark.parametrize("kind, record_type, columns", [
    ("actors", "organization", {"city": "Reno", "state": "NV"}), ("events", "event", {}),
    ("people", "person", {"organization": "Delta Lab"})])
def test_a_deleted_record_is_hidden_at_once_and_comes_back_as_it_was(world, kind, record_type, columns):
    ana, bob = member(world, "editor", "Ana Owner"), member(world, "editor", "Bob Deleter")
    record, name = add_record(ana, record_type=record_type, **columns)
    a, b = signed_in(world, ana), signed_in(world, bob)
    before = sql(f"SELECT * FROM directory.{record_type} WHERE record_id = %s", record)
    page_type = {"actors": "actor", "events": "event", "people": "person"}[kind]
    assert name in names(a, kind)
    unsure = b.post(f"/api/browse/{kind}/{record}/delete", json={"reason": "x"}, headers=H)
    assert unsure.status_code == 400 and name in names(a, kind)          # asked to confirm first
    gone = b.post(f"/api/browse/{kind}/{record}/delete", json={"confirm": True, "reason": "a duplicate"}, headers=H)
    assert gone.status_code == 200, gone.text
    assert name not in names(a, kind) and name not in names(b, kind)
    assert record in world.store.hidden_ids(page_type)
    row = next(d for d in b.get("/api/review/deleted").json()["deleted"] if d["deletion_id"] == gone.json()["deletion_id"])
    assert (row["name"], row["deleted_by"], row["owner"], row["reason"], row["entity_type"]) == (
        None if kind == "people" else name, "Bob Deleter", "Ana Owner", "a duplicate", page_type)
    assert 29 <= row["days_remaining"] <= 30
    told = signed_in(world, ana).get("/api/account/notifications").json()["items"]
    shown = "A person" if kind == "people" else f"'{name}'"
    assert f"{shown} you brought in was deleted" in {n["title"] for n in told}
    back = b.post(f"/api/review/deleted/{row['deletion_id']}/restore", json={"confirm": True}, headers=H)
    assert back.status_code == 200 and name in names(a, kind)             # at once, not after the cache
    assert sql(f"SELECT * FROM directory.{record_type} WHERE record_id = %s", record) == before
    assert world.store.owner_of(page_type, record) == ana.id
    if kind == "people":                                                  # no name in the permanent history
        assert name not in json.dumps(world.store.audit_entries(user_id=bob.id), default=str)


def test_a_restore_is_refused_after_30_days_and_two_deletions_make_one(world):
    ana = member(world)
    record, _ = add_record(ana)
    clients, answers = [signed_in(world, ana), signed_in(world, member(world))], []
    threads = [threading.Thread(target=lambda c=c: answers.append(c.post(
        f"/api/browse/actors/{record}/delete", json={"confirm": True}, headers=H))) for c in clients]
    [t.start() for t in threads], [t.join() for t in threads]
    assert sorted(r.status_code == 200 for r in answers) == [False, True]
    done = next(i for i, r in enumerate(answers) if r.status_code == 200)
    deletion = answers[done].json()["deletion_id"]
    assert sql("SELECT count(*) FROM directory.decision WHERE record_id = %s AND action = 'Delete'", record) == [(1,)]
    sql("UPDATE directory.record SET purge_after = now() - interval '1 minute' WHERE record_id = %s", record)
    late = [c.post(f"/api/review/deleted/{deletion}/restore", json={"confirm": True}, headers=H) for c in clients]
    assert {r.status_code for r in late} == {404, 422}                    # someone else: not found
    assert "30 days are over" in "".join(r.text for r in late)            # said to whoever deleted it
    assert sql("SELECT deleted_at IS NOT NULL FROM directory.record WHERE record_id = %s", record) == [(True,)]


# ------------------------------------------------------------------------- audit, messages, preferences
def test_every_change_is_in_the_permanent_history_with_its_record_named(world):
    ana, boss = member(world, "editor", "Ana"), signed_in(world, member(world, "admin"))
    record, name = add_record(ana)
    a = signed_in(world, ana)
    a.post(f"/api/browse/actors/{record}/edit", json={"changes": {"description": "Tests brine."}}, headers=H)
    a.get("/api/admin/audit")                                             # refused, and recorded
    entries = boss.get(f"/api/admin/audit?user_id={ana.id}").json()["entries"]
    assert [e["action"] for e in entries] == ["access.denied", "browse.edit", "auth.login"]
    edited = entries[1]
    assert (edited["user_label"], edited["entity_type"], edited["entity_id"], edited["entity_name"]) == (
        "Ana", "actor", record, name) and edited["detail"]["changed"] == ["description"]
    assert len(boss.get(f"/api/admin/audit?entity_type=actor&entity_id={record}").json()["entries"]) == 1
    assert a.get("/api/account/review-history").json()["history"][0]["entity_id"] == record
    for change in ("UPDATE directory.audit SET action = 'x'", "DELETE FROM directory.audit"):
        with pytest.raises(psycopg.errors.RaiseException):
            sql(f"{change} WHERE audit_id = %s", edited["audit_id"])


def test_a_run_tells_its_owner_once_and_preferences_decide(world):
    ana, quiet = member(world), member(world)
    start(ana, title="Water labs", counts={"found": 40, "review_items": 3})
    start(ana, title="Broken one", status="Failed", error="The search service did not answer.")
    start(quiet, title="Quiet", counts={"found": 1, "review_items": 1})
    a, q = signed_in(world, ana), signed_in(world, quiet)
    q.put("/api/account/preferences", json={"preferences": {"notifications": {"run_finished": False}}}, headers=H)
    world.store.requests_due(ana.id)
    from src.accounts import notifier
    items = {n["title"]: n for n in a.get("/api/account/notifications").json()["items"]}
    assert items["Your request 'Water labs' finished"]["body"].startswith("3 findings, 3 waiting")
    assert items["Your request 'Broken one' failed"]["body"] == "The search service did not answer."
    notifier._last_sync.clear()
    seen = a.get("/api/account/notifications").json()
    assert len(seen["items"]) == 2 == seen["unread"]                       # never repeated
    one = seen["items"][0]["id"]
    assert q.post(f"/api/account/notifications/{one}/read", headers=H).status_code == 404   # not theirs
    assert a.post("/api/account/notifications/not-an-id/read", headers=H).status_code == 404
    assert a.post(f"/api/account/notifications/{one}/read", headers=H).json() == {"marked": 1}
    assert a.get("/api/account/notifications").json()["unread"] == 1
    assert q.get("/api/account/notifications").json()["items"] == []
    assert DirectoryAccountsStore(URL).preferences(quiet.id)["notifications"]["run_finished"] is False   # kept


def test_the_personal_dashboard_shows_ones_own_work(world):
    ana = member(world, name="Ana Dash")
    record, _ = add_record(ana)
    start(ana, title="Water labs", counts={"review_items": 2})
    page = signed_in(world, ana).get("/api/account/dashboard").json()
    assert (page["name"], page["counts"]["records"], page["counts"]["requests"]) == ("Ana Dash", 1, 1)
    assert [r["entity_id"] for r in page["records"]] == [record]
    assert [(r["name"], r["status"]) for r in page["recent_runs"]] == [("Water labs", "succeeded")]
    assert page["notifications"]["unread"] == 1


# ------------------------------------------------------------------------- usage and costs
def test_usage_adds_up_and_each_person_sees_only_their_own(world):
    ana, bob, boss = member(world, name="Ana Spends"), member(world, name="Bob Spends"), member(world, "admin")

    def call(person, kind, cost, *, run=None, status="complete", basis="ledger", reserved=None, reference=None):
        sql("INSERT INTO directory.usage (user_id, kind, run_id, cost_usd, status, cost_basis, reserved_usd, "
            "reference, input_tokens, output_tokens) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1000, 100)",
            person.id if person else None, kind, run, cost, status, basis, reserved, reference)
    before = world.store.ledger_total()
    _, map_run = start(ana, "Explore and Map", title="Map")
    _, scheduled = start(ana, title="Weekly", trigger="Scheduled")
    _, updates = start(bob, title="Updates", mode="update")
    call(ana, "Explore and Map", 0.25, run=map_run)
    call(ana, "Explore and Map", 0.05, run=map_run)
    call(ana, "Update request", 1.10, run=scheduled)
    call(ana, "Ask", 0.02, basis="usage_priced")
    call(bob, "Update request", 0, run=updates, status="pending", reserved=0.40)
    call(bob, "Record check", 0.10, reference=uuid.uuid4().hex)
    call(None, "Ask", 0.01, basis="usage_priced")
    ops = {(o["feature"], o["user"]): o for o in usage.operations(world.store) if o["user"] in ("Ana Spends", "Bob Spends")}
    assert {k: (v["cost_usd"], v["trigger"], v["basis"]) for k, v in ops.items()} == {
        ("Explore and Map", "Ana Spends"): (0.30, "manual", "final"),
        ("Find New Records", "Ana Spends"): (1.10, "scheduled", "final"),
        ("Ask Compass", "Ana Spends"): (0.02, "manual", "priced from tokens"),
        ("Update Existing Records", "Bob Spends"): (0.40, "run_now", "estimate (calls still running)"),
        ("Organization checks and Deep Pull", "Bob Spends"): (0.10, "manual", "recorded by the check")}
    assert round(world.store.ledger_total() - before, 6) == 1.93
    mine = signed_in(world, ana).get("/api/account/usage").json()
    assert (mine["this_month"]["cost_usd"], mine["this_month"]["maps_created"], mine["this_month"]["requests_created"]) == (
        1.42, 1, 1) and len(mine["recent"]) == 3
    assert signed_in(world, ana).get("/api/admin/usage").status_code == 403
    admin = signed_in(world, boss)
    page = admin.get("/api/admin/usage").json()
    assert page["map_costs_included"] and [r["difference_usd"] for r in page["reconciliation"]] == [0]
    csv = admin.get(f"/api/admin/usage/export?user_id={ana.id}").content.decode("utf-8-sig").strip().splitlines()
    assert len(csv) == 4 and all("Ana Spends" in line for line in csv[1:])
    from openpyxl import load_workbook
    book = load_workbook(io.BytesIO(admin.get(f"/api/admin/usage/export?format=xlsx&user_id={ana.id}").content))
    assert book["Operations"].max_row == 4
    world.store.deactivate(ana.id, by=boss.id)                             # shown nowhere, and it still adds up
    page = admin.get("/api/admin/usage").json()
    assert "Ana Spends" not in page["summary"]["by_user"] and page["reconciliation"][0]["difference_usd"] == 0
