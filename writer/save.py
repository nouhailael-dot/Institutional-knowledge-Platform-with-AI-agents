"""Saving a record that an agent or a person brought in (Explore and Map first, 8 Dec 2026).

Three ways, each one transaction with who saved it named:

    add_record      a new record: record + its organization/event/person row, its
                    sources, its links to records already in the Directory, and the
                    decision (a person verified it on the map).
    fill_record     the record is already in the Directory: only EMPTY fields are filled,
                    never a filled one overwritten; the sector is added to the record's
                    sectors when it is new to it (one record per organization, 7 Dec).
    hold_possible   it may be a record already in the Directory: nothing is added; a
                    "Possible duplicate" waits in Review for a person.

Callers give the new tables' column names (they translate their own fields first) and,
for links, records already found (``Link``). Nothing here searches or guesses.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from psycopg import sql
from psycopg.types.json import Jsonb

from ._core import (Who, WriterError, add_decision, change, clean_text, lock_record, require_permission,
                    washington_dc)

# 014 (11 Dec 2026): Monitor and Update and Hub detection; Updating agent stays for older rows.
ORIGINS = ("Explore and Map", "Data Feed", "Monitor and Update", "Hub detection", "Updating agent",
           "Manual", "Imported")
LINK_TYPES = ('unit of', 'operated by', 'spinout of', 'member of', 'portfolio of', 'funded by',
              'collaborates with', 'affiliated with', 'organizes', 'sponsors', 'participates in',
              'speaks at')
NAME_COLUMN = {"organization": "name", "event": "name", "person": "full_name"}
# The list column a record's sectors go in, per type (organization: primary first).
SECTOR_LIST = {"organization": "other_sectors", "event": "sectors", "person": "sectors"}


@dataclass(frozen=True)
class Source:
    url: str | None
    supports: str | None = None
    title: str | None = None
    source_id: str | None = None            # a source already written (an import's own file)


@dataclass(frozen=True)
class Link:
    """A link to a record already in the Directory. ``outgoing``: from the saved record
    to the other one (a unit of its parent); otherwise from the other one to it (an
    organization organizes the event)."""
    type: str
    other_record_id: str
    outgoing: bool = True
    role: str | None = None


@dataclass
class Card:
    record_type: str                        # organization, event, person
    columns: dict                           # the new table's columns
    origin: str = "Explore and Map"
    sector: str | None = None
    sources: list[Source] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    source_ref: str | None = None           # map:<map id>, datafeed:<import id>...
    note: str | None = None                 # kept with the decision (which map, why)
    # A sector a person added from the card (11 Dec 2026): ``sector`` is its name and this
    # its one-line definition. Saving the card adds it to the sector list, approved.
    sector_definition: str | None = None
    # Hubs the agent matched on its pages, by name (15 Dec 2026): shown on the card as
    # suggestions only; a hub membership is a person's choice, never added from this.
    suggested_hubs: list[str] = field(default_factory=list)
    # Other Sectors the agent suggested that are not on GHUS's list yet (16 Dec 2026), each
    # {name, definition}: approving the card adds them to the list (``add_sector``).
    new_other_sectors: list[dict] = field(default_factory=list)

    def name(self) -> str:
        return " ".join(str(self.columns.get(NAME_COLUMN[self.record_type]) or "").split())


def _empty(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _column_types(cur, table: str) -> dict[str, str]:
    cur.execute("SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'directory' AND table_name = %s", (table,))
    return {r["column_name"]: r["data_type"] for r in cur.fetchall()}


def _clean_columns(cur, card: Card) -> dict:
    if card.record_type not in NAME_COLUMN:
        raise WriterError(f"Unknown record type: {card.record_type}.")
    if not card.name():
        raise WriterError("A record needs its name.")
    if card.origin not in ORIGINS:
        raise WriterError(f"Unknown origin: {card.origin}.")
    types = _column_types(cur, card.record_type)
    unknown = sorted(set(card.columns) - set(types) - {"record_id", "record_type"})
    if unknown or "record_id" in card.columns or "record_type" in card.columns:
        raise WriterError(f"A {card.record_type} has no field {', '.join(unknown or ['record_id'])}.")
    out = {}
    for name, value in card.columns.items():
        if isinstance(value, str):
            value = value.strip()
        if _empty(value):
            continue
        out[name] = Jsonb(value) if types[name] == "jsonb" else value
    if "state" in out:
        out["state"] = _state(cur, out["state"])
    _place(cur, out, types, card.record_type)
    return out


US = "United States"


def _place(cur, out: dict, types: dict, record_type: str) -> None:
    """What the address says of itself (17 Dec 2026, GHUS: a card showed Reno, Nevada with
    its country 'Not Provided'). A city with no state takes its state only when a single US
    state has a city of that name ("Lake Orion" is Michigan's; "Reno" is in Nevada, Texas and
    Ohio, so it is left for a person, never guessed). A US state means the United States.
    An organization's region follows its state."""
    country = str(out.get("country") or "").strip()
    if country and "country" in types:
        # Written in full, as the table requires: "USA" was refused when a card was approved.
        country = out["country"] = _full_country(country)
    in_us = not country or country == US
    if ("state" in types and not out.get("state") and out.get("city") and in_us
            and not washington_dc(out["city"])):
        cur.execute("SELECT DISTINCT state_code FROM directory.us_city "
                    "WHERE lower(name) = lower(%s) OR normalized_name = %s LIMIT 2",
                    (out["city"], re.sub(r"[^a-z0-9]+", " ", str(out["city"]).lower()).strip()))
        rows = cur.fetchall()
        if len(rows) == 1:
            out["state"] = rows[0]["state_code"]
    if out.get("state") and "country" in types and not country:
        out["country"] = US
    if (record_type == "organization" and out.get("state") and "region" in types
            and not out.get("region")):
        cur.execute("SELECT region FROM directory.state WHERE state_code = %s", (out["state"],))
        row = cur.fetchone()
        if row and row["region"]:
            out["region"] = row["region"]


