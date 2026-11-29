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


def test_the_directory_reads_actor_sector():
    browse = (ROOT / "src" / "browse.py").read_text(encoding="utf-8")
    assert "FROM actor_sector x JOIN sector s ON s.sector_id = x.sector_id" in browse
    assert "to_regclass('public.actor_sector')" in browse
    app = (ROOT / "backend" / "app.py").read_text(encoding="utf-8")
    assert "actor_sector is empty" not in app


def test_the_sign_in_logo_loads_before_signing_in():
    from src.accounts.permissions import PUBLIC, SIGNED_IN, permission_for

    for name in ("light", "dark"):
        assert permission_for("GET", f"/um6p-global-hubs-logo-{name}.png") == PUBLIC
    # Every other page file still needs an account.
    assert permission_for("GET", "/review.js") == SIGNED_IN
    assert permission_for("GET", "/other.png") == SIGNED_IN
