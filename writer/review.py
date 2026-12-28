"""Review Results' decisions on the new database (9 Dec 2026).

A card is a ``review_item``. Each decision is one transaction, by a person (their
account, role ``review.decide``): the record changes it makes, the ``decision`` that
names the card, the card closed, and the row of the run it came from (``run_item``)
given its outcome. Nothing is half saved, and nothing is overwritten without a person
choosing it.

    Cards that carry a record (New record, Possible duplicate; payload as
    ``writer.save.hold_possible`` writes it: name, record_type, origin, columns,
    sources, links, sector, note):
        add_new        a new record, Verified (writer.save.add_record)
        same_as        it is a record already there: its empty fields are filled
                       (writer.save.fill_record), nothing overwritten
        reject         no record (a card parked earlier: its record is set to Rejected)
        park           a New record card: added to the Directory as Parked, and the card
                       waits with it; Verify or Reject later decides that same record, so
                       it is never added twice (Nouhaila, 9 Dec 2026). Any other card is
                       set aside, counted apart
        edit_card      the values the card proposes, changed before deciding
    decide_value       New value: use the proposed value, or keep the current one
    confirm_category   Category doubt: the organization's category (and type)
    decide_proposal    Proposal: a link, a hub membership, a location, "please verify"
    decide_hub         Hub proposal: the proposed hub approved or rejected
"""
from __future__ import annotations

import json
from uuid import UUID

from psycopg import sql
from psycopg.types.json import Jsonb

from . import save
from ._core import (NotFound, Who, WriterError, add_decision, change, clean_text, lock_record, washington_dc,
                    require_permission)

OPEN = ("Waiting", "Parked")
RECORD_CARDS = ("New record", "Possible duplicate")
PERMISSION = "review.decide"


def _dumps(value) -> str:
    return json.dumps(value, default=str)


# ------------------------------------------------------------------------------ the card
def _lock_item(cur, review_item_id: str, kinds: tuple[str, ...] | None = None) -> dict:
    try:
        review_item_id = str(UUID(str(review_item_id)))
    except ValueError as exc:
        raise NotFound("Unknown review card.") from exc
    cur.execute("SELECT * FROM directory.review_item WHERE review_item_id = %s FOR UPDATE",
                (review_item_id,))
    item = cur.fetchone()
    if item is None:
        raise NotFound("Unknown review card.")
    if item["status"] not in OPEN:
        raise WriterError(f"This card was already decided ({item['status']}).")
    if kinds and item["kind"] not in kinds:
        raise WriterError(f"This is a {item['kind']} card: it is not decided this way.")
    return item


def _close(cur, item: dict, status: str, *, run_outcome: str | None = None,
           saved_record_id=None, note: str | None = None) -> None:
    cur.execute("UPDATE directory.review_item SET status = %s, decided_at = now() "
                "WHERE review_item_id = %s", (status, item["review_item_id"]))
    if item.get("run_item_id") and run_outcome:
        cur.execute("UPDATE directory.run_item SET outcome = %s, saved_record_id = %s, "
                    "outcome_note = coalesce(%s, outcome_note) WHERE run_item_id = %s",
                    (run_outcome, saved_record_id, note, item["run_item_id"]))


def _parked_record(item: dict) -> bool:
    """A New record card parked earlier: its record is already in the Directory, Parked."""
    return item["kind"] == "New record" and bool(item.get("record_id"))


def _decide_parked(cur, who: Who, item: dict, status: str, action: str, *,
                   notes: str | None = None, reason: str | None = None) -> dict:
    """Verify or Reject the record a parked card added: that same record, never a second."""
    record = lock_record(cur, item["record_id"])
    if record["status"] != status:
        cur.execute("UPDATE directory.record SET status = %s WHERE record_id = %s",
                    (status, record["record_id"]))
    decision_id = add_decision(cur, record_id=record["record_id"], action=action, who=who,
                               reason=reason, notes=clean_text(notes, 2000) or None,
                               review_item_id=str(item["review_item_id"]))
    verified = status == "Verified"
    _close(cur, item, "Approved" if verified else "Rejected",
           run_outcome="Saved" if verified else "Rejected",
           saved_record_id=record["record_id"] if verified else None,
           note="added to the Directory as Verified." if verified else reason)
    return {"record_id": str(record["record_id"]), "name": record["name"], "status":
            "Approved" if verified else "Rejected", "record_status": status,
            "previous_status": record["status"], "decision_id": decision_id,
            "review_item_id": str(item["review_item_id"])}


