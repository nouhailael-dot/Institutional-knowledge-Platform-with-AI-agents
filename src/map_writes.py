"""Explore and Map's Save on the new database (8 Dec 2026).

A verified map card -> the new database, through the writer (AGENTS.md rule 1),
replacing the Data Feed / staging / admission / promote chain of the live database.

    check(picks)  writes nothing: per card, what saving would do
    save(picks)   per card, one transaction in the writer:
                    new       -> added, Verified, with its sources and its links to
                                 records already in the Directory
                    existing  -> its empty fields filled, the map's sector added;
                                 nothing overwritten, no second record
                    possible  -> not added: a "Possible duplicate" waits in Review
                    refused   -> not saved, the card says why

Which record a card is comes from src.datafeed.matching (unchanged). A parent,
organizer or organization is linked only when it is already in the Directory under
exactly that name or website; otherwise its name stays as text (no record is made
for it, 7 Dec 2026). A value the new tables do not accept is left empty, never
guessed (rule 7). Cards are handled organizations first, so a parent saved from the
same map can be linked to.
"""
from __future__ import annotations

import ast
import json
import re

import psycopg
from psycopg.rows import dict_row

from src.datafeed.matching import Matcher, core_name, domain
from src.db import get_connection
from src.directory_writes import acting
from src.map_agent.actor_profile import LEGACY_CATEGORIES, region_for
from src.map_agent.save import DIRECTORY, NOT_SAVED, _place_parts
from writer import WriterError, washington_dc
from writer import save as w

KIND_TYPE = {"actor": "organization", "event": "event", "person": "person"}
ORDER = ("actor", "event", "person")
NOT_FOUND = {"", "not found", "not_found", "none", "null", "n/a", "not classified", "unknown"}
EVENT_TYPES = ("Conference", "Summit", "Workshop", "Forum", "Symposium", "Expo", "Webinar",
               "Hackathon", "Training")
FREQUENCIES = ("One-time", "Annual", "Every two years", "Twice a year", "Quarterly", "Monthly",
               "Irregular")
FORMATS = {"in-person": "In person", "in person": "In person", "virtual": "Online",
           "online": "Online", "hybrid": "Hybrid"}
DATE_STATUS = {"upcoming": "Scheduled", "past": "Completed", "unconfirmed": "Unannounced"}
UM6P_STATUS = {"found": "Found", "not_found": "Not found so far", "not found": "Not found so far"}
LINKS = {"unit of", "operated by", "spinout of", "member of", "portfolio of", "funded by",
         "collaborates with"}
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ------------------------------------------------------------------------- card values

# The fields a save filled, in the page's words (15 Dec 2026: the card listed column names,
# "category_type, match_reason, website_domain"). Fields worked out from another one are left out.
FIELD_WORDS = {"category_type": "category type", "match_reason": "why it matched", "match_strength":
               "match strength", "other_names": "other names", "other_sectors": "other sectors",
               "source_urls": "sources", "technical_focus": "technical focus", "current_activities":
               "current activities", "funding_summary": "funding", "um6p_ocp_status": "UM6P/OCP check",
               "um6p_ocp_connection": "UM6P/OCP connection", "start_date": "start date", "end_date": "end date",
               "event_type": "event type", "event_format": "format", "public_profile_url": "profile",
               "linkedin_url": "LinkedIn", "relevant_work": "relevant work", "last_confirmed_year":
               "year last confirmed", "full_name": "name"}
_DERIVED = {"website_domain", "region", "city_id"}


def field_words(columns) -> list[str]:
    return [FIELD_WORDS.get(c, c.replace("_", " ")) for c in columns or [] if c not in _DERIVED]


def close_sector_note(typed: str, listed: str) -> str:
    """A new sector typed on the card that the save matched to a listed one (14 Dec 2026)."""
    return f"{typed} is close to {listed} on the sector list, so {listed} was used."

def _text(value) -> str | None:
    text = " ".join(str(value if value is not None else "").split())
    return None if text.casefold() in NOT_FOUND else text


