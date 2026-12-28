"""Complete and Update V3 - Final Priority Corrections (GHUS, 8 Dec 2026): events,
people and the rules they share.

Each correction proved without a network or a model: fixed pages and fixed answers
stand in for both. The organization corrections are in test_complete_update_v3_orgs.
"""

from __future__ import annotations

import re
from types import SimpleNamespace

from agents.collection import complete_update as cu
from agents.collection import field_definitions as fd
from agents.collection import field_standard as fs
from tests.agent.test_complete_update_quality import EVENT, HOME, SUMMIT, TODAY, Web, stated


def _read(**evidence):
    """What a read found: each field with its own quote (``quote`` per field)."""
    read = cu.RecordRead()
    for key, (value, quote) in evidence.items():
        quotes = quote if isinstance(quote, list) else [quote]
        read.evidence[key] = {"value": value, "source_url": HOME, "quote": quotes[0],
                              "evidence": [{"source_url": HOME, "quote": q} for q in quotes],
                              "confidence": "high"}
    return read


class Client:
    """One fixed answer for every call, counting what it was asked."""

    def __init__(self, reply: dict):
        self.reply, self.calls = reply, []
        self.cost_meter = SimpleNamespace(spent_usd=0.0)

    def extract_with_tool(self, **kw):
        self.calls.append(kw)
        return self.reply


# ------------------------------------------------------------ events: roles

def test_an_organization_holds_every_role_a_quote_states_for_it():
    read = _read(organizer=(["Example Energy Agency"], "Organized by Example Energy Agency."),
                 sponsoring_orgs=(["Example Energy Agency", "National Science Foundation"],
                                  ["Sponsored by Example Energy Agency.",
                                   "Thank you to our sponsor, National Science Foundation."]))
    cu.check_found("event", EVENT, {}, read, today=TODAY)
    assert read.evidence["organizer"]["value"] == ["Example Energy Agency"]
    assert read.evidence["sponsoring_orgs"]["value"] == ["Example Energy Agency",
                                                         "National Science Foundation"]


def test_participants_carry_the_role_their_own_quote_states():
    read = _read(participating_organizations=(
        ["Acme Corp (exhibitor)", "Beta Labs", "Gamma Foundation (host)", "Delta Inc"],
        ["Exhibitors include Acme Corp.", "Our partner Beta Labs.",
         "Gamma Foundation is an exhibitor.", "Delta Inc"]))
    read.evidence["participating_organizations"]["items"] = cu._item_evidence(
        "participating_organizations", read.evidence["participating_organizations"]["value"],
        read.evidence["participating_organizations"]["evidence"])
    cu.check_found("event", EVENT, {}, read, today=TODAY)
    kept = read.evidence["participating_organizations"]
    # A partner without a label takes the role its quote states; a host whose quote calls
    # it an exhibitor, and an organization whose quote states no role, are dropped.
    assert kept["value"] == ["Acme Corp (exhibitor)", "Beta Labs (partner)"]
    assert set(kept["dropped"]) == {"Gamma Foundation (host)", "Delta Inc"}
    assert [r["item"] for r in kept["items"]] == kept["value"]


def test_a_venue_host_is_not_an_organizer():
    assert "host" not in fs.STANDARDS["event"]["organizer"].roles
    assert "in partnership with" not in fs.STANDARDS["event"]["organizer"].roles
    why = fs.grade("event", "organizer", "Convention Center",
                   quotes=["The summit is hosted at the Convention Center."])
    assert why and "role" in why
    assert fs.grade("event", "organizer", "Example Energy Agency",
                    quotes=["Hosted by Example Energy Agency."]) is None


def test_a_listed_organization_matches_a_recorded_one_without_its_role():
    assert cu._item_name("participating_organizations", "Acme Corp (exhibitor)") == "Acme Corp"
    assert cu._item_name("sponsoring_orgs", "Acme Corp (USA)") == "Acme Corp (USA)"


# ------------------------------------------------------------ events: place, evidence

