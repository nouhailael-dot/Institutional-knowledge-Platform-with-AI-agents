"""One naming rule for Explore and Map and for Monitor (page_reader.naming, 16 Dec 2026)."""
import unittest

from page_reader.naming import names_organization as names


class NamingTests(unittest.TestCase):
    def test_the_comparisons_false_stops_now_pass(self):
        # 15 Dec comparison: Monitor stopped on these three organizations.
        self.assertTrue(names("The ABWC advocates for Arizona agriculture.",
                              "Agribusiness & Water Council of Arizona", other_names=["ABWC"]))
        self.assertTrue(names("CAP delivers Colorado River water to central Arizona.",
                              "Central Arizona Water Conservation District",
                              other_names=["Central Arizona Project", "CAP"]))
        self.assertTrue(names("The Maricopa Agricultural Center hosts field days.",
                              "UA Maricopa Agricultural Center"))

    def test_full_name_parts_brackets_and_website(self):
        self.assertTrue(names("Agribusiness and Water Council of Arizona", "Agribusiness & Water Council of Arizona"))
        self.assertTrue(names("the Kyl Center for Water Policy at Morrison Institute",
                              "Arizona State University - Kyl Center for Water Policy"))
        self.assertTrue(names("FIPR studies phosphogypsum.", "Florida Industrial and Phosphate Research Institute (FIPR)"))
        self.assertTrue(names("Visit us", "Example Lab", website="https://www.example-lab.org/",
                              html='<a href="https://example-lab.org/about">About</a>'))

    def test_shared_words_or_lowercase_words_never_count(self):
        self.assertFalse(names("We work on water across the state.", "The Water Council"))
        self.assertFalse(names("Arizona State University research", "Example Water Lab"))
        self.assertFalse(names("a cap on spending", "Central Arizona Water Conservation District",
                               other_names=["CAP"]))           # an acronym only in capitals
        self.assertFalse(names("UA students", "UA Maricopa Agricultural Center"))   # the prefix alone
        self.assertFalse(names("US farms", "Example", other_names=["US"]))           # a generic acronym

    def test_an_acronym_has_at_least_three_letters(self):
        # 16 Dec 2026 (Ismail): "EP" or "PG" in ordinary text never names an organization.
        self.assertFalse(names("EP guidance for farms", "Example Partners", other_names=["EP"]))
        self.assertFalse(names("PG levels rose", "Phospho Group (PG)"))
        self.assertTrue(names("PGR studies yields", "Phospho Group Research (PGR)"))


if __name__ == "__main__":
    unittest.main()
