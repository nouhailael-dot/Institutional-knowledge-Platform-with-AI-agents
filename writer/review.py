"""Review Results on the new database (9 Dec 2026): settling what waits in ``review_item``.

A card waiting in Review holds what would be saved (its ``payload``: the record type,
the new table's columns, sources, links, sector, origin). Deciding it is one
transaction that saves the record (or not), adds the ``decision`` and closes the card:

    approve_new   add it as a new record, Verified                 (Review: "Verify")
    park          add it as a new record, Parked                   (Review: "Park")
                  The card keeps waiting, with its record: Verify or Reject later
                  decide that record, so it is never added twice.
    same_as       it is a record already in the Directory: only that record's empty
                  fields are filled, nothing overwritten           (Review: "Same as")
    reject        nothing is saved; the card is closed with the reason

    hold_new      put a new card in Review (for Data Feed and the agents, later)
    edit_waiting  change a waiting card's values before it is decided

Every decision is a person's (role ``review.decide``). The card's run item, when it
has one, gets the outcome too, so the run's page and Review agree.
"""
from __future__ import annotations

import json

from psycopg.types.json import Jsonb

from ._core import (Who, WriterError, NotFound, add_decision, change, clean_text, lock_record,
                    require_permission)
from .save import Card, Link, Source, _clean_columns, fill_into, insert_record

NO_REASON_GIVEN = "No reason given"
SETTLES = ("New record", "Possible duplicate")        # the kinds deciding here can settle


def _dumps(value):
    return json.dumps(value, default=str)


def card_payload(card: Card, columns: dict, *, reason: str | None = None) -> dict:
    """What a review card keeps: enough to save the record later exactly as it would
    have been saved now."""
    return {"name": card.name(), "record_type": card.record_type, "origin": card.origin,
            "source_ref": card.source_ref, "sector": card.sector, "reason": reason,
            "note": card.note,
            "columns": {k: (v.obj if isinstance(v, Jsonb) else v) for k, v in columns.items()},
            "sources": [s.__dict__ for s in card.sources],
            "links": [l.__dict__ for l in card.links]}


def card_of(payload: dict) -> Card:
    """The card a review item holds, as the writer saves it."""
    payload = payload or {}
    return Card(record_type=payload.get("record_type") or "",
                columns=dict(payload.get("columns") or {}),
                origin=payload.get("origin") or "Manual",
                sector=payload.get("sector"),
                sources=[Source(**s) for s in payload.get("sources") or []],
                links=[Link(**l) for l in payload.get("links") or []],
                source_ref=payload.get("source_ref"),
                note=payload.get("note"))


def _waiting(cur, review_item_id: str, *, parked: bool | None = False) -> dict:
    """The card, locked. ``parked``: False refuses a card parked earlier (it has its
    record), None takes either."""
    cur.execute("SELECT * FROM directory.review_item WHERE review_item_id::text = %s FOR UPDATE",
                (str(review_item_id),))
    item = cur.fetchone()
    if item is None:
        raise NotFound("Unknown review card.")
    if item["status"] != "Waiting":
        raise WriterError(f"This card was already decided ({item['status'].lower()}).")
    if item["kind"] not in SETTLES:
        raise WriterError(f"A '{item['kind']}' card can't be decided here yet.")
    if parked is False and item["record_id"]:
        raise WriterError("This card was parked as its own record: verify or reject it.")
    return item


def _settle(cur, item: dict, status: str, *, record_id=None, run_outcome: str | None = None,
            note: str | None = None) -> None:
    cur.execute("UPDATE directory.review_item SET status = %s, decided_at = now(), "
                "record_id = COALESCE(record_id, %s) WHERE review_item_id = %s",
                (status, record_id, item["review_item_id"]))
    if item["run_item_id"] and run_outcome:
        cur.execute("UPDATE directory.run_item SET outcome = %s, saved_record_id = %s, "
                    "outcome_note = COALESCE(%s, outcome_note) WHERE run_item_id = %s",
                    (run_outcome, record_id if run_outcome == "Saved" else None, note,
                     item["run_item_id"]))


def _with_notes(card: Card, notes: str | None) -> Card:
    notes = clean_text(notes, 2000)
    if notes:
        card.note = f"{card.note} - {notes}" if card.note else notes
    return card


# ------------------------------------------------------------------------- decisions
def approve_new(conn, who: Who, review_item_id: str, *, notes: str | None = None) -> dict:
    with change(conn, who) as cur:
        require_permission(cur, who, "review.decide")
        item = _waiting(cur, review_item_id, parked=None)
        if item["record_id"]:                     # parked earlier: verify that record
            return _decide_parked(cur, who, item, "Verified", "Verify", notes=notes)
        return _add(cur, who, item, "Verified", notes, settle="Approved")


def park(conn, who: Who, review_item_id: str, *, notes: str | None = None) -> dict:
    with change(conn, who) as cur:
        require_permission(cur, who, "review.decide")
        item = _waiting(cur, review_item_id)
        return _add(cur, who, item, "Parked", notes, settle=None)


def _add(cur, who: Who, item: dict, status: str, notes: str | None, *, settle: str | None) -> dict:
    card = _with_notes(card_of(item["payload"]), notes)
    done = insert_record(cur, who, card, status=status, review_item_id=str(item["review_item_id"]))
    if settle:
        _settle(cur, item, settle, record_id=done["record_id"], run_outcome="Saved",
                note="added to the Directory as Verified.")
    else:                                         # parked: the card waits with its record
        cur.execute("UPDATE directory.review_item SET record_id = %s WHERE review_item_id = %s",
                    (done["record_id"], item["review_item_id"]))
        if item["run_item_id"]:
            cur.execute("UPDATE directory.run_item SET outcome = 'Saved', saved_record_id = %s, "
                        "outcome_note = 'parked: in the Directory as Parked.' WHERE run_item_id = %s",
                        (done["record_id"], item["run_item_id"]))
    return {**done, "status": status, "review_item_id": str(item["review_item_id"])}


