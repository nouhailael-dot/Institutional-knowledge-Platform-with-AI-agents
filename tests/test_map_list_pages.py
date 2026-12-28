"""Organizations named on list pages are read on their own sites (16 Dec 2026): the
Massachusetts map's employer tables named 91 companies and the map kept 6, each citing
only the table. Offline; no API credits."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from src.map_agent.leads import is_list_page, lead_website
from src.map_agent.research import build_controlled_map
from src.map_agent.run_store import RunContext, RunStore
from src.map_agent.search_backend import ResearchSources


class Block(SimpleNamespace):
    def model_dump(self, **kwargs):
        return vars(self)


LIST = "https://lists.example.org/top-ai-biotech-companies-massachusetts"
ACME = "https://acmebio.com/"
NOVA = "https://novagenomics.com/"
PAGES = {
    LIST: "Top AI biotech companies in Massachusetts\nAcme Bio, Cambridge: AI protein design.\n"
          "Nova Genomics, Boston: machine learning for genomics.\nFar Away AI, Texas: imaging.",
    ACME: "Acme Bio designs therapeutic proteins with generative AI in Cambridge, Massachusetts.",
    NOVA: "Nova Genomics builds machine learning models for genomics in Boston, Massachusetts.",
}


class ListPageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = RunStore(Path(temp.name) / "runs.sqlite3")
        self.id = self.store.create("AI biotech in Massachusetts")
        self.store.claim(self.id, "running", "Research", ("draft",))
        self.run = RunContext(self.store, self.id)
        self.provider = Mock()
        self.provider.search.side_effect = self.search
        self.fetcher = Mock(side_effect=lambda url: {"url": url, "text": PAGES.get(url, ""), "kind": "page"})
        self.sources = ResearchSources(self.run, self.provider, self.fetcher)
        self.client = Mock()
        self.client.with_options.return_value = self.client
        self.client.messages.count_tokens.return_value = SimpleNamespace(input_tokens=100)
        self.client.messages.create.side_effect = self.response
        self.plan = {"tasks": [{"entity_type": "actor", "query": "AI biotech companies Massachusetts"}]}

    def search(self, query, links_only=False):
        if "official website" in query:                       # Nova Genomics: no link on the list
            return [{"url": "https://www.linkedin.com/company/nova-genomics", "kind": "search_snippet"},
                     {"url": NOVA + "about", "kind": "search_snippet"}]
        return [{"url": LIST, "title": "Top AI biotech companies in Massachusetts",
                 "text": "A list", "kind": "search_snippet"}]

    def response(self, **kwargs):
        tool = kwargs["tools"][0]["name"]
        if tool == "submit_names":
            names = [{"name": "Acme Bio", "line": "Cambridge: AI protein design.", "link": ACME},
                     {"name": "Nova Genomics", "line": "Boston: machine learning for genomics.", "link": ""}]
            return SimpleNamespace(id="names", stop_reason="tool_use", usage=Block(input_tokens=100, output_tokens=20),
                                   content=[Block(type="tool_use", name="submit_names", input={"organizations": names})])
        data = json.loads(kwargs["messages"][0]["content"])
        urls = [s["url"] for s in data["sources"]]
        entities = [{"name": n, "description": PAGES[u], "sources": [{"url": u, "supports": "identity"}],
                     "category_and_type": "Startup / Emerging Technology Company — Independent"}
                    for n, u in (("Acme Bio", ACME), ("Nova Genomics", NOVA)) if u in urls]
        return SimpleNamespace(id="x", stop_reason="tool_use", usage=Block(input_tokens=100, output_tokens=20),
                               content=[Block(type="tool_use", name="submit_entities", input={"entities": entities})])

    def test_a_list_page_is_told_by_its_title_or_address(self):
        self.assertTrue(is_list_page({"url": LIST, "text": "x", "kind": "page", "title": ""}))
        self.assertTrue(is_list_page({"url": "https://b.org/employer-table-us/MA", "text": "x", "kind": "page",
                                      "title": "Massachusetts Employers"}))
        self.assertFalse(is_list_page({"url": "https://www.broadinstitute.org/", "text": "x", "kind": "page",
                                       "title": "Broad Institute"}))
        self.assertFalse(is_list_page({"url": LIST, "text": "", "kind": "search_snippet"}))   # not read

    def test_names_on_a_list_page_become_cards_from_their_own_sites(self):
        result = build_controlled_map("AI biotech in Massachusetts", self.plan, self.run, self.sources, self.client)
        cards = {a["name"]: a for a in result["entities"]["actor"]}
        self.assertEqual(set(cards), {"Acme Bio", "Nova Genomics"})
        self.assertEqual(cards["Acme Bio"]["website"], ACME)                       # the list's link
        self.assertEqual(cards["Nova Genomics"]["website"], NOVA)                  # found by one search
        self.assertNotIn(LIST, [s["url"] for s in cards["Acme Bio"]["sources"]])  # built from its own site
        searches = [c.args[0] for c in self.provider.search.call_args_list]
        self.assertEqual(sum("official website" in q for q in searches), 1)       # only Nova needed one

    def test_a_site_that_does_not_name_it_is_not_its_website(self):
        sources = Mock()
        sources.page.return_value = {"url": ACME, "text": "Welcome to an unrelated shop.", "kind": "page"}
        site, page = lead_website({"name": "Acme Bio", "link": ACME, "list_url": LIST}, sources)
        self.assertIsNone(site)


if __name__ == "__main__":
    unittest.main()