def _parsed(value):
    """Map cards keep lists either as lists or as their printed form."""
    if isinstance(value, str) and value.strip()[:1] in "[{":
        for load in (json.loads, ast.literal_eval):
            try:
                return load(value)
            except (ValueError, SyntaxError):
                continue
    return value


def _list(value, sep=";") -> list[str] | None:
    value = _parsed(value)
    items = value if isinstance(value, list) else str(value or "").split(sep)
    out = [t for t in (_text(v) for v in items if not isinstance(v, dict)) if t]
    return out or None


def _country(value) -> str | None:
    """Countries are written in full (the new tables refuse USA, US, UK...)."""
    from src.directory_writes import full_country
    return full_country(_text(value))


def _um6p(entity) -> str | None:
    """The card's UM6P/OCP check ("not_found" is an answer here, not a missing value)."""
    raw = " ".join(str(entity.get("um6p_ocp_status") or "").split()).casefold()
    return UM6P_STATUS.get(raw)


def _day(value) -> str | None:
    text = str(value or "").strip()[:10]
    return text if _DAY.match(text) else None


def _one_of(value, allowed) -> str | None:
    text = (_text(value) or "").casefold()
    return next((a for a in allowed if a.casefold() == text), None)


def _event_type(value) -> str | None:
    """The listed event type, also when it is one word of a longer type ("field workshop"
    is a Workshop, 14 Dec 2026). None when no listed type is named, or two are."""
    exact = _one_of(value, EVENT_TYPES)
    if exact:
        return exact
    words = set(re.findall(r"[a-z]+", (_text(value) or "").casefold()))
    named = [t for t in EVENT_TYPES if t.casefold() in words or t.casefold() + "s" in words]
    return named[0] if len(named) == 1 else None


def _sources(entity) -> list[w.Source]:
    out = []
    for s in _parsed(entity.get("sources")) or []:
        if isinstance(s, dict) and str(s.get("url") or "").startswith("http"):
            out.append(w.Source(url=s["url"], supports=_text(s.get("supports")),
                                title=_text(s.get("title"))))
    return out


def _state_code(cur, value) -> str | None:
    text = _text(value)
    if not text:
        return None
    if washington_dc(text):
        return "DC"                       # Washington DC: state DC, city "Washington, DC" (migration 017)
    cur.execute("SELECT state_code FROM directory.state WHERE state_code = upper(%s) "
                "OR lower(name) = lower(%s) LIMIT 1", (text, text))
    row = cur.fetchone()
    return row["state_code"] if row else None


def _category(cur, entity) -> tuple[str | None, str | None]:
    name = _text(entity.get("actor_type"))
    name = LEGACY_CATEGORIES.get(name or "", name)
    cur.execute("SELECT name FROM directory.category WHERE name = %s", (name,))
    if cur.fetchone() is None:
        return None, None
    kind = _text(entity.get("category_type"))
    cur.execute("SELECT name FROM directory.category_type WHERE category = %s AND name = %s",
                (name, kind))
    return name, (kind if cur.fetchone() else None)


def _relationships(entity) -> list[dict]:
    return [r for r in _parsed(entity.get("actor_relationships")) or [] if isinstance(r, dict)]