def card_of(item: dict, columns: dict | None = None) -> save.Card:
    """The record a card carries, as ``writer.save`` takes it."""
    p = item.get("payload") or {}
    record_type = p.get("record_type")
    if record_type not in save.NAME_COLUMN:
        raise WriterError("This card carries no record to save.")
    return save.Card(
        record_type=record_type,
        columns=dict(columns if columns is not None else p.get("columns") or {}),
        origin=p.get("origin") or "Updating agent",
        sector=p.get("sector"),
        sector_definition=p.get("sector_definition"),
        sources=[save.Source(**{k: s.get(k) for k in ("url", "supports", "title")})
                 for s in p.get("sources") or [] if isinstance(s, dict) and s.get("url")],
        links=[save.Link(**{k: l[k] for k in ("type", "other_record_id", "outgoing", "role") if k in l})
               for l in p.get("links") or [] if isinstance(l, dict) and l.get("other_record_id")],
        source_ref=p.get("source_ref"),
        note=p.get("note"),
        new_other_sectors=list(p.get("new_other_sectors") or []))


def edit_card(conn, who: Who, review_item_id: str, columns: dict) -> dict:
    """Change what a waiting card proposes, before deciding it. The first values are kept
    (payload.original_columns), so the page can show what the person changed."""
    if not isinstance(columns, dict):
        raise WriterError("Nothing to save.")
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id, RECORD_CARDS)
        if _parked_record(item):
            raise WriterError("This card was parked as its own record, already in the Directory: "
                              "verify or reject it, or edit the record in the Directory.")
        payload = dict(item["payload"] or {})
        card = card_of(item, columns)
        save._clean_columns(cur, card)                  # refuses a field the record type lacks
        payload.setdefault("original_columns", payload.get("columns") or {})
        payload["columns"] = {k: v for k, v in columns.items() if not save._empty(v)}
        cur.execute("UPDATE directory.review_item SET payload = %s WHERE review_item_id = %s",
                    (Jsonb(payload, dumps=_dumps), item["review_item_id"]))
    return {"review_item_id": str(item["review_item_id"]), "columns": payload["columns"]}


# ----------------------------------------------------------- cards that carry a record
def add_new(conn, who: Who, review_item_id: str, *, notes: str | None = None) -> dict:
    """Not a record already there: it is added, Verified, with its sources and links."""
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id, RECORD_CARDS)
        if _parked_record(item):                  # parked earlier: verify that record
            return _decide_parked(cur, who, item, "Verified", "Verify", notes=notes)
        card = card_of(item)
        if notes:
            card.note = clean_text(notes, 2000)
        added = save.insert_record(cur, who, card, review_item_id=str(item["review_item_id"]),
                                   run_id=item.get("run_id"))
        if card.origin == "Data Feed" and item.get("owner_user_id"):
            # The importer stays its owner, as on the live platform; the person who
            # verified it is in its decision (and created_by).
            cur.execute("UPDATE directory.record SET owner_user_id = %s WHERE record_id = %s",
                        (item["owner_user_id"], added["record_id"]))
        _close(cur, item, "Approved", run_outcome="Saved", saved_record_id=added["record_id"])
    return {**added, "review_item_id": str(item["review_item_id"]), "status": "Approved"}


def same_as(conn, who: Who, review_item_id: str, target_record_id: str | None = None, *,
            notes: str | None = None) -> dict:
    """It is a record already in the Directory (the one the card names, or the one the
    person chose): only its empty fields are filled, the sector added; nothing else."""
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id, RECORD_CARDS)
        if _parked_record(item):
            raise WriterError("This card was parked as its own record: verify or reject it.")
        target = target_record_id or item.get("other_record_id")
        if not target:
            raise WriterError("Choose the record it is the same as.")
        card = card_of(item)
        if notes:
            card.note = clean_text(notes, 2000)
        filled = save.fill_into(cur, who, lock_record(cur, str(target)), card,
                                review_item_id=str(item["review_item_id"]),
                                run_id=item.get("run_id"))
        decision_id = add_decision(cur, record_id=filled["record_id"], action="Approve change",
                                   who=who, review_item_id=str(item["review_item_id"]),
                                   reason=f"Same record as {filled['name']}",
                                   notes=clean_text(notes, 2000) or None)
        _close(cur, item, "Approved", run_outcome="Updated existing",
               saved_record_id=filled["record_id"])
    return {**filled, "review_item_id": str(item["review_item_id"]), "status": "Approved",
            "same_as_decision_id": decision_id}


