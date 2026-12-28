"""Card fixes from the Explore and Map test of 28 Nov 2026 (checklist items 6-10, 12,
13, 16, 20, 22). Offline, no API credits; the cases are the cards of the test maps."""
import unittest
from datetime import date
from unittest.mock import patch

from src.map_agent import planner
from src.map_agent.actor_profile import normalize_actor_profile, unique_details, website_matches
from src.map_agent.dedup import _actor_match, _event_match, _merge_pair
from src.map_agent.relationships import drop_reversed_parents
from src.map_agent.research import _only_listed, without_source_talk
from src.map_agent.select import _named

FIPR = "Florida Industrial and Phosphate Research Institute (FIPR Institute)"
POLY = "Florida Polytechnic University"


def actor(name, **fields):
    return {"_entity_type": "actor", "name": name, **fields}


class RelationshipTests(unittest.TestCase):
    def test_6_a_reversed_parent_claim_is_dropped(self):
        fipr = actor(FIPR, other_names="FIPR", actor_relationships=[
            {"relationship": "unit of", "organization_name": POLY}])
        poly = actor(POLY, other_names="Florida Poly", actor_relationships=[
            {"relationship": "operated by", "organization_name": FIPR}])
        drop_reversed_parents([fipr, poly])
        self.assertEqual(poly["actor_relationships"], [])
        self.assertEqual(len(fipr["actor_relationships"]), 1)

    def test_6_an_operator_that_is_not_a_unit_stays(self):
        jpl = actor("Jet Propulsion Laboratory (JPL)", actor_relationships=[
            {"relationship": "operated by", "organization_name": "Caltech"}])
        drop_reversed_parents([jpl, actor("Caltech")])
        self.assertEqual(len(jpl["actor_relationships"]), 1)

    def test_7_one_unit_of_line_per_parent(self):
        rows = [{"relationship": "unit of", "organization_name": POLY, "source_url": u}
                for u in ("https://a.example/1", "https://a.example/2", "https://a.example/3")]
        card = actor(FIPR, actor_relationships=rows)
        normalize_actor_profile(card, {r["source_url"]: {"kind": "page"} for r in rows})
        self.assertEqual(len(card["actor_relationships"]), 1)
        merged = _merge_pair(actor(FIPR, actor_relationships=rows[:1]), actor(FIPR, actor_relationships=rows[1:]))
        self.assertEqual(len(merged["actor_relationships"]), 1)


class FactTests(unittest.TestCase):
    def test_8_one_fact_per_column_under_the_templates_name(self):
        details = [
            {"key": "ownership_and_size", "label": "Ownership", "value": "Publicly traded fertilizer company"},
            {"key": "ownership_and_size", "label": "Ownership & Size",
             "value": "Publicly traded Fortune 500 company headquartered in Tampa, Florida"},
            {"key": "ownership_and_size", "label": "Ownership and scale", "value": "Public company"},
            {"key": "other", "label": "Funding note", "value": "State tax on phosphate production"},
        ]
        out = unique_details(details, "Company / Corporate Organization")
        # The template's name for the column (29 Nov 2026); since 16 Dec 2026 the agreed
        # fields file's names, both fields this box holds.
        self.assertEqual([d["label"] for d in out], ["Public or Private / Company Size", "Funding note"])
        self.assertIn("Fortune 500", out[0]["value"])

    def test_9_notes_about_the_sources_are_taken_out(self):
        cases = [
            ("Historically funded by a state tax on phosphate production; specific current-year "
             "disclosed amounts not provided in supplied sources.",
             "Historically funded by a state tax on phosphate production."),
            ("Mosaic awarded about $500,000 to UF (amount and timeline as reported; exact award year "
             "not specified in source).", "Mosaic awarded about $500,000 to UF."),
            ("CalDesal's annual conference brings together desalination leaders, per the organizer's "
             "event page.", "CalDesal's annual conference brings together desalination leaders."),
            ("Funded by NSF; amount not disclosed.", "Funded by NSF; amount not disclosed."),
            ("Saves 40 liters per acre per year.", "Saves 40 liters per acre per year."),
        ]
        for text, clean in cases:
            with self.subTest(text=text):
                self.assertEqual(without_source_talk(text), clean)

    def test_10_and_16_and_20_the_instructions_say_so(self):
        from src.map_agent.entity_schemas import submit_entities_tool
        props = submit_entities_tool("actor")["input_schema"]["properties"]["entities"]["items"]["properties"]
        self.assertIn("not money it gave to others", props["funding_summary"]["description"])
        self.assertIn("no thanks or praise", planner.FIRST_MESSAGE_RULE)
        self.assertIn('"get both"', planner.FIRST_MESSAGE_RULE)
        seen = {}

        def capture(client, run, stage, **kwargs):
            seen["system"] = kwargs["system"]
            raise RuntimeError("stop here")
        with patch.object(planner, "paid_message", capture), patch.object(planner, "_get_client"):
            planner.map_chat([{"role": "user", "content": "events in the next 12 months"},
                              {"role": "assistant", "content": "Which area?"},
                              {"role": "user", "content": "The whole US"}], run=object())
        today = date.today()
        self.assertIn(f"{today.isoformat()} to {planner._a_year_after(today).isoformat()}", seen["system"])
        self.assertIn("never a shorter one", seen["system"])


