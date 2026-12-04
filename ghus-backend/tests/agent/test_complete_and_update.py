"""Complete and Update (GHUS, 2 Dec 2026): approved definitions, one rule, three record types."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from agents.collection import complete_update as cu
from agents.collection import field_definitions as fd


# ------------------------------------------------------------ definitions

def test_the_approved_document_is_in_the_code_word_for_word():
    doc = fd.document()
    assert doc["source_file"] == "Field definitions.xlsx" and len(doc["source_sha256"]) == 64
    startup = fd.criteria("actor", category="startup")
    # Two document fields share today's TRL box: both definitions, each under its label.
    assert "TRL" in startup["published_stage_or_trl"] and ":" in startup["published_stage_or_trl"]
    assert "technology_and_problem" in startup and "rankings" not in startup
    assert "rankings" in fd.criteria("actor", category="university_academic")


def test_every_translated_field_exists_in_the_document():
    in_doc = {(r["record_type"], r["doc_key"]) for r in fd._load()["fields"]}
    for record_type, mapping in fd.STORAGE.items():
        assert not [k for k in mapping if (record_type, k) not in in_doc], record_type


def test_fields_without_a_place_today_are_named_not_dropped():
    event = {d.doc_key for d in fd.not_stored("event")}
    assert {"speakers", "agenda", "registration_deadline"} <= event
    person = {d.doc_key for d in fd.not_stored("person")}
    assert {"phone", "relevant_work"} <= person


# ------------------------------------------------------------ the rule

def found(value, confidence="medium"):
    return {"value": value, "source_url": "https://ex.org/a", "quote": "q", "confidence": confidence}


@pytest.mark.parametrize("current, current_from, evidence, action, value", [
    (None, None, found("Denver"), cu.FILLED, "Denver"),
    ("Denver", cu.FROM_FILE, found("denver"), cu.CONFIRMED, "Denver"),
    ("Boulder", cu.FROM_FILE, found("Denver"), cu.REPLACED, "Denver"),       # old file data
    ("Boulder", cu.FROM_RECORD, found("Denver"), cu.REPLACED, "Denver"),     # outside data
    ("Boulder", cu.FROM_GHUS, found("Denver"), cu.PROPOSED, "Boulder"),      # a person's value
    ("Boulder", cu.FROM_FILE, found("Denver", "low"), cu.PROPOSED, "Boulder"),
    ("Boulder", cu.FROM_FILE, None, cu.UNCHANGED, "Boulder"),
    (None, None, None, cu.NOT_FOUND, None),
])
def test_one_rule_decides_every_field(current, current_from, evidence, action, value):
    change = cu.decide("event", "city", current, evidence, current_from=current_from)
    assert (change.action, change.value) == (action, value)
    if action == cu.REPLACED:
        assert change.previous == current and change.source_url


def test_a_list_field_gains_new_values_and_loses_none():
    change = cu.decide("event", "sponsoring_orgs", "NSF; DOE", found(["DOE", "USDA"]),
                       current_from=cu.FROM_FILE)
    assert change.action == cu.APPENDED and change.value == ["NSF", "DOE", "USDA"]
    same = cu.decide("event", "sponsoring_orgs", ["NSF"], found("nsf"), current_from=cu.FROM_FILE)
    assert same.action == cu.CONFIRMED


def test_identity_fields_are_reported_never_changed():
    change = cu.decide("event", "start_date", "2026-05-01", found("2027-05-03"),
                       current_from=cu.FROM_FILE)
    assert change.action == cu.IDENTITY_DIFFERS and change.value == "2026-05-01"
    assert change.proposed == "2027-05-03" and not change.writes


# ------------------------------------------------------------ reading events and people

PAGE = ("<html><body><h1>Water Week 2027</h1><p>Water Week 2027 takes place in Denver, "
        "Colorado on 3 May 2027.</p><p>Sponsored by the National Science Foundation and "
        "the Department of Energy.</p></body></html>")


class Fetch:
    def __init__(self):
        self.asked = []

    def __call__(self, url):
        self.asked.append(url)
        return SimpleNamespace(url=url, content=PAGE)


class Client:
    def __init__(self, answer):
        self.answer, self.calls = answer, []
        self.cost_meter = SimpleNamespace(spent_usd=0.0)

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        self.cost_meter.spent_usd += 0.02
        return self.answer


def answer(**fields):
    return {k: {"state": "found", **v} for k, v in fields.items()}


def test_an_answer_counts_only_when_its_quote_is_on_its_page():
    client = Client(answer(
        city={"value": "Denver", "quote": "takes place in Denver, Colorado on 3 May 2027",
              "source_url": "https://waterweek.org"},
        venue={"value": "Convention Center", "quote": "held at the Denver Convention Center",
               "source_url": "https://waterweek.org"}))
    reader = cu.RecordReader(client, Fetch())
    read = reader.read("event", {"name": "Water Week 2027", "website": "https://waterweek.org"},
                       fd.criteria("event"))
    assert read.evidence["city"]["value"] == "Denver"
    assert "venue" not in read.evidence and "not found on the page" in read.rejected["venue"]
    # GHUS's approved definitions are what the model reads.
    assert fd.criteria("event")["city"] in client.calls[0]["user"]


def test_linkedin_is_never_fetched_and_a_search_finds_official_pages():
    fetch = Fetch()
    hits = [SimpleNamespace(url="https://uni.edu/people/ana", title="Ana Ruiz | University",
                            snippet="Ana Ruiz, professor"),
            SimpleNamespace(url="https://other.org/x", title="Someone else", snippet="")]
    queries = []
    reader = cu.RecordReader(Client({}), fetch, search=lambda q: queries.append(q) or hits)
    reader.read("person", {"first_name": "Ana", "last_name": "Ruiz",
                           "linkedin_url": "https://www.linkedin.com/in/ana"}, fd.criteria("person"))
    assert fetch.asked == ["https://uni.edu/people/ana"]
    # Two searches, after the own pages: the record, then the details pages leave out.
    assert len(queries) == 2 and all('"Ana Ruiz"' in q for q in queries)


def test_a_record_is_completed_and_updated_with_a_report():
    client = Client(answer(
        city={"value": "Denver", "quote": "takes place in Denver, Colorado on 3 May 2027",
              "source_url": "https://waterweek.org"},
        sponsoring_orgs={"value": ["National Science Foundation", "Department of Energy"],
                         "quote": "Sponsored by the National Science Foundation and the Department of Energy",
                         "source_url": "https://waterweek.org"},
        speakers={"value": ["A. Person"], "quote": "Water Week 2027 takes place in Denver",
                  "source_url": "https://waterweek.org"}))
    payload = {"name": "Water Week 2027", "website": "https://waterweek.org", "city": "Boulder",
               "sponsoring_orgs": "National Science Foundation", "data_feed": {"row_number": 2}}
    completed, report = cu.complete_record("event", payload, cu.RecordReader(client, Fetch()))
    assert completed["city"] == "Denver"                                   # old file value replaced
    assert completed["sponsoring_orgs"] == ["National Science Foundation", "Department of Energy"]
    assert report["counts"][cu.REPLACED] == 1 and report["counts"][cu.APPENDED] == 1
    assert "speakers" in report["read_but_not_stored"] and "speakers" not in completed
    assert report["cost_usd"] == pytest.approx(0.02)


def test_typed_by_ghus_and_stored_values_are_proposed_not_written():
    client = Client(answer(city={"value": "Denver", "quote": "takes place in Denver, Colorado",
                                 "source_url": "https://waterweek.org"}))
    payload = {"name": "Water Week 2027", "website": "https://waterweek.org", "city": "Boulder"}
    typed, report = cu.complete_record("event", payload, cu.RecordReader(client, Fetch()),
                                       typed_by_ghus=True)
    assert typed["city"] == "Boulder" and report["counts"] == {cu.PROPOSED: 1, **{
        k: v for k, v in report["counts"].items() if k != cu.PROPOSED}}
    # A value already on the matched directory record: the writer cannot replace it yet.
    stored, report = cu.complete_record(
        "event", {"name": "Water Week 2027", "website": "https://waterweek.org"},
        cu.RecordReader(client, Fetch()), existing={"city": "Boulder"})
    row = next(f for f in report["fields"] if f["field"] == "city")
    assert row["action"] == cu.PROPOSED and row["proposed"] == "Denver" and "city" not in stored


# ------------------------------------------------------------ organizations

def test_organization_updates_replace_old_values_only_under_complete_and_update():
    from agents.collection.actor_updates import classify

    now = datetime.now(UTC)
    before = {"collection_state": "found", "fact_value": "Seed round (2023)", "confidence": "medium",
              "retrieved_at": (now - timedelta(days=90)).isoformat(), "creator_class": "agent"}
    evidence = {"collection_state": "found", "value": "Series A of $12 million (2026)",
                "confidence": "high", "source_url": "https://ex.org/news", "date_read": now}
    asked = classify("funding_stage", before, evidence, None, read_at=now, topic_name="Water")
    assert asked["outcome"] == "proposed"                     # scheduled updates: unchanged
    done = classify("funding_stage", before, evidence, None, read_at=now, topic_name="Water",
                    replace_policy="overwrite")
    assert done["outcome"] == "changed"
    weaker = classify("funding_stage", {**before, "confidence": "high"},
                      {**evidence, "confidence": "low"}, None, read_at=now, topic_name="Water",
                      replace_policy="overwrite")
    assert weaker["outcome"] == "conflict"
    mine = classify("funding_stage", {**before, "creator_class": "ghus_human"}, evidence, None,
                    read_at=now, topic_name="Water", replace_policy="overwrite")
    assert mine["outcome"] == "protected"


def test_the_organization_reader_reads_the_document_wording():
    from agents.collection.light_pull_reader import FIELD_CRITERIA
    from agents.collection.update_reader import DefinitionsUpdateReader, UpdateReader

    seen = {}

    def fake_read(self, **kwargs):
        seen.update(self.criteria)
        return "read"

    original = UpdateReader.read
    UpdateReader.read = fake_read
    try:
        reader = DefinitionsUpdateReader.__new__(DefinitionsUpdateReader)
        assert reader.read(name="X", website="https://x.org", actor_category="startup") == "read"
    finally:
        UpdateReader.read = original
    approved = fd.criteria("actor", category="startup")
    assert seen["funding_stage"] == approved["funding_stage"]
    assert set(seen) == set(FIELD_CRITERIA)                   # no box lost, none invented


def test_every_record_type_waits_for_complete_and_update_and_the_cap_grows():
    from agents.datafeed import stage_import

    assert stage_import.completion_cap("actor", 10) == 10.0
    assert stage_import.completion_cap("event", 2) == 1.2
    assert stage_import.completion_cap("person", 1) == 0.6
    assert stage_import.completion_cap("actor", 1000) == 20.0
    source = (stage_import.__file__ and open(stage_import.__file__, encoding="utf-8").read())
    # Each organization is read within its own $1 share.
    assert 'cap = min(COMPLETION_USD["actor"], float(limits["max_usd_per_actor"]), left)' in source
    assert 'if batch.get("ai_enrichment", True):' in source
    assert '"--complete-and-update", "--enrich-then-admit"' in source


def test_the_organization_prompt_names_no_page_count_and_asks_for_the_definitions():
    from agents.collection.deep_pull_reader import DeepPullReader
    from agents.collection.light_pull_reader import LightPullReader
    from agents.collection.update_reader import DefinitionsUpdateReader

    # The update reads up to ten own pages, registers and searches: no "three pages".
    for reader in (LightPullReader, DeepPullReader, DefinitionsUpdateReader):
        assert "three" not in reader.system and "from the web pages given" in reader.system
    assert DefinitionsUpdateReader.system.endswith("follow it exactly.")


def test_events_and_people_have_their_own_prompt_and_a_dated_message():
    assert cu.SYSTEMS["event"] != cu.SYSTEMS["person"]
    assert "edition" in cu.SYSTEMS["event"] and "namesake" in cu.SYSTEMS["person"]
    for prompt in cu.SYSTEMS.values():
        assert "{" not in prompt.replace("{source_url, quote}", "")   # nothing left to fill
        assert "untrusted" in prompt and "not_stated" in prompt
    client = Client(answer())
    cu.RecordReader(client, Fetch()).read(
        "event", {"name": "Water Week 2027", "website": "https://waterweek.org"},
        fd.criteria("event"))
    call = client.calls[0]
    assert call["system"] == cu.EVENT_SYSTEM
    assert call["user"].startswith("Today's date: ") and "{today}" not in call["user"]
    assert "Source: the record's own page" in call["user"]


def test_extra_evidence_is_kept_only_when_its_quote_is_on_its_page():
    client = Client(answer(sponsoring_orgs={
        "value": ["National Science Foundation", "Department of Energy"],
        "quote": "Sponsored by the National Science Foundation",
        "source_url": "https://waterweek.org",
        "more_evidence": [
            {"source_url": "https://waterweek.org", "quote": "and the Department of Energy"},
            {"source_url": "https://waterweek.org", "quote": "a sentence that is not there at all"}]}))
    read = cu.RecordReader(client, Fetch()).read(
        "event", {"name": "Water Week 2027", "website": "https://waterweek.org"},
        fd.criteria("event"))
    assert read.evidence["sponsoring_orgs"]["more_evidence"] == [
        {"source_url": "https://waterweek.org", "quote": "and the Department of Energy"}]
