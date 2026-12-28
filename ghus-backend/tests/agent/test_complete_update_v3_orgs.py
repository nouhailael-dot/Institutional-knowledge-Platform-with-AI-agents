"""Complete and Update V3 - Final Priority Corrections (GHUS, 8 Dec 2026): organizations.

Fixed pages and fixed answers stand in for the web and the model. The writer's part (a
disputed value raised in Review, never made current) runs on a local *_test database
when V2_TEST_DATABASE_URL names one, inside a transaction that is rolled back.
"""

from __future__ import annotations

import inspect
import os
from datetime import UTC, datetime
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from agents.collection import actor_updates
from agents.collection import light_pull_reader as lpr
from agents.collection import update_reader as ur
from tests.agent.test_complete_update_quality import (
    CONFIRMED,
    ORG_HOME,
    TODAY,
    _Client,
    _org_reader,
    _org_result,
    _Registers,
)

NAME, SITE = "Example Water Lab", "https://lab.example.org/"
RECORDED = {"category": "research_center", "category_type": "", "website": SITE}


def _check(identity=CONFIRMED, category=None, texts=None):
    return ur.check_record(_org_result(identity, category=category, texts=texts), name=NAME,
                           website=SITE, recorded=RECORDED)


# ------------------------------------------------------------ identity needs its evidence

@pytest.mark.parametrize("change, why", [
    ({"quote": ""}, "no quote shows it"),
    ({"quote": "Example Water Lab was founded in 1990 in Tempe, Arizona."}, "not on any page"),
    ({"quote": "studies water reuse at Example University"}, "does not name"),
])
def test_a_confirmed_identity_without_its_evidence_writes_nothing(change, why):
    out = _check({**CONFIRMED, **change})
    assert out["identity"]["status"] == "uncertain" and not out["identity"]["writable"]
    assert why in out["identity"]["held_because"]


def test_a_confirmed_identity_with_its_quote_is_written_and_reported():
    out = _check()
    assert out["identity"]["writable"] and out["identity"]["status"] == "confirmed"
    assert out["identity"]["evidence"] == {"page": CONFIRMED["page"], "quote": CONFIRMED["quote"]}
    assert "page and quote" in ur.ORG_RECORD_CHECK


def test_the_first_read_holds_a_record_confirmed_without_a_quote():
    reader = _org_reader([{"ownership_and_size": {"stated": False},
                           "record_identity": {**CONFIRMED, "quote": ""}}])
    read = reader.read(name=NAME, website=ORG_HOME.url, actor_category="company",
                       fields=["ownership_and_size"], read_at=TODAY)
    held = [s for s in read.followups if s.get("step") == "held"]
    assert held and "no quote" in held[0]["why"]
    assert read.record_check["identity"]["writable"] is False


# ------------------------------------------------------------ category: fits, not, uncertain

def test_an_uncertain_category_is_reported_never_forced():
    out = _check(category={"status": "uncertain",
                           "reason": "the pages do not show whether it is part of the university"})
    assert out["category"]["status"] == "uncertain" and "proposal" not in out["category"]
    assert not out["category"]["matches"] and "university" in out["category"]["reason"]
    assert "uncertain when they do not show its main job" in ur.ORG_RECORD_CHECK
    schema = ur.DefinitionsUpdateReader._record_check_schema(
        SimpleNamespace(check_record=True))["record_category"]
    assert schema["properties"]["status"]["enum"] == ["fits", "does_not_fit", "uncertain"]


def test_does_not_fit_without_an_approved_category_is_uncertain():
    out = _check(category={"status": "does_not_fit", "category": "think_tank"})
    assert out["category"]["status"] == "uncertain" and "proposal" not in out["category"]


def test_an_older_answer_is_still_read():
    assert ur.category_status({"matches": True}) == "fits"
    assert ur.category_status({"matches": False}) == "does_not_fit"
    assert ur.category_status(None) == "uncertain"
    out = _check(category={"matches": False, "category": "university_academic",
                           "category_type": "research_lab_center", "reason": "a lab"})
    assert out["category"]["status"] == "does_not_fit"
    assert out["category"]["proposal"]["category"] == "university_academic"


# ------------------------------------------------------------ the taxonomy's order

def test_the_taxonomy_is_applied_in_one_order():
    text = ur.ORG_RECORD_CHECK
    order = [text.index(k) for k in ("1. National Laboratory", "2. Hospital / Clinical System",
                                     "3. University / Academic", "4. Otherwise")]
    assert order == sorted(order)
    assert "whoever operates it, a university or a company included" in text
    assert "never Research Center, Applied Facility or E&I Platform" in text


