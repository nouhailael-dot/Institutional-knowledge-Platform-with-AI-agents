"""Hub detection on the new database (step D, 10 Dec 2026).

No page and no model: detection is arithmetic on the records. Real local throwaway
database (WRITER_TEST_DATABASE_URL, migrations 000-012); each test works in a sector of
its own, so records left by other tests never join its clusters.
"""
import inspect
import os
import unittest
import uuid

import psycopg
from psycopg.rows import dict_row

from agents.collection import directory_updates as du
from agents.hubs import directory_detect as dd

du._repo_on_path()
from writer import Who, WriterError  # noqa: E402
from writer import agent as wa  # noqa: E402
from writer import review as wr  # noqa: E402

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
CATEGORIES = ("University / Academic Institution", "Research Center / Institute / Laboratory",
              "Company / Corporate Organization", "Startup / Emerging Technology Company",
              "Foundation / Nonprofit")


class WithoutDatabaseTests(unittest.TestCase):
    def test_detection_writes_only_through_the_writer(self):
        source = inspect.getsource(dd)
        for table in ("record", "hub", "review_item", "relationship"):
            self.assertNotIn(f"INSERT INTO directory.{table}", source)
            self.assertNotIn(f"UPDATE directory.{table}", source)

    def test_a_person_cannot_propose_a_hub(self):
        with self.assertRaises(WriterError):
            wa.propose_hub(None, Who.person(str(uuid.uuid4())), {"name": "X"}, {})

    def test_a_detected_hub_sets_only_where_it_is_and_what_it_covers(self):
        with self.assertRaises(WriterError):
            wa.propose_hub(None, Who.named_agent(dd.AGENT), {"name": "X", "funding_summary": "y"},
                           {"dimension_key": "W", "membership_fingerprint": "f"})


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class DetectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True, row_factory=dict_row)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.tag = uuid.uuid4().hex[:6]
        self.code = f"H{self.tag}".upper()
        self.sector = f"Hubsector {self.tag}"
        self.db.execute("INSERT INTO directory.sector (code, name) VALUES (%s, %s)", (self.code, self.sector))
        self.user = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (self.user,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Hub Tester', 'editor', 'Active')", (self.user, f"{self.user}@test.invalid"))

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def org(self, name, category, *, status="Verified", city="Davis"):
        kind = self.get("SELECT name FROM directory.category_type WHERE category = %s AND NOT is_other "
                        "ORDER BY sort_order LIMIT 1", category)["name"]
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', %s)", (rid, name, status))
        self.db.execute("INSERT INTO directory.organization (record_id, name, category, category_type, city, "
                        "state, primary_sector) VALUES (%s, %s, %s, %s, %s, 'CA', %s)",
                        (rid, name, category, kind, city, self.sector))
        return rid

    def cluster(self):
        """Ten Verified organizations in Davis, two in each of five categories."""
        return [self.org(f"Davis {i} {self.tag}", CATEGORIES[i % 5]) for i in range(10)]

    def run_detection(self, live=True):
        return dd.run(self.db, live=live, owner=self.user)

    def mine(self, answer):
        return [p for p in answer["proposals"] if p["sector"] == self.code]

    def test_ten_families_in_five_categories_become_one_proposed_hub(self):
        ids = self.cluster()
        dry = self.run_detection(live=False)
        self.assertEqual(len(self.mine(dry)), 1)
        self.assertNotIn("raised", dry)
        self.assertIsNone(self.get("SELECT 1 FROM directory.review_item WHERE kind = 'Hub proposal' "
                                   "AND payload->>'dimension_key' = %s", self.code))      # a dry run writes nothing

        answer = self.run_detection()
        raised = [r for r in answer["raised"] if r["name"] == self.mine(answer)[0]["name"]]
        self.assertEqual(raised[0]["outcome"], "raised")
        card = self.get("SELECT * FROM directory.review_item WHERE review_item_id = %s", raised[0]["review_item_id"])
        hub = self.get("SELECT r.status, r.origin, h.* FROM directory.record r JOIN directory.hub h USING (record_id) "
                       "WHERE r.record_id = %s", card["record_id"])
        self.assertEqual((hub["status"], hub["origin"], hub["city"], hub["state"]),
                         ("Proposed", "Updating agent", "Davis", "CA"))
        self.assertEqual(hub["primary_sectors"], [self.sector])
        self.assertEqual(hub["name"], f"Davis {self.sector} Hub")         # the sector's name, not its code
        self.assertEqual(float(hub["radius_miles"]), 200.0)
        p = card["payload"]
        self.assertEqual((p["family_count"], p["families_required"], p["category_count"], p["categories_required"]),
                         (10, 10, 5, 5))
        self.assertEqual(sorted(m["actor_id"] for m in p["members"]), sorted(ids))
        self.assertEqual((card["owner_user_id"] is not None, p["agent"]), (True, dd.AGENT))
        # Nobody is made a member, and no hub is approved, by detection.
        self.assertIsNone(self.get("SELECT 1 FROM directory.relationship WHERE to_record_id = %s", card["record_id"]))

        # Run again: the same group is never proposed twice.
        again = self.run_detection()
        self.assertEqual(self.mine(again), [])
        self.assertIn(self.code, [s["sector"] for s in again["covered_or_seen"]])
        self.assertEqual(self.get("SELECT count(*) AS n FROM directory.review_item WHERE kind = 'Hub proposal' "
                                  "AND payload->>'dimension_key' = %s", self.code)["n"], 1)

        # A person approves it: the hub is Approved and now covers its organizations.
        wr.decide_hub(self.db, Who.person(self.user), str(card["review_item_id"]), approve=True)
        self.assertEqual(self.get("SELECT status FROM directory.record WHERE record_id = %s",
                                  card["record_id"])["status"], "Approved")
        self.org(f"Davis late {self.tag}", CATEGORIES[0])
        self.assertEqual(self.mine(self.run_detection()), [])

    def test_a_unit_and_its_parent_are_one_family(self):
        ids = self.cluster()
        # One of the ten becomes a unit of another: nine families, too few for a hub.
        self.db.execute("INSERT INTO directory.relationship (from_record_id, type, to_record_id) "
                        "VALUES (%s, 'unit of', %s)", (ids[0], ids[5]))
        self.assertEqual(self.mine(self.run_detection(live=False)), [])

    def test_only_verified_organizations_with_a_place_and_a_type_count(self):
        ids = [self.org(f"Davis {i} {self.tag}", CATEGORIES[i % 5]) for i in range(9)]
        self.org(f"Waiting {self.tag}", CATEGORIES[4], status="Pending review")
        self.org(f"Nowhere {self.tag}", CATEGORIES[4], city="Not A Real Town")
        answer = self.run_detection(live=False)
        self.assertEqual(self.mine(answer), [])
        self.assertGreaterEqual(answer["not_eligible"].get("status_not_enabled", 0), 1)
        self.assertGreaterEqual(answer["not_eligible"].get("missing_deterministic_geography", 0), 1)
        self.assertEqual(len(ids), 9)

    def raised_card(self):
        self.cluster()
        answer = self.run_detection()
        name = self.mine(answer)[0]["name"]
        out = [r for r in answer["raised"] if r["name"] == name][0]
        return self.get("SELECT * FROM directory.review_item WHERE review_item_id = %s", out["review_item_id"])

    def test_a_person_approves_a_hub_renamed_with_the_members_they_ticked(self):
        card = self.raised_card()
        members = [m["actor_id"] for m in card["payload"]["members"]]
        out = wr.decide_hub(self.db, Who.person(self.user), str(card["review_item_id"]), approve=True,
                            name=f"Yolo Valley Hub {self.tag}", radius_miles=80, members=members[:7])
        self.assertEqual(out["members_added"], 7)
        hub = self.get("SELECT r.name AS record_name, r.status, h.name, h.radius_miles FROM directory.record r "
                       "JOIN directory.hub h USING (record_id) WHERE r.record_id = %s", card["record_id"])
        self.assertEqual((hub["status"], hub["name"], hub["record_name"], float(hub["radius_miles"])),
                         ("Approved", f"Yolo Valley Hub {self.tag}", f"Yolo Valley Hub {self.tag}", 80.0))
        joined = {r["from_record_id"] for r in self.db.execute(
            "SELECT from_record_id::text FROM directory.relationship WHERE to_record_id = %s "
            "AND type = 'member of hub'", (card["record_id"],)).fetchall()}
        self.assertEqual(joined, set(members[:7]))
        decision = self.get("SELECT action, reason FROM directory.decision WHERE review_item_id = %s",
                            card["review_item_id"])
        self.assertEqual(decision["action"], "Approve hub")
        self.assertIn("7 of 10 proposed members added", decision["reason"])

    def test_only_proposed_members_and_a_sensible_radius(self):
        card = self.raised_card()
        stranger = self.org(f"Stranger {self.tag}", CATEGORIES[0])
        for kwargs, words in (({"members": [stranger]}, "proposed members"),
                              ({"radius_miles": 0}, "at most 200"), ({"radius_miles": 250}, "at most 200"),
                              ({"name": " "}, "needs a name")):
            with self.assertRaises(WriterError) as refused:
                wr.decide_hub(self.db, Who.person(self.user), str(card["review_item_id"]), approve=True, **kwargs)
            self.assertIn(words, str(refused.exception))
        self.assertEqual(self.get("SELECT status FROM directory.review_item WHERE review_item_id = %s",
                                  card["review_item_id"])["status"], "Waiting")       # nothing was saved

    def test_a_rejected_hub_keeps_its_reason_and_is_not_proposed_again(self):
        card = self.raised_card()
        wr.decide_hub(self.db, Who.person(self.user), str(card["review_item_id"]), approve=False,
                      reason="Already covered by the Central Valley network")
        self.assertEqual(self.get("SELECT status FROM directory.record WHERE record_id = %s",
                                  card["record_id"])["status"], "Rejected")
        self.assertEqual(self.get("SELECT reason FROM directory.decision WHERE review_item_id = %s",
                                  card["review_item_id"])["reason"], "Already covered by the Central Valley network")
        self.assertIsNone(self.get("SELECT 1 FROM directory.relationship WHERE to_record_id = %s", card["record_id"]))
        self.assertEqual(self.mine(self.run_detection()), [])