_COUNTRY_SPELLINGS = {"us": US, "u.s.": US, "usa": US, "u.s.a.": US,
                      "united states of america": US, "america": US}


def _full_country(value) -> str:
    text = " ".join(str(value or "").split())
    return _COUNTRY_SPELLINGS.get(text.casefold(), text)


def _state(cur, value) -> str:
    """A state as its two-letter code, however a card wrote it ("California", "CA",
    "Washington, D.C."). Found testing on a copy of the new database (14 Dec 2026): a full
    name reached the two-letter column and Review failed without saying why."""
    if washington_dc(value):
        return "DC"
    cur.execute("SELECT state_code FROM directory.state WHERE state_code = upper(%s) "
                "OR lower(name) = lower(%s) OR lower(%s) = ANY(other_spellings) LIMIT 1",
                (value, value, re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()))
    row = cur.fetchone()
    if row is None:
        raise WriterError(f"The state '{value}' is not one of the 50 US states.")
    return row["state_code"]


def _sector_known(cur, sector: str | None) -> str | None:
    if not sector:
        return None
    cur.execute("SELECT name FROM directory.sector WHERE lower(name) = lower(%s)", (sector,))
    row = cur.fetchone()
    return row["name"] if row else None


def sector_key(name: str) -> str:
    """A sector name as near-duplicates share it: case, "&" or "and", punctuation,
    spacing and a plural "s" aside ("Finance and Investments" ~ "Finance & Investment")."""
    words = " ".join(str(name or "").casefold().replace("&", " and ").split())
    words = "".join(ch if ch.isalnum() or ch == " " else " " for ch in words).split()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
                    for w in words if w != "and")


SECTOR_NAME_MAX, SECTOR_DEFINITION_MAX = 60, 400