def columns(cur, kind: str, entity: dict) -> dict:
    """A map card's values in the new table's columns."""
    if kind == "actor":
        category, category_type = _category(cur, entity)
        state = _state_code(cur, entity.get("state"))
        country = _country(entity.get("country"))
        rel = {(_text(r.get("relationship")) or "").casefold(): _text(r.get("organization_name"))
               for r in _relationships(entity)}
        strength = (_text(entity.get("match_strength")) or "").capitalize()
        cols = {
            "name": _text(entity.get("name")), "other_names": _list(entity.get("other_names")),
            "website": _text(entity.get("website")),
            "website_domain": domain(entity.get("website")) or None,
            "description": _text(entity.get("description")),
            "category": category, "category_type": category_type,
            "classification_note": _text(entity.get("category_note")),
            "parent_organization": rel.get("unit of"), "operated_by": rel.get("operated by"),
            "city": _text(entity.get("location_city")), "state": state,
            "region": region_for(country, state) or None, "country": country,
            "is_multi_location": str(entity.get("multi_location")).casefold() == "true" or None,
            "match_reason": _text(entity.get("match_explanation")),
            "match_strength": strength if strength in ("Strong", "Moderate") else None,
            "current_activities": _text(entity.get("current_activities")),
            "funding_summary": _text(entity.get("funding_summary")),
            "technical_focus": _text(entity.get("primary_technical_focus")),
            "technical_approach": _text(entity.get("technical_approach")),
            "international_connections": _text(entity.get("international_connections")),
            "institution_control": _text(entity.get("institution_control")),
            "main_funders": _list(entity.get("main_funders")),
            "development_stage": _text(entity.get("development_stage")),
            "um6p_ocp_status": _um6p(entity),
            "um6p_ocp_connection": _text(entity.get("um6p_ocp_detail")),
            "source_urls": [s.url for s in _sources(entity)] or None,
            "rankings": entity.get("rankings") or None,
        }
        return _agreed_details(cur, cols, entity)
    if kind == "event":
        venue, city, state, country = _place_parts(entity.get("location"))
        return {
            "name": _text(entity.get("name")),
            "event_type": _event_type(entity.get("event_type")),
            "description": _text(entity.get("description")),
            "topics": _list(entity.get("thematic_focus")),
            "start_date": _day(entity.get("next_date")), "end_date": _day(entity.get("end_date")),
            "event_status": DATE_STATUS.get((_text(entity.get("date_status")) or "").casefold()),
            "frequency": _one_of(entity.get("recurring_pattern"), FREQUENCIES),
            "event_format": FORMATS.get((_text(entity.get("event_format")) or "").casefold()),
            "venue": venue or None, "city": city or None,
            "state": _state_code(cur, state), "country": _country(country),
            "website": _text(entity.get("website")), "attendance": _text(entity.get("expected_attendance")),
            "audience": _text(entity.get("audience")), "organizers": _list(entity.get("organizer")),
            "um6p_ocp_status": _um6p(entity),
            "um6p_ocp_connection": _text(entity.get("um6p_ocp_detail")),
        }
    # Where they work, their bio, their work and the year last seen there (14 Dec 2026:
    # people were saved with none of them, though the people map collects them).
    _, city, state, country = _place_parts(entity.get("organization_location"))
    year = str(entity.get("affiliation_evidence_year") or "").strip()
    return {
        "full_name": _text(entity.get("full_name")), "title": _text(entity.get("title")),
        "organization": _text(entity.get("organization_name")), "bio": _text(entity.get("bio")),
        "city": city or None, "state": _state_code(cur, state), "country": _country(country),
        "relevant_work": _list(entity.get("work_evidence")),
        "last_confirmed_year": int(year) if re.fullmatch(r"(19|20)\d{2}", year) else None,
        "public_profile_url": _text(entity.get("profile_url")),
        "linkedin_url": _text(entity.get("linkedin_url")),
        "topics": _list(entity.get("expertise")),
        "um6p_ocp_status": _um6p(entity),
        "um6p_ocp_connection": _text(entity.get("um6p_ocp_detail")),
    }


def _organization_kinds(cur) -> dict[str, str]:
    cur.execute("SELECT column_name, udt_name FROM information_schema.columns "
                "WHERE table_schema = 'directory' AND table_name = 'organization'")
    return {r["column_name"]: r["udt_name"] for r in cur.fetchall()}


