"""A one-line New Request is searched for its own topics (15 Dec 2026)."""
from agents.discovery.search.discovery_request import (
    DiscoveryRequest, request_actor_queries, terms_from_title)

TITLE = ("University research centers and institutes in Texas working on agricultural water "
         "management, irrigation efficiency and water reuse for farming")
WATER = [{"code": "WATER", "name": "Water"}]


def test_the_topics_are_kept_and_the_kinds_and_place_dropped():
    assert terms_from_title(TITLE, ["TX"]) == [
        "agricultural water management", "irrigation efficiency", "water reuse for farming"]
    assert terms_from_title("Startups in Arizona working on critical minerals", ["AZ"]) == [
        "critical minerals"]


def test_a_request_with_no_terms_is_searched_for_its_titles_topics():
    request = DiscoveryRequest(subscription_id="r", title=TITLE, sector_codes=("WATER",), states=("TX",))
    queries, plan = request_actor_queries(request, WATER)
    assert all("Texas" in q for q in queries)
    for topic in ("agricultural water management", "irrigation efficiency", "water reuse for farming"):
        # every topic with every kind asked (university, research center, research institute)
        assert len([q for q in queries if topic in q]) == 3, (topic, queries)
    assert not any(q.split()[0] in ("startup", "company", "investor") for q in queries)


def test_terms_the_form_sent_still_win():
    request = DiscoveryRequest(subscription_id="r", title=TITLE, sector_codes=("WATER",),
                               states=("TX",), focus_terms=("desalination",))
    assert request.themes(WATER) == ["desalination"]


def test_the_scorer_judges_pages_against_the_titles_topics():
    request = DiscoveryRequest(subscription_id="r", title=TITLE, sector_codes=("WATER",), states=("TX",))
    assert request.scoring_context()["topics"] == [
        "agricultural water management", "irrigation efficiency", "water reuse for farming"]