def reject(conn, who: Who, review_item_id: str, *, reason: str | None = None,
           notes: str | None = None) -> dict:
    """Not saved. Any card can be rejected; the reason stays with the decision."""
    reason = clean_text(reason) or "No reason given"
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id)
        if _parked_record(item):                  # parked earlier: its record is rejected
            return {**_decide_parked(cur, who, item, "Rejected", "Reject", notes=notes,
                                     reason=reason), "reason": reason}
        action = "Reject change" if item["kind"] in ("New value", "Category doubt", "Proposal") \
            else "Reject hub" if item["kind"] == "Hub proposal" else "Reject"
        if item["kind"] == "Hub proposal" and item.get("record_id"):
            lock_record(cur, item["record_id"])
            cur.execute("UPDATE directory.record SET status = 'Rejected' WHERE record_id = %s",
                        (item["record_id"],))
        decision_id = add_decision(cur, record_id=item.get("record_id"), action=action, who=who,
                                   review_item_id=str(item["review_item_id"]), reason=reason,
                                   notes=clean_text(notes, 2000) or None)
        _close(cur, item, "Rejected", run_outcome="Rejected", note=reason)
    return {"review_item_id": str(item["review_item_id"]), "status": "Rejected",
            "decision_id": decision_id}


def park(conn, who: Who, review_item_id: str, *, reason: str | None = None) -> dict:
    """Set aside, not decided: the card stays, counted apart (Parked)."""
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id)
        if item["status"] == "Parked":
            return {"review_item_id": str(item["review_item_id"]), "status": "Parked",
                    "decision_id": None, "unchanged": True}
        if item["kind"] == "New record":
            # Added to the Directory as Parked (with its Park decision); the card waits with
            # it, so Verify or Reject later decides that same record.
            card = card_of(item)
            if reason:
                card.note = " - ".join(x for x in (card.note, clean_text(reason, 2000)) if x)
            added = save.insert_record(cur, who, card, status="Parked",
                                       review_item_id=str(item["review_item_id"]),
                                       run_id=item.get("run_id"))
            cur.execute("UPDATE directory.review_item SET status = 'Parked', record_id = %s "
                        "WHERE review_item_id = %s", (added["record_id"], item["review_item_id"]))
            if item.get("run_item_id"):
                cur.execute("UPDATE directory.run_item SET outcome = 'Saved', saved_record_id = %s, "
                            "outcome_note = 'parked: in the Directory as Parked.' "
                            "WHERE run_item_id = %s", (added["record_id"], item["run_item_id"]))
            return {**added, "review_item_id": str(item["review_item_id"]), "status": "Parked",
                    "record_id": added["record_id"]}
        decision_id = add_decision(cur, record_id=item.get("record_id"), action="Park", who=who,
                                   review_item_id=str(item["review_item_id"]),
                                   reason=clean_text(reason) or None)
        cur.execute("UPDATE directory.review_item SET status = 'Parked' WHERE review_item_id = %s",
                    (item["review_item_id"],))
    return {"review_item_id": str(item["review_item_id"]), "status": "Parked",
            "decision_id": decision_id}


# -------------------------------------------------------------------------- New value
def _column_type(cur, table: str, column: str) -> str:
    cur.execute("SELECT data_type FROM information_schema.columns WHERE table_schema = 'directory' "
                "AND table_name = %s AND column_name = %s", (table, column))
    row = cur.fetchone()
    if row is None:
        raise WriterError(f"A {table} has no field {column}.")
    return row["data_type"]


