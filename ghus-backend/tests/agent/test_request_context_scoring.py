"""The whole request reaches the page scorers (agent optimization 4.2, 4.3; 14 Dec 2026)."""

from datetime import date
from types import SimpleNamespace

from agents.discovery.search.discovery_request import DiscoveryRequest
from agents.discovery.search.event_scoring import EventRubricExtractor
from agents.discovery.search.person_scoring import PersonRubricExtractor
from agents.discovery.sources.base import FetchedDoc


def _people_request():
    sub = SimpleNamespace(
        subscription_id="s1", title="Water reuse engineers", sector_codes=["WATER"],
        topic_ids=[], focus_terms=["water reuse"], state_code="AZ", region_code=None,
        city=None, max_new_actors_per_run=5, discovery_entity="person",
        discovery_options={"role": "engineer", "brief": "Engineers on water reuse.",
                           "criteria": {"exclusions": ["pure modelling"],
                                        "requirements": ["field projects"]}})
    return DiscoveryRequest.from_subscription(sub)


def test_a_people_request_carries_every_criterion_to_scoring():
    context = _people_request().scoring_context()
    assert context["exclusions"] == ["pure modelling"]
    assert context["requirements"] == ["field projects"]
    assert context["role"] == "engineer" and context["description"]


class Capture:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        return self.answer


def test_person_scoring_is_told_the_request_and_its_exclusions():
    client = Capture({})
    doc = FetchedDoc.from_content(url="https://u.edu/p", content="<p>Prof. A</p>",
                                  content_type="text/html")
    try:
        PersonRubricExtractor(client).extract(doc, sector_codes=["WATER"], hub_names=[],
                                              held_actor_names=[],
                                              request_context=_people_request()
                                              .scoring_context())
    except Exception:  # noqa: BLE001 - the empty answer is refused; the prompt is what matters
        pass
    cached = client.calls[0]["cached_user"]
    assert "pure modelling" in cached and "request_rule" in cached


def test_event_scoring_uses_the_requests_own_dates():
    client = Capture({})
    doc = FetchedDoc.from_content(url="https://e.org/summit", content="<p>Summit</p>",
                                  content_type="text/html")
    try:
        EventRubricExtractor(client).extract(
            doc, sector_codes=["WATER"], hub_names=[], run_date=date(2026, 12, 14),
            request_context={"date_from": "2027-03-01", "date_to": "2027-06-30"})
    except Exception:  # noqa: BLE001
        pass
    user = client.calls[0]["user"]
    assert "on or after 2027-03-01 and on or before 2027-06-30" in user
    assert "THIS edition" in user


# 14 Dec 2026: organization scoring judges the page against the whole request.

def test_organization_scoring_asks_identity_and_each_requirement_only_with_a_request():
    from agents.discovery.search.actor_scoring import actor_rubric_record_schema

    plain = actor_rubric_record_schema(actor_types=["company"], sector_codes=["water"],
                                       hub_names=[])
    asked = actor_rubric_record_schema(actor_types=["company"], sector_codes=["water"],
                                       hub_names=[], with_checks=True)
    assert "checks" not in plain["properties"] and plain["required"] == ["rubric", "record"]
    assert asked["required"] == ["rubric", "record", "checks"]
    assert set(asked["properties"]["checks"]["properties"]) == {"identity", "requirements"}


def test_a_page_failing_a_request_check_goes_to_a_person():
    from agents.discovery.search.actor_scoring import clean_checks, request_check_hold

    assert request_check_hold({}) is None                       # no request: unchanged
    ok = clean_checks({"identity": "own_page", "requirements": [
        {"requirement": "In Arizona", "met": "yes", "evidence": "Tempe, AZ"},
        {"requirement": "Water reuse", "met": "unclear"}]})
    assert request_check_hold(ok) is None                       # unclear is not a failure
    assert "Arizona" in request_check_hold(clean_checks({"identity": "own_page", "requirements": [
        {"requirement": "In Arizona", "met": "no", "evidence": "Based in Ohio"}]}))
    assert request_check_hold(clean_checks({"identity": "several_organisations",
                                            "requirements": []}))


def test_an_analysis_cached_for_one_request_is_never_reused_for_another():
    from agents.discovery.search.phase2 import _with_request

    assert _with_request("v7", None) == "v7" and _with_request("v7", {}) == "v7"
    a = _with_request("v7", {"topics": ["water reuse"]})
    b = _with_request("v7", {"topics": ["solar"]})
    assert a != b and a.startswith("v7.r")


def test_the_organisation_scorer_is_sent_the_whole_request_and_must_answer_the_checks():
    """15 Dec 2026: the runtime call itself, as the scorer sends it."""
    import json

    from agents.discovery.sources.base import FetchedDoc
    from agents.discovery.search.actor_scoring import ActorRubricExtractor, REQUEST_RULE
    from agents.discovery.search.discovery_request import DiscoveryRequest
    from tests.agent.test_agents_actor_rubric_pipeline import StubToolClient, _analysis_payload

    request = DiscoveryRequest(subscription_id="s", title="Water reuse in Arizona",
                               sector_codes=("WATER",), focus_terms=("water reuse",),
                               states=("AZ",), city="Tucson",
                               brief="Utilities and labs running reuse pilots",
                               criteria=(("organization_types", ("utility", "laboratory")),))
    payload = {**_analysis_payload(), "checks": {"identity": "own_page", "requirements": [
        {"requirement": "in Arizona", "met": "yes", "evidence": "Tucson, Arizona"}]}}
    client = StubToolClient(payload)
    analysis = ActorRubricExtractor(client).extract(
        FetchedDoc.from_content(url="https://example.org/about", content="Example Utility"),
        actor_types=["company"], sector_codes=["WATER"], hub_names=["Hub"],
        request_context=request.scoring_context())
    call = client.calls[0]
    sent = json.loads(call["cached_user"])
    assert sent["request"]["city"] == "Tucson" and sent["request"]["places"] == ["AZ"]
    assert sent["request"]["description"] == "Utilities and labs running reuse pilots"
    assert sent["request"]["organization_types"] == ["utility", "laboratory"]
    assert sent["request_rule"] == REQUEST_RULE
    assert "checks" in call["input_schema"]["required"]
    assert analysis.checks["identity"] == "own_page"
