"""Review's decisions on the new database, as Nouhaila checked them on 9 Dec 2026, run on
the merged store (``src/review/directory_review.py`` with ``writer/review.py``).

Ported from her ``tests/test_review_new_database.py`` (written for ``pg_store``) at the
merge of 10 Dec 2026: Park adds the record Parked and Verify or Reject later decides that
same record; the page's unchanged form is not an edit; the region follows from the state;
a run's card gives its run_item the outcome. Throwaway local database only
(WRITER_TEST_DATABASE_URL), never the new Supabase project or the live one.
"""
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg
from psycopg.types.json import Jsonb

from src.review import directory_review as dr
from src.review.store import ReviewConflict, ReviewValidationError
from writer import Who
from writer import agent as wa
from writer import save as ws

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class ParkedAndRunCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.tag = uuid.uuid4().hex
        self.user = self.account("editor")
        self.acting_as = self.user
        connect = lambda: psycopg.connect(URL)  # noqa: E731
        for p in (patch.object(dr, "get_connection", side_effect=connect),
                  patch("src.directory_writes.get_connection", side_effect=connect),
                  patch.object(dr, "current_user_id", side_effect=lambda: self.acting_as),
                  patch("src.directory_writes.current_user_id", side_effect=lambda: self.acting_as)):
            p.start()
            self.addCleanup(p.stop)
        self.store = dr.DirectoryReviewStore()

    # -- fixtures ------------------------------------------------------------------------
    def account(self, role):
        uid = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (uid,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Review Tester', %s, 'Active')", (uid, f"{uid}@test.invalid", role))
        return uid

    def card(self):
        return ws.Card(record_type="organization",
                       columns={"name": f"Phosphate Lab {self.tag}", "city": "Bartow", "state": "FL",
                                "category": "University / Academic Institution"},
                       origin="Explore and Map", sector="Agriculture",
                       sources=[ws.Source(url="https://example.org/lab", supports="its page")],
                       source_ref="map:test", note="Explore and Map: Florida phosphate")

    def held_new(self, **kwargs):
        with psycopg.connect(URL) as conn:
            return wa.hold_new(conn, Who.named_agent("Explore and Map"), self.card(),
                               owner_user_id=self.user, **kwargs)["review_item_id"]

    def decide(self, cid, kind, **extra):
        return dr.decide(self.store, cid, decision_kind=kind, confirmed=True, **extra)

    def one(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def records_named(self):
        return self.one("SELECT count(*) FROM directory.record WHERE name = %s", f"Phosphate Lab {self.tag}")[0]

    # -- Park ----------------------------------------------------------------------------
    def test_park_adds_a_parked_record_and_verify_later_decides_that_same_record(self):
        cid = self.held_new()
        rid = self.decide(cid, "defer")["canonical_entity_id"]
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Parked")
        self.assertEqual(self.one("SELECT region FROM directory.organization WHERE record_id=%s", rid)[0],
                         "Southeast")                         # from its state, FL
        listed = self.store.list(status="parked", search=self.tag)
        self.assertEqual([c["candidate_id"] for c in listed["candidates"]], [cid])
        self.assertEqual(self.store.list(status="pending_review", search=self.tag)["candidates"], [])
        with self.assertRaises(ReviewValidationError):
            self.decide(cid, "same_existing", target_id=rid)
        self.decide(cid, "new")
        self.assertEqual(self.records_named(), 1)               # never added twice
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Verified")
        self.assertEqual([r[0] for r in self.db.execute(
            "SELECT action FROM directory.decision WHERE record_id=%s ORDER BY decided_at", (rid,))],
            ["Park", "Verify"])
        self.assertEqual(self.store.get(cid)["status"], "approved")
        with self.assertRaises(ReviewConflict):
            self.decide(cid, "new")

    def test_a_parked_card_is_verified_with_the_page_form_unchanged_but_not_edited(self):
        cid = self.held_new()
        rid = self.decide(cid, "defer")["canonical_entity_id"]
        form = dict(self.store.get(cid)["reviewed_payload"])
        with self.assertRaises(ReviewValidationError):
            self.decide(cid, "new", edited_payload={**form, "location_city": "Tampa"})
        self.decide(cid, "new", edited_payload=form)
        self.assertEqual(self.one("SELECT status, city FROM directory.record JOIN directory.organization "
                                  "USING (record_id) WHERE record_id=%s", rid), ("Verified", "Bartow"))

    def test_park_then_reject_rejects_the_parked_record(self):
        cid = self.held_new()
        rid = self.decide(cid, "defer")["canonical_entity_id"]
        self.decide(cid, "reject", rejection_reason="Not relevant to GHUS sectors")
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Rejected")
        self.assertEqual(self.store.get(cid)["status"], "rejected_by_reviewer")

    # -- the other decisions -----------------------------------------------------------------
    def test_verify_adds_the_record_with_its_region_decision_and_source(self):
        cid = self.held_new()
        rid = self.decide(cid, "new")["canonical_entity_id"]
        self.assertEqual(self.one("SELECT status, origin, source_ref FROM directory.record WHERE record_id=%s", rid),
                         ("Verified", "Explore and Map", "map:test"))
        self.assertEqual(self.one("SELECT region, primary_sector FROM directory.organization WHERE record_id=%s",
                                  rid), ("Southeast", "Agriculture"))
        self.assertEqual(self.one("SELECT action, review_item_id::text FROM directory.decision WHERE record_id=%s",
                                  rid), ("Verify", cid))
        self.assertEqual(self.one("SELECT count(*) FROM directory.record_source WHERE record_id=%s", rid)[0], 1)

    def test_reject_without_a_reason_says_so(self):
        cid = self.held_new()
        self.decide(cid, "reject")
        self.assertEqual(self.records_named(), 0)
        self.assertEqual(self.one("SELECT reason FROM directory.decision WHERE review_item_id=%s", cid)[0],
                         "No reason given")

    def test_a_twin_added_since_is_shown_and_never_added_by_accident(self):
        """30 Dec 2026: "New York Center for AI Responsibility and Research" and "... & Research",
        two cards of one request: verifying both made two records."""
        def held(name, website):
            card = self.card()
            card.columns.update(name=f"{name} {self.tag}", website=website)
            with psycopg.connect(URL) as conn:
                return wa.hold_new(conn, Who.named_agent("Explore and Map"), card,
                                   owner_user_id=self.user)["review_item_id"]

        def records():
            return self.db.execute("SELECT count(*) FROM directory.record WHERE name LIKE %s "
                                   "AND merged_into IS NULL", (f"%{self.tag}",)).fetchone()[0]

        first = held("Phosphate Center and Lab", f"https://www.fl-{self.tag}.edu/centers/phosphate")
        twin = held("Phosphate Center & Lab", f"https://a-{self.tag}.org")
        self.assertEqual(self.store.get(twin)["top_matches"], [])        # nothing there yet
        added = self.decide(first, "new")["canonical_entity_id"]

        shown = self.store.get(twin)
        self.assertEqual([m["entity_id"] for m in shown["top_matches"]], [added])
        self.assertEqual(shown["duplicate_state"], "already_exists")     # the page marks Same record
        self.assertEqual({k: shown["top_matches"][0]["payload"][k] for k in ("location_city", "state",
                                                                           "actor_category")},
                         {"location_city": "Bartow", "state": "FL",       # what the existing record holds
                          "actor_category": "university_academic"})
        with self.assertRaises(ReviewConflict) as refused:               # pressed without seeing it
            self.decide(twin, "new")
        self.assertIn("already in the Ecosystem Directory", str(refused.exception))
        self.assertEqual((records(), self.store.get(twin)["status"]), (1, "pending_review"))
        self.assertEqual(self.decide(twin, "same_existing", target_id=added)["canonical_entity_id"], added)
        self.assertEqual(records(), 1)
        third = held("Phosphate Center & Lab", f"https://b-{self.tag}.org")
        self.decide(third, "new", matches_seen=[added])                  # seen, and still a new record
        self.assertEqual(records(), 2)

    def test_a_card_from_a_run_gives_its_run_item_the_outcome(self):
        req = self.one("INSERT INTO directory.request (kind, title) VALUES ('Data Feed import', 'Test import') "
                       "RETURNING request_id")[0]
        run = self.one("INSERT INTO directory.run (request_id) VALUES (%s) RETURNING run_id", req)[0]
        ri = self.one("INSERT INTO directory.run_item (run_id, record_type, payload) "
                      "VALUES (%s, 'organization', '{}') RETURNING run_item_id", run)[0]
        cid = self.held_new(run_id=str(run), run_item_id=str(ri))
        self.assertEqual(self.one("SELECT outcome FROM directory.run_item WHERE run_item_id=%s", ri)[0],
                         "Waiting in Review")
        self.assertTrue(self.store.get(cid)["run_group_key"].endswith(str(run)))
        rid = self.decide(cid, "new")["canonical_entity_id"]
        self.assertEqual(self.one("SELECT outcome, saved_record_id::text FROM directory.run_item "
                                  "WHERE run_item_id=%s", ri), ("Saved", rid))

    def test_a_viewer_cannot_decide(self):
        cid = self.held_new()
        self.acting_as = self.account("viewer")
        with self.assertRaises(Exception):
            self.decide(cid, "new")
        self.acting_as = self.user
        self.assertEqual(self.store.get(cid)["status"], "pending_review")
        self.assertEqual(self.records_named(), 0)


    def test_link_and_hub_cards_read_as_the_page_words_them(self):
        def record(kind, name, status):
            rid = str(uuid.uuid4())
            self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                            "VALUES (%s, %s, %s, 'Manual', %s)", (rid, kind, name, status))
            self.db.execute(f"INSERT INTO directory.{kind} (record_id, name) VALUES (%s, %s)", (rid, name))
            return rid

        lab = record("organization", f"Link Lab {self.tag}", "Verified")
        fund = record("organization", f"Link Fund {self.tag}", "Verified")
        hub = record("hub", f"Link Hub {self.tag}", "Approved")
        who = Who.named_agent("Updating agent")
        link = wa.propose(self.db, who, lab, "link", {
            "type": "funded by", "from_record_id": lab, "to_record_id": fund, "other_record_id": fund,
            "other_name": f"Link Fund {self.tag}", "source_url": "https://example.org/funders"},
            owner_user_id=self.user)["review_item_id"]
        member = wa.propose(self.db, who, lab, "hub membership", {
            "hub_record_id": hub, "hub_name": f"Link Hub {self.tag}", "sector": "WATER",
            "distance_miles": 12.5, "radius_miles": 50.0}, owner_user_id=self.user)["review_item_id"]
        meta = self.store.get(link)["agent_metadata"]
        self.assertEqual((meta["review_kind"], meta["pipeline"]["proposed_relationship_type"]),
                         ("relationship_review", "funded_by"))       # review.js LINK_WORDS
        self.assertEqual((meta["candidate_name"], meta["pipeline"]["subject_actor_id"], meta["entity_id"]),
                         (f"Link Fund {self.tag}", lab, lab))
        meta = self.store.get(member)["agent_metadata"]
        self.assertEqual((meta["review_kind"], meta["pipeline"]["proposal"], meta["proposed_hub_name"]),
                         ("hub_assignment", "membership", f"Link Hub {self.tag}"))
        self.assertEqual(meta["pipeline"]["deterministic_evidence"],
                         {"sector_code": "WATER", "distance_miles": 12.5, "radius_miles": 50.0})

    def test_a_held_card_shows_its_own_boxes_with_the_page_each_was_read_on(self):
        card = ws.Card(record_type="organization",
                       columns={"name": f"Brine Lab {self.tag}", "website": "https://brine.example.org",
                                "main_funders": ["NSF", "USDA"], "recent_activity": "Opened a pilot in 2026."},
                       origin="Updating agent", sector="Water",
                       sources=[ws.Source(url="https://brine.example.org", supports="found by the request's search"),
                                ws.Source(url="https://brine.example.org/about",
                                          supports="Light Pull: recent_activity, main_funders")],
                       source_ref="request:test", note="Monitor request: brine")
        with psycopg.connect(URL) as conn:
            cid = wa.hold_new(conn, Who.named_agent("Updating agent"), card, owner_user_id=self.user)["review_item_id"]
        meta = self.store.get(cid)["agent_metadata"]
        facts = {f["fact_key"]: f for f in meta["facts"]}
        self.assertEqual((facts["main_funders"]["value"], facts["main_funders"]["source_url"]),
                         ("NSF; USDA", "https://brine.example.org/about"))
        self.assertEqual(facts["recent_activity"]["collection_state"], "found")
        self.assertTrue(meta["from_columns"] and meta["light_pull_read"]["read_at"])
        # A card nobody read: its boxes are what it holds, the rest never looked for.
        plain = self.store.get(self.held_new())["agent_metadata"]
        self.assertTrue(plain["from_columns"])
        self.assertNotIn("light_pull_read", plain)

    def test_an_update_card_shows_what_the_record_already_holds(self):
        # 15 Dec 2026: Illinois Soybean Association's update card said Not Found for its
        # member types, network scope and other name, which the record holds.
        rid = str(uuid.uuid4())
        name = f"Soy Growers {self.tag}"
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        self.db.execute("INSERT INTO directory.organization (record_id, name, other_names, member_types, "
                        "network_scope) VALUES (%s, %s, %s, %s, %s)",
                        (rid, name, ["SGA"], Jsonb("Illinois soybean farmers"), "Illinois (state)"))
        cid = wa.propose_value(self.db, Who.named_agent("Updating agent"), rid, "description",
                               "A farmer-led association.", source_url="https://example.org/about",
                               owner_user_id=self.user)["review_item_id"]
        meta = self.store.get(cid)["agent_metadata"]
        facts = {f["fact_key"]: f["value"] for f in meta["facts"]}
        self.assertEqual((facts["member_types"], facts["network_scope_locations"]),
                         ("Illinois soybean farmers", "Illinois (state)"))
        self.assertEqual(meta["alt_names"], ["SGA"])
        self.assertEqual(meta["review_kind"], "pending_update")

    def test_an_update_to_an_entry_box_shows_entries_not_their_code(self):
        # 15 Dec 2026: "Found by the update" showed {"entries": [...]} as raw JSON.
        rid = str(uuid.uuid4())
        name = f"Soy Board {self.tag}"
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        self.db.execute("INSERT INTO directory.organization (record_id, name, initiatives_working_groups) "
                        "VALUES (%s, %s, %s)", (rid, name, Jsonb(
                            "Market Development committee (committee): sets priorities; "
                            "On-Farm Trial Network (initiative): field-scale crop trials")))
        cid = wa.propose_value(self.db, Who.named_agent("Updating agent"), rid,
                               "initiatives_working_groups",
                               {"entries": [{"name": "Soy Challenge", "kind": "program",
                                             "description": "funds farmer ideas"},
                                            "A (committee): one; B (initiative): two"]},
                               source_url="https://example.org/programs",
                               owner_user_id=self.user)["review_item_id"]
        change = self.store.get(cid)["agent_metadata"]["fact_change"]
        self.assertEqual([e["name"] for e in change["proposed"]["value"]["entries"]],
                         ["Soy Challenge", "A", "B"])
        self.assertEqual([e["name"] for e in change["current"]["value"]["entries"]],
                         ["Market Development committee", "On-Farm Trial Network"])

    def test_a_detected_hub_is_listed_in_hub_recommendations(self):
        fingerprint = uuid.uuid4().hex
        out = wa.propose_hub(self.db, Who.named_agent("Hub detection"),
                             {"name": f"Davis Water Hub {self.tag}", "city": "Davis", "state": "CA",
                              "country": "United States", "radius_miles": 200},
                             {"dimension": "sector", "dimension_key": "WATER", "membership_fingerprint": fingerprint,
                              "rationale": "Ten independent families in five categories.",
                              "family_count": 10, "families_required": 10, "category_count": 5,
                              "categories_required": 5, "core_radius_miles": 50, "radius_miles": 200,
                              "members": [{"actor_id": str(uuid.uuid4()), "name": "A lab",
                                           "actor_category": "research_center", "category_type": "independent"}]},
                             owner_user_id=self.user)
        listed = [h for h in self.store.hub_proposals() if h["proposed_hub_id"] == out["review_item_id"]]
        self.assertEqual(len(listed), 1)
        hub = listed[0]
        self.assertEqual((hub["name"], hub["primary_city"], hub["state"], hub["created_hub"]),
                         (f"Davis Water Hub {self.tag}", "Davis", "CA", False))
        self.assertEqual((hub["family_count"], hub["category_count"], len(hub["members"])), (10, 5, 1))
        self.assertEqual((hub["status"], hub["decidable"], hub["members"][0]["joined"]), ("Waiting", True, False))

        # Hub Recommendations' buttons (11 Dec 2026): confirmed, and a rejection says why.
        hid = out["review_item_id"]
        with self.assertRaises(ReviewValidationError):
            dr.decide_hub(self.store, hid, approve=True)
        with self.assertRaises(ReviewValidationError):
            dr.decide_hub(self.store, hid, approve=False, confirmed=True, reason=" ")
        with self.assertRaises(KeyError):
            dr.decide_hub(self.store, str(uuid.uuid4()), approve=True, confirmed=True)
        done = dr.decide_hub(self.store, hid, approve=True, confirmed=True, name=f"Valley Hub {self.tag}",
                             radius_miles=120, members=[])
        self.assertEqual((done["status"], done["members_added"]), ("Approved", 0))
        hub = [h for h in self.store.hub_proposals() if h["proposed_hub_id"] == hid][0]
        self.assertEqual((hub["name"], hub["radius_miles"], hub["created_hub"], hub["decidable"]),
                         (f"Valley Hub {self.tag}", 120.0, True, False))
        with self.assertRaises(ReviewConflict):
            dr.decide_hub(self.store, hid, approve=False, confirmed=True, reason="Changed my mind")


class RunGroupTests(unittest.TestCase):
    """Which Request Type a run's cards sit under in Review (10 Dec 2026)."""

    def test_each_kind_of_run_is_filed_where_its_page_opens_it(self):
        from src.review.store import run_name, run_type_of

        rid = str(uuid.uuid4())
        find = dr._run_of({"run_id": rid, "request_kind": "Update request", "request_mode": "find",
                           "request_title": "Desalination pilots"})
        update = dr._run_of({"run_id": rid, "request_kind": "Update request", "request_mode": "update",
                             "request_title": "General update: Delta"})
        feed = dr._run_of({"run_id": rid, "request_kind": "Data Feed import", "request_title": "Kansas"})
        # Monitor's Show Results opens "discovery:<run id>" under Find New Records.
        self.assertEqual(find[0], f"discovery:{rid}")
        self.assertEqual(run_type_of(find[0], "actor", find[1]), "discovery_actors")
        self.assertEqual(run_name(find[1], find[0]), "Desalination pilots")
        self.assertEqual(run_type_of(update[0], "actor", update[1]), "actor_updates")
        self.assertEqual(run_type_of(feed[0], "actor", feed[1]), "data_feed")


if __name__ == "__main__":
    unittest.main()
