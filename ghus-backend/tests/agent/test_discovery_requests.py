"""Actor discovery runs only for what a person asked for.

"For three months keep me updated on actors in energy in the Northeast,
especially battery storage" must search for exactly that, judge candidates
against exactly that, and add no more than the request allows.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from types import SimpleNamespace

import pytest

from agents.collection.subscriptions import Subscription
from agents.discovery.search.actor_quality import (
    ACCEPT,
    REJECT,
    REVIEW,
    QualityConfig,
    Scope,
    assess_actor,
    mentions_focus,
)
from agents.discovery.search.discovery_request import (
    DiscoveryRequest,
    DiscoveryRequestError,
    apply_new_actor_cap,
    request_actor_queries,
)
from agents.discovery.search.phase2 import _with_found_for_topic

SECTORS = [{"code": "ENERGY", "name": "Energy Transition"}, {"code": "AGRI", "name": "Agriculture"}]


def _subscription(**overrides) -> Subscription:
    base = {
        "subscription_id": "req-1",
        "start_date": date(2026, 10, 1),
        "end_date": date(2026, 12, 31),
        "cadence": "weekly",
        "requested_via": "discovery_page",
        "title": "Energy actors in the Northeast",
        "sector_codes": ("ENERGY",),
        "region_code": "northeast",
        "focus_terms": ("battery storage",),
        "max_new_actors_per_run": 5,
    }
    return Subscription(**{**base, **overrides})


# ----------------------------------------------------------- the request itself

def test_a_region_request_searches_its_states():
    request = DiscoveryRequest.from_subscription(_subscription())
    assert set(request.states) == {"CT", "ME", "MA", "NH", "NY", "RI", "VT"}
    assert "New York" in request.geographies()
    assert request.max_new_actors == 5


def test_a_state_and_city_request_searches_that_place():
    request = DiscoveryRequest.from_subscription(
        _subscription(region_code=None, state_code="Texas", city="Houston"))
    assert request.states == ("TX",)
    assert request.geographies() == ["Houston Texas"]


def test_a_request_by_topic_searches_that_topics_sector():
    request = DiscoveryRequest.from_subscription(
        _subscription(sector_codes=(), topic_ids=("t-agri",)),
        topic_codes={"t-agri": "AGRI"},
    )
    assert request.sector_codes == ("AGRI",)


@pytest.mark.parametrize("overrides", [
    {"region_code": "atlantis"},
    {"region_code": None, "state_code": "Narnia"},
])
def test_an_unknown_place_is_refused_rather_than_guessed(overrides):
    with pytest.raises(DiscoveryRequestError):
        DiscoveryRequest.from_subscription(_subscription(**overrides))


def test_an_unknown_topic_is_refused():
    with pytest.raises(DiscoveryRequestError, match="unknown topic"):
        DiscoveryRequest.from_subscription(_subscription(sector_codes=(), topic_ids=("t-x",)))


# -------------------------------------------------------------------- queries

def test_queries_are_about_the_request_and_nothing_else():
    request = DiscoveryRequest.from_subscription(_subscription())
    queries, metadata = request_actor_queries(request, SECTORS, max_queries=20)
    assert 0 < len(queries) <= 20
    assert all("battery storage" in q for q in queries)
    assert not any("agricultur" in q.lower() for q in queries)
    states = ("Connecticut", "Maine", "Massachusetts", "New Hampshire", "New York",
              "Rhode Island", "Vermont")
    assert all(any(state in q for state in states) for q in queries)
    assert metadata["selected_hubs"] == []          # no hub grid at all
    assert metadata["discovery_request"]["title"] == "Energy actors in the Northeast"
    assert metadata["use_case_queries"]


def test_without_sub_topic_terms_the_topic_name_is_searched():
    request = DiscoveryRequest.from_subscription(_subscription(focus_terms=()))
    queries, _ = request_actor_queries(request, SECTORS, max_queries=8)
    assert all("energy transition" in q for q in queries)


def test_a_single_word_is_searched_with_its_subject_never_alone():
    """"electrolysis" alone found hair-removal schools for a hydrogen request (31 Dec 2026)."""
    hydrogen = DiscoveryRequest.from_subscription(_subscription(focus_terms=("clean hydrogen", "electrolysis")))
    queries, _ = request_actor_queries(hydrogen, SECTORS, max_queries=20)
    assert [q for q in queries if "electrolysis" in q]
    assert all("electrolysis energy transition" in q for q in queries if "electrolysis" in q)
    assert not any("clean hydrogen energy" in q for q in queries)     # a full topic stays as written
    alone = DiscoveryRequest.from_subscription(_subscription(focus_terms=("electrolysis",)))
    assert alone.search_themes(SECTORS) == ["electrolysis energy transition"]
    agri = DiscoveryRequest.from_subscription(_subscription(sector_codes=("AGRI",), focus_terms=("agriculture",)))
    assert agri.search_themes(SECTORS) == ["agriculture"]           # never a word twice


def test_a_cap_trims_depth_not_whole_states():
    request = DiscoveryRequest.from_subscription(_subscription())
    queries, _ = request_actor_queries(request, SECTORS, max_queries=12)
    states_reached = {s for s in request.geographies() if any(s in q for q in queries)}
    assert len(states_reached) == len(request.geographies())


def test_the_query_generator_uses_the_request_instead_of_the_hub_grid(tmp_path):
    from pathlib import Path

    from agents.discovery.search.query_generation import QueryGenerator

    request = DiscoveryRequest.from_subscription(_subscription())
    root = Path(__file__).resolve().parents[2]
    bundle = QueryGenerator(None, {"request_query_limit": 10}).generate(
        "actor", session=None, project_root=root, request=request)
    assert bundle.metadata["discovery_request"]["subscription_id"] == "req-1"
    assert all("battery storage" in q for q in bundle.queries)


# ---------------------------------------------------------------- the judging

RUBRIC = {
    name: {"present": True, "evidence": "Runs grid-scale battery storage pilots with utilities."}
    for name in ("own_organisational_page", "real_operating_entity", "use_cases",
                 "research_development_or_programmes", "partnerships_or_tech_transfer",
                 "sector_coverage")
}
RECORD = {
    "name": "Northeast Storage Lab", "website": "https://nestorage.org",
    "description": "Northeast Storage Lab is a research centre in Boston. It tests grid-scale "
                   "battery systems with regional utilities.",
    "state": "Massachusetts",
    "actor_type": "research_center",
}


def _verdict(record=RECORD, rubric=RUBRIC, sectors=("ENERGY",)):
    request = DiscoveryRequest.from_subscription(_subscription())
    return assess_actor(score=0.92, page_url="https://nestorage.org/about", record=record,
                        rubric=rubric, config=QualityConfig(),
                        scope=request.quality_scope(), record_sector_codes=sectors)


def test_a_strong_on_request_actor_is_accepted():
    assert _verdict().band == ACCEPT


def test_a_state_written_as_a_name_is_still_checked_against_the_region():
    verdict = _verdict(record={**RECORD, "state": "California"})
    assert verdict.band == REJECT
    assert "outside_requested_region" in verdict.gates_failed


def test_a_region_alone_bounds_the_area():
    scope = Scope(sector_codes=("ENERGY",), region_code="northeast")
    assert "NY" in scope.allowed_states and "TX" not in scope.allowed_states


def test_an_actor_that_never_touches_the_sub_topic_is_held_not_accepted():
    off_focus = {k: {**v, "evidence": "Runs offshore wind training programmes."}
                 for k, v in RUBRIC.items()}
    record = {**RECORD, "description": "Northeast Wind Lab is a research centre in Boston. "
                                       "It trains offshore wind technicians."}
    verdict = _verdict(record=record, rubric=off_focus)
    assert verdict.band == REVIEW
    assert "focus_unconfirmed" in verdict.gates_failed


def test_focus_matching_uses_word_stems():
    assert mentions_focus(("battery storage",), {"description": "Batteries and storage."}, {})
    assert not mentions_focus(("battery storage",), {"description": "Battery recycling."}, {})


# ----------------------------------------------------- the topic and the reason

def test_why_it_matched_names_the_request():
    context = {"candidate_topics": {"https://nestorage.org/about": {
        "topic_id": "t-energy", "code": "ENERGY",
        "request_title": "Energy actors in the Northeast"}}}
    record = _with_found_for_topic(dict(RECORD), context, "https://nestorage.org/about",
                                   ("ENERGY",), RUBRIC)
    assert record["topic_id"] == "t-energy"
    assert record["match_strength"] == "strong"
    assert "discovery request 'Energy actors in the Northeast'" in record["match_reason"]
    assert record["match_reason"].startswith("Runs grid-scale battery storage")


# ------------------------------------------------------------------- the cap

@dataclass(frozen=True)
class _Candidate:
    candidate_id: str
    url: str
    score_band: str | None
    fit_score: float | None
    triage_verdict: str = "review"
    triage_reason: str | None = None


@dataclass(frozen=True)
class _Page(_Candidate):
    score_breakdown: dict | None = None
    record_preview: dict | None = None


def test_one_run_adds_no_more_than_the_request_allows():
    candidates = [
        _Candidate("a", "u/a", "review", 0.80),
        _Candidate("b", "u/b", "auto_high", 0.90),
        _Candidate("c", "u/c", "review", 0.60),
        _Candidate("d", "u/d", "auto_low", 0.20, "rejected"),
        _Candidate("e", "u/e", "review", 0.70),
    ]
    result, held = apply_new_actor_cap(candidates, 2)
    assert held == 2
    bands = {c.candidate_id: c.score_band for c in result}
    assert bands == {"a": "review", "b": "auto_high", "c": None, "d": "auto_low", "e": None}
    capped = next(c for c in result if c.candidate_id == "c")
    assert capped.triage_verdict == "capped" and "at most 2" in capped.triage_reason
    assert [c.candidate_id for c in result] == ["a", "b", "c", "d", "e"]  # order kept


def test_what_the_request_did_not_ask_for_never_takes_the_place_of_a_match():
    """30 Dec 2026, a real run for one university hydrogen center in Illinois: the only place
    went to an undergraduate programme, set aside afterwards, while an electrochemistry
    institute that matched was held back. The request added nothing."""
    def page(cid, name, fit, *, met="yes", priority=0.4):
        return _Page(cid, f"u/{cid}", "review", fit, score_breakdown={"priority_score": priority},
                     record_preview={"name": name, "request_checks": {"requirements": [
                         {"requirement": "University research center on clean hydrogen", "met": met}]}})

    pages = [page("reu", "Research Experiences for Undergraduates", 0.85, met="no", priority=0.49),
             page("anl", "Argonne National Laboratory", 0.95, priority=0.9),
             page("i2cner", "Electrochemical Energy Conversion, I2CNER", 0.775),
             page("kenis", "Kenis Group", 0.70, met="unclear")]

    def kept(cap):
        result, _held = apply_new_actor_cap(
            pages, cap, already_known=lambda c: c.record_preview["name"].startswith("Argonne"))
        return [c.candidate_id for c in result if c.score_band]

    assert kept(1) == ["i2cner"]                          # not the programme, not the one already held
    assert kept(2) == ["i2cner", "kenis"]                 # "unclear" still goes to a person
    assert kept(4) == ["reu", "anl", "i2cner", "kenis"]   # with room, still recorded as set aside


# ------------------------------------------- the real pipeline, run for a request

def test_a_requested_run_searches_only_what_was_asked(monkeypatch, tmp_path):
    """run_search_triage with a request: the hub grid is never consulted."""

    from argparse import Namespace
    from pathlib import Path

    from agents.common.run_log import InMemoryRunLog
    from agents.discovery.search import run as search_run
    from agents.discovery.search.query_generation import QueryGenerator
    from agents.discovery.search.store import InMemorySearchCandidateStore
    from tests.agent.test_agents_open_web_discovery import (
        RecordingTriageClient,
        StaticSearchProvider,
        _install_open_web_config,
    )

    _install_open_web_config(monkeypatch, request_query_limit=8, fetch_enabled=False)
    root = Path(__file__).resolve().parents[2]
    request = DiscoveryRequest.from_subscription(_subscription())
    provider = StaticSearchProvider({})
    args = Namespace(entity="actor", live=False, offline=True, discovery_request=request,
                     report_out=str(tmp_path / "r.md"),
                     rejection_report_out=str(tmp_path / "rej.md"),
                     audit_out=str(tmp_path / "a.csv"))
    result = search_run.run_search_triage(
        args, root=root, run_log=InMemoryRunLog(), store=InMemorySearchCandidateStore(),
        search_provider=provider, query_generator=QueryGenerator(None, {"request_query_limit": 8}),
        triage_client=RecordingTriageClient(),
    )
    searched = [query for query, _ in provider.calls]
    assert searched and len(searched) <= 8
    assert all("battery storage" in q for q in searched)
    assert result["stats"]["discovery_request_title"] == "Energy actors in the Northeast"


def test_an_organization_request_cannot_scope_event_discovery(monkeypatch, tmp_path):
    """A request finds what it was made for: an organization request never runs events."""
    from argparse import Namespace
    from pathlib import Path

    from agents.common.run_log import InMemoryRunLog
    from agents.discovery.search import run as search_run
    from agents.discovery.search.store import InMemorySearchCandidateStore
    from tests.agent.test_agents_open_web_discovery import (
        StaticSearchProvider,
        _install_open_web_config,
    )

    _install_open_web_config(monkeypatch)
    args = Namespace(entity="event", live=False, offline=True,
                     discovery_request=DiscoveryRequest.from_subscription(_subscription()),
                     report_out=str(tmp_path / "r.md"), rejection_report_out=None,
                     audit_out=str(tmp_path / "a.csv"))
    with pytest.raises(ValueError, match="finds actors, not events"):
        search_run.run_search_triage(
            args, root=Path(__file__).resolve().parents[2], run_log=InMemoryRunLog(),
            store=InMemorySearchCandidateStore(), search_provider=StaticSearchProvider({}),
            query_generator=object(), triage_client=object(),
        )


# --------------------------------------------- events stay scheduled, US only

@pytest.mark.parametrize(("country", "outside"), [
    ("Indonesia", True), ("Australia", True), ("Canada", True),
    ("USA", False), ("United States", False), ("U.S.A.", False), ("US", False),
    ("", False), (None, False),
])
def test_an_event_is_out_of_scope_only_when_its_page_names_another_country(country, outside):
    from agents.discovery.search.phase2 import _event_explicitly_outside_us

    assert _event_explicitly_outside_us({"country": country}) is outside


# --------------------------------- accepted actors are verified, and labelled so

class _RecordingSession:
    def __init__(self):
        self.statements = []

    def execute(self, statement, params=None):
        self.statements.append((str(statement), dict(params or {})))


def test_an_agent_verification_is_labelled_and_states_its_reasons(monkeypatch):
    from agents.enrichment import decisions

    session = _RecordingSession()
    monkeypatch.setattr(decisions, "execute_canonical_write",
                        lambda s, stmt, params: s.execute(stmt, params))
    decisions.record_agent_auto_verification(
        session, actor_id="a-1", topic_id="t-1", reason="Accepted: score 0.92 ...")
    sql, params = session.statements[0]
    assert "'agent_auto_accept'" in sql and "'verified'" in sql
    assert params["decided_by"] == "discovery-agent"
    with pytest.raises(ValueError, match="reasons"):
        decisions.record_agent_auto_verification(session, actor_id="a", topic_id=None, reason=" ")


def test_promote_verifies_only_what_the_agent_accepted():
    """The verify-item path stays for everything not explicitly accepted."""
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "agents/discovery/promote.py").read_text(
        encoding="utf-8")
    branch = source[source.index("auto_accept = str("):source.index('_mapping_step(route, trace, "verify_actor")')]
    assert "record_agent_auto_verification" in branch
    assert "_insert_verify_actor_review" in branch


def test_migration_560_only_lets_the_agent_verify_with_reasons():
    from pathlib import Path

    sql = (Path(__file__).resolve().parents[2]
           / "agents/sql/560_v2_agent_auto_verification.sql").read_text(encoding="utf-8")
    block = sql[sql.index("decision_origin = 'agent_auto_accept'"):]
    assert "decision = 'verified'" in block[:300]
    assert "NULLIF(btrim(reason), '') IS NOT NULL" in block[:400]


def test_a_requested_run_carries_the_database_actor_types_to_page_scoring(monkeypatch):
    """Found by the first live run: without them the rubric stage refuses to start."""
    from pathlib import Path

    from agents.discovery.search import query_generation

    monkeypatch.setattr(query_generation, "load_actor_types",
                        lambda session: ["university", "company"])
    request = DiscoveryRequest.from_subscription(_subscription())
    bundle = query_generation.QueryGenerator(None, {"request_query_limit": 8}).generate(
        "actor", session=object(), project_root=Path(__file__).resolve().parents[2],
        request=request)
    assert bundle.metadata["actor_type_enum"] == ["university", "company"]


def test_a_duplicate_event_page_no_longer_stops_the_batch_saving():
    from dataclasses import replace

    from agents.discovery.search.models import CandidateRecord, SearchResult
    from agents.discovery.search.store import SQLSearchCandidateStore

    class Session:
        def __init__(self):
            self.rows = None

        def execute(self, statement, rows):
            self.rows = rows

        def commit(self):
            pass

    result = SearchResult(url="https://x.example/e", title="t", snippet="s",
                          provider="stub", query="q")
    duplicate = replace(
        CandidateRecord.from_result(run_id="00000000-0000-4000-8000-000000000001",
                                    entity_type="event", result=result, domain="x.example",
                                    triage_verdict="accepted", triage_reason="r", fit_score=0.8),
        score_band="duplicate", duplicate_of="00000000-0000-4000-8000-000000000002")
    session = Session()
    assert SQLSearchCandidateStore(session).write_candidates([duplicate]) == 1
    row = session.rows[0]
    assert row["score_band"] is None and row["triage_verdict"] == "duplicate"
    assert row["duplicate_of"] == "00000000-0000-4000-8000-000000000002"


def test_a_request_naming_a_kind_of_organization_searches_for_that_kind_only():
    """4 Nov 2026: a research-centre request searched 'investor ...' and kept an investor."""
    from agents.discovery.search.discovery_request import (
        DiscoveryRequest,
        request_actor_queries,
        requested_kinds,
    )

    request = DiscoveryRequest(
        subscription_id="r", title="AI in healthcare research centers in Massachusetts",
        sector_codes=("HEALTH",), focus_terms=("healthcare AI research center",
                                               "medical AI research lab"),
        states=("MA",), region_code=None, city=None, max_new_actors=10)
    assert requested_kinds(request) == ("research center", "research institute")
    queries, meta = request_actor_queries(request, [{"code": "HEALTH", "name": "Healthcare"}],
                                          max_queries=12)
    assert not any(word in q for q in queries
                   for word in ("investor", "startup", "company", "accelerator"))
    assert all("research center research center" not in q for q in queries)
    assert all(q.count("research center") <= 1 for q in meta["use_case_queries"])
    assert meta["requested_kinds"] == ["research center", "research institute"]
    # A request naming no kind still searches every kind.
    open_request = DiscoveryRequest(
        subscription_id="o", title="Water technology in the Great Lakes", sector_codes=("WATER",),
        focus_terms=("water technology",), states=("MI",), region_code=None, city=None,
        max_new_actors=10)
    assert requested_kinds(open_request) == ()
    queries, _ = request_actor_queries(open_request, [{"code": "WATER", "name": "Water"}],
                                       max_queries=16)
    assert any(q.startswith("investor") for q in queries)
    national = DiscoveryRequest(subscription_id="n", title="National labs working on batteries",
                                sector_codes=("ENERGY",), focus_terms=(), states=(),
                                region_code=None, city=None, max_new_actors=10)
    assert requested_kinds(national) == ("national laboratory",)


def test_a_lead_without_a_linked_website_is_found_by_one_search_and_its_own_page():
    """4 Nov 2026: 'Arizona Lithium' was dropped because its article had no link."""
    from types import SimpleNamespace

    from agents.discovery.search.phase2 import _search_lead_websites
    from agents.discovery.sources.base import FetchedDoc

    pages = {
        "https://en.wikipedia.org/wiki/Arizona_Lithium": "<p>Arizona Lithium is a company.</p>",
        "https://www.arizonalithium.com/research-center": (
            "<title>Arizona Lithium</title><p>Arizona Lithium Research Center in Tempe.</p>"),
    }
    source = SimpleNamespace(fetch=lambda url: FetchedDoc.from_content(
        url=url, content=pages[url], content_type="text/html"))
    calls = []

    def search(query, count=10):
        calls.append(query)
        return [SimpleNamespace(url=u) for u in pages]

    lead = SimpleNamespace(name="Arizona Lithium", website=None,
                           source_url="https://www.gpec.org/news/arizona-lithium")
    from dataclasses import dataclass

    @dataclass(frozen=True)
    class Lead:
        name: str
        website: str | None
        source_url: str

    stats = {}
    found = _search_lead_websites([Lead(lead.name, None, lead.source_url),
                                   Lead("Already Mapped Co", None, lead.source_url)],
                                  search, source, limit=4, known={"already mapped co"}, stats=stats)
    assert found[0].website == "https://www.arizonalithium.com/"
    assert found[1].website is None and calls == ['"Arizona Lithium" official website']
    assert stats["actor_lead_websites_found_by_search"] == 1
    assert _search_lead_websites([Lead("X", None, "")], None, source, limit=4, known=set(),
                                 stats={})[0].website is None


def test_a_run_without_a_session_scores_against_the_categories_and_hubs_it_is_given(
        monkeypatch, tmp_path):
    """15 Dec 2026: the new database's runner has no session, so a New Request for
    organizations stopped at the page scorer. It now passes the database's lists."""
    from argparse import Namespace
    from pathlib import Path

    from agents.common.run_log import InMemoryRunLog
    from agents.discovery.search import run as search_run
    from agents.discovery.search.query_generation import QueryGenerator
    from agents.discovery.search.store import InMemorySearchCandidateStore
    from tests.agent.test_agents_open_web_discovery import (
        RecordingTriageClient,
        StaticSearchProvider,
        _install_open_web_config,
    )

    _install_open_web_config(monkeypatch, request_query_limit=4, fetch_enabled=True)
    given = {}

    def scorer(**kw):
        given.update(actor_types=kw["actor_types"], hub_names=kw["hub_names"])
        return SimpleNamespace(candidates=kw["candidates"], attention_reasons=[])

    monkeypatch.setattr(search_run, "fetch_score_stage_actors", scorer)
    monkeypatch.setattr(search_run, "_lead_context", lambda *a, **k: {})
    args = Namespace(entity="actor", live=False, offline=True,
                     discovery_request=DiscoveryRequest.from_subscription(_subscription()),
                     report_out=str(tmp_path / "r.md"),
                     rejection_report_out=str(tmp_path / "rej.md"),
                     audit_out=str(tmp_path / "a.csv"))
    search_run.run_search_triage(
        args, root=Path(__file__).resolve().parents[2], run_log=InMemoryRunLog(),
        store=InMemorySearchCandidateStore(), search_provider=StaticSearchProvider({}),
        query_generator=QueryGenerator(None, {"request_query_limit": 4}),
        triage_client=RecordingTriageClient(),
        reference={"actor_type_enum": ["university_academic", "company"],
                   "hub_names": ["Central Valley Agriculture Hub"]})
    assert given == {"actor_types": ["university_academic", "company"],
                     "hub_names": ["Central Valley Agriculture Hub"]}


