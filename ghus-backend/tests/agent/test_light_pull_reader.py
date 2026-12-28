"""The Light Pull reader: every box answered, nothing invented, three pages at most."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agents.collection.light_pull import CATEGORY_LIGHT_FIELDS, run_light_pull
from agents.collection.light_pull_reader import (
    COMMON_READ_FIELDS,
    FIELD_CRITERIA,
    LightPullReader,
    choose_pages,
    light_criteria_rows,
    quote_on_page,
)
from agents.discovery.sources.base import FetchedDoc

NOW = datetime(2026, 10, 15, tzinfo=UTC)
TOPIC_ID = "11111111-1111-1111-1111-111111111111"

HOME = ('<html><head><title>The Water Council</title></head><body>'
        '<a href="/about-us/">About</a><a href="/programs/brew/">BREW accelerator</a>'
        '<a href="/water-technology/">Water technology</a><a href="/donate">Donate</a>'
        '<p>The Water Council connects 150 members in Milwaukee, Wisconsin.</p></body></html>')
ABOUT = ('<p>The Water Council is a 501(c)(3) nonprofit in Milwaukee, Wisconsin. In March 2026 '
         'it launched BREW 2.0, a global accelerator for water technology startups. '
         'It received a $2 million grant from the Fund for Lake Michigan.</p>')
TOPIC = '<p>Members include A. O. Smith, Badger Meter and Veolia.</p>'
PAGES = {
    "https://thewatercouncil.com/": HOME,
    "https://thewatercouncil.com/about-us/": ABOUT,
    "https://thewatercouncil.com/water-technology/": TOPIC,
    "https://thewatercouncil.com/programs/brew/": "<p>BREW</p>",
}
fetched: list[str] = []


def _fetch(url):
    fetched.append(url)
    if url not in PAGES:
        raise RuntimeError(f"not found: {url}")
    return FetchedDoc.from_content(url=url, content=PAGES[url], content_type="text/html")


class Model:
    """Answers like the model would; one answer is invented, one breaks a rule."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = 0

    def extract_with_tool(self, **kwargs):
        self.calls += 1
        # The first call's schema: what the first read asked (a follow-up asks
        # only the boxes still missing, 6 Nov 2026).
        self.schemas = [*getattr(self, "schemas", []), kwargs["input_schema"]]
        self.schema = self.schemas[0]
        return self.answers


ABOUT_URL = "https://thewatercouncil.com/about-us/"
TOPIC_URL = "https://thewatercouncil.com/water-technology/"


def test_every_criterion_is_written_down_for_every_box():
    for category, fields in CATEGORY_LIGHT_FIELDS.items():
        for key in (*COMMON_READ_FIELDS, *fields):
            assert FIELD_CRITERIA[key].strip(), key
        assert [k for k, _ in light_criteria_rows(category)][:len(COMMON_READ_FIELDS)] \
            == list(COMMON_READ_FIELDS)


def test_three_pages_at_most_home_about_and_the_topic_page():
    fetched.clear()
    docs = choose_pages(_fetch, "https://thewatercouncil.com", topic_terms=["Water technology"],
                        actor_category="association_network")
    assert [d.url for d in docs] == ["https://thewatercouncil.com/", ABOUT_URL, TOPIC_URL]
    assert len(fetched) == 3