def _agreed_details(cur, cols: dict, entity: dict) -> dict:
    """The card's agreed facts (category_details) in their columns, and every json column
    in its stored form (16 Dec 2026).

    Before, a map card's category facts (rankings, funding stage, members...) were shown
    on the card and never saved on the new database. Each now goes to the column the
    agreed fields file gives its key (writer.boxes.column_of, the one Monitor uses), shaped
    as the Directory's Edit shapes it (entries for a list field); a column the card already
    filled is kept, and a fact keyed 'other' stays on the card."""
    from src.org_fields import edited_value
    from writer.boxes import READ_AS, column_of, shape_value

    kinds = _organization_kinds(cur)
    for detail in entity.get("category_details") or []:
        if not isinstance(detail, dict):
            continue
        key, value = detail.get("key"), _text(detail.get("value"))
        # A map made before 16 Dec keeps its old project keys ("relevant_centers_programs",
        # "relevant_program"...): they read into Current Activities, as on Monitor (eval A2).
        column = column_of(READ_AS.get(key, key)) if key and key != "other" else None
        if not column or not value or column not in kinds or cols.get(column) not in (None, "", []):
            continue
        cols[column] = (edited_value(column, value) if kinds[column] == "jsonb"
                        else shape_value(kinds[column], value))
    for column, value in list(cols.items()):
        if isinstance(value, str) and kinds.get(column) == "jsonb":
            cols[column] = edited_value(column, value)     # entries as entries, not one line
    return cols


# ----------------------------------------------------------------------- who is who
def _match(matcher: Matcher, kind: str, cols: dict, entity: dict) -> dict:
    if kind == "actor":
        parents = [_text(r.get("organization_name")) for r in _relationships(entity)
                   if (_text(r.get("relationship")) or "").casefold() in ("unit of", "operated by")]
        return matcher.flag("actor", matcher.actor({
            "name": cols["name"], "website": cols.get("website"), "state_code": cols.get("state"),
            "alternate_names": cols.get("other_names") or [], "parents": [p for p in parents if p]}))
    if kind == "event":
        return matcher.flag("event", matcher.event({"name": cols["name"], "start_date": cols.get("start_date")}))
    return matcher.flag("person", matcher.person({"name": cols["full_name"],
                                                  "affiliation": cols.get("organization")}))


def _links(matcher: Matcher, kind: str, entity: dict, cols: dict) -> tuple[list[w.Link], list[str]]:
    """Links to organizations already in the Directory, and the names not found."""
    wanted: list[tuple[str, str, bool, str | None]] = []
    if kind == "actor":
        for r in _relationships(entity):
            rel = (_text(r.get("relationship")) or "").casefold()
            if rel in LINKS and _text(r.get("organization_name")):
                wanted.append((rel, _text(r.get("organization_name")), True, None))
    elif kind == "event":
        for name in cols.get("organizers") or []:
            wanted.append(("organizes", name, False, None))
    elif cols.get("organization"):
        wanted.append(("affiliated with", cols["organization"], True, cols.get("title")))
    links, missing = [], []
    for rel, name, outgoing, role in wanted:
        found = matcher.parent(name)
        if not found.get("actor_id") and kind == "person":
            found = _close_organization(matcher, name)
        if found.get("actor_id"):
            links.append(w.Link(type=rel, other_record_id=found["actor_id"], outgoing=outgoing, role=role))
        else:
            missing.append(name)
    return links, missing


_SMALL = {"at", "for", "in", "on", "to", "de", "la", "du", "des", "a"}


def _words(name) -> set[str]:
    return {w for w in core_name(name).split() if w not in _SMALL}


def _close_organization(matcher: Matcher, name: str) -> dict:
    """A person's organization written longer or shorter than the record's name (14 Dec
    2026): "University of Arizona Cooperative Extension, Maricopa Agricultural Center" is
    the record "University of Arizona Maricopa Agricultural Center". A record counts when
    every word of one name is in the other (two words at least for the record's own name,
    three for the person's); the one sharing the most words is linked. A tie, or no such
    record, leaves the name as text."""
    typed = _words(name)
    long = [w for w in typed if len(w) >= 4]
    if len(typed) < 2 or not long:
        return {}
    rows = matcher._rows(
        "SELECT o.record_id::text, o.name, COALESCE(o.other_names, ARRAY[]::text[]) FROM organization o "
        "JOIN record r ON r.record_id = o.record_id WHERE r.merged_into IS NULL AND r.deleted_at IS NULL "
        "AND r.status <> 'Rejected' AND lower(o.name) LIKE ANY(%s) LIMIT 500",
        ([f"%{w}%" for w in long],))
    best: dict[str, tuple[int, str]] = {}
    for rid, rname, others in rows:
        for candidate in (rname, *others):
            words = _words(candidate)
            fits = (len(words) >= 2 and words <= typed) or (len(typed) >= 3 and typed <= words)
            if fits and len(words & typed) > best.get(rid, (0, ""))[0]:
                best[rid] = (len(words & typed), rname)
    if not best:
        return {}
    ranked = sorted(best.items(), key=lambda item: item[1][0], reverse=True)
    if len(ranked) > 1 and ranked[0][1][0] == ranked[1][1][0]:
        return {}
    return {"actor_id": ranked[0][0], "name": ranked[0][1][1]}


