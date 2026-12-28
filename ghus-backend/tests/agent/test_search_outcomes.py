"""Searches and queries (agent optimization 2.2, 2.3; 14 Dec 2026)."""

from agents.discovery.search.providers import same_page_key, search_status
from agents.discovery.search.query_generation import _distinct_queries, query_key


class Response:
    def __init__(self, content, searches):
        self.content = content
        self.usage = {"server_tool_use": {"web_search_requests": searches}}


def test_no_results_not_searched_and_errors_are_told_apart():
    used = {"type": "server_tool_use", "name": "web_search", "input": {"query": "q"}}
    assert search_status(Response([used], 1), query="q", results=3)["status"] == "results"
    assert search_status(Response([used], 1), query="q", results=0)["status"] == "no_results"
    assert search_status(Response([], 0), query="q", results=0)["status"] == "not_searched"
    error = {"type": "web_search_tool_result",
             "content": {"type": "web_search_tool_result_error", "error_code": "unavailable"}}
    got = search_status(Response([used, error], 1), query="q", results=0)
    assert got["status"] == "search_error" and got["errors"] == ["unavailable"]


def test_a_rewritten_query_is_recorded():
    used = {"type": "server_tool_use", "name": "web_search",
            "input": {"query": "water reuse arizona 2027"}}
    got = search_status(Response([used], 1), query="water reuse Arizona", results=1)
    assert got["searched_as"] == "water reuse arizona 2027"


def test_one_page_with_tracking_or_a_slash_is_one_result():
    assert same_page_key("https://www.x.org/a/?utm_source=n#top") == same_page_key("https://x.org/a")
    assert same_page_key("https://x.org/a?id=2") != same_page_key("https://x.org/a?id=3")


def test_the_same_words_in_another_order_are_one_search():
    assert query_key("Water reuse conference Arizona") == query_key("Arizona, water-reuse conference")
    assert _distinct_queries(["Water reuse conference Arizona",
                              "arizona water reuse conference", "desalination summit"]) == [
        "Water reuse conference Arizona", "desalination summit"]


def test_a_list_or_a_lead_is_read_for_names_never_fetched_as_its_own_page():
    from agents.discovery.search.actor_official import HARVESTABLE_REASON
    from agents.discovery.search.triage import _compact_gate_schema, _gate_decision_from_item

    assert "kind" in _compact_gate_schema()["properties"]["candidates"]["items"]["required"]
    for kind in ("list", "lead"):
        decision = _gate_decision_from_item(
            {"fetch": True, "kind": kind, "reason": "Names water startups"},
            url="https://x.org/top-10", entity_type="actor")
        assert decision.is_entity_type is False
        assert HARVESTABLE_REASON.search(decision.reason)
    own = _gate_decision_from_item({"fetch": True, "kind": "own_page", "reason": "About page"},
                                   url="https://x.org/about", entity_type="actor")
    assert own.is_entity_type is True


def test_event_and_people_leads_are_kept_unverified_and_never_fetched():
    from types import SimpleNamespace

    from agents.discovery.search.triage import (
        EVENT_TRIAGE_SYSTEM_PROMPT, PERSON_TRIAGE_SYSTEM_PROMPT, _gate_decision_from_item,
        _gate_item_schema, unverified_leads)

    assert "kind" in _gate_item_schema()["required"]
    assert "conference biography" in PERSON_TRIAGE_SYSTEM_PROMPT
    assert "unverified lead" in EVENT_TRIAGE_SYSTEM_PROMPT
    bio = _gate_decision_from_item({"fetch": True, "kind": "lead",
                                    "reason": "Speaker bio at a water summit"},
                                   url="https://summit.org/speakers/ana", entity_type="person")
    assert bio.is_entity_type is False
    rows = [SimpleNamespace(entity_type="person", url="https://summit.org/speakers/ana",
                            title="Ana Ruiz", triage_verdict="rejected",
                            triage_reason=bio.reason),
            SimpleNamespace(entity_type="person", url="https://uni.edu/ana", title="Ana",
                            triage_verdict="accepted", triage_reason="own profile")]
    leads = unverified_leads(rows)
    assert [(l["kind"], l["url"]) for l in leads] == [("lead", "https://summit.org/speakers/ana")]