def test_every_box_is_answered_and_only_checked_quotes_count():
    model = Model({
        "recent_activity": {"stated": True, "page": ABOUT_URL,
                            "value": {"date": "March 2026",
                                      "description": "Launched BREW 2.0, a global accelerator."},
                            "quote": "In March 2026 it launched BREW 2.0, a global accelerator"},
        "funding_signal": {"stated": True, "page": ABOUT_URL,
                           "value": {"amount": "$2 million", "funder": "Fund for Lake Michigan",
                                     "role": "received"},
                           "quote": "received a $2 million grant from the Fund for Lake Michigan"},
        # Invented: the quote is on no page.
        "international_connection": {"stated": True, "page": ABOUT_URL,
                                     "value": "Partner of a Singapore water hub.",
                                     "quote": "partners with the Singapore Water Exchange hub"},
        "linked_members": {"stated": True, "page": TOPIC_URL,
                           "value": "A. O. Smith, Badger Meter, Veolia",
                           "quote": "Members include A. O. Smith, Badger Meter and Veolia."},
        # Breaks the Light Pull rule: recent activity must be dated.
        "current_initiative_working_group": {"stated": False},
        "location": {"stated": True, "page": ABOUT_URL,
                     "value": {"city": "Milwaukee", "state": "Wisconsin", "country": None},
                     "quote": "nonprofit in Milwaukee, Wisconsin"},
    })
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", topic_terms=["Water technology"], read_at=NOW)

    wanted = {*COMMON_READ_FIELDS, *CATEGORY_LIGHT_FIELDS["association_network"]}
    assert set(read.evidence) == wanted                      # every box has an answer
    assert set(model.schema["required"]) == wanted           # and every box was asked
    # One follow-up on its own site, for the essential boxes still missing only.
    assert model.calls == 2
    assert sorted(model.schemas[1]["required"]) == ["association_type", "member_types",
                                                    "why_matched"]
    assert read.followups[0]["step"] == "own_site"
    assert read.completeness["essential"] == ["location", "why_matched", "association_type",
                                              "member_types"]
    assert read.completeness["found"] == ["location"]
    states = {k: v["collection_state"] for k, v in read.evidence.items()}
    assert "not_yet_collected" not in states.values()
    assert states["recent_activity"] == states["funding_signal"] == "found"
    assert states["linked_members"] == "found"
    assert read.evidence["linked_members"]["source_url"] == TOPIC_URL
    # The invented answer is not evidence, and the reason is kept.
    assert states["international_connection"] == "not_found"
    assert "not on the page" in read.rejected["international_connection"]
    # Not stated: recorded as not found on the pages that were read.
    assert states["um6p_ocp_connection"] == "not_found"
    # The first three pages, then the one more read for the missing boxes.
    assert read.pages[:3] == ["https://thewatercouncil.com/", ABOUT_URL, TOPIC_URL]
    assert read.pages[3:] == read.followups[0]["pages"]


def test_an_answer_breaking_a_light_pull_rule_is_refused():
    model = Model({"recent_activity": {"stated": True, "page": ABOUT_URL,
                                       "value": {"date": "", "description": "Launched BREW 2.0"},
                                       "quote": "it launched BREW 2.0"}})
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", read_at=NOW)
    assert read.evidence["recent_activity"]["collection_state"] == "not_found"
    assert "Light Pull rule" in read.rejected["recent_activity"]


def test_an_unreachable_site_reads_nothing_and_says_so():
    def down(url):
        raise RuntimeError("connection refused")

    model = Model({})
    read = LightPullReader(model, down).read(name="X", website="https://down.example/",
                                             actor_category="company", read_at=NOW)
    assert read.evidence == {} and model.calls == 0
    # Said plainly: no exception names, no status codes.
    assert read.error == ("Its website could not be reached (the address may be wrong, the "
                          "site down, or its security certificate broken).")


@pytest.mark.parametrize(("quote", "ok"), [
    ("In March 2026 it launched BREW 2.0", True),
    ("in march 2026 it LAUNCHED brew 2.0,", True),
    ("It opened an office in Casablanca", False),
])
def test_quotes_are_checked_against_the_page(quote, ok):
    assert quote_on_page(quote, ABOUT) is ok


def test_evidence_cannot_depend_on_a_quote_past_the_limit_that_would_be_discarded():
    # An entry box keeps eight quotes (several entries); a ninth would be discarded.
    model = Model({"funding_signal": {
        "stated": True, "page": ABOUT_URL, "value": {"amount": "$2 million"},
        "quotes": ["The Water Council"] * 8 + ["received a $2 million grant"],
    }})
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com",
        actor_category="association_network", read_at=NOW, fields=["funding_signal"])
    assert "funding_signal" in read.rejected
    assert read.evidence["funding_signal"]["collection_state"] != "found"


def test_promotion_uses_collected_boxes_but_the_reviewer_wins():
    evidence = {
        "description": {"collection_state": "found",
                        "value": "Agent-read description. It is long enough."},
        "funding_signal": {"collection_state": "found", "value": "$2 million grant.",
                           "source_url": ABOUT_URL},
        "um6p_ocp_connection": {"collection_state": "not_found", "value": None},
        # A box of another category: the reviewer changed the category.
        "linked_members": {"collection_state": "found", "value": "A, B"},
    }
    result = run_light_pull(
        payload={"name": "The Water Council", "website": "https://thewatercouncil.com/",
                 "description": "Reviewer-edited description of the council.",
                 "light_pull_evidence": evidence},
        actor_category="foundation_nonprofit", topic_id=TOPIC_ID,
        source_url="https://thewatercouncil.com/", date_read=NOW)
    facts = {f.field_key: f for f in result.facts}
    assert facts["description"].value == "Reviewer-edited description of the council."
    assert facts["funding_signal"].value == "$2 million grant."
    assert facts["um6p_ocp_connection"].collection_state == "not_found"
    assert "linked_members" not in facts