def _sector_for(cur, card: Card) -> tuple[str | None, str | None]:
    """The sector the card is saved under, and the name of a sector this save added.

    A sector on the list is used as it is. A new one (``card.sector_definition`` given, a
    person added it on the card, 11 Dec 2026) is first matched to the list by
    ``sector_key``: a near-duplicate uses the sector already there (a Suggested one is
    approved by this save). Only when none matches is it added: Approved, "Added through
    Compass", with its definition. Without a definition an unknown name is dropped, as
    before: nothing is added to the list that a person did not confirm."""
    known = _sector_known(cur, card.sector)
    if card.sector_definition is None or not str(card.sector or "").strip():
        return known, None
    return add_sector(cur, card.sector, card.sector_definition)


def add_sector(cur, name: str, definition: str | None) -> tuple[str, str | None]:
    """A sector a person confirmed, on the list: the sector it names (a near-duplicate is
    the one already there, a Suggested one approved), or added: Approved, "Added through
    Compass", with its one-line definition. Returns (its name, the name added or approved,
    or None). Used by a card's new sector and by an approved Other Sectors suggestion
    (16 Dec 2026: the sector list grows from what the agents find, once a person agrees)."""
    name = " ".join(str(name or "").split())
    definition = " ".join(str(definition or "").split())
    if len(name) > SECTOR_NAME_MAX:
        raise WriterError(f"A sector name has at most {SECTOR_NAME_MAX} characters.")
    if len(definition) > SECTOR_DEFINITION_MAX:
        raise WriterError(f"A sector definition has at most {SECTOR_DEFINITION_MAX} characters.")
    key = sector_key(name)
    if not key:
        raise WriterError("A new sector needs a name.")
    cur.execute("SELECT name, status FROM directory.sector")
    for row in cur.fetchall():
        if sector_key(row["name"]) == key:
            if row["status"] == "Suggested":
                cur.execute("UPDATE directory.sector SET status = 'Approved' WHERE name = %s",
                            (row["name"],))
                return row["name"], row["name"]
            return row["name"], None
    if not definition:
        raise WriterError(f"{name} is not on the sector list: write its one-line definition to add it.")
    base = "".join(ch for ch in key.upper() if ch.isalnum())[:12] or "SECTOR"
    code, n = base, 1
    while True:
        cur.execute("SELECT 1 FROM directory.sector WHERE code = %s", (code,))
        if not cur.fetchone():
            break
        n += 1
        code = f"{base}{n}"
    # is_thematic: offered by Explore and Map, Discovery and the research like the others.
    cur.execute("INSERT INTO directory.sector (code, name, description, is_thematic, status, created_from) "
                "VALUES (%s, %s, %s, true, 'Approved', 'Added through Compass')", (code, name, definition))
    return name, name


def _add_sources(cur, record_id, sources: list[Source], run_id=None) -> int:
    added = 0
    for s in sources:
        if s.source_id:
            cur.execute("INSERT INTO directory.record_source (record_id, source_id, supports) "
                        "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                        (record_id, s.source_id, (s.supports or "")[:1000] or None))
            added += cur.rowcount
            continue
        url = (s.url or "").strip()
        if not url.startswith("http"):
            continue
        cur.execute("SELECT source_id FROM directory.source WHERE url = %s AND kind = 'Web page' "
                    "ORDER BY created_at LIMIT 1", (url,))
        row = cur.fetchone()
        if row is None:
            cur.execute("INSERT INTO directory.source (url, title, kind, run_id) "
                        "VALUES (%s, %s, 'Web page', %s) RETURNING source_id", (url, s.title, run_id))
            row = cur.fetchone()
        cur.execute("INSERT INTO directory.record_source (record_id, source_id, supports) "
                    "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (record_id, row["source_id"],
                                                                     (s.supports or "")[:1000] or None))
        added += cur.rowcount
    return added


