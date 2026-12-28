"""The Data Feed on the new database (9 Dec 2026): a checked import -> a request / run /
run_items, each row through the writer; Import History and Withdraw read and close it.

The checks that need no database always run. The rest go through the real service into a
throwaway local database (WRITER_TEST_DATABASE_URL, migrations 000-012); never the new
Supabase project or the live one.
"""
import inspect
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import httpx
import psycopg

from src import directory_writes as dw
from src.datafeed import directory_feed as df
from src.datafeed import originals
from src.datafeed.service import DataFeedError

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
ROOT = Path(__file__).resolve().parents[1]
REQUIRED = {"actor_category": "Research Center / Institute / Laboratory", "description": "A lab.",
            "primary_sector": "Water"}


class WithoutDatabaseTests(unittest.TestCase):
    def test_records_are_written_only_by_the_writer(self):
        source = inspect.getsource(df)
        for table in ("organization", "event", "person", "record ", "record_source",
                      "review_item", "relationship", "decision"):
            self.assertNotIn(f"INSERT INTO directory.{table}", source)
            self.assertNotIn(f"UPDATE directory.{table}", source)

    def test_every_box_has_the_column_the_field_definitions_give_it(self):
        sys.path.insert(0, str(ROOT / "ghus-backend"))
        try:
            from agents.collection.field_definitions import STORAGE
        finally:
            sys.path.remove(str(ROOT / "ghus-backend"))
        approved = {}
        for column, box in STORAGE["actor"].items():
            approved.setdefault(box, set()).add(column)
        for box, column in df.BOX_COLUMNS.items():
            self.assertIn(column, approved.get(box, set()), box)

    def test_storage_keeps_the_file_or_says_it_is_kept_here_only(self):
        sent = []

        def answer(request):
            sent.append((request.method, request.url.path, request.headers.get("apikey")))
            return httpx.Response(200, content=b"xlsx-bytes")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run__file.xlsx"
            path.write_bytes(b"xlsx-bytes")
            with patch.dict(os.environ, {"DATAFEED_STORAGE_URL": "", "DATAFEED_STORAGE_KEY": ""}):
                self.assertFalse(originals.upload(path, "datafeed/run__file.xlsx"))
            env = {"DATAFEED_STORAGE_URL": "https://example-project.supabase.co",
                   "DATAFEED_STORAGE_KEY": "test-key-not-real"}
            with patch.dict(os.environ, env):
                transport = httpx.MockTransport(answer)
                self.assertTrue(originals.upload(path, "datafeed/run__file.xlsx", transport=transport))
                got = originals.download("datafeed/other__file.xlsx", Path(tmp) / "cache", transport=transport)
                self.assertEqual(got.read_bytes(), b"xlsx-bytes")
                failing = httpx.MockTransport(lambda r: httpx.Response(500))
                self.assertFalse(originals.upload(path, "datafeed/x", transport=failing))
        self.assertEqual(sent[0][:2], ("POST", "/storage/v1/object/datafeed-originals/datafeed/run__file.xlsx"))
        self.assertEqual(sent[1][0], "GET")

    def test_the_status_line_says_when_part_waits_in_review(self):
        page = (ROOT / "frontend" / "datafeed.js").read_text(encoding="utf-8")
        self.assertIn('if (c.in_review) return {label: "Partly in Review", tone: "partly"};', page)


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class ThroughTheServiceTests(unittest.TestCase):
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
                        "VALUES (%s, %s, 'Feed Tester', 'editor', 'Active')", (self.user, f"{self.user}@test.invalid"))
        connect = lambda: psycopg.connect(URL, options="-c search_path=directory,extensions,public")  # noqa: E731
        for p in (patch.object(dw, "current_user_id", side_effect=lambda: self.user),
                  patch("src.identity.current_user_id", side_effect=lambda: self.user),
                  patch.dict(os.environ, {"DATAFEED_STORAGE_URL": "", "DATAFEED_STORAGE_KEY": ""})):
            p.start()
            self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.service = df.DirectoryDataFeedService(connect=connect, preview_dir=Path(tmp.name) / "previews")
        self.tag = uuid.uuid4().hex                      # long: never a "similar name" of an earlier run's rows

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def org(self, name, state="CA", website=None):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', 'Verified')", (rid, name))
        self.db.execute("INSERT INTO directory.organization (record_id, name, state, website) VALUES (%s, %s, %s, %s)",
                        (rid, name, state, website))
        return rid

    def send(self, record_type, records, **extra):
        preview = self.service.validate_manual(record_type, records)
        self.assertTrue(preview["can_confirm"], preview)
        return self.service.confirm(preview["preview_id"], import_name=f"Test import {self.tag}",
                                    accept_left_out=False, uploaded_by="Feed Tester", attest_source=True,
                                    admission="directory", attest_authorized=True, **extra)

    def history_of(self, run_id):
        return next((h for h in self.service.history() if h["run_id"] == run_id), None)

    # -------------------------------------------------------------------------------
    def test_a_new_organization_is_added_as_the_uploader_with_its_sources(self):
        name = f"Feed Water Lab {self.tag}"
        done = self.send("actor", [{
            "name": name, "website": f"https://feed-{self.tag}.org", "actor_category": "Research Center / Institute / Laboratory",
            "description": "Studies salinity.", "primary_sector": "Water", "city": "Davis", "state_code": "California",
            "country": "USA", "main_funders": "NSF; USDA", "topic_research_focus": "Salinity",
            "ghus_notes": "Met at WEFTEC"}])
        self.assertEqual((done["stored"], done["admission"]), (1, "directory"))
        self.assertEqual(done["not_kept"], [{"row_number": 1, "fields": ["topic_research_focus"]}])
        rid = done["placed"][0]["entity_id"]
        row = self.get("SELECT r.status, r.origin, r.owner_user_id::text, o.category, o.primary_sector, o.state, "
                       "o.country, o.main_funders, o.ghus_notes FROM directory.record r "
                       "JOIN directory.organization o USING (record_id) WHERE record_id = %s", rid)
        self.assertEqual(row, ("Verified", "Data Feed", self.user, "Research Center / Institute / Laboratory",
                               "Water", "CA", "United States", ["NSF", "USDA"], "Met at WEFTEC"))
        kinds = {k for (k,) in self.db.execute(
            "SELECT s.kind FROM directory.record_source rs JOIN directory.source s USING (source_id) "
            "WHERE rs.record_id = %s", (rid,)).fetchall()}
        self.assertEqual(kinds, {"GHUS", "Web page"})
        self.assertEqual(self.get("SELECT outcome, saved_record_id::text FROM directory.run_item WHERE run_id = %s",
                                  done["run_id"]), ("Saved", rid))
        listed = self.history_of(done["run_id"])
        self.assertEqual((listed["counts"]["approved_new"], listed["uploaded_by"], listed["can_withdraw"]),
                         (1, "Feed Tester", False))
        self.assertEqual(self.service.import_records(done["run_id"])[0]["status"], "Added to the Directory")
        self.assertEqual(self.service.created_entities(done["run_id"]), [rid])

    def test_the_same_organization_is_filled_never_overwritten(self):
        name = f"Feed Existing Center {self.tag}"
        rid = self.org(name, website=f"https://existing-{self.tag}.org")
        # Its website written another way: the same organization (the one duplicate rule).
        done = self.send("actor", [{**REQUIRED, "name": name, "website": f"https://www.existing-{self.tag}.org/",
                                    "description": "A new description.", "state_code": "CA", "country": "USA"}])
        self.assertEqual(done["placed"][0], {"row_number": 1, "outcome": "matched_existing", "entity_id": rid})
        self.assertEqual(self.get("SELECT website, description FROM directory.organization WHERE record_id = %s", rid),
                         (f"https://existing-{self.tag}.org", "A new description."))
        self.assertEqual(self.get("SELECT outcome FROM directory.run_item WHERE run_id = %s", done["run_id"])[0],
                         "Updated existing")

    def test_a_possible_duplicate_waits_in_review_and_can_be_withdrawn(self):
        name = f"Feed Twin Institute {self.tag}"
        other = self.org(name, state="NY")
        done = self.send("actor", [{**REQUIRED, "name": name, "website": f"https://twin-{self.tag}.org",
                                    "state_code": "CA", "country": "USA"}])
        self.assertEqual(done["stored"], 0)
        card = self.get("SELECT kind, status, other_record_id::text, run_id::text FROM directory.review_item "
                        "WHERE run_id = %s", done["run_id"])
        self.assertEqual(card, ("Possible duplicate", "Waiting", other, done["run_id"]))
        listed = self.history_of(done["run_id"])
        self.assertEqual((listed["counts"]["in_review"], listed["can_withdraw"]), (1, True))
        self.service.withdraw(done["run_id"], by="Feed Tester")
        self.assertEqual(self.get("SELECT status FROM directory.review_item WHERE run_id = %s", done["run_id"])[0],
                         "Withdrawn")
        self.assertEqual(self.get("SELECT outcome FROM directory.run_item WHERE run_id = %s", done["run_id"])[0],
                         "Withdrawn")
        self.assertIsNone(self.history_of(done["run_id"]))
        with self.assertRaises(DataFeedError):
            self.service.withdraw(done["run_id"], by="Feed Tester")

    def test_a_person_is_added_with_an_unknown_organization_kept_as_text(self):
        done = self.send("person", [{"first_name": "Ana", "last_name": f"Ruiz{self.tag}", "role": "Director",
                                     "affiliation": f"Nowhere Institute {self.tag}",
                                     "linkedin_url": "https://www.linkedin.com/in/ana-ruiz-test", "bio": "Hydrologist.",
                                     "ghus_notes": "Met her at WEFTEC."}])
        self.assertEqual(done["organizations_missing"], [f"Nowhere Institute {self.tag}"])
        rid = done["placed"][0]["entity_id"]
        self.assertEqual(self.get("SELECT organization, title, ghus_notes FROM directory.person WHERE record_id = %s", rid),
                         (f"Nowhere Institute {self.tag}", "Director", "Met her at WEFTEC."))
        self.assertEqual(self.history_of(done["run_id"])["organizations_missing"], [f"Nowhere Institute {self.tag}"])

    def test_an_event_names_what_has_no_place_on_the_new_database(self):
        done = self.send("event", [{"name": f"Feed Water Summit {self.tag}", "event_type": "Summit",
                                    "start_date": "03/04/2027", "recurring_pattern": "Recurring",
                                    "event_format": "Hybrid", "website": f"https://summit-{self.tag}.org",
                                    "organizer": "Somebody Unknown", "sectors": "Water"}])
        rid = done["placed"][0]["entity_id"]
        self.assertEqual(self.get("SELECT event_type, event_format, frequency, sectors, organizers "
                                  "FROM directory.event WHERE record_id = %s", rid),
                         ("Summit", "Hybrid", None, ["Water"], ["Somebody Unknown"]))
        self.assertEqual(done["not_kept"], [{"row_number": 1, "fields": ["recurring_pattern"]}])

    def test_refused_before_anything_is_written(self):
        preview = self.service.validate_manual("actor", [{"name": f"Feed Refused {self.tag}",
                                                          "website": "https://refused.org"}])
        people = self.service.validate_manual("person", [{"first_name": "Ana", "last_name": f"Refused{self.tag}",
                                                          "role": "Director", "bio": "Hydrologist."}])
        before = self.get("SELECT count(*) FROM directory.request")[0]
        # Complete and Update is for organizations on the new database for now (15 Dec 2026).
        for which, extra, words in ((people, {"ai_enrichment": True}, "Complete and Update"),
                                    (preview, {"admission": "review"}, "stored in the Directory")):
            kwargs = dict(import_name="x", accept_left_out=False, uploaded_by="Feed Tester", attest_source=True,
                          admission="directory", attest_authorized=True)
            kwargs.update(extra)
            with self.assertRaises(DataFeedError) as refused:
                self.service.confirm(which["preview_id"], **kwargs)
            self.assertIn(words, str(refused.exception))
        self.assertEqual(self.get("SELECT count(*) FROM directory.request")[0], before)

    def test_complete_and_update_reads_the_organizations_once_they_are_stored(self):
        # 15 Dec 2026: stored first, then the update run on each, in the background.
        started = []
        self.service.bridge.start = lambda command, **kw: started.append((command, kw)) or type(
            "Process", (), {"pid": 4242})()
        with patch.dict(os.environ, {"DATABASE_URL": URL}):
            done = self.send("actor", [{**REQUIRED, "name": f"Feed Complete Lab {self.tag}",
                                        "website": f"https://complete-{self.tag}.org", "state_code": "CA",
                                        "country": "USA"}], ai_enrichment=True)
        self.assertEqual(done["enriching"], {"started": True, "max_usd": 1.0})
        self.assertEqual(self.get("SELECT outcome FROM directory.run_item WHERE run_id = %s", done["run_id"])[0],
                         "Saved")                                     # stored before it is completed
        (command, kw), = started
        self.assertEqual(command[-6:], ["agents.collection.directory_request_runner", "--complete-import",
                                        done["run_id"], "--live", "--max-usd", "1.00"])
        self.assertTrue(str(kw["cwd"]).endswith("ghus-backend"))
        # Unticked (and by default): stored as given, nothing started.
        self.send("actor", [{**REQUIRED, "name": f"Feed Plain Lab {self.tag}",
                             "website": f"https://plain-{self.tag}.org"}])
        self.assertEqual(len(started), 1)

    def test_without_an_account_nothing_is_stored(self):
        preview = self.service.validate_manual("actor", [{"name": f"Feed Nobody {self.tag}",
                                                          "website": "https://nobody.org"}])
        self.user = None
        with self.assertRaises(DataFeedError):
            self.service.confirm(preview["preview_id"], import_name="x", accept_left_out=False,
                                 uploaded_by="Someone", attest_source=True, admission="directory",
                                 attest_authorized=True)
        self.assertIsNone(self.get("SELECT 1 FROM directory.request WHERE title = 'x'"))

    def test_the_same_file_is_not_imported_twice(self):
        sha = uuid.uuid4().hex * 2
        batch = {"record_type": "actor", "method": "upload", "import_name": f"File {self.tag}",
                 "file_name": "orgs.xlsx", "file_sha256": sha, "admission": "directory",
                 "rows": [{"row_number": 1, "payload": {"name": f"Feed File Org {self.tag}",
                                                        "website": "https://file-org.org"},
                           "match": {"kind": "new"}, "warnings": []}]}
        first = self.service.bridge.stage(batch)
        self.assertEqual(self.get("SELECT kind, file_path, content_sha256 FROM directory.source WHERE run_id = %s",
                                  first["run_id"]),
                         ("Uploaded document", f"datafeed/{first['run_id']}__orgs.xlsx", sha))
        self.assertEqual(self.service.bridge.check(batch)["already_imported_run_id"], first["run_id"])
        self.assertEqual(self.service.bridge.stage(batch)["status"], "already_imported")


if __name__ == "__main__":
    unittest.main()
