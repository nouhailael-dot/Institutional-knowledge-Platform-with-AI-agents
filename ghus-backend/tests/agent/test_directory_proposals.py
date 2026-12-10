"""What an update proposes beyond its fields, on the new database (step C, 10 Dec 2026).

Recorded answers only: the reader and the model client are fakes, the type reading is
patched. Everything else is real: the routing, the hub contract, and the cards raised
through ``writer.agent`` into a throwaway local database (WRITER_TEST_DATABASE_URL,
migrations 000-012), then decided through ``writer.review`` as a person would.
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

from agents.collection import directory_proposals as dp
from agents.collection import directory_updates as du

du._repo_on_path()
from writer import Who  # noqa: E402
from writer import review as wr  # noqa: E402

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
LAB = "Research Center / Institute / Laboratory"


def found(value, page):
    return {"collection_state": "found", "value": value, "source_url": page,
            "confidence": "high", "date_read": datetime.now(UTC).date().isoformat()}


class FakeClient:
    """The model's recorded answer: the organizations it points at in the facts."""

    def __init__(self, organisations):
        self.organisations, self.asked = organisations, 0

    def extract_with_tool(self, **kwargs):
        self.asked += 1
        return {"organisations": self.organisations}


class FakeReader:
    def __init__(self, evidence, pages, client=None):
        self.evidence, self.pages, self.client = evidence, pages, client

    def read(self, **kwargs):
        return SimpleNamespace(pages=self.pages, evidence=self.evidence, rejected={}, texts={},
                               followups=[], sources={}, attempts=[], error=None)