def test_the_place_is_not_part_of_an_events_identity_or_its_searches():
    assert "and place" not in cu.EVENT_SYSTEM and "and place" not in cu._IDENTITY_EVENT
    assert "a different city or venue does not make it another event" in cu.EVENT_SYSTEM
    assert "a different city or venue does not make it another event" in cu._IDENTITY_EVENT
    payload = {**EVENT, "organizer": "Example Energy Agency", "city": "Orlando"}
    assert "Orlando" not in cu._context("event", payload)
    asked = []

    def search(query, **kw):
        asked.append(query)
        return []

    # The recorded site does not open, so the reader searches.
    reader = cu.PlannedRecordReader(Client({"status": "different", "pages": []}),
                                    Web({}), search=search)
    cu.complete_record("event", payload, reader)
    assert asked and not any("Orlando" in q for q in asked)


def test_twelve_items_each_with_its_own_quote():
    schema = cu._field_schema("event", "speakers")
    assert schema["properties"]["evidence"]["maxItems"] == 12
    assert "pair for each fact in the value, up to twelve" in cu.EVENT_SYSTEM
    assert "up to six." not in cu.EVENT_SYSTEM
    page = " ".join(f"Speaker {i} Smith." for i in range(12))
    pairs = [{"source_url": HOME, "quote": f"Speaker {i} Smith."} for i in range(12)]
    assert len(cu.RecordReader._checked_pairs(pairs, {HOME: page})) == 12


def test_each_item_of_a_list_is_reported_with_its_own_quote():
    page = "<p>Ana Ruiz, Director, Water Institute.</p><p>Li Wei, Professor, Tech University.</p>"
    client = Client({"identity": {"status": "confirmed", "pages": [HOME]},
                     "speakers": stated(["Ana Ruiz, Director, Water Institute",
                                         "Li Wei, Professor, Tech University"], HOME,
                                        "Ana Ruiz, Director, Water Institute.")})
    client.reply["speakers"]["evidence"].append(
        {"source_url": HOME, "quote": "Li Wei, Professor, Tech University."})
    _done, report = cu.complete_record("event", EVENT, cu.RecordReader(client, Web({HOME: page})))
    row = report["read_but_not_stored"]["speakers"]     # read and reported, not stored
    assert row["confidence"] == "high"
    assert [(i["item"], i["quote"]) for i in row["items"]] == [
        ("Ana Ruiz, Director, Water Institute", "Ana Ruiz, Director, Water Institute."),
        ("Li Wei, Professor, Tech University", "Li Wei, Professor, Tech University.")]


# ------------------------------------------------------------ events: attendance, dates, status

def test_attendance_stays_with_its_own_edition():
    payload = {**EVENT, "start_date": "2027-04-26"}
    read = _read(expected_attendance=(
        ["Expected: about 1,500 at the 2027 edition (per organizer)",
         "Expected: 1,200 at the 2026 edition",
         "Actual: 1,400 at the 2026 edition (per organizer)",
         "Actual: 1,600 at the 2027 edition",
         "1,000 attendees"],
        "About 1,500 are expected in 2027; 1,400 attended in 2026; 1,200 were expected in "
        "2026; 1,600 in 2027; 1,000 attendees."))
    cu.check_found("event", payload, {"start_date": "2027-04-26"}, read, today=TODAY)
    kept = read.evidence["expected_attendance"]
    assert kept["value"] == ["Expected: about 1,500 at the 2027 edition (per organizer)",
                             "Actual: 1,400 at the 2026 edition (per organizer)"]
    assert len(kept["dropped"]) == 3


def test_dates_and_status_are_checked_together():
    read = _read(start_date=("2027-04-28", "April 28, 2027"), end_date=("2027-04-26", "April 26"),
                 event_status=("Completed", "The 2027 summit has ended."))
    cu.check_found("event", EVENT, {}, read, today=TODAY)
    assert read.evidence["start_date"]["confidence"] == "low"
    assert "before the start" in read.evidence["end_date"]["why_low"]
    assert read.evidence["event_status"]["confidence"] == "low"

    read = _read(event_status=("Cancelled", "The summit returns in 2027."))
    cu.check_found("event", EVENT, {"start_date": "2027-04-26"}, read, today=TODAY)
    assert "organizer says so" in read.rejected["event_status"]
    read = _read(event_status=("Postponed", "The 2027 summit has been postponed to the fall."))
    cu.check_found("event", EVENT, {"start_date": "2027-04-26"}, read, today=TODAY)
    assert read.evidence["event_status"]["confidence"] == "high"

    read = _read(event_status=("Scheduled", "The summit was held in March 2026."))
    cu.check_found("event", EVENT, {"start_date": "2026-03-02"}, read, today=TODAY)
    assert read.evidence["event_status"]["confidence"] == "low"
    read = _read(event_status=("Unannounced", "No dates yet."),
                 start_date=("2027-04-26", "April 26, 2027"))
    cu.check_found("event", EVENT, {}, read, today=TODAY)
    assert "still to come" in read.evidence["event_status"]["why_low"]


