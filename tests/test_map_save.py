"""Verify -> the database through the Data Feed (asked for on 28 Oct 2026).
No database and no writes: the Data Feed service is a stand-in."""
import unittest

from src.map_agent import review, save
from src.map_agent.save import DIRECTORY, NOT_SAVED, REVIEW


class FakeService:
    """Answers like DataFeedService: one preview per record type, then confirm."""

    def __init__(self, statuses=None, held=()):
        self.statuses, self.held, self.sent, self.confirmed = statuses or {}, set(held), [], []

    def validate_manual(self, record_type, records, method="manual"):
        assert method == "map"
        self.sent.append((record_type, records))
        rows = []
        for n, record in enumerate(records, 1):
            status = self.statuses.get(record.get("name"), "new")
            rows.append({"row_number": n, "status": status, "payload": record,
                         "errors": ["Row 1: Sector is required"] if status == "invalid" else []})
        return {"preview_id": f"p-{record_type}", "rows": rows}

    def confirm(self, preview_id, **kwargs):
        self.confirmed.append((preview_id, kwargs))
        record_type = preview_id[2:]
        rows = [r for t, recs in self.sent if t == record_type for r in recs]
        return {"rows": [{"row_number": n, "outcome": "staged"} for n in range(1, len(rows) + 1)],
                # The directory admission's refusals: a possible duplicate is not added twice.
                "not_stored": [{"row_number": n, "outcome": "possible_duplicate",
                                "reason": "It may already be in the Directory."}
                               for n, r in enumerate(rows, 1) if r["name"] in self.held],
                "held_for_review": [{"row_number": n, "reason": "It may already be on the map."}
                                    for n, r in enumerate(rows, 1) if r["name"] in self.held]}


ORG = {"_entity_type": "actor", "name": "FIPR Institute", "website": "https://fipr.floridapoly.edu",
       "actor_type": "Research Center / Institute / Laboratory", "category_type": "Applied Research Institute",
       "description": "Researches phosphate mining and processing.", "location_city": "Bartow",
       "state": "Florida", "country": "United States",
       "sources": [{"url": "https://fipr.floridapoly.edu/about"}]}
EVENT = {"_entity_type": "event", "name": "Tailings and Mine Waste 2026", "event_type": "International conference",
         "next_date": "2026-11-08", "end_date": "2026-11-11", "event_format": "In-person",
         "location": "Westminster, Colorado, United States", "recurring_pattern": "Every two years",
         "sources": [{"url": "https://tmw.example.org"}]}


class RecordTests(unittest.TestCase):
    def test_an_organization_card_becomes_a_data_feed_record(self):
        record = save.to_record("actor", ORG, "Mining")
        self.assertEqual(record["primary_sector"], "Mining")
        self.assertEqual(record["actor_category"], "Research Center / Institute / Laboratory")
        self.assertEqual((record["city"], record["state_code"]), ("Bartow", "Florida"))
        self.assertEqual(record["source_url"], "https://fipr.floridapoly.edu/about")

    def test_event_values_are_mapped_to_the_data_feed_lists_never_guessed(self):
        record = save.to_record("event", EVENT, "Mining")
        self.assertEqual((record["start_date"], record["end_date"]), ("11/08/2026", "11/11/2026"))
        self.assertEqual(record["event_type"], "conference")
        self.assertEqual(record["event_format"], "In person")
        self.assertEqual(record["recurring_pattern"], "Recurring")
        self.assertEqual((record["city"], record["state_code"]), ("Westminster", "Colorado"))
        vague = save.to_record("event", {**EVENT, "next_date": "2026-02", "event_type": "UN event",
                                         "event_format": "Not found", "location": "Online"}, "")
        for field in ("start_date", "event_type", "event_format", "city", "state_code", "sectors"):
            self.assertNotIn(field, vague)

    def test_a_person_never_carries_a_biography(self):
        person = {"full_name": "Ana Ruiz", "title": "Professor", "organization_name": "FIPR Institute",
                  "bio": "Ana grew up in…", "sources": [{"url": "https://fipr.floridapoly.edu/ana"}]}
        record = save.to_record("person", person, "Mining")
        self.assertNotIn("bio", record)
        self.assertEqual(record["affiliation"], "FIPR Institute")
        self.assertEqual((record["first_name"], record["last_name"]), ("Ana", "Ruiz"))


