"""The one duplicate rule (agents.common.same_record): which held record comes first."""

from agents.common.same_record import POSSIBLE, best_match


def test_of_several_possible_records_the_one_with_its_exact_name_comes_first():
    """16 Dec 2026: the first record read was taken, even when another had its exact name."""
    record = {"name": "Sacramento Desal Institute 24e410", "state": "CA"}
    near = {"id": "near", "name": "Sacramento Desal Institute 831bb5", "state": "TX"}
    exact = {"id": "exact", "name": "Sacramento Desal Institute 24e410", "state": "TX"}
    for held in ([near, exact], [exact, near]):
        found = best_match("actor", record, held)
        assert (found.outcome, found.target["id"]) == (POSSIBLE, "exact")
