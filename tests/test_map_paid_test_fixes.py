"""Explore and Map fixes from the paid test of 14 Dec 2026 that need no database:
the same unit written two ways, blog pages as websites, and profile links on another
organization's site."""
import unittest

from src.map_agent import dedup
from src.map_agent.actor_profile import website_matches
from src.map_agent.entity_schemas import submit_entities_tool
from src.map_agent.research import _profile_ok, on_their_site


def actor(name):
    return {"name": name, "_entity_type": "actor"}


class SameUnitTests(unittest.TestCase):
    def match(self, a, b):
        return dedup._actor_match(actor(a), actor(b))

    def test_a_unit_with_its_parent_in_full_or_as_initials_is_flagged(self):
        self.assertEqual(self.match("Everglades Research and Education Center, University of Florida",
                                    "UF/IFAS Everglades Research and Education Center"), dedup.FLAG)
        self.assertEqual(self.match("Department of Soil Science, University of Arizona",
                                    "UA Department of Soil Science"), dedup.FLAG)

    def test_two_units_of_one_parent_stay_apart(self):
        self.assertIsNone(self.match("Range Cattle Research and Education Center, University of Florida",
                                     "Tropical Research and Education Center, University of Florida"))

    def test_one_unit_name_at_two_parents_written_out_stays_apart(self):
        self.assertIsNone(self.match("Department of Soil Science, University of Arizona",
                                     "Department of Soil Science, Oregon State University"))

    def test_a_flag_is_never_a_merge(self):
        out = dedup.deduplicate([actor("Everglades Research and Education Center, University of Florida"),
                                 actor("UF/IFAS Everglades Research and Education Center")])
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["_possible_duplicates"], ["UF/IFAS Everglades Research and Education Center"])


class WebsiteTests(unittest.TestCase):
    def test_a_blog_or_news_page_is_not_the_website(self):
        unit = {"name": "UF/IFAS Everglades Research and Education Center", "country": "United States"}
        self.assertFalse(website_matches("https://blogs.ifas.ufl.edu/everglades/", unit))
        self.assertFalse(website_matches("https://everglades.ifas.ufl.edu/news/2026/", unit))
        self.assertTrue(website_matches("https://everglades.ifas.ufl.edu/", unit))


class ProfileTests(unittest.TestCase):
    def test_a_profile_must_be_on_their_organizations_site(self):
        name, org = "Ana Ruiz", "University of Arizona Cooperative Extension"
        self.assertTrue(_profile_ok("https://extension.arizona.edu/people/ana-ruiz", name, org))
        self.assertFalse(_profile_ok("https://en.wikipedia.org/wiki/Ana_Ruiz", name, org))
        self.assertFalse(_profile_ok("https://www.contractorlist.com/profile/ana-ruiz", name, org))
        self.assertFalse(_profile_ok("https://experts.colostate.edu/profile/ana-ruiz", name, org))
        self.assertTrue(_profile_ok("https://www.linkedin.com/in/ana-ruiz", name, org))
        self.assertTrue(_profile_ok("https://en.wikipedia.org/wiki/Ana_Ruiz", name))   # no organization: as before

    def test_initials_or_a_subdomain_word_count_as_their_site(self):
        self.assertTrue(on_their_site("https://www.ars.usda.gov/people/x", "USDA Agricultural Research Service"))
        self.assertTrue(on_their_site("https://agrilife.tamu.edu/staff/x", "Texas A&M AgriLife Extension"))
        self.assertTrue(on_their_site("https://www.essie.ufl.edu/people/x", "University of Florida"))
        self.assertFalse(on_their_site("https://experts.colostate.edu/x", "University of Florida"))


class PeopleFieldTests(unittest.TestCase):
    def test_a_people_map_asks_for_a_bio_and_an_own_site_profile(self):
        props = submit_entities_tool("map_person")["input_schema"]["properties"]["entities"]["items"]["properties"]
        self.assertIn("up to three sentences", props["bio"]["description"])
        self.assertIn("organization's own site", props["profile_url"]["description"])

    def test_a_city_is_never_a_region(self):
        props = submit_entities_tool("actor")["input_schema"]["properties"]["entities"]["items"]["properties"]
        self.assertIn("Never a region, valley, county or metro area", props["location_city"]["description"])


if __name__ == "__main__":
    unittest.main()


class FromTheExploreMapEvalTests(unittest.TestCase):
    """The Explore and Map eval of 15 Dec 2026 (docs/evals/runs/2026-12-15-explore_map.md)."""

    def test_a_stored_plan_written_as_code_reads_as_its_summary(self):
        from src.map_agent.planner import HIDDEN_PLAN, readable_reply
        code = '="submit_plan"\n\n.submit_plan({\n "map_type": "actor",\n "summary": "I\'ll look for \\"labs\\" in Arizona."\n})'
        self.assertEqual(readable_reply(code), 'I\'ll look for "labs" in Arizona.')
        self.assertEqual(readable_reply('submit_plan({"tasks": []})'), HIDDEN_PLAN)
        self.assertEqual(readable_reply("Which state should I cover?"), "Which state should I cover?")

    def test_filled_fields_are_named_in_words(self):
        from src.map_writes import field_words
        self.assertEqual(field_words(["category_type", "description", "match_reason", "source_urls",
                                      "website_domain", "other_sectors"]),
                         ["category type", "description", "why it matched", "sources", "other sectors"])
