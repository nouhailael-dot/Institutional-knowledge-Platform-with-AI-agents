"""An organization's website is its own (29 Nov 2026); offline, no API credits.

The cases are the cards of the three test maps of 28 Nov 2026."""
import unittest

from src.map_agent.actor_profile import normalize_actor_profile, website_matches
from src.map_agent.research import WEBSITE_CHECKS, find_websites, website_query

# Website shown on the card, and whether it is the organization's own.
CASES = [
    ("FarmWise", "https://www.picsellia.com/post/companies-agriculture-tech", False),
    ("Blue River Technology", "https://www.cbinsights.com/company/blue-river-technology", False),
    ("Florikan", "https://spinoff.nasa.gov/Spinoff2017/ee_2.html", False),
    ("UC Davis AI Crop Yield Forecasting Tool Project", "https://theagcenternews.com/ai-yield", False),
    ("EOS Crop Monitoring", "https://builtinsf.com/company/eos-data-analytics", False),
    ("University of Florida", "https://en.wikipedia.org/wiki/University_of_Florida", False),
    ("FarmWise", "https://www.linkedin.com/company/farmwise", False),
    ("Florida Industrial and Phosphate Research Institute", "https://www.floridatoday.com/story/x", False),
    ("Florida Industrial and Phosphate Research Institute (FIPR Institute)", "https://fipr.floridapoly.edu/", True),
    ("Mosaic Company (The Mosaic Company / Mosaic Fertilizantes)", "https://mosaicco.com/", True),
    ("AI Institute for Next Generation Food Systems (AIFS)", "https://aifs.ucdavis.edu/", True),
    ("University of Florida", "https://www.ufl.edu/", True),
    ("Jet Propulsion Laboratory (JPL)", "https://www.jpl.nasa.gov/", True),
    ("CITRIS and the Banatao Institute", "https://citris-uc.org/", True),
    ("USDA ARS Agricultural Water Efficiency and Salinity Research Unit", "https://www.ars.usda.gov/", True),
    ("Jin Lab - Remote Sensing and Ecosystem Change", "https://jin.ucdavis.edu/", True),
    ("Advanced Irrigation Lab", "https://advancedirrigation.ucdavis.edu/", True),
    ("University of California Agriculture and Natural Resources", "https://ucanr.edu/", True),
    ("FarmWise", "https://farmwise.io/", True),
    ("Novaphos Inc.", "https://novaphos.com/", True),
]


class FakeSources:
    def __init__(self, results):
        self.results, self.queries = results, []

    def search(self, query):
        self.queries.append(query)
        return self.results.get(query, [])


def actor(name, **fields):
    return {"_entity_type": "actor", "name": name, "sources": [], **fields}


class WebsiteMatchTests(unittest.TestCase):
    def test_the_test_map_cards(self):
        for name, url, own in CASES:
            with self.subTest(name=name, url=url):
                self.assertEqual(website_matches(url, {"name": name}), own)

    def test_another_name_counts(self):
        self.assertFalse(website_matches("https://floridapoly.edu/", {"name": "Florida Polytechnic University"}))
        self.assertTrue(website_matches("https://floridapoly.edu/",
                                        {"name": "Florida Polytechnic University", "other_names": "Florida Poly"}))

    def test_a_common_word_or_a_state_is_not_a_match(self):
        self.assertFalse(website_matches("https://waterdaily.com/x", {"name": "Water Research Center"}))
        self.assertFalse(website_matches("https://californiaagnews.com/x", {"name": "California AgTech Lab"}))
        self.assertFalse(website_matches("https://aiweekly.co/x", {"name": "AI Farming Lab"}))

    def test_a_wrong_website_is_removed_when_the_card_is_made(self):
        wrong = actor("FarmWise", website="https://www.picsellia.com/post/companies-agriculture-tech")
        normalize_actor_profile(wrong, {})
        self.assertNotIn("website", wrong)
        own = actor("FarmWise", website="https://farmwise.io/")
        normalize_actor_profile(own, {})
        self.assertEqual(own["website"], "https://farmwise.io/")


class FindWebsiteTests(unittest.TestCase):
    def test_a_missing_website_is_looked_up_once_and_kept_only_if_it_is_its_own(self):
        jpl = actor("Jet Propulsion Laboratory (JPL)", location_city="Pasadena", state="California")
        citris = actor("CITRIS and the Banatao Institute", state="California")
        query_jpl, query_citris = website_query(jpl), website_query(citris)
        self.assertEqual(query_jpl, "Jet Propulsion Laboratory (JPL) Pasadena, California official website")
        sources = FakeSources({
            query_jpl: [{"url": "https://en.wikipedia.org/wiki/Jet_Propulsion_Laboratory"},
                        {"url": "https://www.jpl.nasa.gov/missions/", "kind": "search_snippet"}],
            query_citris: [{"url": "https://www.crunchbase.com/organization/citris"}],
        })
        state = {"found": [jpl, citris], "gaps": []}
        list(find_websites(state, sources))
        self.assertEqual(jpl["website"], "https://www.jpl.nasa.gov/")
        self.assertEqual(jpl["sources"][-1]["supports"], "official website")
        self.assertNotIn("website", citris)
        self.assertIn("CITRIS and the Banatao Institute: no official website found.", state["gaps"])
        # A second pass (a follow-up) does not pay for the same searches again.
        list(find_websites(state, sources))
        self.assertEqual(sources.queries, [query_jpl, query_citris])

    def test_only_selected_organizations_without_a_website_are_searched(self):
        state = {"gaps": [], "found": [
            actor("Has Site Lab", website="https://hassitelab.org/"),
            actor("Left Out Lab", _selected=False),
            {"_entity_type": "event", "name": "Water Summit"},
            *[actor(f"Lab Number{i}") for i in range(WEBSITE_CHECKS + 3)],
        ]}
        sources = FakeSources({})
        list(find_websites(state, sources))
        self.assertEqual(len(sources.queries), WEBSITE_CHECKS)
        self.assertTrue(all("Has Site" not in q and "Left Out" not in q for q in sources.queries))


if __name__ == "__main__":
    unittest.main()