UNIVERSITY = {**ORG, "name": "University of Florida", "website": "https://www.ufl.edu",
              "actor_type": "University / Academic Institution", "category_type": "Main Institution",
              "funding_summary": "USDA NIFA grant, $1.2M, 2026, phosphate recovery.",
              "international_connections": "Partnership with UM6P on soil science.",
              "match_explanation": "Runs a phosphate research programme.",
              "category_details": [
                  {"key": "land_grant_designation", "label": "Land-grant", "value": "1862 land-grant"},
                  {"key": "main_funders", "label": "Funders", "value": "USDA"},
                  {"key": "other", "label": "Campus size", "value": "2,000 acres"}]}


def checked(record_type, record):
    """The real Data Feed check of one map record, as the service runs it."""
    from src.datafeed import contract, reference, validate
    by_key = {f.key: f for f in contract.fields(record_type)}
    record = {k: v for k, v in record.items() if k != "map_facts"}
    assert not set(record) - set(by_key), set(record) - set(by_key)
    values = {by_key[k].header: str(v) for k, v in record.items()}
    return validate.RowChecker(record_type, reference.vocabularies(None)).check(1, values)


SECTORS = [{"code": "AGRI", "label": "Agriculture"}, {"code": "WATER", "label": "Water"},
           {"code": "ENERGY", "label": "Energy Transition"}, {"code": "MINING", "label": "Mining"}]


class AutoSectorTests(unittest.TestCase):
    """One-click Verify (23 Nov 2026): the sector is filled, never asked."""

    def test_the_card_sector_first_and_the_first_one_written(self):
        self.assertEqual(save.auto_sector({"sector": "Education; Agriculture; Mining"}, {}, "", SECTORS),
                         "Agriculture")

    def test_then_the_maps_most_common_sector(self):
        cards = {"actor": [{"sector": "Water"}, {"sector": "Water; Energy"}, {"sector": "Mining"}]}
        self.assertEqual(save.auto_sector({"sector": None}, cards, "", SECTORS), "Water")

    def test_then_the_sector_the_request_names(self):
        self.assertEqual(save.auto_sector({}, {"actor": [{}]},
                                          "Energy optimization research centers in New York", SECTORS),
                         "Energy Transition")

    def test_nothing_clear_gives_nothing(self):
        self.assertEqual(save.auto_sector({}, {"actor": [{"sector": "Water"}, {"sector": "Mining"}]},
                                          "partners in Texas", SECTORS), "")
        self.assertEqual(save.auto_sector({}, {}, "water and energy start-ups", SECTORS), "")


class OtherSectorTests(unittest.TestCase):
    """8 Dec 2026, the one duplicate rule: a card found under several sectors keeps them."""

    def test_every_sector_the_card_names_is_saved_the_primary_first(self):
        self.assertEqual(save.named_sectors("Water; Energy; Education; Water", SECTORS),
                         ["Water", "Energy Transition"])
        org = {**ORG, "_other_sectors": ["Water", "Mining"]}
        self.assertEqual(save.to_record("actor", org, "Mining")["additional_sectors"], "Water")
        self.assertNotIn("additional_sectors", save.to_record("actor", ORG, "Mining"))
        event = {**EVENT, "_other_sectors": ["Water"]}
        self.assertEqual(save.to_record("event", event, "Mining")["sectors"], "Mining; Water")

    def test_an_organization_merged_from_copies_sends_each_copys_primary_sector(self):
        org = {**ORG, "_other_sectors": ["Water"], "_primary_sectors": ["Mining", "Water"]}
        self.assertEqual(save.to_record("actor", org, "Mining")["map_primary_sectors"],
                         ["Mining", "Water"])
        # Saved under a sector neither copy had as its primary: one primary, as chosen.
        self.assertNotIn("map_primary_sectors", save.to_record("actor", org, "Energy Transition"))
        self.assertNotIn("map_primary_sectors", save.to_record("actor", ORG, "Mining"))

    def test_two_cards_saved_as_one_record_both_say_where_it_went(self):
        class Merging(FakeService):
            def validate_manual(self, record_type, records, method="manual"):
                preview = super().validate_manual(record_type, records, method)
                if record_type == "actor":
                    preview["rows"][1].update(status="merged", merged_into=1)
                return preview

        service = Merging()
        out = save.save(service, [("actor", ORG, "Mining"), ("actor", {**ORG, "name": "FIPR"}, "Mining")],
                        uploader="N", map_name="m")
        self.assertEqual([r["outcome"] for r in out], [DIRECTORY, DIRECTORY])
        self.assertIn("saved as one", out[1]["reason"])


