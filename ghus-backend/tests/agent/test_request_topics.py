"""A one-line request is searched for what such organizations work on (16 Dec 2026).

"Startups and Companies working on battery sustainability and production for electrical
cars" brought two companies: its searches were the title's word chunks with "funding
award" and "programs" added, which found news of government grants and lists of names.
"""
from types import SimpleNamespace

from agents.collection.directory_request_runner import _queries, _why_it_matches, run_stop
from agents.discovery.search.discovery_request import (
    COMPANY_SUFFIXES, DiscoveryRequest, request_actor_queries)
from agents.discovery.search.phase2 import _with_list_pages
from agents.discovery.search.request_topics import clean_topics, with_planned_topics

TITLE = ("Startups and Companies working on battery sustainability and production "
         "for electrical cars")
ENERGY = [{"code": "ENERGY", "name": "Energy"}]
PLANNED = ["lithium-ion battery recycling", "EV battery cell manufacturing",
           "cathode materials", "solid-state batteries", "battery second life"]


class Client:
    def __init__(self, topics=PLANNED, error=None):
        self.topics, self.error, self.calls = topics, error, []

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {"topics": self.topics}


def request(**kw):
    return DiscoveryRequest(subscription_id="r", title=TITLE, sector_codes=("ENERGY",), **kw)


def test_the_request_is_searched_for_the_subjects_such_organizations_name():
    stats = {}
    client = Client()
    planned = with_planned_topics(request(), client, stats=stats)
    assert planned.focus_terms == tuple(PLANNED)
    assert stats["request_topics_planned"] == PLANNED
    assert TITLE in client.calls[0]["user"]
    queries, _ = request_actor_queries(planned, ENERGY)
    for topic in PLANNED:
        assert any(topic in q for q in queries), (topic, queries)
    # The page check judges each page against the same subjects.
    assert planned.scoring_context()["topics"] == PLANNED


def test_topics_a_person_gave_are_kept_and_no_call_is_made():
    client = Client()
    asked = request(focus_terms=("sodium-ion batteries",))
    assert with_planned_topics(asked, client) is asked
    assert client.calls == []


def test_a_failed_or_thin_answer_leaves_the_request_as_it_was():
    stats = {}
    assert with_planned_topics(request(), Client(error=RuntimeError("down")), stats=stats) == request()
    assert "down" in stats["request_topics_error"]
    assert with_planned_topics(request(), Client(topics=["batteries"])) == request()


def test_only_organization_requests_are_planned():
    client = Client()
    events = DiscoveryRequest(subscription_id="r", title=TITLE, sector_codes=("ENERGY",),
                              entity="event")
    assert with_planned_topics(events, client) is events
    assert client.calls == []


def test_kinds_places_and_sentences_are_not_topics():
    assert clean_topics(["Startups", "United States", '"cathode materials"', "cathode materials",
                         "a very long sentence about everything these companies might do"]) == (
        "cathode materials",)


def test_company_searches_ask_for_what_companies_make_not_grants():
    queries, plan = request_actor_queries(with_planned_topics(request(), Client()), ENERGY,
                                          max_queries=16)
    every = queries + list(plan["use_case_queries"])
    assert not any("funding award" in q or "programs" in q for q in every)
    assert all(any(suffix in q for suffix in COMPANY_SUFFIXES) for q in plan["use_case_queries"])
    assert not any("manufacturing manufacturing" in q for q in every)


class Source:
    def __init__(self, pages):
        self.pages, self.fetched = pages, []

    def fetch(self, url):
        self.fetched.append(url)
        if url not in self.pages:
            raise RuntimeError("403")
        return SimpleNamespace(content=self.pages[url], content_type="text/plain")


def candidate(url, reason):
    return SimpleNamespace(url=url, triage_reason=reason)


def test_a_list_page_is_read_for_the_names_it_lists():
    rows = [{"url": "https://news.example/a", "title": "News", "snippet": "s"},
            {"url": "https://list.example/top-80", "title": "Top 80 battery startups", "snippet": "s"},
            {"url": "https://list.example/gone", "title": "Top 10", "snippet": "kept"}]
    found = [candidate("https://news.example/a", "lead: news article"),
             candidate("https://list.example/top-80", "list: directory listing many startups"),
             candidate("https://list.example/gone", "list: ranking")]
    source = Source({"https://list.example/top-80": "Ascend Elements. Redwood Materials. Li-Cycle."})
    stats = {}
    out = _with_list_pages(rows, found, source, limit=3, stats=stats)
    assert out[0]["snippet"] == "Ascend Elements. Redwood Materials. Li-Cycle."
    assert {r["url"] for r in out[:2]} == {"https://list.example/top-80", "https://list.example/gone"}
    assert next(r for r in out if r["url"].endswith("gone"))["snippet"] == "kept"
    assert "https://news.example/a" not in source.fetched
    assert stats["actor_list_pages_read"] == 1
    assert _with_list_pages(rows, found, Source({}), limit=0, stats={}) == rows


def test_pages_that_could_not_be_read_are_a_note_not_a_stop():
    pages = {"status": "attention",
             "status_reason": "open-web actor fetch/rubric failures: 2 page(s)"}
    assert run_stop(pages) == (None, "open-web actor fetch/rubric failures: 2 page(s)")
    both = {"status": "attention", "status_reason":
            "max_usd_per_run cap hit: $3.01 of $3.00; open-web actor fetch/rubric failures: 1 page(s)"}
    assert run_stop(both) == ("max_usd_per_run cap hit: $3.01 of $3.00",
                              "open-web actor fetch/rubric failures: 1 page(s)")
    assert run_stop({"status": "succeeded"}) == (None, None)
    more = {"status": "attention", "status_reason": "request cap: 3 further candidate(s) held back beyond 1"}
    assert run_stop(more) == (None, "3 more found than the request's limit of 1")     # finished


def test_a_match_reason_is_what_the_page_shows_never_the_scoring():
    checks = {"requirements": [
        {"requirement": "Illinois", "met": "yes", "evidence": "Based in Urbana, Illinois"},
        {"requirement": "clean hydrogen", "met": "yes", "evidence": "enable a hydrogen economy"},
        {"requirement": "electrolysis", "met": "unclear", "evidence": "not stated"}]}
    assert _why_it_matches({"request_checks": checks}) == "Based in Urbana, Illinois; enable a hydrogen economy"
    assert _why_it_matches({"match_reason": "Runs a pilot.", "request_checks": checks}) == "Runs a pilot."
    assert _why_it_matches({}) is None


def test_the_searches_made_are_kept_whatever_their_shape():
    assert _queries({"actor": ["hydrogen Illinois", "electrolysis Illinois"], "event": []}) == [
        "hydrogen Illinois", "electrolysis Illinois"]
    assert _queries(["desalination California"]) == ["desalination California"]
    assert _queries(None) == []
