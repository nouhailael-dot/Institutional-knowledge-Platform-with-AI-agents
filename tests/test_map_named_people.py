"""People on an organization map, and what its summary promises (29 Nov 2026).

Offline, no API credits. The names are those of the map 3 runs of 28-29 Nov 2026."""
import unittest

from src.map_agent.planner import honest_summary
from src.map_agent.research import _named_people, _same_organization

LAB = "UC Merced Computer Science and Engineering - Wan Du Lab"
PAGE = "https://www.universityofcalifornia.edu/news/ai-powered-irrigation"
OTHER = "https://ucanr.edu/blog/ai-irrigation"
AVAILABLE = {
    PAGE: {"kind": "page", "text": "Professor Wan Du and hydrologist Safeeq Khan tested the system."},
    OTHER: {"kind": "search_snippet", "text": "An almond orchard trial in Merced County."},
}
REQUEST = [{"role": "user", "content": "Map startups, university labs and research institutes in "
            "California applying AI to agriculture, and the lead experts at each."}]


def person(name, org, sources=None):
    return {"full_name": name, "organization_name": org, "sources": sources or []}


class SameOrganizationTests(unittest.TestCase):
    def test_the_map_3_names(self):
        cases = [
            ("UC Merced", LAB, True),
            ("AIFS / UC Davis", "AI Institute for Next Generation Food Systems (AIFS)", True),
            ("UC Berkeley Center for Next Generation Food Systems",
             "UC Berkeley Center for Next Generation Food Systems", True),
            ("Bren School of Environmental Science & Management, UC Santa Barbara",
             "Marine Science Institute (UC Santa Barbara)", False),
            ("UC", "UC Merced Lab", False),
            ("Stanford University", LAB, False),
            ("", LAB, False),
        ]
        for affiliation, card, same in cases:
            with self.subTest(affiliation=affiliation):
                self.assertEqual(_same_organization(affiliation, card), same)


class NamedPeopleTests(unittest.TestCase):
    def entity(self, *people):
        return {"name": LAB, "sources": [{"url": OTHER}, {"url": PAGE}], "people": list(people)}

    def test_a_person_without_a_source_is_kept_when_the_cards_page_names_them(self):
        kept = _named_people(self.entity(person("Wan Du", "UC Merced")), AVAILABLE)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["sources"][0]["url"], PAGE)
        self.assertEqual(kept[0]["organization_name"], LAB)

    def test_a_person_no_page_names_is_left_out(self):
        self.assertEqual(_named_people(self.entity(person("Joshua Viers", "UC Merced")), AVAILABLE), [])

    def test_initials_another_organization_and_an_invented_source_are_left_out(self):
        people = [person("B. Bailey", LAB),
                  person("Safeeq Khan", "Stanford University"),
                  person("Wan Du", "UC Merced", [{"url": "https://invented.example/du"}])]
        kept = _named_people(self.entity(*people), AVAILABLE)
        # The invented source is dropped; the card's own page still names Wan Du.
        self.assertEqual([p["full_name"] for p in kept], ["Wan Du"])
        self.assertEqual(kept[0]["sources"][0]["url"], PAGE)

    def test_a_persons_own_supplied_source_is_kept(self):
        kept = _named_people(self.entity(person("Safeeq Khan", "UC Merced", [{"url": OTHER, "supports": "x"}])),
                             AVAILABLE)
        self.assertEqual(kept[0]["sources"][0]["url"], OTHER)


class HonestSummaryTests(unittest.TestCase):
    def test_an_organization_search_does_not_promise_the_experts(self):
        said = ("I'll look for university labs and AI-focused startups in California. "
                "Then I'll find the leading researchers and founders at each.")
        self.assertEqual(honest_summary(said, "organizations", REQUEST),
                         "I'll look for university labs and AI-focused startups in California. "
                         "Once these are in, I can look for the experts.")

    def test_the_experts_are_offered_when_the_summary_forgot_them(self):
        self.assertEqual(honest_summary("I'll look for labs in California.", "organizations", REQUEST),
                         "I'll look for labs in California. Once these are in, I can look for the experts.")

    def test_experts_and_events(self):
        asked = [{"role": "user", "content": "Research centers, experts and upcoming events on water in Texas"}]
        self.assertTrue(honest_summary("I'll look for centers.", "organizations", asked)
                        .endswith("I can look for the experts and the upcoming events."))

    def test_nothing_changes_when_nothing_else_was_asked_or_it_was_already_searched(self):
        self.assertEqual(honest_summary("I'll look for labs.", "organizations",
                                        [{"role": "user", "content": "Map labs in Texas"}]), "I'll look for labs.")
        self.assertEqual(honest_summary("I'll look for labs.", "organizations", REQUEST,
                                        ["organizations", "people"]), "I'll look for labs.")
        self.assertEqual(honest_summary("I'll look for the experts.", "people", REQUEST),
                         "I'll look for the experts.")


if __name__ == "__main__":
    unittest.main()
