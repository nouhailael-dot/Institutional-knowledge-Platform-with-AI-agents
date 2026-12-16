"""The update agent's field definitions, public registers and wider search (29 Nov 2026)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

from agents.collection import field_specs
from agents.collection.light_pull import CATEGORY_LIGHT_FIELDS
from agents.collection.light_pull_reader import (
    COMMON_READ_FIELDS, ESSENTIAL_BOXES, EVIDENCE_SEARCHES, FIELD_CRITERIA, LightPullReader,
    sitemap_targets)
from agents.collection.registries import Registries, domain_of, name_forms, name_key, site_key
from agents.collection.update_reader import UpdateReader

NOW = datetime(2026, 11, 29, tzinfo=UTC)


# ----------------------------------------------------------- the definitions
def test_every_box_has_one_definition_and_the_reader_reads_it():
    from agents.collection.directory_updates import EVERY_ORGANIZATION

    from agents.collection.directory_updates import read_fields

    boxes = (set(COMMON_READ_FIELDS) | {k for v in CATEGORY_LIGHT_FIELDS.values() for k in v}
             | set(EVERY_ORGANIZATION)    # 16 Dec 2026: every approved field
             # 16 Dec 2026: the agreed fields file's list (writer.boxes.agreed_boxes)
             | {b for c in CATEGORY_LIGHT_FIELDS for b in read_fields(c)})
    assert boxes == set(field_specs.FIELDS)
    for key in boxes:
        assert FIELD_CRITERIA[key] == field_specs.FIELDS[key].criteria()
    # A definition says what never counts and what a good answer is, where it matters.
    funding = field_specs.FIELDS["funding_signal"].criteria()
    assert "Not this:" in funding and "A good answer:" in funding


def test_essential_boxes_and_the_light_pull_searches_are_unchanged():
    assert ESSENTIAL_BOXES["company"] == ("ownership_and_size", "topic_business_segment_product")
    assert ESSENTIAL_BOXES["association_network"] == ("association_type", "member_types")
    assert set(EVIDENCE_SEARCHES) == {"funding_signal", "recent_activity", "location"}
    assert all(len(q) == 1 for q in EVIDENCE_SEARCHES.values())     # discovery keeps its bound


def test_an_update_looks_for_every_missing_box_in_more_places():
    assert UpdateReader.seek_all_missing and UpdateReader.use_registries
    assert UpdateReader.searches_per_box >= 2
    assert len(UpdateReader.evidence_searches) > 30
    assert not LightPullReader.seek_all_missing and not LightPullReader.use_registries
    assert set(field_specs.registries_for(["ownership_and_size", "founding_year_location"])) == {
        "sec", "wikidata", "propublica"}


# --------------------------------------------------------------- the registers
def test_a_name_counts_with_and_without_its_bracket_and_suffix():
    main, forms = name_forms("Carnegie Mellon University (CMU)")
    assert main == "Carnegie Mellon University" and name_key("Carnegie-Mellon University") in forms
    assert name_key("The Mosaic Company") == name_key("MOSAIC CO")
    assert name_key("ADM") != name_key("Archer Daniels Midland")
    assert name_key("Archer Daniels Midland") in name_forms("ADM (Archer Daniels Midland)")[1]
    assert domain_of("https://www.cmu.edu/engineering") == "cmu.edu"


def test_a_unit_never_matches_its_parents_record_by_website():
    assert site_key("https://wrrc.arizona.edu") == "wrrc.arizona.edu"
    assert site_key("https://www.arizona.edu/") == "arizona.edu"
    assert site_key("https://wrrc.arizona.edu") != site_key("https://arizona.edu")
    assert site_key("https://example.edu/water-center") == ""          # a page of a larger site
    assert site_key("https://www.cmu.edu/en/") == "cmu.edu"


def _fake(answers):
    """A register client answering by URL prefix."""
    def http(request):
        for prefix, body in answers.items():
            if request.full_url.startswith(prefix):
                return body
        raise AssertionError(request.full_url)
    return http


def test_a_wikidata_item_is_used_only_when_its_website_is_the_organizations():
    api = "https://www.wikidata.org/w/api.php?action="
    search = {"search": [{"id": "Q1"}, {"id": "Q2"}]}
    entities = {"entities": {
        "Q1": {"id": "Q1", "labels": {"en": {"value": "Example Lab"}},
               "claims": {"P856": [{"mainsnak": {"datavalue": {"value": "https://other.org"}}}]}},
        "Q2": {"id": "Q2", "labels": {"en": {"value": "Example Lab"}},
               "claims": {"P856": [{"mainsnak": {"datavalue": {"value": "https://www.example-lab.org/"}}}],
                          "P571": [{"mainsnak": {"datavalue": {"value": {"time": "+1998-00-00T00:00:00Z", "precision": 9}}}}],
                          "P159": [{"mainsnak": {"datavalue": {"value": {"id": "Q60"}}}}]}}}}
    labels = {"entities": {"Q60": {"labels": {"en": {"value": "Tucson"}}}}}
    def http(request):
        url = request.full_url
        if "wbsearchentities" in url:
            return search
        if "props=claims" in url:
            return entities
        return labels
    out = Registries(http=http, today=NOW).lookup(["wikidata"], name="Example Lab",
                                                  website="https://example-lab.org", category="research_center")
    assert len(out.docs) == 1 and out.docs[0].url.endswith("/Q2") and out.docs[0].proof == "website"
    assert "Founded (inception): 1998." in out.docs[0].text and "Headquarters location: Tucson." in out.docs[0].text
    # Another website: nothing.
    out = Registries(http=http, today=NOW).lookup(["wikidata"], name="Example Lab",
                                                  website="https://elsewhere.org", category="research_center")
    assert out.docs == [] and "provably" in out.notes[0]["note"]


def test_awards_are_only_this_organizations_exact_name_and_never_another_category_register():
    nsf = {"response": {"award": [
        {"id": "1", "title": "Water reuse membranes", "awardeeName": "Example University",
         "awardeeCity": "Tucson", "awardeeStateCode": "AZ", "fundsObligatedAmt": "500000",
         "startDate": "09/01/2025", "expDate": "08/31/2028"},
        {"id": "2", "title": "Other", "awardeeName": "Example University Foundation",
         "awardeeStateCode": "AZ", "startDate": "01/01/2024"}]}}
    reg = Registries(http=_fake({"https://api.nsf.gov/": nsf}), today=NOW)
    out = reg.lookup(["nsf_awards", "sec"], name="Example University", website="https://example.edu",
                     category="university_academic", state="Arizona", topic_words=["water"])
    assert [d.url[-1] for d in out.docs] == ["1"]
    assert "Amount obligated: $500,000" in out.docs[0].text
    assert [n["register"] for n in out.notes] == ["nsf_awards"]        # the SEC is for companies


def test_sec_needs_a_contact_and_an_unreachable_register_is_one_source_fewer():
    out = Registries(http=_fake({}), sec_user_agent="", today=NOW).lookup(
        ["sec"], name="Mosaic", website="https://mosaicco.com", category="company")
    assert out.docs == [] and "not set up" in out.notes[0]["note"]

    def down(request):
        raise TimeoutError("timed out")
    out = Registries(http=down, today=NOW).lookup(["ror"], name="X Lab", website="https://x.org",
                                                  category="research_center")
    assert out.docs == [] and "could not be reached" in out.notes[0]["note"]


# ------------------------------------------------------------- own site, sitemap
def test_the_sitemap_gives_the_pages_matching_the_missing_boxes():
    xml = ("<urlset><url><loc>https://lab.org/about/funding</loc></url>"
           "<url><loc>https://lab.org/news/2020/old-story</loc></url>"
           "<url><loc>https://lab.org/contact</loc></url>"
           "<url><loc>https://other.org/funding</loc></url></urlset>")
    fetch = lambda url: SimpleNamespace(url=url, content=xml)
    picked = sitemap_targets(fetch, "https://lab.org/", "lab.org", set(), ["funding_signal"], limit=2)
    assert picked[0] == "https://lab.org/about/funding" and "https://other.org/funding" not in picked


# ------------------------------------------------------------ what was tried
def test_what_was_tried_is_remembered_and_untried_sources_are_used_next_time():
    from agents.collection.actor_updates import tried_sources, untried_sources

    steps = [{"step": "own_site", "boxes": ["funding_signal"], "pages": ["https://lab.org/grants"]},
             {"step": "registers", "boxes": ["funding_signal"],
              "registers": [{"register": "nsf_awards"}, {"register": "usaspending"}]},
             {"step": "search", "boxes": ["funding_signal"], "query": '"Lab" grant'}]
    tried = tried_sources(steps)
    assert tried["funding_signal"] == ["own_site", "register:nsf_awards", "register:usaspending",
                                       'search:"Lab" grant']
    assert untried_sources("funding_signal", tried) == []
    assert untried_sources("funding_signal", {}) == ["register:nsf_awards", "register:usaspending",
                                                     "search"]


# --------------------------------------------- the register step in a real read
class _Client:
    def __init__(self, answers):
        self.answers, self.calls, self.model = list(answers), [], "test"
        self.cost_meter = SimpleNamespace(spent_usd=0.0, max_usd=5.0)

    def extract_with_tool(self, **kwargs):
        self.calls.append(json.loads(kwargs["user"]))
        return self.answers.pop(0) if self.answers else {}


class _Registers:
    def lookup(self, registers, **kwargs):
        from agents.collection.registries import Lookup, RegistryDoc

        text = ("Example Corp - SEC registrant, CIK 1.\nPublicly traded: NYSE: EXC.\n"
                "Business address: Tampa, FL.")
        return Lookup(docs=[RegistryDoc("https://www.sec.gov/cgi-bin/browse-edgar?CIK=1", text, "sec", "name")],
                      notes=[{"register": "sec", "found": 1, "note": "Matched by exact name."}])


def test_a_box_the_pages_leave_missing_is_filled_from_a_register_with_a_checked_quote():
    home = SimpleNamespace(url="https://example.com/",
                           content="<title>Example Corp</title><p>Example Corp makes valves.</p>")
    fetch = lambda url: home if url.rstrip("/") == "https://example.com" else (_ for _ in ()).throw(OSError(url))
    client = _Client([
        {"ownership_and_size": {"stated": False}},            # its pages: not stated
        # (no further page of its own: no model call)
        {"ownership_and_size": {"stated": True, "value": "Publicly traded (NYSE: EXC)",
                                "page": "https://www.sec.gov/cgi-bin/browse-edgar?CIK=1",
                                "quotes": ["Publicly traded: NYSE: EXC."]}},
    ])
    reader = UpdateReader(client, fetch)
    reader.registries = _Registers()
    reader.evidence_searches = {}                              # no web search in this test
    read = reader.read(name="Example Corp", website="https://example.com", actor_category="company",
                       fields=["ownership_and_size"], read_at=NOW, state="FL")
    found = read.evidence["ownership_and_size"]
    assert found["collection_state"] == "found", read.rejected
    assert found["source_type"] == "registry" and found["confidence"] == "high"
    step = next(s for s in read.followups if s["step"] == "registers")
    assert step["found"] == ["ownership_and_size"]


# ------------------------------------------------------------ the measure
def test_the_report_names_where_each_value_came_from():
    from scripts.update_agent_report import source_kind

    assert source_kind("https://www.wikidata.org/wiki/Q1", "https://cmu.edu") == "register: Wikidata"
    assert source_kind("https://www.nsf.gov/awardsearch/showAward?AWD_ID=1", "x.org") == "register: NSF"
    assert source_kind("https://www.cmu.edu/about", "https://www.cmu.edu") == "its own site"
    assert source_kind("https://news.example.com/a", "https://cmu.edu") == "another website"
    assert source_kind(None, "https://cmu.edu") == "no source"
