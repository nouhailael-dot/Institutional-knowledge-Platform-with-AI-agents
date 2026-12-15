"""Complete and Update conflicts for events and people go to Review (GHUS, 7 Dec 2026).

Live against a local *_test database, every change rolled back.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from agents.enrichment.decisions import raise_record_field_reviews
from agents.review.admission import apply_review_item_decision

URL = os.environ.get("V2_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not URL or "@127.0.0.1:" not in URL or not URL.rstrip("/").endswith("_test"),
    reason="V2_TEST_DATABASE_URL (a local *_test database) is required")


@pytest.fixture
def connection():
    engine = create_engine(URL)
    with engine.connect() as conn:
        outer = conn.begin()
        try:
            yield conn
        finally:
            outer.rollback()
    engine.dispose()


def _session(connection):
    return Session(bind=connection, join_transaction_mode="create_savepoint")


def _decide(connection, item_id, accept):
    session = _session(connection)
    try:
        return apply_review_item_decision(session, {
            "decision_kind": "resolve_fact", "review_item_id": item_id, "accept": accept,
            "reviewer": "GHUS test", "idempotency_key": f"t-{item_id}"})
    finally:
        session.close()


def _raise(connection, entity_type, entity_id, changes):
    session = _session(connection)
    try:
        with session.begin():
            return raise_record_field_reviews(session, entity_type=entity_type,
                                              entity_id=entity_id, changes=changes,
                                              run_id="00000000-0000-0000-0000-000000000001",
                                              live=True)
    finally:
        session.close()


def test_disagreeing_dates_become_one_item_per_value_and_one_choice_closes_the_other(connection):
    event_id = connection.execute(text("SELECT event_id::text FROM event LIMIT 1")).scalar()
    if event_id is None:
        pytest.skip("no event in this database")
    change = {"field": "end_date", "action": "conflict", "previous": None, "proposed": [
        {"value": "2026-09-30", "source_url": "https://example.org/a", "quote": "14 - 30 September"},
        {"value": "2026-09-25", "source_url": "https://example.org/b", "quote": "8th to 25th"}],
        "note": "the pages disagree"}
    raised = _raise(connection, "event", event_id, [change,
                    {"field": "city", "action": "new", "value": "Denver"}])
    assert [r["action"] for r in raised] == ["raised", "raised"]
    assert [r["action"] for r in _raise(connection, "event", event_id, [change])] == \
        ["already_pending", "already_pending"]
    first, second = (r["review_item_id"] for r in raised)
    done = _decide(connection, second, True)
    assert done["action"] == "decided" and done["closed_alternatives"] == 1
    end = connection.execute(text("SELECT end_date::text FROM event WHERE event_id=CAST(:e AS uuid)"),
                             {"e": event_id}).scalar()
    assert end == "2026-09-25"
    fact = connection.execute(text(
        "SELECT fact_value #>> '{}', generated_by FROM event_fact_current "
        "WHERE event_id=CAST(:e AS uuid) AND fact_key='end_date'"), {"e": event_id}).one()
    assert fact[0] == "2026-09-25" and fact[1] == "ghus:GHUS test"
    statuses = dict(connection.execute(text(
        "SELECT review_item_id::text, status FROM review_item WHERE review_item_id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": [first, second]}).all())
    assert statuses == {first: "rejected", second: "approved"}
    assert _decide(connection, first, True)["action"] == "already_resolved"


def test_keeping_the_current_value_writes_nothing(connection):
    person_id, title = connection.execute(text(
        "SELECT person_id::text, title FROM person LIMIT 1")).one_or_none() or (None, None)
    if person_id is None:
        pytest.skip("no person in this database")
    raised = _raise(connection, "person", person_id, [{
        "field": "role", "action": "protected", "previous": title, "previous_from": "ghus",
        "proposed": "Director of Research", "source_url": "https://example.org/team",
        "quote": "Director of Research"}])
    item = raised[0]["review_item_id"]
    kind = connection.execute(text("SELECT review_kind FROM review_item WHERE review_item_id=CAST(:i AS uuid)"),
                              {"i": item}).scalar()
    assert kind == "pending_update"
    assert _decide(connection, item, False)["decision"] == "keep_current_value"
    assert connection.execute(text("SELECT title FROM person WHERE person_id=CAST(:p AS uuid)"),
                              {"p": person_id}).scalar() == title


def test_using_a_role_sets_the_person_title(connection):
    person_id = connection.execute(text("SELECT person_id::text FROM person LIMIT 1")).scalar()
    if person_id is None:
        pytest.skip("no person in this database")
    raised = _raise(connection, "person", person_id, [{
        "field": "role", "action": "conflict", "proposed": "Founding Director",
        "source_url": "https://example.org/bio", "quote": "the founding director"}])
    _decide(connection, raised[0]["review_item_id"], True)
    assert connection.execute(text("SELECT title FROM person WHERE person_id=CAST(:p AS uuid)"),
                              {"p": person_id}).scalar() == "Founding Director"