def test_a_university_unit_is_never_proposed_as_the_university_itself():
    answer = {"status": "does_not_fit", "category": "university_academic",
              "category_type": "university_system", "reason": "a lab of the university"}
    unit = ur._category_proposal(answer, RECORDED, kind="unit")
    assert unit["category"] == "university_academic" and unit["category_type"] is None
    whole = ur._category_proposal(answer, RECORDED, kind="organization")
    assert whole["category_type"] == "university_system"


# ------------------------------------------------------------ kind is not eligibility

@pytest.mark.parametrize("kind, pairs, eligible", [
    ("organization", [("company", "")], True),
    ("unit", [("university_academic", "research_lab_center")], True),
    ("facility", [("applied_facility", "")], True),
    ("program", [("innovation_platform", "accelerator")], True),
    ("program", [("university_academic", "extension_outreach_program")], True),
    ("program", [("research_center", "")], False),
    ("event", [("company", "")], False),
    ("group", [("company", "")], False),
])
def test_compass_eligibility_is_decided_by_code_from_kind_and_type(kind, pairs, eligible):
    assert ur.compass_eligibility(kind, pairs)[0] is eligible


def test_kind_and_eligibility_are_reported_apart():
    out = ur.check_record(_org_result({**CONFIRMED, "entity_kind": "program"}), name=NAME,
                          website=SITE, recorded={"category": "innovation_platform",
                                                  "category_type": "accelerator"})
    assert out["identity"]["entity_kind"] == "program"
    assert out["identity"]["compass_eligibility"] == "eligible" and out["identity"]["writable"]
    held = _check({**CONFIRMED, "entity_kind": "program"})
    assert held["identity"]["compass_eligibility"] == "not_eligible"
    assert "does not keep" in held["identity"]["held_because"]
    assert "decided by GHUS from its kind and category, not by you" in ur.ORG_RECORD_CHECK


# ------------------------------------------------------------ pages that disagree

def test_a_disagreement_is_asked_by_every_organisation_reader():
    asked = ur.DefinitionsUpdateReader._schema(
        SimpleNamespace(criteria=lpr.FIELD_CRITERIA, report_disagreement=True,
                        consortium_roles=True), ["location", "funding_signal"], [])
    assert "disagreement" in asked["properties"]["location"]["properties"]
    assert "disagreement" not in asked["properties"]["funding_signal"]["properties"]
    plain = lpr._answer_schema(["location"], [])
    assert "disagreement" not in plain["properties"]["location"]["properties"]
    # 14 Dec 2026 (agent optimization 7): every organisation reader reports it.
    assert lpr.LightPullReader.report_disagreement is True
    assert lpr._SYSTEM is ur.ORG_SYSTEM
    assert "never choose by date alone" in ur.ORG_SYSTEM.casefold()
    assert "give the most recent dated value" not in ur.ORG_SYSTEM
    assert "then the most recently dated" not in ur.ORG_REGISTERS


def test_a_disagreement_is_kept_only_with_its_quote_on_a_page_read():
    texts = {SITE: "Founded in 1998, the lab employs 40 researchers.",
             "https://news.example/lab": "The lab, which employs 55 people, opened a site."}
    kept = lpr.disagreement([
        {"value": "55 employees", "page": "https://news.example/lab",
         "quote": "The lab, which employs 55 people, opened a site."},
        {"value": "70 employees", "page": SITE, "quote": "The lab employs 70 people."},
        {"value": "40 researchers", "page": SITE,
         "quote": "Founded in 1998, the lab employs 40 researchers."}], "40 researchers", texts)
    assert [k["value"] for k in kept] == ["55 employees"]


def _box(value, **evidence):
    return {"collection_state": "found", "value": value, "source_url": SITE,
            "date_read": TODAY.isoformat(), "confidence": "high", **evidence}


DISPUTED = [{"value": "Mesa, AZ", "source_url": "https://news.example/lab",
             "quote": "the Mesa-based lab"}]


def test_a_disputed_value_goes_to_review_whatever_the_policy():
    empty = actor_updates.classify("location", None, _box({"city": "Tempe", "state": "AZ"},
                                                          disagreement=DISPUTED),
                                   None, read_at=TODAY, topic_name="Water",
                                   replace_policy="overwrite")
    assert empty["outcome"] == "disputed" and empty["group"] == "conflicts"
    assert empty["disagreement"] == DISPUTED and "disputed" in actor_updates.WRITTEN
    before = {"collection_state": "found", "fact_value": {"city": "Phoenix", "state": "AZ"},
              "confidence": "low", "retrieved_at": datetime(2026, 1, 1, tzinfo=UTC)}
    recorded = actor_updates.classify("location", before, _box(
        {"city": "Tempe", "state": "AZ"}, disagreement=DISPUTED), None, read_at=TODAY,
        topic_name="Water", replace_policy="overwrite")
    assert recorded["outcome"] == "proposed"