@pytest.mark.parametrize(("date", "accepted"), [
    ("October 2026", True), ("2025", True), ("November 2024", True),
    ("October 20, 2021", False),     # NEW Water's 2021 launch, read as "recent"
    ("recently", False),
    ("July 5, 2024", False),         # ExxonMobil, read October 2026: 27 months
    ("not specified, listed under October 2026 newsroom items", False),   # Chevron
])
def test_recent_activity_must_be_dated_and_recent(date, accepted):
    model = Model({"recent_activity": {
        "stated": True, "page": ABOUT_URL,
        "value": {"date": date, "description": "Launched BREW 2.0, a global accelerator."},
        "quote": "In March 2026 it launched BREW 2.0, a global accelerator"}})
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", read_at=NOW)
    state = read.evidence["recent_activity"]["collection_state"]
    assert state == ("found" if accepted else "not_found")
    if not accepted:
        assert "recent" in read.rejected["recent_activity"]


def test_the_website_publishing_content_is_not_recent_activity():
    model = Model({"recent_activity": {
        "stated": True, "page": ABOUT_URL,
        "value": {"date": "March 2026", "description": "Published content on risk management"},
        "quote": "In March 2026 it launched BREW 2.0, a global accelerator"}})
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", read_at=NOW)
    assert read.evidence["recent_activity"]["collection_state"] == "not_found"
    assert "website's content" in read.rejected["recent_activity"]


@pytest.mark.parametrize(("stated", "stored", "where"), [
    ({"city": "Milwaukee", "state": "Wisconsin", "country": None},
     {"city": "Milwaukee", "state": "WI", "country": "USA"}, "Milwaukee, Wisconsin"),
    ({"city": "Milwaukee", "state": "WI"}, {"city": "Milwaukee", "state": "WI", "country": "USA"},
     "Milwaukee, Wisconsin"),
    # Not a US state: kept as the page says it, never placed in the US.
    ({"city": "Toronto", "state": "Ontario", "country": "Canada"},
     {"city": "Toronto", "state": "Ontario", "country": "Canada"}, "Toronto, Ontario"),
])
def test_a_location_is_stored_in_one_shape(stated, stored, where, monkeypatch):
    # The quote must give the place it is stored as (6 Nov 2026: a quote naming
    # another place does not carry a location).
    monkeypatch.setitem(PAGES, ABOUT_URL, ABOUT.replace("Milwaukee, Wisconsin", where))
    model = Model({"location": {"stated": True, "page": ABOUT_URL, "value": stated,
                                "quote": f"nonprofit in {where}"}})
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", read_at=NOW, fields=["location"])
    assert read.evidence["location"]["value"] == stored


CORP = {
    "https://corp.example/": ('<a href="/what-we-do/energy">Energy</a>'
                              '<a href="/contact-us">Contact us</a><p>Energy for the world.</p>'),
    "https://corp.example/what-we-do/energy": "<p>Oil, gas and lower carbon energy.</p>",
    "https://corp.example/contact-us": "<p>Headquarters: 1 Main St, Houston, TX 77002</p>",
}


def _corp_fetch(url):
    fetched.append(url)
    if url not in CORP:
        raise RuntimeError(f"not found: {url}")
    return FetchedDoc.from_content(url=url, content=CORP[url], content_type="text/html")


def test_a_free_third_page_goes_to_the_contact_page_when_the_location_is_asked():
    fetched.clear()
    docs = choose_pages(_corp_fetch, "https://corp.example", topic_terms=["energy"],
                        actor_category="company", want_location=True)
    assert [d.url for d in docs] == ["https://corp.example/",
                                     "https://corp.example/what-we-do/energy",
                                     "https://corp.example/contact-us"]
    # Not asked for the location: the same two pages, nothing more fetched.
    docs = choose_pages(_corp_fetch, "https://corp.example", topic_terms=["energy"],
                        actor_category="company")
    assert len(docs) == 2


