"""Linked records on the Directory's pages (14 Dec 2026): an organization's people and its
events by role, a person's organizations and events, an event's organizers, sponsors,
participants and speakers. Each comes with its id so its name opens its own page; a typed
name is linked only to an exact match, and one that matches no record stays text.

Runs on the throwaway local database (WRITER_TEST_DATABASE_URL); reads only, after
writing its own records directly."""
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg

from src import browse

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class LinkedRecordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.tag = uuid.uuid4().hex[:10]
        read = lambda: psycopg.connect(URL, options="-c search_path=directory,extensions,public")
        p = patch.object(browse, "_readonly", side_effect=read)
        p.start()
        self.addCleanup(p.stop)

    def record(self, kind, name, **cols):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, %s, %s, 'Imported', 'Verified')", (rid, kind, name))
        cols = {("full_name" if kind == "person" else "name"): name, **cols}
        self.db.execute(f"INSERT INTO directory.{kind} (record_id, {', '.join(cols)}) "
                        f"VALUES (%s, {', '.join(['%s'] * len(cols))})", (rid, *cols.values()))
        return rid

    def link(self, a, kind, b, role=None):
        self.db.execute("INSERT INTO directory.relationship (from_record_id, type, to_record_id, role) "
                        "VALUES (%s, %s, %s, %s)", (a, kind, b, role))

    def build(self):
        t = self.tag
        org = self.record("organization", f"Delta Lab {t}")
        other = self.record("organization", f"River Fund {t}")
        linked = self.record("person", f"Ana Ruiz {t}")
        typed = self.record("person", f"Ben Okoro {t}", title="Engineer", organization=f"delta lab {t}")
        summit = self.record("event", f"Water Summit {t}", start_date="2027-05-04",
                             organizers=[f"Delta Lab {t}"], sponsors=[f"River Fund {t}", f"Nobody Inc {t}"])
        expo = self.record("event", f"Water Expo {t}", start_date="2026-02-01")
        self.link(linked, "affiliated with", org, "Director")
        self.link(org, "sponsors", expo)
        self.link(org, "participates in", expo)
        self.link(linked, "speaks at", summit)
        return dict(org=org, other=other, linked=linked, typed=typed, summit=summit, expo=expo)

    def test_an_organization_shows_its_people_and_its_events_by_role(self):
        r, t = self.build(), self.tag
        profile = browse.load_actor_profile(r["org"])
        self.assertEqual(profile["people"], [
            {"id": r["linked"], "name": f"Ana Ruiz {t}", "title": "Director"},    # linked, with its role
            {"id": r["typed"], "name": f"Ben Okoro {t}", "title": "Engineer"}])  # names it, case aside
        by_role = profile["events_by_role"]
        self.assertEqual([e["id"] for e in by_role["organizes"]], [r["summit"]])   # named as organizer
        self.assertEqual([e["id"] for e in by_role["sponsors"]], [r["expo"]])
        self.assertEqual([e["id"] for e in by_role["participates"]], [r["expo"]])
        self.assertEqual(by_role["organizes"][0]["date"], "2027-05-04")
        # the other organization sponsors the summit by name only
        self.assertEqual([e["id"] for e in browse.load_actor_profile(r["other"])["events_by_role"]["sponsors"]],
                         [r["summit"]])

    def test_an_event_links_its_organizers_sponsors_and_speakers(self):
        r, t = self.build(), self.tag
        summit = next(e for e in browse.load_events() if e["id"] == r["summit"])
        self.assertEqual(summit["organizer_links"], [{"id": r["org"], "name": f"Delta Lab {t}"}])
        self.assertEqual(summit["sponsor_links"], [{"id": r["other"], "name": f"River Fund {t}"},
                                                   {"id": None, "name": f"Nobody Inc {t}"}])   # no record: text
        self.assertEqual([(p["id"], p["role"]) for p in summit["people_links"]], [(r["linked"], "Speaker")])
        expo = next(e for e in browse.load_events() if e["id"] == r["expo"])
        self.assertEqual([o["id"] for o in expo["participant_links"]], [r["org"]])

    def test_a_person_links_their_organization_and_events(self):
        r, t = self.build(), self.tag
        people = {p["id"]: p for p in browse.load_people()}
        self.assertEqual([(o["id"], o["name"]) for o in people[r["linked"]]["organization_links"]],
                         [(r["org"], f"Delta Lab {t}")])
        self.assertEqual([(e["id"], e["role"]) for e in people[r["linked"]]["event_links"]],
                         [(r["summit"], "Speaker")])
        # a typed organization is linked to the record with exactly that name
        self.assertEqual([o["id"] for o in people[r["typed"]]["organization_links"]], [r["org"]])

    def test_a_parent_not_in_the_directory_is_shown_as_text(self):
        t = self.tag
        unit = self.record("organization", f"Farm Center {t}", parent_organization=f"Desert University {t}",
                           operated_by=f"Desert University {t}")
        rels = browse.load_actor_profile(unit)["relationships"]
        self.assertEqual(sorted((x["type"], x["name"], x["id"]) for x in rels),
                         [("operated_by", f"Desert University {t}", None),
                          ("unit_of", f"Desert University {t}", None)])

    def test_a_linked_parent_is_not_repeated_as_text(self):
        t = self.tag
        parent = self.record("organization", f"Desert University {t}")
        unit = self.record("organization", f"Farm Center {t}", parent_organization=f"Desert Univ. {t}")
        self.link(unit, "unit of", parent)
        rels = browse.load_actor_profile(unit)["relationships"]
        self.assertEqual([(x["type"], x["id"]) for x in rels], [("unit_of", parent)])

    def test_a_removed_record_is_not_linked(self):
        r = self.build()
        self.db.execute("UPDATE directory.record SET status = 'Rejected' WHERE record_id = %s", (r["linked"],))
        self.assertNotIn(r["linked"], [p["id"] for p in browse.load_actor_profile(r["org"])["people"]])


if __name__ == "__main__":
    unittest.main()