def _plan(cur, matcher, kind, entity) -> dict:
    cols = {k: v for k, v in columns(cur, kind, entity).items() if v not in (None, [], "")}
    name = cols.get("full_name" if kind == "person" else "name")
    if not name:
        return {"outcome": NOT_SAVED, "action": "refused", "reason": "It has no name."}
    match = _match(matcher, kind, cols, entity)
    links, missing = _links(matcher, kind, entity, cols)
    unit_of = match.get("unit_of")
    if unit_of and not any(l.other_record_id == unit_of["entity_id"] for l in links):
        # Its parent shares its website (8 Dec 2026): its own record, linked to the parent.
        links.append(w.Link(type="unit of", other_record_id=unit_of["entity_id"]))
        missing = [m for m in missing if core_name(m) != core_name(unit_of["name"])]
    plan = {"columns": cols, "match": match, "links": links, "missing": missing}
    typed = _text(entity.get("event_type")) if kind == "event" else None
    if typed and typed.casefold() not in NOT_FOUND and not cols.get("event_type"):
        plan["type_note"] = f"Event type \"{typed}\" is not on the list, so it was left empty."
    if match.get("pending_deletion"):
        d = match["pending_deletion"]
        return {**plan, "outcome": NOT_SAVED, "action": "refused",
                "reason": f"It matches {match['name']}, deleted by {d['deleted_by']} on {d['deleted_at']} "
                          f"and waiting to be removed for good on {d['purge_after']}. Restore it first "
                          "from Pending Deletion if it should be kept."}
    if match.get("kind") == "existing":
        return {**plan, "outcome": DIRECTORY, "action": "fill",
                "reason": f"Already in the Directory as {match['name']} ({match['reason']}): its empty "
                          "fields are filled and the map's sector added; nothing is overwritten."}
    if match.get("kind") == "possible":
        return {**plan, "outcome": NOT_SAVED, "action": "hold",
                "reason": f"It may be {match['name']}, already in the Directory ({match['reason']}), "
                          "so it is not added twice: a person decides in Review Results."}
    return {**plan, "outcome": DIRECTORY, "action": "add", "reason": ""}


def sectors() -> list[dict]:
    """The approved sector list (code, label, definition): the map's sector pick and the
    card's sector dropdown. A Suggested sector is not offered (sectors document 2.5)."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT code, name, description FROM directory.sector "
            "WHERE active AND coalesce(to_jsonb(sector) ->> 'status', 'Approved') = 'Approved' "
            "ORDER BY name").fetchall()
    return [{"code": code, "label": name, "definition": d} for code, name, d in rows]


def _run_item(cur, map_id: str, kind: str, entity: dict) -> tuple[str | None, str | None]:
    """The map's run and this card's row in it (the new store keeps one per card), so a
    decision in Review reaches the map's card. (None, None) when the map is not there."""
    from uuid import UUID
    from src.map_agent.pg_run_store import card_key
    try:
        run_id = str(UUID(str(map_id)))
    except ValueError:
        return None, None
    cur.execute("SELECT run_item_id::text AS id FROM directory.run_item WHERE run_id = %s AND card_key = %s",
                (run_id, card_key(kind, entity)))
    row = cur.fetchone()
    return (run_id, row["id"]) if row else (None, None)


def _ordered(picks):
    return sorted(range(len(picks)), key=lambda i: ORDER.index(picks[i][0]))


