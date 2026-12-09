"""Organization updates on the new database (9 Dec 2026): plan, check, apply.

The reader is a fake with recorded answers: no page is fetched and no AI call is made.
Everything else is real: the plan rules, the comparison, and the writes through
``writer.agent`` into a throwaway local database (WRITER_TEST_DATABASE_URL, migrations
000-012); never the new Supabase project or the live one. Skipped without it.
"""
import inspect
import os
import tempfile
import unittest
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row

from agents.collection import directory_updates as du

du._repo_on_path()
from writer import Who, WriterError  # noqa: E402
from writer import agent as wa  # noqa: E402

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
LAB = "Research Center / Institute / Laboratory"
SITE = "https://lab-{tag}.example.org"


def found(value, page):
    return {"collection_state": "found", "value": value, "source_url": page,
            "confidence": "high", "date_read": datetime.now(UTC).date().isoformat()}


class FakeReader:
    """What the update reader would have read: these pages, these values."""

    def __init__(self, evidence, pages):
        self.evidence, self.pages, self.asked = evidence, pages, []
        self.client = None

    def read(self, **kwargs):
        self.asked.append(kwargs)
        return SimpleNamespace(pages=self.pages, evidence=self.evidence, rejected={}, texts={},
                               followups=[], sources={}, attempts=[], error=None)