class WithoutDatabaseTests(unittest.TestCase):
    def test_proposals_are_raised_only_through_the_writer(self):
        source = inspect.getsource(dp)
        for table in ("relationship", "review_item", "organization", "hub", "record"):
            self.assertNotIn(f"INSERT INTO directory.{table}", source)
            self.assertNotIn(f"UPDATE directory.{table}", source)

    def test_every_old_link_has_its_new_type(self):
        from agents.collection.related_actors import RELATIONS

        for old, _subject in RELATIONS.values():
            self.assertIn(old, dp.LINK_TYPES)


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class ProposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True, row_factory=dict_row)
        cls.davis = cls.db.execute("SELECT latitude, longitude FROM directory.us_city "
                                   "WHERE state_code = 'CA' AND normalized_name = 'davis'").fetchone()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.user = self.account("editor")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runs = Path(tmp.name)
        self.tag = uuid.uuid4().hex[:6]
        self.site = f"https://lab-{self.tag}.example.org"
        # A sector of this test's own, so hubs left by other tests never match.
        self.sector = f"Testsector {self.tag}"
        self.db.execute("INSERT INTO directory.sector (code, name) VALUES (%s, %s)",
                        (f"T{self.tag}".upper(), self.sector))

    def account(self, role):
        uid = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (uid,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Proposal Tester', %s, 'Active')", (uid, f"{uid}@test.invalid", role))
        return uid

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def org(self, name, *, city=None, website=True):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        self.db.execute("INSERT INTO directory.organization (record_id, name, category, city, state, website, "
                        "primary_sector, description) VALUES (%s, %s, %s, %s, 'CA', %s, %s, 'A lab.')",
                        (rid, name, LAB, city, self.site if website else None, self.sector))
        return rid

    def hub(self, name, lat, lon, radius=50):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'hub', %s, 'Manual', 'Approved')", (rid, name))
        self.db.execute("INSERT INTO directory.hub (record_id, name, primary_sectors, center_latitude, "
                        "center_longitude, radius_miles) VALUES (%s, %s, %s, %s, %s, %s)",
                        (rid, name, [self.sector], lat, lon, radius))
        return rid

    def check(self, rid, evidence, client=None):
        reader = FakeReader(evidence, [self.site + "/", self.site + "/about"], client)
        factory = lambda cap: (reader, SimpleNamespace(spent_usd=0.21), "recorded-answers")  # noqa: E731
        with self.db.cursor() as cur:
            return du.check_update(cur, actor_id=rid, config={}, reader_factory=factory,
                                   runs_dir=self.runs)

    def apply(self, check_id):
        return du.apply_check(self.db, check_id, owner=self.user, runs_dir=self.runs, config={})

    # ---------------------------------------------------------- related organisations
    def test_a_named_organization_in_the_directory_is_a_link_card(self):
        lab = self.org(f"Delta Water Lab {self.tag}")
        walton = self.org(f"Walton Family Foundation {self.tag}", website=False)
        self.org(f"Energy Office {self.tag}", website=False)
        self.org(f"Energy Office {self.tag}", website=False)                # two of them
        page = self.site + "/about"
        funders = f"Walton Family Foundation {self.tag}; Energy Office {self.tag}; Gates Trust {self.tag}"
        client = FakeClient([
            {"name": f"Walton Family Foundation {self.tag}", "box": "main_funders", "relation": "funder"},
            {"name": f"Energy Office {self.tag}", "box": "main_funders", "relation": "funder"},
            {"name": f"Gates Trust {self.tag}", "box": "main_funders", "relation": "funder"},
            {"name": f"Invented Fund {self.tag}", "box": "main_funders", "relation": "funder"}])
        answer = self.check(lab, {"main_funders": found(funders, page)}, client)
        self.assertTrue(answer["ok"], answer.get("error"))
        status = {r["name"]: r["status"] for r in answer["related"]}
        self.assertEqual(status, {f"Walton Family Foundation {self.tag}": "on_map",
                                  f"Energy Office {self.tag}": "ambiguous",
                                  f"Gates Trust {self.tag}": "not_on_map"})   # the invented name is dropped
        self.assertIsNone(answer["related_error"])
        # Nothing is written by the check.
        self.assertIsNone(self.get("SELECT 1 FROM directory.review_item WHERE record_id = %s", lab))

        result = self.apply(answer["check_id"])
        self.assertTrue(result["ok"], result)
        links = [p for p in result["proposals"] if p["kind"] == "relationship"]
        self.assertEqual([(p["name"], p["action"]) for p in links],
                         [(f"Walton Family Foundation {self.tag}", "raised")])
        card = self.get("SELECT * FROM directory.review_item WHERE record_id = %s AND kind = 'Proposal'", lab)
        self.assertEqual(card["payload"]["proposal"], "link")
        self.assertEqual(card["payload"]["type"], "funded by")             # the lab is funded by it
        self.assertEqual((card["payload"]["from_record_id"], card["payload"]["to_record_id"]), (lab, walton))
        self.assertEqual(card["payload"]["source_url"], page)
        self.assertEqual(str(card["run_id"]), result["run_id"])
        self.assertIsNone(self.get("SELECT 1 FROM directory.relationship WHERE from_record_id = %s", lab))

        # A person confirms it: the link, with its page.
        wr.decide_proposal(self.db, Who.person(self.user), str(card["review_item_id"]), approve=True)
        link = self.get("SELECT l.type, s.url FROM directory.relationship l JOIN directory.source s "
                        "USING (source_id) WHERE l.from_record_id = %s AND l.to_record_id = %s", lab, walton)
        self.assertEqual((link["type"], link["url"]), ("funded by", page))
        # Applied again: no second card.
        self.apply(answer["check_id"])
        self.assertEqual(self.get("SELECT count(*) AS n FROM directory.review_item WHERE record_id = %s "
                                  "AND kind = 'Proposal'", lab)["n"], 1)

    def test_no_model_call_when_no_checked_box_names_anyone(self):
        lab = self.org(f"Quiet Lab {self.tag}")
        client = FakeClient([])
        answer = self.check(lab, {"why_matched": found("Water reuse.", self.site + "/")}, client)
        self.assertEqual((answer["related"], client.asked), ([], 0))

    # -------------------------------------------------------------------- Category Type
    def test_a_type_read_from_its_own_pages_is_a_new_value_card(self):
        lab = self.org(f"Typeless Lab {self.tag}")
        kind = self.get("SELECT code, name FROM directory.category_type WHERE category = %s "
                        "AND NOT is_other ORDER BY sort_order LIMIT 1", LAB)
        proposed = {"actor_category": "research_center", "category_type": kind["code"],
                    "type_label": kind["name"], "category_note": None,
                    "main_job": "Runs a water research laboratory.", "source_url": self.site + "/about"}
        with patch("agents.collection.actor_updates.type_proposal", return_value=proposed):
            answer = self.check(lab, {"why_matched": found("Water reuse.", self.site + "/")}, FakeClient([]))
        self.assertEqual(answer["type_proposal"]["type_name"], kind["name"])
        result = self.apply(answer["check_id"])
        card = self.get("SELECT * FROM directory.review_item WHERE record_id = %s AND field_name = 'category_type'", lab)
        self.assertEqual((card["kind"], card["proposed_value"]), ("New value", kind["name"]))
        self.assertIn("Runs a water research laboratory.", card["payload"]["note"])
        self.assertIn("category_type", [p["kind"] for p in result["proposals"]])
        self.assertIsNone(self.get("SELECT category_type FROM directory.organization WHERE record_id = %s",
                                   lab)["category_type"])
        wr.decide_value(self.db, Who.person(self.user), str(card["review_item_id"]), use_new=True)
        row = self.get("SELECT category, category_type FROM directory.organization WHERE record_id = %s", lab)
        self.assertEqual((row["category"], row["category_type"]), (LAB, kind["name"]))   # the category stays

    def test_a_type_not_on_the_category_list_is_not_proposed(self):
        lab = self.org(f"Odd Lab {self.tag}")
        proposed = {"actor_category": "research_center", "category_type": "no_such_type",
                    "type_label": "No Such Type", "main_job": "x", "source_url": self.site}
        with patch("agents.collection.actor_updates.type_proposal", return_value=proposed):
            answer = self.check(lab, {"why_matched": found("Water reuse.", self.site + "/")}, FakeClient([]))
        self.assertIsNone(answer["type_proposal"])
        self.assertIn("not on this category's list", answer["type_error"])

    # ------------------------------------------------------------------------------ hubs
    def test_a_hub_that_contains_it_is_a_membership_card(self):
        near = self.hub(f"Sacramento Valley Hub {self.tag}", self.davis["latitude"], self.davis["longitude"])
        self.hub(f"Far Hub {self.tag}", 27.9, -81.8)                          # Florida: outside its radius
        lab = self.org(f"Davis Lab {self.tag}", city="Davis")
        with self.db.cursor() as cur:
            plan = du.plan_update(cur, actor_id=lab, config={}, runs_dir=self.runs)
        self.assertEqual([p["hub_id"] for p in plan["hubs"]["proposals"]], [near])
        self.assertEqual(plan["hubs"]["proposals"][0]["distance_miles"], 0.0)

        answer = self.check(lab, {"why_matched": found("Water reuse.", self.site + "/")})
        result = self.apply(answer["check_id"])
        card = self.get("SELECT * FROM directory.review_item WHERE record_id = %s AND kind = 'Proposal'", lab)
        self.assertEqual((card["payload"]["proposal"], card["payload"]["hub_record_id"]), ("hub membership", near))
        self.assertEqual(result["review_items"], 1)
        wr.decide_proposal(self.db, Who.person(self.user), str(card["review_item_id"]), approve=True)
        self.assertIsNotNone(self.get("SELECT 1 FROM directory.relationship WHERE from_record_id = %s "
                                      "AND type = 'member of hub' AND to_record_id = %s", lab, near))
        # Now a member: it fits, and nothing more is proposed.
        with self.db.cursor() as cur:
            hubs = dp.assess_hubs(cur, du.load_organization(cur, lab))
        self.assertEqual([(m["hub_id"], m["fit"]) for m in hubs["memberships"]], [(near, "fits")])
        self.assertEqual(hubs["proposals"], [])

    def test_a_membership_that_no_longer_fits_is_reported_never_removed(self):
        far = self.hub(f"Gulf Hub {self.tag}", 27.9, -81.8)
        lab = self.org(f"Moved Lab {self.tag}", city="Davis")
        self.db.execute("INSERT INTO directory.relationship (from_record_id, type, to_record_id) "
                        "VALUES (%s, 'member of hub', %s)", (lab, far))
        with self.db.cursor() as cur:
            hubs = dp.assess_hubs(cur, du.load_organization(cur, lab))
        self.assertEqual([(m["hub_id"], m["fit"]) for m in hubs["memberships"]], [(far, "outside_radius")])
        self.assertIn("never removed", hubs["memberships"][0]["action"])
        self.assertIsNotNone(self.get("SELECT 1 FROM directory.relationship WHERE from_record_id = %s", lab))

    def test_without_coordinates_no_radius_is_checked(self):
        self.hub(f"Any Hub {self.tag}", self.davis["latitude"], self.davis["longitude"])
        lab = self.org(f"Nowhere Lab {self.tag}", city="Not A Real Town")
        with self.db.cursor() as cur:
            hubs = dp.assess_hubs(cur, du.load_organization(cur, lab))
        self.assertEqual((hubs["proposals"], hubs["note"]), ([], dp.NO_COORDINATES))
