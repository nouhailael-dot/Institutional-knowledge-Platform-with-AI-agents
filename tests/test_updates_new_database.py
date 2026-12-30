"""Organization updates on the new database, the platform's side (9 Dec 2026): the bridge
sends them to the backend's new-database command, and the Monitor page's search reads the
new tables. The updates themselves are tested in
``ghus-backend/tests/agent/test_directory_updates.py`` (the backend has a ``src`` of its
own, so the two cannot share one process).
"""
import os
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psycopg

from src.discovery import directory_search
from src.discovery.bridge import DiscoveryBridge, DiscoveryBridgeError

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")
ROOT = Path(__file__).resolve().parents[1]


class BridgeTests(unittest.TestCase):
    def test_the_bridge_sends_updates_to_the_new_database_command(self):
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            return SimpleNamespace(stdout='{"ok": true}', returncode=0)

        bridge = DiscoveryBridge(project_root=ROOT / "ghus-backend", database_url="postgresql://x/y_test",
                                 run_command=run)
        owner = str(uuid.uuid4())
        with patch("src.db.DATABASE_SCHEMA", "directory"):
            bridge.apply_update("a" * 32, owner=owner)
            bridge.plan_update(str(uuid.uuid4()), {"scope": "missing"})
            bridge.options()
        with patch("src.db.DATABASE_SCHEMA", "public"):
            bridge.apply_update("b" * 32, owner=owner)
        with patch("src.db.DATABASE_SCHEMA", "directory"):
            # A Deep Pull verified with edits, rejected, or found waiting again.
            bridge.apply_update("c" * 32, {"scale": "120 researchers"}, "Ismail", owner=owner)
            bridge.reject_update("d" * 32, "Ismail")
            bridge.pending_deep_pull(str(uuid.uuid4()))
        self.assertIn("--edits-json", calls[4])
        self.assertEqual(calls[4][-4:], ["--reviewer", "Ismail", "--owner", owner])
        for call in calls[4:]:
            self.assertIn("agents.collection.directory_updates", call)
        self.assertIn("agents.collection.directory_updates", calls[0])
        self.assertEqual(calls[0][-2:], ["--owner", owner])
        self.assertIn("agents.collection.directory_updates", calls[1])
        self.assertIn("agents.collection.directory_requests", calls[2])
        self.assertIn("agents.collection.actor_updates", calls[3])
        self.assertNotIn("--owner", calls[3])

    def test_requests_name_their_owner_on_the_new_database_only(self):
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            return SimpleNamespace(stdout='{"ok": true}', returncode=0)

        bridge = DiscoveryBridge(project_root=ROOT / "ghus-backend", database_url="postgresql://x/y_test",
                                 run_command=run)
        owner, sid = str(uuid.uuid4()), str(uuid.uuid4())
        with patch("src.db.DATABASE_SCHEMA", "directory"):
            bridge.create({"title": "x"}, owner=owner)
            bridge.change(sid, "pause", owner=owner)
            bridge.set_end_date(sid, "2027-03-01", owner=owner)
            bridge.create_update_request({"actor_ids": []}, owner=owner)
            bridge.change_update_request(sid, "cancel", owner=owner)
            with self.assertRaises(DiscoveryBridgeError):
                bridge.create({"title": "x"}, owner="not-an-account")
        with patch("src.db.DATABASE_SCHEMA", "public"):
            bridge.create({"title": "x"}, owner=owner)
        for call in calls[:3]:
            self.assertIn("agents.collection.directory_requests", call)
        for call in calls[3:5]:
            self.assertIn("agents.collection.directory_updates", call)
        for call in calls[:5]:
            self.assertEqual(call[-3:], ["--owner", owner, "--live"])
        self.assertIn("agents.collection.discovery_requests", calls[5])
        self.assertNotIn("--owner", calls[5])

    def test_run_now_starts_the_new_database_runner_for_the_account_that_pressed_it(self):
        started = []

        def start(command, **kwargs):
            started.append(command)
            return SimpleNamespace(poll=lambda: None, pid=1)

        bridge = DiscoveryBridge(project_root=ROOT / "ghus-backend",
                                 database_url="postgresql://ghus_test@127.0.0.1:56432/y_test",
                                 run_command=lambda *a, **k: None, start_process=start,
                                 run_state=lambda sid: {"exists": True, "status": "active",
                                                        "runner_busy": False, "request_busy": False,
                                                        "runs_going": 0})
        owner, sid = str(uuid.uuid4()), str(uuid.uuid4())
        with patch("src.db.DATABASE_SCHEMA", "directory"), \
                patch("src.discovery.bridge._require_contact", lambda: None):
            answer = bridge.run_now(sid, user="Ismail", owner=owner)
        self.assertTrue(answer["started"])
        self.assertIn("agents.collection.directory_request_runner", started[0])
        self.assertEqual(started[0][started[0].index("--request-id") + 1], sid)
        self.assertEqual(started[0][started[0].index("--started-by") + 1], owner)
        self.assertNotIn("--allow-shared-database", started[0])     # a local *_test database
        paused = DiscoveryBridge(project_root=ROOT / "ghus-backend", database_url="postgresql://x/y_test",
                                 start_process=start,
                                 run_state=lambda sid: {"exists": True, "status": "paused"})
        with patch("src.db.DATABASE_SCHEMA", "directory"), \
                patch("src.discovery.bridge._require_contact", lambda: None), \
                self.assertRaises(DiscoveryBridgeError) as refused:
            paused.run_now(str(uuid.uuid4()), user="Ismail", owner=owner)
        self.assertIn("paused", str(refused.exception))

    def test_the_one_off_spending_is_counted(self):
        from src import dashboard
        self.assertNotIn("One-off organization updates", dashboard.NOT_COUNTED_YET)
        self.assertNotIn("Monitor and Update", dashboard.NOT_COUNTED_YET)       # each run is in usage


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def org(self, name, *, website="https://lab.example.org", state="CA", status="Verified"):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Manual', %s)", (rid, name, status))
        self.db.execute("INSERT INTO directory.organization (record_id, name, category, state, website, "
                        "primary_sector) VALUES (%s, %s, 'Research Center / Institute / Laboratory', %s, %s, "
                        "'Water')", (rid, name, state, website))
        return rid

    def test_search_by_words_and_by_group(self):
        tag = uuid.uuid4().hex[:6]
        connect = lambda: psycopg.connect(URL)  # noqa: E731
        rid = self.org(f"Delta Water Lab {tag}")
        no_site = self.org(f"Delta Water Lab {tag} annex", website=None)
        rejected = self.org(f"Delta Water Lab {tag} old", status="Rejected")
        found = directory_search.search_organizations(f"Delta Water Lab {tag}", connect=connect)
        ids = [a["actor_id"] for a in found["actors"]]
        self.assertEqual(ids, [rid])                                  # no website, rejected: left out
        actor = found["actors"][0]
        self.assertEqual((actor["actor_category"], actor["state"]), ("research_center", "CA"))
        self.assertTrue(actor["sectors"])
        everyone = directory_search.search_organizations(f"Delta Water Lab {tag}", updatable_only=False,
                                                         connect=connect)
        self.assertIn(no_site, [a["actor_id"] for a in everyone["actors"]])
        self.assertNotIn(rejected, [a["actor_id"] for a in everyone["actors"]])
        group = directory_search.search_organizations("", category="research_center", state="CA",
                                                      sector=actor["sectors"][0], connect=connect, limit=50)
        self.assertGreaterEqual(group["total"], 1)
        self.assertEqual(directory_search.search_organizations("x", connect=connect), {"actors": [], "total": 0})


if __name__ == "__main__":
    unittest.main()
