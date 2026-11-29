"""A card's sources (29 Nov 2026): a page cited must be about the organization, and
an article is listed once. Offline, no API credits; the cases are the Florida map
of 28 Nov 2026."""
import unittest

from src.map_agent.dedup import _merge_pair, unique_sources
from src.map_agent.research import _sources_about_it, names_the_organization

FIPR = {"name": "Florida Industrial and Phosphate Research Institute (FIPR Institute)",
        "other_names": "FIPR; Florida Institute of Phosphate Research"}
POLY = {"name": "Florida Polytechnic University", "other_names": "Florida Poly"}
RINALDI = ("Phil L. Rinaldi - Wikipedia. In 1988, Rinaldi and his partners conducted a $260 million "
           "buyout of W.R. Grace's phosphate business based in Polk County, Florida. Piney Point's two "
           "phosphogypsum stacks are 50 to 70 feet high.\nReferences\n↑ \"Chemical Processing of "
           "Phosphate\". fipr.floridapoly.edu. ↑ \"Phosphogypsum and the EPA Ban\". FIPR Institute.")
LAB = {"name": "UC Merced - AI-Powered Irrigation Project (Du, Khan, Campbell)"}
LAB_PAGE = ("AI-powered irrigation system offers opportunities for communications as well as farming. "
            "UC Merced professor Wan Du and hydrologist Safeeq Khan tested the irrigation controller.")


class NamesTheOrganizationTests(unittest.TestCase):
    def test_a_page_naming_it_only_in_its_references_is_not_about_it(self):
        self.assertFalse(names_the_organization(RINALDI, FIPR))
        self.assertFalse(names_the_organization(RINALDI, POLY))

    def test_its_name_another_name_or_an_acronym_counts(self):
        self.assertTrue(names_the_organization("The FIPR Institute studies phosphogypsum.", FIPR))
        self.assertTrue(names_the_organization("Research at Florida Poly in Lakeland.", POLY))
        self.assertTrue(names_the_organization(
            "About the UC Berkeley Center for Next Generation Food Systems and its members.",
            {"name": "UC Berkeley Center for Next Generation Food Systems"}))

    def test_most_of_a_composed_names_words_count(self):
        # The AI composes names like this; the page says "UC Merced", "irrigation", "Khan".
        self.assertTrue(names_the_organization(LAB_PAGE, LAB))

    def test_only_pages_are_judged_and_a_card_with_none_left_is_dropped(self):
        available = {"https://en.wikipedia.org/wiki/Phil_L._Rinaldi": {"kind": "page", "text": RINALDI},
                     "https://fipr.floridapoly.edu/": {"kind": "search_snippet", "text": "core research areas"}}
        card = {**FIPR, "sources": [{"url": "https://en.wikipedia.org/wiki/Phil_L._Rinaldi"},
                                    {"url": "https://fipr.floridapoly.edu/"}]}
        self.assertTrue(_sources_about_it(card, available))
        self.assertEqual([s["url"] for s in card["sources"]], ["https://fipr.floridapoly.edu/"])
        only_wrong = {**POLY, "sources": [{"url": "https://en.wikipedia.org/wiki/Phil_L._Rinaldi"}]}
        self.assertFalse(_sources_about_it(only_wrong, available))


class UniqueSourcesTests(unittest.TestCase):
    def test_one_line_per_article_keeping_what_each_supported(self):
        sources = [
            {"url": "https://www.yahoo.com/lifestyle/florida-fertilizer-industry-funds-research-160312301.html",
             "supports": "funding"},
            {"url": "https://autos.yahoo.com/florida-fertilizer-industry-funds-research-160312301.html",
             "supports": "laws"},
            {"url": "https://news.yahoo.com/era-florida-phosphates-rare-earth-110000179.html", "supports": "rare earths"},
            {"url": "https://floridapoly.edu/research/institutes/fipr/", "supports": "description",
             "evidence_type": "search_snippet"},
            {"url": "https://floridapoly.edu/research/institutes/fipr/", "supports": "research focus",
             "evidence_type": "page"},
        ]
        out = unique_sources(sources)
        self.assertEqual(len(out), 3)
        self.assertEqual(out[0]["supports"], "funding; laws")
        self.assertEqual(out[2]["supports"], "description; research focus")
        self.assertEqual(out[2]["evidence_type"], "page")

    def test_short_paths_on_one_site_stay_separate(self):
        out = unique_sources([{"url": "https://fipr.floridapoly.edu/"},
                              {"url": "https://fipr.floridapoly.edu/services/index.php"},
                              {"url": "https://floridapoly.edu/"}])
        self.assertEqual(len(out), 3)

    def test_merging_two_finds_of_one_organization_keeps_one_line_per_article(self):
        url = "https://floridapoly.edu/research/institutes/fipr/"
        merged = _merge_pair({**FIPR, "sources": [{"url": url, "supports": "description"}]},
                        {**FIPR, "sources": [{"url": url, "supports": "research focus"}]})
        self.assertEqual(len(merged["sources"]), 1)


if __name__ == "__main__":
    unittest.main()