class EventPlaceTests(unittest.TestCase):
    """25 Nov 2026: the venue was dropped and "…, New York, NY" read 1301 6th Ave as the city."""

    def test_the_venue_is_what_comes_before_the_city(self):
        record = save.to_record("event", {**EVENT, "location": "Oregon Convention Center, Portland, Oregon"}, "")
        self.assertEqual((record["venue"], record["city"], record["state_code"]),
                         ("Oregon Convention Center", "Portland", "Oregon"))

    def test_the_state_is_read_from_the_end(self):
        parts = save._place_parts("The Paramount Club, 1301 6th Ave, New York, NY, 10019")
        self.assertEqual(parts, ("The Paramount Club, 1301 6th Ave", "New York", "NY", "USA"))

    def test_a_place_with_no_venue_has_none(self):
        record = save.to_record("event", EVENT, "")
        self.assertNotIn("venue", record)
        self.assertEqual(record["city"], "Westminster")


class CategoryFactTests(unittest.TestCase):
    """24 Nov 2026: a map fills the template's own columns, as the update agent does."""

    def test_a_keyed_category_fact_fills_its_own_column(self):
        record = save.to_record("actor", UNIVERSITY, "Agriculture")
        self.assertEqual(record["land_grant_designation"], "1862 land-grant")
        details = record["map_facts"]["category_details"]
        self.assertEqual([d["label"] for d in details], ["Funders", "Campus size"])
        result = checked("actor", record)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["payload"]["light_pull_values"]["land_grant_designation"],
                         "1862 land-grant")

    def test_a_fact_keyed_for_another_category_stays_a_detail(self):
        record = save.to_record("actor", UNIVERSITY, "Agriculture")
        self.assertNotIn("main_funders", record)       # a research-centre fact
        from src.map_agent.actor_profile import normalize_actor_profile
        card = {**UNIVERSITY, "category_details": [dict(d) for d in UNIVERSITY["category_details"]]}
        normalize_actor_profile(card, set())
        self.assertEqual([d["key"] for d in card["category_details"]],
                         ["land_grant_designation", "other", "other"])

    def test_funding_international_and_why_matched_use_the_shared_names(self):
        record = save.to_record("actor", UNIVERSITY, "Agriculture")
        self.assertEqual(record["funding_summary"], UNIVERSITY["funding_summary"])
        self.assertNotIn("funding_signal", record)
        self.assertEqual(record["international_connection"], UNIVERSITY["international_connections"])
        facts = record["map_facts"]
        self.assertEqual(facts["why_matched"], UNIVERSITY["match_explanation"])
        self.assertNotIn("match_explanation", facts)
        self.assertNotIn("international_connections", facts)

    def test_a_startup_saves_with_its_published_stage_and_says_when_it_is_missing(self):
        startup = {**ORG, "name": "Soil Sense", "actor_type": "Startup / Emerging Technology Company",
                   "category_type": "Independent", "category_details": [
                       {"key": "development_stage", "label": "Stage", "value": "Pilot deployment"}]}
        self.assertEqual(checked("actor", save.to_record("actor", startup, "Agriculture"))["errors"], [])
        bare = checked("actor", save.to_record("actor", {**startup, "category_details": []}, "Agriculture"))
        # Saved without it (GHUS, 29 Nov 2026), with a warning that it was not found.
        self.assertEqual(bare["errors"], [])
        self.assertTrue(any("development stage" in w for w in bare["warnings"]))

    def test_a_card_from_before_the_keys_saves_as_it_did(self):
        old = {**UNIVERSITY, "category_details": [{"label": "Land-grant", "value": "1862 land-grant"}]}
        record = save.to_record("actor", old, "Agriculture")
        self.assertNotIn("land_grant_designation", record)
        self.assertEqual(record["map_facts"]["category_details"], old["category_details"])


