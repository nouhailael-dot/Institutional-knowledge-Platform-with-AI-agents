"""A value the pages disputed shows with the other values they give (Complete and Update
V3, GHUS 8 Dec 2026): nothing was written, and the reviewer chooses."""

from __future__ import annotations

from src.review.postgres_source import PostgresReviewSource, _disagreement_note

OTHER = [{"value": "55 employees", "source_url": "https://news.example/lab",
          "quote": "The lab, which employs 55 people, opened a site."}]


def _item(pipeline, fact_change):
    return {
        "source_run_id": "actor-update:run-1", "created_at": 1.0,
        "agent_metadata": {"review_item_id": "ri-1", "review_kind": "pending_update",
                           "topic_id": None, "pipeline": pipeline, "fact_change": fact_change},
    }


def test_the_note_lists_each_other_value_with_its_page_and_quote():
    note = _disagreement_note({"disagreement": OTHER})
    assert "55 employees" in note and "https://news.example/lab" in note
    assert "employs 55 people" in note
    assert _disagreement_note({"state": "pending_update"}) is None
    assert _disagreement_note(None) is None


def test_a_disputed_change_says_the_pages_disagree():
    source = PostgresReviewSource.__new__(PostgresReviewSource)
    change = source._change_of(_item(
        {"field_key": "ownership_and_size", "state": "pending_update", "disagreement": OTHER,
         "current_fact_id": None},
        {"field_key": "ownership_and_size", "current": None,
         "proposed": {"value": "40 employees.", "confidence": "high"}}), {})
    assert change["kind"] == "fact" and change["current"] is None
    assert change["reason"].startswith("The pages disagree on this value")
    assert "55 employees" in change["reason"]