def test_a_status_that_disagrees_with_the_dates_goes_to_review():
    found = {"value": "Completed", "source_url": HOME, "quote": "q", "confidence": "low",
             "why_low": "Completed, but the edition's dates are not past: proposed for Review"}
    change = cu.decide("event", "event_status", "Scheduled", found, current_from=cu.FROM_FILE)
    assert change.action == cu.CONFLICT and change.value == "Scheduled"


# ------------------------------------------------------------ people

PERSON = {"first_name": "Ana", "last_name": "Ruiz", "role": "Associate Professor",
          "affiliation": "University of Arizona", "city": "Tucson"}


def test_a_person_page_must_connect_to_the_record_itself():
    ok, why = cu.person_connection(PERSON, "https://news.example/ana",
                                   "Ana Ruiz, associate professor at the University of Arizona.")
    assert ok and "organization" in why
    ok, why = cu.person_connection(PERSON, "https://other.example/ana",
                                   "Ana Ruiz leads a startup in Madrid.")
    assert not ok and "0 of the record's details" in why
    ok, _why = cu.person_connection(PERSON, "https://x.example", "A. Garcia, University of Arizona.")
    assert not ok


def test_pages_that_only_agree_with_each_other_do_not_establish_a_person():
    pages = {"https://a.example/ana": "Ana Ruiz is a soil chemist at Delta Labs in Madrid.",
             "https://b.example/ana": "Ana Ruiz of Delta Labs, Madrid, works on soil chemistry."}
    judged = cu._connect("person", PERSON, {"status": "confirmed", "pages": list(pages)},
                         pages, frozenset())
    assert judged["status"] == "uncertain" and judged["pages"] == []
    assert set(judged["not_connected"]) == set(pages)
    assert "or that another listed page establishes" not in cu.PERSON_SYSTEM
    assert "another listed page establishes" not in cu._IDENTITY_PERSON


def test_a_person_whose_pages_do_not_connect_writes_nothing():
    page = "<p>Ana Ruiz leads a startup in Madrid.</p>"
    url = "https://other.example/ana"
    client = Client({"identity": {"status": "confirmed", "pages": [url]},
                     "city": {**stated("Madrid", url, "Ana Ruiz leads a startup in Madrid."),
                              "time_status": "current"}})
    reader = cu.RecordReader(client, Web({url: page}))
    reader._pages = lambda record_type, payload, seen: [(url, page)]
    completed, report = cu.complete_record("person", PERSON, reader)
    assert report["identity"]["status"] == "uncertain" and report["needs_review"]
    assert completed["city"] == "Tucson"


def _person_read(answer: dict, page: str, url: str = "https://www.arizona.edu/ana",
                 payload: dict | None = None):
    client = Client({"identity": {"status": "confirmed", "pages": [url]}, **answer})
    reader = cu.RecordReader(client, Web({url: page}))
    reader._pages = lambda record_type, payload, seen: [(url, page)]
    payload = payload or {**PERSON, "bio_url": url}
    return cu.complete_record("person", payload, reader)


PROFILE = ("<p>Ana Ruiz, Associate Professor, University of Arizona, Tucson.</p>"
           "<p>She was previously a scientist at Bayer Crop Science (2015-2019).</p>")


