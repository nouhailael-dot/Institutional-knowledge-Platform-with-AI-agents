"""The Deep Pull reader: selected Deep boxes, read and checked like the Light Pull."""

from __future__ import annotations

from datetime import UTC, datetime

from agents.collection.deep_pull import DEEP_FIELDS, DeepPullRequest, validate_deep_request
from agents.collection.deep_pull_reader import (
    DEEP_FIELD_CRITERIA,
    MAX_DEEP_FIELDS,
    DeepPullReader,
    deep_schema,
    select_fields,
)
from agents.discovery.sources.base import FetchedDoc

NOW = datetime(2026, 10, 26, tzinfo=UTC)
HOME = ('<html><head><title>The Water Council</title></head><body>'
        '<a href="/about-us/">About</a><a href="/working-groups/">Working groups</a>'
        '<p>The Water Council connects 150 members in Milwaukee, Wisconsin.</p></body></html>')
ABOUT = '<p>The Water Council publishes the Water Technology Report 2026 every spring.</p>'
GROUPS = '<p>Its Smart Water Working Group sets data standards for utilities.</p>'
PAGES = {
    "https://thewatercouncil.com/": HOME,
    "https://thewatercouncil.com/about-us/": ABOUT,
    "https://thewatercouncil.com/working-groups/": GROUPS,
}
ABOUT_URL = "https://thewatercouncil.com/about-us/"
GROUPS_URL = "https://thewatercouncil.com/working-groups/"


def _fetch(url):
    if url not in PAGES:
        raise RuntimeError(f"not found: {url}")
    return FetchedDoc.from_content(url=url, content=PAGES[url], content_type="text/html")


class Model:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        return self.answers


def test_every_deep_box_has_a_written_criterion():
    keys = {k for fields in DEEP_FIELDS.values() for k in fields}
    assert keys == set(DEEP_FIELD_CRITERIA)
    assert all(text.strip() for text in DEEP_FIELD_CRITERIA.values())


def test_selection_is_never_exhaustive_and_takes_empty_boxes_first():
    for category, schema in DEEP_FIELDS.items():
        chosen = select_fields(category, {})
        assert 0 < len(chosen) <= MAX_DEEP_FIELDS and len(chosen) < len(schema)
        # What the Phase 10 writer accepts.
        validate_deep_request(DeepPullRequest(
            actor_id="11111111-1111-1111-1111-111111111111",
            topic_id="22222222-2222-2222-2222-222222222222", actor_category=category,
            selected_fields=tuple(chosen), requested_by="test",
            request_id="33333333-3333-3333-3333-333333333333"))
    filled = {"relevant_products": {"collection_state": "found", "retrieved_at": "2026-10-01"}}
    chosen = select_fields("company", filled)
    assert "relevant_products" not in chosen
    # A box a person asks for comes first, recorded or not; unknown ones are ignored.
    assert select_fields("company", filled, wanted=["relevant_products", "nope"])[0] \
        == "relevant_products"
    assert select_fields("no_such_category", {}) == [] and deep_schema(None) == []


def test_the_deep_reader_asks_only_the_selected_boxes_and_checks_every_quote():
    model = Model({
        "working_groups_standards": {
            "stated": True, "page": GROUPS_URL, "value": "Smart Water Working Group (data "
            "standards for utilities)",
            "quotes": ["Its Smart Water Working Group sets data standards for utilities."]},
        # Invented: the quote is on no page.
        "key_reports": {"stated": True, "page": ABOUT_URL, "value": "Global Water Atlas 2025",
                        "quotes": ["publishes the Global Water Atlas 2025"]},
    })
    fields = ["working_groups_standards", "key_reports"]
    read = DeepPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", topic_terms=["Water technology"],
        read_at=NOW, fields=fields)
    call = model.calls[0]
    assert call["tool_name"] == "fill_deep_pull_boxes"
    assert "Deep Pull" in call["system"] and "selected" in call["system"]
    assert call["input_schema"]["required"] == fields
    assert call["input_schema"]["properties"]["key_reports"]["description"].startswith(
        DEEP_FIELD_CRITERIA["key_reports"])
    assert set(read.evidence) == set(fields)
    assert read.evidence["working_groups_standards"]["collection_state"] == "found"
    assert read.evidence["key_reports"]["collection_state"] == "not_found"
    assert "not on the page" in read.rejected["key_reports"]
    assert len(read.pages) <= 3


