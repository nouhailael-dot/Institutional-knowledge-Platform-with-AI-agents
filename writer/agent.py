"""What an agent may write on the new database (9 Dec 2026).

An agent (the Updating agent, a request's run) is not a person: it has no account, takes
no decision, and never changes a value already recorded. It may only:

    fill_empty      write a field that is empty (the change log keeps the agent's name)
    confirm_value   keep a page that states the recorded value as one more source
    propose_value   raise a "New value" card for a field that holds something else
    propose         raise a "Proposal" card (a link, a hub membership, a location)
    hold_new        raise a "New record" card for a record it found
    hold_possible   raise a "Possible duplicate" card
    propose_hub     a hub that detection found: a hub record, Proposed, and its "Hub proposal"
                    card (only a person approves a hub)

A person decides every card in Review Results (``writer.review``). Each card names the
run and the run_item it came from, and whose request it was (``owner_user_id``), so it
shows on that person's Review page.
"""
from __future__ import annotations

import json
from uuid import UUID

from psycopg import sql
from psycopg.types.json import Jsonb

from . import save
from ._core import NotAllowed, Who, WriterError, change, clean_text, lock_record

PROPOSALS = ("link", "hub membership", "location", "verify")
# GHUS's own notes, on organizations, events and people (migration 015): written by people
# only, never by an agent, not even proposed.
PEOPLE_ONLY = frozenset({"ghus_notes", "ghus_attended", "ghus_attendees", "ghus_presented",
                         "ghus_recommend"})


def _agent(who: Who) -> None:
    if not who.agent:
        raise NotAllowed("These changes are an agent's; a person decides in Review Results.")


def _not_people_only(fields) -> None:
    mine = sorted(PEOPLE_ONLY & set(fields))
    if mine:
        raise NotAllowed(f"Only a person writes {', '.join(mine)}; an agent never does.")


def _jsonb(value):
    return Jsonb(value, dumps=lambda v: json.dumps(v, ensure_ascii=False, default=str))


def _types(cur, table: str) -> dict[str, str]:
    cur.execute("SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'directory' AND table_name = %s", (table,))
    return {r["column_name"]: r["data_type"] for r in cur.fetchall()}


def _uuid(value, what="record") -> str:
    try:
        return str(UUID(str(value)))
    except ValueError as exc:
        raise WriterError(f"Unknown {what}.") from exc


