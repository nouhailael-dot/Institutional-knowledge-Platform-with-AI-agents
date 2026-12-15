"""An entry box imported as one line of text (15 Dec 2026, Illinois Soybean Association)."""
from agents.common.fact_parts import compare_values, entries_of

RECORDED = ("Market Development committee (committee): sets priorities for growing demand for "
            "soybeans; On-Farm Trial Network (initiative): field-scale crop trials with farmers")


def test_a_line_of_text_is_read_as_its_named_entries():
    assert entries_of(RECORDED) == [
        {"name": "Market Development committee", "kind": "committee",
         "description": "sets priorities for growing demand for soybeans"},
        {"name": "On-Farm Trial Network", "kind": "initiative",
         "description": "field-scale crop trials with farmers"}]


def test_a_nameless_initiative_is_not_proposed_beside_the_named_ones():
    answer = compare_values("current_initiative_working_group", RECORDED, {"entries": [
        {"description": "Connects farmers with real-world research."}]})
    assert answer["outcome"] == "corroborated"


def test_a_named_new_initiative_is_added_beside_the_recorded_ones():
    answer = compare_values("current_initiative_working_group", RECORDED, {"entries": [
        {"name": "Soy Innovation Challenge", "kind": "program", "description": "funds farmer ideas."}]})
    assert answer["outcome"] == "additional"
    assert [e["name"] for e in answer["merged"]["entries"]][:1] == ["Soy Innovation Challenge"]
    assert len(answer["merged"]["entries"]) == 3