class DuplicateTests(unittest.TestCase):
    def test_12_two_places_with_their_own_words_are_not_flagged(self):
        self.assertIsNone(_actor_match(actor("University of Florida Range Cattle Research and Education Center"),
                                       actor("University of Florida Tropical Research and Education Center")))
        site = "https://watereuse.org/news-events/conferences"
        self.assertIsNone(_event_match({"name": "42nd Annual WateReuse Symposium", "website": site},
                                       {"name": "Florida WateReuse Conference", "website": site}))

    def test_12_near_copies_are_still_flagged(self):
        # "The Mosaic Company" now merges with "Mosaic Company" (a leading "The", 29 Nov 2026).
        self.assertEqual(_actor_match(actor("Mosaic Company"), actor("The Mosaic Company")), "merge")
        self.assertEqual(_event_match({"name": "AWWA Water Quality Technology Conference (WQTC) 2027"},
                                      {"name": "Water Quality Technology Conference 2027 (WQTC)"}), "flag")


class ReasonAndNameTests(unittest.TestCase):
    def test_13_a_reason_names_the_candidate_not_its_number(self):
        found = [{"name": "UC Merced Lab"}, {"name": "UC Riverside AI Project"}]
        self.assertEqual(_named("Duplicate of entry 2, not a distinct group.", found),
                         "Duplicate of UC Riverside AI Project, not a distinct group.")

    def test_22_names_listed_in_a_bracket_become_other_names(self):
        card = actor("Mosaic Company (The Mosaic Company / Mosaic Fertilizantes)", other_names="Mosaic")
        normalize_actor_profile(card, {})
        self.assertEqual(card["name"], "Mosaic Company")
        self.assertEqual(card["other_names"], "Mosaic; The Mosaic Company; Mosaic Fertilizantes")
        fipr = actor(FIPR)
        normalize_actor_profile(fipr, {})
        self.assertEqual(fipr["name"], FIPR)


class ListingSiteTests(unittest.TestCase):
    def test_15_an_event_known_only_from_conferenceindex_is_left_out(self):
        # Desalination map of 29 Nov 2026: 6 of 9 picks came only from conferenceindex.org.
        only = {"sources": [{"url": "https://conferenceindex.org/event/international-conference-on-desalination"}]}
        self.assertTrue(_only_listed(only))
        with_own_site = {"sources": [{"url": "https://conferenceindex.org/event/x"},
                                     {"url": "https://www.caldesal.org/events"}]}
        self.assertFalse(_only_listed(with_own_site))
        self.assertFalse(_only_listed({"sources": [{"url": "https://watereuse.org/news-events/conferences/"}]}))


class MoreCardFixTests(unittest.TestCase):
    """Found on the Florida re-run of 29 Nov 2026."""

    def test_funded_by_says_which_way_the_money_goes(self):
        from src.map_agent.entity_schemas import submit_entities_tool
        props = submit_entities_tool("actor")["input_schema"]["properties"]["entities"]["items"]["properties"]
        self.assertIn('"funded by X" means X gives money to this organization',
                      props["actor_relationships"]["description"])

    def test_a_leading_the_does_not_make_another_organization(self):
        self.assertEqual(_actor_match(actor("The Mosaic Company"),
                                      actor("Mosaic Company (Florida Phosphate Operations)")), "merge")
        self.assertIsNone(_actor_match(actor("Theory Lab"), actor("Ory Lab")))

    def test_the_first_reply_does_not_ask_which_kind_first(self):
        self.assertIn("never ask which to start with", planner.FIRST_MESSAGE_RULE)


class SavedEventPlaceTests(unittest.TestCase):
    def test_a_venue_after_the_place_is_saved_with_city_and_state(self):
        # 29 Nov 2026: a verified event saved no place: maps now write "City, ST - venue".
        from src.map_agent.save import _place_parts
        cases = [
            ("Palm Desert, CA - JW Marriott Desert Springs", ("JW Marriott Desert Springs", "Palm Desert", "CA", "USA")),
            ("Las Vegas, NV (Caesars Palace)", ("Caesars Palace", "Las Vegas", "NV", "USA")),
            ("Oregon Convention Center, Portland, Oregon", ("Oregon Convention Center", "Portland", "Oregon", "USA")),
            ("Honolulu, HI", ("", "Honolulu", "HI", "USA")),
        ]
        for text, parts in cases:
            with self.subTest(text=text):
                self.assertEqual(_place_parts(text), parts)


class WebsiteFollowUpTests(unittest.TestCase):
    def test_shortened_initials_and_the_front_page(self):
        self.assertTrue(website_matches("https://kare.ucanr.edu/",
                                        {"name": "Kearney Agricultural Research and Extension Center"}))
        card = actor("Sensoterra", website="https://www.sensoterra.com/soil-moisture-meter-california-farms/")
        normalize_actor_profile(card, {})
        self.assertEqual(card["website"], "https://www.sensoterra.com/")


class ResultLimitSectionTests(unittest.TestCase):
    def test_cards_cut_by_the_limit_are_not_listed_as_not_matching(self):
        # 30 Nov 2026: Bonsai Robotics, AIFS and others fitted but were below the top 10,
        # and sat under "results that don't match your request".
        from pathlib import Path
        page = Path(__file__).resolve().parents[1].joinpath("frontend", "index.html").read_text(encoding="utf-8")
        self.assertIn("unmatched=others.filter(e=>!e._beyond_limit)", page)
        self.assertIn("beyond the ${top?\"top \"+top:\"number\"} you asked for", page)


if __name__ == "__main__":
    unittest.main()