def check(picks: list[tuple[str, dict, str]]) -> list[dict]:
    """Writes nothing. ``picks`` are (kind, entity, sector), as the route builds them."""
    out = []
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        matcher = Matcher(conn)
        for i in range(len(picks)):
            kind, entity, *_ = picks[i]
            p = _plan(cur, matcher, kind, entity)
            out.append({"index": i, "kind": kind, "outcome": p["outcome"], "reason": p["reason"]})
    return out


def save(picks: list[tuple[str, dict, str]], *, map_id: str, map_name: str) -> list[dict]:
    """Each card in its own transaction: one refused card never stops the others."""
    who = acting()
    results: dict[int, dict] = {}
    note = f"Explore and Map: {' '.join(str(map_name or 'untitled map').split())[:200]}"
    with get_connection() as conn:
        for i in _ordered(picks):
            kind, entity, sector, *more = picks[i]
            definition = more[0] if more else None     # a new sector the person added
            try:
                with conn.cursor(row_factory=dict_row) as cur:
                    p = _plan(cur, Matcher(conn), kind, entity)
                    run_id, run_item_id = (_run_item(cur, map_id, kind, entity)
                                           if p["action"] == "hold" else (None, None))
                conn.commit()
                if p["action"] == "refused":
                    results[i] = {"outcome": NOT_SAVED, "reason": p["reason"]}
                    continue
                card = w.Card(record_type=KIND_TYPE[kind], columns=p["columns"], sector=sector,
                              sector_definition=definition,
                              sources=_sources(entity), links=p["links"],
                              source_ref=f"map:{map_id}", note=note)
                if p["action"] == "add":
                    done = w.add_record(conn, who, card)
                    reason = f"New sector added to the list: {done['sector_new']}." \
                        if done.get("sector_new") else ""
                    if done.get("sector_typed"):
                        reason = close_sector_note(done["sector_typed"], done["sector"])
                elif p["action"] == "fill":
                    done = w.fill_record(conn, who, p["match"]["entity_id"], card)
                    filled = field_words(done["filled"])
                    bits = ([f"filled: {', '.join(filled)}"] if filled else []) + \
                           ([f"sector added: {done['sector_added']}"] if done["sector_added"] else []) + \
                           ([f"new sector added to the list: {done['sector_new']}"]
                            if done.get("sector_new") else [])
                    reason = f"Already in the Directory as {done['name']}" + \
                             (f" ({'; '.join(bits)})." if bits else "; nothing new to add.")
                    if done.get("sector_typed"):
                        reason += " " + close_sector_note(done["sector_typed"], done["sector_added"]
                                                          or done["sector_typed"])
                else:
                    done = w.hold_possible(conn, who, p["match"]["entity_id"], card, reason=p["reason"],
                                           run_id=run_id, run_item_id=run_item_id)
                    reason = p["reason"] if done["outcome"] == "held" else \
                        f"It is already waiting in Review Results as a possible duplicate of {p['match']['name']}."
                if p["missing"] and p["action"] != "hold":
                    reason = (reason + " " if reason else "") + \
                        "Not in the Directory yet, kept as text: " + "; ".join(p["missing"]) + "."
                if p.get("type_note") and p["action"] != "hold":
                    reason = (reason + " " if reason else "") + p["type_note"]
                results[i] = {"outcome": NOT_SAVED if p["action"] == "hold" else DIRECTORY,
                              "reason": reason, "record_id": done.get("record_id")}
                if p["action"] in ("add", "fill"):
                    # The card says under which sector it was saved (11 Dec 2026); a new
                    # record's sector can be changed from the card, an existing one's not.
                    results[i].update(saved_as="new" if p["action"] == "add" else "existing",
                                      sector=done.get("sector") if p["action"] == "add"
                                      else done.get("sector_added"))
            except WriterError as exc:
                conn.rollback()
                results[i] = {"outcome": NOT_SAVED, "reason": str(exc)}
            except psycopg.Error as exc:                  # a value the database refused
                conn.rollback()
                first = str(getattr(exc.diag, "message_primary", "") or exc).split("\n")[0][:200]
                results[i] = {"outcome": NOT_SAVED, "reason": f"The database did not accept it: {first}"}
    return [{"index": i, "kind": picks[i][0], **results[i]} for i in range(len(picks))]