def test_no_contact_page_is_read_when_a_page_already_states_an_address():
    docs = choose_pages(_fetch, "https://thewatercouncil.com", topic_terms=["Water technology"],
                        actor_category="association_network", want_location=True)
    assert len(docs) == 3 and docs[-1].url == TOPIC_URL


class _Hit:
    def __init__(self, url):
        self.url = url


class _TwoReads:
    """First call: the own pages state no funding. Second: the funder's page does."""

    def __init__(self, second):
        self.answers = [{"funding_signal": {"stated": False}}, second]
        self.calls = []

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        return self.answers[min(len(self.calls), len(self.answers)) - 1]


def _searching_fallback(tmp_path, hits, searches):
    from agents.collection.site_access import BlockedSites, Fallback

    def search(query):
        searches.append(query)
        return [_Hit(u) for u in hits]
    return Fallback(blocked=BlockedSites(tmp_path / "blocked.json"), search=search, max_searches=1)


FUNDER = "https://fundforlakemichigan.org/grants-2026"


def test_funding_its_own_pages_do_not_state_is_searched_for_and_checked(tmp_path, monkeypatch):
    # "The Water Council" is a name others share: the funder's page links its site
    # (6 Nov 2026: a same-named organisation's page is not used without such a sign).
    monkeypatch.setitem(PAGES, FUNDER, "<p>The Fund awarded The Water Council a $500,000 grant "
                                       "in 2026 for its BREW accelerator. "
                                       '<a href="https://thewatercouncil.com">The Water Council</a></p>')
    monkeypatch.setitem(PAGES, "https://www.linkedin.com/company/x", "<p>The Water Council</p>")
    searches: list[str] = []
    model = _TwoReads({"funding_signal": {
        "stated": True, "page": FUNDER,
        "value": {"amount": "$500,000", "date": "2026", "role": "received"},
        "quote": "The Fund awarded The Water Council a $500,000 grant in 2026"}})
    read = LightPullReader(model, _fetch, fallback=_searching_fallback(
        tmp_path, ["https://www.linkedin.com/company/x", FUNDER], searches)).read(
        name="The Water Council", website="https://thewatercouncil.com", actor_category=None,
        read_at=NOW, fields=["funding_signal"])
    assert searches == ['"The Water Council" grant OR award OR funding OR funded OR raised']
    box = read.evidence["funding_signal"]
    assert box["collection_state"] == "found" and box["source_url"] == FUNDER
    # Another site than its own: medium confidence, and the page is listed as read.
    assert box["confidence"] == "medium" and box["source_type"] == "third_party"
    assert FUNDER in read.pages and len(model.calls) == 2


def test_a_search_result_that_does_not_name_it_is_never_read_for_it(tmp_path, monkeypatch):
    other = "https://example.org/water-news"
    # "Water" alone is its only distinct word: a page about another water body is not about it.
    monkeypatch.setitem(PAGES, other, "<p>A $3 million grant went to Milwaukee Water Works.</p>")
    model = _TwoReads({"funding_signal": {"stated": True, "page": other, "value": "$3 million",
                                          "quote": "A $3 million grant"}})
    read = LightPullReader(model, _fetch, fallback=_searching_fallback(tmp_path, [other], [])).read(
        name="The Water Council", website="https://thewatercouncil.com", actor_category=None,
        read_at=NOW, fields=["funding_signal"])
    assert read.evidence["funding_signal"]["collection_state"] == "not_found"
    assert len(model.calls) == 1 and other not in read.pages


def test_no_search_when_its_own_pages_state_it(tmp_path):
    searches: list[str] = []
    model = Model({"funding_signal": {
        "stated": True, "page": ABOUT_URL,
        "value": {"amount": "$2 million", "funder": "Fund for Lake Michigan", "role": "received"},
        "quote": "received a $2 million grant from the Fund for Lake Michigan"}})
    read = LightPullReader(model, _fetch, fallback=_searching_fallback(tmp_path, [FUNDER], searches)).read(
        name="The Water Council", website="https://thewatercouncil.com", actor_category=None,
        read_at=NOW, fields=["funding_signal"])
    assert read.evidence["funding_signal"]["collection_state"] == "found" and searches == []