# ------------------------------------------------------------ preserve, never overwrite

def test_the_import_preserves_what_is_recorded():
    before = {"collection_state": "found", "fact_value": "Family-owned, 40 employees.",
              "confidence": "low", "retrieved_at": datetime(2026, 1, 1, tzinfo=UTC)}
    found = _box("Owned by Acme Holdings since 2025, 60 employees.")
    preserved = actor_updates.classify("ownership_and_size", before, found, None, read_at=TODAY,
                                       topic_name="Water", replace_policy="preserve")
    assert preserved["outcome"] == "proposed"
    assert actor_updates.classify("ownership_and_size", None, found, None, read_at=TODAY,
                                  topic_name="Water", replace_policy="preserve")["outcome"] == "new"
    grants = {"collection_state": "found", "confidence": "high",
              "retrieved_at": datetime(2026, 1, 1, tzinfo=UTC),
              "fact_value": {"entries": [{"amount": "$1M", "funder": "NSF", "date": "2025"}]}}
    more = _box([{"amount": "$1M", "funder": "NSF", "date": "2025"},
                 {"amount": "$2M", "funder": "DOE", "date": "2026"}])
    added = actor_updates.classify("funding_signal", grants, more, None, read_at=TODAY,
                                   topic_name="Water", replace_policy="preserve")
    assert added["outcome"] == "additional"
    assert actor_updates._asks({"replace_policy": "preserve"}, added) is False
    assert actor_updates._asks({"replace_policy": "preserve"}, preserved) is True
    assert actor_updates._asks({"replace_policy": "overwrite"}, preserved) is False
    assert actor_updates._asks({}, added) is True
    from agents.datafeed import stage_import

    assert 'replace_policy="preserve"' in inspect.getsource(stage_import._update_organizations)


# ------------------------------------------------------------ funded consortia

CONSORTIUM_PAGE = SimpleNamespace(
    url=SITE, content="<title>Example Water Lab</title><p>Example Water Lab is a member of the "
                      "Desert Water Consortium, awarded $15 million by the NSF Engines program "
                      "in 2025.</p><p>Example Water Lab studies water reuse at Example "
                      "University.</p>")


def _consortium_reader(answer):
    reader = ur.DefinitionsUpdateReader(
        _Client([answer]), lambda url: CONSORTIUM_PAGE if url.rstrip("/") == SITE.rstrip("/")
        else (_ for _ in ()).throw(OSError(url)))
    reader.registries = _Registers()
    reader.evidence_searches = {}
    return reader


def test_a_consortium_members_participation_is_kept_but_never_the_award():
    quote = ("Example Water Lab is a member of the Desert Water Consortium, awarded $15 million "
             "by the NSF Engines program in 2025.")
    reader = _consortium_reader({
        "funding_signal": {"stated": True, "page": SITE, "quotes": [quote],
                           "value": [{"amount": "$15 million", "funder": "NSF",
                                      "program": "NSF Engines", "date": "2025",
                                      "role": "consortium_member"}]},
        "record_identity": CONFIRMED})
    read = reader.read(name=NAME, website=SITE, actor_category="research_center",
                       fields=["funding_signal"], read_at=TODAY)
    entry = read.evidence["funding_signal"]["value"]["entries"][0]
    assert entry["amount"] == "$15 million (the consortium's total award, not its own share)"
    assert entry["funding_type"].startswith("consortium participation")
    assert "consortium_member" in str(lpr._value_shape("funding_signal", consortium=True))
    assert "consortium_member" not in str(lpr._value_shape("funding_signal"))


def test_a_consortium_role_needs_a_quote_that_makes_it_a_member():
    assert lpr.consortium_unconfirmed(["The NSF awarded $15 million to the Desert Water "
                                       "Consortium."], name=NAME, own_site=True)
    assert lpr.consortium_unconfirmed(["Members of the Desert Water Consortium include "
                                       "Arizona State University."], name=NAME, own_site=False)
    assert lpr.consortium_unconfirmed(["Example Water Lab is a partner in the Desert Water "
                                       "Consortium."], name=NAME, own_site=False) is None


# ------------------------------------------------------------ the writer (database)

DB = os.environ.get("V2_TEST_DATABASE_URL", "")