class SaveTests(unittest.TestCase):
    def picks(self):
        other = {**ORG, "name": "Mosaic Company", "website": "https://mosaicco.com"}
        no_type = {**ORG, "name": "New Lab", "website": "https://newlab.example", "category_type": "Not classified"}
        return [("actor", ORG, "Mining"), ("actor", other, "Mining"), ("actor", no_type, "Mining"),
                ("event", EVENT, "Mining")]

    def test_the_check_writes_nothing_and_says_what_would_happen(self):
        service = FakeService(statuses={"Mosaic Company": "existing"})
        out = save.check(service, self.picks())
        # 12 Nov 2026 (GHUS): a map is reviewed on its own page; nothing it saves
        # goes to Review Results. A match updates the directory's record.
        self.assertEqual([r["outcome"] for r in out], [DIRECTORY, DIRECTORY, DIRECTORY, DIRECTORY])
        self.assertIn("already in the Directory", out[1]["reason"])
        self.assertNotIn("Review", " ".join(r["reason"] for r in out))
        self.assertEqual(service.confirmed, [])

    def test_saving_stores_every_record_in_the_directory_and_none_in_review(self):
        service = FakeService(statuses={"Mosaic Company": "existing"}, held={"New Lab"})
        out = save.save(service, self.picks(), uploader="Nouhaila El Hail", map_name="phosphate in Florida")
        # A possible duplicate is not added twice; its card says why. Nothing goes to Review.
        self.assertEqual([r["outcome"] for r in out], [DIRECTORY, DIRECTORY, NOT_SAVED, DIRECTORY])
        self.assertIn("may already be in the Directory", out[2]["reason"])
        actor_call = next(kw for pid, kw in service.confirmed if pid == "p-actor")
        event_call = next(kw for pid, kw in service.confirmed if pid == "p-event")
        self.assertEqual((actor_call["admission"], event_call["admission"]), ("directory", "directory"))
        self.assertIs(event_call["ai_enrichment"], False)
        self.assertEqual(actor_call["uploaded_by"], "Nouhaila El Hail")
        self.assertEqual(actor_call["import_name"], "Explore and Map: phosphate in Florida")

    def test_a_record_held_without_an_id_is_not_called_in_the_directory(self):
        # 29 Nov 2026: the writer held UF/IFAS Southwest Florida REC as a possible duplicate
        # of University of Florida; the save reported "stored" with no id, and the card
        # said "In the directory".
        class Held(FakeService):
            def confirm(self, preview_id, **kwargs):
                answer = super().confirm(preview_id, **kwargs)
                answer["placed"] = [{"row_number": 1, "outcome": "stored", "entity_id": None}]
                return answer
        out = save.save(Held(), [("actor", ORG, "Mining")], uploader="N", map_name="m")
        self.assertEqual(out[0]["outcome"], NOT_SAVED)
        self.assertIn("Review Results", out[0]["reason"])
        stored = FakeService()
        stored.confirm = lambda pid, **kw: {"rows": [{"row_number": 1, "outcome": "staged"}],
                                            "not_stored": [], "placed": [
                                                {"row_number": 1, "outcome": "stored", "entity_id": "a1"}]}
        self.assertEqual(save.save(stored, [("actor", ORG, "Mining")], uploader="N", map_name="m")[0]["outcome"],
                         DIRECTORY)

    def test_a_record_that_needs_correction_is_not_sent(self):
        service = FakeService(statuses={"FIPR Institute": "invalid"})
        out = save.save(service, [("actor", ORG, "")], uploader="N", map_name="m")
        self.assertEqual(out[0]["outcome"], NOT_SAVED)
        self.assertIn("Sector is required", out[0]["reason"])
        self.assertEqual(service.confirmed, [])


