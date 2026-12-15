"""Funding boxes built by code from the checked funding entries (14 Dec 2026, 9.6)."""

from agents.collection import funding_derivations as fdv

GRANTS = {"entries": [
    {"funder": "National Science Foundation", "amount": "$1 million", "date": "2023",
     "role": "received"},
    {"funder": "Walton Family Foundation", "date": "2025", "role": "received"},
    {"funder": "Gives Away Fund", "role": "distributed"},
    {"funder": "DOE", "role": "received", "consortium_total": "$20 million"},
]}
FOUND = {"collection_state": "found", "value": GRANTS, "quotes": ["q"],
         "source_url": "https://x.org/news", "confidence": "high"}


def test_only_received_funding_makes_the_funders_and_the_summary():
    evidence = {"funding_signal": dict(FOUND)}
    made = fdv.derive(evidence, ["funding_signal", "main_funders", "funding_summary"])
    assert made == ["main_funders", "funding_summary"]
    assert evidence["main_funders"]["value"] == {
        "funders": ["National Science Foundation", "Walton Family Foundation"]}
    text = evidence["funding_summary"]["value"]
    assert text.startswith("Funded by National Science Foundation and Walton Family Foundation "
                           "between 2023 and 2025")
    assert "Gives Away" not in text and "DOE" not in text and "$" not in text
    assert evidence["main_funders"]["derived_from"] == "funding_signal"
    assert evidence["main_funders"]["source_url"] == "https://x.org/news"


def test_a_box_a_page_states_is_never_replaced_and_unasked_boxes_are_left():
    stated = {"collection_state": "found", "value": {"funders": ["Own Page Funder"]}}
    evidence = {"funding_signal": dict(FOUND), "main_funders": stated}
    assert fdv.derive(evidence, ["main_funders"]) == []
    assert evidence["main_funders"] is stated
    assert fdv.derive({"funding_signal": {"collection_state": "not_found"}},
                      ["main_funders"]) == []
