"""One set of record outcomes for every agent (agent optimization 14, 14 Dec 2026)."""

from agents.collection.actor_updates import GROUPS
from agents.common.outcomes import (
    RECORD_OUTCOMES,
    discovery_outcome,
    update_outcome,
)


def test_every_update_field_group_maps_to_a_record_outcome():
    for group in set(GROUPS.values()):
        assert update_outcome([group], pages_read=1) in RECORD_OUTCOMES


def test_review_wins_then_update_then_confirmation():
    assert update_outcome(["confirmed", "new", "conflicts"], pages_read=2) == "sent_to_review"
    assert update_outcome(["confirmed", "new"], pages_read=2) == "updated"
    assert update_outcome(["confirmed", "no_change"], pages_read=2) == "confirmed"
    assert update_outcome(["missing"], pages_read=2) == "nothing_found"


def test_holds_errors_and_unread_sites_come_first():
    assert update_outcome(["new"], pages_read=0) == "site_blocked"
    assert update_outcome(["new"], pages_read=3, held="identity") == "held_identity"
    assert update_outcome(["new"], pages_read=3, held="eligibility") == "not_eligible"
    assert update_outcome([], pages_read=0, error="cost budget exceeded") == "budget_reached"
    assert update_outcome([], pages_read=0, error="timeout") == "failed"


def test_discovery_routes_have_shared_outcomes():
    assert discovery_outcome("create") == "created"
    assert discovery_outcome("anything else") == "sent_to_review"
    assert all(v in RECORD_OUTCOMES for v in (discovery_outcome(r) for r in
                                               ("create", "review", "absorb", "failed")))