def fill_empty(conn, who: Who, record_id: str, values: dict, *, pages: dict | None = None,
               run_id: str | None = None) -> dict:
    """Write each value whose field is empty now; a filled field is left as it is (it is
    for ``propose_value``). ``pages``: {field: the page that states it}, kept as the
    field's source. Returns what was filled and what was already filled."""
    _agent(who)
    _not_people_only(values)
    pages = pages or {}
    with change(conn, who, run_id=run_id) as cur:
        record = lock_record(cur, record_id)
        table = record["record_type"]
        types = _types(cur, table)
        unknown = sorted(set(values) - set(types) - {"record_id", "record_type"})
        if unknown or {"record_id", "record_type", save.NAME_COLUMN[table]} & set(values):
            raise WriterError(f"A {table} has no field the agent may fill: {', '.join(unknown) or 'its name'}.")
        cur.execute(sql.SQL("SELECT * FROM directory.{} WHERE record_id = %s").format(sql.Identifier(table)),
                    (record["record_id"],))
        current = cur.fetchone()
        wanted = {c: v for c, v in values.items() if not save._empty(v) and save._empty(current.get(c))}
        if wanted:
            names = list(wanted)
            cur.execute(sql.SQL("UPDATE directory.{} SET {} WHERE record_id = %s").format(
                sql.Identifier(table),
                sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(n)) for n in names)),
                [*((_jsonb(wanted[n]) if types[n] == "jsonb" else wanted[n]) for n in names),
                 record["record_id"]])
            for name in names:
                source_id = _source(cur, pages.get(name), run_id)
                if source_id:
                    cur.execute("INSERT INTO directory.record_source (record_id, source_id, field_name) "
                                "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                                (record["record_id"], source_id, name))
    return {"record_id": str(record["record_id"]), "filled": sorted(wanted),
            "already_filled": sorted(c for c in values if c not in wanted and not save._empty(values[c]))}


def _waiting(cur, kind: str, record_id: str | None, **match) -> str | None:
    clauses, params = ["kind = %s", "status IN ('Waiting', 'Parked')"], [kind]
    if record_id:
        clauses.append("record_id = %s")
        params.append(record_id)
    for column, value in match.items():
        if column == "payload":
            clauses.append("payload @> %s")
            params.append(_jsonb(value))
        else:
            clauses.append(f"{column} = %s")
            params.append(_jsonb(value) if column.endswith("_value") else value)
    cur.execute(f"SELECT review_item_id FROM directory.review_item WHERE {' AND '.join(clauses)} LIMIT 1",
                params)
    row = cur.fetchone()
    return str(row["review_item_id"]) if row else None


def _card(cur, kind, *, record_id=None, other_record_id=None, field_name=None, current_value=None,
          proposed_value=None, source_id=None, payload=None, run_id=None, run_item_id=None,
          owner_user_id=None) -> str:
    cur.execute(
        "INSERT INTO directory.review_item (kind, record_id, other_record_id, field_name, current_value, "
        "proposed_value, source_id, payload, run_id, run_item_id, owner_user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING review_item_id",
        (kind, record_id, other_record_id, field_name,
         _jsonb(current_value) if current_value is not None else None,
         _jsonb(proposed_value) if proposed_value is not None else None,
         source_id, _jsonb(payload or {}), run_id, run_item_id, owner_user_id))
    return str(cur.fetchone()["review_item_id"])


def _source(cur, url: str | None, run_id: str | None) -> str | None:
    url = (url or "").strip()
    if not url.startswith("http"):
        return None
    cur.execute("SELECT source_id FROM directory.source WHERE url = %s AND kind = 'Web page' "
                "ORDER BY created_at LIMIT 1", (url,))
    row = cur.fetchone()
    if row is None:
        cur.execute("INSERT INTO directory.source (url, kind, run_id, read_at) VALUES (%s, 'Web page', %s, now()) "
                    "RETURNING source_id", (url, run_id))
        row = cur.fetchone()
    return row["source_id"]


def propose_value(conn, who: Who, record_id: str, field_name: str, proposed, *, source_url: str | None = None,
                  note: str | None = None, run_id: str | None = None, run_item_id: str | None = None,
                  owner_user_id: str | None = None, new_sectors: list[dict] | None = None) -> dict:
    """A "New value" card: the field holds something else, so a person chooses. The card
    keeps the value it was raised against, so a later change to the field is noticed.

    ``new_sectors`` (Other Sectors only, 16 Dec 2026): sectors the value names that are
    not on GHUS's list yet, each {name, definition}. Approving the card adds them to the
    list first (``writer.save.add_sector``)."""
    _agent(who)
    _not_people_only([field_name])
    suggested = clean_new_sectors(new_sectors)
    if suggested and field_name != "other_sectors":
        raise WriterError("Only Other Sectors can suggest a new sector.")
    with change(conn, who, run_id=run_id) as cur:
        record = lock_record(cur, record_id)
        table = record["record_type"]
        if field_name not in _types(cur, table) or field_name in ("record_id", "record_type"):
            raise WriterError(f"A {table} has no field {field_name}.")
        cur.execute(sql.SQL("SELECT to_jsonb({}) AS v FROM directory.{} WHERE record_id = %s").format(
            sql.Identifier(field_name), sql.Identifier(table)), (record["record_id"],))
        current = cur.fetchone()["v"]
        if current == proposed:
            return {"outcome": "same", "review_item_id": None}
        waiting = _waiting(cur, "New value", str(record["record_id"]), field_name=field_name,
                           proposed_value=proposed)
        if waiting:
            return {"outcome": "already_waiting", "review_item_id": waiting}
        item = _card(cur, "New value", record_id=record["record_id"], field_name=field_name,
                     current_value=current, proposed_value=proposed, source_id=_source(cur, source_url, run_id),
                     payload={"note": clean_text(note, 1000) or None, "agent": who.agent,
                              **({"new_sectors": suggested} if suggested else {})},
                     run_id=run_id, run_item_id=run_item_id, owner_user_id=owner_user_id)
    return {"outcome": "raised", "review_item_id": item}


def clean_new_sectors(items) -> list[dict]:
    """Suggested sectors as a card keeps them: a name and its one-line definition each."""
    from writer.save import SECTOR_DEFINITION_MAX, SECTOR_NAME_MAX

    out = []
    for item in items or ():
        name = " ".join(str((item or {}).get("name") or "").split())
        definition = " ".join(str((item or {}).get("definition") or "").split())
        if not name or not definition:
            raise WriterError("A suggested sector needs its name and a one-line definition.")
        if len(name) > SECTOR_NAME_MAX or len(definition) > SECTOR_DEFINITION_MAX:
            raise WriterError(f"A suggested sector's name has at most {SECTOR_NAME_MAX} characters "
                              f"and its definition at most {SECTOR_DEFINITION_MAX}.")
        out.append({"name": name, "definition": definition})
    return out


def propose(conn, who: Who, record_id: str, proposal: str, payload: dict, *, run_id: str | None = None,
            run_item_id: str | None = None, owner_user_id: str | None = None) -> dict:
    """A "Proposal" card: a link, a hub membership, a location or "please verify"."""
    _agent(who)
    if proposal not in PROPOSALS:
        raise WriterError(f"Unknown proposal: {proposal}.")
    body = {**(payload or {}), "proposal": proposal, "agent": who.agent}
    with change(conn, who, run_id=run_id) as cur:
        record = lock_record(cur, record_id)
        match = {k: body[k] for k in ("proposal", "type", "other_record_id", "hub_record_id") if body.get(k)}
        waiting = _waiting(cur, "Proposal", str(record["record_id"]), payload=match)
        if waiting:
            return {"outcome": "already_waiting", "review_item_id": waiting}
        item = _card(cur, "Proposal", record_id=record["record_id"], payload=body, run_id=run_id,
                     run_item_id=run_item_id, owner_user_id=owner_user_id)
    return {"outcome": "raised", "review_item_id": item}


def _held(cur, kind, card: save.Card, *, reason, other_record_id=None, run_id=None, run_item_id=None,
          owner_user_id=None) -> dict:
    _not_people_only(card.columns or {})
    columns = save._clean_columns(cur, card)
    waiting = _waiting(cur, kind, None, payload={"name": card.name(), "record_type": card.record_type})
    if waiting:
        return {"outcome": "already_waiting", "review_item_id": waiting, "name": card.name()}
    payload = {"name": card.name(), "record_type": card.record_type, "origin": card.origin,
               "source_ref": card.source_ref, "sector": card.sector, "reason": reason, "note": card.note,
               "columns": {k: (v.obj if isinstance(v, Jsonb) else v) for k, v in columns.items()},
               "sources": [s.__dict__ for s in card.sources], "links": [l.__dict__ for l in card.links]}
    if card.suggested_hubs:
        payload["suggested_hubs"] = list(dict.fromkeys(str(h) for h in card.suggested_hubs if h))
    if card.new_other_sectors:
        payload["new_other_sectors"] = clean_new_sectors(card.new_other_sectors)
    item = _card(cur, kind, other_record_id=other_record_id, payload=payload, run_id=run_id,
                 run_item_id=run_item_id, owner_user_id=owner_user_id)
    if run_item_id:
        # The run's row says where it went; Review's decision gives it its outcome later.
        cur.execute("UPDATE directory.run_item SET outcome = 'Waiting in Review' "
                    "WHERE run_item_id = %s AND outcome = 'Not saved'", (run_item_id,))
    return {"outcome": "held", "review_item_id": item, "name": card.name()}


def hold_new(conn, who: Who, card: save.Card, *, reason: str | None = None, run_id: str | None = None,
             run_item_id: str | None = None, owner_user_id: str | None = None) -> dict:
    """A record the agent found, waiting in Review as "New record" (never added by an agent)."""
    _agent(who)
    with change(conn, who, run_id=run_id) as cur:
        return _held(cur, "New record", card, reason=reason, run_id=run_id, run_item_id=run_item_id,
                     owner_user_id=owner_user_id)


def hold_possible(conn, who: Who, other_record_id: str, card: save.Card, *, reason: str,
                  run_id: str | None = None, run_item_id: str | None = None,
                  owner_user_id: str | None = None) -> dict:
    _agent(who)
    with change(conn, who, run_id=run_id) as cur:
        lock_record(cur, _uuid(other_record_id), deleted=None)
        return _held(cur, "Possible duplicate", card, reason=reason, other_record_id=other_record_id,
                     run_id=run_id, run_item_id=run_item_id, owner_user_id=owner_user_id)


def confirm_value(conn, who: Who, record_id: str, field_name: str, page: str | None, *,
                  run_id: str | None = None) -> bool:
    """A page that states the value already recorded: kept as one more source for the
    field. Nothing else changes. True when the page was new for that field."""
    _agent(who)
    with change(conn, who, run_id=run_id) as cur:
        record = lock_record(cur, record_id)
        if field_name not in _types(cur, record["record_type"]):
            raise WriterError(f"A {record['record_type']} has no field {field_name}.")
        source_id = _source(cur, page, run_id)
        if not source_id:
            return False
        cur.execute("INSERT INTO directory.record_source (record_id, source_id, field_name) "
                    "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                    (record["record_id"], source_id, field_name))
        return cur.rowcount == 1


# Which columns a detected hub may set: where it is and what it covers, nothing else.
HUB_COLUMNS = ("name", "description", "primary_sectors", "city", "state", "country",
               "center_latitude", "center_longitude", "radius_miles")


def propose_hub(conn, who: Who, columns: dict, payload: dict, *, run_id: str | None = None,
                owner_user_id: str | None = None) -> dict:
    """A hub that detection found (10 Dec 2026): a hub record, status Proposed, with its
    "Hub proposal" card, saved together. The same group of organizations (its membership
    fingerprint, in its sector) is never proposed twice, whether its card waits, was
    approved or was rejected. A person approves or rejects it (``writer.review.decide_hub``)."""
    _agent(who)
    extra = sorted(set(columns) - set(HUB_COLUMNS))
    if extra:
        raise WriterError(f"A detected hub cannot set {', '.join(extra)}.")
    name = clean_text(columns.get("name"), 200)
    if not name:
        raise WriterError("A hub needs a name.")
    key = {k: payload[k] for k in ("dimension_key", "membership_fingerprint") if payload.get(k)}
    if len(key) != 2:
        raise WriterError("A detected hub names its sector and its membership fingerprint.")
    with change(conn, who, run_id=run_id) as cur:
        cur.execute("SELECT review_item_id, status FROM directory.review_item WHERE kind = 'Hub proposal' "
                    "AND payload->>'dimension_key' = %s AND payload->>'membership_fingerprint' = %s LIMIT 1",
                    (key["dimension_key"], key["membership_fingerprint"]))
        seen = cur.fetchone()
        if seen:
            return {"outcome": "already_proposed", "review_item_id": str(seen["review_item_id"]),
                    "status": seen["status"]}
        cur.execute("INSERT INTO directory.record (record_type, name, status, origin) "
                    "VALUES ('hub', %s, 'Proposed', 'Hub detection') RETURNING record_id", (name,))
        record_id = cur.fetchone()["record_id"]
        values = {**{k: v for k, v in columns.items() if v not in (None, "", [])}, "name": name}
        names = list(values)
        cur.execute(sql.SQL("INSERT INTO directory.hub (record_id, {}) VALUES (%s, {})").format(
            sql.SQL(", ").join(map(sql.Identifier, names)),
            sql.SQL(", ").join(sql.Placeholder() * len(names))),
            [record_id, *(values[n] for n in names)])
        item = _card(cur, "Hub proposal", record_id=record_id,
                     payload={**payload, "name": name, "agent": who.agent}, run_id=run_id,
                     owner_user_id=owner_user_id)
    return {"outcome": "raised", "review_item_id": item, "record_id": str(record_id)}