def test_each_position_is_reported_on_its_own():
    url = "https://www.arizona.edu/ana"
    _done, report = _person_read({
        "role": {**stated("Associate Professor", url,
                          "Ana Ruiz, Associate Professor, University of Arizona, Tucson."),
                 "time_status": "current"},
        "positions": [
            {"organization": "University of Arizona", "role": "Associate Professor",
             "time_status": "current", "source_url": url,
             "quote": "Ana Ruiz, Associate Professor, University of Arizona, Tucson."},
            {"organization": "Bayer Crop Science", "role": "scientist", "time_status": "past",
             "as_of": "2019", "source_url": url,
             "quote": "She was previously a scientist at Bayer Crop Science (2015-2019)."},
            {"organization": "Water Institute", "time_status": "current", "source_url": url,
             "quote": "not on the page"}]}, PROFILE)
    assert [(p["organization"], p["time_status"]) for p in report["positions"]] == [
        ("University of Arizona", "current"), ("Bayer Crop Science", "past")]
    assert all(p["quote"] for p in report["positions"])
    row = next(r for r in report["fields"] if r["field"] == "role")
    assert row["action"] == cu.CONFIRMED


def test_a_current_affiliation_must_be_one_of_the_current_positions():
    url = "https://www.arizona.edu/ana"
    _done, report = _person_read({
        "affiliation": {**stated("Bayer Crop Science", url,
                                 "She was previously a scientist at Bayer Crop Science "
                                 "(2015-2019)."), "time_status": "current"},
        "positions": [{"organization": "University of Arizona", "time_status": "current",
                       "source_url": url,
                       "quote": "Ana Ruiz, Associate Professor, University of Arizona, Tucson."}]},
        PROFILE, payload={k: v for k, v in PERSON.items() if k != "affiliation"} | {
            "bio_url": url, "expertise": "plant science"})
    row = next(r for r in report["fields"] if r["field"] == "affiliation")
    assert row["action"] == cu.CONFLICT and "no current position" in row["note"]


def test_an_appointment_announcement_is_not_proof_of_a_current_position():
    news = "https://news.example/2026/ana"
    page = ("<p>The University of Arizona has appointed Ana Ruiz as Associate Professor.</p>"
            "<p>She will be based in Tucson.</p>")
    quote = "The University of Arizona has appointed Ana Ruiz as Associate Professor."
    _done, report = _person_read({"affiliation": {**stated("University of Arizona", news, quote),
                                                  "time_status": "current", "as_of": "2026"}},
                                 page, url=news, payload={**PERSON, "affiliation": None,
                                                          "expertise": "soil"})
    row = next(r for r in report["fields"] if r["field"] == "affiliation")
    assert row["action"] == cu.CONFLICT and "announcement" in row["note"]
    assert "a dated page from the last two years" not in cu.PERSON_SYSTEM


def test_role_city_and_profile_come_only_from_their_organizations_pages():
    assert "role, unit, workplace city and bio_url: only their organization's own pages" in \
        cu.PERSON_SYSTEM
    reader = cu.PlannedRecordReader(Client({}), Web({}))
    read = cu.RecordRead()
    read.evidence["role"] = {"value": "Associate Professor", "source_url": "https://x.org/a",
                             "quote": "Ana Ruiz, Associate Professor", "confidence": "high",
                             "evidence": [{"source_url": "https://x.org/a",
                                           "quote": "Ana Ruiz, Associate Professor"}]}
    reader._weigh("person", read, fs.GradeContext(title="Ana Ruiz"))
    assert read.evidence["role"]["confidence"] == "low"
    assert "organization" in read.evidence["role"]["why_low"]


def test_contact_details_are_withheld_by_code_unless_asked():
    url = "https://www.arizona.edu/ana"
    quote = "Ana Ruiz, Associate Professor, University of Arizona, Tucson. ana@arizona.edu"
    page = f"<p>{quote}</p><p>Call 520-621-1234.</p>"
    completed, report = _person_read({
        "bio": stated("Ana Ruiz is an associate professor. Contact: ana@arizona.edu", url, quote),
        "email": stated("ana@arizona.edu", url, quote),
        "role": {**stated("Associate Professor", url, quote), "time_status": "current"}}, page)
    assert "email" not in completed and "email" not in str(report["read_but_not_stored"])
    assert "email" in report["rejected"]["bio"]
    row = next(r for r in report["fields"] if r["field"] == "role")
    assert "ana@arizona.edu" not in str(row) and "[email withheld]" in row["quote"]


