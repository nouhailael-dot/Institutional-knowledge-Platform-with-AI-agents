"""Plan, fetch, read, check for events and people (GHUS, 7 Dec 2026)."""

from __future__ import annotations

import json
import re
from types import SimpleNamespace

from agents.collection import complete_update as cu
from agents.collection import record_pages as rp


def doc(url: str, html: str):
    return SimpleNamespace(url=url, content=html)


class Web:
    """A fetch over a fixed set of pages; anything else fails like a closed site."""

    def __init__(self, pages: dict[str, str]):
        self.pages, self.asked = pages, []

    def __call__(self, url: str):
        self.asked.append(url)
        key = url.rstrip("/")
        for known, html in self.pages.items():
            if known.rstrip("/") == key:
                return doc(url, html)
        raise RuntimeError("403 Forbidden")


class Model:
    """Answers identity with every page given, and each field from a fixed answer."""

    def __init__(self, answers: dict[str, dict], identity_status: str = "confirmed"):
        self.answers, self.status = answers, identity_status
        self.calls: list[dict] = []
        self.cost_meter = SimpleNamespace(spent_usd=0.0)

    def extract_with_tool(self, **kw):
        self.calls.append(kw)
        self.cost_meter.spent_usd += 0.01
        urls = re.findall(r"^PAGE (\S+)", (kw.get("cached_user") or "") + "\n" + kw["user"], re.M)
        if kw["tool_name"] == "identity":
            return {"status": self.status, "pages": urls, "reason": "same name and organizer"}
        asked = re.findall(r"^- (\w+): ", kw["user"].split("Current values")[0], re.M)
        out = {}
        for key in asked:
            answer = self.answers.get(key)
            if answer and answer.get("evidence") and answer["evidence"][0]["source_url"] in urls:
                out[key] = answer
            else:
                out[key] = {"state": "not_stated"}
        return out


def found(value, url, quote, **more):
    return {"state": "found", "value": value, "confidence": "high", "applies_to": "this_edition",
            "evidence": [{"source_url": url, "quote": quote}], **more}


# ------------------------------------------------------------ fetching

EVENT_HOME = """<html><head><title>2027 Example Energy Summit</title>
<script type="application/ld+json">{"@context": "https://schema.org", "@type": "Event",
 "name": "2027 Example Energy Summit", "startDate": "2027-04-26", "endDate": "2027-04-28",
 "location": {"@type": "Place", "name": "Gaylord Palms",
              "address": {"addressLocality": "Orlando", "addressRegion": "FL"}}}</script>
</head><body><h1>2027 Example Energy Summit</h1>
<a href="/register">Register</a> <a href="/about-the-summit">About</a>
<a href="/blog/old-post">Blog</a> <a href="https://other.org/x">Elsewhere</a>
<p>April 26-28, 2027 at Gaylord Palms, Orlando, FL.</p></body></html>"""
EVENT_ABOUT = ("<html><title>About</title><body><p>The Example Energy Summit is hosted by the "
               "Example Energy Agency.</p><p>It returns each year to Orlando.</p></body></html>")
EVENT_REGISTER = ("<html><title>Register</title><body><p>Register at "
                  "https://www.cvent.com/event/example-2027 by April 1, 2027.</p></body></html>")


def test_event_data_built_into_a_page_becomes_quotable_lines():
    lines = rp.structured_lines(EVENT_HOME)
    assert "Event startDate: 2027-04-26" in lines
    assert "Event location.name: Gaylord Palms" in lines
    page = rp.page_of(doc("https://summit.example/", EVENT_HOME), "own")
    assert page.text.startswith("Event data built into this page:")
    from agents.collection.light_pull_reader import quote_on_page
    assert quote_on_page("Event startDate: 2027-04-26", page.text)


def test_own_site_links_that_match_the_missing_fields_come_first():
    page = rp.page_of(doc("https://summit.example/", EVENT_HOME), "own")
    links = rp.site_links(page, ("register", "registration", "about"), set(), 6)
    assert links[:2] == ["https://summit.example/register", "https://summit.example/about-the-summit"]
    assert not any("other.org" in u or "blog" in u for u in links)