def test_an_entry_box_keeps_every_quoted_entry_and_refuses_one_riding_on_another_quote():
    model = Model({"funding_signal": {
        "stated": True, "page": ABOUT_URL,
        "value": [{"amount": "$2 million", "funder": "Fund for Lake Michigan", "role": "received"},
                  {"amount": "$5 million", "funder": "National Science Foundation",
                   "role": "received"}],
        "quotes": ["It received a $2 million grant from the Fund for Lake Michigan."]}})
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com",
        actor_category="association_network", read_at=NOW, fields=["funding_signal"])
    value = read.evidence["funding_signal"]["value"]
    assert value == {"entries": [{"amount": "$2 million", "funder": "Fund for Lake Michigan",
                                  "status": "undated"}]}
    assert read.evidence["funding_signal"]["dropped_entries"]


PARENT = {
    "https://www.bighealth.org/": ('<title>Big Health System</title><a href="/about">About</a>'
                                   '<p>Big Health System serves Greater Boston.</p>'),
    "https://www.bighealth.org/about": ('<p>Big Health System has 20 hospitals across '
                                        'Massachusetts. The Big Health Innovation Fund invests '
                                        '$1 million in digital health startups.</p>'),
}


def test_on_a_parents_site_only_facts_whose_quotes_name_the_unit_are_kept():
    def fetch(url):
        if url not in PARENT:
            raise RuntimeError(f"not found: {url}")
        return FetchedDoc.from_content(url=url, content=PARENT[url], content_type="text/html")

    model = Model({
        "geographic_focus": {"stated": True, "page": "https://www.bighealth.org/about",
                             "value": {"places": ["Massachusetts"]},
                             "quotes": ["Big Health System has 20 hospitals across Massachusetts."]},
        "published_fund_size": {"stated": True, "page": "https://www.bighealth.org/about",
                                "value": {"amount": "$1 million"},
                                "quotes": ["The Big Health Innovation Fund invests $1 million in "
                                           "digital health startups."]}})
    read = LightPullReader(model, fetch).read(
        name="Big Health Innovation Fund", website="https://www.bighealth.org/",
        actor_category="investor", read_at=NOW,
        fields=["geographic_focus", "published_fund_size"])
    assert read.evidence["geographic_focus"]["collection_state"] == "not_found"
    assert "parent" in read.rejected["geographic_focus"]
    assert read.evidence["published_fund_size"]["collection_state"] == "found"


def test_an_unreachable_address_is_tried_under_its_other_spelling():
    from agents.collection.light_pull_reader import address_variants

    assert address_variants("http://example.org/") == ["https://www.example.org/",
                                                       "https://example.org/"]
    assert address_variants("https://www.example.org") == ["https://example.org/"]

    def fetch(url):
        if url.startswith("https://www.thewatercouncil.com"):
            return _fetch(url.replace("https://www.", "https://"))
        raise RuntimeError("ConnectError: getaddrinfo failed")

    read = LightPullReader(Model({}), fetch).read(
        name="The Water Council", website="https://thewatercouncil.com/",
        actor_category="association_network", read_at=NOW, fields=["um6p_ocp_connection"])
    assert read.error is None and read.pages


def test_a_news_or_funding_page_is_read_beside_home_about_and_topic():
    site = {
        "https://lab.example/": ('<title>Lab Example</title><a href="/about">About</a>'
                                 '<a href="/research">Research</a><a href="/news">News</a>'
                                 '<a href="/funding">Funding</a><p>Lab Example.</p>'),
        "https://lab.example/about": "<p>About Lab Example.</p>",
        "https://lab.example/research": "<p>Water research.</p>",
        "https://lab.example/news": "<p>In 2026 Lab Example won a $1M award.</p>",
        "https://lab.example/funding": "<p>Funded by NSF.</p>",
    }

    def fetch(url):
        return FetchedDoc.from_content(url=url, content=site[url], content_type="text/html")

    docs = choose_pages(fetch, "https://lab.example", topic_terms=["water research"],
                        actor_category="research_center")
    urls = [d.url for d in docs]
    assert urls[:3] == ["https://lab.example/", "https://lab.example/about",
                        "https://lab.example/research"]
    assert "https://lab.example/news" in urls and len(urls) <= 5



def test_a_website_field_holding_several_addresses_is_read_at_its_first_one():
    from agents.collection.light_pull_reader import first_address

    assert first_address("https://www.arizona.edu College of Engineering: "
                         "https://engineering.arizona.edu Department: https://has.arizona.edu") \
        == "https://www.arizona.edu"
    assert first_address("https://thewatercouncil.com/") == "https://thewatercouncil.com/"
    assert first_address("thewatercouncil.com") == "thewatercouncil.com"
    assert first_address("") == ""