# ------------------------------------------------------------ shared rules

def test_a_value_needs_its_confidence_and_its_edition_or_time():
    page = "<p>2027 Example Energy Summit. April 26-28, 2027 in Orlando, FL.</p>"
    answer = {"identity": {"status": "confirmed", "pages": [HOME]},
              "city": {"state": "found", "value": "Orlando", "applies_to": "this_edition",
                       "evidence": [{"source_url": HOME,
                                     "quote": "April 26-28, 2027 in Orlando, FL."}]},
              "event_format": {"state": "found", "value": "In person", "confidence": "high",
                               "evidence": [{"source_url": HOME,
                                             "quote": "April 26-28, 2027 in Orlando, FL."}]}}
    _done, report = cu.complete_record("event", EVENT,
                                       cu.RecordReader(Client(answer), Web({HOME: page})))
    rows = {r["field"]: r for r in report["fields"]}
    assert rows["city"]["action"] == cu.CONFLICT and "no confidence" in rows["city"]["note"]
    assert rows["event_format"]["action"] == cu.CONFLICT
    assert "which edition" in rows["event_format"]["note"]

    url = "https://www.arizona.edu/ana"
    _done, report = _person_read({"city": stated("Tucson", url, "Ana Ruiz, Associate Professor, "
                                                 "University of Arizona, Tucson.")},
                                 PROFILE, payload={**PERSON, "city": None, "bio_url": url})
    row = next(r for r in report["fields"] if r["field"] == "city")
    assert row["action"] == cu.CONFLICT and "current" in row["note"]


def test_a_recorded_value_is_kept_and_a_supported_correction_goes_to_review():
    found = {"value": "Phoenix", "source_url": HOME, "quote": "q", "confidence": "high",
             "time_status": "current", "evidence": [{"source_url": HOME, "quote": "q"}]}
    change = cu.decide("person", "city", "Tucson", found, current_from=cu.FROM_FILE)
    assert change.action == cu.CONFLICT and change.value == "Tucson"
    assert change.proposed == "Phoenix" and not change.writes
    assert cu.apply_changes({"city": "Tucson"}, [change]) == {"city": "Tucson"}
    # An empty field is still filled, and a list still gains what it lacks.
    assert cu.decide("person", "city", None, found).action == cu.NEW
    more = cu.decide("event", "sponsoring_orgs", "NSF", {**found, "value": ["NSF", "DOE"]},
                     current_from=cu.FROM_FILE)
    assert more.action == cu.ADDITIONAL and more.value == ["NSF", "DOE"]


def test_not_applicable_is_decided_by_rule():
    online = {**EVENT, "event_format": "Online"}
    read = cu.RecordRead(identity={"status": "confirmed", "pages": [HOME]})
    read.evidence["registration_deadline"] = {"not_applicable": True}
    cu.settle_not_applicable("event", ["venue", "city", "registration_deadline"],
                             {"event_format": "Online"}, read)
    assert read.evidence["venue"] == {"not_applicable": True,
                                      "why": "an online event has no venue, city or state"}
    assert "registration_deadline" not in read.evidence
    assert "no rule" in read.rejected["registration_deadline"]
    assert cu.not_applicable("person", "state_code", {"country": "Morocco"})
    assert cu.not_applicable("person", "state_code", {"country": "USA"}) is None
    assert cu.not_applicable("event", "venue", online) is not None
    assert cu.not_applicable("event", "venue", {"event_format": "Hybrid"}) is None


def test_a_field_never_read_is_not_reported_as_not_found():
    # Budget reached, not yet collected and source unavailable stay apart from not found
    # (each decided by code, not by the model).
    assert cu.BUDGET_REACHED != cu.NOT_FOUND and cu.NOT_YET_COLLECTED != cu.NOT_FOUND
    reader = cu.RecordReader(Client({}), Web({}))
    reader._pages = lambda record_type, payload, seen: []
    _done, report = cu.complete_record("event", EVENT, reader)
    actions = {r["action"] for r in report["fields"] if r["field"] not in EVENT}
    assert actions == {cu.SOURCE_UNAVAILABLE}


