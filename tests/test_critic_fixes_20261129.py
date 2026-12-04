"""Fixes from the 28 Nov 2026 platform review (29 Nov 2026)."""

from __future__ import annotations

from pathlib import Path

from src.accounts.notifier import run_findings

ROOT = Path(__file__).resolve().parents[1]


def test_a_finished_run_notification_counts_findings_as_monitor_does():
    # A discovery request: records added plus records sent to Review (the drawer's "4 findings"),
    # never the candidates looked at (the notification's "52 found").
    assert run_findings({"found": 52, "staged": 0, "for_review": 4, "is_update": False}) == 4
    # An update request counts the organizations it found, as the drawer does.
    assert run_findings({"found": 3, "staged": 0, "for_review": 1, "is_update": True}) == 3
    assert run_findings({}) == 0


def test_an_organization_shows_its_own_sectors_before_its_hubs():
    from backend.app import _sectors_of

    by_hub = {"Houston Energy": ["Energy"], "Tucson Mining": ["Mining"]}
    assert _sectors_of({"own_sectors": ["Water", "Agriculture", "Water"], "hubs": ["Houston Energy"]},
                       by_hub) == ["Water", "Agriculture"]
    # No sector of its own: its hubs' sectors.
    assert _sectors_of({"own_sectors": [], "hubs": ["Tucson Mining", "Houston Energy"]},
                       by_hub) == ["Energy", "Mining"]
    # Neither: none (163 organizations read empty because they were in no hub).
    assert _sectors_of({"own_sectors": [], "hubs": []}, by_hub) == []


def test_the_directory_reads_an_organization_s_own_sectors():
    # New database (4 Dec 2026): the sectors are columns of the organization.
    browse = (ROOT / "src" / "browse.py").read_text(encoding="utf-8")
    assert 'r["primary_sector"], *(r["other_sectors"] or [])' in browse
    app = (ROOT / "backend" / "app.py").read_text(encoding="utf-8")
    assert "actor_sector is empty" not in app


def test_the_sign_in_logo_loads_before_signing_in():
    from src.accounts.permissions import PUBLIC, SIGNED_IN, permission_for

    for name in ("light", "dark"):
        assert permission_for("GET", f"/um6p-global-hubs-logo-{name}.png") == PUBLIC
    # Every other page file still needs an account.
    assert permission_for("GET", "/review.js") == SIGNED_IN
    assert permission_for("GET", "/other.png") == SIGNED_IN


def test_one_page_written_two_ways_is_one_record_in_a_run():
    from src.review.postgres_source import PostgresReviewSource, _page_key

    assert _page_key("https://luskin.ucla.edu/profile/robert-fairlie/") == \
        _page_key("http://www.LUSKIN.ucla.edu/profile/robert-fairlie")
    assert _page_key("") == "" and _page_key(None) == ""
    first = {"source_key": "s:1", "payload": {"name": "Robert Fairlie"}, "agent_metadata": {"source_table": "search_candidate"},
             "evidence": [], "duplicate_state": "not_checked",
             "match_key": ("person", "run", _page_key("https://luskin.ucla.edu/profile/robert-fairlie/"))}
    candidates = {"s:1": first}
    queued = {"source_key": "q:1", "payload": {"title": "Professor"}, "agent_metadata": {"source_table": "person_review_queue"},
              "evidence": [], "duplicate_state": "not_checked",
              "match_key": ("person", "run", _page_key("https://luskin.ucla.edu/profile/robert-fairlie"))}
    assert PostgresReviewSource._merge_queue_candidate(candidates, queued) == ["q:1"]
    assert list(candidates) == ["s:1"] and candidates["s:1"]["payload"]["title"] == "Professor"
    # Two records without a page are never "the same".
    a = {**queued, "source_key": "q:2", "match_key": ("person", "run", "")}
    b = {**queued, "source_key": "q:3", "match_key": ("person", "run", "")}
    none = {}
    assert PostgresReviewSource._merge_queue_candidate(none, a) == []
    assert PostgresReviewSource._merge_queue_candidate(none, b) == []
    assert set(none) == {"q:2", "q:3"}


def test_the_same_name_in_one_run_is_one_record_whatever_its_page():
    from src.review.postgres_source import PostgresReviewSource

    listed = {"source_key": "s:1", "payload": {"name": "Robert Fairlie"}, "agent_metadata": {},
              "evidence": [], "duplicate_state": "not_checked",
              "match_key": ("person", "run-1", "luskin.ucla.edu/profile/robert-fairlie")}
    candidates = {"s:1": listed}
    other_page = {"source_key": "q:1", "payload": {"name": "Robert  FAIRLIE"}, "agent_metadata": {},
                  "evidence": [], "duplicate_state": "not_checked",
                  "match_key": ("person", "run-1", "anderson.ucla.edu/faculty/robert-fairlie")}
    assert PostgresReviewSource._merge_queue_candidate(candidates, other_page) == ["q:1"]
    # Another run, or a one-word name, is never merged by name.
    elsewhere = {**other_page, "source_key": "q:2", "match_key": ("person", "run-2", "x.org/rf")}
    assert PostgresReviewSource._merge_queue_candidate(candidates, elsewhere) == []
    single = {**other_page, "source_key": "q:3", "payload": {"name": "Robert"}, "match_key": ("person", "run-1", "y.org")}
    assert PostgresReviewSource._merge_queue_candidate(candidates, single) == []


def test_ask_answers_are_priced_from_their_recorded_tokens():
    from src.accounts.usage import ask_cost

    # The 9 answers of 27-28 Nov: model claude-opus-4-8, recorded "unknown" at $0.
    cost, priced = ask_cost({"cost_basis": "unknown", "cost_usd": 0, "input_tokens": 61155,
                             "output_tokens": 6810, "detail": {"model": "claude-opus-4-8"}})
    assert priced and round(cost, 6) == 0.476025       # 61,155 x $5 + 6,810 x $25 per million
    assert ask_cost({"cost_basis": "usage_priced", "cost_usd": 0.12})[0] == 0.12
    assert ask_cost({"cost_basis": "unknown", "input_tokens": 10, "output_tokens": 1,
                     "detail": {"model": "some-other-model"}}) == (None, False)


def test_a_deactivated_account_is_shown_nowhere_but_users():
    source = (ROOT / "src" / "accounts" / "store.py").read_text(encoding="utf-8")
    assert "WHERE status = 'active'" in source                       # people lists
    assert "a.user_id NOT IN ({HIDDEN_ACCOUNTS})" in source           # Audit History
    assert "p.status <> 'deactivated'" in source                      # owners, record trail
    usage = (ROOT / "src" / "accounts" / "usage.py").read_text(encoding="utf-8")
    assert 'return [op for op in ops if op.get("user_id") not in hidden]' in usage
