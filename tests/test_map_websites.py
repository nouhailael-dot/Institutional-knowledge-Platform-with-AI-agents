"""An organization's website is its own (29 Nov 2026); offline, no API credits.

The cases are the cards of the three test maps of 28 Nov 2026."""
import unittest
from unittest.mock import Mock

from src.map_agent.actor_profile import normalize_actor_profile, website_matches
from src.map_agent.research import WEBSITE_CHECKS, find_websites, website_query
from src.map_agent.run_store import BudgetStopped
from src.map_agent.search_backend import ResearchSources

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

    def test_another_name_or_the_names_words_spelled_together_count(self):
        self.assertTrue(website_matches("https://floridapoly.edu/",
                                        {"name": "Florida Polytechnic University", "other_names": "Florida Poly"}))
        # Florida map of 29 Nov 2026: the card had no other name; the address spells it.
        self.assertTrue(website_matches("https://floridapoly.edu/", {"name": "Florida Polytechnic University"}))
        self.assertFalse(website_matches("https://floridatoday.com/", {"name": "Florida Polytechnic University"}))
        self.assertFalse(website_matches("https://researchcenter.org/", {"name": "Research Center for Water"}))

    def test_a_common_word_or_a_state_is_not_a_match(self):
        self.assertFalse(website_matches("https://waterdaily.com/x", {"name": "Water Research Center"}))
        self.assertFalse(website_matches("https://californiaagnews.com/x", {"name": "California AgTech Lab"}))
        self.assertFalse(website_matches("https://aiweekly.co/x", {"name": "AI Farming Lab"}))

    def test_a_unit_needs_a_word_of_its_own_not_its_universitys(self):
        # Map 3 of 29 Nov 2026: the Wan Du Lab got VISTA, another UC Merced institute.
        cases = [
            ("UC Merced Computer Science and Engineering (Wan Du Lab)", "https://vista.ucmerced.edu/", False),
            ("UC Riverside - AI-Driven Irrigation Mapping Research", "https://engr.ucr.edu/", False),
            ("Marine Science Institute (UC Santa Barbara)", "https://www.ucsb.edu/", False),
            ("Marine Science Institute (UC Santa Barbara)", "https://msi.ucsb.edu/", True),
            ("Digital Agriculture Laboratory (UC Davis)", "https://digitalag.ucdavis.edu/", True),
            ("Plant AI and Biophysics Lab (UC Davis)", "https://plant-ai-biophysics-lab.github.io/", True),
            # The university itself keeps its own words.
            ("University of California, Davis", "https://www.ucdavis.edu/", True),
            ("University of California, Merced", "https://www.ucmerced.edu/", True),
        ]
        for name, url, own in cases:
            with self.subTest(name=name, url=url):
                self.assertEqual(website_matches(url, {"name": name}), own)
        lab = {"name": "Resnick Center for Agricultural Innovation",
               "actor_relationships": [{"relationship": "unit of", "organization_name": "University of California, Davis"}]}
        self.assertTrue(website_matches("https://resnickcenter.ucdavis.edu/", lab))
        self.assertFalse(website_matches("https://www.ucdavis.edu/", lab))

    def test_a_one_word_name_must_be_the_address_or_nearly(self):
        # Map 3 of 29 Nov 2026: Verdi got verdichorus.org, a choir.
        cases = [
            ("Verdi", "https://www.verdichorus.org/", False),
            ("Verdi", "https://verdiag.com/", True),
            ("Arable", "https://www.arable.com/", True),
            ("Arable", "https://getarable.com/", True),
            ("Arable", "https://arablelandtrust.org/", False),
            ("Orchard", "https://orchard.ai/", True),
            ("Orchard", "https://orchardsupply.com/", False),
            ("Novaphos Inc.", "https://novaphos.com/", True),
            ("Mosaic Company", "https://mosaicco.com/", True),
            # Longer names keep the wider rule.
            ("Resnick Center for Agricultural Innovation", "https://resnickcenter.ucdavis.edu/", True),
        ]
        for name, url, own in cases:
            with self.subTest(name=name, url=url):
                self.assertEqual(website_matches(url, {"name": name}), own)

    def test_a_us_organization_does_not_get_another_countrys_site(self):
        # Map 3 of 29 Nov 2026: Agrisense Technologies (California) got agrisensehub.in.
        cases = [
            ({"name": "Agrisense Technologies", "country": "USA"}, "https://www.agrisensehub.in/", False),
            ({"name": "Agrisense Technologies"}, "https://www.agrisensehub.in/", False),
            ({"name": "Agrisense Technologies", "country": "India"}, "https://www.agrisensehub.in/", True),
            ({"name": "Ceres Imaging", "country": "USA"}, "https://ceres.ai/", True),
            ({"name": "AgWaterAI", "country": "USA"}, "https://agwaterai.io/", True),
        ]
        for entity, url, own in cases:
            with self.subTest(entity=entity, url=url):
                self.assertEqual(website_matches(url, entity), own)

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
        skip = " -site:crunchbase.com -site:linkedin.com -site:pitchbook.com -site:zoominfo.com -site:cbinsights.com"
        self.assertEqual(query_jpl, "Jet Propulsion Laboratory (JPL) official website Pasadena, California" + skip)
        # A startup's focus replaces the place (Arable, Blue River, Phytech); for others the
        # focus turned it into a topic search (Nutrien, Florida map of 29 Nov 2026).
        arable = actor("Arable", location_city="San Francisco", state="California",
                       actor_type="Startup / Emerging Technology Company",
                       primary_technical_focus="In-field sensing and agronomic data analytics.")
        self.assertEqual(website_query(arable), "Arable official website In-field sensing and agronomic" + skip)
        nutrien = actor("Nutrien", state="Florida", actor_type="Company / Corporate Organization",
                        primary_technical_focus="Phosphate mining and processing")
        self.assertEqual(website_query(nutrien), "Nutrien official website Florida" + skip)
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

    def test_a_page_the_card_already_cites_on_its_own_site_needs_no_search(self):
        center = actor("Resnick Center for Agricultural Innovation",
                       sources=[{"url": "https://www.ucdavis.edu/news/ai"},
                                {"url": "https://resnickcenter.ucdavis.edu/research/water"}])
        sources = FakeSources({})
        list(find_websites({"found": [center], "gaps": []}, sources))
        self.assertEqual(center["website"], "https://resnickcenter.ucdavis.edu/")
        self.assertEqual(sources.queries, [])

    def test_the_website_search_is_links_only_and_falls_back_if_refused(self):
        run = Mock()
        provider = Mock(tracked=True)
        provider.search.side_effect = [RuntimeError("model refused"), [{"url": "https://www.jpl.nasa.gov/"}]]
        hits = ResearchSources(run, provider).website_search("JPL official website")
        self.assertEqual(hits, [{"url": "https://www.jpl.nasa.gov/"}])
        self.assertEqual(provider.search.call_args_list[0].kwargs, {"links_only": True})
        self.assertEqual(provider.search.call_args_list[1].kwargs, {})
        # A budget stop is never retried with the dearer search.
        provider.search.side_effect = BudgetStopped("No allowance")
        with self.assertRaises(BudgetStopped):
            ResearchSources(run, provider).website_search("JPL official website")
        self.assertEqual(provider.search.call_count, 3)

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
