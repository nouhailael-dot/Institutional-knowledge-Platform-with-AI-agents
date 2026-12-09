"""Complete and Update (GHUS, 2 Dec 2026): approved definitions, one rule, three record types."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import json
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

def found(value, confidence="medium", **more):
    return {"value": value, "source_url": "https://ex.org/a", "quote": "q",
            "evidence": [{"source_url": "https://ex.org/a", "quote": "q"}],
            "confidence": confidence, **more}


@pytest.mark.parametrize("current, current_from, evidence, action, value", [
    (None, None, found("Denver"), cu.NEW, "Denver"),
    ("Denver", cu.FROM_FILE, found("denver"), cu.CONFIRMED, "Denver"),
    ("Boulder", cu.FROM_FILE, found("Denver"), cu.CONFLICT, "Boulder"),      # kept; Review
    ("Boulder", cu.FROM_GHUS, found("Denver"), cu.PROTECTED, "Boulder"),     # a person's value
    ("Boulder", cu.FROM_FILE, found("Denver", "low"), cu.CONFLICT, "Boulder"),
    (None, None, found("Denver", "low"), cu.CONFLICT, None),                 # never a weak fill
    ("Boulder", cu.FROM_FILE, None, cu.UNCHANGED, "Boulder"),                # never removed
    (None, None, None, cu.NOT_FOUND, None),
    (None, None, {"not_applicable": True}, cu.NOT_APPLICABLE, None),
    ("Boulder", cu.FROM_FILE, found("Denver", historical="another edition"), cu.HISTORICAL, "Boulder"),
])
def test_one_rule_decides_every_field(current, current_from, evidence, action, value):
    # A person's city: an event's place for its edition goes to Review instead
    # (test_complete_update_quality: a different venue or city is a conflict).
    change = cu.decide("person", "city", current, evidence, current_from=current_from)
    assert (change.action, change.value) == (action, value)
    if current == "Boulder" and evidence and evidence.get("confidence") == "medium" \
            and action == cu.CONFLICT:
        # 8 Dec 2026 (GHUS V3): the recorded value stays; the supported correction is
        # proposed for Review with its evidence.
        assert change.proposed == "Denver" and change.source_url and not change.writes


def test_a_richer_value_is_never_replaced_by_a_poorer_one():
    rich = "Associate Professor, Department of Soil Science"
    kept = cu.decide("person", "role", rich, found("Associate Professor"), current_from=cu.FROM_FILE)
    assert (kept.action, kept.value) == (cu.CONFIRMED, rich)
    more = cu.decide("person", "role", "Associate Professor", found(rich), current_from=cu.FROM_FILE)
    assert (more.action, more.value) == (cu.ADDITIONAL, rich)


def test_a_list_field_gains_new_values_and_loses_none():
    change = cu.decide("event", "sponsoring_orgs", "NSF; DOE", found(["DOE", "USDA"]),
                       current_from=cu.FROM_FILE)
    assert change.action == cu.ADDITIONAL and change.value == ["NSF", "DOE", "USDA"]
    same = cu.decide("event", "sponsoring_orgs", ["NSF"], found("nsf"), current_from=cu.FROM_FILE)
    assert same.action == cu.CONFIRMED


def test_identity_fields_go_to_review_and_another_edition_is_history():
    moved = cu.decide("event", "start_date", "2026-05-01", found("2026-06-15"),
                      current_from=cu.FROM_FILE)
    assert moved.action == cu.CONFLICT and moved.value == "2026-05-01" and not moved.writes
    assert moved.proposed == "2026-06-15"
    other = cu.decide("event", "name", "Water Week 2026", found("Water Week 2027"),
                      current_from=cu.FROM_FILE)
    assert other.action == cu.HISTORICAL
    assert cu.series_name("42nd Annual WateReuse Symposium 2027") == cu.series_name(
        "WateReuse Symposium")


def test_a_new_affiliation_never_replaces_the_recorded_one_here():
    both = cu.decide("person", "affiliation", "University of Arizona", found("Bayer Crop Science"),
                     current_from=cu.FROM_FILE)
    assert both.action == cu.CONFLICT and both.value == "University of Arizona"
    assert "may hold both" in both.note
    # Even with a page saying they moved: proposed in Review (8 Dec 2026, GHUS V3).
    moved = cu.decide("person", "affiliation", "University of Arizona",
                      found("Bayer Crop Science", move_evidence=True), current_from=cu.FROM_FILE)
    assert moved.action == cu.CONFLICT and moved.value == "University of Arizona"
    assert moved.proposed == "Bayer Crop Science" and "Review" in moved.note


def test_conflicting_pages_are_kept_side_by_side():
    alternatives = [{"value": "Denver", "source_url": "a", "quote": "x"},
                    {"value": "Boulder", "source_url": "b", "quote": "y"}]
    change = cu.decide("event", "city", None, found("Denver", conflict=alternatives))
    assert change.action == cu.CONFLICT and change.proposed == alternatives and not change.writes


# ------------------------------------------------------------ checking values

PAGES = {"https://waterweek.org": "Register at https://waterweek.org/register today."}


@pytest.mark.parametrize("key, value, quotes, kept", [
    ("event_type", "conference", "", "Conference"),
    ("event_type", "Congress", "", None),
    ("access_type", ["Paid", "Members only"], "", "Paid; Members only"),
    ("start_date", "2027-05-03", "on 3 May 2027", "2027-05-03"),
    ("start_date", "2027-05-03", "in May", None),                       # the year must be quoted
    ("start_date", "05/03/2027", "on 3 May 2027", None),
    ("registration_url", "https://waterweek.org/register", "", "https://waterweek.org/register"),
    ("registration_url", "https://www.eventbrite.com/e/1", "", None),
    ("registration_url", "https://elsewhere.org/x", "", None),          # on no page read
    ("country", "USA", "", "United States"),
    ("state_code", "Nevada", "", "NV"),                 # a state's name, written as its code
    ("state_code", "Ontario", "", None),                # not a US state
    ("expected_attendance", "Expected: about 1,500 (per organizer)", "We expect 1,500 attendees", 
     "Expected: about 1,500 (per organizer)"),
    ("expected_attendance", "Expected: about 2,000", "We expect 1,500 attendees", None),
])
def test_values_are_checked_by_the_code(key, value, quotes, kept):
    result, _dropped, refused = cu.check_value("event", key, value, quotes, PAGES)
    assert result == kept and (refused is None) == (kept is not None)


def test_each_item_of_a_list_needs_its_own_evidence():
    value, dropped, refused = cu.check_value(
        "event", "sponsoring_orgs", ["National Science Foundation", "Bill and Melinda Gates Foundation"],
        "Sponsored by the National Science Foundation", PAGES)
    assert value == ["National Science Foundation"] and dropped and refused is None


# ------------------------------------------------------------ reading events and people

PAGE = ("<html><body><h1>Water Week 2027</h1><p>Water Week 2027 takes place in Denver, "
        "Colorado on 3 May 2027.</p><p>Sponsored by the National Science Foundation and "
        "the Department of Energy.</p></body></html>")
SITE = "https://waterweek.org"


class Fetch:
    def __init__(self, page=PAGE):
        self.asked, self.page = [], page

    def __call__(self, url):
        self.asked.append(url)
        return SimpleNamespace(url=url, content=self.page)


class Client:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []
        self.cost_meter = SimpleNamespace(spent_usd=0.0)

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        self.cost_meter.spent_usd += 0.02
        return self.answers.pop(0) if self.answers else {}


def answer(status="confirmed", pages=(SITE,), **fields):
    out = {"identity": {"status": status, "pages": list(pages), "reason": "same name and organizer"}}
    for key, item in fields.items():
        quote = item.pop("quote", None)
        url = item.pop("source_url", SITE)
        out[key] = {"state": "found", "applies_to": "this_edition", "confidence": "medium",
                    "evidence": [{"source_url": url, "quote": quote}], **item}
    return out


EVENT = {"name": "Water Week 2027", "website": SITE}


def test_an_answer_counts_only_when_its_quote_is_on_a_page_about_the_record():
    client = Client(answer(
        city={"value": "Denver", "quote": "takes place in Denver, Colorado on 3 May 2027"},
        venue={"value": "Convention Center", "quote": "held at the Denver Convention Center"}))
    read = cu.RecordReader(client, Fetch()).read("event", EVENT, fd.criteria("event"))
    assert read.evidence["city"]["value"] == "Denver" and read.identity["status"] == "confirmed"
    assert "venue" not in read.evidence and "no quote was found" in read.rejected["venue"]
    assert fd.criteria("event")["city"] in client.calls[0]["user"]


def test_a_record_whose_identity_is_not_established_writes_nothing():
    client = Client(answer(status="uncertain", pages=(),
                           city={"value": "Denver", "quote": "takes place in Denver, Colorado"}))
    completed, done = cu.complete_record("event", {**EVENT, "city": None},
                                         cu.RecordReader(client, Fetch()))
    assert completed.get("city") is None and done["needs_review"]
    assert done["counts"].get(cu.NEW) is None and len(client.calls) == 1   # no follow-up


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
    assert len(queries) == 2 and all('"Ana Ruiz"' in q for q in queries)


def test_a_record_is_completed_and_updated_with_a_report():
    client = Client(answer(
        city={"value": "Denver", "quote": "takes place in Denver, Colorado on 3 May 2027",
              "confidence": "high"},
        sponsoring_orgs={"value": ["National Science Foundation", "Department of Energy"],
                         "quote": "Sponsored by the National Science Foundation and the Department of Energy"},
        speakers={"value": ["A. Person"], "quote": "Water Week 2027 takes place in Denver"}))
    payload = {**EVENT, "city": "Boulder", "sponsoring_orgs": "National Science Foundation",
               "data_feed": {"row_number": 2}}
    completed, done = cu.complete_record("event", payload, cu.RecordReader(client, Fetch()))
    # 8 Dec 2026: a different place for the edition is a move or a correction, decided
    # in Review; the recorded city stays.
    assert completed["city"] == "Boulder"
    assert completed["sponsoring_orgs"] == ["National Science Foundation", "Department of Energy"]
    assert done["counts"][cu.CONFLICT] == 1 and done["counts"][cu.ADDITIONAL] == 1
    assert "speakers" not in completed                       # read, not stored, and not supported
    assert done["cost_usd"] == pytest.approx(0.02)
    assert {r["label"] for r in done["fields"]} >= {"Conflict", "Additional detail"}


def test_typed_by_ghus_is_protected_and_stored_values_go_to_review():
    reply = lambda: answer(city={"value": "Denver", "quote": "takes place in Denver, Colorado"})
    typed, done = cu.complete_record("event", {**EVENT, "city": "Boulder"},
                                     cu.RecordReader(Client(reply()), Fetch()), typed_by_ghus=True)
    assert typed["city"] == "Boulder" and done["counts"][cu.PROTECTED] == 1
    stored, done = cu.complete_record("event", EVENT, cu.RecordReader(Client(reply()), Fetch()),
                                      existing={"city": "Boulder"})
    row = next(f for f in done["fields"] if f["field"] == "city")
    assert row["action"] == cu.CONFLICT and row["proposed"] == "Denver" and "city" not in stored


def test_contact_details_are_asked_only_when_wanted():
    client = Client(answer())
    cu.complete_record("person", {"first_name": "Ana", "last_name": "Ruiz",
                                  "bio_url": "https://uni.edu/ana"},
                       cu.RecordReader(client, Fetch()))
    asked = client.calls[0]["input_schema"]["properties"]
    assert "email" not in asked and "phone" not in asked
    client = Client(answer())
    cu.complete_record("person", {"first_name": "Ana", "last_name": "Ruiz",
                                  "bio_url": "https://uni.edu/ana"},
                       cu.RecordReader(client, Fetch()), collect_contact=True)
    assert "email" in client.calls[0]["input_schema"]["properties"]


def test_a_past_position_is_history_not_the_current_value():
    page = ("<p>Ana Ruiz, University of Arizona.</p>"
            "<p>Ana Ruiz was formerly a researcher at Bayer Crop Science.</p>")
    client = Client(answer(pages=("https://uni.edu/ana",), affiliation={
        "value": "Bayer Crop Science", "quote": "Ana Ruiz was formerly a researcher at Bayer Crop Science",
        "source_url": "https://uni.edu/ana", "time_status": "past"}))
    completed, done = cu.complete_record(
        "person", {"first_name": "Ana", "last_name": "Ruiz", "bio_url": "https://uni.edu/ana",
                   "affiliation": "University of Arizona"}, cu.RecordReader(client, Fetch(page)))
    row = next(f for f in done["fields"] if f["field"] == "affiliation")
    assert row["action"] == cu.HISTORICAL and completed["affiliation"] == "University of Arizona"


def test_one_follow_up_search_for_essential_fields_then_stop():
    hits = [SimpleNamespace(url="https://waterweek.org/venue", title="Water Week 2027 venue",
                            snippet="Water Week 2027")]
    queries = []
    client = Client(answer(city={"value": "Denver", "quote": "takes place in Denver, Colorado"}),
                    answer(pages=("https://waterweek.org/venue",)))
    # The first searches find nothing new; the follow-up's field-specific one does.
    reader = cu.RecordReader(client, Fetch(), search=lambda q: queries.append(q) or (
        hits if "venue" in q else []))
    read = reader.read("event", EVENT, fd.criteria("event"))
    assert read.followup["tried"] and read.followup["pages"] == ["https://waterweek.org/venue"]
    assert len(client.calls) == 2 and "Follow-up read" in client.calls[1]["user"]
    assert set(client.calls[1]["input_schema"]["properties"]) <= {"identity", *cu.ESSENTIAL["event"]}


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



def test_the_three_prompts_are_their_own_and_cover_the_task():
    from agents.collection.light_pull_reader import LightPullReader
    from agents.collection.update_reader import DefinitionsUpdateReader

    org = DefinitionsUpdateReader.system
    assert org != LightPullReader.system and "three" not in LightPullReader.system
    assert cu.SYSTEMS["event"] != cu.SYSTEMS["person"]
    assert "edition" in cu.EVENT_SYSTEM and "same name" in cu.PERSON_SYSTEM
    for prompt in (*cu.SYSTEMS.values(), org):
        assert "untrusted" in prompt and "Identity" in prompt
    for word in ("received", "distributed", "TRL", "headquartered", "parent"):
        assert word in org
    assert "IRS" in DefinitionsUpdateReader.registers_note


def test_events_and_people_get_a_dated_message():
    client = Client(answer())
    cu.RecordReader(client, Fetch()).read("event", EVENT, fd.criteria("event"))
    call = client.calls[0]
    assert call["system"] == cu.EVENT_SYSTEM
    assert call["user"].startswith("Today's date: ") and "{today}" not in call["user"]
    assert "Source: the record's own page" in call["user"]


def test_an_answer_cut_off_at_its_limit_is_asked_again_in_halves():
    class Cut(Client):
        def extract_with_tool(self, **kwargs):
            out = super().extract_with_tool(**kwargs)
            self.last_stop_reason = "max_tokens" if len(self.calls) == 1 else "tool_use"
            return out

    city = {"value": "Denver", "quote": "takes place in Denver, Colorado"}
    client = Cut({}, answer(city=dict(city)), answer(city=dict(city)))
    read = cu.RecordReader(client, Fetch()).read("event", EVENT, fd.criteria("event"))
    assert len(client.calls) == 3 and read.identity["status"] == "confirmed"
    assert read.evidence["city"]["value"] == "Denver"


def test_addresses_match_without_www_or_slash():
    value, _d, refused = cu.check_value("event", "website", "https://nextgen.org",
                                        "", {"https://www.nextgen.org/": "text"})
    assert value == "https://nextgen.org" and refused is None


def test_an_answer_nested_under_the_tool_name_is_unwrapped():
    city = {"value": "Denver", "quote": "takes place in Denver, Colorado"}
    client = Client({"record_fields": answer(city=city)})
    read = cu.RecordReader(client, Fetch()).read("event", EVENT, fd.criteria("event"))
    assert len(client.calls) == 1 and read.identity["status"] == "confirmed"
    assert read.evidence["city"]["value"] == "Denver"


def test_asking_again_stops_when_the_record_budget_is_used():
    class Costly(Client):
        def extract_with_tool(self, **kwargs):
            out = super().extract_with_tool(**kwargs)
            self.cost_meter.spent_usd += 0.50
            return out

    client = Costly({}, {}, {}, {})
    read = cu.RecordReader(client, Fetch(), max_usd=0.60).read("event", EVENT, fd.criteria("event"))
    assert len(client.calls) == 2 and "budget" in (read.error or "")
    assert not read.evidence


def test_the_shared_client_unwraps_only_a_wrapped_answer():
    from agents.common.llm import unwrap_tool_input

    schema = {"properties": {"identity": {}, "city": {}}}
    inner = {"identity": {"status": "confirmed"}, "city": {"state": "found"}}
    assert unwrap_tool_input({"record_fields": inner}, schema) == inner
    assert unwrap_tool_input({"record_fields": json.dumps(inner)}, schema) == inner
    assert unwrap_tool_input({"city": {"state": "found"}}, schema) == {"city": {"state": "found"}}
    assert unwrap_tool_input({"other": {"x": 1}}, schema) == {"other": {"x": 1}}


def test_what_was_not_written_goes_to_review_once_the_record_is_stored(monkeypatch):
    from contextlib import nullcontext

    from agents.datafeed import stage_import
    from agents.enrichment import decisions

    calls = []
    monkeypatch.setattr(decisions, "raise_record_field_reviews",
                        lambda session, **kw: calls.append(kw) or [{"action": "raised"}])
    session = SimpleNamespace(begin_nested=nullcontext, commit=lambda: None,
                              rollback=lambda: None)
    conflict = {"field": "end_date", "action": "conflict", "proposed": "2027-04-28"}
    completion = [{"row_number": 2, "for_review": [conflict], "identity": {"status": "confirmed"}},
                  {"row_number": 3, "for_review": [conflict]},
                  {"row_number": 4, "for_review": []}]
    admissions = [{"row_number": 2, "outcome": "stored", "entity_id": "e-2"},
                  {"row_number": 3, "outcome": "possible_duplicate"}]
    stage_import._raise_completion_reviews(session, "event", completion, admissions, "run-1")
    assert [c["entity_id"] for c in calls] == ["e-2"] and calls[0]["run_id"] == "run-1"
    assert completion[0]["review_items"] == 1
    assert completion[1]["review"] == "not raised: the record was not stored"
    assert all("for_review" not in r for r in completion)
