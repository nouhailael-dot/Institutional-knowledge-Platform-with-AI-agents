"""UM6P's needs, from its institutional deck, guide the agents (18 Dec 2026).

1. The UM6P/OCP Connection check knows UM6P's units by name.
2. Standing requests per need are saved Paused, and only with --live.
3. The topic step and the event query writer get UM6P's own words for the field.
4. The scoring call names the needs a page serves; they add to priority and to why
   a record matched, and never fill the record.
"""
import copy
import re
from datetime import date
from pathlib import Path

import pytest

from agents.collection import discovery_requests as dr
from agents.collection import field_standard as fs
from agents.common import um6p_profile
from agents.discovery.search import actor_scoring as sc
from agents.discovery.search.discovery_request import DiscoveryRequest
from agents.discovery.search.request_topics import with_planned_topics

ROOT = Path(__file__).resolve().parents[2]


# ------------------------------------------------------------ 1. unit names

@pytest.mark.parametrize("text", [
    "Partnered with Green Energy Park on solar module testing (2025).",
    "A research agreement with Africa Business School.",
    "Alumni of the 1337 coding school run the lab.",
    "Selected for Filaha Innovation's agtech programme.",
    "Work with the Lycée Mohammed VI d’Excellence.",
    "Co-designed with SIL CoopLab.",
    "UM6P-led consortium", "OCP's foundation", "INNOVX",
])
def test_a_page_naming_um6p_or_one_of_its_units_names_um6p(text):
    assert um6p_profile.entity_pattern().search(text)
    assert not fs.grade("actor", "um6p_ocp_connection", text, quotes=[text])


@pytest.mark.parametrize("text", [
    "A member of Plug and Play Tech Center.",      # a US accelerator of its own
    "Story School alumni", "Asari Farms", "Joined the Explorer programme",
    "a Moroccan partner",
])
def test_names_other_organisations_use_too_do_not_count_alone(text):
    assert not um6p_profile.entity_pattern().search(text)
    assert fs.grade("actor", "um6p_ocp_connection", text, quotes=[text])


def test_the_readers_are_told_um6ps_units():
    assert "Green Energy Park" in fs.standard("actor", "um6p_ocp_connection").bring
    from agents.collection.field_specs import SPECS

    spec = next(s for s in SPECS if s.key == "um6p_ocp_connection")
    assert "Green Energy Park" in spec.criteria()
    # Still one search for the box.
    assert len(spec.searches) == 1 and '"Green Energy Park"' in spec.searches[0]


# ------------------------------------------------------- 2. standing requests