def test_a_search_result_names_the_record_by_its_key_words():
    assert rp.names_it("event", "2027 ARPA-E Energy Innovation Summit",
                       "ARPA-E Energy Innovation Summit | Home")
    assert not rp.names_it("event", "2027 ARPA-E Energy Innovation Summit", "Energy Summit 2027")
    assert rp.names_it("person", "Sarah Porter", "Sarah Porter - Kyl Center for Water Policy")
    assert not rp.names_it("person", "Sarah Porter", "Sarah Jones, water policy")


def test_a_persons_organization_site_is_found_by_one_search():
    hits = [{"url": "https://en.wikipedia.org/wiki/Arizona_State_University",
             "title": "Arizona State University - Wikipedia"},
            {"url": "https://www.asu.edu/", "title": "Arizona State University"}]
    site = rp.employer_site(lambda q, allowed_domains=None: hits, "Kyl Center for Water Policy, Arizona State University")
    assert site == "asu.edu"
    assert rp.employer_site(None, "x", known=["https://morrisoninstitute.asu.edu/"]) == "asu.edu"


def test_a_closed_site_is_read_from_its_archived_copy():
    snapshot = {"archived_snapshots": {"closest": {
        "available": True, "timestamp": "20261101120000",
        "url": "http://web.archive.org/web/20261101120000/https://rmi.org/"}}}
    web = Web({"https://archive.org/wayback/available?url=https%3A%2F%2Frmi.org%2F":
               json.dumps(snapshot)})
    copy = rp.archived_copy(web, "https://rmi.org/")
    assert copy == ("https://web.archive.org/web/20261101120000id_/https://rmi.org/", "2026-11-01")


def test_gather_reads_the_events_own_site_for_the_missing_fields():
    web = Web({"https://summit.example/": EVENT_HOME,
               "https://summit.example/register": EVENT_REGISTER,
               "https://summit.example/about-the-summit": EVENT_ABOUT})
    got = rp.gather("event", {}, fetch=web, search=None, own_urls=["https://summit.example/"],
                    hints=("register", "about"), searches=[], name="2027 Example Energy Summit")
    kinds = {p.url: p.kind for p in got.pages}
    assert kinds == {"https://summit.example/": "own", "https://summit.example/register": "own_site",
                     "https://summit.example/about-the-summit": "own_site"}
    assert "https://summit.example/blog/old-post" not in web.asked


# ------------------------------------------------------------ the planned reader

def event_reader(model, web, search=None):
    return cu.PlannedRecordReader(model, web, search=search)


def test_an_event_is_read_group_by_group_and_checked_against_its_definitions():
    web = Web({"https://summit.example/": EVENT_HOME,
               "https://summit.example/register": EVENT_REGISTER,
               "https://summit.example/about-the-summit": EVENT_ABOUT})
    home, about, reg = ("https://summit.example/", "https://summit.example/about-the-summit",
                        "https://summit.example/register")
    model = Model({
        "city": found("Orlando", home, "Event location.address.addressLocality: Orlando"),
        "venue": found("Gaylord Palms", home, "Event location.name: Gaylord Palms"),
        "organizer": found(["Example Energy Agency"], about,
                           "The Example Energy Summit is hosted by the Example Energy Agency."),
        # The title is not the organizer's statement that it is annual: weak.
        "recurring_pattern": found("Annual", home, "2027 Example Energy Summit"),
        "registration_url": found("https://www.cvent.com/event/example-2027", reg,
                                  "Register at https://www.cvent.com/event/example-2027 by April 1, 2027."),
    })
    payload = {"name": "2027 Example Energy Summit", "website": home}
    _done, report = cu.complete_record("event", payload, event_reader(model, web))
    rows = {r["field"]: r for r in report["fields"]}
    assert rows["city"]["action"] == cu.NEW and rows["venue"]["action"] == cu.NEW
    assert rows["organizer"]["action"] == cu.NEW
    # A ticketing platform's registration page counts when the official site links it.
    assert rows["registration_url"]["action"] == cu.NEW
    assert rows["recurring_pattern"]["action"] == cu.WEAK
    assert "role" in rows["recurring_pattern"]["note"] or "name" in rows["recurring_pattern"]["note"]
    assert "recurring_pattern" not in _done or not _done.get("recurring_pattern")
    # Identity once, then one question per field group, each with at most four pages.
    tools = [c["tool_name"] for c in model.calls]
    assert tools[0] == "identity" and tools.count("identity") == 1
    assert tools.count("record_fields") == 4
    for call in model.calls:
        assert call.get("cache_prefix") is True
        seen = (call.get("cached_user") or "") + "\n" + call["user"]
        assert len(re.findall(r"^PAGE ", seen, re.M)) <= cu.GROUP_PAGES
    # 14 Dec 2026: the pages every group reads are sent once, in the same block, first.
    groups = [c for c in model.calls if c["tool_name"] == "record_fields"]
    blocks = {c.get("cached_user") for c in groups}
    assert len(blocks) == 1
    shared = re.findall(r"^PAGE (\S+)", next(iter(blocks)) or "", re.M)
    for call in groups:
        assert not set(re.findall(r"^PAGE (\S+)", call["user"], re.M)) & set(shared)
    # The group tool is the same for every group, so its prompt is cached.
    schemas = {json.dumps(c["input_schema"], sort_keys=True) for c in model.calls
               if c["tool_name"] == "record_fields"}
    assert len(schemas) == 1
    assert report["grade"]["fields"]["recurring_pattern"]["grade"] == "weak"
    assert report["grade"]["fields"]["organizer"]["grade"] == "good"
    assert any(step["step"] == "own_site" for step in report["plan"])


