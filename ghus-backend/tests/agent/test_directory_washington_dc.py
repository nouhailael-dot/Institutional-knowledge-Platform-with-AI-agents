"""The agents pass Washington DC on as the district DC (migration 017, 14 Dec 2026)."""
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


class StateList:
    """The state list's lookup, by code or full name (the cursor the runner is given)."""
    NAMES = {"california": "CA", "ca": "CA"}

    def execute(self, sql, params):
        self.row = {"state_code": self.NAMES[params[1].lower()]} if params[1].lower() in self.NAMES else None

    def fetchone(self):
        return self.row


def test_a_found_organization_card_carries_the_state_code():
    # 14 Dec 2026: the card kept "California" or "Washington, D.C." as written, and Review
    # failed when it was approved.
    from agents.collection import directory_request_runner as runner
    for written, code in (("California", "CA"), ("Washington, D.C.", "DC"), ("Atlantis", None)):
        candidate = {"title": "Lab", "url": "https://lab.example.org",
                     "record_preview": {"name": "Lab", "state": written}}
        columns, payload = runner._organization(StateList(), candidate, {"scope": {}})
        assert columns.get("state") == code and payload["state"] == code, written