def _script():
    import importlib.util

    path = ROOT / "scripts" / "um6p_standing_requests.py"
    spec = importlib.util.spec_from_file_location("um6p_standing_requests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


NEW_DATABASE_SECTORS = {"AGRI", "WATER", "ENERGY", "HEALTH", "MINING", "CHEM", "SUSTAIN",
                        "AI", "CHEMISTRY", "FINANCE"}


def test_every_standing_request_passes_the_pages_own_rules():
    script = _script()
    start = date.today()
    drafts = script.drafts(start=start, days=180, cadence="monthly", per_run=10, email=None)
    assert len(drafts) == len(um6p_profile.standing_requests()) >= 6
    needs = set(um6p_profile.need_names())
    for item, draft in zip(um6p_profile.standing_requests(), drafts):
        assert item["need"] in needs
        fields = dr._draft_fields(draft)
        assert set(fields["sector_codes"]) <= NEW_DATABASE_SECTORS
        assert 1 <= len(fields["focus_terms"]) <= dr.MAX_FOCUS_TERMS
        assert fields["discovery_entity"] == "actor"


class _Cursor:
    def __init__(self, titles=()):
        self.titles = [{"title": t} for t in titles]

    def execute(self, sql, params=None):
        pass

    def fetchall(self):
        return self.titles


def test_saved_paused_and_only_live(monkeypatch):
    script = _script()
    made, paused = [], []

    def create(cur, draft, *, owner, live):
        made.append((draft["title"], live))
        return {"live": live, "subscription_id": "id-" + str(len(made)) if live else None,
                "queries": ["q"]}

    monkeypatch.setattr(script.directory_requests, "create", create)
    monkeypatch.setattr(script.store, "change_status",
                        lambda cur, rid, action, **kw: paused.append((rid, action, kw["live"])))
    drafts = script.drafts(start=date.today(), days=30, cadence="monthly", per_run=5, email=None)
    first = drafts[0]["title"]
    report = script.save(_Cursor([first]), drafts, owner=None, live=False)
    assert report[0]["outcome"] == "already saved"
    assert all(not live for _, live in made) and paused == []
    made.clear()
    report = script.save(_Cursor(), drafts[:2], owner="u1", live=True)
    assert [r["outcome"] for r in report] == ["saved, Paused"] * 2
    assert [p[1] for p in paused] == ["pause", "pause"]


def test_live_needs_an_owner():
    with pytest.raises(SystemExit):
        _script().main(["--live"])


# ------------------------------------------------------------ 3. UM6P's words

class _Client:
    def __init__(self):
        self.calls = []

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        return {"topics": ["soil health sensors", "precision fertilization", "crop phenotyping"]}


def test_the_topic_step_gets_um6ps_words_for_the_field_only_when_it_is_one_of_its_themes():
    import json

    client = _Client()
    with_planned_topics(DiscoveryRequest(subscription_id="r", title="Agtech startups",
                                         sector_codes=("AGRI",)), client)
    asked = json.loads(client.calls[0]["user"])
    assert "soil health" in asked["um6p_terms"]
    assert "um6p_terms" in client.calls[0]["system"]
    client = _Client()
    with_planned_topics(DiscoveryRequest(subscription_id="r", title="Banks",
                                         sector_codes=("FINANCE",)), client)
    assert "um6p_terms" not in json.loads(client.calls[0]["user"])


def test_terms_follow_the_words_of_the_request_never_its_sector_alone():
    assert "green hydrogen" in um6p_profile.terms_for(["ENERGY"], "Green hydrogen researchers")
    assert "desalination" in um6p_profile.terms_for([], "companies doing desalination")
    assert um6p_profile.terms_for(["FINANCE"], "community banks") == ()
    # 22 Dec 2026 test: words given by field widened the subject.
    assert um6p_profile.terms_for(["ENERGY"]) == ()
    assert um6p_profile.terms_for(["SUSTAIN"], "Edtech conferences in the northeast") == ()


# ------------------------------------------------------------ 4. fit to UM6P

def _anchor_rubric():
    return copy.deepcopy(sc.ACTOR_RUBRIC_ANCHORS[0]["rubric"])


def test_the_scoring_call_asks_which_needs_the_page_serves():
    schema = sc.actor_rubric_record_schema(actor_types=["company"], sector_codes=["MINING"],
                                           hub_names=["H"])
    rubric = schema["properties"]["rubric"]
    assert "um6p_matches" in rubric["required"]
    assert rubric["properties"]["um6p_matches"]["items"]["properties"]["name"]["enum"] \
        == um6p_profile.need_names()


def test_an_answer_from_before_the_needs_is_still_valid_and_an_unlisted_need_is_dropped():
    old = _anchor_rubric()
    old.pop("um6p_matches")
    sc._validate_rubric(old, sector_codes=["MINING"],
                        hub_names=[old["hub_matches"][0]["name"]])
    new = _anchor_rubric()
    new["um6p_matches"].append({"name": "Invented need", "evidence": "x"})
    cleaned = sc._drop_unlisted_matches({"rubric": new}, sector_codes=["MINING"],
                                        hub_names=[new["hub_matches"][0]["name"]])
    assert [r["name"] for r in cleaned["rubric"]["um6p_matches"]] == [
        "Research partner: geology and sustainable mining"]


def test_a_need_served_raises_priority_and_says_why():
    fits, plain = _anchor_rubric(), _anchor_rubric()
    plain["um6p_matches"] = []
    with_fit = sc.score_actor_rubric(fits, existing_actor_count=0, config={})
    without = sc.score_actor_rubric(plain, existing_actor_count=0, config={})
    assert with_fit.priority == pytest.approx(without.priority + 0.10)
    # Relevance, which decides the band, does not change.
    assert with_fit.total == without.total
    line = sc.um6p_fit_line(fits)
    assert line.startswith("Fits UM6P: Research partner: geology and sustainable mining (")
    assert sc.um6p_fit_line(plain) == "" and sc.um6p_fit_line(None) == ""


def test_the_configured_priority_weights_include_um6p_fit_and_sum_to_one():
    import yaml

    config = yaml.safe_load((ROOT / "agents/config/sources.yaml").read_text(encoding="utf-8"))
    section = next(v for v in config.values()
                   if isinstance(v, dict) and "actor_priority_rubric_weights" in v)
    weights = sc.actor_priority_weights(section)
    assert weights["um6p_fit"] == 0.10
    assert weights == sc.DEFAULT_PRIORITY_WEIGHTS


def test_the_reason_a_record_matched_names_the_need():
    from agents.discovery.search.phase2 import _with_found_for_topic

    record = _with_found_for_topic(
        {"name": "Colorado School of Mines"},
        {"request_topic": {"code": "MINING", "topic_id": "t", "request_title": "Mining research"}},
        "https://mines.edu", ["MINING"], _anchor_rubric())
    assert "Fits UM6P: Research partner: geology and sustainable mining" in record["match_reason"]
    assert "um6p_needs" not in record


def test_the_profile_points_to_its_slides_and_never_counts_as_evidence():
    data = um6p_profile.profile()
    assert "never evidence" in data["status"]
    for row in [*data["themes"], *data["units"], *data["needs"]]:
        assert row["slides"], row
    assert "never says the organisation works with UM6P" in um6p_profile.NEEDS_RULE
    assert re.search(r"\bfit, not a connection\b", um6p_profile.NEEDS_RULE)


# ------------------------------------------------- the background, every agent

def test_every_backend_call_starts_with_the_background_and_its_tasks_line():
    from agents.common.llm import build_messages_create_kwargs

    def system_of(tool, **kw):
        k = build_messages_create_kwargs(model="m", system="own rules", user="u",
                                         tool_name=tool, tool_description="d",
                                         input_schema={"type": "object"}, **kw)
        s = k["system"]
        return s if isinstance(s, str) else s[0]["text"]

    triage = system_of("triage_open_web_candidates", cached_user="shared")
    assert triage.startswith(um6p_profile.CONTEXT_HEADER) and triage.endswith("own rules")
    assert um6p_profile.ROLE_TIPS["judge"] in triage
    assert um6p_profile.ROLE_TIPS["plan"] in system_of("record_search_topics")
    assert um6p_profile.ROLE_TIPS["read"] in system_of("record_fields", cache_prefix=True)
    assert um6p_profile.ROLE_TIPS["write"] in system_of("write_description")
    assert um6p_profile.ROLE_TIPS["classify"] in system_of("classify_actor_category_type")
    # The background rides in the cached part of a cached call.
    k = build_messages_create_kwargs(model="m", system="own rules", user="u", tool_name="t",
                                     tool_description="d", input_schema={}, cached_user="c")
    assert k["system"][0]["cache_control"] == {"type": "ephemeral"}


def test_the_background_is_the_decks_and_is_never_evidence():
    text = um6p_profile.context_text()
    for name in ("Green Energy Park", "Filaha Innovation", "New York", "OCP Africa",
                 "Africa Business School", "soil health", "Colorado School of Mines"):
        assert name in text, name
    assert "never evidence" in text and "never widens what was asked" in text
    # Added once, whatever the number of layers that add it.
    once = um6p_profile.with_context("x")
    assert um6p_profile.with_context(once) == once
    blocks = um6p_profile.with_context([{"type": "text", "text": "x", "cache_control": {}}])
    assert blocks[1] == {"type": "text", "text": "x", "cache_control": {}}
    assert um6p_profile.with_context(blocks) == blocks


def test_sheet_enrichment_reads_with_the_background_but_not_its_page_fetcher():
    from agents.enrichment.sheet_enrich import claude_calls as cc

    screen = cc.with_background({"system": [{"type": "text", "text": cc.SCREEN_RULES}]})
    assert screen["system"][0]["text"].startswith(um6p_profile.CONTEXT_HEADER)
    assert um6p_profile.ROLE_TIPS["judge"] in screen["system"][0]["text"]
    fetch = {"system": [{"type": "text", "text": "You fetch web pages for a research pipeline."}]}
    assert cc.with_background(fetch) == fetch


# ------------------------------------------------- 21 Dec 2026: the 2026 deck

def test_the_2026_deck_is_the_first_source_and_the_short_deck_is_kept_where_not_repeated():
    data = um6p_profile.profile()
    assert [s["key"] for s in data["sources"]] == ["2026", "short"]
    # The US partner map is only in the short deck; it is kept and marked so.
    assert all(s.startswith("short ") for s in data["us_partners"]["slides"])
    assert "Madrid" in data["ecosystem"]["hubs"]["text"]
    assert "clusters" not in data["ecosystem"] and "divisions" in data["ecosystem"]


def test_the_background_carries_the_2026_decks_infrastructure_industry_and_us_companies():
    text = um6p_profile.context_text()
    for name in ("Toubkal supercomputer", "AI Movement", "DICE", "Boeing", "Maghreb Steel",
                 "GroundTruth Analytics", "ARADINOV", "carbon farming", "RUFORUM", "Madrid",
                 "Advanced manufacturing and materials"):
        assert name in text, name


def test_new_units_count_only_when_distinctive():
    found = um6p_profile.entity_pattern().search
    assert found("Trials with ARADINOV in arid land")
    assert found("Runs on the Toubkal supercomputer")
    assert found("A GEP-MCI solar pilot")
    # Names others use too need UM6P or OCP on the same page.
    for text in ("An Institute of Education Sciences grant", "Part of the AI Movement",
                 "AgriEdge dashboard", "DICE lab", "our Technology Transfer Office"):
        assert not found(text), text


def test_the_new_needs_are_scored_and_the_new_theme_has_its_own_words():
    names = um6p_profile.need_names()
    assert "Industry co-development partner: manufacturing, materials and circular economy" in names
    assert any(n.startswith("Technology partner for OCP and UM6P soil and plant health") for n in names)
    assert "advanced metallurgy" in um6p_profile.terms_for((), "Advanced metallurgy labs in Ohio")
    assert "carbon farming" in um6p_profile.terms_for(("AGRI",), "Agriculture organizations",
                                                     limit=20)


# ------------------------------------------- 21 Dec 2026: words follow the request

ALL_SECTORS = ("AGRI", "AI", "CHEM", "ENERGY", "HEALTH", "MINING", "SUSTAIN", "WATER")


def test_a_request_in_every_sector_gets_words_for_its_own_subject_only():
    # Found by the free test on saved requests: these got soil and fertilizer words.
    solar = um6p_profile.terms_for(ALL_SECTORS, "Solar energy and photovoltaics professors in Arizona")
    assert "solar energy testing" in solar and "soil health" not in solar
    lakes = um6p_profile.terms_for(ALL_SECTORS, "Great Lakes water quality and harmful algal blooms researchers")
    assert "water treatment" in lakes and "phosphate fertilizers" not in lakes
    assert um6p_profile.terms_for(ALL_SECTORS, "African Diaspora related events in the United States") == ()


def test_words_sharing_the_requests_subject_come_first():
    assert um6p_profile.terms_for(("ENERGY",), "Advanced battery storage companies")[0] == "energy storage"
    assert um6p_profile.terms_for(("MINING",), "Critical minerals research centers")[0] in (
        "critical minerals", "mineral processing")


def test_the_topic_step_uses_a_um6p_word_only_for_the_requested_subject():
    from agents.discovery.search import request_topics

    assert "never add a subject the request does not ask for" in request_topics._SYSTEM


def test_the_older_enrichment_scripts_read_with_the_background_too(monkeypatch):
    from src.ai import client as ai_client

    sent = {}

    class _Resp:
        content, stop_reason = [], "end_turn"

        class usage:
            input_tokens = output_tokens = 0

    class _Client:
        class messages:
            @staticmethod
            def create(**kwargs):
                sent.update(kwargs)
                return _Resp()

    monkeypatch.setattr(ai_client, "get_client", lambda: _Client())
    ai_client.call_claude("claude-haiku-5-5", "own rules", "u")
    assert sent["system"].startswith(um6p_profile.CONTEXT_HEADER)
    assert sent["system"].endswith("own rules")


# ------------------------------------- 22 Dec 2026: an AI request keeps to AI

def test_an_ai_request_gets_no_field_words_that_widen_it():
    # Found by the paid with/without test: these planned medical devices and
    # data-science training courses.
    assert um6p_profile.terms_for(("HEALTH",), "AI in healthcare research centers in Massachusetts") == ()
    assert um6p_profile.terms_for(("AI",), "AI in Education organizations") == ()
    assert um6p_profile.terms_for(("AI",), "Machine learning companies in Boston") == ()


def test_an_ai_request_in_a_field_gets_um6ps_ai_term_for_that_field():
    assert um6p_profile.terms_for(("AGRI", "AI"), "AI in agriculture startups in California") == (
        "AI for agriculture",)
    assert um6p_profile.terms_for((), "Artificial intelligence for agriculture labs") == (
        "AI for agriculture",)


def test_battery_requests_keep_their_energy_words_without_the_sector():
    assert um6p_profile.terms_for((), "Advanced battery storage companies")[0] == "energy storage"
