"""Offline tests for the transactional human-review admission entry point."""

from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import Mock

import pytest

from agents.discovery.promote import PromotionResult
from agents.review import admission


class ScalarResult:
    def __init__(self, value=None):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def scalar(self):          # "is migration 710 applied?" -> no: nothing is pending deletion
        return self.value


class Transaction:
    def __init__(self):
        self.committed = False
        self.rolled_back = False

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


class FakeSession:
    def __init__(self, prior=None):
        self.prior = prior
        self.transaction = Transaction()
        self.statements = []

    def begin(self):
        return self.transaction

    def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append((sql, params or {}))
        if "SELECT outcome FROM review_admission_decision" in sql:
            return ScalarResult(self.prior)
        return ScalarResult()


def decision(entity_type="actor", kind="new", **updates):
    value = {
        "entity_type": entity_type,
        "source_ref": {"table": "search_candidate", "id": "00000000-0000-0000-0000-000000000001"},
        "decision_kind": kind,
        "target_id": "00000000-0000-0000-0000-000000000002" if kind == "same_existing" else None,
        "edited_payload": {"name": "Example"},
        "reviewer": "Reviewer",
        "idempotency_key": f"{entity_type}-{kind}",
    }
    if entity_type == "person":
        value["edited_payload"].update(
            {"affiliation": "Example University", "role": "Professor"}
        )
    value.update(updates)
    return value


@pytest.mark.parametrize("entity_type", ["actor", "event", "person"])
@pytest.mark.parametrize("kind", ["same_existing", "new"])
def test_entity_admission_decisions_delegate_to_promote(monkeypatch, entity_type, kind):
    session = FakeSession()
    promoted = Mock(return_value=PromotionResult(
        action="created" if kind == "new" else "absorbed",
        entity_type=entity_type,
        zone="create" if kind == "new" else "absorb",
        entity_id="canonical-id",
        dry_run=False,
    ))
    monkeypatch.setattr(admission, "_load_source", lambda *_: {
        "source_id": "source", "run_id": "run", "entity_type": entity_type,
        "source_url": "https://example.org", "payload": decision(entity_type)["edited_payload"],
        "extracted_at": "2026-09-22T00:00:00+00:00",
    })
    monkeypatch.setattr(admission, "_promotion_route", lambda *_: object())
    monkeypatch.setattr(admission, "promote", promoted)
    monkeypatch.setattr(admission, "_insert_proposed_hub", lambda *_: None)
    statuses = []
    monkeypatch.setattr(admission, "_update_source_status", lambda *args: statuses.append(args[3]))

    outcome = admission.apply_review_decision(session, decision(entity_type, kind))

    assert outcome["canonical_entity_id"] == "canonical-id"
    assert statuses == ["approved"]
    assert promoted.call_args.kwargs["manage_transaction"] is False
    assert session.transaction.committed is True


@pytest.mark.parametrize("kind,status", [("reject", "rejected"), ("defer", "deferred")])
def test_reject_and_defer_drain_source_without_canonical_write(monkeypatch, kind, status):
    session = FakeSession()
    value = decision("event", kind)
    if kind == "reject":
        value["rejection_reason"] = "Insufficient evidence on the page"
    monkeypatch.setattr(admission, "_load_source", lambda *_: {
        "entity_type": "event", "payload": {"name": "Example"},
    })
    promoted = Mock()
    monkeypatch.setattr(admission, "promote", promoted)
    statuses = []
    monkeypatch.setattr(admission, "_update_source_status", lambda *args: statuses.append(args[3]))

    outcome = admission.apply_review_decision(session, value)

    assert outcome["status"] == status
    assert statuses == [status]
    promoted.assert_not_called()


def test_idempotency_returns_stored_outcome_without_second_write():
    session = FakeSession(prior={"status": "approved", "canonical_entity_id": "held"})
    outcome = admission.apply_review_decision(session, decision())
    assert outcome == {
        "status": "approved", "canonical_entity_id": "held", "idempotent_replay": True,
    }
    assert session.transaction.rolled_back is True
    assert len(session.statements) == 1


def test_model_length_violation_writes_nothing():
    session = FakeSession()
    with pytest.raises(admission.AdmissionValidationError, match="name exceeds 255"):
        admission.apply_review_decision(
            session, decision(edited_payload={"name": "x" * 256})
        )
    assert session.statements == []


def test_other_rejection_requires_free_text():
    with pytest.raises(admission.AdmissionValidationError, match="free text"):
        admission._normalise_decision(
            decision("actor", "reject", rejection_reason="Other")
        )


def test_proposed_hub_is_never_a_canonical_hub_writer():
    source = admission.Path(admission.__file__).read_text(encoding="utf-8")
    assert "INSERT INTO proposed_hub" in source
    assert "INSERT INTO hub (" not in source


