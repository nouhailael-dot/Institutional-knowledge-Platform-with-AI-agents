"""Monitor's request runner on the new database (10 Dec 2026): Run now and the schedule.

The searches and page reads are recorded answers (a fake ``discover`` and a fake reader): no
page is fetched, no search is paid for and no model is called. Everything else is real: the
run rows, the money held and settled, the matching against the Directory, the cards in Review
through ``writer.agent``, and the next run. On a throwaway local database
(WRITER_TEST_DATABASE_URL) only; skipped without it.
"""
import contextlib
import io
import json
import os
import tempfile
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row

from agents.collection import directory_request_runner as runner
from agents.collection import directory_request_store as store
from agents.collection import directory_updates as du

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
LAB = "Research Center / Institute / Laboratory"


def found(value, page):
    return {"collection_state": "found", "value": value, "source_url": page,
            "confidence": "high", "date_read": datetime.now(UTC).date().isoformat()}


class FakeReader:
    def __init__(self, evidence, pages):
        self.evidence, self.pages, self.client = evidence, pages, None

    def read(self, **kwargs):
        return SimpleNamespace(pages=self.pages, evidence=self.evidence, rejected={}, texts={},
                               followups=[], sources={}, attempts=[], error=None)


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, **kwargs):
        pass

    def login(self, *args):
        pass

    def send_message(self, message):
        FakeSMTP.sent.append(message)


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class RunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True, row_factory=dict_row)
        cls.matcher, cls.matcher_conn = runner.matcher_for(URL)

    @classmethod
    def tearDownClass(cls):
        cls.matcher_conn.close()
        cls.db.close()

    def setUp(self):
        self.user = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (self.user,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Runner Tester', 'editor', 'Active')",
                        (self.user, f"{self.user}@test.invalid"))
        self.tag = uuid.uuid4().hex[:6]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def all(self, sql, *params):
        return self.db.execute(sql, params).fetchall()

    def org(self, name, *, state="CA", site=None):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        self.db.execute("INSERT INTO directory.organization (record_id, name, category, state, website, "
                        "primary_sector) VALUES (%s, %s, %s, %s, %s, 'Water')",
                        (rid, name, LAB, state, site or f"https://{self.tag}-{uuid.uuid4().hex[:4]}.example.org"))
        return rid

    def request(self, mode, scope, *, cadence="weekly", budget=None, status_owner=None):
        with self.db.cursor() as cur:
            today = datetime.now(UTC).date()
            return store.create(cur, mode=mode, title=f"Request {self.tag}", owner=self.user,
                                scope=scope, cadence=cadence, start_date=today,
                                end_date=today + timedelta(days=60), budget_usd=budget,
                                live=True)["subscription_id"]

    def run_now(self, request_id, **kw):
        return runner.run_request(self.db, request_id, started_by=self.user, config={},
                                  matcher=self.matcher, runs_dir=self.runs, **kw)

    # ------------------------------------------------------------------ update runs
    def update_request(self, ids, budget=1.0):
        return self.request(store.UPDATE, {
            "actor_ids": ids, "sector_codes": [],
            "update_options": {"scope": "general", "max_actors_per_run": 5, "fields": [],
                               "categories": [], "focus": ""}}, budget=budget, cadence="monthly")

    def reader(self, site, cost=0.21):
        page = site + "/about"
        reader = FakeReader({"why_matched": found("Works on water reuse for farms.", page),
                             "recent_activity": found("Opened a desalination pilot in 2026.", page)},
                            [site + "/", page])
        return lambda cap: (reader, SimpleNamespace(spent_usd=cost), "recorded-answers")

    def test_an_update_run_checks_and_writes_each_organization_within_its_ceiling(self):
        site = f"https://{self.tag}-delta.example.org"
        lab = self.org(f"Delta Water Lab {self.tag}", site=site)
        rid = self.update_request([lab])
        answer = self.run_now(rid, reader_factory=self.reader(site))
        self.assertTrue(answer["ok"], answer)
        run = self.get("SELECT * FROM directory.run WHERE run_id = %s", answer["run_id"])
        self.assertEqual((run["status"], run["trigger"], str(run["started_by"])),
                         ("Finished", "Manual", self.user))
        self.assertAlmostEqual(float(run["cost_usd"]), 0.21)
        self.assertEqual(run["state"]["actor_results"][0]["actor_id"], lab)
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])
        self.assertEqual((item["outcome"], str(item["saved_record_id"])), ("Updated existing", lab))
        self.assertEqual(self.get("SELECT match_reason FROM directory.organization WHERE record_id = %s",
                                  lab)["match_reason"], "Works on water reuse for farms.")
        usage = self.get("SELECT * FROM directory.usage WHERE run_id = %s", answer["run_id"])
        self.assertEqual((usage["status"], usage["kind"], str(usage["user_id"])),
                         ("complete", "Update request", self.user))
        self.assertAlmostEqual(float(usage["reserved_usd"]), 1.0)      # held: what was left
        self.assertAlmostEqual(float(usage["cost_usd"]), 0.21)         # settled: what it cost
        due = self.get("SELECT next_due_at FROM directory.request WHERE request_id = %s", rid)
        self.assertEqual(due["next_due_at"].date(), datetime.now(UTC).date() + timedelta(days=30))
        listed = next(r for r in du.list_requests(self.db.cursor())["requests"]
                      if r["subscription_id"] == rid)
        self.assertEqual(listed["runs"][0]["status"], "succeeded")
        self.assertEqual(listed["skip_reason"], "not_due")

    def test_complete_and_update_reads_each_organization_an_import_stored(self):
        # 15 Dec 2026: a Data Feed import on the new database, then Complete and Update.
        site = f"https://{self.tag}-imported.example.org"
        lab = self.org(f"Imported Water Lab {self.tag}", site=site)
        with self.db.cursor() as cur:
            cur.execute("INSERT INTO directory.request (kind, title, owner_user_id, scope, status) "
                        "VALUES ('Data Feed import', %s, %s, '{}', 'Ended') RETURNING request_id",
                        (f"Lab sheet {self.tag}", self.user))
            imported = cur.fetchone()["request_id"]
            cur.execute("INSERT INTO directory.run (request_id, status, trigger, started_by) "
                        "VALUES (%s, 'Finished', 'Manual', %s) RETURNING run_id", (imported, self.user))
            import_run = str(cur.fetchone()["run_id"])
            cur.execute("INSERT INTO directory.run_item (run_id, record_type, payload, outcome, "
                        "saved_record_id) VALUES (%s, 'organization', '{}', 'Saved', %s), "
                        "(%s, 'organization', '{}', 'Not saved', NULL)", (import_run, lab, import_run))
        answer = runner.complete_import(self.db, import_run, max_usd=0.50, config={},
                                        reader_factory=self.reader(site), runs_dir=self.runs)
        self.assertTrue(answer["ok"], answer)
        self.assertEqual((answer["organizations"], answer["spent_usd"]), (1, 0.21))
        done = answer["runs"][0]
        request = self.get("SELECT * FROM directory.request WHERE request_id = %s", done["request_id"])
        self.assertEqual(request["title"], f"Complete and Update: Lab sheet {self.tag}")
        self.assertEqual(str(request["owner_user_id"]), self.user)
        self.assertAlmostEqual(float(request["budget_usd"]), 0.50)
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", done["run_id"])
        self.assertEqual((item["outcome"], str(item["saved_record_id"])), ("Updated existing", lab))
        # Nothing stored, nothing to complete; an unknown import is refused.
        with self.db.cursor() as cur:
            cur.execute("UPDATE directory.run_item SET outcome = 'Not saved', saved_record_id = NULL "
                        "WHERE run_id = %s", (import_run,))
        self.assertEqual(runner.complete_import(self.db, import_run, max_usd=0.5, config={},
                                                runs_dir=self.runs)["runs"], [])
        with self.assertRaises(runner.RunRefused):
            runner.complete_import(self.db, str(uuid.uuid4()), max_usd=0.5, config={}, runs_dir=self.runs)

    def test_a_run_whose_ceiling_is_spent_stops_and_says_so(self):
        first = self.org(f"Delta Water Lab {self.tag}")
        second = self.org(f"Bay Water Lab {self.tag}")
        rid = self.update_request([first, second], budget=1.0)
        # The first read spends the whole ceiling: the second is never started.
        answer = self.run_now(rid, reader_factory=self.reader("https://unused.example.org", cost=1.0))
        self.assertEqual(answer["status"], "Stopped")
        run = self.get("SELECT error FROM directory.run WHERE run_id = %s", answer["run_id"])
        self.assertIn("spend ceiling", run["error"])
        self.assertIn("1 organization(s) not reached", run["error"])
        self.assertEqual(self.get("SELECT count(*) AS n FROM directory.usage WHERE run_id = %s",
                                  answer["run_id"])["n"], 1)
        self.assertEqual(self.get("SELECT count(*) AS n FROM directory.run_item WHERE run_id = %s",
                                  answer["run_id"])["n"], 1)

    # ------------------------------------------------------------------ find runs
    def find_request(self, **scope):
        return self.request(store.FIND, {"sector_codes": ["WATER"], "topic_ids": [],
                                         "focus_terms": ["desalination"], "state_code": "CA",
                                         "max_new_actors_per_run": 10, "discovery_entity": "actor",
                                         "discovery_options": {"pull_depth": "light"},
                                         "requested_by": "asker@test.invalid", **scope},
                            budget=2.0)

    def candidate(self, name, band, *, site=None, state="CA", fit=0.9):
        return {"entity_type": "actor", "score_band": band, "url": site or f"https://www.{uuid.uuid4().hex[:12]}.org",
                "title": name, "fit_score": fit, "triage_reason": "Runs a desalination pilot.",
                "sector_codes": ("WATER",), "score_breakdown": {"priority_score": 0.7},
                "record_preview": {"name": name, "website": site, "state": state,
                                   "description": f"{name} works on desalination.",
                                   "actor_category": "research_center",
                                   "match_reason": "Runs a desalination pilot in Fresno."}}

    def test_a_new_card_keeps_its_category_type_and_what_its_page_said(self):
        # 15 Dec 2026: seven New Request cards reached Review with no category type and
        # empty Technical Focus and Current Activities, though the page scorer read them.
        fresh = f"Desal Field Lab {self.tag}"
        found = self.candidate(fresh, "auto_high")
        found["record_preview"].update({
            "category_type": "independent_institute", "category_note": "No parent organization.",
            "primary_technical_focus": "Brackish groundwater desalination",
            "technical_approach": "Pilot-scale reverse osmosis trials",
            "current_activities": "Runs a 2026 pilot with Fresno growers"})
        found["hub_matches"] = ("Central Valley Water Hub",)
        rid = self.find_request()
        answer = self.run_now(rid, discover=self.discover([found]))
        self.assertTrue(answer["ok"], answer)
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])
        columns = self.get("SELECT payload FROM directory.review_item WHERE run_item_id = %s",
                           item["run_item_id"])["payload"]["columns"]
        self.assertEqual(columns["category"], LAB)
        self.assertEqual(columns["category_type"], "Independent")
        self.assertEqual(columns["technical_focus"], "Brackish groundwater desalination")
        self.assertEqual(columns["technical_approach"], "Pilot-scale reverse osmosis trials")
        self.assertTrue(columns["current_activities"])
        payload = self.get("SELECT payload FROM directory.review_item WHERE run_item_id = %s",
                           item["run_item_id"])["payload"]
        self.assertEqual(payload["suggested_hubs"], ["Central Valley Water Hub"])
        self.assertEqual(payload["links"], [])                          # a suggestion, never a link

    def test_the_search_is_told_what_the_directory_already_holds(self):
        # 30 Dec 2026: a request's places are for new records; what is held already ranks last.
        held, fresh = f"Delta Water Lab {self.tag}", f"Desal New Lab {self.tag}"
        self.org(held)
        asked = {}

        def discover(request, *, max_usd):
            for name in (held, fresh):
                asked[name] = request.already_known(self.candidate(name, "review"))
            asked["no name"] = request.already_known({"record_preview": {}})
            return {"candidates": [], "stats": {}, "cost_usd": 0.0}
        answer = self.run_now(self.find_request(), discover=discover)
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(asked, {held: True, fresh: False, "no name": False})

        fresh = f"Desal Other Lab {self.tag}"
        found = self.candidate(fresh, "auto_high")
        found["record_preview"]["category_type"] = "medical_school"   # a university's type
        rid = self.find_request()
        answer = self.run_now(rid, discover=self.discover([found]))
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])
        columns = self.get("SELECT payload FROM directory.review_item WHERE run_item_id = %s",
                           item["run_item_id"])["payload"]["columns"]
        self.assertNotIn("category_type", columns)

    def test_a_page_that_fails_the_request_is_set_aside_before_its_pages_are_read(self):
        # 15 Dec 2026: U.S. Geological Survey was held, and its site read paid for, on a
        # request for university research centers.
        asked = self.candidate(f"Desal Uni Center {self.tag}", "auto_high")
        asked["record_preview"]["request_checks"] = {
            "identity": "own_page", "requirements": [
                {"requirement": "a university research center", "met": "yes"}]}
        other = self.candidate(f"Federal Survey {self.tag}", "review")
        other["record_preview"]["request_checks"] = {
            "identity": "own_page", "requirements": [
                {"requirement": "a university research center", "met": "no",
                 "evidence": "a federal science agency"}]}
        read = []

        class Reader:
            def read(self, *, name, **kwargs):
                read.append(name)
                return SimpleNamespace(evidence={}, pages=[], error=None)

        rid = self.find_request()
        answer = self.run_now(rid, discover=self.discover([other, asked]),
                              reader_factory=lambda cap: (Reader(), None, "test"))
        self.assertTrue(answer["ok"], answer)
        items = {i["payload"]["name"]: i for i in self.all(
            "SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])}
        out = items[f"Federal Survey {self.tag}"]
        self.assertEqual(out["outcome"], "Rejected")
        self.assertIn("a university research center", out["outcome_note"])
        self.assertIsNone(self.get("SELECT 1 FROM directory.review_item WHERE run_item_id = %s",
                                   out["run_item_id"]))
        self.assertEqual(items[f"Desal Uni Center {self.tag}"]["outcome"], "Waiting in Review")
        self.assertEqual(read, [f"Desal Uni Center {self.tag}"])          # only what was asked is read

    def discover(self, candidates, cost=0.37, seen=None):
        def run(request, *, max_usd):
            if seen is not None:
                seen.append((request, max_usd))
            return {"status": "succeeded", "stats": {"search_results_unique": 12},
                    "queries": ["desalination California"], "candidates": candidates,
                    "cost_usd": cost}
        return run

    def test_a_find_run_holds_new_records_in_review_and_sets_aside_what_is_known(self):
        known_site = f"https://{self.tag}-known.example.org"
        known = self.org(f"Known Desal Lab {self.tag}", site=known_site)
        rid = self.find_request()
        seen = []
        fresh = f"Center {uuid.uuid4().hex}"           # close to no name already in the database
        candidates = [self.candidate(fresh, "auto_high"),
                      self.candidate(f"Known Desal Lab {self.tag}", "review", site=known_site),
                      self.candidate(f"Irrelevant Blog {self.tag}", "auto_low")]
        FakeSMTP.sent = []
        answer = self.run_now(rid, discover=self.discover(candidates, seen=seen),
                          environ={"GHUS_SMTP_HOST": "smtp.test.invalid",
                                   "GHUS_NOTIFY_FROM": "compass@test.invalid"},
                          smtp_factory=FakeSMTP)
        self.assertTrue(answer["ok"], answer)
        request, cap = seen[0]
        self.assertEqual(cap, 2.0)                                     # the request's own ceiling
        self.assertEqual(list(request.sector_codes), ["WATER"])        # only the scope it asked
        items = {i["payload"]["name"]: i for i in self.all(
            "SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])}
        self.assertEqual(set(items), {fresh, f"Known Desal Lab {self.tag}"})
        new = items[fresh]
        self.assertEqual((new["outcome"], new["match_strength"]), ("Waiting in Review", "Strong"))
        self.assertEqual(new["why_matched"], "Runs a desalination pilot in Fresno.")
        card = self.get("SELECT * FROM directory.review_item WHERE run_item_id = %s", new["run_item_id"])
        self.assertEqual((card["kind"], card["status"], str(card["owner_user_id"])),
                         ("New record", "Waiting", self.user))
        self.assertEqual(card["payload"]["origin"], "Monitor and Update")
        self.assertEqual(card["payload"]["columns"]["primary_sector"], "Water")
        self.assertEqual(card["payload"]["columns"]["category"], LAB)
        dup = items[f"Known Desal Lab {self.tag}"]
        self.assertEqual(dup["outcome"], "Duplicate")
        self.assertIn(f"Known Desal Lab {self.tag}", dup["outcome_note"])
        self.assertIsNone(self.get("SELECT 1 FROM directory.review_item WHERE run_item_id = %s",
                                   dup["run_item_id"]))
        self.assertIsNone(self.get("SELECT 1 FROM directory.record WHERE name = %s", fresh))  # an agent never adds a record
        run = self.get("SELECT * FROM directory.run WHERE run_id = %s", answer["run_id"])
        self.assertEqual(run["counts"], {"found": 12, "duplicates": 1, "held": 1, "review_items": 1,
                                         "failed": 0})
        self.assertAlmostEqual(float(run["cost_usd"]), 0.37)
        self.assertEqual(run["state"]["light_pull"], runner.NO_READER)   # no AI key in tests: never a real call
        self.assertTrue(answer["notified"]["sent"])
        self.assertEqual(FakeSMTP.sent[0]["To"], "asker@test.invalid")
        from agents.collection import directory_requests as drq
        listed = next(r for r in drq.list_requests(self.db.cursor())["requests"]
                      if r["subscription_id"] == rid)
        self.assertEqual([r["name"] for r in listed["results"]], [fresh])
        self.assertEqual(listed["results"][0]["candidate_id"], str(card["review_item_id"]))
        self.assertEqual(listed["excluded"][0]["triage_verdict"], "duplicate")
        self.assertEqual(listed["runs"][0]["found_count"], 12)

    def test_the_light_pull_reads_each_new_organization_and_fills_only_empty_fields(self):
        known_site = f"https://{self.tag}-known2.example.org"
        self.org(f"Known Brine Lab {self.tag}", site=known_site)
        rid = self.find_request()
        site = f"https://{self.tag}-fresh.example.org"
        fresh = f"Brine Center {uuid.uuid4().hex}"
        page = site + "/about"
        calls = []

        class Counting(FakeReader):
            def read(self, **kwargs):
                calls.append(kwargs)
                return super().read(**kwargs)

        reader = Counting({"why_matched": found("Something else entirely.", page),
                           "recent_activity": found("Opened a brine pilot in Fresno in 2026.", page),
                           "main_funders": found("NSF; USDA", page),
                           "location": found("Fresno, CA, United States", site + "/contact"),
                           "funding_signal": {"collection_state": "not_found"}},
                          [site + "/", page, site + "/contact"])
        candidates = [self.candidate(fresh, "auto_high", site=site, state=None),
                      self.candidate(f"Known Brine Lab {self.tag}", "review", site=known_site)]
        answer = self.run_now(rid, discover=self.discover(candidates, cost=0.30),
                              reader_factory=lambda cap: (reader, SimpleNamespace(spent_usd=0.12), "recorded"))
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(len(calls), 1)                       # the duplicate is never read
        self.assertEqual(calls[0]["website"], site)
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s AND payload->>'name' = %s",
                        answer["run_id"], fresh)
        self.assertEqual(sorted(item["payload"]["light_pull"]["filled"]),
                         ["location", "main_funders", "recent_activity"])
        card = self.get("SELECT payload FROM directory.review_item WHERE run_item_id = %s",
                        item["run_item_id"])["payload"]
        columns = card["columns"]
        self.assertEqual(columns["match_reason"], "Runs a desalination pilot in Fresno.")   # never overwritten
        self.assertEqual((columns["recent_activity"], columns["main_funders"], columns["city"], columns["state"]),
                         ("Opened a brine pilot in Fresno in 2026.", ["NSF", "USDA"], "Fresno", "CA"))
        self.assertNotIn("funding_signal", columns)            # not found stays empty
        pages = {s["url"]: s["supports"] for s in card["sources"]}
        self.assertIn("Light Pull", pages[page])
        self.assertIn("location", pages[site + "/contact"])
        usage = self.all("SELECT stage, status, cost_usd FROM directory.usage WHERE run_id = %s ORDER BY usage_id",
                         answer["run_id"])
        self.assertEqual([(u["stage"], u["status"], float(u["cost_usd"])) for u in usage],
                         [("search", "complete", 0.30), ("light pull", "complete", 0.12)])
        run = self.get("SELECT * FROM directory.run WHERE run_id = %s", answer["run_id"])
        self.assertEqual(run["state"]["light_pull"],
                         "Own pages read for 1 of 1 organizations held: 3 empty fields filled.")
        self.assertAlmostEqual(float(run["cost_usd"]), 0.42)

    def test_a_card_with_no_category_type_gets_one_from_its_own_pages(self):
        """16 Dec 2026 (GHUS): a card the search page left without a type reached Review as
        Pending Classification; the type is now chosen from the official pages read."""
        from unittest import mock

        from agents.collection import directory_proposals as dp

        rid = self.find_request()
        site = f"https://{self.tag}-typed.example.org"
        fresh = f"Typed Brine Center {uuid.uuid4().hex}"
        reader = FakeReader({"recent_activity": found("Opened a pilot in 2026.", site + "/news")},
                            [site + "/", site + "/about"])
        reader.client = object()
        seen = {}

        def type_of(cur, client, org, read):
            seen.update(org=org, client=client)
            cur.execute("SELECT name FROM directory.category_type WHERE category = %s AND active "
                        "ORDER BY name LIMIT 1", (org["category"],))
            return ({"type_name": cur.fetchone()["name"], "category_note": None,
                     "source_url": site + "/about"}, None)

        with mock.patch.object(dp, "type_of", side_effect=type_of):
            answer = self.run_now(rid, discover=self.discover([self.candidate(fresh, "auto_high", site=site)],
                                                              cost=0.30),
                                  reader_factory=lambda cap: (reader, SimpleNamespace(spent_usd=0.05), "recorded"))
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(seen["org"]["category"], LAB)
        self.assertIs(seen["client"], reader.client)
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s AND payload->>'name' = %s",
                        answer["run_id"], fresh)
        card = self.get("SELECT payload FROM directory.review_item WHERE run_item_id = %s",
                        item["run_item_id"])["payload"]
        self.assertTrue(card["columns"].get("category_type"))
        self.assertIn("category_type", item["payload"]["light_pull"]["filled"])
        pages = {s["url"]: s["supports"] for s in card["sources"]}
        self.assertIn("category_type", pages[site + "/about"])

    def test_a_request_that_opted_out_of_the_light_pull_reads_nothing(self):
        rid = self.find_request(discovery_options={"pull_depth": "none"})

        def refuse(cap):
            raise AssertionError("no page may be read")

        answer = self.run_now(rid, discover=self.discover([self.candidate(f"Center {uuid.uuid4().hex}", "auto_high",
                                                                          site=f"https://{self.tag}-x.example.org")]),
                              reader_factory=refuse)
        run = self.get("SELECT * FROM directory.run WHERE run_id = %s", answer["run_id"])
        self.assertEqual((run["counts"]["held"], run["state"].get("light_pull")), (1, None))

    def test_a_record_that_may_be_one_already_there_waits_as_a_possible_duplicate(self):
        there = self.org(f"Sacramento Desal Institute {self.tag}", state="TX")
        rid = self.find_request()
        answer = self.run_now(rid, discover=self.discover(
            [self.candidate(f"Sacramento Desal Institute {self.tag}", "auto_high")]))
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])
        card = self.get("SELECT * FROM directory.review_item WHERE run_item_id = %s", item["run_item_id"])
        self.assertEqual((card["kind"], str(card["other_record_id"])), ("Possible duplicate", there))
        self.assertEqual(item["outcome"], "Waiting in Review")

    def test_a_failed_search_is_said_on_its_run_and_its_money_counted_at_what_was_held(self):
        rid = self.find_request()

        def broken(request, *, max_usd):
            raise RuntimeError("search provider unreachable")

        answer = self.run_now(rid, discover=broken)
        self.assertFalse(answer["ok"])
        run = self.get("SELECT * FROM directory.run WHERE run_id = %s", answer["run_id"])
        self.assertEqual(run["status"], "Failed")
        self.assertIn("unreachable", run["error"])
        usage = self.get("SELECT * FROM directory.usage WHERE run_id = %s", answer["run_id"])
        self.assertEqual((usage["status"], float(usage["cost_usd"])), ("complete", 2.0))

    def test_a_failed_pipeline_is_counted_at_what_its_meter_spent(self):
        # 15 Dec 2026: a run whose search never reached the service was booked at its whole
        # $3.00 hold. The real pipeline says what its meter counted, and that is settled.
        rid = self.find_request()

        def stopped(request, *, max_usd):
            raise runner.DiscoverFailed("APITimeoutError: could not connect", 0.12)

        answer = self.run_now(rid, discover=stopped)
        self.assertFalse(answer["ok"])
        usage = self.get("SELECT * FROM directory.usage WHERE run_id = %s", answer["run_id"])
        self.assertEqual((usage["status"], float(usage["cost_usd"])), ("complete", 0.12))
        self.assertIn("could not connect", usage["error"])

    def test_the_page_scorer_is_given_the_new_databases_categories_and_hubs(self):
        # 15 Dec 2026: a New Request for organizations stopped at "actor rubric pipeline
        # requires actor types loaded from the database": the runner has no session.
        with psycopg.connect(URL, row_factory=dict_row) as conn:
            reference = runner.find_reference(conn)
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) AS n FROM directory.category")
                categories = cur.fetchone()["n"]
                cur.execute("SELECT count(*) AS n FROM directory.hub WHERE coalesce(name, '') <> ''")
                hubs = cur.fetchone()["n"]
        self.assertEqual(len(reference["actor_type_enum"]), categories)
        self.assertIn("university_academic", reference["actor_type_enum"])
        self.assertEqual(len(reference["hub_names"]), hubs)

    def test_an_event_request_holds_events_with_their_sponsor_linked(self):
        sponsor = self.org(f"Western Water Council {self.tag}")
        known = f"Desal Week {uuid.uuid4().hex}"
        rid = self.find_request(discovery_entity="event", discovery_options={})
        record = self.get("SELECT record_id FROM directory.record WHERE record_id = %s", sponsor)
        self.assertIsNotNone(record)
        # An event already in the Directory, same name and day.
        eid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'event', %s, 'Manual', 'Verified')", (eid, known))
        self.db.execute("INSERT INTO directory.event (record_id, name, start_date) VALUES (%s, %s, '2027-03-04')",
                        (eid, known))
        fresh = f"Salinity Summit {uuid.uuid4().hex}"
        seen = []
        events = [
            {"entity_type": "event", "score_band": "auto_high", "url": f"https://{self.tag}.example.org/summit",
             "title": fresh, "fit_score": 0.8, "triage_reason": "A California water summit.",
             "record_preview": {"title": fresh, "event_type": "summit", "start_date": "2027-05-12",
                                "end_date": "2027-05-13", "recurring_pattern": "Annual",
                                "location": "Fresno Convention Center", "city": "Fresno", "state": "California",
                                "country": "USA", "website": f"https://{self.tag}.example.org/summit",
                                "access_type": ["Paid", "Members only", "Lottery"],
                                "thematic_focus": ["desalination", "brine"], "sector_codes": ["WATER"],
                                "sponsoring_orgs": [f"Western Water Council {self.tag}", "Somebody Unknown"],
                                "event_type_note": "ignored"}},
            {"entity_type": "event", "score_band": "review", "url": "https://desal.example.org",
             "title": known, "record_preview": {"title": known, "start_date": "2027-03-04"}},
            {"entity_type": "actor", "score_band": "auto_high", "url": "https://not-an-event.example.org",
             "title": "An organization", "record_preview": {"name": "An organization"}},
        ]
        answer = self.run_now(rid, discover=self.discover(events, seen=seen))
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(seen[0][0].entity, "event")
        items = {i["payload"]["name"]: i for i in self.all(
            "SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])}
        self.assertEqual(set(items), {fresh, known})                 # only the events
        self.assertEqual(items[known]["outcome"], "Duplicate")
        new = items[fresh]
        self.assertEqual((new["record_type"], new["outcome"]), ("event", "Waiting in Review"))
        card = self.get("SELECT * FROM directory.review_item WHERE run_item_id = %s", new["run_item_id"])
        columns = card["payload"]["columns"]
        self.assertEqual((card["kind"], card["payload"]["record_type"]), ("New record", "event"))
        self.assertEqual({k: columns.get(k) for k in ("event_type", "start_date", "frequency", "venue", "city",
                                                      "state", "country", "access_type", "sponsors")},
                         {"event_type": "Summit", "start_date": "2027-05-12", "frequency": "Annual",
                          "venue": "Fresno Convention Center", "city": "Fresno", "state": "CA",
                          "country": "United States", "access_type": ["Paid", "Members only"],
                          "sponsors": [f"Western Water Council {self.tag}", "Somebody Unknown"]})
        self.assertEqual([(l["type"], l["other_record_id"], l["outgoing"]) for l in card["payload"]["links"]],
                         [("sponsors", sponsor, False)])
        self.assertIn("Somebody Unknown", card["payload"]["note"])
        self.assertIsNone(self.get("SELECT 1 FROM directory.record WHERE name = %s", fresh))   # held, not added
        run = self.get("SELECT * FROM directory.run WHERE run_id = %s", answer["run_id"])
        self.assertIsNone(run["state"].get("light_pull"))
        # A person verifies it: the event is added with its sponsor linked.
        from writer import Who
        from writer import review as wr
        added = wr.add_new(self.db, Who.person(self.user), str(card["review_item_id"]))
        event = self.get("SELECT e.*, r.status FROM directory.event e JOIN directory.record r USING (record_id) "
                         "WHERE e.record_id = %s", added["record_id"])
        self.assertEqual((event["status"], event["event_type"], event["sectors"], event["access_type"]),
                         ("Verified", "Summit", ["Water"], ["Paid", "Members only"]))
        link = self.get("SELECT from_record_id::text, type FROM directory.relationship WHERE to_record_id = %s",
                        added["record_id"])
        self.assertEqual((link["from_record_id"], link["type"]), (sponsor, "sponsors"))

    def test_a_people_request_holds_people_affiliated_with_their_organization(self):
        employer = self.org(f"Delta Water Institute {self.tag}")
        rid = self.find_request(discovery_entity="person", discovery_options={})
        name = f"Amina {uuid.uuid4().hex[:10].capitalize()} Rahal"
        seen = []
        people = [{"entity_type": "person", "score_band": "auto_high", "url": f"https://{self.tag}.example.org/amina",
                   "title": name, "fit_score": 0.9, "triage_reason": "Leads brine research.",
                   "record_preview": {"name": name, "role": "Research Director",
                                      "affiliation": f"Delta Water Institute {self.tag}",
                                      "public_profile_url": f"https://{self.tag}.example.org/amina",
                                      "research_area": "brine management; desalination"}}]
        answer = self.run_now(rid, discover=self.discover(people, seen=seen))
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(seen[0][0].entity, "person")
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", answer["run_id"])
        self.assertEqual((item["record_type"], item["outcome"]), ("person", "Waiting in Review"))
        card = self.get("SELECT * FROM directory.review_item WHERE run_item_id = %s", item["run_item_id"])
        self.assertEqual(card["payload"]["columns"], {
            "full_name": name, "title": "Research Director", "organization": f"Delta Water Institute {self.tag}",
            "public_profile_url": f"https://{self.tag}.example.org/amina",
            "topics": ["brine management", "desalination"]})
        self.assertEqual(card["payload"]["sector"], "Water")              # the request's sector
        self.assertEqual([(l["type"], l["other_record_id"], l["outgoing"], l["role"])
                          for l in card["payload"]["links"]],
                         [("affiliated with", employer, True, "Research Director")])
        # The same person found again waits once.
        again = self.run_now(rid, discover=self.discover(people))
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", again["run_id"])
        self.assertEqual(item["outcome"], "Duplicate")

    # ------------------------------------------------------------------ when a run may start
    def test_a_paused_or_running_request_does_not_start_again(self):
        rid = self.find_request()
        self.db.execute("INSERT INTO directory.run (request_id, status) VALUES (%s, 'Running')", (rid,))
        with self.assertRaises(runner.RunRefused) as busy:
            self.run_now(rid, discover=self.discover([]))
        self.assertIn("already running", str(busy.exception))
        other = self.find_request()
        self.db.execute("UPDATE directory.request SET status = 'Paused' WHERE request_id = %s", (other,))
        with self.assertRaises(runner.RunRefused):
            self.run_now(other, discover=self.discover([]))

    def test_the_schedule_runs_only_what_is_due_and_a_dry_run_writes_nothing(self):
        due = self.find_request()
        later = self.find_request()
        self.db.execute("UPDATE directory.request SET next_due_at = now() + interval '3 days' "
                        "WHERE request_id = %s", (later,))
        with self.db.cursor() as cur:
            ids = [str(r["request_id"]) for r in runner.due_requests(cur)]
        self.assertIn(due, ids)
        self.assertNotIn(later, ids)
        out = io.StringIO()
        with patch.dict(os.environ, {"DATABASE_URL": URL}), contextlib.redirect_stdout(out):
            runner.main(["--request-id", due])
        answer = json.loads(out.getvalue())
        self.assertFalse(answer["live"])
        self.assertEqual(answer["would_run"][0]["request_id"], due)
        self.assertIsNone(self.get("SELECT 1 FROM directory.run WHERE request_id = %s", due))

    def test_a_live_run_on_a_shared_database_needs_its_permission(self):
        out = io.StringIO()
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://x@db.example.org/compass"}), \
                contextlib.redirect_stdout(out):
            code = runner.main(["--due", "--live"])
        self.assertEqual(code, 2)
        self.assertIn("--allow-shared-database", out.getvalue())


if __name__ == "__main__":
    unittest.main()