def _add_links(cur, who: Who, record_id, links: list[Link]) -> list[str]:
    made = []
    for link in links:
        if link.type not in LINK_TYPES:
            raise WriterError(f"Unknown link: {link.type}.")
        cur.execute("SELECT 1 FROM directory.record WHERE record_id = %s AND deleted_at IS NULL "
                    "AND merged_into IS NULL", (link.other_record_id,))
        if cur.fetchone() is None or str(link.other_record_id) == str(record_id):
            continue
        a, b = (record_id, link.other_record_id) if link.outgoing else (link.other_record_id, record_id)
        cur.execute("INSERT INTO directory.relationship (from_record_id, type, to_record_id, role, created_by) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (a, link.type, b, link.role, who.user_id))
        if cur.rowcount:
            made.append(link.type)
    return made


# ---------------------------------------------------------------------- import source
def add_import_source(conn, who: Who, *, title: str, run_id: str, file_path: str | None = None,
                      sha256: str | None = None) -> str:
    """The source of a Data Feed import: the file uploaded ("Uploaded document", where it is
    kept and its SHA-256), or, for records typed on the page, GHUS itself. Its records point
    to it, so each one shows where it came from."""
    title = clean_text(title, 500) or "Data Feed import"
    with change(conn, who, run_id=run_id) as cur:
        require_permission(cur, who, "review.decide")
        kind = "Uploaded document" if file_path else "GHUS"
        cur.execute("INSERT INTO directory.source (title, kind, file_path, content_sha256, run_id, read_at) "
                    "VALUES (%s, %s, %s, %s, %s, now()) RETURNING source_id",
                    (title, kind, file_path, sha256, run_id))
        return str(cur.fetchone()["source_id"])


def _with_new_sector(note: str | None, sector_new: str | None) -> str | None:
    """The decision keeps that this save added a sector to the list (who: the decision's)."""
    if not sector_new:
        return note
    return _sentences(note, f"New sector added to the list: {sector_new}.")


def _sentences(*parts: str | None) -> str | None:
    """Notes made of several sentences, each ending with a full stop (14 Dec 2026)."""
    done = []
    for part in parts:
        part = " ".join(str(part or "").split())
        if part:
            done.append(part if part[-1] in ".!?" else part + ".")
    return " ".join(done) or None


def _typed_close(card: Card, sector: str | None, sector_new: str | None) -> str | None:
    """The name the person typed as a new sector when the save used a listed sector close
    to it instead ("WATERS" -> Water), so the screen can say so (14 Dec 2026)."""
    if card.sector_definition is None or not sector or sector_new:
        return None
    typed = " ".join(str(card.sector or "").split())
    return typed if typed and typed.casefold() != sector.casefold() else None


# --------------------------------------------------------------------------- new record
def insert_record(cur, who: Who, card: Card, *, status: str = "Verified",
                  review_item_id: str | None = None, run_id: str | None = None) -> dict:
    """``add_record`` inside a change already open (Review settles its card in the same
    transaction). Its decision: Verify for a Verified record, Park for a Parked one.
    ``review_item_id``: the Review card this record was approved from, kept with its decision.
    ``run_id``: the run that brought it (a Data Feed import), kept with its sources."""
    columns = _clean_columns(cur, card)
    if card.record_type == "organization" and columns.get("state") and not columns.get("region"):
        # The region follows from the US state (the states list holds it), 9 Dec 2026.
        cur.execute("SELECT region FROM directory.state WHERE state_code = %s", (columns["state"],))
        row = cur.fetchone()
        if row and row["region"]:
            columns["region"] = row["region"]
    sector, sector_new = _sector_for(cur, card)
    if sector:
        if card.record_type == "organization":
            columns.setdefault("primary_sector", sector)
            if columns["primary_sector"] != sector:
                columns[SECTOR_LIST["organization"]] = sorted(
                    {*columns.get("other_sectors", []), sector})
        else:
            columns[SECTOR_LIST[card.record_type]] = sorted({*columns.get(SECTOR_LIST[card.record_type], []), sector})
    if card.record_type == "organization" and card.new_other_sectors:
        # Suggested sectors join the list as the person approves the card (16 Dec 2026).
        others = list(columns.get("other_sectors") or [])
        for new in card.new_other_sectors:
            named, _ = add_sector(cur, new.get("name"), new.get("definition"))
            if named != columns.get("primary_sector") and named not in others:
                others.append(named)
        columns["other_sectors"] = others
    cur.execute("INSERT INTO directory.record (record_type, name, status, origin, owner_user_id, "
                "created_by, source_ref) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING record_id",
                (card.record_type, card.name(), status, card.origin, who.user_id, who.user_id,
                 card.source_ref))
    record_id = cur.fetchone()["record_id"]
    names = list(columns)
    cur.execute(sql.SQL("INSERT INTO directory.{} (record_id, {}) VALUES (%s, {})").format(
        sql.Identifier(card.record_type), sql.SQL(", ").join(map(sql.Identifier, names)),
        sql.SQL(", ").join(sql.Placeholder() * len(names))),
        [record_id, *(columns[n] for n in names)])
    sources = _add_sources(cur, record_id, card.sources, run_id)
    links = _add_links(cur, who, record_id, card.links)
    decision_id = None
    action = {"Verified": "Verify", "Parked": "Park"}.get(status)
    if action:
        decision_id = add_decision(cur, record_id=record_id, action=action, who=who,
                                   notes=_with_new_sector(card.note, sector_new),
                                   review_item_id=review_item_id)
    return {"record_id": str(record_id), "outcome": "added", "name": card.name(),
            "sector": sector, "sector_new": sector_new,
            "sector_typed": _typed_close(card, sector, sector_new),
            "sources": sources, "links": links, "decision_id": decision_id}


def add_record(conn, who: Who, card: Card, *, status: str = "Verified",
               review_item_id: str | None = None, run_id: str | None = None) -> dict:
    with change(conn, who, run_id=run_id) as cur:
        require_permission(cur, who, "review.decide")
        return insert_record(cur, who, card, status=status, review_item_id=review_item_id,
                             run_id=run_id)


# ---------------------------------------------------------------------- existing record
def fill_into(cur, who: Who, record: dict, card: Card, *, decide: bool = True,
              review_item_id: str | None = None, run_id: str | None = None) -> dict:
    """``fill_record`` inside a change already open, on a record already locked.
    ``decide``: add the Edit decision here (Review adds its own instead).
    ``review_item_id``: the Review card that said it is this record, kept with its decision.
    ``run_id``: the run that brought the values, kept with their sources."""
    if record["record_type"] != card.record_type:
        raise WriterError(f"That record is a {record['record_type']}, not a {card.record_type}.")
    columns = _clean_columns(cur, card)
    table = sql.Identifier(card.record_type)
    cur.execute(sql.SQL("SELECT * FROM directory.{} WHERE record_id = %s").format(table),
                (record["record_id"],))
    current = cur.fetchone()
    wanted = {c: v for c, v in columns.items()
              if _empty(current.get(c)) and c != NAME_COLUMN[card.record_type]}
    sector, sector_new = _sector_for(cur, card)
    sector_added = False
    if sector:
        listed = set(current.get(SECTOR_LIST[card.record_type]) or [])
        if card.record_type == "organization" and not current.get("primary_sector"):
            wanted["primary_sector"] = sector
            sector_added = True
        elif sector != current.get("primary_sector") and sector not in listed:
            wanted[SECTOR_LIST[card.record_type]] = sorted(listed | {sector})
            sector_added = True
    if wanted:
        names = list(wanted)
        cur.execute(sql.SQL("UPDATE directory.{} SET {} WHERE record_id = %s").format(
            table, sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(n)) for n in names)),
            [*(wanted[n] for n in names), record["record_id"]])
    sources = _add_sources(cur, record["record_id"], card.sources, run_id)
    links = _add_links(cur, who, record["record_id"], card.links)
    decision_id = None
    if decide and (wanted or links):
        decision_id = add_decision(
            cur, record_id=record["record_id"], action="Edit", who=who,
            notes=_with_new_sector(card.note, sector_new),
            review_item_id=review_item_id,
            reason=("Filled from " + card.origin + ": " + ", ".join(sorted(wanted)) if wanted
                    else "Linked from " + card.origin))
    return {"record_id": str(record["record_id"]), "outcome": "filled", "name": record["name"],
            "filled": sorted(wanted), "sector_added": sector if sector_added else None,
            "sector_new": sector_new, "sector_typed": _typed_close(card, sector, sector_new),
            "sources": sources, "links": links, "decision_id": decision_id}