def test_the_group_prompt_no_longer_asks_for_identity():
    group = cu.PlannedRecordReader(Client({}), Web({}))._group_system("event")
    assert "1. Identity is settled" in group
    assert "In the identity part of your answer" not in group
    assert "In the identity part of your answer" in cu.EVENT_SYSTEM
    person = cu.PlannedRecordReader(Client({}), Web({}))._group_system("person")
    assert "In the identity part of your answer" not in person
    assert person.count("Answer format, for every field") == 1


def test_the_early_bird_exception_is_gone_everywhere():
    assert "unless it is the only one" not in cu.EVENT_SYSTEM
    assert "even when it is the only deadline" in cu.EVENT_SYSTEM
    assert "early-bird" in fs.STANDARDS["event"]["registration_deadline"].note
    document = {d.doc_key: d.definition for d in fd.not_stored("event")}
    assert re.search(r"even the only one", cu.applied_definitions("event", document)[
        "registration_deadline"])


# 14 Dec 2026 (agent optimization 10 and 11)

def test_a_position_keeps_its_unit_and_years_only_when_the_quote_states_them():
    url = "https://www.arizona.edu/ana"
    _done, report = _person_read({
        "role": {**stated("Associate Professor", url,
                          "Ana Ruiz, Associate Professor, University of Arizona, Tucson."),
                 "time_status": "current"},
        "positions": [
            {"organization": "University of Arizona", "role": "Associate Professor",
             "unit": "Department of Hydrology", "start_year": "2021",
             "time_status": "current", "source_url": url,
             "quote": "Ana Ruiz, Associate Professor, University of Arizona, Tucson."},
            {"organization": "Bayer Crop Science", "role": "scientist", "time_status": "current",
             "start_year": "2015", "end_year": "2019", "source_url": url,
             "quote": "She was previously a scientist at Bayer Crop Science (2015-2019)."}]},
        PROFILE)
    first, second = report["positions"]
    assert "unit" not in first and "start_year" not in first      # not in its quote
    assert (second["start_year"], second["end_year"], second["time_status"]) == (
        "2015", "2019", "past")                                    # an end year: not current
    assert second["confidence"] == "low"


def test_an_orcid_profile_connects_through_the_id_its_own_profile_links():
    judged = {"status": "confirmed",
              "pages": ["https://www.arizona.edu/ana", "https://orcid.org/0000-0002-1825-0097"]}
    texts = {"https://www.arizona.edu/ana":
             "Ana Ruiz, Associate Professor, University of Arizona, Tucson. "
             "ORCID: https://orcid.org/0000-0002-1825-0097",
             "https://orcid.org/0000-0002-1825-0097": "Ana Ruiz. Works: soil moisture."}
    payload = {"name": "Ana Ruiz", "last_name": "Ruiz", "affiliation": "University of Arizona",
               "role": "Associate Professor", "city": "Tucson"}
    out = cu._connect("person", payload, judged, texts, frozenset())
    assert "https://orcid.org/0000-0002-1825-0097" in out["pages"]
    other = cu._connect("person", payload, {**judged, "pages": [
        "https://orcid.org/0000-0002-1825-0097"]}, texts, frozenset())
    assert other["pages"] == []                  # alone, an ORCID page connects nothing


def test_the_edition_is_settled_once_and_told_to_every_group():
    about = ["https://summit.example/2027"]
    edition = cu.settled_edition({"edition": {"status": "next_announced", "year": "2027",
                                              "start_date": "2027-03-02",
                                              "page": about[0]}}, about)
    assert edition["start_date"] == "2027-03-02"
    elsewhere = cu.settled_edition({"edition": {"status": "next_announced", "year": "2027",
                                                "start_date": "2027-03-02",
                                                "page": "https://other.example"}}, about)
    assert "start_date" not in elsewhere and elsewhere["note"]
    text = cu.group_message("event", {"name": "Water Summit"}, ["venue"], {"venue": "Where."},
                            {}, [], group="place", edition=edition)
    assert "Edition described" in text and "2027-03-02" in text
    assert "edition" in cu.EVENT_IDENTITY_SCHEMA["properties"]
    assert "edition" not in cu.IDENTITY_SCHEMA["properties"]