def test_every_sector_without_topics_is_refused():
    """16 Dec 2026 (GHUS): a request never runs across every sector unasked; the form sends
    the sectors the request relates to instead."""
    import pytest

    from agents.collection.discovery_requests import SubscriptionError, expand_any_sector

    codes = {"t1": "WATER", "t2": "AGRI", "t3": "ENERGY"}
    with pytest.raises(SubscriptionError):
        expand_any_sector({"title": "Startups working on drip irrigation sensors in Texas",
                           "sector_codes": ["ANY"]}, codes)
    two = expand_any_sector({"title": "Irrigation", "sector_codes": ["WATER", "AGRI"]}, codes)
    assert two["sector_codes"] == ["WATER", "AGRI"]


# ------------------------------------------- pages lost for the wrong reason (30 Dec 2026)

def test_a_site_that_moved_is_read_and_a_site_left_out_stays_out():
    """Real pages a request lost: the University of Illinois's energy institute, ASU's
    people and the NSF institute IAIFI all answer from another address."""
    from agents.discovery.search.phase2 import InMemoryDiscoveredDomainStore, check_redirect

    domains, config = InMemoryDiscoveredDomainStore(), {"actor_blocklist_domains": ["linkedin.com"]}

    def check(old, new, kind="actor"):
        return check_redirect(old, new, entity_type=kind, config=config, domain_store=domains)

    check("sustainability.illinois.edu", "isee.illinois.edu")
    check("isearch.asu.edu", "search.asu.edu", "person")
    check("iaifi.github.io", "iaifi.org")
    for refused in ("linkedin.com", "www2.linkedin.com"):
        with pytest.raises(RuntimeError, match="moved to a site the search leaves out"):
            check("lab.example.edu", refused)
    domains.touch("spam.example")
    domains.rows["spam.example"]["status"] = "blocked"
    with pytest.raises(RuntimeError, match="leaves out"):
        check("lab.example.edu", "spam.example")


@pytest.mark.parametrize("band, kind, expected", [
    ("review", "group", "review"), ("auto_high", "group", "review"),       # a person decides
    ("review", "event", "auto_low"), ("review", "person", "auto_low")])
def test_a_partnership_or_research_group_goes_to_a_person(monkeypatch, band, kind, expected):
    """"Midwestern Hydrogen Partnership" scored 1.00 and was thrown away as "a group, not an
    actor", though GHUS keeps partnerships (Association / Consortium / Network)."""
    from agents.discovery.search import phase2

    class Extractor:
        def classify(self, analysis):
            raise RuntimeError(f"actor rubric page resolved to {kind}, not an actor")

    monkeypatch.setattr(phase2, "needs_classification", lambda analysis: True)
    kept = phase2._classify_kept([_Page("c1", "u/c1", band, 1.0, record_preview={"name": "Partnership"})],
                                 {"c1": object()}, Extractor(), {}, {})[0]
    assert kept.score_band == expected
    assert ("a person decides" in kept.triage_reason) == (expected == "review")