def test_a_save_on_a_dropped_connection_is_retried_once_on_a_fresh_one():
    from sqlalchemy.exc import OperationalError

    from agents.collection.light_pull_candidates import _saved

    events = []

    class Session:
        def commit(self):
            events.append("commit")

        def rollback(self):
            events.append("rollback")

    def write():
        events.append("write")
        if events.count("write") == 1:
            raise OperationalError("UPDATE", {}, Exception("server closed the connection"))

    _saved(Session(), write)
    assert events == ["write", "rollback", "write"]


def test_search_results_naming_the_organization_are_read_first_with_their_own_allowance():
    from types import SimpleNamespace

    from agents.collection.light_pull_reader import MAX_EVIDENCE_ATTEMPTS, _names_it_first

    hits = [SimpleNamespace(url="https://avweb.com/x", title="FAA grant for BVLOS", snippet=""),
            SimpleNamespace(url="https://ksn.com/y", title="Kansas drone company gets $3 million",
                            snippet="Kansas Agricultural Drone Services")]
    ordered = _names_it_first(hits, "Kansas Agricultural Drone Services, llc")
    assert ordered[0].url == "https://ksn.com/y"
    assert MAX_EVIDENCE_ATTEMPTS >= 5


# 14 Dec 2026 (agent optimization 9.2): each entry of an entry box cites its own page.

def test_an_entry_on_a_second_page_is_kept_with_its_own_page_and_quotes():
    model = Model({"funding_signal": {
        "stated": True, "page": ABOUT_URL,
        "value": [
            {"amount": "$2 million", "funder": "Fund for Lake Michigan", "role": "received"},
            {"amount": "$750,000", "funder": "Example Foundation", "role": "received",
             "page": TOPIC_URL,
             "quotes": ["The Water Council received $750,000 from the Example Foundation."]}],
        "quotes": ["It received a $2 million grant from the Fund for Lake Michigan."]}})
    saved = PAGES[TOPIC_URL]
    PAGES[TOPIC_URL] = ("<p>The Water Council received $750,000 from the Example "
                        "Foundation.</p>")
    try:
        read = LightPullReader(model, _fetch).read(
            name="The Water Council", website="https://thewatercouncil.com",
            actor_category="association_network", read_at=NOW, fields=["funding_signal"],
            topic_terms=["water technology"])
    finally:
        PAGES[TOPIC_URL] = saved
    got = read.evidence["funding_signal"]
    funders = {e["funder"] for e in got["value"]["entries"]}
    assert funders == {"Fund for Lake Michigan", "Example Foundation"}
    pages = {s["entry"]["funder"]: s["page"] for s in got["entry_sources"]}
    assert pages == {"Fund for Lake Michigan": ABOUT_URL, "Example Foundation": TOPIC_URL}
    # the entry's own evidence never leaks into the stored entry
    assert all("page" not in e and "quotes" not in e for e in got["value"]["entries"])


def test_an_entry_citing_a_quote_its_page_does_not_hold_is_dropped_alone():
    model = Model({"funding_signal": {
        "stated": True, "page": ABOUT_URL,
        "value": [
            {"amount": "$2 million", "funder": "Fund for Lake Michigan", "role": "received"},
            {"amount": "$9 million", "funder": "Invented Fund", "role": "received",
             "page": ABOUT_URL, "quotes": ["It received $9 million from the Invented Fund."]}],
        "quotes": ["It received a $2 million grant from the Fund for Lake Michigan."]}})
    read = LightPullReader(model, _fetch).read(
        name="The Water Council", website="https://thewatercouncil.com",
        actor_category="association_network", read_at=NOW, fields=["funding_signal"])
    got = read.evidence["funding_signal"]
    assert [e["funder"] for e in got["value"]["entries"]] == ["Fund for Lake Michigan"]
    assert got["dropped_entries"]


def test_entry_items_in_the_answer_schema_may_carry_their_own_evidence():
    from agents.collection.light_pull_reader import _answer_schema

    schema = _answer_schema(["funding_signal"], ["https://x"])
    item = schema["properties"]["funding_signal"]["properties"]["value"]["items"]
    assert {"page", "quotes"} <= set(item["properties"])
    assert "page" not in item.get("required", [])


