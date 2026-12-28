"""Complete and Update - Priority Improvements (GHUS, 8 Dec 2026).

Each safeguard the code adds to the prompts, proved without a network or a model:
fixed pages and fixed answers stand in for both.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from agents.collection import complete_update as cu
from agents.collection import field_definitions as fd
from agents.collection import record_pages as rp

TODAY = datetime(2026, 12, 8, tzinfo=UTC)


def doc(url: str, html: str):
    return SimpleNamespace(url=url, content=html)


class Web:
    """A fetch over fixed pages; anything else fails like a closed site."""

    def __init__(self, pages: dict[str, str]):
        self.pages, self.asked = pages, []

    def __call__(self, url: str):
        self.asked.append(url)
        for known, html in self.pages.items():
            if known.rstrip("/") == url.rstrip("/"):
                return doc(url, html)
        raise RuntimeError("403 Forbidden")


class Model:
    """Identity with every page given; each field from a fixed answer."""

    def __init__(self, answers: dict[str, dict], status: str = "confirmed"):
        self.answers, self.status, self.calls = answers, status, []
        self.cost_meter = SimpleNamespace(spent_usd=0.0)

    def extract_with_tool(self, **kw):
        self.calls.append(kw)
        self.cost_meter.spent_usd += 0.01
        urls = re.findall(r"^PAGE (\S+)", (kw.get("cached_user") or "") + "\n" + kw["user"], re.M)
        if kw["tool_name"] == "identity":
            return {"status": self.status, "pages": urls, "reason": "same name and organizer"}
        asked = re.findall(r"^- (\w+): ", kw["user"].split("Current values")[0], re.M)
        out = {}
        for key in asked:
            answer = self.answers.get(key)
            ok = answer and answer["evidence"][0]["source_url"] in urls
            out[key] = answer if ok else {"state": "not_stated"}
        return out


def stated(value, url, quote, **more):
    return {"state": "found", "value": value, "confidence": "high", "applies_to": "this_edition",
            "evidence": [{"source_url": url, "quote": quote}], **more}


HOME = "https://summit.example/"
SUMMIT = """<html><head><title>2027 Example Energy Summit</title></head><body>
<h1>2027 Example Energy Summit</h1><p>April 26-28, 2027 in Orlando, FL.</p></body></html>"""
EVENT = {"name": "2027 Example Energy Summit", "website": HOME}


# ------------------------------------------------------------ budget and searches

def test_fields_left_unread_by_the_budget_are_reported_as_budget_reached():
    model = Model({"city": stated("Orlando", HOME, "April 26-28, 2027 in Orlando, FL.")})
    # Identity and the first group fit in $0.02; the second group would not.
    reader = cu.PlannedRecordReader(model, Web({HOME: SUMMIT}), max_usd=0.02)
    completed, report = cu.complete_record("event", EVENT, reader)
    rows = {r["field"]: r for r in report["fields"]}
    assert rows["city"]["action"] == cu.NEW
    for key in ("organizer", "sponsoring_orgs", "description", "registration_url"):
        assert rows[key]["action"] == cu.BUDGET_REACHED, key
        assert rows[key]["label"] == "Budget reached" and "budget" in rows[key]["note"]
        assert completed.get(key) is None                   # never written as "not found"
    assert report["recorded_pages"] == {HOME: "opened"}


def test_no_web_search_when_the_records_own_pages_name_it():
    queries = []
    search = lambda q, **kw: queries.append(q) or [{"url": "https://other.org/x",
                                                    "title": "2027 Example Energy Summit"}]
    web = Web({HOME: SUMMIT, "https://other.org/x": SUMMIT})
    got = rp.gather("event", {}, fetch=web, search=search, own_urls=[HOME], hints=(),
                    searches=["q1", "q2"], name="2027 Example Energy Summit",
                    search_only_if_needed=True)
    assert queries == [] and got.own_sufficient
    assert [p.url for p in got.pages] == [HOME]
    assert any(n["step"] == "search" and "skipped" in n for n in got.notes)
    # Before 8 Dec (and for the other callers): the searches are made as before.
    rp.gather("event", {}, fetch=web, search=search, own_urls=[HOME], hints=(),
              searches=["q1", "q2"], name="2027 Example Energy Summit")
    assert queries == ["q1", "q2"]


def test_a_search_is_still_made_when_the_recorded_page_does_not_open():
    queries = []
    search = lambda q, **kw: queries.append(q) or []
    got = rp.gather("event", {}, fetch=Web({}), search=search, own_urls=[HOME], hints=(),
                    searches=["q1"], name="2027 Example Energy Summit",
                    search_only_if_needed=True)
    assert queries == ["q1"] and not got.own_sufficient


def test_a_persons_own_profile_gives_their_employers_site_without_a_search():
    profile = "https://morrisoninstitute.asu.edu/people/sarah-porter"
    page = ("<html><title>Sarah Porter | Kyl Center for Water Policy</title><body>"
            "<h1>Sarah Porter</h1><p>Director, Kyl Center for Water Policy</p></body></html>")
    queries = []
    got = rp.gather("person", {"affiliation": "Kyl Center for Water Policy"},
                    fetch=Web({profile: page}), search=lambda q, **kw: queries.append(q) or [],
                    own_urls=[profile], hints=(), searches=["q1"], name="Sarah Porter",
                    search_only_if_needed=True)
    assert queries == [] and got.employer_site == "asu.edu"


def test_a_recorded_page_that_does_not_open_is_kept_but_not_confirmed():
    third = "https://news.example/summit"
    model = Model({"city": stated("Orlando", third, "April 26-28, 2027 in Orlando, FL.")})
    search = lambda q, **kw: [{"url": third, "title": "2027 Example Energy Summit"}]
    reader = cu.PlannedRecordReader(model, Web({third: SUMMIT}), search=search)
    completed, report = cu.complete_record("event", EVENT, reader)
    assert report["recorded_pages"] == {HOME: "could not be opened"}
    row = next(r for r in report["fields"] if r["field"] == "website")
    assert row["action"] == cu.UNCHANGED and completed["website"] == HOME
    assert "could not be opened" in row["note"]


# ------------------------------------------------------------ evidence per fact

def test_each_item_needs_a_quote_of_its_own_not_words_scattered_over_several():
    quotes = ["Colorado State University hosts the summit.", "Lunch is served in the hall.",
              "Sponsored by the Water Conservation District."]
    items = ["Water Conservation District", "Colorado Water Conservation Board"]
    value, dropped, refused = cu.check_value("event", "sponsoring_orgs", items,
                                             " ".join(quotes), {}, quotes=quotes)
    assert value == ["Water Conservation District"] and refused is None
    assert dropped == ["Colorado Water Conservation Board"]
    # A name and its title on the next line are one statement.
    assert cu._stated_alone("speakers", "Ana Ruiz, Director of Water Policy",
                            ["Ana Ruiz", "Director of Water Policy"])


def _event_read(page: str, deadline_quote: str):
    client = SimpleNamespace(calls=[], cost_meter=SimpleNamespace(spent_usd=0.0))
    reply = {"identity": {"status": "confirmed", "pages": [HOME], "reason": "same name"},
             "registration_deadline": {"state": "found", "value": "2027-03-01",
                                       "applies_to": "this_edition", "confidence": "high",
                                       "evidence": [{"source_url": HOME, "quote": deadline_quote}]}}
    client.extract_with_tool = lambda **kw: client.calls.append(kw) or reply
    criteria = {**fd.criteria("event"), "registration_deadline": "The last day to register."}
    return cu.RecordReader(client, Web({HOME: page})).read("event", EVENT, criteria)


def test_an_early_bird_deadline_is_never_the_registration_deadline():
    page = ("<html><title>2027 Example Energy Summit</title><body><p>2027 Example Energy Summit."
            "</p><p>Early-bird registration ends March 1, 2027.</p>"
            "<p>Registration closes April 20, 2027.</p></body></html>")
    read = _event_read(page, "Early-bird registration ends March 1, 2027.")
    assert "registration_deadline" not in read.evidence
    assert "early-bird" in read.rejected["registration_deadline"]
    # 8 Dec 2026 (GHUS V3): not even when it is the only deadline the pages give.
    only = page.replace("<p>Registration closes April 20, 2027.</p>", "")
    read = _event_read(only, "Early-bird registration ends March 1, 2027.")
    assert "registration_deadline" not in read.evidence
    assert "early-bird" in read.rejected["registration_deadline"]
    # The approved definition sent with the record says so too.
    document = {d.doc_key: d.definition for d in fd.not_stored("event")}
    assert "unless it" in document["registration_deadline"]
    sent = cu.applied_definitions("event", document)["registration_deadline"]
    assert "unless" not in sent and "even the only one" in sent


# ------------------------------------------------------------ people: current, past, planned

def _person(answer: dict, page: str):
    url = "https://uni.edu/ana"
    client = SimpleNamespace(cost_meter=SimpleNamespace(spent_usd=0.0))
    reply = {"identity": {"status": "confirmed", "pages": [url], "reason": "same person"}}
    for key, item in answer.items():
        reply[key] = {"state": "found", "confidence": "high",
                      "evidence": [{"source_url": url, "quote": item.pop("quote")}], **item}
    client.extract_with_tool = lambda **kw: reply
    payload = {"first_name": "Ana", "last_name": "Ruiz", "bio_url": url,
               "role": "Associate Professor", "affiliation": "Water Institute"}
    return cu.complete_record("person", payload, cu.RecordReader(client, Web({url: page})))


def test_a_position_on_an_old_page_is_not_taken_as_current():
    page = "<p>Ana Ruiz is Director of the Water Institute (2021).</p>"
    completed, report = _person({"role": {
        "value": "Director of the Water Institute", "time_status": "current", "as_of": "2021-03-01",
        "quote": "Ana Ruiz is Director of the Water Institute (2021)."}}, page)
    row = next(r for r in report["fields"] if r["field"] == "role")
    assert row["action"] == cu.CONFLICT and completed["role"] == "Associate Professor"
    assert "too old" in row["note"]


def test_a_planned_position_is_kept_apart():
    page = "<p>Ana Ruiz will join the Water Institute as Director in 2027.</p>"
    completed, report = _person({"role": {
        "value": "Director, Water Institute", "time_status": "planned",
        "quote": "Ana Ruiz will join the Water Institute as Director in 2027."}}, page)
    row = next(r for r in report["fields"] if r["field"] == "role")
    assert row["action"] == cu.HISTORICAL and completed["role"] == "Associate Professor"
    assert "future" in row["note"]


# ------------------------------------------------------------ checks across fields

def _read(**evidence):
    read = cu.RecordRead()
    for key, value in evidence.items():
        read.evidence[key] = {"value": value, "source_url": HOME, "quote": "q",
                              "evidence": [{"source_url": HOME, "quote": "q"}],
                              "confidence": "high"}
    return read


def test_an_organizer_is_listed_again_only_where_a_quote_states_that_role():
    read = _read(organizer=["Example Energy Agency"],
                 sponsoring_orgs=["Example Energy Agency", "National Science Foundation"],
                 participating_organizations=["Example Energy Agency (partner)"])
    cu.check_found("event", EVENT, {}, read, today=TODAY)
    assert read.evidence["sponsoring_orgs"]["value"] == ["National Science Foundation"]
    assert read.evidence["sponsoring_orgs"]["dropped"] == ["Example Energy Agency"]
    assert "participating_organizations" not in read.evidence
    assert "role" in read.rejected["participating_organizations"]


def test_the_same_information_is_not_written_in_two_fields():
    text = "A summit on clean energy innovation for researchers and investors."
    read = _read(description=text, themes=text)
    cu.check_found("event", EVENT, {}, read, today=TODAY)
    assert "description" in read.evidence and "themes" not in read.evidence
    assert "description" in read.rejected["themes"]
    # Already recorded in another field: not written again.
    read = _read(themes=text)
    cu.check_found("event", EVENT, {"description": text}, read, today=TODAY)
    assert "themes" not in read.evidence


def test_a_us_state_goes_with_the_united_states():
    read = _read(state_code="NV")
    cu.check_found("event", EVENT, {"country": "Canada"}, read, today=TODAY)
    assert "state_code" not in read.evidence and "Canada" in read.rejected["state_code"]
    read = _read(state_code="NV", country="United States")
    cu.check_found("event", EVENT, {}, read, today=TODAY)
    assert read.evidence["state_code"]["value"] == "NV"


def test_an_undated_event_is_its_next_edition_never_a_past_one():
    payload = {"name": "Example Energy Summit", "website": HOME}
    read = _read(start_date="2025-04-26", city="Orlando", description="A yearly energy summit.")
    cu.check_found("event", payload, {}, read, today=TODAY)
    assert "past edition" in read.evidence["start_date"]["historical"]
    assert "historical" in read.evidence["city"]
    assert "historical" not in read.evidence["description"]   # the series, not an edition
    # The name says which edition: its own dates are not "a past edition".
    read = _read(start_date="2025-04-26")
    cu.check_found("event", {"name": "Example Energy Summit 2025"}, {}, read, today=TODAY)
    assert "historical" not in read.evidence["start_date"]
    # A coming edition is kept.
    read = _read(start_date="2027-04-26")
    cu.check_found("event", payload, {}, read, today=TODAY)
    assert "historical" not in read.evidence["start_date"]


def test_a_month_without_a_day_is_reported_never_stored():
    page = "<p>2027 Example Energy Summit returns in April 2027.</p>"
    client = SimpleNamespace(cost_meter=SimpleNamespace(spent_usd=0.0))
    client.extract_with_tool = lambda **kw: {
        "identity": {"status": "confirmed", "pages": [HOME], "reason": "same name"},
        "start_date": {"state": "found", "value": "2027-04", "applies_to": "this_edition",
                       "confidence": "high",
                       "evidence": [{"source_url": HOME,
                                     "quote": "2027 Example Energy Summit returns in April 2027."}]}}
    completed, report = cu.complete_record("event", EVENT, cu.RecordReader(client, Web({HOME: page})))
    row = next(r for r in report["fields"] if r["field"] == "start_date")
    assert row["action"] == cu.PARTIAL_DATE and row["proposed"] == "2027-04"
    assert completed.get("start_date") is None and row["label"] == "Partial date (not stored)"


# ------------------------------------------------------------ never a poorer or moved value

def test_a_shorter_text_does_not_replace_a_fuller_one():
    full = ("The summit gathers researchers, investors and agencies for three days of talks on "
            "grid storage, hydrogen and water reuse, with a student poster session.")
    change = cu.decide("event", "description", full, {"value": "An energy summit.",
                                                      "source_url": HOME, "quote": "q"},
                       current_from=cu.FROM_FILE)
    assert change.action == cu.CONFLICT and change.value == full and not change.writes
    assert "shorter" in change.note


@pytest.mark.parametrize("key, old, new", [("venue", "Gaylord Palms", "Orange County Convention Center"),
                                           ("country", "United States", "Canada")])
def test_a_different_place_for_the_edition_goes_to_review(key, old, new):
    change = cu.decide("event", key, old, {"value": new, "source_url": HOME, "quote": "q"},
                       current_from=cu.FROM_FILE)
    assert change.action == cu.CONFLICT and change.value == old and change.proposed == new


def test_a_partial_date_agreeing_with_the_record_confirms_it():
    change = cu.decide("event", "start_date", "2027-04-26",
                       {"value": "2027-04", "source_url": HOME, "quote": "q"},
                       current_from=cu.FROM_FILE)
    assert change.action == cu.CONFIRMED and change.value == "2027-04-26"


def test_the_prompts_carry_the_new_rules():
    shared = cu.SYSTEMS["event"] + cu.SYSTEMS["person"]
    assert "its own quote" in shared or "own quote" in shared
    assert "planned" in cu.PERSON_SYSTEM and "two years" in cu.PERSON_SYSTEM


# ------------------------------------------------------------ organizations: the record itself

def _org_result(identity=None, category=None, website=None, texts=None):
    check = {}
    if identity is not None:
        check["record_identity"] = identity
    if category is not None:
        check["record_category"] = category
    return SimpleNamespace(record_check=check, website_check=website or {"status": "ok"},
                           texts=texts if texts is not None else {
                               "https://x.org": "Example Water Lab studies water reuse at "
                                                "Example University."})


# V3 (8 Dec 2026): a confirmed identity carries the quote that shows it.
CONFIRMED = {"status": "confirmed", "entity_kind": "organization", "operating_status": "active",
             "reason": "its own site", "page": "https://lab.example.org/",
             "quote": "Example Water Lab studies water reuse at Example University."}


@pytest.mark.parametrize("identity, writable, why", [
    (CONFIRMED, True, None),
    ({**CONFIRMED, "status": "uncertain", "reason": "two labs share the name"}, False, "uncertain"),
    ({**CONFIRMED, "status": "different"}, False, "different"),
    ({**CONFIRMED, "entity_kind": "program"}, False, "program"),
    ({**CONFIRMED, "entity_kind": "unit"}, True, None),
    ({**CONFIRMED, "operating_status": "closed"}, False, "closed"),
])
def test_nothing_is_written_for_a_record_not_confirmed_as_an_organization(identity, writable, why):
    from agents.collection.update_reader import check_record

    out = check_record(_org_result(identity), name="Example Water Lab", website="https://x.org",
                       recorded={"category": "research_center", "category_type": "", "website": ""})
    assert out["identity"]["writable"] is writable
    if why:
        assert why in out["identity"]["held_because"]


def test_a_confirmed_identity_no_page_names_is_uncertain():
    from agents.collection.update_reader import check_record

    out = check_record(_org_result(CONFIRMED, website={"status": "does_not_name"},
                                   texts={"https://x.org": "Welcome to our campus"}),
                       name="Example Water Lab", website="https://x.org",
                       recorded={"category": "research_center"})
    assert out["identity"]["status"] == "uncertain" and not out["identity"]["writable"]
    # An answer without the check (an older cached one) blocks nothing.
    plain = check_record(_org_result(), name="X", website="", recorded={})
    assert plain["identity"] == {"status": "not_checked", "writable": True}


def test_a_category_that_does_not_fit_is_proposed_only_from_the_approved_catalog():
    from agents.collection.update_reader import _category_proposal, check_record

    recorded = {"category": "company", "category_type": "private_company"}
    answer = {"matches": False, "category": "University / Academic Institution",
              "category_type": "research_lab_center", "reason": "a lab of the university",
              "page": "https://x.org/about", "quote": "a research lab of Example University"}
    proposal = _category_proposal(answer, recorded)
    assert proposal["category"] == "university_academic"
    assert proposal["category_type"] == "research_lab_center" and proposal["type_label"]
    # Not an approved category: nothing is proposed.
    assert _category_proposal({**answer, "category": "think_tank"}, recorded) is None
    # A type of another category is dropped, the category kept.
    assert _category_proposal({**answer, "category_type": "public_company"},
                              recorded)["category_type"] is None
    # It says it does not fit, then names the recorded one: no proposal.
    assert _category_proposal({**answer, "category": "company", "category_type": ""}, recorded) is None
    assert _category_proposal({**answer, "matches": True}, recorded) is None
    out = check_record(_org_result(CONFIRMED, category=answer), name="Example Water Lab",
                       website="https://x.org", recorded=recorded)
    assert out["category"]["matches"] is False and out["category"]["proposal"]["category"] == \
        "university_academic"
    flagged = check_record(_org_result(CONFIRMED, category={"matches": True}), name="X",
                           website="", recorded={"category": "company",
                                                 "category_type": "research_lab_center"})
    assert flagged["category"]["issues"] and not flagged["category"]["matches"]


class _Client:
    def __init__(self, answers):
        self.answers, self.calls, self.model = list(answers), [], "test"
        self.cost_meter = SimpleNamespace(spent_usd=0.0, max_usd=5.0)

    def extract_with_tool(self, **kwargs):
        self.calls.append(kwargs)
        return self.answers.pop(0) if self.answers else {}


class _Registers:
    def __init__(self):
        self.asked = 0

    def lookup(self, registers, **kwargs):
        from agents.collection.registries import Lookup

        self.asked += 1
        return Lookup(docs=[], notes=[])


ORG_HOME = SimpleNamespace(url="https://lab.example.org/",
                           content="<title>Example Water Lab</title><p>Example Water Lab studies "
                                   "water reuse at Example University.</p>")


def _org_reader(answers):
    from agents.collection.update_reader import DefinitionsUpdateReader

    fetch = lambda url: ORG_HOME if url.rstrip("/") == ORG_HOME.url.rstrip("/") else (
        _ for _ in ()).throw(OSError(url))
    reader = DefinitionsUpdateReader(_Client(answers), fetch)
    reader.registries = _Registers()
    reader.evidence_searches = {}
    return reader


def test_an_organization_whose_identity_is_uncertain_gets_no_paid_follow_up():
    reader = _org_reader([{"ownership_and_size": {"stated": False},
                           "record_identity": {**CONFIRMED, "status": "uncertain",
                                               "reason": "two labs share the name"},
                           "record_category": {"matches": True}}])
    read = reader.read(name="Example Water Lab", website=ORG_HOME.url, actor_category="company",
                       fields=["ownership_and_size"], read_at=TODAY)
    assert len(reader.client.calls) == 1 and reader.registries.asked == 0
    assert read.record_check["identity"]["writable"] is False
    assert any(step["step"] == "held" for step in read.followups)
    # The check is asked in the same call, with the approved categories in its cached prompt.
    call = reader.client.calls[0]
    assert {"record_identity", "record_category"} <= set(call["input_schema"]["required"])
    assert "university_academic" in call["system"]
    assert json.loads(call["user"])["recorded_category"] == "company"


def test_a_category_that_does_not_fit_reads_that_categorys_boxes_within_the_same_budget():
    reader = _org_reader([{"ownership_and_size": {"stated": False},
                           "record_identity": CONFIRMED,
                           "record_category": {"matches": False, "category": "university_academic",
                                               "category_type": "research_lab_center",
                                               "reason": "a lab of Example University",
                                               "page": ORG_HOME.url,
                                               "quote": "Example Water Lab studies water reuse at "
                                                        "Example University."}}])
    read = reader.read(name="Example Water Lab", website=ORG_HOME.url, actor_category="company",
                       fields=["ownership_and_size"], read_at=TODAY)
    check = read.record_check
    assert check["identity"]["writable"] is True
    assert check["category"]["proposal"]["category"] == "university_academic"
    assert check["website"]["status"] == "ok"
    assert set(check["category_boxes"]["boxes"]) <= {"topic_unit_and_work", "institution_control",
                                                     "land_grant_designation", "rankings",
                                                     "relevant_centers_programs"}


# ------------------------------------------------------------ organizations: what is written

def _finding(field, outcome, value=None, previous=None):
    return {"field": field, "outcome": outcome, "proposed": {"value": value},
            "previous": previous}


def test_findings_of_a_held_record_are_held_and_never_written():
    from agents.collection.actor_updates import WRITTEN, settle_findings

    findings = [_finding("location", "new", "Tempe, AZ"), _finding("funding_signal", "unchanged")]
    read = SimpleNamespace(record_check={"identity": {"writable": False,
                                                      "held_because": "identity uncertain"}},
                           followups=[])
    settle_findings(findings, read)
    assert findings[0]["outcome"] == "held" and findings[0]["reason"] == "identity uncertain"
    assert findings[1]["outcome"] == "unchanged"
    assert "held" not in WRITTEN and "budget_reached" not in WRITTEN


def test_a_box_the_budget_stopped_is_budget_reached_and_a_repeat_is_written_once():
    from agents.collection.actor_updates import settle_findings

    text = "Partnership with UM6P on desalination pilots in Morocco since 2024."
    findings = [_finding("international_connection", "new", text),
                _finding("um6p_ocp_connection", "new", text),
                _finding("funding_signal", "not_found"),
                _finding("location", "new", "Rabat, Morocco and Tempe, Arizona, United States")]
    read = SimpleNamespace(record_check={"identity": {"writable": True}},
                           followups=[{"step": "registers", "boxes": ["funding_signal"],
                                       "stopped": "budget"}])
    settle_findings(findings, read)
    assert findings[0]["outcome"] == "new"
    assert findings[1]["outcome"] == "not_found"
    assert "international_connection" in findings[1]["reason"]
    assert findings[2]["outcome"] == "budget_reached"
    assert findings[3]["outcome"] == "new"                    # a place may repeat


def test_the_import_report_says_why_an_organization_was_held(monkeypatch):
    from agents.collection import actor_updates
    from agents.datafeed import stage_import

    checks = iter([
        {"ok": True, "check_id": "c1", "cost_usd": 0.12,
         "record_check": {"identity": {"status": "uncertain", "writable": False,
                                       "held_because": "identity uncertain: two labs"},
                          "website": {"status": "does_not_name"}}},
        {"ok": True, "check_id": "c2", "cost_usd": 0.2,
         "record_check": {"identity": {"status": "confirmed", "writable": True},
                          "website": {"status": "ok"}},
         "category_proposal": {"category": "university_academic",
                               "category_type": "research_lab_center", "reason": "a lab"}},
    ])
    monkeypatch.setattr(actor_updates, "check_update", lambda *a, **k: next(checks))
    monkeypatch.setattr(actor_updates, "apply_check",
                        lambda *a, **k: {"ok": True, "counts": {"held": 2}})
    session = SimpleNamespace(commit=lambda: None, rollback=lambda: None)
    rows = stage_import._update_organizations(
        session, [{"entity_id": "a1", "outcome": "stored", "row_number": 2},
                  {"entity_id": "a2", "outcome": "matched_existing", "row_number": 3}],
        max_usd=2.0, config={})
    held, updated = rows
    assert held["status"] == "held" and held["reason"] == "identity uncertain: two labs"
    assert held["identity"] == "uncertain" and held["website"] == "does_not_name"
    assert updated["status"] == "updated" and updated["category_proposal"]["category"] == \
        "university_academic"


def test_a_corrected_categorys_boxes_ride_in_the_one_own_site_follow_up():
    """14 Dec 2026: no second paid read for a corrected category's boxes."""
    from agents.collection.light_pull_reader import LightPullReader
    from agents.collection.update_reader import DefinitionsUpdateReader

    class Probe(DefinitionsUpdateReader):
        def __init__(self):
            self._hold, self._category_boxes = False, ["rankings", "institution_control"]
            self._proposal = {"category": "university_academic", "category_type": "university"}
            self.criteria = {"rankings": "r", "institution_control": "c", "location": "l"}

    probe = Probe()
    assert probe._extra_followup_boxes() == ["rankings", "institution_control"]
    assert probe._box_category("rankings", "company", "") == ("university_academic", "university")
    assert probe._box_category("location", "company", "") == ("company", "")
    probe._hold = True
    assert probe._extra_followup_boxes() == []
    assert LightPullReader._extra_followup_boxes(probe) == []