def test_an_uncertain_identity_writes_nothing():
    web = Web({"https://summit.example/": EVENT_HOME})
    model = Model({"city": found("Orlando", "https://summit.example/",
                                 "Event location.address.addressLocality: Orlando")},
                  identity_status="uncertain")
    _done, report = cu.complete_record(
        "event", {"name": "2027 Example Energy Summit", "website": "https://summit.example/"},
        event_reader(model, web))
    assert not any(r["action"] in cu.WRITES for r in report["fields"])
    assert report["needs_review"] is True
    assert [c["tool_name"] for c in model.calls] == ["identity"]


PROFILE = ("<html><title>Sarah Porter | ASU</title><body><h1>Sarah Porter</h1><p>Director, "
           "Kyl Center for Water Policy</p><p>411 N Central Ave, Phoenix, AZ</p></body></html>")
THIRD = ("<html><title>Sarah Porter - Climate One</title><body><p>Sarah Porter, Director of the "
         "Kyl Center for Water Policy at Arizona State University.</p><p>Location: Tempe, "
         "Arizona</p></body></html>")


def test_a_persons_place_comes_from_their_organizations_own_pages():
    profile = "https://morrisoninstitute.asu.edu/people/sarah-porter"
    third = "https://www.climateone.org/people/sarah-porter"
    web = Web({profile: PROFILE, third: THIRD})
    asked = []

    def search(query, allowed_domains=None):
        asked.append((query, allowed_domains))
        if allowed_domains:                  # held to their organization's site
            return [{"url": profile, "title": "Sarah Porter | ASU"}] if "Sarah Porter" in query else []
        if "official website" in query:
            return [{"url": "https://www.asu.edu/", "title": "Arizona State University"}]
        return [{"url": third, "title": "Sarah Porter - Climate One"}]

    model = Model({
        "role": found("Director, Kyl Center for Water Policy", profile,
                      "Director, Kyl Center for Water Policy", time_status="current"),
        "city": found("Tempe", third, "Location: Tempe, Arizona", time_status="current"),
    })
    reader = cu.PlannedRecordReader(model, web, search=search)
    payload = {"first_name": "Sarah", "last_name": "Porter",
               "affiliation": "Kyl Center for Water Policy, Arizona State University"}
    _done, report = cu.complete_record("person", payload, reader)
    rows = {r["field"]: r for r in report["fields"]}
    assert ('"Sarah Porter"', ["asu.edu"]) in asked
    assert rows["role"]["action"] == cu.NEW
    # Tempe is stated only by a third-party page: the definition wants their official page.
    assert rows["city"]["action"] == cu.WEAK
    assert "organization's own pages" in rows["city"]["note"]
    assert reader.employer_site == "asu.edu"


def test_registration_on_a_social_site_is_still_refused():
    pages = {"https://x.org": "Register: https://www.facebook.com/events/1"}
    value, _d, refused = cu.check_value("event", "registration_url",
                                        "https://www.facebook.com/events/1", "", pages)
    assert value is None and "social" in refused


# ------------------------------------------------------------ an organization's closed site

