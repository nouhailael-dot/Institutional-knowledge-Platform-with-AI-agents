"""Review Results on the new database (9 Dec 2026): the store in review_item, decisions
through the writer.

Runs on the throwaway local database (WRITER_TEST_DATABASE_URL, migrations 000-009),
never the new Supabase project or the live one."""
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg

from src.review import pg_store
from src.review.store import ReviewConflict, ReviewValidationError
from writer import Who
from writer import review as wr
from writer import save as ws

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class NewDatabaseReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.tag = uuid.uuid4().hex[:8]
        self.user = self.account("editor")
        connect = lambda: psycopg.connect(URL, options="-c search_path=directory,extensions,public")
        self.acting = patch("src.directory_writes.current_user_id", return_value=self.user)
        for p in (patch.object(pg_store, "get_connection", side_effect=connect), self.acting):
            p.start()
            self.addCleanup(p.stop)
        self.store = pg_store.PgReviewStore()

    # -- fixtures (this test's own database) -------------------------------------------
    def account(self, role):
        uid = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (uid,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Review Tester', %s, 'Active')", (uid, f"{uid}@test.invalid", role))
        return uid

    def org(self, name, **cols):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Imported', 'Verified')", (rid, name))
        cols = {"name": name, **cols}
        self.db.execute(f"INSERT INTO directory.organization (record_id, {', '.join(cols)}) "
                        f"VALUES (%s, {', '.join(['%s'] * len(cols))})", (rid, *cols.values()))
        return rid

    def card(self, name=None, **cols):
        return ws.Card(record_type="organization",
                       columns={"name": name or f"Phosphate Lab {self.tag}", "city": "Bartow",
                                "state": "FL", "category": "University / Academic Institution",
                                "category_type": "Research Lab / Center", **cols},
                       origin="Explore and Map", sector="Agriculture",
                       sources=[ws.Source(url="https://example.org/lab", supports="its page")],
                       source_ref="map:test", note="Explore and Map: Florida phosphate")

    def held_duplicate(self):
        other = self.org(f"Phosphate Lab {self.tag}", city="Bartow", state="FL")
        with psycopg.connect(URL) as conn:
            out = ws.hold_possible(conn, Who.person(self.user), other, self.card(),
                                   reason="same name")
        return out["review_item_id"], other

    def held_new(self, name=None, **kwargs):
        with psycopg.connect(URL) as conn:
            return wr.hold_new(conn, Who.person(self.user), self.card(name), **kwargs)["review_item_id"]

    def decide(self, cid, kind, **extra):
        decision = self.store.admission_request(cid, decision_kind=kind, reviewer="x",
                                                idempotency_key=uuid.uuid4().hex, confirmed=True,
                                                **extra)
        return self.store.apply(decision)

    def one(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def records_named(self, name):
        return self.one("SELECT count(*) FROM directory.record WHERE name = %s", name)[0]

    # -- reading -------------------------------------------------------------------------
    def test_a_possible_duplicate_shows_with_the_page_fields_and_its_match(self):
        cid, other = self.held_duplicate()
        item = self.store.get(cid)
        self.assertEqual(item["status"], "pending_review")
        self.assertEqual(item["entity_type"], "actor")
        self.assertEqual(item["review_reason"], "possible_duplicate")
        self.assertEqual(item["reviewed_payload"]["actor_category"], "university_academic")
        self.assertEqual(item["reviewed_payload"]["category_type"], "research_lab_center")
        self.assertEqual(item["reviewed_payload"]["location_city"], "Bartow")
        self.assertEqual(item["reviewed_payload"]["primary_sector"], "AGRI")
        self.assertEqual(item["top_matches"][0]["entity_id"], other)
        listed = self.store.list(status="pending_review", search=self.tag)
        self.assertEqual([c["candidate_id"] for c in listed["candidates"]], [cid])
        self.assertTrue(listed["admission_configured"])
        self.assertEqual(listed["candidates"][0]["run_group_key"], "map:test")
        self.assertTrue(listed["candidates"][0]["run_label"].startswith("Explore and Map · Florida phosphate"))

    def test_an_unknown_card_is_not_found(self):
        with self.assertRaises(KeyError):
            self.store.get(str(uuid.uuid4()))
        with self.assertRaises(KeyError):
            self.store.get("not-an-id")

    # -- editing a waiting card ------------------------------------------------------------
    def test_edit_turns_page_codes_into_columns_and_refuses_what_is_not_kept(self):
        cid = self.held_new()
        item = self.store.update(cid, {"actor_category": "startup",
                                       "category_type": "university_spinout", "state": "Texas",
                                       "location_city": "Houston"})
        self.assertEqual(item["reviewed_payload"]["actor_category"], "startup")
        self.assertEqual(item["reviewed_payload"]["category_type"], "university_spinout")
        cols = self.one("SELECT payload->'columns' FROM directory.review_item WHERE review_item_id=%s", cid)[0]
        self.assertEqual((cols["category"], cols["state"], cols["city"]),
                         ("Startup / Emerging Technology Company", "TX", "Houston"))
        self.assertEqual(cols["region"], "South Central / Texas Gulf")
        with self.assertRaises(ReviewValidationError):
            self.store.update(cid, {"primary_lifecycle_role": "Scale-up"})
        with self.assertRaises(ReviewValidationError):
            self.store.update(cid, {"category_type": "medical_school"})   # not a company type

    # -- decisions ---------------------------------------------------------------------------
    def test_verify_adds_the_record_with_its_decision_and_closes_the_card(self):
        cid = self.held_new()
        out = self.decide(cid, "new", edited_payload={"description": "Studies phosphate."})
        rid = out["canonical_entity_id"]
        self.assertEqual(self.one("SELECT status, origin, source_ref FROM directory.record WHERE record_id=%s", rid),
                         ("Verified", "Explore and Map", "map:test"))
        self.assertEqual(self.one("SELECT description, primary_sector FROM directory.organization "
                                  "WHERE record_id=%s", rid), ("Studies phosphate.", "Agriculture"))
        self.assertEqual(self.one("SELECT action, review_item_id::text FROM directory.decision WHERE record_id=%s", rid),
                         ("Verify", cid))
        self.assertEqual(self.one("SELECT count(*) FROM directory.record_source WHERE record_id=%s", rid)[0], 1)
        item = self.store.get(cid)
        self.assertEqual((item["status"], item["decision_kind"]), ("approved", "new"))
        with self.assertRaises(ReviewConflict):
            self.decide(cid, "new")

    def test_same_as_fills_only_empty_fields_and_keeps_the_card_in_a_merge_decision(self):
        cid, other = self.held_duplicate()
        self.decide(cid, "same_existing", target_id=other)
        row = self.one("SELECT city, category, primary_sector FROM directory.organization WHERE record_id=%s", other)
        self.assertEqual(row, ("Bartow", "University / Academic Institution", "Agriculture"))
        action, snapshot = self.one("SELECT action, snapshot FROM directory.decision WHERE record_id=%s", other)
        self.assertEqual(action, "Merge")
        self.assertEqual(snapshot["columns"]["city"], "Bartow")
        self.assertEqual(self.records_named(f"Phosphate Lab {self.tag}"), 1)    # no second record
        self.assertEqual(self.store.get(cid)["status"], "approved")

    def test_same_as_needs_the_existing_record(self):
        cid, _ = self.held_duplicate()
        with self.assertRaises(ReviewValidationError):
            self.decide(cid, "same_existing")

    def test_reject_saves_nothing_and_keeps_the_reason(self):
        cid = self.held_new()
        self.decide(cid, "reject", rejection_reason="Outside target geography")
        self.assertEqual(self.records_named(f"Phosphate Lab {self.tag}"), 0)
        self.assertEqual(self.one("SELECT action, reason, record_id FROM directory.decision "
                                  "WHERE review_item_id=%s", cid), ("Reject", "Outside target geography", None))
        item = self.store.get(cid)
        self.assertEqual((item["status"], item["rejection_reason"]),
                         ("rejected_by_reviewer", "Outside target geography"))

    def test_reject_without_a_reason_says_so(self):
        cid = self.held_new()
        self.decide(cid, "reject")
        self.assertEqual(self.one("SELECT reason FROM directory.decision WHERE review_item_id=%s", cid)[0],
                         "No reason given")

    def test_park_adds_a_parked_record_and_verify_later_decides_that_same_record(self):
        cid = self.held_new()
        rid = self.decide(cid, "defer")["canonical_entity_id"]
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Parked")
        self.assertEqual(self.one("SELECT region FROM directory.organization WHERE record_id=%s", rid)[0],
                         "Southeast")                         # from its state, FL
        listed = self.store.list(status="parked", search=self.tag)
        self.assertEqual([c["candidate_id"] for c in listed["candidates"]], [cid])
        self.assertEqual(self.store.list(status="pending_review", search=self.tag)["candidates"], [])
        with self.assertRaises(ReviewConflict):
            self.decide(cid, "defer")
        with self.assertRaises(ReviewValidationError):
            self.decide(cid, "same_existing", target_id=rid)
        self.decide(cid, "new")
        self.assertEqual(self.records_named(f"Phosphate Lab {self.tag}"), 1)
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Verified")
        self.assertEqual([r[0] for r in self.db.execute(
            "SELECT action FROM directory.decision WHERE record_id=%s ORDER BY decided_at", (rid,))],
            ["Park", "Verify"])
        self.assertEqual(self.store.get(cid)["status"], "approved")

    def test_a_parked_card_is_verified_with_the_page_form_unchanged_but_not_edited(self):
        # 9 Dec 2026, found on the new project: the page sends its whole form with Verify
        # ("USA", the region it fills in); that is not an edit.
        cid = self.held_new()
        rid = self.decide(cid, "defer")["canonical_entity_id"]
        form = {**self.store.get(cid)["reviewed_payload"], "country": "USA", "region": "Southeast"}
        form.pop("state_code", None)
        with self.assertRaises(ReviewValidationError):
            self.decide(cid, "new", edited_payload={**form, "location_city": "Tampa"})
        self.decide(cid, "new", edited_payload=form)
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Verified")

    def test_the_form_s_country_and_region_are_saved_with_an_ordinary_card(self):
        cid = self.held_new()
        form = {**self.store.get(cid)["reviewed_payload"], "country": "USA", "region": "Southeast"}
        form.pop("state_code", None)
        rid = self.decide(cid, "new", edited_payload=form)["canonical_entity_id"]
        self.assertEqual(self.one("SELECT country, region, primary_sector FROM directory.organization "
                                  "WHERE record_id=%s", rid), ("United States", "Southeast", "Agriculture"))

    def test_park_then_reject_rejects_the_parked_record(self):
        cid = self.held_new()
        rid = self.decide(cid, "defer")["canonical_entity_id"]
        self.decide(cid, "reject", rejection_reason="Not relevant to GHUS sectors")
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Rejected")
        self.assertEqual(self.store.get(cid)["status"], "rejected_by_reviewer")

    def test_a_card_from_a_run_gives_its_run_item_the_outcome(self):
        req = self.one("INSERT INTO directory.request (kind, title) VALUES ('Data Feed import', 'Test import') "
                       "RETURNING request_id")[0]
        run = self.one("INSERT INTO directory.run (request_id) VALUES (%s) RETURNING run_id", req)[0]
        ri = self.one("INSERT INTO directory.run_item (run_id, record_type, payload) "
                      "VALUES (%s, 'organization', '{}') RETURNING run_item_id", run)[0]
        cid = self.held_new(run_id=str(run), run_item_id=str(ri))
        self.assertEqual(self.one("SELECT outcome FROM directory.run_item WHERE run_item_id=%s", ri)[0],
                         "Waiting in Review")
        self.assertEqual(self.store.get(cid)["run_group_key"], str(run))
        group = next(g for g in self.store.run_groups() if g["key"] == str(run))
        self.assertEqual((group["label"].split(" · ")[:2], group["run_type"]),
                         (["Data Feed import", "Test import"], "data_feed"))
        rid = self.decide(cid, "new")["canonical_entity_id"]
        self.assertEqual(self.one("SELECT outcome, saved_record_id::text FROM directory.run_item "
                                  "WHERE run_item_id=%s", ri), ("Saved", rid))

    def test_a_viewer_cannot_decide(self):
        cid = self.held_new()
        self.acting.stop()
        viewer = self.account("viewer")
        with patch("src.directory_writes.current_user_id", return_value=viewer):
            with self.assertRaises(ReviewValidationError):
                self.decide(cid, "new")
        self.acting.start()
        self.assertEqual(self.store.get(cid)["status"], "pending_review")

    def test_the_old_agents_card_kinds_are_refused_with_a_reason(self):
        with self.assertRaises(ReviewValidationError):
            self.store.change_request("x", "y", choice="use_new")


if __name__ == "__main__":
    unittest.main()