def fill_record(conn, who: Who, record_id: str, card: Card, *,
                review_item_id: str | None = None, run_id: str | None = None) -> dict:
    with change(conn, who, run_id=run_id) as cur:
        require_permission(cur, who, "review.decide")
        return fill_into(cur, who, lock_record(cur, record_id), card,
                         review_item_id=review_item_id, run_id=run_id)


# ----------------------------------------------------------------------- its sector
def set_sector(conn, who: Who, record_id: str, sector: str | None,
               definition: str | None = None) -> dict:
    """Change the sector of a record already saved (the map card's Edit sector, 11 Dec 2026).

    ``sector`` on the list, or a new one with its ``definition`` (added to the list,
    approved, as on a card before Verify; a near-duplicate uses the listed sector).
    Empty: no sector. An organization's Primary Sector; an event's or person's sectors.
    One transaction, with an Edit decision naming what changed."""
    with change(conn, who) as cur:
        require_permission(cur, who, "records.edit")
        record = lock_record(cur, record_id)
        kind = record["record_type"]
        if kind not in SECTOR_LIST:
            raise WriterError(f"A {kind} has no sector to change here.")
        name, sector_new, typed = None, None, None
        if str(sector or "").strip():
            card = Card(record_type=kind, columns={NAME_COLUMN[kind]: record["name"]},
                        sector=sector, sector_definition=definition)
            name, sector_new = _sector_for(cur, card)
            typed = _typed_close(card, name, sector_new)
            if not name:
                raise WriterError(f"{' '.join(str(sector).split())} is not on the sector list: "
                                  "add it as a new sector with its one-line definition.")
            cur.execute("SELECT status FROM directory.sector WHERE name = %s", (name,))
            if cur.fetchone()["status"] != "Approved":
                raise WriterError(f"{name} is a suggested sector, not approved yet.")
        column = "primary_sector" if kind == "organization" else "sectors"
        value = name if kind == "organization" else ([name] if name else None)
        cur.execute(sql.SQL("SELECT {} AS v FROM directory.{} WHERE record_id = %s").format(
            sql.Identifier(column), sql.Identifier(kind)), (record["record_id"],))
        old = cur.fetchone()["v"]
        if old == value:
            return {"record_id": str(record["record_id"]), "sector": name, "sector_new": None,
                    "sector_typed": typed, "sector_removed": None, "changed": [], "decision_id": None}
        cur.execute(sql.SQL("UPDATE directory.{} SET {} = %s WHERE record_id = %s").format(
            sql.Identifier(kind), sql.Identifier(column)), (value, record["record_id"]))
        previous = [old] if isinstance(old, str) else list(old or [])
        removed = [s for s in previous if s and s != name
                   and _remove_unused_sector(cur, s, record["record_id"])]
        decision_id = add_decision(
            cur, record_id=record["record_id"], action="Edit", who=who, reason="Changed: " + column,
            notes=_sentences(_with_new_sector(None, sector_new),
                             *(f"Sector removed from the list, no longer used: {s}" for s in removed)))
    return {"record_id": str(record["record_id"]), "sector": name, "sector_new": sector_new,
            "sector_typed": typed, "sector_removed": removed[0] if removed else None,
            "changed": [column], "decision_id": decision_id}


