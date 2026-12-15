"""What a good run brings, from the approved definitions (GHUS, 7 Dec 2026)."""

from __future__ import annotations

import re

import pytest

from agents.collection import field_definitions as fd
from agents.collection import field_standard as fs


def _norm(text: str) -> str:
    text = str(text).replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", text).casefold()


def _definition(record_type: str, doc_key: str) -> str:
    rows = [r["definition"] for r in fd._load()["fields"]
            if r["record_type"] == record_type and r["doc_key"] == doc_key and r["layer"] == "light"]
    return " ".join(rows)


# ------------------------------------------------------------ tied to the document

def test_every_rule_quotes_words_still_in_its_definition():
    """A rule names the definition words it encodes: a changed definition shows here."""
    stale = []
    for record_type, standards in fs.STANDARDS.items():
        for s in standards.values():
            text = _norm(_definition(record_type, s.doc_key))
            assert text, f"{record_type}.{s.doc_key} is not in the approved document"
            stale += [f"{record_type}.{s.key}: {c}" for c in s.cites if _norm(c) not in text]
    assert not stale, stale


def test_every_event_and_person_field_has_a_standard():
    for record_type in ("event", "person"):
        asked = set(fd.criteria(record_type)) | {d.doc_key for d in fd.not_stored(record_type)}
        asked -= {"ghus_notes", "source_url", "full_name"}
        missing = asked - set(fs.STANDARDS[record_type])
        assert not missing, (record_type, missing)
        unknown = set(fs.STANDARDS[record_type]) - asked
        assert not unknown, (record_type, unknown)


def test_every_field_is_read_in_one_group():
    for record_type in ("event", "person"):
        fields = list(fs.STANDARDS[record_type])
        placed = [k for _, keys in fs.groups(record_type, fields) for k in keys]
        assert sorted(placed) == sorted(fields) and len(placed) == len(set(placed))


def test_the_brief_says_where_each_field_comes_from_and_what_counts():
    text = fs.brief("event", ["organizer", "registration_url"])
    assert "organizer" in text and "the event's own site" in text
    assert '"organized by"' in text and "title is not enough" in text
    assert "speakers" not in text
    assert "their organization's own pages count" in fs.brief("person", ["city"])


# ------------------------------------------------------------ the bar

CTX = fs.GradeContext(title="2027 ARPA-E Energy Innovation Summit")


@pytest.mark.parametrize("key, value, quotes, weak", [
    # the role must be stated: the event's title is not the organizer's statement
    ("organizer", "ARPA-E", ["2027 ARPA-E Energy Innovation Summit"], True),
    ("organizer", "ARPA-E", ["The Summit is hosted by ARPA-E, part of the DOE."], False),
    ("recurring_pattern", "Annual", ["2027 ARPA-E Energy Innovation Summit"], True),
    ("recurring_pattern", "Annual", ["The Summit returns each year to Orlando."], False),
    ("sponsoring_orgs", ["Shell"], ["Shell"], True),
    ("sponsoring_orgs", ["Shell"], ["Platinum sponsor: Shell"], False),
    ("expected_attendance", "2,000", ["over 2,000 attendees"], True),
    ("expected_attendance", "Expected: about 2,000 at the 2027 edition (per organizer)",
     ["over 2,000 attendees"], False),
    ("themes", ["Energy"], ["Energy"], True),
    ("themes", ["grid storage; fusion"], ["grid storage"], False),
    ("description", "A summit.", ["A summit."], True),
    ("speakers", ["Jane Doe", "John Roe"], ["Jane Doe"], True),
    ("speakers", ["Jane Doe, Director, ARPA-E"], ["Jane Doe"], False),
])
def test_an_event_value_below_its_definition_is_weak(key, value, quotes, weak):
    assert bool(fs.grade("event", key, value, quotes=quotes, ctx=CTX)) is weak