def test_admission_matches_an_existing_actor_by_website_domain(monkeypatch):
    """A differently written name on the same domain is the same organisation.

    Admission used to route without the mapped actor list, so only the model
    score could find a match; discovery has always applied the exact rule.
    """
    class Resolver:
        HIGH, LOW = 0.9, 0.5

        def __init__(self, _session):
            pass

        def _candidates(self, _name):  # the model finds nothing
            import pandas as pd
            return pd.DataFrame()

    monkeypatch.setattr(admission, "load_actor_resolver_class", lambda: Resolver)
    monkeypatch.setattr(admission, "load_actor_candidates", lambda _s: [{
        "actor_id": "a0000000-0000-0000-0000-000000000001", "name": "Water Council Inc.",
        "website": "https://www.thewatercouncil.com", "record_status": "verified"}])
    staged = admission._staged(
        {"source_id": "s", "payload": {"name": "The Water Council",
                                      "website": "https://thewatercouncil.com/"}},
        "actor", {})
    decision = {"entity_type": "actor", "decision_kind": "new", "hub_ids": []}
    # The one duplicate rule (8 Dec 2026) reads the names first: "The Water Council"
    # and "Water Council Inc." are one name, on one website.
    with pytest.raises(admission.AdmissionConflict,
                       match="name_or_alternate_name: Water Council Inc."):
        admission._promotion_route(object(), decision, staged)


def test_the_reviewers_v2_classification_and_sector_are_accepted_and_checked():
    """The Review screen sends these on every decision; admission used to
    refuse them all with "unsupported edited fields", so no reviewed actor
    could be created at all."""
    admission.validate_edited_payload("actor", {
        "name": "The Water Council", "actor_category": "association_network",
        "category_type": "innovation_consortium", "primary_sector": "WATER",
        "sector_codes": ["WATER"], "region": "midwest", "state_code": "WI",
    })
    with pytest.raises(admission.AdmissionValidationError, match="12 GHUS categories"):
        admission.validate_edited_payload("actor", {"actor_category": "state_agency"})
    with pytest.raises(admission.AdmissionValidationError, match="not a type of"):
        admission.validate_edited_payload(
            "actor", {"actor_category": "government", "category_type": "trade_association"})
    with pytest.raises(admission.AdmissionValidationError, match="one-line note"):
        admission.validate_edited_payload(
            "actor", {"actor_category": "government", "category_type": "not_applicable"})
    with pytest.raises(admission.AdmissionValidationError, match="not a sector code"):
        admission.validate_edited_payload("actor", {"primary_sector": "water tech!"})


def test_every_box_review_shows_for_an_event_or_a_person_can_be_corrected():
    """GHUS feedback, 11 Nov 2026: Sector, Audience and the other boxes were not
    editable, and an event's End Date was refused at verification."""
    from agents.review.admission import validate_edited_payload

    validate_edited_payload("event", {
        "name": "Beyond Africa Conference", "end_date": "2026-11-21", "event_format": "In person",
        "audience": "Founders and investors", "organizer": "Beyond Africa", "sector": "Entrepreneurship",
        "previous_edition": "2025", "um6p_ocp_involvement": "Not Found"})
    validate_edited_payload("person", {
        "name": "A Person", "work_location": "Houston, TX", "department": "Engineering",
        "relevant_work": "Water reuse pilots", "um6p_ocp_connection": "Not Found"})


@pytest.mark.parametrize("entity_type,kind,review_id,verifies", [
    ("actor", "new", "verify-item", True),          # a person's approval is the check
    ("actor", "new", None, False),                  # already verified (import, agent)
    ("actor", "same_existing", "verify-item", False),
    ("event", "new", "verify-item", False),
])
def test_a_new_organization_a_person_approves_is_verified_by_that_approval(
        monkeypatch, entity_type, kind, review_id, verifies):
    """23 Nov 2026: organizations approved as new stayed Parked until a second item was
    decided; the approval now decides it, under the reviewer's name."""
    from agents.enrichment import decisions

    session = FakeSession()
    monkeypatch.setattr(admission, "_load_source", lambda *_: {
        "source_id": "source", "run_id": "run", "entity_type": entity_type,
        "source_url": "https://example.org", "payload": decision(entity_type)["edited_payload"],
        "extracted_at": "2026-09-22T00:00:00+00:00",
    })
    monkeypatch.setattr(admission, "_promotion_route", lambda *_: object())
    monkeypatch.setattr(admission, "promote", Mock(return_value=PromotionResult(
        action="created" if kind == "new" else "absorbed", entity_type=entity_type,
        zone="create" if kind == "new" else "absorb", entity_id="canonical-id",
        review_id=review_id, dry_run=False)))
    monkeypatch.setattr(admission, "_insert_proposed_hub", lambda *_: None)
    monkeypatch.setattr(admission, "_update_source_status", lambda *args: None)
    verified = Mock(return_value={"action": "decided"})
    monkeypatch.setattr(decisions, "record_actor_verification_review_decision", verified)

    outcome = admission.apply_review_decision(session, decision(entity_type, kind))

    assert outcome["verified"] is verifies
    if verifies:
        kwargs = verified.call_args.kwargs
        assert (kwargs["review_item_id"], kwargs["decided_by"], kwargs["verified"], kwargs["live"]) == (
            "verify-item", "Reviewer", True, True)
    else:
        verified.assert_not_called()
