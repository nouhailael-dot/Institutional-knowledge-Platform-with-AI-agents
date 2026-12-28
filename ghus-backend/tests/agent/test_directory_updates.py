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

    def lab(self, *, website=True, funders_by_person=True, status="Verified"):
        rid = str(uuid.uuid4())
        name = f"Delta Water Lab {self.tag}"
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', %s)", (rid, name, status))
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
        # 16 Dec 2026: every approved field is read; its research focus is its Technical
        # Focus and its projects go to Current Activities, the one list of projects.
        for box in ("primary_technical_focus", "technical_approach", "current_activities",
                    "alternate_names", "additional_sectors"):
            self.assertIn(box, plan["fields"])
        self.assertNotIn("active_recent_projects", plan["fields"])
        self.assertIn("never more than", plan["summary"].lower())

    def test_missing_information_skips_what_is_filled(self):
        plan = self.plan(self.lab(), scope="missing")
        self.assertNotIn("main_funders", plan["fields"])
        self.assertIn("recent_activity", plan["fields"])

    def test_refusals_say_why(self):
        self.assertIn("no website", self.plan(self.lab(website=False))["error"])
        deep = self.plan(self.lab(status="Pending review"), depth="deep")
        self.assertFalse(deep["can_check"])
        self.assertIn("verified", deep["refusal"])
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

    # ---------------------------------------------------------------- Deep Pull
    def deep_evidence(self):
        page = self.site + "/research"
        return {"research_themes": found(["Water reuse", "Desalination"], page),
                "recent_projects_outputs": found("A 2026 pilot with Yolo County farms.", page)}

    def deep_check(self, rid):
        with patch("agents.collection.description_upgrade.propose") as described:
            answer, reader = self.check(rid, self.deep_evidence(), depth="deep")
        described.assert_not_called()                  # a Deep Pull reads its items only
        return answer, reader

    def test_a_deep_pull_waits_in_review_then_is_kept_with_its_run(self):
        rid = self.lab()
        plan = self.plan(rid, depth="deep")
        self.assertTrue(plan["can_check"], plan.get("refusal"))
        self.assertEqual(plan["fields"], ["research_themes", "recent_projects_outputs",
                                          "validation_facilities", "funded_initiatives"])
        self.assertEqual(plan["schema_size"], 9)
        self.assertIn("no field for Deep Pull", plan["kept"])
        logged = "SELECT count(*) AS n FROM directory.change_log WHERE record_id = %s"
        before = self.get(logged, rid)["n"]
        answer, reader = self.deep_check(rid)
        self.assertTrue(answer["ok"], answer.get("error"))
        self.assertEqual(reader.asked[0]["fields"], plan["fields"])
        waiting = answer["deep_check"]
        self.assertEqual(waiting["actor_id"], rid)
        self.assertIn("kept with its run", waiting["kept"])
        self.assertEqual(self.get(logged, rid)["n"], before)          # the read writes nothing
        self.assertIsNone(self.get("SELECT 1 FROM directory.request WHERE scope->>'record_id' = %s", rid))
        found_again = du.au.pending_deep_check(rid, runs_dir=self.runs, config={})
        self.assertEqual(found_again["check"]["check_id"], answer["check_id"])

        result = self.apply(answer["check_id"], reviewer="Ismail",
                            edits={"recent_projects_outputs": "A 2026 pilot with three farms.",
                                   "validation_facilities": None})
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual({r["field"]: r["actual"] for r in result["results"]}["recent_projects_outputs"],
                         "edited")
        item = self.get("SELECT i.payload, i.outcome, i.outcome_note, u.status, q.scope, q.title "
                        "FROM directory.run_item i JOIN directory.run u USING (run_id) "
                        "JOIN directory.request q USING (request_id) WHERE u.run_id = %s",
                        result["run_id"])
        boxes = item["payload"]["deep_pull"]
        self.assertEqual(boxes["research_themes"]["value"], ["Water reuse", "Desalination"])
        self.assertEqual(boxes["research_themes"]["source_url"], self.site + "/research")
        self.assertEqual(boxes["recent_projects_outputs"],
                         {"collection_state": "found", "value": "A 2026 pilot with three farms.",
                          "source_url": self.site + "/research", "confidence": "high",
                          "origin": "ghus_manual", "by": "Ismail"})
        self.assertNotIn("validation_facilities", boxes)                 # left out by the reviewer
        self.assertEqual(item["payload"]["verified"]["by"], "Ismail")
        self.assertEqual((item["outcome"], item["status"], item["scope"]["depth"]),
                         ("Not saved", "Finished", "deep"))
        self.assertTrue(item["title"].startswith("Deep Pull"))
        self.assertEqual(self.get(logged, rid)["n"], before)          # the record is not changed
        self.assertIsNone(du.au.pending_deep_check(rid, runs_dir=self.runs, config={})["check"])
        self.assertIn("already verified", self.apply(answer["check_id"], reviewer="Ismail")["note"])
        # The next Deep Pull reads what is still unrecorded first.
        again = self.plan(rid, depth="deep")
        self.assertNotIn("research_themes", again["fields"])
        self.assertNotIn("recent_projects_outputs", again["fields"])

    def test_a_rejected_deep_pull_is_not_kept(self):
        rid = self.lab()
        answer, _ = self.deep_check(rid)
        rejected = du.au.reject_check(answer["check_id"], reviewer="Ismail", runs_dir=self.runs)
        self.assertTrue(rejected["ok"])
        self.assertIn("rejected", self.apply(answer["check_id"], reviewer="Ismail")["error"])
        self.assertIsNone(self.get("SELECT 1 FROM directory.request WHERE scope->>'record_id' = %s", rid))

    def test_a_deep_pull_is_not_kept_once_the_organization_is_no_longer_verified(self):
        rid = self.lab()
        answer, _ = self.deep_check(rid)
        self.db.execute("UPDATE directory.record SET status = 'Parked' WHERE record_id = %s", (rid,))
        self.assertIn("no longer has this organization verified",
                      self.apply(answer["check_id"], reviewer="Ismail")["error"])

    def test_only_a_deep_pull_is_edited(self):
        rid = self.lab()
        answer, _ = self.check(rid, self.evidence())
        self.assertIn("Only a Deep Pull", self.apply(answer["check_id"], edits={"why_matched": "x"})["error"])