def test_each_speaker_and_organisation_keeps_its_own_quote():
    from datetime import UTC, datetime

    from agents.discovery.page_facts import EVENT_FACT_FIELDS, verify_facts

    html = ("<p>Welcome to the 2027 Water Summit.</p><p>Speakers include Ana Ruiz of the "
            "University of Arizona.</p><p>Bo Li, DOE, closes the day.</p>"
            "<p>Sponsored by Xylem.</p>")
    facts = verify_facts({"speakers": ["Ana Ruiz, University of Arizona", "Bo Li, DOE"],
                          "participating_organizations": ["Xylem", "Invented Corp"],
                          "evidence": {}},
                         html=html, source_url="https://summit.org", read_at=datetime.now(UTC),
                         fields=EVENT_FACT_FIELDS)
    speakers = facts["evidence"]["speakers"]["items"]
    assert [s["item"] for s in speakers] == ["Ana Ruiz, University of Arizona", "Bo Li, DOE"]
    assert "Ana Ruiz" in speakers[0]["quote"] and "Bo Li" in speakers[1]["quote"]
    assert "Ana Ruiz" not in speakers[1]["quote"]
    orgs = facts["evidence"]["participating_organizations"]
    assert [o["item"] for o in orgs["items"]] == ["Xylem"] and orgs["items_dropped"] == 1


def test_a_named_organisation_keeps_the_results_words_and_a_suggested_site_stays_unverified():
    from agents.discovery.search.actor_official import harvest_leads

    results = [{"url": "https://news.example/water-grants", "title": "Water grants announced",
                "snippet": "AquaTech Labs (aquatechlabs.com) and Desert Reuse Co. won awards."}]

    class Model:
        def extract_with_tool(self, **kw):
            return {"organisations": [
                {"name": "AquaTech Labs", "website": "https://aquatechlabs.com",
                 "source_url": results[0]["url"], "why": "grant winner",
                 "snippet": "AquaTech Labs (aquatechlabs.com)", "website_status": "shown_in_result"},
                {"name": "Desert Reuse Co.", "website": "https://desertreuse.org",
                 "source_url": results[0]["url"], "why": "grant winner",
                 "snippet": "Desert Reuse Co. won awards", "website_status": "shown_in_result"},
                {"name": "Invented Water Group", "website": None,
                 "source_url": results[0]["url"], "why": "x", "snippet": "",
                 "website_status": "none"}]}

    leads = {lead.name: lead for lead in harvest_leads(Model(), results, topic="water",
                                                         area="Arizona")}
    assert set(leads) == {"AquaTech Labs", "Desert Reuse Co."}     # not in the result: dropped
    assert leads["AquaTech Labs"].website == "https://aquatechlabs.com/"
    assert leads["AquaTech Labs"].website_status == "shown_in_result"
    desert = leads["Desert Reuse Co."]                  # its site is not in the result
    assert desert.website is None and desert.website_status == "suggested"
    assert desert.suggested_website == "https://desertreuse.org/"
    assert desert.snippet == "Desert Reuse Co. won awards"


def test_discovery_never_fills_a_trl_or_funding_summary_and_holds_free_text_to_the_page():
    from agents.discovery.legacy_fields import ground_record

    page = ("Desert Reuse Co. builds membrane systems for water reuse. It runs the Tucson "
            "Pilot Plant with Pima County. Research and pilot deployment.")
    record = {"name": "Desert Reuse Co.", "estimated_trl": 7,
              "funding_summary": "Raised $5M Series A in 2025.",
              "primary_technical_focus": "membrane systems for water reuse",
              "current_activities": "It runs the Tucson Pilot Plant with Pima County. "
                                    "It also operates a desalination plant in Chile.",
              "key_constraints": "Limited by state permits.",
              "primary_lifecycle_role": "pilot deployment"}
    out, changed = ground_record(record, page)
    assert out["estimated_trl"] is None and out["funding_summary"] is None
    assert out["primary_technical_focus"] == "membrane systems for water reuse"
    assert out["current_activities"] == "It runs the Tucson Pilot Plant with Pima County."
    assert out["key_constraints"] is None
    assert out["primary_lifecycle_role"] == "pilot deployment"
    assert set(changed) == {"estimated_trl", "funding_summary", "current_activities",
                            "key_constraints"}


def test_the_approved_parts_of_members_size_international_links_and_working_groups_are_kept():
    from agents.common.fact_parts import clean_parts, part_schema

    assert clean_parts("member_types", {"member_types": ["utilities"], "member_count": "450",
                                        "count_date": "2025"}) == {
        "member_types": ["utilities"], "member_count": 450, "count_date": "2025"}
    size = clean_parts("ownership_and_size", {"employees": 13000, "employees_year": "2024",
                                              "revenue": "$3.1B", "revenue_year": "2023"})
    assert size["employees_year"] == "2024" and size["revenue_year"] == "2023"
    link = clean_parts("international_connection", {
        "partner": "University of Nairobi", "country": "Kenya", "connection_type": "project",
        "program": "Drip trials", "description": "Field trials.", "dates": "2023-2025"})
    assert link["program"] == "Drip trials" and link["dates"] == "2023-2025"
    group = part_schema("current_initiative_working_group")["properties"]
    assert group["standards"]["type"] == "array" and "kind" in group
