"""Explore and Map's Save on the new database (8 Dec 2026): map cards -> writer.

Runs on the throwaway local database (WRITER_TEST_DATABASE_URL, migrations 000-008),
never the new Supabase project or the live one."""
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg

from src import map_writes as mw

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class MapSaveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("These tests run on a local throwaway database only.")
        cls.db = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.tag = uuid.uuid4().hex                       # keeps each test's names apart, never "similar"
        self.user = str(uuid.uuid4())
        self.db.execute("INSERT INTO auth.users (id) VALUES (%s)", (self.user,))
        self.db.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                        "VALUES (%s, %s, 'Map Tester', 'editor', 'Active')", (self.user, f"{self.user}@test.invalid"))
        connect = lambda: psycopg.connect(URL, options="-c search_path=directory,extensions,public")
        for p in (patch.object(mw, "get_connection", side_effect=connect),
                  patch("src.directory_writes.current_user_id", return_value=self.user)):
            p.start()
            self.addCleanup(p.stop)

    def org(self, name, website=None, state="CA", **cols):
        rid = str(uuid.uuid4())
        self.db.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                        "VALUES (%s, 'organization', %s, 'Imported', 'Verified')", (rid, name))
        cols = {"name": name, "website": website, "state": state, **cols}
        self.db.execute(f"INSERT INTO directory.organization (record_id, {', '.join(cols)}) "
                        f"VALUES (%s, {', '.join(['%s'] * len(cols))})", (rid, *cols.values()))
        return rid

    def get(self, sql, *params):
        return self.db.execute(sql, params).fetchone()

    def card(self, **extra):
        return {"name": f"Prairie Soil Lab {self.tag}", "website": f"https://soil{self.tag}.org/lab",
                "actor_type": "Research Center / Institute / Laboratory", "category_type": "Not a real type",
                "country": "United States", "state": "California", "location_city": "Davis",
                "description": "Soil research.", "match_strength": "strong", "multi_location": "False",
                "um6p_ocp_status": "not_found",
                "sources": "[{'url': 'https://soil.example.org/about', 'supports': 'description'}]", **extra}

    def test_a_new_organization_is_added_verified_with_its_sources_and_its_parent_link(self):
        parent = self.org(f"Davis University {self.tag}", f"https://davis{self.tag}.edu")
        card = self.card(actor_relationships=f"[{{'organization_name': 'Davis University {self.tag}', 'relationship': 'unit of'}}]")
        self.assertEqual(mw.check([("actor", card, "Agriculture")])[0]["outcome"], "directory")
        self.assertIsNone(self.get("SELECT 1 FROM directory.organization WHERE name=%s", card["name"]))   # check wrote nothing
        out = mw.save([("actor", card, "Agriculture")], map_id="m1", map_name="Soil map")[0]
        self.assertEqual(out["outcome"], "directory")
        rid = out["record_id"]
        row = self.get("SELECT r.status, r.origin, r.source_ref, r.owner_user_id::text, o.category, o.category_type, "
                       "o.state, o.region, o.primary_sector, o.match_strength, o.parent_organization, o.um6p_ocp_status, "
                       "o.website_domain FROM directory.record r JOIN directory.organization o USING (record_id) "
                       "WHERE record_id=%s", rid)
        self.assertEqual(row, ("Verified", "Explore and Map", "map:m1", self.user,
                               "Research Center / Institute / Laboratory", None, "CA", "West Coast / Pacific",
                               "Agriculture", "Strong", f"Davis University {self.tag}", "Not found so far",
                               f"soil{self.tag}.org"))
        self.assertEqual(self.get("SELECT action, notes FROM directory.decision WHERE record_id=%s", rid),
                         ("Verify", "Explore and Map: Soil map"))
        self.assertEqual(self.get("SELECT type, to_record_id::text FROM directory.relationship WHERE from_record_id=%s", rid),
                         ("unit of", parent))
        self.assertEqual(self.get("SELECT s.url, rs.supports FROM directory.record_source rs JOIN directory.source s "
                                  "USING (source_id) WHERE rs.record_id=%s", rid),
                         ("https://soil.example.org/about", "description"))

    def test_a_parent_not_in_the_directory_stays_text_and_no_record_is_made_for_it(self):
        card = self.card(actor_relationships="[{'organization_name': 'Nowhere University', 'relationship': 'unit of'}]")
        out = mw.save([("actor", card, "Water")], map_id="m2", map_name="x")[0]
        self.assertIn("kept as text: Nowhere University", out["reason"])
        self.assertIsNone(self.get("SELECT 1 FROM directory.organization WHERE name='Nowhere University'"))
        self.assertEqual(self.get("SELECT count(*) FROM directory.relationship WHERE from_record_id=%s", out["record_id"])[0], 0)

    def test_an_organization_already_there_is_filled_and_gets_the_new_sector_never_overwritten(self):
        rid = self.org(f"Prairie Soil Lab {self.tag}", f"https://soil{self.tag}.org",
                       primary_sector="Agriculture", description="Kept as it is.")
        out = mw.save([("actor", self.card(), "Water")], map_id="m3", map_name="Water map")[0]
        self.assertEqual(out["record_id"], rid)
        self.assertIn("sector added: Water", out["reason"])
        self.assertEqual(self.get("SELECT description, primary_sector, other_sectors, city FROM directory.organization "
                                  "WHERE record_id=%s", rid), ("Kept as it is.", "Agriculture", ["Water"], "Davis"))
        self.assertEqual(self.get("SELECT count(*) FROM directory.organization WHERE name=%s",
                                  f"Prairie Soil Lab {self.tag}")[0], 1)
        again = mw.save([("actor", self.card(), "Water")], map_id="m4", map_name="Water map")[0]
        self.assertIn("nothing new to add", again["reason"])

    # ---- the card's sector (11 Dec 2026): a new sector the person confirmed
    def sector_row(self, name):
        return self.get("SELECT status, created_from, is_thematic, description FROM directory.sector "
                        "WHERE name=%s", name)

    def test_a_new_sector_confirmed_on_the_card_joins_the_list_approved_with_the_record(self):
        name = f"Space Industry {self.tag[:8]}"
        out = mw.save([("actor", self.card(), name, "Launch, satellites and space services.")],
                      map_id="m10", map_name="Space map")[0]
        self.assertEqual(out["outcome"], "directory")
        self.assertEqual((out["saved_as"], out["sector"]), ("new", name))   # the card says where it went
        self.assertIn(f"New sector added to the list: {name}", out["reason"])
        self.assertEqual(self.sector_row(name),
                         ("Approved", "Added through Compass", True, "Launch, satellites and space services."))
        self.assertEqual(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s",
                                  out["record_id"])[0], name)
        self.assertIn(f"Space map. New sector added to the list: {name}.",      # one sentence each (14 Dec)
                      self.get("SELECT notes FROM directory.decision WHERE record_id=%s", out["record_id"])[0])

    def test_a_near_duplicate_of_a_listed_sector_uses_the_listed_one(self):
        before = self.get("SELECT count(*) FROM directory.sector")[0]
        out = mw.save([("actor", self.card(), "finance and investments", "Banks and funds.")],
                      map_id="m11", map_name="x")[0]
        self.assertEqual(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s",
                                  out["record_id"])[0], "Finance & Investment")
        self.assertEqual(self.get("SELECT count(*) FROM directory.sector")[0], before)
        self.assertNotIn("New sector", out["reason"])
        # the card says why the typed name was not added (14 Dec 2026)
        self.assertEqual(out["reason"], "finance and investments is close to Finance & Investment on the "
                                        "sector list, so Finance & Investment was used.")

    def test_a_new_sector_needs_its_definition_and_an_unconfirmed_name_is_never_added(self):
        name = f"Robotics {self.tag[:8]}"
        refused = mw.save([("actor", self.card(), name, "")], map_id="m12", map_name="x")[0]
        self.assertEqual(refused["outcome"], "not_saved")
        self.assertIn("definition", refused["reason"])
        dropped = mw.save([("actor", self.card(), name)], map_id="m13", map_name="x")[0]
        self.assertEqual(dropped["outcome"], "directory")
        self.assertIsNone(self.sector_row(name))
        self.assertIsNone(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s",
                                   dropped["record_id"])[0])

    def test_a_suggested_sector_confirmed_on_a_card_is_approved(self):
        name = f"Ocean Economy {self.tag[:8]}"
        self.db.execute("INSERT INTO directory.sector (code, name, status, is_thematic) "
                        "VALUES (%s, %s, 'Suggested', true)", ("OCEAN" + self.tag[:6].upper(), name))
        out = mw.save([("actor", self.card(), name.upper(), "The ocean economy.")], map_id="m14", map_name="x")[0]
        self.assertEqual(self.sector_row(name)[0], "Approved")
        self.assertEqual(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s",
                                  out["record_id"])[0], name)

    def test_an_organization_already_there_gets_the_new_sector_in_other_sectors(self):
        rid = self.org(f"Prairie Soil Lab {self.tag}", f"https://soil{self.tag}.org", primary_sector="Agriculture")
        name = f"Space Industry {self.tag[:8]}"
        out = mw.save([("actor", self.card(), name, "Launch and satellites.")], map_id="m15", map_name="x")[0]
        self.assertEqual(out["record_id"], rid)
        self.assertEqual((out["saved_as"], out["sector"]), ("existing", name))
        self.assertIn(f"new sector added to the list: {name}", out["reason"])
        self.assertEqual(self.get("SELECT primary_sector, other_sectors FROM directory.organization "
                                  "WHERE record_id=%s", rid), ("Agriculture", [name]))

    def test_a_saved_records_sector_is_changed_to_a_listed_or_a_new_one(self):
        from writer import Who
        from writer.save import set_sector
        rid = mw.save([("actor", self.card(), "Water")], map_id="m16", map_name="x")[0]["record_id"]
        conn = psycopg.connect(URL)
        self.addCleanup(conn.close)
        who = Who.person(self.user)
        listed = set_sector(conn, who, rid, "agriculture")
        self.assertEqual((listed["sector"], listed["sector_new"], listed["changed"]), ("Agriculture", None, ["primary_sector"]))
        name = f"Space Robotics {self.tag[:8]}"
        with self.assertRaises(Exception) as refused:
            set_sector(conn, who, rid, name)                       # a new name needs its definition
        self.assertIn("definition", str(refused.exception))
        added = set_sector(conn, who, rid, name, "Robots built for work in space.")
        self.assertEqual((added["sector"], added["sector_new"]), (name, name))
        self.assertEqual(self.sector_row(name)[:2], ("Approved", "Added through Compass"))
        self.assertEqual(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s", rid)[0], name)
        self.assertEqual(set_sector(conn, who, rid, name)["changed"], [])       # nothing to change
        cleared = set_sector(conn, who, rid, None)
        self.assertIsNone(cleared["sector"])
        self.assertIsNone(self.get("SELECT primary_sector FROM directory.organization WHERE record_id=%s", rid)[0])

    # ---- Edit sector leaves no unused sector behind (14 Dec 2026)
    def edit_setup(self, name):
        from writer import Who
        from writer.save import set_sector
        rid = mw.save([("actor", self.card(), name, "Added on the card.")], map_id="m17", map_name="x")[0]["record_id"]
        conn = psycopg.connect(URL)
        self.addCleanup(conn.close)
        return rid, (lambda *a: set_sector(conn, Who.person(self.user), rid, *a))

    def test_edit_takes_a_sector_this_record_added_off_the_list_when_nothing_uses_it(self):
        name = f"Mistake Sector {self.tag[:8]}"
        rid, edit = self.edit_setup(name)
        out = edit("Water")
        self.assertEqual(out["sector_removed"], name)
        self.assertIsNone(self.sector_row(name))
        self.assertIn(f"Sector removed from the list, no longer used: {name}.",
                      self.get("SELECT notes FROM directory.decision WHERE record_id=%s AND action='Edit'", rid)[0])

    def test_edit_keeps_a_sector_another_record_uses(self):
        name = f"Shared Sector {self.tag[:8]}"
        rid, edit = self.edit_setup(name)
        self.org(f"Other Org {self.tag}", None, other_sectors=[name])
        self.assertIsNone(edit("Water")["sector_removed"])
        self.assertIsNotNone(self.sector_row(name))

    def test_edit_keeps_a_listed_sector_and_one_another_record_added(self):
        from writer import Who
        from writer.save import set_sector
        rid = mw.save([("actor", self.card(), "Mining")], map_id="m18", map_name="x")[0]["record_id"]
        conn = psycopg.connect(URL)
        self.addCleanup(conn.close)
        self.assertIsNone(set_sector(conn, Who.person(self.user), rid, "Water")["sector_removed"])
        self.assertIsNotNone(self.sector_row("Mining"))
        name = f"Theirs Sector {self.tag[:8]}"
        other = mw.save([("actor", self.card(name=f"Other Lab {self.tag}", website=f"https://o{self.tag}.org"),
                          name, "Added by another card.")], map_id="m19", map_name="x")[0]["record_id"]
        set_sector(conn, Who.person(self.user), rid, name)
        self.db.execute("UPDATE directory.organization SET primary_sector='Water' WHERE record_id=%s", (other,))
        self.assertIsNone(set_sector(conn, Who.person(self.user), rid, "Water")["sector_removed"])
        self.assertIsNotNone(self.sector_row(name))              # this record did not add it

    def test_edit_says_when_a_typed_name_used_a_listed_sector(self):
        _, edit = self.edit_setup(f"Typed Sector {self.tag[:8]}")
        out = edit("WATERS", "Rivers and lakes.")
        self.assertEqual((out["sector"], out["sector_new"], out["sector_typed"]), ("Water", None, "WATERS"))

    def test_a_possible_duplicate_is_held_for_review_once(self):
        # The one duplicate rule (8 Dec 2026): a similar name is a possible duplicate.
        other = self.org(f"Prairie Soil Laboratory {self.tag}", None)
        card = self.card(name=f"Prairie Soil Lab {self.tag}", website="")
        out = mw.save([("actor", card, "Water")], map_id="m5", map_name="x")[0]
        self.assertEqual(out["outcome"], "not_saved")
        self.assertIn("Review Results", out["reason"])
        item = self.get("SELECT kind, other_record_id::text, payload->>'name', payload->'columns'->>'city' "
                        "FROM directory.review_item WHERE other_record_id=%s", other)
        self.assertEqual(item, ("Possible duplicate", other, card["name"], "Davis"))
        again = mw.save([("actor", card, "Water")], map_id="m5", map_name="x")[0]
        self.assertIn("already waiting", again["reason"])
        self.assertEqual(self.get("SELECT count(*) FROM directory.review_item WHERE other_record_id=%s", other)[0], 1)

    def test_an_event_gets_its_fields_and_its_organizer_link(self):
        org = self.org(f"Soil Coalition {self.tag}", None)
        event = {"name": f"Soil Summit {self.tag}", "event_type": "Conference", "next_date": "2027-03-04",
                 "end_date": "2027-03", "event_format": "In-person", "recurring_pattern": "Annual",
                 "location": "Mankato, MN - Civic Center", "organizer": f"Soil Coalition {self.tag}",
                 "date_status": "upcoming", "thematic_focus": "soil health"}
        out = mw.save([("event", event, "Agriculture")], map_id="m6", map_name="x")[0]
        rid = out["record_id"]
        self.assertEqual(self.get("SELECT event_type, start_date::text, end_date, event_format, frequency, city, state, "
                                  "venue, event_status, sectors, organizers FROM directory.event WHERE record_id=%s", rid),
                         ("Conference", "2027-03-04", None, "In person", "Annual", "Mankato", "MN", "Civic Center",
                          "Scheduled", ["Agriculture"], [f"Soil Coalition {self.tag}"]))
        self.assertEqual(self.get("SELECT from_record_id::text, type FROM directory.relationship WHERE to_record_id=%s", rid),
                         (org, "organizes"))

    def test_a_person_is_linked_to_their_organization(self):
        org = self.org(f"Merced College {self.tag}", None)
        person = {"full_name": f"Wan Du {self.tag}", "title": "Professor", "organization_name": f"Merced College {self.tag}",
                  "expertise": "irrigation; sensing"}
        rid = mw.save([("person", person, "Water")], map_id="m7", map_name="x")[0]["record_id"]
        self.assertEqual(self.get("SELECT p.full_name, r.name, p.topics, p.sectors FROM directory.person p "
                                  "JOIN directory.record r USING (record_id) WHERE record_id=%s", rid),
                         (f"Wan Du {self.tag}", f"Wan Du {self.tag}", ["irrigation", "sensing"], ["Water"]))
        self.assertEqual(self.get("SELECT type, to_record_id::text, role FROM directory.relationship WHERE from_record_id=%s", rid),
                         ("affiliated with", org, "Professor"))

    # -- from the paid test of 14 Dec 2026 ---------------------------------------------
    def person(self, organization):
        person = {"full_name": f"Kai Lee {uuid.uuid4().hex}", "title": "Specialist", "organization_name": organization}
        out = mw.save([("person", person, "Water")], map_id="m14", map_name="x")[0]
        link = self.get("SELECT to_record_id::text FROM directory.relationship WHERE from_record_id=%s", out["record_id"])
        return (link or [None])[0], out["reason"]

    def test_a_person_links_to_the_one_organization_whose_name_fits_inside_theirs(self):
        t = self.tag
        self.org(f"University of Arizona {t}", None)
        center = self.org(f"University of Arizona {t} Maricopa Agricultural Center", None)
        link, reason = self.person(f"University of Arizona {t} Cooperative Extension, Maricopa Agricultural Center")
        self.assertEqual(link, center)                      # the most specific one, not the university
        self.assertNotIn("kept as text", reason)

    def test_a_shorter_organization_name_links_when_it_fits_one_record(self):
        center = self.org(f"Yuma Desert Farming Center {self.tag}", None)
        self.assertEqual(self.person(f"Desert Farming Center {self.tag}")[0], center)

    def test_a_person_keeps_where_they_work_their_bio_work_and_year(self):
        person = {"full_name": f"Rosa Diaz {self.tag}", "title": "Agent", "organization_name": f"Pinal Extension {self.tag}",
                  "organization_location": "Casa Grande, Arizona", "bio": "Extension agent for irrigation.",
                  "work_evidence": "Drip irrigation trials (2025); Water budget tool (2024)",
                  "affiliation_evidence_year": "2026"}
        rid = mw.save([("person", person, "Water")], map_id="m16", map_name="x")[0]["record_id"]
        self.assertEqual(self.get("SELECT city, state, country, bio, relevant_work, last_confirmed_year "
                                  "FROM directory.person WHERE record_id=%s", rid),
                         ("Casa Grande", "AZ", "United States", "Extension agent for irrigation.",
                          ["Drip irrigation trials (2025)", "Water budget tool (2024)"], 2026))

    def test_two_records_that_fit_equally_leave_the_name_as_text(self):
        t = self.tag
        self.org(f"North Water Lab {t}", None)
        self.org(f"South Water Lab {t}", None)
        link, reason = self.person(f"North South Water Lab {t}")
        self.assertIsNone(link)
        self.assertIn(f"kept as text: North South Water Lab {t}", reason)

    def test_one_shared_word_is_not_a_link(self):
        self.org(f"Water{self.tag}", None)                                    # a one-word name
        self.assertIsNone(self.person(f"Water{self.tag} Lab of Tucson")[0])

    def test_an_event_type_inside_a_longer_type_is_kept_and_an_unknown_one_is_said(self):
        def saved(kind):
            event = {"name": f"Farm Day {uuid.uuid4().hex}", "event_type": kind, "next_date": "2027-03-04"}
            out = mw.save([("event", event, "Water")], map_id="m15", map_name="x")[0]
            return self.get("SELECT event_type FROM directory.event WHERE record_id=%s", out["record_id"])[0], out["reason"]
        self.assertEqual(saved("field workshop"), ("Workshop", ""))
        self.assertEqual(saved("Regional conferences")[0], "Conference")
        kept, reason = saved("demo day")
        self.assertIsNone(kept)
        self.assertIn('Event type "demo day" is not on the list, so it was left empty.', reason)
        self.assertIsNone(saved("Workshop and Expo")[0])     # two listed types: neither is guessed

    def test_a_match_waiting_for_deletion_is_not_saved_and_one_card_never_stops_the_others(self):
        rid = self.org(f"Prairie Soil Lab {self.tag}", f"https://soil{self.tag}.org")
        self.db.execute("UPDATE directory.record SET deleted_at = now(), deleted_by = %s, "
                        "purge_after = now() + interval '30 days' WHERE record_id = %s", (self.user, rid))
        nameless = {"name": "   "}
        out = mw.save([("actor", self.card(), "Water"), ("actor", nameless, "Water"),
                       ("person", {"full_name": f"Ada {self.tag}"}, "Water")], map_id="m8", map_name="x")
        self.assertEqual([o["outcome"] for o in out], ["not_saved", "not_saved", "directory"])
        self.assertIn("Pending Deletion", out[0]["reason"])
        self.assertIn("no name", out[1]["reason"])

    # -- the matching rules of 8 Dec 2026 ---------------------------------------------
    def plain(self, name, website="", state="California", parent=None):
        card = {"name": name, "website": website, "state": state, "country": "United States",
                "actor_type": "Research Center / Institute / Laboratory"}
        if parent:
            card["actor_relationships"] = f"[{{'organization_name': '{parent}', 'relationship': 'unit of'}}]"
        return card

    def saved(self, card):
        return mw.save([("actor", card, "Water")], map_id="rules", map_name="rules")[0]

    def test_rule_1_same_name_same_state_is_the_same_record(self):
        rid = self.org(f"Delta Water Center {self.tag}", None, state="CA")
        self.assertEqual(self.saved(self.plain(f"Delta Water Center {self.tag}"))["record_id"], rid)

    def test_rule_1_holds_when_more_than_200_names_share_the_first_word(self):
        # 9 Dec 2026: the candidates were the first 200 in no order; the same name now comes first.
        word = f"Zq{self.tag}"
        for n in range(205):
            self.org(f"{word} Institute of Something Rather Long Number {n:03d}", None, state="CA")
        rid = self.org(f"{word} Lab", None, state="CA")
        self.assertEqual(self.saved(self.plain(f"{word} Lab"))["record_id"], rid)

    def test_rule_2_same_name_other_state_waits_for_a_person(self):
        other = self.org(f"Delta Water Center {self.tag}", None, state="TX")
        out = self.saved(self.plain(f"Delta Water Center {self.tag}"))
        self.assertEqual(out["outcome"], "not_saved")
        self.assertIn("different states (CA, TX)", out["reason"])
        self.assertEqual(self.get("SELECT other_record_id::text FROM directory.review_item WHERE other_record_id=%s",
                                  other)[0], other)

    def test_a_card_held_for_review_shows_the_decision_taken_there_on_the_map(self):
        # 9 Dec 2026: the Review card is linked to the map's card (run_item).
        from src.map_agent.pg_run_store import PgRunStore
        from src.map_agent.review import mark_saved
        from src.review import directory_review as dr
        maps = PgRunStore(URL, namespace=f"test:{uuid.uuid4()}")
        job = maps.create("Delta map")
        name = f"Delta Water Center {self.tag}"
        other = self.org(name, None, state="TX")
        card = self.plain(name)
        maps.update(job, result={"entities": {"actor": [dict(card)]}})
        out = mw.save([("actor", card, "Water")], map_id=job, map_name="Delta map")[0]
        held = {"outcome": out["outcome"], "reason": out["reason"]}
        maps.edit_result(job, lambda r, w: mark_saved(r, w, name, "", "actor", held))  # as the route does
        run_item = self.get("SELECT run_item_id::text, outcome FROM directory.run_item WHERE run_id=%s",
                            str(uuid.UUID(job)))
        self.assertEqual(run_item[1], "Waiting in Review")
        item = self.get("SELECT review_item_id::text, run_item_id::text FROM directory.review_item "
                        "WHERE other_record_id=%s", other)
        self.assertEqual(item[1], run_item[0])

        connect = lambda: psycopg.connect(URL, options="-c search_path=directory,extensions,public")
        with patch.object(dr, "get_connection", side_effect=connect), \
                patch("src.directory_writes.get_connection", side_effect=connect), \
                patch.object(dr, "current_user_id", return_value=self.user):
            store = dr.DirectoryReviewStore()
            self.assertTrue(store.get(item[0])["run_group_key"].endswith(str(uuid.UUID(job))))
            dr.decide(store, item[0], decision_kind="new", confirmed=True)
        outcome, rid = self.get("SELECT outcome, saved_record_id::text FROM directory.run_item "
                                "WHERE run_item_id=%s", run_item[0])
        self.assertEqual(outcome, "Saved")
        shown = maps.get(job)["result"]["entities"]["actor"][0]["_db_save"]
        self.assertEqual((shown["outcome"], shown["record_id"]), ("directory", rid))
        self.assertIn("Decided in Review Results", shown["reason"])
        # Anything the map writes later never undoes the decision.
        maps.edit_result(job, lambda r, w: (r, w))
        self.assertEqual(self.get("SELECT outcome FROM directory.run_item WHERE run_item_id=%s", run_item[0])[0],
                         "Saved")

    def test_a_card_decided_same_as_in_review_shows_the_existing_record_on_the_map(self):
        # 11 Dec 2026: "Same as" gives the row Updated existing; the map reads it as saved.
        from src.map_agent.pg_run_store import PgRunStore
        from src.map_agent.review import mark_saved
        from src.review import directory_review as dr
        maps = PgRunStore(URL, namespace=f"test:{uuid.uuid4()}")
        job = maps.create("Echo map")
        name = f"Echo Soil Institute {self.tag}"
        other = self.org(name, None, state="TX")
        card = self.plain(name)
        maps.update(job, result={"entities": {"actor": [dict(card)]}})
        out = mw.save([("actor", card, "Water")], map_id=job, map_name="Echo map")[0]
        held = {"outcome": out["outcome"], "reason": out["reason"]}
        maps.edit_result(job, lambda r, w: mark_saved(r, w, name, "", "actor", held))
        item = self.get("SELECT review_item_id::text, run_item_id::text FROM directory.review_item "
                        "WHERE other_record_id=%s", other)

        connect = lambda: psycopg.connect(URL, options="-c search_path=directory,extensions,public")
        with patch.object(dr, "get_connection", side_effect=connect), \
                patch("src.directory_writes.get_connection", side_effect=connect), \
                patch.object(dr, "current_user_id", return_value=self.user):
            dr.decide(dr.DirectoryReviewStore(), item[0], decision_kind="same_existing",
                      target_id=other, confirmed=True)
        outcome, rid = self.get("SELECT outcome, saved_record_id::text FROM directory.run_item "
                                "WHERE run_item_id=%s", item[1])
        self.assertEqual((outcome, rid), ("Updated existing", other))
        shown = maps.get(job)["result"]["entities"]["actor"][0]["_db_save"]
        self.assertEqual((shown["outcome"], shown["record_id"]), ("directory", other))
        self.assertIn("Decided in Review Results", shown["reason"])
        maps.edit_result(job, lambda r, w: (r, w))
        self.assertEqual(self.get("SELECT outcome FROM directory.run_item WHERE run_item_id=%s", item[1])[0],
                         "Updated existing")

    def test_rule_3_the_same_address_is_the_same_record_whatever_the_name(self):
        rid = self.org(f"Coastal Lab {self.tag}", f"https://lab.coast{self.tag}.edu/")
        out = self.saved(self.plain(f"Coastal Laboratory Group {self.tag}", f"https://lab.coast{self.tag}.edu"))
        self.assertEqual(out["record_id"], rid)

    def test_rule_4_a_unit_on_its_parents_domain_is_its_own_record_linked_to_the_parent(self):
        parent = self.org(f"Gator University {self.tag}", f"https://gator{self.tag}.edu")
        out = self.saved(self.plain(f"Gator Soil Department {self.tag}", f"https://soils.gator{self.tag}.edu",
                                    parent=f"Gator University {self.tag}"))
        self.assertEqual(out["outcome"], "directory")
        self.assertNotEqual(out["record_id"], parent)
        self.assertEqual(self.get("SELECT type, to_record_id::text FROM directory.relationship WHERE from_record_id=%s",
                                  out["record_id"]), ("unit of", parent))
        self.assertNotIn("kept as text", out["reason"])

    def test_rule_5_same_main_domain_other_name_is_its_own_record(self):
        # The one duplicate rule (8 Dec 2026): units on their own subdomains of one
        # university are two organizations, not a possible duplicate.
        other = self.org(f"Gator Research Center {self.tag}", f"https://research.gator{self.tag}.edu")
        out = self.saved(self.plain(f"Gator Soil Department {self.tag}", f"https://soils.gator{self.tag}.edu"))
        self.assertEqual(out["outcome"], "directory")
        self.assertNotEqual(out["record_id"], other)
        self.assertEqual(self.get("SELECT count(*) FROM directory.review_item WHERE other_record_id=%s", other)[0], 0)

    def test_rule_6_a_blog_address_never_makes_two_organizations_one(self):
        self.org(f"Gator Extension {self.tag}", f"https://blogs.gator{self.tag}.edu/extension")
        for name, site in ((f"Soil Outreach Office {self.tag}", f"https://blogs.gator{self.tag}.edu/extension"),
                           (f"Turfgrass Program {self.tag}", f"https://gator{self.tag}.edu/news/soil")):
            out = self.saved(self.plain(name, site))
            self.assertEqual(out["outcome"], "directory")
            self.assertEqual(self.get("SELECT name FROM directory.record WHERE record_id=%s", out["record_id"])[0], name)

    def test_the_data_feed_reads_the_same_rules(self):
        """The Data Feed's matching uses the same Matcher: a unit on its parent's domain is new."""
        from src.datafeed.matching import Matcher
        parent = self.org(f"Gator University {self.tag}", f"https://gator{self.tag}.edu")
        with psycopg.connect(URL, options="-c search_path=directory,extensions,public") as conn:
            found = Matcher(conn).actor({"name": f"Gator Soil Department {self.tag}", "state_code": "CA",
                                         "website": f"https://soils.gator{self.tag}.edu",
                                         "parent_name": f"Gator University {self.tag}"})
        self.assertEqual((found["kind"], found["unit_of"]["entity_id"]), ("new", parent))

    def test_a_viewer_saves_nothing(self):
        self.db.execute("UPDATE directory.app_user SET role = 'viewer' WHERE user_id = %s", (self.user,))
        out = mw.save([("actor", self.card(), "Water")], map_id="m9", map_name="x")[0]
        self.assertEqual(out["outcome"], "not_saved")
        self.assertIsNone(self.get("SELECT 1 FROM directory.organization WHERE name=%s", self.card()["name"]))


if __name__ == "__main__":
    unittest.main()


class SectorKeyTests(unittest.TestCase):
    def test_near_duplicate_names_share_a_key(self):
        from writer.save import sector_key
        self.assertEqual(sector_key("Finance & Investment"), sector_key("finance and  investments"))
        self.assertEqual(sector_key("AI & Data"), sector_key("AI and Data"))
        self.assertNotEqual(sector_key("Chemistry"), sector_key("Specialty Chemicals"))
        self.assertEqual(sector_key("Business"), "business")          # "ss" is not a plural