# 14 Dec 2026 (agent optimization 7, 8.1, 12): one organisation standard for every reader.

def test_every_organisation_reader_reads_with_the_same_rules():
    from agents.collection.deep_pull_reader import DeepPullReader
    from agents.collection.org_rules import ORG_SYSTEM
    from agents.collection.update_reader import DefinitionsUpdateReader, UpdateReader

    assert LightPullReader.system is ORG_SYSTEM and UpdateReader.system is ORG_SYSTEM
    assert DeepPullReader.system.startswith(ORG_SYSTEM)
    assert DefinitionsUpdateReader.system.startswith(ORG_SYSTEM)
    assert "never the newest by date alone" in LightPullReader.registers_note


def test_the_light_pull_reads_the_approved_wording():
    from agents.collection import field_definitions as fd

    model = Model({})
    reader = LightPullReader(model, _fetch)
    reader.read(name="The Water Council", website="https://thewatercouncil.com",
                actor_category="company", read_at=NOW, fields=["recent_activity"])
    assert reader.criteria["recent_activity"] == fd.criteria(
        "actor", category="company")["recent_activity"]


def test_the_record_held_now_is_context_never_evidence():
    from agents.collection.light_pull_reader import _recorded_context

    context = _recorded_context({"city": "Milwaukee", "empty": "", "x": {"a": 1}})
    assert context["note"].endswith("context, not evidence")
    assert context["city"] == "Milwaukee" and "empty" not in context
    assert _recorded_context(None) == {}


def test_the_pages_one_search_found_are_asked_for_the_other_missing_boxes(tmp_path,
                                                                          monkeypatch):
    """14 Dec 2026 (agent optimization 8.2): one search can serve several boxes."""
    monkeypatch.setitem(PAGES, FUNDER, "<p>The Fund awarded The Water Council a $500,000 grant "
                                       "in 2026 for its BREW accelerator. "
                                       '<a href="https://thewatercouncil.com">The Water Council</a></p>')
    searches: list[str] = []
    model = _TwoReads({"funding_signal": {
        "stated": True, "page": FUNDER,
        "value": {"amount": "$500,000", "date": "2026", "role": "received"},
        "quote": "The Fund awarded The Water Council a $500,000 grant in 2026"},
        "recent_activity": {"stated": False}})
    model.answers[0] = {"funding_signal": {"stated": False}, "recent_activity": {"stated": False}}
    read = LightPullReader(model, _fetch, fallback=_searching_fallback(
        tmp_path, [FUNDER], searches)).read(
        name="The Water Council", website="https://thewatercouncil.com", actor_category=None,
        read_at=NOW, fields=["funding_signal", "recent_activity"])
    asked = model.calls[1]["input_schema"]["properties"]
    assert {"funding_signal", "recent_activity"} <= set(asked)
    step = next(f for f in read.followups if f["step"] == "search")
    assert step["found"] == ["funding_signal"]
    assert read.evidence["funding_signal"]["collection_state"] == "found"


def test_a_deep_item_not_in_the_quotes_is_dropped_and_the_rest_kept():
    """14 Dec 2026 (agent optimization 8.3): each Deep Pull item is checked on its own."""
    from agents.collection.deep_pull_reader import deep_items_supported

    kept, dropped = deep_items_supported(
        "Water Reuse Testbed - lead, 2025; Invented Project (2026)",
        ["The Water Reuse Testbed opened in 2025."])
    assert kept == ["Water Reuse Testbed - lead, 2025"]
    assert dropped == ["Invented Project (2026)"]
    assert deep_items_supported("One thing", []) == (["One thing"], [])


# 15 Dec 2026: a unit on its parent's site was read on the parent's other pages.
UNI_HOME = ('<html><head><title>Texas Tech University Departments</title></head><body>'
            '<a href="/toreadormedia/">Student media news</a><a href="/admissions/about/">About us</a>'
            '<a href="/research/funding/">Research funding</a></body></html>')
UNIT = ('<html><head><title>WATER Center</title></head><body>'
        '<a href="/waterresources/about/">About the center</a>'
        '<a href="/waterresources/projects/">Water projects</a>'
        '<a href="/waterresources/news/">News</a><p>The WATER Center studies water.</p></body></html>')