def _as_param(value, data_type: str):
    return Jsonb(value) if data_type == "jsonb" else value


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def decide_value(conn, who: Who, review_item_id: str, *, use_new: bool,
                 notes: str | None = None) -> dict:
    """A different value for a filled field. Use the new one, or keep the current one;
    either way the card says what the field held when it was raised (current_value), and
    a field changed since is not overwritten: the card is refused, to be raised again."""
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id, ("New value",))
        record = lock_record(cur, item["record_id"])
        table, column = record["record_type"], item["field_name"]
        data_type = _column_type(cur, table, column)
        if column in ("record_id", "record_type"):
            raise WriterError("This field is not changed from Review.")
        if use_new:
            cur.execute(sql.SQL("SELECT to_jsonb({}) AS v FROM directory.{} WHERE record_id = %s")
                        .format(sql.Identifier(column), sql.Identifier(table)), (record["record_id"],))
            now = cur.fetchone()["v"]
            if item.get("current_value") is not None and not _same(now, item["current_value"]):
                raise WriterError("This field changed since the card was raised; "
                                  "nothing was overwritten. Reject the card or check the record.")
            proposed = item["proposed_value"]
            suggested = (item.get("payload") or {}).get("new_sectors") or []
            if column == "other_sectors" and suggested:
                # New sectors the agent suggested join the list first, as a person approved
                # them (16 Dec 2026); a near-duplicate is the sector already there.
                from writer.save import add_sector

                named = {}
                for new in suggested:
                    named[new["name"]], _ = add_sector(cur, new["name"], new["definition"])
                proposed = list(dict.fromkeys(named.get(n, n) for n in proposed or []))
            cur.execute(sql.SQL("UPDATE directory.{} SET {} = %s WHERE record_id = %s")
                        .format(sql.Identifier(table), sql.Identifier(column)),
                        (_as_param(proposed, data_type), record["record_id"]))
            if item.get("source_id"):
                cur.execute("INSERT INTO directory.record_source (record_id, source_id, field_name) "
                            "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                            (record["record_id"], item["source_id"], column))
        decision_id = add_decision(cur, record_id=record["record_id"], who=who,
                                   action="Approve change" if use_new else "Reject change",
                                   review_item_id=str(item["review_item_id"]),
                                   reason=f"{column}: {'new value used' if use_new else 'current value kept'}",
                                   notes=clean_text(notes, 2000) or None)
        _close(cur, item, "Approved" if use_new else "Rejected")
    return {"review_item_id": str(item["review_item_id"]), "record_id": str(record["record_id"]),
            "field": column, "used_new": use_new, "decision_id": decision_id,
            "status": "Approved" if use_new else "Rejected"}


# ---------------------------------------------------------------------- Category doubt
def confirm_category(conn, who: Who, choices: list[dict], *, notes: str | None = None) -> list[dict]:
    """One or many Category doubt cards, all or nothing: each organization gets the
    category chosen (and its type, when one is given and belongs to that category)."""
    if not choices:
        raise WriterError("Choose at least one category card.")
    out = []
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        for choice in choices:
            item = _lock_item(cur, choice["review_item_id"], ("Category doubt",))
            record = lock_record(cur, item["record_id"])
            if record["record_type"] != "organization":
                raise WriterError("Only an organization has a category.")
            category, kind = choice.get("category"), choice.get("category_type")
            cur.execute("SELECT name FROM directory.category WHERE name = %s OR code = %s",
                        (category, category))
            row = cur.fetchone()
            if row is None:
                raise WriterError(f"{record['name']}: choose a category from the list.")
            category = row["name"]
            sets, values = ["category = %s"], [category]
            if kind:
                cur.execute("SELECT name FROM directory.category_type WHERE category = %s "
                            "AND (name = %s OR code = %s)", (category, kind, kind))
                row = cur.fetchone()
                if row is None:
                    raise WriterError(f"{record['name']}: that type belongs to another category.")
                sets.append("category_type = %s")
                values.append(row["name"])
            else:
                sets.append("category_type = NULL")       # a type of the old category no longer fits
            cur.execute(f"UPDATE directory.organization SET {', '.join(sets)} WHERE record_id = %s",
                        [*values, record["record_id"]])
            decision_id = add_decision(cur, record_id=record["record_id"], action="Approve change",
                                       who=who, review_item_id=str(item["review_item_id"]),
                                       reason=f"Category: {category}",
                                       notes=clean_text(notes, 2000) or None)
            _close(cur, item, "Approved")
            out.append({"review_item_id": str(item["review_item_id"]),
                        "record_id": str(record["record_id"]), "category": category,
                        "decision_id": decision_id, "status": "Approved"})
    return out


# ---------------------------------------------------------------------------- Proposal
_COUNTRIES = {"usa": "United States", "us": "United States", "u.s.": "United States",
              "u.s.a.": "United States", "united states of america": "United States",
              "uk": "United Kingdom", "u.k.": "United Kingdom"}


def _full_country(value) -> str | None:
    """Written in full, as the new tables require (the same list as src.directory_writes)."""
    text = " ".join(str(value or "").split())
    return _COUNTRIES.get(text.casefold(), text) or None


def _source_for(cur, url: str | None, title: str | None = None):
    url = (url or "").strip()
    if not url.startswith("http"):
        return None
    cur.execute("SELECT source_id FROM directory.source WHERE url = %s AND kind = 'Web page' "
                "ORDER BY created_at LIMIT 1", (url,))
    row = cur.fetchone()
    if row is None:
        cur.execute("INSERT INTO directory.source (url, title, kind) VALUES (%s, %s, 'Web page') "
                    "RETURNING source_id", (url, title))
        row = cur.fetchone()
    return row["source_id"]


def decide_proposal(conn, who: Who, review_item_id: str, *, approve: bool,
                    values: dict | None = None, notes: str | None = None) -> dict:
    """What an agent proposed, approved or not.

    link            payload: type, from_record_id, to_record_id, source_url. Approving
                    needs the source page (as on the live platform).
    hub membership  the organization (review_item.record_id, or payload.record_id) and
                    payload.hub_record_id.
    location        values: city, state, country - or approve=False with notes: it
                    stays unlocated, and why.
    verify          the record (review_item.record_id) Verified, or Rejected.
    """
    values = values or {}
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id, ("Proposal",))
        p = item["payload"] or {}
        what = p.get("proposal")
        record_id = item.get("record_id") or p.get("record_id") or p.get("from_record_id")
        action = "Approve change" if approve else "Reject change"
        reason = None
        if what == "link":
            if approve:
                source_id = _source_for(cur, p.get("source_url"))
                if source_id is None:
                    raise WriterError("This link has no source page on record, so it cannot be "
                                      "confirmed here. Say it is not a link, or leave it.")
                for rid in (p.get("from_record_id"), p.get("to_record_id")):
                    lock_record(cur, rid)
                cur.execute("INSERT INTO directory.relationship (from_record_id, type, to_record_id, "
                            "source_id, created_by) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                            (p["from_record_id"], p["type"], p["to_record_id"], source_id, who.user_id))
            reason = f"Link {p.get('type')}: {'confirmed' if approve else 'not a link'}"
        elif what == "hub membership":
            if approve:
                if not (record_id and p.get("hub_record_id")):
                    raise WriterError("This card does not name the organization and the hub.")
                lock_record(cur, record_id)
                lock_record(cur, p["hub_record_id"])
                cur.execute("INSERT INTO directory.relationship (from_record_id, type, to_record_id, "
                            "created_by) VALUES (%s, 'member of hub', %s, %s) ON CONFLICT DO NOTHING",
                            (record_id, p["hub_record_id"], who.user_id))
            reason = f"Hub membership: {'added' if approve else 'kept out'}"
        elif what == "location":
            record = lock_record(cur, record_id)
            if approve:
                city = clean_text(values.get("city"), 120)
                state = clean_text(values.get("state"), 80)
                if washington_dc(state) or washington_dc(city):
                    # Washington DC: the state DC, the city Washington, DC (017).
                    city, row = city or "Washington, DC", {"state_code": "DC"}
                else:
                    if not (city and state):
                        raise WriterError("Enter the city and state.")
                    cur.execute("SELECT state_code FROM directory.state WHERE state_code = upper(%s) "
                                "OR lower(name) = lower(%s)", (state, state))
                    row = cur.fetchone()
                    if row is None:
                        raise WriterError("That state is not on the list.")
                cur.execute(sql.SQL("UPDATE directory.{} SET city = %s, state = %s, country = %s "
                                    "WHERE record_id = %s").format(sql.Identifier(record["record_type"])),
                            (city, row["state_code"],
                             _full_country(values.get("country")) or "United States", record_id))
                reason = f"Location: {city}, {row['state_code']}"
            else:
                if not clean_text(notes):
                    raise WriterError("Say why it stays unlocated.")
                reason = "Location: stays unlocated"
        elif what == "verify":
            record = lock_record(cur, record_id)
            status = "Verified" if approve else "Rejected"
            cur.execute("UPDATE directory.record SET status = %s WHERE record_id = %s",
                        (status, record_id))
            action = "Verify" if approve else "Reject"
            reason = None if approve else (clean_text(values.get("reason")) or "No reason given")
        else:
            raise WriterError("This proposal is not one Review knows.")
        decision_id = add_decision(cur, record_id=record_id, action=action, who=who,
                                   review_item_id=str(item["review_item_id"]), reason=reason,
                                   notes=clean_text(notes, 2000) or None)
        _close(cur, item, "Approved" if approve else "Rejected")
    return {"review_item_id": str(item["review_item_id"]), "proposal": what,
            "approved": approve, "decision_id": decision_id,
            "status": "Approved" if approve else "Rejected"}


# ------------------------------------------------------------------------- Hub proposal
def decide_hub(conn, who: Who, review_item_id: str, *, approve: bool,
               notes: str | None = None, name: str | None = None,
               radius_miles: float | None = None, members: list[str] | None = None,
               reason: str | None = None) -> dict:
    """A proposed hub (a hub record, status Proposed): Approved, or Rejected.

    Approving may rename it, set its radius (more than 0, at most 200 miles) and make
    members of the organizations the person ticked, chosen only from the card's proposed
    members (11 Dec 2026). An organization since deleted or merged is refused, so the
    person sees it. Nobody else joins: later organizations are proposed one by one by
    their update's hub check."""
    if not approve:
        return reject(conn, who, review_item_id, reason=reason or "Hub not approved", notes=notes)
    new_name = clean_text(name, 200) if name is not None else None
    if name is not None and not new_name:
        raise WriterError("A hub needs a name.")
    if radius_miles is not None:
        try:
            radius_miles = float(radius_miles)
        except (TypeError, ValueError) as exc:
            raise WriterError("The radius is a number of miles.") from exc
        if not 0 < radius_miles <= 200:
            raise WriterError("The radius is more than 0 and at most 200 miles.")
    with change(conn, who) as cur:
        require_permission(cur, who, PERMISSION)
        item = _lock_item(cur, review_item_id, ("Hub proposal",))
        record = lock_record(cur, item["record_id"])
        if record["record_type"] != "hub":
            raise WriterError("This card does not name a hub.")
        proposed = {str(m.get("actor_id")) for m in (item["payload"] or {}).get("members") or []}
        chosen = list(dict.fromkeys(str(m) for m in members or []))
        outside = [m for m in chosen if m not in proposed]
        if outside:
            raise WriterError("Only the hub's proposed members can be added here.")
        changes = {k: v for k, v in (("name", new_name), ("radius_miles", radius_miles)) if v is not None}
        if changes:
            cur.execute(sql.SQL("UPDATE directory.hub SET {} WHERE record_id = %s").format(
                sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k in changes)),
                [*changes.values(), record["record_id"]])
        cur.execute("UPDATE directory.record SET status = 'Approved' WHERE record_id = %s",
                    (record["record_id"],))
        for member in chosen:
            lock_record(cur, member)
            cur.execute("INSERT INTO directory.relationship (from_record_id, type, to_record_id, "
                        "created_by) VALUES (%s, 'member of hub', %s, %s) ON CONFLICT DO NOTHING",
                        (member, record["record_id"], who.user_id))
        said = [f"renamed {new_name}" if new_name else "", f"radius {radius_miles:g} mi" if radius_miles else "",
                f"{len(chosen)} of {len(proposed)} proposed members added"]
        decision_id = add_decision(cur, record_id=record["record_id"], action="Approve hub", who=who,
                                   review_item_id=str(item["review_item_id"]),
                                   reason="; ".join(s for s in said if s),
                                   notes=clean_text(notes, 2000) or None)
        _close(cur, item, "Approved")
    return {"review_item_id": str(item["review_item_id"]), "record_id": str(record["record_id"]),
            "decision_id": decision_id, "status": "Approved", "members_added": len(chosen)}


# ---------------------------------------------------------------------------- Withdraw
def withdraw_run(conn, who: Who, run_id: str, *, reason: str) -> dict:
    """Take back what a run left waiting in Review (a Data Feed import withdrawn so the
    same file can be sent again): each open card is closed as Withdrawn, with a Reject
    decision that keeps the reason, and its row is marked Withdrawn. Nothing already in
    the Directory is touched, and nothing is deleted. All or nothing."""
    try:
        run_id = str(UUID(str(run_id)))
    except ValueError as exc:
        raise NotFound("Unknown run.") from exc
    reason = clean_text(reason) or "Withdrawn"
    with change(conn, who, run_id=run_id) as cur:
        require_permission(cur, who, PERMISSION)
        cur.execute("SELECT * FROM directory.review_item WHERE run_id = %s AND status = ANY(%s) "
                    "ORDER BY created_at FOR UPDATE", (run_id, list(OPEN)))
        items = cur.fetchall()
        for item in items:
            add_decision(cur, record_id=item.get("record_id"), action="Reject", who=who,
                         review_item_id=str(item["review_item_id"]), reason=reason)
            _close(cur, item, "Withdrawn", run_outcome="Withdrawn", note=reason)
    return {"run_id": run_id, "withdrawn": len(items)}

