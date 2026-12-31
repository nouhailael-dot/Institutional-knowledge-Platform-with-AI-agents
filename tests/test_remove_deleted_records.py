"""Removing deleted records for good after 30 days, on the new database (31 Dec 2026):
``writer/purge.py``, migration 020, the server's daily timer and the command by hand.

On a throwaway local database (WRITER_TEST_DATABASE_URL) with every migration applied; never
the new project or the live one. The 30 days are simulated by back-dating the deadline.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend import purge_scheduler
from backend.purge_scheduler import PurgeScheduler
from writer import Who, WriterError
from writer import agent as wa
from writer import directory as buttons
from writer import purge
from writer import review as wr
from writer import save as ws

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not URL, reason="WRITER_TEST_DATABASE_URL is not set")
ROOT = Path(__file__).resolve().parents[1]
AGENT = Who.named_agent("Updating agent")


def connect():
    return psycopg.connect(URL, autocommit=True)


def sql(query, *params):
    with connect() as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else None


@pytest.fixture(scope="module", autouse=True)
def only_a_local_copy():
    if "supabase" in URL:
        raise RuntimeError("These tests run on a local throwaway database only.")
    assert sql("SELECT to_regprocedure('directory.person_being_erased(uuid)') IS NOT NULL") == [(True,)], \
        "apply migration 020 to the test database first"


@pytest.fixture
def me():
    uid = str(uuid.uuid4())
    sql("INSERT INTO auth.users (id) VALUES (%s)", uid)
    sql("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
        "VALUES (%s, %s, 'Dana Deleter', 'admin', 'Active')", uid, f"{uid}@test.invalid")
    return Who.person(uid)


def tag():
    return uuid.uuid4().hex[:10]


def add(me, record_type="organization", name=None, sources=(), links=(), **columns):
    name = name or f"Removal Lab {tag()}"
    card = ws.Card(record_type=record_type, origin="Explore and Map", sector="Water", sources=list(sources),
                   links=list(links), columns={"full_name" if record_type == "person" else "name": name, **columns})
    with psycopg.connect(URL) as conn:
        return ws.add_record(conn, me, card)["record_id"]


def do(action, *args, **kwargs):
    with psycopg.connect(URL) as conn:
        return action(conn, *args, **kwargs)


def delete(me, record_id, *, over=True, reason=None):
    do(buttons.delete, me, record_id, reason=reason)
    if over:
        sql("UPDATE directory.record SET purge_after = now() - interval '1 second' WHERE record_id = %s", record_id)


def remove(record_id, live=True):
    with connect() as conn:
        return purge.remove(conn, record_id, live=live)


def tables():
    return [r[0] for r in sql("SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'directory'::regnamespace "
                              "AND c.relkind = 'r' ORDER BY 1")]


def everything():
    """One fingerprint per table: what a dry run must leave exactly as it was."""
    return {t: hashlib.sha256("\n".join(sorted(r[0] for r in sql(f"SELECT x::text FROM directory.{t} x"))).encode())
            .hexdigest() for t in tables()}


def where_is(*words):
    """Every place of the database where one of these words still is."""
    return sorted({(t, w) for t in tables() for w in words
                   if sql(f"SELECT 1 FROM directory.{t} x WHERE x::text ILIKE %s LIMIT 1", f"%{w}%")})


def a_run(me, title="People in water"):
    rid = sql("INSERT INTO directory.request (kind, title, owner_user_id, scope) VALUES ('Update request', %s, %s, "
              "'{\"mode\": \"find\"}') RETURNING request_id", title, me.user_id)[0][0]
    return str(sql("INSERT INTO directory.run (request_id, status) VALUES (%s, 'Running') RETURNING run_id", rid)[0][0])


def result(run, payload, record_type="person", outcome="Not saved", note=None):
    return str(sql("INSERT INTO directory.run_item (run_id, record_type, payload, outcome, outcome_note, why_matched) "
                   "VALUES (%s, %s, %s, %s, %s, %s) RETURNING run_item_id", run, record_type, Jsonb(payload), outcome,
                   note, f"{payload.get('name')} leads the lab")[0][0])


# ---------------------------------------------------------------------------------- a person
def test_nothing_personal_is_left_of_a_person_anywhere_and_who_did_what_stays(me):
    t = tag()
    name, email, phone, page = f"Zelmira Quontrell{t}", f"zq{t}@lab.example", f"+1 555 {t}", f"people.example/{t}"
    org, shared = add(me, name=f"Lab Of {t}"), f"https://lab.example/staff-{t}"
    run = a_run(me)
    # Found by a request, held in Review with what its page said, verified, edited, found again.
    item = result(run, {"name": name, "email": email, "row_number": 7})
    card = ws.Card(record_type="person", origin="Monitor and Update", links=[ws.Link("affiliated with", org)],
                   sources=[ws.Source(url=f"https://{page}", title=name), ws.Source(url=shared)],
                   columns={"full_name": name, "email": email, "phone": phone, "title": "Professor of Brine",
                            "organization": f"Lab Of {t}", "linkedin_url": f"https://linkedin.example/in/{t}"})
    cid = do(wa.hold_new, AGENT, card, run_id=run, run_item_id=item, owner_user_id=me.user_id)["review_item_id"]
    person = do(wr.add_new, me, cid, notes=f"Met {name} at WEFTEC")["record_id"]
    do(buttons.edit, me, person, {"full_name": f"{name} PhD", "email": f"new-{email}"})
    do(buttons.edit, me, person, {"full_name": name})
    again = result(run, {"name": name}, outcome="Duplicate", note=f"Already in the Directory as {name} (same name).")
    other_org = add(me, sources=[ws.Source(url=shared)])                    # reads the shared page too
    twin = ws.Card(record_type="person", origin="Monitor and Update", columns={"full_name": f"Ann Other {t}x"})
    waiting = do(wa.hold_possible, AGENT, person, twin, reason=f"It may be {name}, already in the Directory.",
                 owner_user_id=me.user_id)["review_item_id"]
    delete(me, person, reason=f"{name} asked us to")
    personal = (name, email, phone, page, f"linkedin.example/in/{t}", "Professor of Brine", "WEFTEC")
    assert {w for _, w in where_is(*personal)} == set(personal)              # it was all there

    history = sql("SELECT action, by_user_id, decided_at FROM directory.decision WHERE record_id = %s ORDER BY 3", person)
    fields = sql("SELECT change_id, field_name, changed_by_user_id, changed_at FROM directory.change_log "
                 "WHERE record_id = %s ORDER BY 1", person)
    before = everything()
    dry = remove(person, live=False)
    assert dry["outcome"] == "would_remove" and everything() == before       # exact, and undone
    done = remove(person)
    assert (done["outcome"], done["rows"]) == ("removed", dry["rows"]) and "name" not in done

    assert where_is(*personal) == []                                          # nowhere in any table
    assert sql("SELECT count(*) FROM directory.record WHERE record_id = %s", person) == [(0,)]
    assert sql("SELECT action, by_user_id, decided_at FROM directory.decision WHERE record_id = %s ORDER BY 3",
               person) == history and len(history) == 4                       # Verify, two edits, Delete
    assert sql("SELECT change_id, field_name, changed_by_user_id, changed_at FROM directory.change_log "
               "WHERE record_id = %s ORDER BY 1", person) == fields
    assert sql("SELECT payload FROM directory.run_item WHERE run_item_id = ANY(%s) ORDER BY payload::text DESC",
               [item, again]) == [({"erased": True, "record_type": "person", "row_number": 7},),
                                  ({"erased": True, "record_type": "person"},)]
    assert sql("SELECT count(*) FROM directory.record_source WHERE record_id = %s", other_org) == [(1,)]
    # Somebody else, once thought to be the same person, is an ordinary new card.
    kind, other, payload = sql("SELECT kind, other_record_id, payload FROM directory.review_item "
                               "WHERE review_item_id = %s", waiting)[0]
    assert (kind, other) == ("New record", None) and payload["columns"]["full_name"] == f"Ann Other {t}x"
    assert do(wr.add_new, me, waiting)["record_id"]
    audit = sql("SELECT user_label, detail FROM directory.audit WHERE action = 'cleanup.removed' "
                "AND detail->>'entity_id' = %s", person)
    assert len(audit) == 1 and audit[0][0] == "Scheduled cleanup" and audit[0][1]["deleted_by"] == "Dana Deleter"


# ---------------------------------------------------------------------------------- the others
@pytest.mark.parametrize("record_type", ["organization", "event", "hub"])
def test_a_record_goes_with_its_links_and_text_and_its_copy_stays(me, record_type):
    t = tag()
    name, other = f"Gone {record_type} {t}", add(me)
    if record_type == "hub":
        gone = str(sql("INSERT INTO directory.record (record_type, name, status, origin) VALUES "
                       "('hub', %s, 'Approved', 'Manual') RETURNING record_id", name)[0][0])
        sql("INSERT INTO directory.hub (record_id, name, description) VALUES (%s, %s, 'A hub.')", gone, name)
        sql("INSERT INTO directory.relationship (from_record_id, type, to_record_id) VALUES (%s, 'member of hub', %s)",
            other, gone)
    else:
        gone = add(me, record_type, name, sources=[ws.Source(url=f"https://{t}.example")], description="Kept in the copy.")
        sql("INSERT INTO directory.relationship (from_record_id, type, to_record_id) VALUES (%s, 'funded by', %s)",
            gone, other)
    sql("INSERT INTO directory.search_doc (record_id, doc_text) VALUES (%s, %s)", gone, name)
    about = str(sql("INSERT INTO directory.review_item (kind, record_id, field_name, payload) VALUES "
                    "('New value', %s, 'description', '{}') RETURNING review_item_id", gone)[0][0])
    link = str(sql("INSERT INTO directory.review_item (kind, record_id, payload) VALUES ('Proposal', %s, %s) "
                   "RETURNING review_item_id", other, Jsonb({"proposal": "link", "to_record_id": gone}))[0][0])
    delete(me, gone, reason="closed down")
    done = remove(gone)
    assert (done["outcome"], done["name"]) == ("removed", name) and done["rows"]["links"] == 1
    for table, column in purge.HANDLED_LINKS:
        assert sql(f"SELECT count(*) FROM directory.{table} WHERE {column} = %s", gone) == [(0,)], table
    assert sql("SELECT count(*) FROM directory.record WHERE record_id = %s", other) == [(1,)]
    assert sql("SELECT status FROM directory.review_item WHERE review_item_id = ANY(%s)", [about, link]) == \
        [("Withdrawn",)] * 2
    snapshot, reason = sql("SELECT snapshot, reason FROM directory.decision WHERE record_id = %s AND action = 'Delete'",
                           gone)[0]
    assert (snapshot["row"]["name"], reason) == (name, "closed down")         # decided 4 Dec 2026
    kept = sql("SELECT detail FROM directory.audit WHERE detail->>'entity_id' = %s", gone)[0][0]
    assert (kept["record_name"], kept["entity_type"]) == (name, purge.PAGE_TYPE[record_type])


def test_only_what_is_due_goes_and_a_second_run_finds_nothing(me):
    active, waiting, back, gone, merged = (add(me) for _ in range(5))
    delete(me, waiting, over=False)
    delete(me, back)
    delete(me, gone)
    delete(me, merged)
    sql("UPDATE directory.record SET deleted_at = NULL, deleted_by = NULL, purge_after = NULL WHERE record_id = %s", back)
    sql("UPDATE directory.record SET merged_into = %s WHERE record_id = %s", merged, add(me))
    assert [remove(r)["outcome"] for r in (active, waiting, back)] == ["restored", "not_due", "restored"]
    report = purge.run(connect, live=True)
    outcomes = {r["entity_id"]: r["outcome"] for r in report["results"]}
    assert outcomes[gone] == "removed" and outcomes[merged] == "blocked"
    assert not {active, waiting, back} & set(outcomes)
    left = {str(r[0]) for r in sql("SELECT record_id FROM directory.record WHERE record_id = ANY(%s)",
                                   [active, waiting, back, gone, merged])}
    assert left == {active, waiting, back, merged}
    again = purge.run(connect, live=True)
    assert gone not in {r["entity_id"] for r in again["results"]} and not again["outcomes"].get("removed")
    assert remove(gone)["outcome"] == "already_removed"


def test_one_failure_never_stops_the_others_and_says_nothing_personal(me, monkeypatch):
    bad, good = add(me, "person", f"Secret Name {tag()}"), add(me)
    delete(me, bad)
    delete(me, good)
    real = purge._person_history

    def broken(cur, *args):
        cur.execute("SELECT 'Secret Name'::int")
        return real(cur, *args)
    monkeypatch.setattr(purge, "_person_history", broken)
    results = {r["entity_id"]: r for r in purge.run(connect, live=True)["results"]}
    assert results[good]["outcome"] == "removed"
    assert results[bad]["outcome"] == "error" and "Secret" not in json.dumps(results[bad])
    assert sql("SELECT count(*) FROM directory.person WHERE record_id = %s", bad) == [(1,)]     # all or nothing
    monkeypatch.undo()
    assert remove(bad)["outcome"] == "removed"


def test_a_restore_that_comes_first_wins_and_two_servers_never_run_together(me):
    record = add(me)
    delete(me, record)
    sql("UPDATE directory.record SET purge_after = now() + interval '1 second' WHERE record_id = %s", record)
    outcome = {}
    with connect() as restoring:
        with restoring.transaction():
            restoring.execute("SELECT 1 FROM directory.record WHERE record_id = %s FOR UPDATE", (record,))
            restoring.execute("SELECT pg_sleep(1.1)")                          # due now, but being restored
            job = threading.Thread(target=lambda: outcome.update(remove(record)))
            job.start()
            restoring.execute("UPDATE directory.record SET deleted_at = NULL, deleted_by = NULL WHERE record_id = %s",
                              (record,))
        job.join(20)
    assert outcome["outcome"] == "restored"
    with connect() as other, other.transaction():
        other.execute("SELECT pg_advisory_xact_lock(%s)", (purge.LOCK_KEY,))
        assert purge.run(connect, live=True)["skipped"] == "Another cleanup is running."


# ---------------------------------------------------------------------------------- the safety rules
def test_history_opens_for_a_removed_person_only_and_for_blanks_only(me):
    person, org = add(me, "person", f"Rule Person {tag()}"), add(me)
    for record in (person, org):
        do(buttons.edit, me, record, {"state": "CA"})
        delete(me, record)
    erase = "UPDATE directory.change_log SET old_value = NULL, new_value = NULL, source_id = NULL WHERE record_id = %s"

    def refused(record, *statements, gone=True):
        with connect() as conn, conn.transaction(force_rollback=True):
            conn.execute("SELECT set_config('directory.erasing_person', %s, true)", (record,))
            if gone:
                table = "person" if record == person else "organization"
                conn.execute("DELETE FROM directory.record_source WHERE record_id = %s", (record,))
                conn.execute(f"DELETE FROM directory.{table} WHERE record_id = %s", (record,))
                conn.execute("DELETE FROM directory.record WHERE record_id = %s", (record,))
            for statement in statements:
                try:
                    with conn.transaction():
                        conn.execute(statement, (record,))
                except psycopg.errors.RaiseException as exc:
                    assert "is history" in str(exc)
                    continue
                return False
        return True
    assert not refused(person, erase)                                     # the one thing allowed
    assert refused(person, erase, gone=False)                             # still in the Directory
    assert refused(org, erase, "UPDATE directory.decision SET snapshot = '{\"erased\": true, \"record_type\": "
                   "\"person\"}' WHERE record_id = %s")                  # never an organization
    assert refused(person, "UPDATE directory.change_log SET new_value = '\"x\"' WHERE record_id = %s",
                   "UPDATE directory.change_log SET old_value = NULL, new_value = NULL, source_id = NULL, "
                   "changed_at = now() WHERE record_id = %s",
                   "UPDATE directory.decision SET reason = NULL, notes = NULL, snapshot = '{}' WHERE record_id = %s",
                   "UPDATE directory.decision SET by_user_id = gen_random_uuid() WHERE record_id = %s",
                   "DELETE FROM directory.change_log WHERE record_id = %s",
                   "DELETE FROM directory.decision WHERE record_id = %s")
    with pytest.raises(psycopg.errors.RaiseException, match="is history"):
        sql(erase, person)                                                # without the job's own setting
    with pytest.raises(psycopg.errors.RaiseException, match="30 days|purge_after date has passed"):
        fresh = add(me)
        delete(me, fresh, over=False)
        sql("DELETE FROM directory.organization WHERE record_id = %s", fresh)


def test_it_stops_before_a_link_it_does_not_know_or_a_database_that_is_not_ready(me, monkeypatch):
    record = add(me)
    delete(me, record)
    sql("CREATE TABLE directory.later_table (record_id uuid REFERENCES directory.record (record_id))")
    try:
        report = purge.run(connect, live=True)
    finally:
        sql("DROP TABLE directory.later_table")
    assert "later_table.record_id" in report["error"] and report["results"] == []
    monkeypatch.setattr(purge, "not_ready", lambda cur: purge.NOT_READY)
    assert "Migration 020" in purge.run(connect, live=True)["error"]
    assert sql("SELECT count(*) FROM directory.record WHERE record_id = %s", record) == [(1,)]


# ---------------------------------------------------------------------------------- the timer and by hand
def test_the_daily_timer_runs_it_in_its_mode_and_writes_one_audit_entry(me, monkeypatch):
    import src.db
    from src.accounts.directory_store import DirectoryAccountsStore
    monkeypatch.setattr(src.db, "DATABASE_URL", URL)
    store, name = DirectoryAccountsStore(URL), f"Timer Lab {tag()}"
    record = add(me, name=name)
    delete(me, record)
    assert record in store.hidden_ids("actor")

    def entries():
        return sql("SELECT detail->>'mode', detail->'outcomes', detail->>'error' FROM directory.audit "
                   "WHERE action = 'cleanup.purge' ORDER BY audit_id DESC LIMIT 1")[0]
    dry = PurgeScheduler(job=purge_scheduler.new_database_job, store=store, mode="dry-run").run_once()
    assert dry["outcomes"]["would_remove"] >= 1 and entries()[0] == "dry-run"
    assert sql("SELECT count(*) FROM directory.record WHERE record_id = %s", record) == [(1,)]
    live = PurgeScheduler(job=purge_scheduler.new_database_job, store=store, mode="live").run_once()
    assert live["outcomes"]["removed"] >= 1 and entries()[:2] == ("live", live["outcomes"])
    assert record not in store.hidden_ids("actor")
    assert PurgeScheduler(job=purge_scheduler.new_database_job, store=store, mode="off").run_once()["skipped"]

    def down(_live):
        raise psycopg.OperationalError(f"connection to {name} failed")
    PurgeScheduler(job=down, store=store, mode="live").run_once()
    assert entries()[2] == "The cleanup could not run (OperationalError)."


def test_the_server_starts_it_only_when_switched_on(monkeypatch):
    import backend.app as app
    import src.db
    from backend import accounts_routes
    monkeypatch.setattr(src.db, "DATABASE_URL", URL)
    monkeypatch.setattr(src.db, "DATABASE_SCHEMA", "directory")
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("GHUS_AUTH_MODE", "supabase")
    accounts_routes.configure()
    try:
        monkeypatch.delenv("GHUS_PURGE_MODE", raising=False)
        assert app._start_purge_scheduler() is None
        monkeypatch.setenv("GHUS_PURGE_MODE", "dry-run")
        monkeypatch.setenv("GHUS_PURGE_FIRST_DELAY_MINUTES", "600")
        scheduler = app._start_purge_scheduler()
        assert scheduler.job is purge_scheduler.new_database_job and scheduler.mode == "dry-run"
        scheduler.stop()
    finally:
        accounts_routes.configure()


def test_by_hand_it_is_dry_unless_told_and_told_how_many(me):
    record = add(me)
    delete(me, record)

    def command(*args, schema="directory"):
        done = subprocess.run([sys.executable, "-m", "scripts.remove_deleted_records", *args], cwd=ROOT, text=True,
                              capture_output=True, env={**os.environ, "DATABASE_URL": URL, "DATABASE_SCHEMA": schema})
        return done.returncode, json.loads(done.stdout) if done.stdout.strip() else done.stderr
    code, report = command()
    assert code == 0 and not report["live"] and report["due"] >= 1
    assert "--expect" in command("--live")[1]
    code, wrong = command("--live", "--expect", str(report["due"] + 1))
    assert code == 1 and "Nothing was removed" in wrong["error"]
    assert "DATABASE_SCHEMA=directory" in command(schema="")[1]
    assert sql("SELECT count(*) FROM directory.record WHERE record_id = %s", record) == [(1,)]
    code, done = command("--live", "--expect", str(report["due"]))
    assert sql("SELECT count(*) FROM directory.record WHERE record_id = %s", record) == [(0,)] and done["live"]


def test_a_removed_record_can_no_longer_be_restored(me):
    record = add(me)
    delete(me, record)
    remove(record)
    with pytest.raises(WriterError, match="Unknown record"):
        do(buttons.restore_deleted, me, record)
