"""Review Results' decisions in the writer (writer/review.py), on a real copy of the new
database's tables.

Needs a throwaway local PostgreSQL with migrations 000-012 applied (and stand-ins for
Supabase's ``auth.users`` and ``extensions``), named by WRITER_TEST_DATABASE_URL;
skipped without it. Never point it at the new Supabase project or the live one.
"""
import os
import unittest
import uuid

import psycopg
from psycopg.types.json import Jsonb

from writer import NotAllowed, NotFound, Who, WriterError
from writer import review as r
from writer import save as s

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


@unittest.skipUnless(URL, "WRITER_TEST_DATABASE_URL is not set")
class ReviewWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "supabase" in URL:
            raise RuntimeError("The writer tests run on a local throwaway database only.")
        cls.conn = psycopg.connect(URL, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    # -- fixtures (written directly: this is the test's own database) -----------------
    def account(self, role="editor"):
        uid = str(uuid.uuid4())
        self.conn.execute("INSERT INTO auth.users (id) VALUES (%s)", (uid,))
        self.conn.execute(
            "INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
            "VALUES (%s, %s, 'Reviewer', %s, 'Active')", (uid, f"{uid}@test.invalid", role))
        return Who.person(uid)

    def record(self, name, kind="organization", status="Verified", **cols):
        rid = str(uuid.uuid4())
        self.conn.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                          "VALUES (%s, %s, %s, 'Manual', %s)", (rid, kind, name, status))
        names = ["record_id", "name", *cols]
        self.conn.execute(f"INSERT INTO directory.{kind} ({', '.join(names)}) "
                          f"VALUES ({', '.join(['%s'] * len(names))})", [rid, name, *cols.values()])
        return rid

    def run_item(self, payload):
        req = self.one("INSERT INTO directory.request (kind, title) VALUES ('Data Feed import', "
                       "'Test import') RETURNING request_id")[0]
        run = self.one("INSERT INTO directory.run (request_id) VALUES (%s) RETURNING run_id", req)[0]
        item = self.one("INSERT INTO directory.run_item (run_id, record_type, payload, outcome) VALUES "
                        "(%s, 'organization', %s, 'Waiting in Review') RETURNING run_item_id",
                        run, Jsonb(payload))[0]
        return str(run), str(item)

    def card(self, kind="New record", name=None, other=None, run_item=None, run=None, **payload):
        name = name or f"Card {uuid.uuid4().hex[:8]}"
        body = {"name": name, "record_type": "organization", "origin": "Data Feed",
                "columns": {"name": name, "website": "https://example.org", "city": "Davis"},
                "sources": [{"url": "https://example.org/about", "supports": "name"}], **payload}
        return str(self.one(
            "INSERT INTO directory.review_item (kind, other_record_id, run_id, run_item_id, payload) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING review_item_id",
            kind, other, run, run_item, Jsonb(body))[0])

    def one(self, query, *params):
        return self.conn.execute(query, params).fetchone()

    def item(self, iid):
        return self.one("SELECT status, decided_at IS NOT NULL FROM directory.review_item "
                        "WHERE review_item_id = %s", iid)

    # -- cards that carry a record ------------------------------------------------------
    def test_add_new_saves_a_verified_record_and_closes_card_and_run_row(self):
        who = self.account()
        run, row = self.run_item({"name": "Lab A"})
        iid = self.card(name="Lab A", run=run, run_item=row)
        out = r.add_new(self.conn, who, iid)
        self.assertEqual(self.one("SELECT status, origin FROM directory.record WHERE record_id=%s",
                                  out["record_id"]), ("Verified", "Data Feed"))
        self.assertEqual(self.item(iid), ("Approved", True))
        self.assertEqual(self.one("SELECT outcome, saved_record_id::text FROM directory.run_item "
                                  "WHERE run_item_id=%s", row), ("Saved", out["record_id"]))
        self.assertEqual(self.one("SELECT action, review_item_id::text, by_user_id::text FROM "
                                  "directory.decision WHERE record_id=%s", out["record_id"]),
                         ("Verify", iid, who.user_id))
        self.assertEqual(self.one("SELECT count(*) FROM directory.record_source WHERE record_id=%s",
                                  out["record_id"])[0], 1)
        with self.assertRaises(WriterError):              # decided once only
            r.add_new(self.conn, who, iid)

    def test_a_card_state_written_in_full_is_saved_as_its_code(self):
        # Found testing on a copy of the new database (14 Dec 2026): an agent's card with the
        # state "Washington, D.C." (or "California") failed in Review without saying why.
        who = self.account()
        for written, code, region in (("California", "CA", "West Coast / Pacific"), ("az", "AZ", "Mountain West / Rocky Mountain"),
                                      ("Washington, D.C.", "DC", "Mid-Atlantic")):
            name = f"State Lab {uuid.uuid4().hex[:6]}"
            iid = self.card(name=name, columns={"name": name, "city": "Somewhere", "state": written})
            out = r.add_new(self.conn, who, iid)
            state, got_region = self.one("SELECT state, region FROM directory.organization WHERE record_id=%s",
                                         out["record_id"])
            self.assertEqual(state, code, written)
            if region:
                self.assertEqual(got_region, region)
        name = f"Island Lab {uuid.uuid4().hex[:6]}"
        iid = self.card(name=name, columns={"name": name, "state": "Puerto Rico"})
        with self.assertRaises(WriterError) as refused:
            r.add_new(self.conn, who, iid)
        self.assertIn("not one of the 50 US states", str(refused.exception))
        self.assertEqual(self.item(iid), ("Waiting", False))        # nothing half-saved

    def test_the_address_fills_what_it_says_of_itself(self):
        # 17 Dec 2026 (GHUS): a card read "Reno, Nevada" with its country "Not Provided".
        who = self.account()
        cases = ((("Reno", "Nevada", None), ("NV", "United States", "Mountain West / Rocky Mountain")),
                 (("Lake Orion", None, None), ("MI", "United States", "Midwest / Great Lakes")),
                 (("Reno", None, None), (None, None, None)),            # three Renos: never guessed
                 (("Lake Orion", None, "Canada"), (None, "Canada", None)),
                 (("Fresno", "California", "USA"), ("CA", "United States", "West Coast / Pacific")))
        for (city, state, country), want in cases:
            name = f"Place Lab {uuid.uuid4().hex[:6]}"
            columns = {"name": name, "city": city}
            columns.update({k: v for k, v in (("state", state), ("country", country)) if v})
            out = r.add_new(self.conn, who, self.card(name=name, columns=columns))
            got = self.one("SELECT state, country, region FROM directory.organization "
                           "WHERE record_id=%s", out["record_id"])
            self.assertEqual(tuple(got), want, (city, state, country))

    def test_same_as_fills_only_empty_fields_of_the_chosen_record(self):
        who = self.account()
        existing = self.record("Center X", website="https://center-x.org")
        run, row = self.run_item({"name": "Center X"})
        iid = self.card("Possible duplicate", name="Center X", other=existing, run=run, run_item=row,
                        columns={"name": "Center X", "website": "https://other.org", "city": "Fresno"})
        out = r.same_as(self.conn, who, iid)
        self.assertEqual(out["record_id"], existing)
        self.assertEqual(self.one("SELECT website, city FROM directory.organization WHERE record_id=%s",
                                  existing), ("https://center-x.org", "Fresno"))
        self.assertEqual(self.one("SELECT outcome FROM directory.run_item WHERE run_item_id=%s", row)[0],
                         "Updated existing")
        actions = [a for (a,) in self.conn.execute(
            "SELECT action FROM directory.decision WHERE review_item_id=%s ORDER BY decided_at", (iid,))]
        self.assertEqual(sorted(actions), ["Approve change", "Edit"])

    def test_a_possible_duplicate_can_still_be_added_as_its_own_record(self):
        who = self.account()
        existing = self.record("Twin Lab")
        iid = self.card("Possible duplicate", name="Twin Lab", other=existing)
        out = r.add_new(self.conn, who, iid)
        self.assertNotEqual(out["record_id"], existing)

    def test_edit_card_changes_what_is_saved_and_keeps_the_first_values(self):
        who = self.account()
        iid = self.card(name="Lab B")
        r.edit_card(self.conn, who, iid, {"name": "Lab B", "website": "https://lab-b.org", "city": ""})
        payload = self.one("SELECT payload FROM directory.review_item WHERE review_item_id=%s", iid)[0]
        self.assertEqual(payload["columns"], {"name": "Lab B", "website": "https://lab-b.org"})
        self.assertEqual(payload["original_columns"]["city"], "Davis")
        with self.assertRaises(WriterError):              # a field organizations do not have
            r.edit_card(self.conn, who, iid, {"name": "Lab B", "full_name": "x"})
        out = r.add_new(self.conn, who, iid)
        self.assertEqual(self.one("SELECT website, city FROM directory.organization WHERE record_id=%s",
                                  out["record_id"]), ("https://lab-b.org", None))

    def test_reject_and_park(self):
        who = self.account()
        run, row = self.run_item({"name": "Gone"})
        iid = self.card(name="Gone", run=run, run_item=row)
        self.assertEqual(r.park(self.conn, who, iid, reason="later")["status"], "Parked")
        self.assertTrue(r.park(self.conn, who, iid)["unchanged"])
        r.reject(self.conn, who, iid, reason="Not relevant")
        self.assertEqual(self.item(iid), ("Rejected", True))
        self.assertEqual(self.one("SELECT outcome, outcome_note FROM directory.run_item WHERE run_item_id=%s",
                                  row), ("Rejected", "Not relevant"))
        self.assertEqual([a for (a,) in self.conn.execute(
            "SELECT action FROM directory.decision WHERE review_item_id=%s ORDER BY decided_at", (iid,))],
            ["Park", "Reject"])

    def test_a_viewer_decides_nothing_and_unknown_cards_are_refused(self):
        iid = self.card()
        with self.assertRaises(NotAllowed):
            r.add_new(self.conn, self.account("viewer"), iid)
        self.assertEqual(self.item(iid), ("Waiting", False))
        with self.assertRaises(NotFound):
            r.reject(self.conn, self.account(), "not-an-id")
        with self.assertRaises(NotFound):
            r.reject(self.conn, self.account(), str(uuid.uuid4()))

    # -- New value ----------------------------------------------------------------------
    def value_card(self, rid, field, current, proposed):
        return str(self.one(
            "INSERT INTO directory.review_item (kind, record_id, field_name, current_value, proposed_value) "
            "VALUES ('New value', %s, %s, %s, %s) RETURNING review_item_id",
            rid, field, Jsonb(current), Jsonb(proposed))[0])

    def test_new_value_used_or_kept_and_never_over_a_field_changed_since(self):
        who = self.account()
        rid = self.record("Value Org", description="Old text")
        use = self.value_card(rid, "description", "Old text", "A fuller description.")
        r.decide_value(self.conn, who, use, use_new=True)
        self.assertEqual(self.one("SELECT description FROM directory.organization WHERE record_id=%s",
                                  rid)[0], "A fuller description.")
        keep = self.value_card(rid, "description", "A fuller description.", "Worse text")
        r.decide_value(self.conn, who, keep, use_new=False)
        self.assertEqual(self.item(keep)[0], "Rejected")
        stale = self.value_card(rid, "description", "Something else", "Newest")
        with self.assertRaises(WriterError):
            r.decide_value(self.conn, who, stale, use_new=True)
        self.assertEqual(self.one("SELECT description FROM directory.organization WHERE record_id=%s",
                                  rid)[0], "A fuller description.")
        log = self.one("SELECT changed_by_user_id::text FROM directory.change_log WHERE record_id=%s "
                       "AND field_name='description' ORDER BY change_id DESC LIMIT 1", rid)[0]
        self.assertEqual(log, who.user_id)

    def test_new_value_in_a_json_field(self):
        who = self.account()
        rid = self.record("Json Org")
        iid = self.value_card(rid, "current_activities", None, ["Pilot farm", "Water lab"])
        r.decide_value(self.conn, who, iid, use_new=True)
        self.assertEqual(self.one("SELECT current_activities FROM directory.organization WHERE record_id=%s",
                                  rid)[0], ["Pilot farm", "Water lab"])

    def test_a_suggested_sector_joins_the_list_only_when_a_person_approves_it(self):
        """16 Dec 2026 (GHUS): the agents may suggest a sector GHUS's list does not have;
        approving the card adds it (Approved, Added through Compass, with its definition)."""
        who = self.account()
        sector = f"Advanced Manufacturing {uuid.uuid4().hex[:6]}"
        rid = self.record("Sector Org", primary_sector="Water")
        iid = str(self.one(
            "INSERT INTO directory.review_item (kind, record_id, field_name, current_value, proposed_value, payload) "
            "VALUES ('New value', %s, 'other_sectors', NULL, %s, %s) RETURNING review_item_id",
            rid, Jsonb(["Energy", sector]),
            Jsonb({"new_sectors": [{"name": sector, "definition": "Making products with new technologies."}]}))[0])
        self.assertIsNone(self.one("SELECT 1 FROM directory.sector WHERE name=%s", sector))   # not before
        r.decide_value(self.conn, who, iid, use_new=True)
        self.assertEqual(self.one("SELECT status, created_from, description FROM directory.sector WHERE name=%s",
                                  sector), ("Approved", "Added through Compass", "Making products with new technologies."))
        self.assertEqual(self.one("SELECT other_sectors FROM directory.organization WHERE record_id=%s", rid)[0],
                         ["Energy", sector])
        # A rejected suggestion adds nothing.
        other = f"Space Industry {uuid.uuid4().hex[:6]}"
        no = str(self.one(
            "INSERT INTO directory.review_item (kind, record_id, field_name, current_value, proposed_value, payload) "
            "VALUES ('New value', %s, 'other_sectors', %s, %s, %s) RETURNING review_item_id",
            rid, Jsonb(["Energy", sector]), Jsonb([other]),
            Jsonb({"new_sectors": [{"name": other, "definition": "Satellites and launch."}]}))[0])
        r.decide_value(self.conn, who, no, use_new=False)
        self.assertIsNone(self.one("SELECT 1 FROM directory.sector WHERE name=%s", other))
        # A new record's card: approving it adds the suggested sector too.
        third = f"Robotics {uuid.uuid4().hex[:6]}"
        card = self.card(new_other_sectors=[{"name": third, "definition": "Designing and building robots."}])
        out = r.add_new(self.conn, who, card)
        self.assertEqual(self.one("SELECT other_sectors FROM directory.organization WHERE record_id=%s",
                                  out["record_id"])[0], [third])
        self.assertEqual(self.one("SELECT status FROM directory.sector WHERE name=%s", third)[0], "Approved")

    # -- Category doubt -----------------------------------------------------------------
    def test_categories_are_confirmed_all_or_nothing(self):
        who = self.account()
        a, b = self.record("Cat A", category="Company / Corporate Organization"), self.record("Cat B")
        ia, ib = (str(self.one("INSERT INTO directory.review_item (kind, record_id) VALUES "
                               "('Category doubt', %s) RETURNING review_item_id", x)[0]) for x in (a, b))
        with self.assertRaises(WriterError):              # B's type belongs to another category
            r.confirm_category(self.conn, who, [
                {"review_item_id": ia, "category": "university_academic", "category_type": "college_school"},
                {"review_item_id": ib, "category": "company", "category_type": "college_school"}])
        self.assertEqual(self.item(ia)[0], "Waiting")
        out = r.confirm_category(self.conn, who, [
            {"review_item_id": ia, "category": "university_academic", "category_type": "college_school"},
            {"review_item_id": ib, "category": "Startup / Emerging Technology Company"}])
        self.assertEqual([o["status"] for o in out], ["Approved", "Approved"])
        self.assertEqual(self.one("SELECT category, category_type FROM directory.organization "
                                  "WHERE record_id=%s", a),
                         ("University / Academic Institution", "College / School"))

    # -- Proposal -----------------------------------------------------------------------
    def proposal(self, record_id=None, **payload):
        return str(self.one("INSERT INTO directory.review_item (kind, record_id, payload) VALUES "
                            "('Proposal', %s, %s) RETURNING review_item_id", record_id, Jsonb(payload))[0])

    def test_a_link_needs_its_source_page(self):
        who = self.account()
        unit, parent = self.record("Unit L"), self.record("Parent L")
        bare = self.proposal(proposal="link", type="unit of", from_record_id=unit, to_record_id=parent)
        with self.assertRaises(WriterError):
            r.decide_proposal(self.conn, who, bare, approve=True)
        r.decide_proposal(self.conn, who, bare, approve=False)
        good = self.proposal(proposal="link", type="unit of", from_record_id=unit, to_record_id=parent,
                             source_url="https://parent-l.org/units")
        r.decide_proposal(self.conn, who, good, approve=True)
        self.assertEqual(self.one("SELECT count(*) FROM directory.relationship WHERE from_record_id=%s "
                                  "AND type='unit of' AND to_record_id=%s AND source_id IS NOT NULL",
                                  unit, parent)[0], 1)

    def test_hub_membership_location_and_verify(self):
        who = self.account()
        org = self.record("Hub Member")
        hub = str(uuid.uuid4())
        self.conn.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                          "VALUES (%s, 'hub', 'Test Hub', 'Manual', 'Approved')", (hub,))
        self.conn.execute("INSERT INTO directory.hub (record_id, name) VALUES (%s, 'Test Hub')", (hub,))
        r.decide_proposal(self.conn, who, self.proposal(proposal="hub membership", record_id=org,
                                                        hub_record_id=hub), approve=True)
        self.assertEqual(self.one("SELECT count(*) FROM directory.relationship WHERE from_record_id=%s "
                                  "AND type='member of hub' AND to_record_id=%s", org, hub)[0], 1)
        place = self.proposal(org, proposal="location")
        with self.assertRaises(WriterError):
            r.decide_proposal(self.conn, who, place, approve=True, values={"city": "Austin"})
        r.decide_proposal(self.conn, who, place, approve=True,
                          values={"city": "Austin", "state": "Texas", "country": "USA"})
        self.assertEqual(self.one("SELECT city, state, country FROM directory.organization WHERE record_id=%s",
                                  org), ("Austin", "TX", "United States"))
        parked = self.record("To Verify", status="Parked")
        r.decide_proposal(self.conn, who, self.proposal(parked, proposal="verify"), approve=True)
        self.assertEqual(self.one("SELECT status FROM directory.record WHERE record_id=%s", parked)[0],
                         "Verified")

    def test_unlocated_needs_a_reason(self):
        who = self.account()
        org = self.record("Nowhere Org")
        iid = self.proposal(org, proposal="location")
        with self.assertRaises(WriterError):
            r.decide_proposal(self.conn, who, iid, approve=False)
        r.decide_proposal(self.conn, who, iid, approve=False, notes="Virtual network, no office")
        self.assertEqual(self.item(iid)[0], "Rejected")

    # -- Hub proposal -------------------------------------------------------------------
    def test_no_agent_ever_writes_ghus_notes(self):
        from writer import agent as wa
        bot = Who.named_agent("Updating agent")
        rid = self.record(f"Notes Lab {uuid.uuid4().hex[:8]}")
        attempts = (
            lambda: wa.fill_empty(self.conn, bot, rid, {"ghus_notes": "x"}),
            lambda: wa.propose_value(self.conn, bot, rid, "ghus_notes", "x"),
            lambda: wa.hold_new(self.conn, bot, s.Card(record_type="person",
                                                       columns={"full_name": "Ana Notes", "ghus_notes": "x"},
                                                       origin="Monitor and Update", sector="Water")),
        )
        for attempt in attempts:
            with self.assertRaises(NotAllowed):
                attempt()
        self.assertIsNone(self.one("SELECT ghus_notes FROM directory.organization WHERE record_id = %s", rid)[0])

    def test_a_proposed_hub_is_approved_or_rejected(self):
        who = self.account()
        hubs = []
        for name in ("Proposed Hub A", "Proposed Hub B"):
            hid = str(uuid.uuid4())
            self.conn.execute("INSERT INTO directory.record (record_id, record_type, name, origin, status) "
                              "VALUES (%s, 'hub', %s, 'Updating agent', 'Proposed')", (hid, name))
            self.conn.execute("INSERT INTO directory.hub (record_id, name) VALUES (%s, %s)", (hid, name))
            hubs.append((hid, str(self.one("INSERT INTO directory.review_item (kind, record_id) VALUES "
                                           "('Hub proposal', %s) RETURNING review_item_id", hid)[0])))
        r.decide_hub(self.conn, who, hubs[0][1], approve=True)
        r.decide_hub(self.conn, who, hubs[1][1], approve=False)
        self.assertEqual([self.one("SELECT status FROM directory.record WHERE record_id=%s", h)[0]
                          for h, _ in hubs], ["Approved", "Rejected"])
        self.assertEqual(self.one("SELECT action FROM directory.decision WHERE review_item_id=%s",
                                  hubs[1][1])[0], "Reject hub")


if __name__ == "__main__":
    unittest.main()
