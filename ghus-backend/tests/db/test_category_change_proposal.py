"""A category that does not fit goes to Review, never onto the record (GHUS, 8 Dec 2026).

Live against a local *_test database, every change rolled back.
"""

from __future__ import annotations

import json
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from agents.collection.actor_updates import _write_proposals
from agents.enrichment.decisions import propose_category_change, record_category_review_decision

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


def _company(connection) -> str:
    actor = connection.execute(text(
        "SELECT actor_id::text FROM actor WHERE actor_category='company' ORDER BY actor_id LIMIT 1"
    )).scalar()
    if actor is None:
        pytest.skip("no company in this database")
    return actor


PROPOSAL = {"category": "startup", "category_label": "Startup / Emerging Technology Company",
            "category_type": "university_spinout", "reason": "a spinout of the university",
            "quote": "founded in 2024 as a spinout of Example University",
            "source_url": "https://x.example/about",
            "fields": {"funding_stage": {"value": "Seed (2025)", "source_url": "https://x.example"}}}


def test_a_proposed_category_is_a_review_item_and_the_record_is_untouched(connection):
    actor = _company(connection)
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    before = connection.execute(text("SELECT count(*) FROM review_item")).scalar()
    out = _write_proposals(session, {"actor_id": actor, "topic_id": None,
                                     "category_proposal": PROPOSAL}, None)
    assert out[0]["kind"] == "category_change" and out[0]["action"] == "proposed", out
    item = connection.execute(text(
        "SELECT review_kind, status, payload FROM review_item WHERE review_item_id=CAST(:i AS uuid)"
    ), {"i": out[0]["review_item_id"]}).mappings().one()
    payload = item["payload"] if isinstance(item["payload"], dict) else json.loads(item["payload"])
    assert (item["review_kind"], item["status"]) == ("category_doubt", "pending")
    assert payload["proposal"] == "category_change" and payload["actor_category"] == "startup"
    assert payload["current_category"] == "company"
    assert payload["proposed_category_type"] == "university_spinout"
    assert payload["fields"]["funding_stage"]["value"] == "Seed (2025)"
    category = connection.execute(text(
        "SELECT actor_category FROM actor WHERE actor_id=CAST(:a AS uuid)"), {"a": actor}).scalar()
    assert category == "company"
    # Raised once: the same proposal again is already pending.
    again = _write_proposals(session, {"actor_id": actor, "topic_id": None,
                                       "category_proposal": PROPOSAL}, None)
    assert again[0]["action"] == "already_proposed"
    assert connection.execute(text("SELECT count(*) FROM review_item")).scalar() == before + 1
    # A person's choice in Review is what changes the category.
    decided = record_category_review_decision(session, review_item_id=out[0]["review_item_id"],
                                              actor_category="startup", decided_by="GHUS test",
                                              live=True)
    assert decided["previous_category"] == "company"
    category = connection.execute(text(
        "SELECT actor_category FROM actor WHERE actor_id=CAST(:a AS uuid)"), {"a": actor}).scalar()
    assert category == "startup"
    session.close()


def test_only_an_approved_category_and_one_of_its_types_can_be_proposed(connection):
    actor = _company(connection)
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    ask = dict(actor_id=actor, reason="r", quote="q", source_url=None)
    with pytest.raises(ValueError):
        propose_category_change(session, proposed_category="think_tank",
                                proposed_category_type=None, **ask)
    with pytest.raises(ValueError):
        propose_category_change(session, proposed_category="startup",
                                proposed_category_type="public_company", **ask)
    assert propose_category_change(session, proposed_category="company",
                                   proposed_category_type=None, **ask)["action"] == \
        "already_in_category"
    assert propose_category_change(session, proposed_category="startup",
                                   proposed_category_type=None, **ask)["action"] == "would_propose"
    session.close()