def _decide_parked(cur, who: Who, item: dict, status: str, action: str, *,
                   notes: str | None = None, reason: str | None = None) -> dict:
    record = lock_record(cur, item["record_id"])
    if record["status"] != status:
        cur.execute("UPDATE directory.record SET status = %s WHERE record_id = %s",
                    (status, record["record_id"]))
    decision_id = add_decision(cur, record_id=record["record_id"], action=action, who=who,
                               reason=reason, notes=clean_text(notes, 2000) or None,
                               review_item_id=str(item["review_item_id"]))
    verified = status == "Verified"
    _settle(cur, item, "Approved" if verified else "Rejected", record_id=record["record_id"],
            run_outcome="Saved" if verified else "Rejected",
            note="added to the Directory as Verified." if verified else reason)
    return {"record_id": str(record["record_id"]), "name": record["name"], "status": status,
            "previous_status": record["status"], "decision_id": decision_id,
            "review_item_id": str(item["review_item_id"])}


def same_as(conn, who: Who, review_item_id: str, record_id: str, *,
            notes: str | None = None) -> dict:
    """The card is ``record_id``: its empty fields are filled from the card, nothing
    overwritten, and one Merge decision on that record keeps the card as it was."""
    with change(conn, who) as cur:
        require_permission(cur, who, "review.decide")
        item = _waiting(cur, review_item_id)
        record = lock_record(cur, record_id)
        card = _with_notes(card_of(item["payload"]), notes)
        done = fill_into(cur, who, record, card, decide=False)
        reason = "Same as an existing record (Review Results)"
        if done["filled"]:
            reason += ": filled " + ", ".join(done["filled"])
        decision_id = add_decision(cur, record_id=record["record_id"], action="Merge", who=who,
                                   reason=reason, notes=card.note, snapshot=item["payload"],
                                   review_item_id=str(item["review_item_id"]))
        _settle(cur, item, "Approved", record_id=record["record_id"], run_outcome="Saved",
                note=f"same as {record['name']}, already in the Directory.")
    return {**done, "decision_id": decision_id, "review_item_id": str(item["review_item_id"])}


def reject(conn, who: Who, review_item_id: str, *, reason: str | None = None,
           notes: str | None = None) -> dict:
    """Nothing is saved (a card parked earlier: its record is set to Rejected). A reason
    is not required (12 Nov 2026); none is kept as such."""
    with change(conn, who) as cur:
        require_permission(cur, who, "review.decide")
        item = _waiting(cur, review_item_id, parked=None)
        reason = clean_text(reason) or NO_REASON_GIVEN
        if item["record_id"]:
            return {**_decide_parked(cur, who, item, "Rejected", "Reject", notes=notes, reason=reason),
                    "reason": reason}
        decision_id = add_decision(cur, record_id=None, action="Reject", who=who, reason=reason,
                                   notes=clean_text(notes, 2000) or None,
                                   review_item_id=str(item["review_item_id"]))
        _settle(cur, item, "Rejected", run_outcome="Rejected", note=reason)
    return {"review_item_id": str(item["review_item_id"]), "decision_id": decision_id,
            "status": "Rejected", "reason": reason}


# --------------------------------------------------------------------- cards in Review
def hold_new(conn, who: Who, card: Card, *, reason: str | None = None,
             run_id: str | None = None, run_item_id: str | None = None) -> dict:
    """A new record waits for a person in Review. Nothing is added to the Directory."""
    with change(conn, who, run_id=run_id) as cur:
        if who.user_id:
            require_permission(cur, who, "review.decide")
        columns = _clean_columns(cur, card)
        cur.execute("INSERT INTO directory.review_item (kind, run_id, run_item_id, payload, owner_user_id) "
                    "VALUES ('New record', %s, %s, %s, %s) RETURNING review_item_id",
                    (run_id, run_item_id, Jsonb(card_payload(card, columns, reason=reason), dumps=_dumps),
                     who.user_id))
        item = cur.fetchone()["review_item_id"]
        if run_item_id:
            cur.execute("UPDATE directory.run_item SET outcome = 'Waiting in Review' "
                        "WHERE run_item_id = %s", (run_item_id,))
    return {"review_item_id": str(item), "name": card.name()}


def edit_waiting(conn, who: Who, review_item_id: str, columns: dict) -> dict:
    """New values for a waiting card's fields (an empty value clears the field). The
    columns are checked as a save would check them."""
    with change(conn, who) as cur:
        require_permission(cur, who, "review.decide")
        item = _waiting(cur, review_item_id)
        payload = dict(item["payload"] or {})
        card = card_of(payload)
        merged = {**card.columns, **columns}
        card.columns = {k: v for k, v in merged.items() if v not in (None, "", [], {})}
        cleaned = _clean_columns(cur, card)          # refuses an unknown field or no name
        payload = {**payload, **{k: v for k, v in card_payload(card, cleaned).items()
                                 if k in ("name", "columns")}}
        cur.execute("UPDATE directory.review_item SET payload = %s WHERE review_item_id = %s",
                    (Jsonb(payload, dumps=_dumps), item["review_item_id"]))
    return {"review_item_id": str(item["review_item_id"]), "name": payload["name"]}