def _remove_unused_sector(cur, sector: str, record_id) -> bool:
    """Edit sector moved this record away from ``sector`` (14 Dec 2026): when this record
    added it to the list (its own decision says so), it was added through Compass, and no
    record or hub uses it now, it leaves the list, so a sector added by mistake does not
    stay for everyone. A sector anyone else uses, or one of the starting list, stays."""
    cur.execute("SELECT created_from FROM directory.sector WHERE name = %s", (sector,))
    row = cur.fetchone()
    if not row or row["created_from"] != "Added through Compass":
        return False
    cur.execute("SELECT 1 FROM directory.decision WHERE record_id = %s AND notes LIKE %s",
                (record_id, f"%New sector added to the list: {sector}.%"))
    if cur.fetchone() is None:
        return False
    cur.execute("""SELECT EXISTS (SELECT 1 FROM directory.organization
                                   WHERE primary_sector = %(s)s OR %(s)s = ANY (other_sectors))
                       OR EXISTS (SELECT 1 FROM directory.event WHERE %(s)s = ANY (sectors))
                       OR EXISTS (SELECT 1 FROM directory.person WHERE %(s)s = ANY (sectors))
                       OR EXISTS (SELECT 1 FROM directory.hub WHERE %(s)s = ANY (coalesce(primary_sectors, '{}')
                                                                       || coalesce(secondary_sectors, '{}')))
                       OR EXISTS (SELECT 1 FROM directory.review_item WHERE status IN ('Waiting', 'Parked')
                                  AND payload->>'sector' = %(s)s) AS used""", {"s": sector})
    if cur.fetchone()["used"]:
        return False
    cur.execute("DELETE FROM directory.sector WHERE name = %s", (sector,))
    return True


