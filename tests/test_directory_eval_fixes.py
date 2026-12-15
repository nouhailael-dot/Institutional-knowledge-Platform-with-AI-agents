"""Fixes from the Directory eval of 15 Dec 2026 (docs/evals/runs/2026-12-15-directory.md):
countries outside the old short list, people's sectors and topics, a person's city, and
the record's own origin word for "Where This Record Comes From"."""
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg

from src import browse
from src.browse import normalize_country

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


class CountryTests(unittest.TestCase):
    def test_a_country_written_in_full_is_kept(self):
        for name in ("Morocco", "South Africa", "Côte d’Ivoire", "Bosnia and Herzegovina"):
            self.assertEqual(normalize_country(name), name)

    def test_the_us_and_the_old_list_are_unchanged(self):
        self.assertEqual(normalize_country("United States"), "USA")
        self.assertEqual(normalize_country("India; major operations in Pune"), "India")

    def test_free_text_and_non_countries_stay_unknown(self):
        for text in ("Various, 3 sites", "Unknown", "Global", "not found", "Morocco and Spain offices worldwide", ""):
            self.assertIsNone(normalize_country(text), text)


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class PeopleAndOriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        read = lambda: psycopg.connect(URL, options="-c search_path=directory,extensions,public")
        p = patch.object(browse, "_readonly", side_effect=read)
        p.start()
        self.addCleanup(p.stop)

    def record(self, kind, name, origin, **cols):
        rid = str(uuid.uuid4())
        with self.db.transaction():
            self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                            "VALUES (%s, %s, %s, %s, 'Verified')", (rid, kind, name, origin))
            cols = {("full_name" if kind == "person" else "name"): name, **cols}
            self.db.execute(f"INSERT INTO directory.{kind} (record_id, {', '.join(cols)}) "
                            f"VALUES (%s, {', '.join(['%s'] * len(cols))})", (rid, *cols.values()))
        return rid

    def test_a_persons_sectors_and_topics_reach_the_right_boxes(self):
        rid = self.record("person", f"Eval Person {uuid.uuid4().hex}", "Manual", sectors=["Water"],
                          topics=["irrigation"], city="Tucson", state="AZ")
        person = next(p for p in browse.load_people() if p["id"] == rid)
        self.assertEqual((person["topics"], person["research_areas"]), (["Water"], ["irrigation"]))
        self.assertEqual((person["city"], person["states"]), ("Tucson", ["Arizona"]))

    def test_an_events_place_writes_the_country_as_the_lists_do(self):
        us = self.record("event", f"Eval Event {uuid.uuid4().hex}", "Manual", city="Phoenix", state="AZ",
                         country="United States")
        abroad = self.record("event", f"Eval Event {uuid.uuid4().hex}", "Manual", city="Rabat", country="Morocco")
        places = {e["id"]: e["location"] for e in browse.load_events()}
        self.assertEqual((places[us], places[abroad]), ("Phoenix, AZ, USA", "Rabat, Morocco"))

    def test_the_page_gets_the_records_own_origin_word(self):
        rid = self.record("organization", f"Eval Org {uuid.uuid4().hex}", "Manual")
        row = next(a for a in browse.load_actors() if a["id"] == rid)
        self.assertEqual((row["origin"], row["origin_raw"]), ("Imported", "Manual"))


if __name__ == "__main__":
    unittest.main()
