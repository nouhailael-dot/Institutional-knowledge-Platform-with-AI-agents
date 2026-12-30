"""Review Results on the new database (9 Dec 2026): the page's routes -> the card store
(src/review/directory_review.py) -> the writer (writer/review.py).

The checks that need no database always run. The rest go through the real routes into a
throwaway local database (WRITER_TEST_DATABASE_URL, migrations 000-012); never the new
Supabase project or the live one.
"""
import inspect
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb

import backend.app as app
from src import directory_writes as dw
from src.review import directory_review as dr

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


class WithoutDatabaseTests(unittest.TestCase):
    def test_the_card_store_never_writes_a_table_itself(self):
        source = inspect.getsource(dr)
        for word in ("UPDATE ", "INSERT ", "DELETE ", "bridge"):
            self.assertNotIn(word, source)

    def test_the_review_routes_go_to_the_new_store_first(self):
        for route in (app.review_candidate_decision, app.review_candidate_update,
                      app.review_item_decision, app.review_category_decisions,
                      app.review_candidate_approve, app.review_candidate_reject):
            source = inspect.getsource(route)
            self.assertLess(source.index("on_new_database()"), source.index("review_store()")
                            if "review_store()" in source else len(source))

    def test_page_fields_and_columns_round_trip(self):
        class Lists(dr._Lists):
            def __init__(self):
                self.category = {"university_academic": "University / Academic Institution"}
                self.types = {("University / Academic Institution", "college_school"): "College / School"}
                self.sector = {"AGRI": "Agriculture"}
        lists = Lists()
        columns = {"name": "Plant Lab", "category": "University / Academic Institution",
                   "category_type": "College / School", "primary_sector": "Agriculture",
                   "city": "Davis", "current_activities": ["Field trials"], "trl": 4}
        page = lists.page("organization", columns)
        self.assertEqual((page["actor_category"], page["category_type"], page["primary_sector"]),
                         ("university_academic", "college_school", "AGRI"))
        self.assertEqual(page["current_activities"], "Field trials")
        # Unchanged fields keep their stored form; changed ones are written back.
        back = lists.columns("organization", {**page, "location_city": "Fresno"}, columns)
        self.assertEqual(back["current_activities"], ["Field trials"])
        self.assertEqual(back["city"], "Fresno")
        with self.assertRaises(app.ReviewValidationError):
            lists.columns("organization", {"full_name": "x"}, columns)


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class ThroughTheRoutesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.user = self.account()
        connect = lambda: psycopg.connect(URL)  # noqa: E731
        patches = [patch.object(app, "on_new_database", return_value=True),
                   patch.object(dw, "get_connection", side_effect=connect),
                   patch.object(dr, "get_connection", side_effect=connect),
                   patch.object(dw, "current_user_id", side_effect=lambda: self.user),
                   patch.object(dr, "current_user_id", side_effect=lambda: self.user),
                   patch("src.identity.current_user_id", side_effect=lambda: self.user),
                   patch.object(app, "_directory_changed", return_value=None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        app.review_store.cache_clear()
        self.addCleanup(app.review_store.cache_clear)

    # -- fixtures ---------------------------------------------------------------------
    def account(self, role="editor"):
        uid = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (uid,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Route Reviewer', %s, 'Active')", (uid, f"{uid}@test.invalid", role))
        return uid

    def record(self, name, **cols):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        names = ["record_id", "name", *cols]
        self.db.execute(f"INSERT INTO directory.organization ({', '.join(names)}) "
                        f"VALUES ({', '.join(['%s'] * len(names))})", [rid, name, *cols.values()])
        return rid

    def card(self, kind="New record", name=None, owner="me", **cols):
        name = name or f"Route Card {uuid.uuid4().hex}"
        payload = cols.pop("payload", None) or {
            "name": name, "record_type": "organization", "origin": "Data Feed", "sector": "Water",
            "columns": {"name": name, "category": "Research Center / Institute / Laboratory",
                        "city": "Davis", "state": "CA", "current_activities": ["Trials"]},
            "sources": [{"url": "https://route-card.org", "supports": "name"}]}
        return str(self.db.execute(
            "INSERT INTO directory.review_item (kind, record_id, other_record_id, field_name, "
            "current_value, proposed_value, payload, owner_user_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "RETURNING review_item_id",
            (kind, cols.get("record_id"), cols.get("other_record_id"), cols.get("field_name"),
             Jsonb(cols["current_value"]) if "current_value" in cols else None,
             Jsonb(cols["proposed_value"]) if "proposed_value" in cols else None,
             Jsonb(payload), self.user if owner == "me" else owner)).fetchone()[0])

    def listed(self, **filters):
        return {c["candidate_id"]: c for c in
                app.review_candidates(**{"status": "pending_review", "entity_type": None,
                                         "source_run_id": None, "run_group": None, "actor_category": None,
                                         "review_reason": None, "region": None, "search": None,
                                         "refresh": False, **filters})["candidates"]}

    def decide(self, cid, kind, **extra):
        return app.review_candidate_decision(cid, app.ReviewAdmissionRequest(
            decision_kind=kind, idempotency_key=str(uuid.uuid4()), confirmed=True, **extra))

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    # -- tests --------------------------------------------------------------------------
    def test_a_new_record_card_reads_as_the_page_expects_and_is_verified_with_edits(self):
        tag = uuid.uuid4().hex[:8]                      # its own record: Verify stops on a twin
        cid = self.card(name=f"Route Lab {tag}")
        card = self.listed()[cid]
        self.assertEqual(card["entity_type"], "actor")
        self.assertEqual(card["reviewed_payload"]["actor_category"], "research_center")
        self.assertEqual(card["review_reason"], "data_feed")
        self.assertEqual(card["reviewed_payload"]["primary_sector"], "WATER")   # as the writer will file it
        opened = app.review_candidate(cid)              # what only an opened card carries
        self.assertIn("location_city", opened["editable_fields"])
        self.assertEqual(opened["evidence"][0]["url"], "https://route-card.org")
        app.review_candidate_update(cid, app.ReviewUpdateRequest(fields={"website": f"https://lab-{tag}.org"}))
        out = self.decide(cid, "new", ghus_notes="Met them at WEFTEC")
        self.assertEqual(out["status"], "approved")
        rid = out["canonical_entity_id"]
        self.assertEqual(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s", rid)[0],
                         "Water")
        self.assertEqual(self.get("SELECT o.website, o.ghus_notes, o.current_activities, r.status, r.owner_user_id::text "
                                  "FROM directory.organization o JOIN directory.record r USING (record_id) "
                                  "WHERE record_id=%s", rid),
                         (f"https://lab-{tag}.org", "Met them at WEFTEC", ["Trials"], "Verified", self.user))
        self.assertNotIn(cid, self.listed())
        self.assertIn(cid, self.listed(status="approved"))
        with self.assertRaises(HTTPException) as again:
            self.decide(cid, "new")
        self.assertEqual(again.exception.status_code, 409)

    def test_a_possible_duplicate_is_the_same_record_or_rejected(self):
        existing = self.record("Route Twin", website="https://twin.org")
        cid = self.card("Possible duplicate", name="Route Twin", other_record_id=existing)
        card = self.listed()[cid]
        self.assertEqual(card["review_reason"], "possible_duplicate")
        self.assertEqual(card["top_matches"][0]["entity_id"], existing)
        out = self.decide(cid, "same_existing", target_id=existing)
        self.assertEqual(out["canonical_entity_id"], existing)
        self.assertEqual(self.get("SELECT website, city FROM directory.organization WHERE record_id=%s",
                                  existing), ("https://twin.org", "Davis"))
        other = self.card("Possible duplicate", name="Route Twin", other_record_id=existing)
        self.decide(other, "reject", rejection_reason="Duplicate of an existing record")
        self.assertEqual(self.get("SELECT status FROM directory.review_item WHERE review_item_id=%s",
                                  other)[0], "Rejected")

    def test_park_counts_apart(self):
        cid = self.card()
        self.decide(cid, "defer", notes="Ask Zahra")
        listing = app.review_candidates(status="parked", entity_type=None, source_run_id=None,
                                        run_group=None, actor_category=None, review_reason=None,
                                        region=None, search=None, refresh=False)
        self.assertIn(cid, {c["candidate_id"] for c in listing["candidates"]})
        self.assertGreaterEqual(listing["counts"]["parked"], 1)
        self.assertNotIn(cid, self.listed())

    def test_someone_elses_card_is_not_shown(self):
        other = self.account()
        cid = self.card(owner=other)
        self.assertNotIn(cid, self.listed())
        with self.assertRaises(HTTPException) as hidden:
            app.review_candidate(cid)
        self.assertEqual(hidden.exception.status_code, 404)

    def test_a_verified_deep_pull_shows_on_the_profile(self):
        rid = self.record("Route Deep Org", description="Short.")
        request = self.get("INSERT INTO directory.request (kind, title, scope, status) VALUES "
                           "('Record check', 'Deep Pull Route Deep Org', %s, 'Ended') RETURNING request_id",
                           Jsonb({"record_id": rid, "depth": "deep"}))[0]
        run = self.get("INSERT INTO directory.run (request_id, status, trigger, finished_at) VALUES "
                       "(%s, 'Finished', 'Manual', now()) RETURNING run_id", request)[0]
        self.db.execute("INSERT INTO directory.run_item (run_id, record_type, payload, outcome) VALUES "
                        "(%s, 'organization', %s, 'Not saved')", (run, Jsonb({"deep_pull": {
                            "research_themes": {"collection_state": "found", "value": ["Water reuse"],
                                                "source_url": "https://deep.org/research"},
                            "funded_initiatives": {"collection_state": "not_found", "value": None}}})))
        cid = self.card("New value", record_id=rid, field_name="description",
                        current_value="Short.", proposed_value="Longer.", payload={})
        facts = {f["fact_key"]: f for f in app.review_candidate(cid)["agent_metadata"]["facts"]}
        self.assertEqual(facts["research_themes"], {
            "fact_type": "deep_pull", "layer": 2, "fact_key": "research_themes",
            "collection_state": "found", "value": ["Water reuse"],
            "source_url": "https://deep.org/research"})
        self.assertEqual(facts["funded_initiatives"]["collection_state"], "not_found")

    def test_a_new_value_is_used_or_kept(self):
        rid = self.record("Route Value Org", description="Short.")
        cid = self.card("New value", record_id=rid, field_name="description",
                        current_value="Short.", proposed_value="A fuller description of the org.",
                        payload={})
        self.assertEqual(self.listed()[cid]["agent_metadata"]["review_kind"], "pending_update")
        card = app.review_candidate(cid)
        self.assertEqual(card["agent_metadata"]["fact_change"]["proposed"]["value"],
                         "A fuller description of the org.")
        self.decide(cid, "new")
        self.assertEqual(self.get("SELECT description FROM directory.organization WHERE record_id=%s",
                                  rid)[0], "A fuller description of the org.")

    def test_categories_and_locations(self):
        rid = self.record("Route Category Org")
        cat = self.card("Category doubt", record_id=rid, payload={"category": "Foundation / Nonprofit"})
        self.assertEqual(self.listed()[cat]["reviewed_payload"]["actor_category"], "foundation_nonprofit")
        out = app.review_category_decisions(app.ReviewCategoryRequest(
            candidate_ids=[cat], idempotency_key="k", confirmed=True))
        self.assertEqual(out["candidates"][0]["status"], "approved")
        self.assertEqual(self.get("SELECT category FROM directory.organization WHERE record_id=%s", rid)[0],
                         "Foundation / Nonprofit")
        place = self.card("Proposal", record_id=rid, payload={"proposal": "location"})
        self.assertEqual(self.listed()[place]["review_reason"], "location_unplaced")
        app.review_item_decision(place, app.ReviewItemDecisionRequest(
            decision_kind="resolve_location", idempotency_key="k2", confirmed=True,
            city="Lincoln", state="NE"))
        self.assertEqual(self.get("SELECT city, state, country FROM directory.organization WHERE record_id=%s",
                                  rid), ("Lincoln", "NE", "United States"))

    def test_a_viewer_is_refused_and_nothing_changes(self):
        cid = self.card()
        self.user = self.account("viewer")
        self.db.execute("UPDATE directory.review_item SET owner_user_id = %s WHERE review_item_id = %s",
                        (self.user, cid))
        with self.assertRaises(HTTPException) as refused:
            self.decide(cid, "new")
        self.assertEqual(refused.exception.status_code, 403)
        self.assertEqual(self.get("SELECT status FROM directory.review_item WHERE review_item_id=%s",
                                  cid)[0], "Waiting")

    def test_sectors_come_from_the_new_list(self):
        names = {s["name"] for s in app.review_sectors()["sectors"]}
        self.assertIn("AI & Data", names)


if __name__ == "__main__":
    unittest.main()
