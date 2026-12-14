"""Washington DC is a city, not a state, for the agents too (migration 017, 14 Dec 2026)."""
from agents.collection import directory_found, directory_updates

directory_updates._repo_on_path()          # the shared writer lives at the repository root


class NoLookup:
    def execute(self, *args):
        raise AssertionError("DC was looked up in the state list")


def test_a_found_record_in_washington_dc_is_passed_on_as_dc():
    for value in ("DC", "Washington, D.C.", "District of Columbia"):
        assert directory_found.state_code(NoLookup(), value) == "DC"


def test_an_update_in_washington_dc_is_passed_on_as_dc():
    out = directory_updates._location_columns(NoLookup(), "Washington, DC, United States")
    assert out.get("state") == "DC", out
