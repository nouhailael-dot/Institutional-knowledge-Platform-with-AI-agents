"""Washington DC is in no state: its records have the state DC (the district), while the
state lists offer the 50 states only (migration 017, 14 Dec 2026)."""
from src.review import taxonomy
from writer import washington_dc


def test_every_way_of_writing_washington_dc_is_recognised():
    for value in ("DC", "D.C.", "dc", "Washington DC", "Washington, D.C.", "District of Columbia",
                  "Washington, District of Columbia"):
        assert washington_dc(value), value
    for value in ("Washington", "WA", "Seattle", "", None, "Washington State"):
        assert not washington_dc(value), value


def test_the_state_choices_are_the_50_states():
    codes = {s["code"] for s in taxonomy.catalog_payload()["states"]}
    assert len(codes) == 50 and "DC" not in codes and "PR" not in codes
    # DC keeps its name and region for the records in Washington DC.
    assert taxonomy.region_for_state("DC") == "Mid-Atlantic"


def test_the_data_feed_and_map_save_pass_washington_dc_on_for_the_database():
    from src.datafeed.directory_feed import Lists
    from src import map_writes
    lists = object.__new__(Lists)
    lists.states = {"CA", "TX"}                       # the 50 states, as the database lists them
    assert lists.state("DC") == "DC" and lists.state("Washington, D.C.") == "DC"
    assert lists.state("ca") == "CA" and lists.state("PR") is None

    class NoLookup:                                   # DC never reaches the state list
        def execute(self, *a):
            raise AssertionError("looked up")
    assert map_writes._state_code(NoLookup(), "District of Columbia") == "DC"


def test_the_data_feed_takes_washington_dc_however_it_is_written():
    # Found testing on a copy of the new database (14 Dec 2026): "District of Columbia" was
    # refused as "not a US state" in an import.
    from src.datafeed import contract, reference, validate
    assert taxonomy.state_code("District of Columbia") == "DC" == taxonomy.state_code("Washington, D.C.")
    assert taxonomy.state_code("Puerto Rico") == ""
    vocab = {**reference.vocabularies(None), "topics": []}           # the new database: no topic list
    values = {h: "" for h in (f.template_header for f in contract.fields("actor"))}
    row = {"Official name": "Capital Water Lab", "Website": "https://capital-water-lab.example.org",
           "Organization Category": "Research Center / Institute / Laboratory", "Description": "A lab.",
           "Sector": "Water", "City": "Washington, D.C.", "State": "District of Columbia"}
    for header, value in row.items():
        values[next(h for h in values if contract.header_key(h) == contract.header_key(header))] = value
    result = validate.RowChecker("actor", vocab).check(2, values)
    assert not result["errors"], result["errors"]
    assert result["payload"]["state_code"] == "DC"
    # No old-database warning about thematic sectors where there is no topic list.
    assert not [w for w in result["warnings"] if "thematic sectors" in w], result["warnings"]
