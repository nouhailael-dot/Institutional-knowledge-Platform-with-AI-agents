"""The map store on the new database (8 Dec 2026, migration 009): what the SQLite tests
check by reading the file, checked here in request / run / run_item / usage / run_cache.

Runs on the throwaway local database (WRITER_TEST_DATABASE_URL); the map store's own
tests also run against this store with -p tests.pg_map_store_plugin."""
import os
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg

from src.map_agent.run_store import BudgetStopped, MapStopped, RunContext

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class PgRunStoreTests(unittest.TestCase):
    def setUp(self):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        from src.map_agent.pg_run_store import PgRunStore
        self.store = PgRunStore(URL, namespace=f"test:{uuid.uuid4()}")
        self.db = psycopg.connect(URL, autocommit=True)
        self.addCleanup(self.db.close)

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def test_a_map_is_a_request_and_a_run(self):
        job = self.store.create("Soil labs in Florida")
        self.assertRegex(job, r"^[0-9a-f]{32}$")
        row = self.one("SELECT q.kind, q.title, q.budget_usd, r.status, r.map_status, r.stage, r.budget_usd "
                       "FROM directory.run r JOIN directory.request q USING (request_id) WHERE r.run_id = %s",
                       str(uuid.UUID(job)))
        self.assertEqual(row[:2], ("Explore and Map", "Soil labs in Florida"))
        self.assertEqual((float(row[2]), row[3], row[4], row[5], float(row[6])), (2.0, "Stopped", "draft", "Ready", 2.0))
        self.store.update(job, messages=[{"role": "user", "content": "hi"}], plan={"map_type": "actor"})
        got = self.store.get(job)
        self.assertEqual((got["description"], got["messages"][0]["content"], got["plan"]["map_type"]),
                         ("Soil labs in Florida", "hi", "actor"))
        self.assertEqual([m["id"] for m in self.store.recent()], [job])

    def test_the_extension_is_recorded_once(self):
        job = self.store.create()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(self.store.approve_extension, [job, job]))
        self.assertEqual(self.store.cached(job, "budget_approval")["approved_budget"], 3_000_000)
        self.assertEqual(float(self.one("SELECT budget_usd FROM directory.run WHERE run_id = %s",
                                        str(uuid.UUID(job)))[0]), 3.0)

    def test_two_calls_can_never_both_spend_the_last_of_the_budget(self):
        job = self.store.create(budget=1_000_000)
        self.store.claim(job, "running", "Research", ("draft",))
        start = Barrier(2)

        def try_reserve(_):
            start.wait()
            try:
                return self.store.reserve(job, "Selection", "fake", 600_000, {})
            except BudgetStopped:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(try_reserve, [1, 2]))
        self.assertEqual(sum(o is not None for o in outcomes), 1)
        self.assertEqual(self.store.get(job)["status"], "budget_stopped")

    def test_an_operation_is_paid_once_and_its_response_is_kept(self):
        job = self.store.create()
        self.store.claim(job, "running", "Research", ("draft",))
        call = self.store.reserve(job, "Selection", "fake", 1000, {"in": 1}, operation_key="op-1")
        with self.assertRaises(MapStopped):
            self.store.reserve(job, "Selection", "fake", 1000, {}, operation_key="op-1")
        self.store.settle(call, 400, {"input_tokens": 100}, {"content": [{"text": "Sample evidence"}]})
        self.assertEqual(self.store.operation(job, "op-1")["content"][0]["text"], "Sample evidence")
        row = self.one("SELECT status, cost_usd, reserved_usd, input_tokens FROM directory.usage WHERE usage_id = %s",
                       int(call))
        self.assertEqual((row[0], float(row[1]), float(row[2]), row[3]), ("complete", 0.0004, 0.001, 100))
        self.assertEqual(self.store.get(job)["cost"]["estimated_usd"], 0.0004)

    def test_a_restart_never_resubmits_and_an_unknown_charge_counts_at_its_maximum(self):
        job = self.store.create()
        self.store.claim(job, "running", "Research", ("draft",))
        self.store.reserve(job, "Selection", "fake", 5000, {})
        self.store.recover()
        got = self.store.get(job)
        self.assertEqual((got["status"], got["cost"]["usage_complete"]), ("interrupted", False))
        self.assertEqual(self.store.settle_unknown(job), 0.005)
        self.assertEqual(self.store.get(job)["status"], "cancelled")

    def test_cards_are_kept_in_run_item_and_a_saved_card_names_its_record(self):
        job = self.store.create()
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin) "
                        "VALUES (%s, 'organization', 'Soil Lab', 'Explore and Map')", (rid,))
        self.db.execute("INSERT INTO directory.organization (record_id, name) VALUES (%s, 'Soil Lab')", (rid,))
        cards = {"entities": {"actor": [
            {"name": "Soil Lab", "website": "https://soil.example", "match_strength": "strong",
             "match_explanation": "Soil research", "_db_save": {"outcome": "directory", "record_id": rid}},
            {"name": "Water Lab", "_review": "parked"},
            {"name": "Maybe Lab", "_db_save": {"outcome": "not_saved",
                                               "reason": "a person decides in Review Results."}}],
            "person": [{"full_name": "Ada Lovelace"}]}}
        self.store.update(job, result=cards)
        rows = self.db.execute("SELECT payload->>'name', payload->>'full_name', record_type, outcome, "
                               "saved_record_id::text, match_strength, outcome_note FROM directory.run_item "
                               "WHERE run_id = %s ORDER BY card_key", (str(uuid.UUID(job)),)).fetchall()
        self.assertEqual(rows, [
            ("Maybe Lab", None, "organization", "Waiting in Review", None, None, "a person decides in Review Results."),
            ("Soil Lab", None, "organization", "Saved", rid, "Strong", None),
            ("Water Lab", None, "organization", "Not saved", None, None, "parked"),
            (None, "Ada Lovelace", "person", "Not saved", None, None, None)])
        self.store.edit_result(job, lambda r, w: ({"entities": {"actor": r["entities"]["actor"][:1]}}, w))
        self.assertEqual(self.one("SELECT count(*) FROM directory.run_item WHERE run_id = %s",
                                  str(uuid.UUID(job)))[0], 1)

    def test_a_people_search_is_a_run_of_its_map_and_never_starts_twice(self):
        job = self.store.create("Soil map")
        child, new = self.store.create_people_task(job, "actor-1", "req-1", "People at Soil Lab", {"tasks": []})
        self.assertTrue(new)
        self.assertEqual(self.store.create_people_task(job, "actor-1", "req-1", "x", {}), (child, False))
        with self.assertRaises(MapStopped):
            self.store.create_people_task(job, "actor-1", "req-2", "x", {})
        self.assertEqual([t["id"] for t in self.store.people_tasks(job, "actor-1")], [child])
        self.assertEqual(self.store.get(child)["description"], "People at Soil Lab")
        self.assertEqual([m["id"] for m in self.store.recent()], [job])     # people searches are not maps

    def test_evidence_is_kept_after_stop_but_never_from_an_older_worker(self):
        job = self.store.create()
        self.store.claim(job, "running", "Research", ("draft",))
        old = RunContext(self.store, job)
        old.checkpoint({"entities": {"actor": [{"name": "A"}]}})
        self.store.stop(job)
        old.checkpoint({"entities": {"actor": [{"name": "A"}, {"name": "B"}]}})   # after Stop: kept
        self.assertEqual(len(self.store.get(job)["result"]["entities"]["actor"]), 2)
        self.store.reopen(job)
        self.store.claim(job, "running", "Research", ("done",))                  # a newer worker
        old.checkpoint({"entities": {"actor": []}})                               # ignored
        self.assertEqual(len(self.store.get(job)["result"]["entities"]["actor"]), 2)


if __name__ == "__main__":
    unittest.main()