RMI_HOME = ("<html><title>RMI</title><body><h1>RMI</h1><p>RMI transforms global energy systems "
            "through market-driven solutions to secure a clean, prosperous future.</p>"
            "<a href='/about'>About us</a></body></html>")


def test_an_organization_whose_site_refuses_the_agent_is_read_from_its_archived_copy():
    from agents.collection.light_pull_reader import LightPullReader

    snapshot = {"archived_snapshots": {"closest": {
        "available": True, "timestamp": "20261101120000",
        "url": "http://web.archive.org/web/20261101120000/https://rmi.org/"}}}
    copy_url = "https://web.archive.org/web/20261101120000id_/https://rmi.org/"
    web = Web({"https://archive.org/wayback/available?url=https%3A%2F%2Frmi.org%2F":
               json.dumps(snapshot), copy_url: RMI_HOME})
    quote = ("RMI transforms global energy systems through market-driven solutions to secure a "
             "clean, prosperous future.")

    class Answers:
        cost_meter = None

        def extract_with_tool(self, **kw):
            return {"why_matched": {"stated": True, "page": copy_url, "quotes": [quote],
                                    "value": {"strength": "strong", "reason": quote}}}

    reader = LightPullReader(Answers(), web)
    reader.read_archived_copy = True
    read = reader.read(name="RMI", website="https://rmi.org/", actor_category="foundation_nonprofit",
                       topic_terms=["energy"], fields=["why_matched"])
    assert read.error is None and read.pages == [copy_url]
    assert read.sources[copy_url] == "archived"
    ev = read.evidence["why_matched"]
    assert ev["collection_state"] == "found" and ev["confidence"] == "medium"
    # Without the switch, a closed site still ends the read as before.
    plain = LightPullReader(Answers(), web).read(
        name="RMI", website="https://rmi.org/", actor_category="foundation_nonprofit",
        fields=["why_matched"])
    assert plain.error and not plain.pages


def test_menus_repeated_across_a_sites_pages_are_read_once():
    a = rp.Page(url="https://summit.example/", text="Event data built into this page:\nEvent name: X"
                "\n\nHome | Register | About\nApril 26-28, 2027 in Orlando.")
    b = rp.Page(url="https://summit.example/about", text="Home | Register | About\nHosted by ARPA-E.")
    c = rp.Page(url="https://other.org/news", text="Home | Register | About\nA news story.")
    first, second, third = rp.without_repeat_lines([a, b, c])
    assert first.text == a.text
    assert second.text == "Hosted by ARPA-E."
    assert third.text == c.text            # another site keeps its own menu


# ------------------------------------------------------------ pages read once (14 Dec 2026)

def _page(url):
    return SimpleNamespace(url=url, kind="search", title="", text=f"Text of {url}.",
                           archived_at="")


def test_only_the_pages_every_group_reads_are_shared():
    a, b, c, d = (_page(f"https://x.org/{n}") for n in "abcd")
    assert cu.common_pages([[a, b, c], [b, a, d], [d, a, b]]) == [a, b]
    assert cu.common_pages([[a, b]]) == []                 # one group: nothing to share
    assert cu.common_pages([[a], [b]]) == []


def test_each_group_still_reads_exactly_its_own_pages():
    a, b, c = (_page(f"https://x.org/{n}") for n in "abc")

    class Calls:
        last_stop_reason = "end_turn"

        def __init__(self):
            self.calls = []

        def extract_with_tool(self, **kw):
            self.calls.append(kw)
            return {}

    model = Calls()
    reader = cu.PlannedRecordReader(model, lambda url: None)
    reader._common = [a, b]
    reader._read_group("event", {"name": "Water Summit"}, ["venue"], {"venue": "Where."}, {},
                       [b, a, c], "place", all_fields=["venue"])
    reader._read_group("event", {"name": "Water Summit"}, ["venue"], {"venue": "Where."}, {},
                       [a, c], "place", all_fields=["venue"])   # lacks b: no shared block
    first, second = model.calls
    pages = lambda text: re.findall(r"^PAGE (\S+)", text or "", re.M)
    assert pages(first["cached_user"]) == [a.url, b.url] and pages(first["user"]) == [c.url]
    assert "cached_user" not in second and pages(second["user"]) == [a.url, c.url]