UNI_PAGES = {
    "https://www.depts.ttu.edu/": UNI_HOME,
    "https://www.depts.ttu.edu/waterresources/index.php": UNIT,
    "https://www.depts.ttu.edu/waterresources/about/": "<p>About the WATER Center.</p>",
    "https://www.depts.ttu.edu/waterresources/projects/": "<p>Projects.</p>",
    "https://www.depts.ttu.edu/waterresources/news/": "<p>News.</p>",
    "https://www.depts.ttu.edu/toreadormedia/": "<p>Student media.</p>",
    "https://www.depts.ttu.edu/admissions/about/": "<p>Admissions.</p>",
    "https://www.depts.ttu.edu/research/funding/": "<p>Funding.</p>",
}


def _uni_fetch(url):
    return FetchedDoc.from_content(url=url, content=UNI_PAGES[url], content_type="text/html")


def test_a_unit_on_its_parents_site_is_read_on_its_own_section():
    docs = choose_pages(_uni_fetch, "https://www.depts.ttu.edu/waterresources/index.php",
                        topic_terms=["water"], actor_category="research_center",
                        max_pages=10, topic_pages=3, name="Water and the Environment Research Center")
    urls = [d.url for d in docs]
    assert urls[:2] == ["https://www.depts.ttu.edu/", "https://www.depts.ttu.edu/waterresources/index.php"]
    assert all(u.startswith("https://www.depts.ttu.edu/waterresources/") for u in urls[1:]), urls
    assert "https://www.depts.ttu.edu/waterresources/projects/" in urls


def test_a_deep_page_of_its_own_site_keeps_the_whole_site():
    pages = {**UNI_PAGES, "https://www.depts.ttu.edu/": UNI_HOME.replace(
        "Texas Tech University Departments", "WATER Center")}
    docs = choose_pages(lambda url: FetchedDoc.from_content(url=url, content=pages[url], content_type="text/html"),
                        "https://www.depts.ttu.edu/waterresources/index.php", topic_terms=["water"],
                        actor_category="research_center", max_pages=10, topic_pages=3,
                        name="WATER Center")
    assert any(not d.url.startswith("https://www.depts.ttu.edu/waterresources/") for d in docs[1:])


def test_other_names_must_be_quoted_and_other_sectors_may_suggest_a_defined_new_one():
    """16 Dec 2026: Other Names keeps only names the quotes give. Other Sectors keeps
    GHUS's sectors by their listed name, and a new sector only with its definition."""
    model = Model({
        "alternate_names": {"stated": True, "page": ABOUT_URL,
                            "value": ["TWC", "Water Council"],
                            "quote": "The Water Council is a 501(c)(3) nonprofit in Milwaukee"},
        "additional_sectors": {"stated": True, "page": ABOUT_URL,
                               "value": [{"name": "water security"},
                                         {"name": "Mining"},
                                         {"name": "Advanced Manufacturing",
                                          "definition": "Making products with new production technologies."}],
                               "quote": "a global accelerator for water technology startups"},
    })
    reader = LightPullReader(model, _fetch)
    reader.sector_names = ("Water Security", "Energy Transition")
    read = reader.read(name="The Water Council", website="https://thewatercouncil.com/",
                       actor_category="association_network", topic_terms=["Water technology"],
                       read_at=NOW, fields=["alternate_names", "additional_sectors"])
    assert read.evidence["alternate_names"]["value"] == ["Water Council"]   # TWC is not quoted
    assert read.evidence["additional_sectors"]["value"] == [
        {"name": "Water Security"},                                         # its listed name
        {"name": "Advanced Manufacturing",
         "definition": "Making products with new production technologies."}]  # Mining: no definition
    asked = model.schemas[0]["properties"]["additional_sectors"]["description"]
    assert "Water Security; Energy Transition" in asked and "new sector" in asked


def test_sector_choice_splits_listed_and_new_sectors():
    from agents.collection import directory_updates as du

    allowed = ("Water", "Finance & Investment", "Energy")
    names, new = du.sector_choice(
        [{"name": "Finance and Investments"}, {"name": "Water"},
         {"name": "Advanced Manufacturing", "definition": "Making products with new technologies."}],
        "Water", allowed)
    assert names == ["Finance & Investment", "Advanced Manufacturing"]   # never the primary
    assert new == [{"name": "Advanced Manufacturing", "definition": "Making products with new technologies."}]
    assert du.sector_choice([{"name": "Robotics"}], None, allowed) == (None, [])   # no definition
    assert du.sector_choice(["Energy"], None, allowed) == (["Energy"], [])         # an older answer
