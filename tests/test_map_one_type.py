"""One search looks for one type (29 Nov 2026): an organization map carries no
people, and its summary offers the experts as the next search.

Offline, no API credits. The wording is that of the map 3 runs of 28-29 Nov 2026."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.map_agent.entity_schemas import submit_entities_tool
from src.map_agent.planner import honest_summary
from src.map_agent.research import extract

PAGE = "https://www.universityofcalifornia.edu/news/ai-powered-irrigation"
REQUEST = [{"role": "user", "content": "Map startups, university labs and research institutes in "
            "California applying AI to agriculture, and the lead experts at each."}]


class OrganizationPeopleTests(unittest.TestCase):
    def test_the_organization_schema_has_no_people(self):
        props = submit_entities_tool("actor")["input_schema"]["properties"]["entities"]["items"]["properties"]
        self.assertNotIn("people", props)

    def test_people_the_ai_still_returns_on_an_organization_are_dropped(self):
        lab = {"name": "Wan Du Lab", "sources": [{"url": PAGE, "supports": "Lab and its work"}],
               "people": [{"full_name": "Wan Du", "organization_name": "Wan Du Lab",
                           "sources": [{"url": PAGE, "supports": "Leads the lab"}]}]}
        response = SimpleNamespace(stop_reason="tool_use", content=[
            SimpleNamespace(type="tool_use", name="submit_entities", input={"entities": [lab]})])
        with patch("src.map_agent.research.paid_message", return_value=response):
            rows, _ = extract(Mock(), "AI irrigation labs in California", {"query": "q", "entity_type": "actor"},
                              [{"url": PAGE, "text": "Professor Wan Du leads the lab."}], client=Mock())
        self.assertEqual(rows[0]["name"], "Wan Du Lab")
        self.assertEqual(rows[0]["people"], [])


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