if __name__ == "__main__":
    unittest.main()


class EveryApprovedFieldTests(unittest.TestCase):
    """16 Dec 2026 (GHUS): an organization is read for every approved field its category
    has on the new database, and Current Activities is the one list of projects."""

    def test_every_category_reads_the_approved_fields_every_organization_has(self):
        from agents.collection.light_pull import CATEGORY_LIGHT_FIELDS

        for category in CATEGORY_LIGHT_FIELDS:
            boxes = du.read_fields(category)
            for box in du.EVERY_ORGANIZATION:
                self.assertIn(box, boxes, category)
                self.assertTrue(du.column_of(box), box)
            for project_box in du.READ_AS:
                self.assertNotIn(project_box, boxes, category)
            self.assertEqual(len(boxes), len(set(boxes)))

    def test_the_new_boxes_land_in_their_columns(self):
        self.assertEqual(du.column_of("current_activities"), "current_activities")
        self.assertEqual(du.column_of("primary_technical_focus"), "technical_focus")
        self.assertEqual(du.column_of("technical_approach"), "technical_approach")
        self.assertEqual(du.column_of("alternate_names"), "other_names")
        self.assertEqual(du.column_of("additional_sectors"), "other_sectors")

    def test_other_sectors_are_approved_names_never_the_primary_and_at_most_two(self):
        allowed = ("Water Security", "Agriculture & Food Systems", "Energy Transition",
                   "Chemistry")
        self.assertEqual(du.fit_sectors(["water security", "Chemistry", "Mining", "Energy Transition"],
                                        "Chemistry", allowed),
                         ["Water Security", "Energy Transition"])
        self.assertIsNone(du.fit_sectors(["Mining"], None, allowed))

    def test_current_activities_keeps_named_projects_ongoing_or_recently_completed(self):
        from agents.common import fact_parts as fp

        entries = [{"name": "Old pilot", "end": "2019"},
                   {"name": "Finished last year", "end": "2023"},
                   {"name": "Running", "start": "2015", "end": "ongoing"}]
        kept = [e["name"] for e in fp.entry_value(entries, today_year=2026,
                                                  key="current_activities")["entries"]]
        self.assertIn("Running", kept)
        self.assertIn("Finished last year", kept)
        self.assertNotIn("Old pilot", kept)
        self.assertEqual(fp.missing_core("current_activities", {"description": "x"}), ("name",))