# ---- 7 Dec 2026: a Deep Pull searches for the Deep boxes its own pages leave missing.

REPORT = "https://waterinnovation.example/news/water-council-technology-report"


class _Hit:
    def __init__(self, url):
        self.url = url


class _Reads:
    """Answers in turn: the own pages first, then each follow-up or search."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        return self.answers[min(len(self.calls), len(self.answers)) - 1]


def _searching(tmp_path, hits, searches):
    from agents.collection.site_access import BlockedSites, Fallback

    def search(query):
        searches.append(query)
        return [_Hit(u) for u in hits]
    return Fallback(blocked=BlockedSites(tmp_path / "blocked.json"), search=search, max_searches=1)


def test_every_deep_box_has_page_words_and_web_searches():
    from agents.collection.deep_pull_reader import DEEP_FIELD_SEARCHES, DEEP_PAGE_HINTS

    keys = {k for fields in DEEP_FIELDS.values() for k in fields}
    assert set(DEEP_PAGE_HINTS) == keys and set(DEEP_FIELD_SEARCHES) == keys
    for key, queries in DEEP_FIELD_SEARCHES.items():
        assert len(queries) >= 2 and all("{name}" in q for q in queries), key
        # Only the placeholders the reader fills.
        for q in queries:
            q.format(name='"X"', topic="water", year=2026, last_year=2025)
    reader = DeepPullReader
    assert reader.seek_all_missing and not reader.use_registries
    assert reader.evidence_searches is DEEP_FIELD_SEARCHES
    assert reader.box_page_hints is DEEP_PAGE_HINTS


def test_a_deep_box_its_own_pages_do_not_state_is_searched_for_and_checked(tmp_path, monkeypatch):
    monkeypatch.setitem(PAGES, REPORT, (
        "<p>The Water Council released its Water Technology Report 2026 on utility data. "
        '<a href="https://thewatercouncil.com">The Water Council</a></p>'))
    searches: list[str] = []
    found = {"key_reports": {
        "stated": True, "page": REPORT, "value": "Water Technology Report 2026",
        "quotes": ["The Water Council released its Water Technology Report 2026"]}}
    # Its own pages are silent (and it has no further page); the search's page states it.
    model = _Reads({"key_reports": {"stated": False}}, found)
    read = DeepPullReader(model, _fetch, fallback=_searching(tmp_path, [REPORT], searches)).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", topic_terms=["Water technology"],
        read_at=NOW, fields=["key_reports"])
    assert searches and searches[0] == '"The Water Council" Water technology report 2026'
    box = read.evidence["key_reports"]
    assert box["collection_state"] == "found" and box["source_url"] == REPORT
    assert box["source_type"] == "third_party" and REPORT in read.pages
    # Every call answers the Deep box with the Deep instructions.
    assert all(c["tool_name"] == "fill_deep_pull_boxes" for c in model.calls)
    assert [step["step"] for step in read.followups] == ["own_site", "search"]
    assert read.followups[-1]["found"] == ["key_reports"]


def test_a_deep_box_no_page_states_stays_not_found_after_its_searches(tmp_path, monkeypatch):
    other = "https://example.org/water-reports"
    monkeypatch.setitem(PAGES, other, "<p>Milwaukee Water Works published a 2026 report.</p>")
    searches: list[str] = []
    model = _Reads({"key_reports": {"stated": False}})
    read = DeepPullReader(model, _fetch, fallback=_searching(tmp_path, [other], searches)).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", topic_terms=["Water technology"],
        read_at=NOW, fields=["key_reports"])
    # Both of its searches are made; a page not naming it is never read for it.
    assert len(searches) == 2
    assert read.evidence["key_reports"]["collection_state"] == "not_found"
    assert other not in read.pages
