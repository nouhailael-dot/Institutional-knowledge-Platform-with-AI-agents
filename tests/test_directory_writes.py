"""The Ecosystem Directory's buttons on the new database (8 Dec 2026): route -> page
fields to new columns -> the writer. Replaces the tests of the admission-bridge path.

The checks that need no database always run. The rest go through the real routes into
a throwaway local database (WRITER_TEST_DATABASE_URL, migrations 000-008, as in
test_writer_directory); never the new Supabase project or the live one.
"""
import inspect
import os
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import psycopg
from fastapi import HTTPException

import backend.app as app
from src import directory_writes as dw
from src.accounts.permissions import ROUTE_POLICY

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


class WithoutDatabaseTests(unittest.TestCase):
    def test_refused_before_anything_is_written(self):
        cases = [
            (lambda: app.directory_verify("hubs", "x", app.DirectoryVerification(verified=True, confirm=True)), 404),
            (lambda: app.directory_verify("actors", "x", app.DirectoryVerification(verified=False, confirm=True)), 400),
            (lambda: app.directory_verify("actors", "x", app.DirectoryVerification(verified=True)), 400),
            (lambda: app.directory_edit("sectors", "x", app.DirectoryEdit(changes={"name": "A"})), 404),
            (lambda: app.directory_edit("actors", "x", app.DirectoryEdit()), 400),
            (lambda: app.directory_remove("x", app.DirectoryDecision(reason="  ", confirm=True)), 400),
            (lambda: app.directory_remove("x", app.DirectoryDecision(reason="Closed")), 400),
            (lambda: app.directory_delete("sectors", "x", app.RecordDeletion(confirm=True)), 404),
            (lambda: app.directory_delete("actors", "x", app.RecordDeletion()), 400),
            (lambda: app.review_restore_deleted("x", app.RestoreRequest()), 400),
            (lambda: app.directory_park("hubs", "x", app.DirectoryPark(confirm=True)), 404),
            (lambda: app.directory_park("actors", "x", app.DirectoryPark()), 400),
        ]
        with patch.object(dw, "get_connection", side_effect=AssertionError("no database call")):
            for call, status in cases:
                with self.assertRaises(HTTPException) as raised:
                    call()
                self.assertEqual(raised.exception.status_code, status)

    def test_without_an_account_nothing_is_saved(self):
        with patch.object(dw, "current_user_id", return_value=None), \
                patch.object(dw, "get_connection", side_effect=AssertionError("no database call")):
            with self.assertRaises(HTTPException) as raised:
                app.directory_verify("actors", str(uuid.uuid4()), app.DirectoryVerification(verified=True, confirm=True))
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(app.review_deleted.__wrapped__() if hasattr(app.review_deleted, "__wrapped__")
                         else app.review_deleted(), {"deleted": [], "retention_days": 30})

    def test_the_routes_never_write_a_table_themselves(self):
        for route in (app.directory_remove, app.directory_restore, app.directory_edit,
                      app.directory_verify, app.directory_park, app.directory_delete, app.review_restore_deleted):
            source = inspect.getsource(route)
            self.assertIn("_writer_call(dw.", source)
            for word in ("UPDATE ", "INSERT ", "execute(", "bridge"):
                self.assertNotIn(word, source)
        module = inspect.getsource(dw)
        for word in ("UPDATE ", "INSERT ", "DELETE "):
            self.assertNotIn(word, module)

    def test_permissions_stay_on_the_routes(self):
        rule = {(r.method, r.template): r.permission for r in ROUTE_POLICY}
        self.assertEqual(rule[("POST", "/api/browse/{kind}/{record_id}/verify")], "review.decide")
        self.assertEqual(rule[("POST", "/api/browse/{kind}/{record_id}/park")], "review.decide")
        self.assertEqual(rule[("POST", "/api/browse/{kind}/{record_id}/delete")], "records.delete_permanent")

    def test_the_record_page_offers_verify_edit_and_delete_but_no_reject(self):
        """GHUS, 27 Nov 2026: a record not kept is deleted; there is no separate Reject."""
        page = (Path(__file__).resolve().parents[1] / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn('body:JSON.stringify({verified:true,confirm:true})', page)
        self.assertNotIn('setDeciding("reject")', page)
        self.assertIn("onClick=${()=>setDeleting(true)}>Delete</button>", page)

    def test_the_local_test_account_works_only_locally_without_sign_in(self):
        from src import identity
        uid = str(uuid.uuid4())
        base = {"COMPASS_LOCAL_TEST_USER_ID": uid, "GHUS_AUTH_MODE": "", "RENDER": ""}
        with patch.dict(os.environ, base):
            self.assertEqual(identity.current_user_id(), uid)
            self.assertEqual(identity.current_user(), "Local test account")
        for hosted in ({"RENDER": "true"}, {"GHUS_AUTH_MODE": "supabase"},
                       {"COMPASS_LOCAL_TEST_USER_ID": "not-an-id"}):
            with patch.dict(os.environ, {**base, **hosted}):
                self.assertIsNone(identity.current_user_id())

    def test_people_and_events_have_their_own_ghus_notes_on_the_page(self):
        from src import browse
        # Migration 014 (11 Dec 2026): read from the record, empty on a database without it.
        self.assertIn("to_jsonb(p)->>'ghus_notes' AS ghus_notes", inspect.getsource(browse.load_people))
        self.assertIn('"ghus_notes": r.get("ghus_notes")', inspect.getsource(browse.load_events))
        page = (Path(__file__).resolve().parents[1] / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn("const HAS_NOTES={actor:true,event:true,person:true};", page)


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
        self.user = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (self.user,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Route Tester', 'editor', 'Active')", (self.user, f"{self.user}@test.invalid"))
        patches = [patch.object(dw, "get_connection", side_effect=lambda: psycopg.connect(URL)),
                   patch.object(dw, "current_user_id", return_value=self.user),
                   patch("src.identity.current_user_id", return_value=self.user)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def record(self, record_type="organization", name="Prairie Water Lab", status="Pending review", **cols):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, %s, %s, 'Manual', %s)", (rid, record_type, name or cols.get("full_name"), status))
        cols = {"name": name, **cols} if name else cols
        keys = ", ".join(cols)
        self.db.execute(f"INSERT INTO directory.{record_type} (record_id, {keys}) "
                        f"VALUES (%s, {', '.join(['%s'] * len(cols))})", (rid, *cols.values()))
        return rid

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def test_verify_then_already_verified(self):
        rid = self.record()
        out = app.directory_verify("actors", rid, app.DirectoryVerification(verified=True, confirm=True))
        self.assertEqual((out["status"], out["current_status"]), ("applied", "verified"))
        again = app.directory_verify("actors", rid, app.DirectoryVerification(verified=True, confirm=True))
        self.assertEqual(again["status"], "unchanged")
        self.assertEqual(self.get("SELECT by_user_id::text FROM directory.decision WHERE record_id=%s", rid)[0], self.user)

    def test_park_keeps_the_record_with_its_reason_then_already_parked(self):
        rid = self.record()
        out = app.directory_park("actors", rid, app.DirectoryPark(reason="  Waiting for  the IT meeting ", confirm=True))
        self.assertEqual((out["status"], out["current_status"]), ("applied", "parked"))
        self.assertEqual(self.get("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Parked")
        self.assertEqual(self.get("SELECT action, reason, by_user_id::text FROM directory.decision WHERE record_id=%s", rid),
                         ("Park", "Waiting for the IT meeting", self.user))
        self.assertEqual(app.directory_park("actors", rid, app.DirectoryPark(confirm=True))["status"], "unchanged")

    def test_edit_maps_the_page_fields_onto_the_new_columns(self):
        rid = self.record()
        out = app.directory_edit("actors", rid, app.DirectoryEdit(
            changes={"alt_names": "PWL, Prairie Lab", "state": "California", "actor_type": "",
                     "primary_technical_focus": "Soil sensors", "current_activities": "Field trials"},
            ghus_notes="Met at CES"))
        self.assertEqual(out["status"], "applied")
        row = self.get("SELECT other_names, state, technical_focus, current_activities, ghus_notes "
                       "FROM directory.organization WHERE record_id=%s", rid)
        # Current Activities is saved as its entries (16 Dec 2026).
        self.assertEqual(row, (["PWL", "Prairie Lab"], "CA", "Soil sensors",
                               {"entries": [{"description": "Field trials"}]}, "Met at CES"))

    def test_edit_fills_a_category_field_by_its_column(self):
        """16 Dec 2026: Edit lists every field of the category, and saves any of them."""
        rid = self.record(category="Company / Corporate Organization")
        out = app.directory_edit("actors", rid, app.DirectoryEdit(
            changes={"company_size": "About 1,200 employees (2025)",
                     "products_segments": "Almonds; Almond milk"}))
        self.assertEqual(out["status"], "applied")
        self.assertEqual(self.get("SELECT company_size FROM directory.organization WHERE record_id=%s",
                                  rid)[0], "About 1,200 employees (2025)")
        with self.assertRaises(HTTPException):
            app.directory_edit("actors", rid, app.DirectoryEdit(changes={"record_id": "x"}))

    def test_edit_sets_a_sector_on_the_list_only(self):
        rid = self.record()
        out = app.directory_edit("actors", rid, app.DirectoryEdit(changes={"primary_sector": "water"}))
        self.assertEqual(out["status"], "applied")
        self.assertEqual(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s", rid)[0],
                         "Water")
        with self.assertRaises(HTTPException) as raised:
            app.directory_edit("actors", rid, app.DirectoryEdit(changes={"primary_sector": "Underwater Basket Weaving"}))
        self.assertIn("not on the sector list", raised.exception.detail)
        app.directory_edit("actors", rid, app.DirectoryEdit(changes={"primary_sector": ""}))
        self.assertIsNone(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s", rid)[0])
        person = self.record("person", name=None, full_name="Sector Person")
        app.directory_edit("people", person, app.DirectoryEdit(changes={"sectors": "Health; Water"}))
        self.assertEqual(self.get("SELECT sectors FROM directory.person WHERE record_id=%s", person)[0],
                         ["Health", "Water"])

    def test_edit_refusals_come_back_as_sentences(self):
        rid = self.record()
        for changes, status, words in (
                ({"state": "Atlantis"}, 422, "Unknown US state"),
                ({"actor_type": "Not a category"}, 422, "not on its list"),
                ({"hubs": "X"}, 422, "can't be edited"),
        ):
            with self.assertRaises(HTTPException) as raised:
                app.directory_edit("actors", rid, app.DirectoryEdit(changes=changes))
            self.assertEqual(raised.exception.status_code, status)
            self.assertIn(words, raised.exception.detail)
        with self.assertRaises(HTTPException) as raised:
            app.directory_edit("events", rid, app.DirectoryEdit(changes={"name": "X"}))
        self.assertEqual(raised.exception.status_code, 404)        # an organization, not an event

    def test_people_and_events_keep_ghus_notes(self):
        for kind, page_kind, table in (("person", "people", "person"), ("event", "events", "event")):
            rid = self.record(kind, **({"name": None, "full_name": "Notes Person"} if kind == "person"
                                       else {"name": "Notes Event"}))
            out = app.directory_edit(page_kind, rid, app.DirectoryEdit(changes={}, ghus_notes=f"Met the {kind} at CES"))
            self.assertEqual(out["status"], "applied")
            self.assertEqual(self.get(f"SELECT ghus_notes FROM directory.{table} WHERE record_id=%s", rid),
                             (f"Met the {kind} at CES",))

    def test_event_fields(self):
        rid = self.record("event", name="Soil Summit")
        app.directory_edit("events", rid, app.DirectoryEdit(changes={
            "thematic_focus": "soil, water", "start_date": "2027-03-04", "recurring_pattern": "Annual"}))
        self.assertEqual(self.get("SELECT topics, start_date::text, frequency FROM directory.event WHERE record_id=%s", rid),
                         (["soil", "water"], "2027-03-04", "Annual"))
        with self.assertRaises(HTTPException) as raised:
            app.directory_edit("events", rid, app.DirectoryEdit(changes={"start_date": "4 March"}))
        self.assertIn("date", raised.exception.detail)
        with self.assertRaises(HTTPException) as raised:
            app.directory_edit("events", rid, app.DirectoryEdit(changes={"location": "Davis"}))
        self.assertIn("venue, city and state", raised.exception.detail)

    def test_remove_and_restore(self):
        rid = self.record(status="Verified")
        app.directory_remove(rid, app.DirectoryDecision(reason="Closed", confirm=True))
        self.assertEqual(self.get("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Rejected")
        app.directory_restore(rid, app.DirectoryDecision(confirm=True))
        self.assertEqual(self.get("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Verified")

    def test_delete_pending_deletion_and_restore(self):
        rid = self.record(website="https://pwl.example")
        out = app.directory_delete("actors", rid, app.RecordDeletion(reason="Duplicate", confirm=True))
        listed = app.review_deleted()["deleted"]
        self.assertEqual([(d["deletion_id"], d["entity_type"], d["name"], d["days_remaining"], d["deleted_by"])
                          for d in listed], [(out["deletion_id"], "actor", "Prairie Water Lab", 29, "Route Tester")])
        self.assertEqual(listed[0]["details"]["website"], "https://pwl.example")
        back = app.review_restore_deleted(out["deletion_id"], app.RestoreRequest(confirm=True))
        self.assertEqual((back["entity_type"], back["entity_id"]), ("actor", rid))
        self.assertEqual(app.review_deleted()["deleted"], [])
        with self.assertRaises(HTTPException) as raised:
            app.review_restore_deleted(str(uuid.uuid4()), app.RestoreRequest(confirm=True))
        self.assertEqual(raised.exception.status_code, 404)

    def test_event_lists_choices_and_region_follow_their_lists(self):
        rid = self.record("event", name="Water Week")
        app.directory_edit("events", rid, app.DirectoryEdit(changes={
            "sponsoring_orgs": "Acme, Inc.; Water Foundation", "thematic_focus": "soil; water, reuse",
            "access_type": "paid, Free", "recurring_pattern": "annual"}))
        self.assertEqual(self.get("SELECT sponsors, topics, access_type, frequency FROM directory.event "
                                  "WHERE record_id=%s", rid),
                         (["Acme, Inc.", "Water Foundation"], ["soil", "water, reuse"], ["Paid", "Free"], "Annual"))
        app.directory_edit("events", rid, app.DirectoryEdit(changes={"recurring_pattern": "Not Found"}))
        self.assertIsNone(self.get("SELECT frequency FROM directory.event WHERE record_id=%s", rid)[0])
        for changes, words in (({"access_type": "Open"}, "Access must be one of: Open registration"),
                               ({"recurring_pattern": "Weekly"}, "Frequency must be one of")):
            with self.assertRaises(HTTPException) as raised:
                app.directory_edit("events", rid, app.DirectoryEdit(changes=changes))
            self.assertIn(words, raised.exception.detail)
        org = self.record()
        region = self.get("SELECT region FROM directory.state WHERE state_code = 'CA'")[0]
        app.directory_edit("actors", org, app.DirectoryEdit(changes={"region": region.upper()}))
        self.assertEqual(self.get("SELECT region FROM directory.organization WHERE record_id=%s", org)[0], region)
        with self.assertRaises(HTTPException) as raised:
            app.directory_edit("actors", org, app.DirectoryEdit(changes={"region": "Somewhere"}))
        self.assertIn("Region must be one of", raised.exception.detail)

    def test_people_name_and_title(self):
        rid = self.record("person", name=None, full_name="Jane Doe")
        app.directory_edit("people", rid, app.DirectoryEdit(changes={"name": "Jane Q. Doe", "title": "Director"}))
        self.assertEqual(self.get("SELECT p.full_name, p.title, r.name FROM directory.person p "
                                  "JOIN directory.record r USING (record_id) WHERE record_id=%s", rid),
                         ("Jane Q. Doe", "Director", "Jane Q. Doe"))
        app.directory_edit("people", rid, app.DirectoryEdit(ghus_notes="Introduced by UC Davis"))   # migration 015
        self.assertEqual(self.get("SELECT ghus_notes FROM directory.person WHERE record_id=%s", rid),
                         ("Introduced by UC Davis",))

    def test_washington_dc_has_the_state_dc_and_the_list_is_the_50_states(self):
        # Migration 017 (14 Dec 2026): DC is the one district beside the 50 states; no territory.
        self.assertEqual(self.get("SELECT count(*) FILTER (WHERE NOT is_district), "
                                  "array_agg(state_code) FILTER (WHERE is_district), "
                                  "count(*) FILTER (WHERE state_code = 'PR') FROM directory.state"), (50, ["DC"], 0))
        rid = self.record(city="Washington")
        app.directory_edit("actors", rid, app.DirectoryEdit(changes={"state": "Washington, D.C."}))
        self.assertEqual(self.get("SELECT state, city, region, city_id IS NOT NULL FROM directory.organization "
                                  "WHERE record_id=%s", rid), ("DC", "Washington, DC", "Mid-Atlantic", True))
        event = self.record("event", name="Water Week DC", state="DC", city="Washington")   # any writer
        self.assertEqual(self.get("SELECT state, city FROM directory.event WHERE record_id=%s", event),
                         ("DC", "Washington, DC"))
        person = self.record("person", name=None, full_name="Dana Smith", city="District of Columbia")  # city only
        self.assertEqual(self.get("SELECT state, city FROM directory.person WHERE record_id=%s", person),
                         ("DC", "Washington, DC"))
        seattle = self.record(name="Seattle Lab", city="Seattle")
        app.directory_edit("actors", seattle, app.DirectoryEdit(changes={"state": "Washington"}))
        self.assertEqual(self.get("SELECT state, city FROM directory.organization WHERE record_id=%s", seattle),
                         ("WA", "Seattle"))                                  # the state stays a state
        with self.assertRaises(app.HTTPException) as raised:
            app.directory_edit("actors", rid, app.DirectoryEdit(changes={"state": "Puerto Rico"}))
        self.assertIn("Unknown US state", raised.exception.detail)

    def test_the_region_follows_the_state_and_the_page_gets_it_back(self):
        rid = self.record(city="Fresno", state="CA", region="West Coast / Pacific")
        out = app.directory_edit("actors", rid, app.DirectoryEdit(changes={"city": "Austin", "state": "Texas"}))
        self.assertEqual(out["saved"], {"city": "Austin", "state": "Texas", "region": "South Central / Texas Gulf"})
        out = app.directory_edit("actors", rid, app.DirectoryEdit(changes={"city": "Washington, DC", "state": ""}))
        self.assertEqual(out["saved"], {"city": "Washington, DC", "state": "Washington DC", "region": "Mid-Atlantic"})
        out = app.directory_edit("actors", rid, app.DirectoryEdit(changes={"city": "Washington, D.C.", "state": "Texas"}))
        self.assertEqual(out["saved"], {"city": "Washington, DC", "state": "Washington DC", "region": "Mid-Atlantic"})
        out = app.directory_edit("actors", rid, app.DirectoryEdit(changes={"city": "Austin", "state": "Texas"}))
        self.assertEqual(out["saved"], {"city": "Austin", "state": "Texas", "region": "South Central / Texas Gulf"})
        out = app.directory_edit("actors", rid, app.DirectoryEdit(changes={"description": "Sensors"}))
        self.assertNotIn("saved", out)                                   # no place changed

    def test_a_viewer_is_refused_by_the_writer_too(self):
        self.db.execute("UPDATE directory.app_user SET role = 'viewer' WHERE user_id = %s", (self.user,))
        with self.assertRaises(HTTPException) as raised:
            app.directory_delete("actors", self.record(), app.RecordDeletion(confirm=True))
        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()


class CategoryFieldsTests(unittest.TestCase):
    """16 Dec 2026 (GHUS): an organization's page shows every field its category has."""

    def test_a_company_has_its_own_fields_in_the_definitions_order_and_sections(self):
        from src.org_fields import NOT_LISTED, category_fields

        columns = ["company_size", "products_segments", "us_operations", "recent_activity",
                   "rankings", "description", "funding_signal", "name", "source_urls"]
        rows = category_fields("company", columns)
        fields = {k: (label, section) for k, label, section in rows}
        self.assertEqual(fields["company_size"], ("Company Size", "Company / Corporate Organization"))
        self.assertEqual(fields["name"][1], "Identity")
        self.assertEqual(fields["recent_activity"][1], "Activity")
        self.assertNotIn("rankings", fields)                           # a university's field
        self.assertFalse(set(fields) & NOT_LISTED)
        order = [k for k, _, _ in rows]
        self.assertLess(order.index("name"), order.index("recent_activity"))
        self.assertLess(order.index("funding_signal"), order.index("company_size"))  # common first
        self.assertNotIn("us_operations", {k for k, _, _ in category_fields("university_academic", columns)})

    def test_entries_show_one_per_line_lists_with_semicolons(self):
        from src.org_fields import display

        self.assertEqual(display({"entries": [{"date": "March 2026", "description": "Opened a pilot."},
                                              {"name": "BREW", "kind": "programme",
                                               "description": "An accelerator."}]}),
                         "- March 2026 - Opened a pilot.\n- BREW (programme): An accelerator.")
        self.assertEqual(display("A team (committee): sets priorities; B net (initiative): trials",
                                 "initiatives_working_groups"),
                         "- A team (committee): sets priorities\n- B net (initiative): trials")
        self.assertEqual(display(["Illinois", "Iowa"]), "Illinois; Iowa")
        self.assertEqual(display(False), "No")
        self.assertIsNone(display({}))

    def test_an_edited_entry_field_is_saved_as_its_entries(self):
        """16 Dec 2026: a line left as it was keeps its entry and every part; a new line is
        an entry of its own; a field of parts left as it was keeps its parts."""
        from src.org_fields import display, edited_value

        current = {"entries": [{"name": "BREW", "kind": "programme", "description": "An accelerator.",
                                "partners": ["A. O. Smith"], "start": "2024"}]}
        text = display(current, "current_activities") + "\n- Pilot Plant (project): Treats brackish water."
        saved = edited_value("current_activities", text, current)
        self.assertEqual(saved["entries"][0], current["entries"][0])          # every part kept
        self.assertEqual(saved["entries"][1], {"name": "Pilot Plant", "kind": "project",
                                               "description": "Treats brackish water."})
        dated = edited_value("recent_activity", "- March 2026 - Opened a pilot.", None)
        self.assertEqual(dated, {"entries": [{"date": "March 2026", "description": "Opened a pilot."}]})
        imported = "A team (committee): sets priorities; B net (initiative): trials"
        self.assertEqual(len(edited_value("initiatives_working_groups", imported, imported)["entries"]), 2)
        size = {"employees": 1200, "employees_year": "2025"}
        self.assertEqual(edited_value("company_size", display(size), size), size)
        self.assertIsNone(edited_value("recent_activity", "  ", current))