class WithoutDatabaseTests(unittest.TestCase):
    def test_the_agent_writes_records_only_through_the_writer(self):
        source = inspect.getsource(du)
        for table in ("organization", "record ", "record_source", "review_item", "relationship",
                      "decision", "change_log"):
            self.assertNotIn(f"INSERT INTO directory.{table}", source)
            self.assertNotIn(f"UPDATE directory.{table}", source)

    def test_every_box_read_has_its_column_or_is_said_to_have_none(self):
        self.assertEqual(du.column_of("why_matched"), "match_reason")
        self.assertEqual(du.column_of("international_connection"), "international_connections")
        self.assertEqual(du.column_of("hospital_type_scale"), "hospital_scale")   # one box, two columns
        self.assertIsNone(du.column_of("topic_research_focus"))                    # no column

    def test_a_person_is_not_an_agent(self):
        with self.assertRaises(WriterError):
            wa.fill_empty(None, Who.person(str(uuid.uuid4())), str(uuid.uuid4()), {"city": "Davis"})


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True, row_factory=dict_row)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.user = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (self.user,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Update Tester', 'editor', 'Active')",
                        (self.user, f"{self.user}@test.invalid"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)
        self.tag = uuid.uuid4().hex[:6]
        self.site = SITE.format(tag=self.tag)

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def all(self, sql, *params):
        return self.db.execute(sql, params).fetchall()

    def lab(self, *, website=True, funders_by_person=True):
        rid = str(uuid.uuid4())
        name = f"Delta Water Lab {self.tag}"
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        self.db.execute("INSERT INTO directory.organization (record_id, name, category, state, website, "
                        "primary_sector, description) VALUES (%s, %s, %s, 'CA', %s, 'Water', 'A lab.')",
                        (rid, name, LAB, self.site if website else None))
        if funders_by_person:
            with self.db.transaction():
                self.db.execute("SELECT set_config('directory.user_id', %s, true)", (self.user,))
                self.db.execute("UPDATE directory.organization SET main_funders = %s WHERE record_id = %s",
                                (["National Science Foundation"], rid))
        return rid

    def plan(self, rid, **kw):
        with self.db.cursor() as cur:
            return du.plan_update(cur, actor_id=rid, config={}, runs_dir=self.runs, **kw)

    def check(self, rid, evidence, **kw):
        reader = FakeReader(evidence, [self.site + "/", self.site + "/about"])
        factory = lambda cap: (reader, SimpleNamespace(spent_usd=0.21), "recorded-answers")  # noqa: E731
        with self.db.cursor() as cur:
            return du.check_update(cur, actor_id=rid, config={}, reader_factory=factory,
                                   runs_dir=self.runs, **kw), reader

    def apply(self, check_id, **kw):
        return du.apply_check(self.db, check_id, owner=self.user, runs_dir=self.runs, config={}, **kw)

    def evidence(self):
        page = self.site + "/about"
        return {"why_matched": found("Works on water reuse for farms.", page),
                "recent_activity": found("Opened a desalination pilot in March 2026.", page),
                "location": found("Davis, CA", page),
                "main_funders": found("Department of Energy; Walton Family Foundation", page),
                "funding_signal": {"collection_state": "not_found"}}

    # ---------------------------------------------------------------- plan
    def test_the_plan_reads_only_fields_the_new_database_has(self):
        plan = self.plan(self.lab())
        self.assertTrue(plan["ok"], plan.get("error"))
        self.assertEqual(plan["actor"]["actor_category"], "research_center")
        self.assertEqual(plan["topic"]["name"], "Water")
        self.assertIn("main_funders", plan["fields"])
        self.assertNotIn("topic_research_focus", plan["fields"])
        self.assertIn("topic_research_focus", [s["field"] for s in plan["skipped"]])
        self.assertIn("never more than", plan["summary"].lower())

    def test_missing_information_skips_what_is_filled(self):
        plan = self.plan(self.lab(), scope="missing")
        self.assertNotIn("main_funders", plan["fields"])
        self.assertIn("recent_activity", plan["fields"])

    def test_refusals_say_why(self):
        self.assertIn("no website", self.plan(self.lab(website=False))["error"])
        self.assertIn("Deep Pull", self.plan(self.lab(), depth="deep")["error"])
        self.assertEqual(self.plan(str(uuid.uuid4()))["error"], "No organization with that id.")

    # ---------------------------------------------------------------- check and apply
    def test_check_writes_nothing_and_apply_fills_or_asks(self):
        rid = self.lab()
        before = self.get("SELECT count(*) AS n FROM directory.change_log WHERE record_id = %s", rid)["n"]
        answer, reader = self.check(rid, self.evidence())
        self.assertTrue(answer["ok"], answer.get("error"))
        self.assertEqual(reader.asked[0]["actor_category"], "research_center")
        outcomes = {f["field"]: f["outcome"] for f in answer["findings"]}
        self.assertEqual(outcomes["why_matched"], "new")
        self.assertEqual(outcomes["main_funders"], "protected")        # a person's value
        self.assertEqual(outcomes["funding_signal"], "not_found")
        after = self.get("SELECT count(*) AS n FROM directory.change_log WHERE record_id = %s", rid)["n"]
        self.assertEqual(before, after)
        self.assertIsNone(self.get("SELECT 1 FROM directory.request WHERE scope->>'record_id' = %s", rid))

        self.db.execute("INSERT INTO directory.usage (user_id, kind, trigger, reference, cost_usd, cost_basis, "
                        "status) VALUES (%s, 'Record check', 'Manual', %s, 0.21, 'check_result', 'complete')",
                        (self.user, answer["check_id"]))
        result = self.apply(answer["check_id"])
        self.assertTrue(result["ok"], result)
        org = self.get("SELECT * FROM directory.organization WHERE record_id = %s", rid)
        self.assertEqual(org["match_reason"], "Works on water reuse for farms.")
        self.assertIsNotNone(org["recent_activity"])
        self.assertEqual(org["city"], "Davis")                          # filled beside its state
        self.assertEqual(org["main_funders"], ["National Science Foundation"])   # never replaced
        # Who and which run, field by field, in the change log; the page as each field's source.
        logged = self.all("SELECT field_name, changed_by_agent, run_id::text AS run_id FROM directory.change_log "
                          "WHERE record_id = %s AND changed_by_agent IS NOT NULL", rid)
        self.assertEqual({r["field_name"] for r in logged}, {"match_reason", "recent_activity", "city"})
        self.assertEqual({r["changed_by_agent"] for r in logged}, {du.AGENT})
        self.assertEqual({r["run_id"] for r in logged}, {result["run_id"]})
        page = self.get("SELECT s.url FROM directory.record_source rs JOIN directory.source s USING (source_id) "
                        "WHERE rs.record_id = %s AND rs.field_name = 'match_reason'", rid)
        self.assertEqual(page["url"], self.site + "/about")
        # The person's value waits in Review, on the person's page, with its run.
        card = self.get("SELECT * FROM directory.review_item WHERE record_id = %s AND kind = 'New value'", rid)
        self.assertEqual(card["field_name"], "main_funders")
        self.assertEqual(card["proposed_value"], ["Department of Energy", "Walton Family Foundation"])
        self.assertEqual(str(card["owner_user_id"]), self.user)
        self.assertEqual(str(card["run_id"]), result["run_id"])
        self.assertEqual(result["review_items"], 1)
        # The check as a Record check: request, run, run_item; its usage row on the run.
        run = self.get("SELECT u.*, q.kind, q.owner_user_id FROM directory.run u JOIN directory.request q "
                       "USING (request_id) WHERE u.run_id = %s", result["run_id"])
        self.assertEqual((run["kind"], run["status"], str(run["owner_user_id"])), ("Record check", "Finished", self.user))
        self.assertEqual(float(run["cost_usd"]), 0.21)
        item = self.get("SELECT * FROM directory.run_item WHERE run_id = %s", result["run_id"])
        self.assertEqual((item["outcome"], str(item["saved_record_id"])), ("Updated existing", rid))
        self.assertEqual(str(card["run_item_id"]), str(item["run_item_id"]))
        usage = self.get("SELECT run_id::text AS run_id FROM directory.usage WHERE reference = %s", answer["check_id"])
        self.assertEqual(usage["run_id"], result["run_id"])
        # Applied twice: nothing more.
        again = self.apply(answer["check_id"])
        self.assertEqual(again["note"], "Everything in this check was already written.")
        self.assertEqual(self.get("SELECT count(*) AS n FROM directory.review_item WHERE record_id = %s", rid)["n"], 1)

    def test_the_one_off_list_shows_the_update(self):
        rid = self.lab()
        answer, _ = self.check(rid, self.evidence())
        result = self.apply(answer["check_id"])
        with self.db.cursor() as cur:
            listed = [r for r in du.one_time_updates(cur, limit=200) if r["run_id"] == result["run_id"]]
        self.assertEqual(listed[0]["actor_id"], rid)
        self.assertEqual(listed[0]["owner_user_id"], self.user)
        self.assertEqual(listed[0]["check_id"], answer["check_id"])

    def test_a_better_description_waits_in_review(self):
        rid = self.lab(funders_by_person=False)
        with patch("agents.collection.description_upgrade.propose",
                   return_value={"text": "A research laboratory working on water reuse for farms."}):
            answer, _ = self.check(rid, {"why_matched": found("Water reuse.", self.site + "/")})
        result = self.apply(answer["check_id"])
        card = self.get("SELECT * FROM directory.review_item WHERE record_id = %s AND field_name = 'description'", rid)
        self.assertEqual(card["current_value"], "A lab.")
        self.assertEqual(self.get("SELECT description FROM directory.organization WHERE record_id = %s", rid)
                         ["description"], "A lab.")
        self.assertEqual(result["review_items"], 1)

    def test_an_old_check_is_not_written(self):
        rid = self.lab()
        answer, _ = self.check(rid, self.evidence())
        later = datetime(2100, 1, 1, tzinfo=UTC)
        self.assertIn("older than", self.apply(answer["check_id"], now=later)["error"])


if __name__ == "__main__":
    unittest.main()
