"""The writer's Directory buttons on a real copy of the new database's tables.

Needs a throwaway PostgreSQL with migrations 000-008 applied (and stand-ins for
Supabase's ``auth.users`` and ``extensions``), named by WRITER_TEST_DATABASE_URL;
skipped without it. Never point it at the new Supabase project or the live one.
"""
import os
import unittest
import uuid

import psycopg

from writer import NotAllowed, NotFound, Who, WriterError
from writer import directory as d

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class DirectoryWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("The writer tests run on a local throwaway database only.")
        cls.conn = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    # -- fixtures (written directly: this is the test's own database) -----------------
    def account(self, role="editor", status="Active"):
        uid = str(uuid.uuid4())
        self.conn.execute("INSERT INTO auth.users (id) VALUES (%s)", (uid,))
        self.conn.execute(
            "INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
            "VALUES (%s, %s, 'Test person', %s, %s)", (uid, f"{uid}@test.invalid", role, status))
        return Who.person(uid)

    def organization(self, name="Test Org", status="Pending review"):
        rid = str(uuid.uuid4())
        self.conn.execute(
            "INSERT INTO directory.record (record_id, record_type, name, origin, status) "
            "VALUES (%s, 'organization', %s, 'Manual', %s)", (rid, name, status))
        self.conn.execute(
            "INSERT INTO directory.organization (record_id, name, city) VALUES (%s, %s, 'Davis')",
            (rid, name))
        return rid

    def one(self, query, *params):
        return self.conn.execute(query, params).fetchone()

    def decisions(self, rid):
        return [r[0] for r in self.conn.execute(
            "SELECT action FROM directory.decision WHERE record_id = %s ORDER BY decided_at, decision_id",
            (rid,)).fetchall()]

    # -- Verify, Reject, Park ----------------------------------------------------------
    def test_verify_sets_status_and_decision_and_change_log_names_the_person(self):
        who, rid = self.account(), self.organization()
        out = d.verify(self.conn, who, rid)
        self.assertEqual(out["status"], "Verified")
        self.assertEqual(out["previous_status"], "Pending review")
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0], "Verified")
        self.assertEqual(self.decisions(rid), ["Verify"])
        log = self.one("SELECT changed_by_user_id::text, changed_by_agent, new_value #>> '{}' "
                       "FROM directory.change_log WHERE record_id=%s AND field_name='status'", rid)
        self.assertEqual(log, (who.user_id, None, "Verified"))

    def test_reject_needs_a_reason(self):
        who, rid = self.account(), self.organization()
        with self.assertRaises(WriterError):
            d.reject(self.conn, who, rid, reason="   ")
        self.assertEqual(self.decisions(rid), [])
        d.reject(self.conn, who, rid, reason="Not in scope")
        self.assertEqual(self.one("SELECT reason FROM directory.decision WHERE record_id=%s", rid)[0],
                         "Not in scope")

    def test_park(self):
        who, rid = self.account(), self.organization()
        self.assertEqual(d.park(self.conn, who, rid)["status"], "Parked")

    def test_verifying_a_verified_record_records_nothing(self):
        who, rid = self.account(), self.organization(status="Verified")
        self.assertTrue(d.verify(self.conn, who, rid)["unchanged"])
        self.assertEqual(self.decisions(rid), [])

    def test_viewer_cannot_decide_and_nothing_is_saved(self):
        who, rid = self.account(role="viewer"), self.organization()
        with self.assertRaises(NotAllowed):
            d.verify(self.conn, who, rid)
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", rid)[0],
                         "Pending review")

    def test_inactive_account_and_unknown_account_and_agent_are_refused(self):
        rid = self.organization()
        with self.assertRaises(NotAllowed):
            d.verify(self.conn, self.account(status="Deactivated"), rid)
        with self.assertRaises(NotAllowed):
            d.verify(self.conn, Who.person(str(uuid.uuid4())), rid)
        with self.assertRaises(NotAllowed):
            d.verify(self.conn, Who.named_agent("Updating agent"), rid)

    def test_unknown_record(self):
        with self.assertRaises(NotFound):
            d.verify(self.conn, self.account(), str(uuid.uuid4()))
        with self.assertRaises(NotFound):
            d.verify(self.conn, self.account(), "not-an-id")

    # -- Remove / Restore ------------------------------------------------------------
    def test_remove_then_restore_goes_back_to_the_status_before(self):
        who, rid = self.account(), self.organization(status="Verified")
        with self.assertRaises(WriterError):
            d.remove_from_directory(self.conn, who, rid, reason="")
        self.assertEqual(d.remove_from_directory(self.conn, who, rid, reason="Closed")["status"], "Rejected")
        with self.assertRaises(WriterError):
            d.remove_from_directory(self.conn, who, rid, reason="again")
        self.assertEqual(d.restore_to_directory(self.conn, who, rid)["status"], "Verified")
        self.assertEqual(self.decisions(rid), ["Remove from directory", "Restore"])
        with self.assertRaises(WriterError):
            d.restore_to_directory(self.conn, who, rid)

    # -- Edit ------------------------------------------------------------------------
    def test_edit_writes_only_real_changes_and_logs_each_field(self):
        who, rid = self.account(), self.organization()
        out = d.edit(self.conn, who, rid, {"city": "Davis", "website": "https://ucdavis.edu",
                                            "topics": ["soil", "water"]})
        self.assertEqual(sorted(out["changed"]), ["topics", "website"])
        fields = {r[0] for r in self.conn.execute(
            "SELECT field_name FROM directory.change_log WHERE record_id=%s", (rid,)).fetchall()}
        self.assertEqual(fields, {"topics", "website"})
        self.assertEqual(self.decisions(rid), ["Edit"])
        again = d.edit(self.conn, who, rid, {"website": "https://ucdavis.edu"})
        self.assertEqual(again["changed"], [])
        self.assertEqual(self.decisions(rid), ["Edit"])

    def test_edit_name_follows_on_the_record(self):
        who, rid = self.account(), self.organization(name="Old name")
        self.assertEqual(d.edit(self.conn, who, rid, {"name": "New name"})["name"], "New name")
        self.assertEqual(self.one("SELECT name FROM directory.record WHERE record_id=%s", rid)[0], "New name")
        with self.assertRaises(WriterError):
            d.edit(self.conn, who, rid, {"name": "  "})

    def test_edit_refuses_unknown_and_fixed_fields_and_bad_values(self):
        who, rid = self.account(), self.organization()
        for changes in ({"colour": "red"}, {"record_id": str(uuid.uuid4())}, {}):
            with self.assertRaises(WriterError):
                d.edit(self.conn, who, rid, changes)
        with self.assertRaises(psycopg.Error):
            d.edit(self.conn, who, rid, {"state": "XX"})      # not a state: the database refuses
        self.assertEqual(self.decisions(rid), [])

    def test_emptied_field_is_empty(self):
        who, rid = self.account(), self.organization()
        self.assertEqual(d.edit(self.conn, who, rid, {"city": ""})["changed"], ["city"])
        self.assertIsNone(self.one("SELECT city FROM directory.organization WHERE record_id=%s", rid)[0])

    # -- Delete / Restore deleted ------------------------------------------------------
    def test_delete_keeps_a_copy_and_restore_brings_it_back(self):
        who, rid = self.account(), self.organization(status="Verified")
        out = d.delete(self.conn, who, rid, reason="Duplicate")
        self.assertEqual(out["keep_days"], 30)
        deleted_by, days = self.one(
            "SELECT deleted_by::text, round(extract(epoch FROM purge_after - deleted_at) / 86400) "
            "FROM directory.record WHERE record_id=%s", rid)
        self.assertEqual((deleted_by, days), (who.user_id, 30))
        snap = self.one("SELECT snapshot FROM directory.decision WHERE record_id=%s AND action='Delete'", rid)[0]
        self.assertEqual(snap["row"]["city"], "Davis")
        self.assertEqual(snap["record"]["status"], "Verified")
        with self.assertRaises(WriterError):
            d.verify(self.conn, who, rid)                     # a deleted record is not decided on
        d.restore_deleted(self.conn, who, rid)
        self.assertEqual(self.one("SELECT deleted_at, purge_after, status FROM directory.record "
                                  "WHERE record_id=%s", rid), (None, None, "Verified"))
        with self.assertRaises(WriterError):
            d.restore_deleted(self.conn, who, rid)
        self.assertEqual(self.decisions(rid), ["Delete", "Restore"])

    def test_viewer_cannot_delete(self):
        with self.assertRaises(NotAllowed):
            d.delete(self.conn, self.account(role="viewer"), self.organization())


if __name__ == "__main__":
    unittest.main()
