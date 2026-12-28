"""Monitor requests on the new database (10 Dec 2026): Find New Records and Update Existing
Records, saved as "Update request" rows (``scope.mode`` find or update).

No page is read and no model is called: a preview builds its searches from templates, and a
plan only reads the database. The writes go to a throwaway local database
(WRITER_TEST_DATABASE_URL); never the new Supabase project or the live one. Skipped without it.
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row

from agents.collection import directory_request_store as store
from agents.collection import directory_requests as drq
from agents.collection import directory_updates as du
from agents.collection.subscriptions import SubscriptionError

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
LAB = "Research Center / Institute / Laboratory"


def in_days(n: int) -> str:
    return (datetime.now(UTC).date() + timedelta(days=n)).isoformat()


def find_draft(**extra):
    return {"title": "Desalination in California", "sector_codes": ["WATER"],
            "focus_terms": ["desalination"], "state_code": "CA", "cadence": "weekly",
            "end_date": in_days(60), **extra}


class WithoutDatabaseTests(unittest.TestCase):
    def row(self, **extra):
        return {"request_id": "r1", "title": "t", "status": "Active", "cadence": "weekly",
                "end_date": date.today() + timedelta(days=30),
                "scope": {"mode": "find", "sector_codes": ["WATER"],
                          "start_date": date.today().isoformat()}, **extra}

    def test_the_page_keeps_its_old_status_words(self):
        self.assertEqual(store.page_status(self.row()), "active")
        self.assertEqual(store.page_status(self.row(status="Paused")), "paused")
        ended = self.row(status="Ended")
        self.assertEqual(store.page_status(ended), "expired")
        ended["scope"] = {**ended["scope"], "ended": "cancelled"}
        self.assertEqual(store.page_status(ended), "cancelled")
        self.assertEqual(store.page_status(self.row(end_date=date.today() - timedelta(days=1))),
                         "expired")

    def test_the_old_scheduling_rules_give_the_next_run(self):
        listed = store.listed(self.row(), [])
        self.assertEqual(listed["next_run"], date.today())
        self.assertIsNone(listed["skip_reason"])
        ran = store.listed(self.row(last_run_at=datetime.now(UTC)), [])
        self.assertEqual(ran["next_run"], date.today() + timedelta(days=7))
        self.assertEqual(ran["skip_reason"], "not_due")
        self.assertEqual(store.listed(self.row(status="Paused"), [])["skip_reason"], "paused")

    def test_a_request_with_no_scope_is_refused_before_anything_is_written(self):
        with self.assertRaises(SubscriptionError):
            store.create(None, mode="find", title="Everything", owner=None, scope={},
                         cadence="weekly", start_date=date.today(),
                         end_date=date.today() + timedelta(days=10))

    def test_a_dry_run_writes_nothing(self):
        written = store.create(None, mode="find", title="Water", owner=None,
                               scope={"sector_codes": ["WATER"]}, cadence="once",
                               start_date=date.today(), end_date=date.today())
        self.assertFalse(written["live"])
        self.assertIsNone(written["subscription_id"])


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class RequestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True, row_factory=dict_row)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.user = self.account()
        self.tag = uuid.uuid4().hex[:6]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)

    def account(self) -> str:
        user = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (user,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Request Tester', 'editor', 'Active')",
                        (user, f"{user}@test.invalid"))
        return user

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def cur(self):
        return self.db.cursor()

    def org(self, name, *, website=True, sector="Water", state="CA"):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        self.db.execute("INSERT INTO directory.organization (record_id, name, category, state, "
                        "website, primary_sector) VALUES (%s, %s, %s, %s, %s, %s)",
                        (rid, name, LAB, state,
                         f"https://{self.tag}-{uuid.uuid4().hex[:4]}.example.org" if website else None,
                         sector))
        return rid

    def cli(self, module, *argv):
        out = io.StringIO()
        with patch.dict(os.environ, {"DATABASE_URL": URL}), contextlib.redirect_stdout(out):
            module.main(list(argv))
        return json.loads(out.getvalue())

    # ------------------------------------------------------------ Find New Records
    def test_a_find_request_is_saved_as_an_update_request_with_its_owner_and_scope(self):
        answer = self.cli(drq, "create", "--json", json.dumps(find_draft()), "--owner", self.user,
                          "--live")
        self.assertTrue(answer["ok"], answer)
        self.assertTrue(answer["queries"])                       # the searches it will run
        # The person's choice is kept: organizations found are read on their own sites
        # (Light Pull, 11 Dec 2026) unless they opt out.
        self.assertEqual(self.get("SELECT scope FROM directory.request WHERE request_id = %s",
                                  answer["subscription_id"])["scope"]["discovery_options"].get("pull_depth"),
                         find_draft().get("discovery_options", {}).get("pull_depth", "light"))
        row = self.get("SELECT * FROM directory.request WHERE request_id = %s",
                       answer["subscription_id"])
        self.assertEqual((row["kind"], row["status"], row["cadence"]),
                         ("Update request", "Active", "weekly"))
        self.assertEqual(str(row["owner_user_id"]), self.user)
        self.assertEqual(row["scope"]["mode"], "find")
        self.assertEqual(row["scope"]["sector_codes"], ["WATER"])
        self.assertEqual(row["scope"]["state_code"], "CA")
        self.assertEqual(row["scope"]["focus_terms"], ["desalination"])
        self.assertEqual(row["next_due_at"].date(), datetime.now(UTC).date())
        listed = [r for r in self.cli(drq, "list")["requests"]
                  if r["subscription_id"] == answer["subscription_id"]]
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["status"], "active")
        self.assertEqual(listed[0]["owner_user_id"], self.user)
        self.assertEqual(listed[0]["runs"], [])

    def test_without_live_nothing_is_saved(self):
        before = self.get("SELECT count(*) AS n FROM directory.request")["n"]
        answer = self.cli(drq, "create", "--json", json.dumps(find_draft()), "--owner", self.user)
        self.assertTrue(answer["ok"])
        self.assertFalse(answer["live"])
        self.assertEqual(self.get("SELECT count(*) AS n FROM directory.request")["n"], before)

    def test_a_sector_the_new_database_does_not_have_is_refused(self):
        answer = self.cli(drq, "create", "--json", json.dumps(find_draft(sector_codes=["NOPE"])),
                          "--live")
        self.assertFalse(answer["ok"])
        self.assertIn("unknown sector", answer["error"])

    def test_pause_resume_and_cancel_follow_the_old_rules_and_only_for_the_owner(self):
        sid = self.cli(drq, "create", "--json", json.dumps(find_draft()), "--owner", self.user,
                       "--live")["subscription_id"]
        someone = self.account()
        refused = self.cli(drq, "pause", sid, "--owner", someone, "--live")
        self.assertFalse(refused["ok"])                          # not theirs: as if it did not exist
        self.assertEqual(self.cli(drq, "pause", sid, "--owner", self.user, "--live")["status"],
                         "paused")
        row = self.get("SELECT status, next_due_at FROM directory.request WHERE request_id = %s", sid)
        self.assertEqual(row["status"], "Paused")
        self.assertIsNone(row["next_due_at"])                    # a paused request is never due
        self.assertFalse(self.cli(drq, "pause", sid, "--owner", self.user, "--live")["ok"])
        self.assertEqual(self.cli(drq, "resume", sid, "--owner", self.user, "--live")["status"],
                         "active")
        self.assertIsNotNone(self.get("SELECT next_due_at FROM directory.request "
                                      "WHERE request_id = %s", sid)["next_due_at"])
        self.assertEqual(self.cli(drq, "cancel", sid, "--owner", self.user, "--live")["status"],
                         "cancelled")
        listed = next(r for r in self.cli(drq, "list")["requests"] if r["subscription_id"] == sid)
        self.assertEqual(listed["status"], "cancelled")
        self.assertEqual(listed["skip_reason"], "cancelled")
        self.assertFalse(self.cli(drq, "resume", sid, "--owner", self.user, "--live")["ok"])

    def test_the_end_date_is_extended_within_the_limits(self):
        sid = self.cli(drq, "create", "--json", json.dumps(find_draft()), "--owner", self.user,
                       "--live")["subscription_id"]
        answer = self.cli(drq, "end-date", sid, "--json", json.dumps({"end_date": in_days(90)}),
                          "--owner", self.user, "--live")
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(str(self.get("SELECT end_date FROM directory.request WHERE request_id = %s",
                                      sid)["end_date"]), in_days(90))
        past = self.cli(drq, "end-date", sid, "--json", json.dumps({"end_date": in_days(-1)}),
                        "--owner", self.user, "--live")
        self.assertFalse(past["ok"])

    def test_a_run_and_what_it_found_are_listed_in_the_page_shape(self):
        sid = self.cli(drq, "create", "--json", json.dumps(find_draft()), "--owner", self.user,
                       "--live")["subscription_id"]
        run = self.get("INSERT INTO directory.run (request_id, status, trigger, started_by, "
                       "finished_at, cost_usd, counts) VALUES (%s, 'Finished', 'Manual', %s, now(), "
                       "0.42, %s) RETURNING run_id::text AS run_id",
                       sid, self.user, psycopg.types.json.Jsonb(
                           {"found": 2, "duplicates": 1, "held": 1, "review_items": 1}))["run_id"]
        self.db.execute(
            "INSERT INTO directory.run_item (run_id, record_type, payload, why_matched, "
            "match_strength, scores, outcome) VALUES (%s, 'organization', %s, "
            "'Runs a desalination pilot in Fresno.', 'Strong', %s, 'Waiting in Review')",
            (run, psycopg.types.json.Jsonb({"name": f"Fresno Desal {self.tag}",
                                            "website": "https://fresno.example.org",
                                            "state": "CA"}),
             psycopg.types.json.Jsonb({"fit": 0.91})))
        self.db.execute(
            "INSERT INTO directory.run_item (run_id, record_type, payload, match_strength, "
            "outcome, outcome_note) VALUES (%s, 'organization', %s, 'Moderate', 'Duplicate', "
            "'Already in the Directory.')",
            (run, psycopg.types.json.Jsonb({"name": f"Known Lab {self.tag}"})))
        listed = next(r for r in self.cli(drq, "list")["requests"] if r["subscription_id"] == sid)
        self.assertEqual(len(listed["runs"]), 1)
        first = listed["runs"][0]
        self.assertEqual((first["status"], first["found_count"], first["review_item_count"],
                          first["spent_usd"]), ("succeeded", 2, 1, 0.42))
        self.assertEqual([r["name"] for r in listed["results"]], [f"Fresno Desal {self.tag}"])
        self.assertEqual(listed["results"][0]["score_band"], "auto_high")
        self.assertEqual(listed["results"][0]["why_matched"], "Runs a desalination pilot in Fresno.")
        self.assertEqual(listed["results"][0]["outcome"], "Waiting in Review")
        self.assertEqual([(e["name"], e["triage_verdict"], e["triage_reason"])
                          for e in listed["excluded"]],
                         [(f"Known Lab {self.tag}", "duplicate", "Already in the Directory.")])
        self.assertIsNotNone(listed["last_run_at"])

    # ------------------------------------------------------------ Update Existing Records
    def update_draft(self, **extra):
        return {"actor_ids": [], "scope": "general", "cadence": "once", "max_usd_per_run": 1.0,
                **extra}

    def test_an_update_request_plans_each_organization_and_says_why_others_wait(self):
        readable = self.org(f"Delta Water Lab {self.tag}")
        no_site = self.org(f"Siteless Lab {self.tag}", website=False)
        with self.cur() as cur:
            plan = du.plan_request(cur, self.update_draft(actor_ids=[readable, no_site]),
                                   runs_dir=self.runs)
        self.assertTrue(plan["ok"])
        self.assertEqual([c["actor_id"] for c in plan["chosen"]], [readable])
        self.assertTrue(plan["chosen"][0]["fields"])
        self.assertEqual(plan["chosen"][0]["topic"], "WATER")
        waits = {w["actor_id"]: w["reason"] for w in plan["waiting"]}
        self.assertIn("no website", waits[no_site])
        self.assertTrue(plan["can_save"])

    def test_a_group_update_request_reads_the_sector_and_state_it_names(self):
        here = self.org(f"Sacramento Water Lab {self.tag}", state="CA")
        elsewhere = self.org(f"Austin Water Lab {self.tag}", state="TX")
        energy = self.org(f"Fresno Energy Lab {self.tag}", sector="Energy", state="CA")
        with self.cur() as cur:
            plan = du.plan_request(cur, self.update_draft(
                group={"sector": "WATER", "state": "CA"}, max_actors_per_run=20),
                runs_dir=self.runs)
        ids = {c["actor_id"] for c in plan["chosen"]} | {w["actor_id"] for w in plan["waiting"]}
        self.assertIn(here, ids)
        self.assertNotIn(elsewhere, ids)
        self.assertNotIn(energy, ids)

    def test_an_update_request_is_saved_listed_and_changed_by_its_owner(self):
        lab = self.org(f"Delta Water Lab {self.tag}")
        draft = self.update_draft(actor_ids=[lab], cadence="monthly", end_date=in_days(120))
        answer = self.cli(du, "request-create", "--json", json.dumps(draft), "--owner", self.user,
                          "--live")
        self.assertTrue(answer["ok"], answer)
        row = self.get("SELECT * FROM directory.request WHERE request_id = %s",
                       answer["subscription_id"])
        self.assertEqual((row["kind"], row["scope"]["mode"], row["cadence"], float(row["budget_usd"])),
                         ("Update request", "update", "monthly", 1.0))
        self.assertEqual(row["scope"]["actor_ids"], [lab])
        self.assertEqual(row["scope"]["update_options"]["scope"], "general")
        listing = self.cli(du, "requests")
        mine = next(r for r in listing["requests"] if r["subscription_id"] == answer["subscription_id"])
        self.assertEqual(mine["actor_names"], [f"Delta Water Lab {self.tag}"])
        self.assertEqual(mine["max_usd_per_run"], 1.0)
        self.assertEqual(mine["status"], "active")
        # Find New Records does not list an update request, nor the reverse.
        self.assertNotIn(answer["subscription_id"],
                         [r["subscription_id"] for r in self.cli(drq, "list")["requests"]])
        paused = self.cli(du, "request-status", "--id", answer["subscription_id"], "--action",
                          "pause", "--owner", self.user, "--live")
        self.assertEqual(paused["status"], "paused")
        refused = self.cli(du, "request-status", "--id", answer["subscription_id"], "--action",
                           "resume", "--owner", self.account(), "--live")
        self.assertFalse(refused["ok"])

    def test_an_update_request_never_sweeps_the_whole_directory(self):
        answer = self.cli(du, "request-plan", "--json", json.dumps(self.update_draft()))
        self.assertFalse(answer["ok"])
        self.assertIn("never sweeps", answer["error"])


if __name__ == "__main__":
    unittest.main()