def test_a_persons_city_counts_only_from_their_organizations_pages():
    asu = fs.GradeContext(employer_domains=frozenset({"asu.edu"}))
    assert fs.grade("person", "city", "Tempe", source_url="https://www.climateone.org/people/x",
                    ctx=asu)
    assert not fs.grade("person", "city", "Phoenix",
                        source_url="https://morrisoninstitute.asu.edu/kyl-center", ctx=asu)
    # Not knowing their organization's site, the page cannot be held against it.
    assert not fs.grade("person", "city", "Tempe", source_url="https://www.climateone.org/x")


@pytest.mark.parametrize("entry, quotes, weak", [
    ({"funder": "California Department of Water Resources"},
     "with support from the California Department of Water Resources", True),
    ({"funder": "DWR", "amount": "$1.2 million"}, "a $1.2 million grant from DWR", False),
    ({"funder": "DWR"}, "DWR awarded CalWEP a grant in 2024", False),
])
def test_funding_needs_money_stated(entry, quotes, weak):
    assert bool(fs.entry_weakness("actor", "funding_signal", entry, quotes)) is weak


@pytest.mark.parametrize("entry, weak", [
    ({"partner": "Alliance for Water Efficiency", "country": "United States"}, True),
    ({"partner": "Alliance for Water Efficiency", "country": ""}, True),
    ({"partner": "OCP", "country": "Morocco"}, False),
])
def test_an_international_connection_is_outside_the_united_states(entry, weak):
    assert bool(fs.entry_weakness("actor", "international_connection", entry, "")) is weak


def test_um6p_links_must_name_the_entity():
    assert fs.grade("event", "um6p_ocp_connection", "a Moroccan partner", quotes=["Morocco"])
    assert not fs.grade("event", "um6p_ocp_connection", "UM6P sponsors it",
                        quotes=["Sponsored by UM6P"])


def test_the_registrable_site_of_a_page():
    assert fs.registrable("https://morrisoninstitute.asu.edu/x") == "asu.edu"
    assert fs.registrable("https://www.ox.ac.uk/people") == "ox.ac.uk"
    assert fs.registrable("arpae-summit.com") == "arpae-summit.com"


# ------------------------------------------------------------ a run's grade

def test_a_run_is_graded_without_an_answer_key():
    fields = ["start_date", "end_date", "organizer", "city", "venue", "speakers", "state_code"]
    graded = fs.run_grade("event", fields, found=["start_date", "end_date", "city"],
                          weak={"organizer": "no quote states the role"},
                          not_applicable=["state_code"], had=["venue"])
    rows = graded["fields"]
    assert rows["organizer"] == {"grade": "weak", "reason": "no quote states the role"}
    assert rows["venue"]["grade"] == "good" and rows["speakers"]["grade"] == "missing"
    assert graded["essential"]["good"] == 4 and graded["essential"]["of"] == 5
    assert graded["essential"]["missing"] == ["organizer"]


def test_the_test_set_grade_reads_a_results_file():
    from scripts.complete_update_test_set import grade_record

    rec = {"type": "event", "name": "2027 ARPA-E Energy Innovation Summit", "cost_usd": 0.1,
           "fields": {
               "organizer": {"value": "ARPA-E", "outcome": "new",
                             "quote": "2027 ARPA-E Energy Innovation Summit"},
               "city": {"value": "Orlando", "outcome": "new", "quote": "Orlando, FL"},
               "venue": {"value": None, "outcome": "not_found"}}}
    row = grade_record("event-04", rec)
    assert row["fields"]["organizer"]["grade"] == "weak"
    assert row["fields"]["city"]["grade"] == "good"
    assert row["fields"]["venue"]["grade"] == "missing"


def test_a_live_run_of_the_test_set_needs_its_records_named(tmp_path, capsys):
    from scripts.complete_update_test_set import main

    assert main(["run", "--spend", "--out", str(tmp_path / "r.json")]) == 2
    assert "Refused" in capsys.readouterr().out
    assert not (tmp_path / "r.json").exists()
    # A dry run of everything is still allowed: it reads nothing and spends nothing.
    assert main(["run", "--out", str(tmp_path / "r.json")]) == 0
