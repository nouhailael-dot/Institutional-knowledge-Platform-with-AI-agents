"""The Dashboard on the new database (8 Dec 2026): activity by account, spending from
usage (every AI call, decision 8). Throwaway local database only (WRITER_TEST_DATABASE_URL)."""
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg

from src import dashboard, usage_ledger

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class NewDashboardTests(unittest.TestCase):
    def setUp(self):
        if "supabase" in URL:
            raise RuntimeError("Local throwaway database only.")
        self.db = psycopg.connect(URL, autocommit=True)
        self.addCleanup(self.db.close)
        self.me = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (self.me,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Dash Tester', 'editor', 'Active')", (self.me, f"{self.me}@t.invalid"))
        p = patch.object(dashboard, "_readonly", side_effect=lambda: psycopg.connect(URL))
        p.start()
        self.addCleanup(p.stop)

    def test_activity_is_what_i_added_and_decided(self):
        added, decided = str(uuid.uuid4()), str(uuid.uuid4())
        for rid, name, by in ((added, "Added Lab", self.me), (decided, "Verified Lab", None)):
            self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, created_by) "
                            "VALUES (%s, 'organization', %s, 'Manual', %s)", (rid, name, by))
            self.db.execute("INSERT INTO directory.organization (record_id, name) VALUES (%s, %s)", (rid, name))
        self.db.execute("INSERT INTO directory.decision (record_id, action, by_user_id) VALUES (%s, 'Verify', %s)",
                        (decided, self.me))
        self.db.execute("INSERT INTO directory.decision (record_id, action, by_user_id, decided_at) "
                        "SELECT record_id, 'Verify', %s, created_at FROM directory.record WHERE record_id = %s",
                        (self.me, added))                      # added and verified in one save
        rows = dashboard.directory_activity(self.me, days=7)
        self.assertEqual(len(rows), 2)
        self.assertEqual({(r["name"], r["action"], r["entity_type"]) for r in rows},
                         {("Added Lab", "added", "actor"), ("Verified Lab", "verified", "actor")})

    def test_spending_is_every_ai_call_of_mine_this_month(self):
        with patch("src.db.get_connection", side_effect=lambda: psycopg.connect(URL)):
            self.assertTrue(usage_ledger.record("Ask", user_id=self.me, cost_usd=0.0125, cost_basis="usage_priced",
                                                input_tokens=900, output_tokens=200, detail={"model": "m"}))
        self.db.execute("INSERT INTO directory.usage (user_id, kind, cost_usd, status, reserved_usd) "
                        "VALUES (%s, 'Explore and Map', 0.5, 'complete', 0.6)", (self.me,))
        self.db.execute("INSERT INTO directory.usage (user_id, kind, cost_usd, occurred_at) "
                        "VALUES (%s, 'Ask', 9, now() - interval '40 days')", (self.me,))   # an earlier month
        mine = dashboard.my_spending(self.me)
        self.assertEqual(mine["total_usd"], 0.5125)
        self.assertEqual({f["feature"]: f["spent_usd"] for f in mine["by_feature"]},
                         {"Ask COMPASS": 0.0125, "Explore and Map": 0.5})
        self.assertIn("Data Feed research", mine["not_counted"])
        months = {m["month"]: m for m in dashboard.spending_by_month()}
        self.assertTrue(any(b["person"] == "Dash Tester" and b["feature"] == "Ask COMPASS"
                            for m in months.values() for b in m["by"]))


if __name__ == "__main__":
    unittest.main()
