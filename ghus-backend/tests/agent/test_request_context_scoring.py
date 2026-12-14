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