class ReadyMarkTests(unittest.TestCase):
    def maps(self):
        card = {"name": "FIPR Institute", "website": "https://fipr.floridapoly.edu"}
        found = {**card, "_entity_type": "actor"}
        return {"entities": {"actor": [card]}}, {"found": [found]}

    def test_verify_marks_ready_and_saving_clears_the_mark(self):
        result, workflow = self.maps()
        review.apply(result, workflow, "FIPR Institute", "https://fipr.floridapoly.edu", "ready")
        self.assertEqual(result["entities"]["actor"][0]["_review"], "ready")
        self.assertEqual(workflow["found"][0]["_review"], "ready")
        review.mark_saved(result, workflow, "FIPR Institute", "https://fipr.floridapoly.edu", "actor",
                          {"outcome": "directory", "by": "N"})
        card = result["entities"]["actor"][0]
        self.assertNotIn("_review", card)
        self.assertEqual(card["_db_save"]["outcome"], "directory")
        with self.assertRaises(LookupError):
            review.apply(result, workflow, "FIPR Institute", "https://fipr.floridapoly.edu", "ready")

    def test_a_card_that_was_not_saved_stays_ready(self):
        result, workflow = self.maps()
        review.apply(result, workflow, "FIPR Institute", "https://fipr.floridapoly.edu", "ready")
        review.mark_saved(result, workflow, "FIPR Institute", "https://fipr.floridapoly.edu", "actor",
                          {"outcome": "not_saved", "by": "N"})
        self.assertEqual(result["entities"]["actor"][0]["_review"], "ready")




class ResponseTests(unittest.TestCase):
    def test_the_saved_outcome_survives_the_json_response(self):
        # FastAPI's encoder drops keys starting with "_sa"; "_saved" vanished
        # from every response while it was stored correctly (28 Oct 2026).
        from fastapi.encoders import jsonable_encoder
        card = {"name": "FIPR Institute", "_db_save": {"outcome": "review"}}
        self.assertEqual(jsonable_encoder(card)["_db_save"], {"outcome": "review"})
        self.assertNotIn("_saved", jsonable_encoder({"_saved": 1}))


class NewDatabaseRouteTests(unittest.TestCase):
    def test_the_map_routes_save_through_the_writer_not_the_data_feed(self):
        """8 Dec 2026: on the new database the writer saves a map's cards."""
        import inspect
        import backend.app as app
        check, save = inspect.getsource(app.map_save_check), inspect.getsource(app.map_save_verified)
        self.assertIn("map_writes.check(", check)
        self.assertIn("map_writes.save(", save)
        for source in (check, save):
            self.assertNotIn("datafeed", source.lower())
            self.assertNotIn("execute(", source)

    def test_a_card_saved_a_second_time_is_still_the_record_this_map_added(self):
        """30 Dec 2026: after a second save the card said "existing", and its sector could no
        longer be changed on the card."""
        from types import SimpleNamespace
        from unittest.mock import patch
        import backend.app as app

        card = {"name": "Delta Lab", "website": None, "sector": "Water"}
        stored = {"result": {"entities": {"actor": [card]}}, "description": "Water labs"}
        maps = SimpleNamespace(edit_result=lambda job, change: change(stored["result"], {"found": []}))
        outcomes = [{"outcome": "directory", "reason": "", "record_id": "r1", "saved_as": "new"},
                    {"outcome": "directory", "reason": "", "record_id": "r1", "saved_as": "existing"},
                    {"outcome": "directory", "reason": "", "record_id": "r2", "saved_as": "existing"}]
        payload = app.SaveRequest(records=[app.SavePick(name="Delta Lab", sector="Water",
                                                        sector_confirmed=True)], attest=True)
        said = []
        with patch.object(app, "map_record", lambda job: stored), \
                patch.object(app, "map_store", lambda: maps), \
                patch.object(app, "public_map", lambda job: {}), \
                patch.object(app, "_directory_changed", lambda: None), \
                patch.object(app, "current_user", lambda: "Tester"), \
                patch.object(app.map_writes, "sectors", lambda: [{"code": "WATER", "label": "Water"}]), \
                patch.object(app.map_writes, "save", lambda picks, **kw: [outcomes.pop(0)]):
            for _ in range(3):
                app.map_save_verified("job", payload)
                said.append(card["_db_save"]["saved_as"])
        self.assertEqual(said, ["new", "new", "existing"])        # another record is not this map's


if __name__ == "__main__":
    unittest.main()