@pytest.fixture
def session():
    if not DB:
        pytest.skip("V2_TEST_DATABASE_URL is required")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    parts = urlsplit(DB.replace("postgresql+psycopg://", "postgresql://"))
    assert parts.hostname in {"127.0.0.1", "localhost"} and parts.path.rstrip("/").endswith("_test")
    engine = create_engine(DB)
    connection = engine.connect()
    outer = connection.begin()
    s = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield s
    finally:
        s.close()
        outer.rollback()
        connection.close()
        engine.dispose()


def _empty_box(session):
    from sqlalchemy import text

    from agents.common.topics import topic_rows

    row = session.execute(text(
        "SELECT a.actor_id::text AS actor_id, t.topic_id::text AS topic_id "
        f"FROM actor a CROSS JOIN LATERAL (SELECT topic_id FROM {topic_rows(session)} "
        " ORDER BY code LIMIT 1) t "
        "WHERE a.merged_into_actor_id IS NULL AND NOT EXISTS (SELECT 1 FROM "
        " actor_fact_current_pointer p WHERE p.actor_id = a.actor_id "
        " AND p.topic_id = t.topic_id AND p.fact_key = 'ownership_and_size') LIMIT 1"
    )).mappings().first()
    if row is None:
        pytest.skip("no organization with an empty box in this copy")
    return dict(row)


def _write(session, box, value, disagreement):
    from agents.common.facts import ActorFactWrite
    from agents.enrichment.decisions import append_actor_fact

    return append_actor_fact(session, ActorFactWrite(
        actor_id=box["actor_id"], topic_id=box["topic_id"], fact_type="light_pull",
        field_key="ownership_and_size", value=value, layer=1, collection_state="found",
        confidence="high", source_url=SITE, date_read=datetime.now(UTC),
        source_origin="newly_found", created_by="agent.test"), live=True,
        disagreement=disagreement)


def _pointer(session, box):
    from sqlalchemy import text

    return session.execute(text(
        "SELECT actor_fact_id::text FROM actor_fact_current_pointer WHERE actor_id = "
        "CAST(:a AS uuid) AND topic_id = CAST(:t AS uuid) AND fact_key = 'ownership_and_size'"),
        {"a": box["actor_id"], "t": box["topic_id"]}).scalar()


OTHER = [{"value": "55 employees", "source_url": "https://news.example/lab",
          "quote": "The lab, which employs 55 people, opened a site."}]


def test_a_disputed_value_waits_in_review_even_in_an_empty_box(session):
    from sqlalchemy import text

    from agents.enrichment.decisions import record_fact_review_decision

    box = _empty_box(session)
    fact_id = _write(session, box, "40 employees.", OTHER)
    assert _pointer(session, box) is None                  # nothing became current
    item = session.execute(text(
        "SELECT review_item_id::text AS id, review_kind, payload FROM review_item "
        "WHERE payload->>'new_fact_id' = :f"), {"f": fact_id}).mappings().one()
    assert item["review_kind"] == "pending_update"
    assert item["payload"]["current_fact_id"] is None
    assert item["payload"]["disagreement"] == OTHER
    decided = record_fact_review_decision(session, review_item_id=item["id"],
                                          decided_by="test-reviewer", accept=True, live=True)
    assert decided["action"] == "decided" and _pointer(session, box) == fact_id


def test_a_rejected_disputed_value_leaves_the_box_empty(session):
    from sqlalchemy import text

    from agents.enrichment.decisions import record_fact_review_decision

    box = _empty_box(session)
    fact_id = _write(session, box, "40 employees.", OTHER)
    item = session.execute(text(
        "SELECT review_item_id::text FROM review_item WHERE payload->>'new_fact_id' = :f"),
        {"f": fact_id}).scalar_one()
    record_fact_review_decision(session, review_item_id=item, decided_by="test-reviewer",
                                accept=False, live=True)
    assert _pointer(session, box) is None
    # Without a disagreement the empty box takes the value at once, as before.
    assert _pointer(session, box) is None and _write(session, box, "40 employees.", None) == \
        _pointer(session, box)


def test_a_compound_name_is_named_by_any_of_its_parts_in_full():
    kyl = "Arizona State University - Kyl Center for Water Policy"
    assert ur.quote_names_itself(kyl, "", "The Kyl Center for Water Policy studies water law.")
    assert not ur.quote_names_itself(kyl, "", "The Center studies water policy in Arizona.")
    assert ur.quote_names_itself("California Water Efficiency Partnership (CalWEP)", "",
                                 "CalWEP runs water-efficiency programs statewide.")
    assert ur.quote_names_itself(NAME, SITE, "Visit lab.example.org for our reports.")