# ------------------------------------------------------------------- possible duplicate
def hold_possible(conn, who: Who, other_record_id: str, card: Card, *, reason: str,
                  run_id: str | None = None, run_item_id: str | None = None) -> dict:
    """``run_id`` / ``run_item_id``: the map (or import) and its card, so deciding it in
    Review gives that card its outcome too (writer.review)."""
    with change(conn, who, run_id=run_id) as cur:
        require_permission(cur, who, "review.decide")
        lock_record(cur, other_record_id, deleted=None)
        columns = _clean_columns(cur, card)
        cur.execute("SELECT review_item_id FROM directory.review_item WHERE kind = 'Possible duplicate' "
                    "AND status = 'Waiting' AND other_record_id = %s AND payload->>'name' = %s",
                    (other_record_id, card.name()))
        waiting = cur.fetchone()
        if waiting:
            return {"outcome": "already_waiting", "review_item_id": str(waiting["review_item_id"]),
                    "name": card.name()}
        payload = {"name": card.name(), "record_type": card.record_type, "origin": card.origin,
                   "source_ref": card.source_ref, "sector": card.sector,
                   "sector_definition": card.sector_definition, "reason": reason,
                   "note": card.note,
                   "columns": {k: (v.obj if isinstance(v, Jsonb) else v) for k, v in columns.items()},
                   "sources": [s.__dict__ for s in card.sources],
                   "links": [l.__dict__ for l in card.links]}
        cur.execute("INSERT INTO directory.review_item (kind, other_record_id, payload, owner_user_id, "
                    "run_id, run_item_id) VALUES ('Possible duplicate', %s, %s, %s, %s, %s) "
                    "RETURNING review_item_id",
                    (other_record_id, Jsonb(payload, dumps=lambda v: json.dumps(v, default=str)),
                     who.user_id, run_id, run_item_id))
        item = cur.fetchone()["review_item_id"]
        if run_item_id:
            cur.execute("UPDATE directory.run_item SET outcome = 'Waiting in Review' "
                        "WHERE run_item_id = %s AND outcome = 'Not saved'", (run_item_id,))
    return {"outcome": "held", "review_item_id": str(item), "name": card.name()}
