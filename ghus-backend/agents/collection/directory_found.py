"""What a Monitor find request found, as new-database cards (11 Dec 2026).

The open-web pipeline returns one record per kept page: an organization, an event or a
person (``record_preview``). Each becomes the columns of a card in the new tables, by the
rules Explore and Map uses on the new database (``src/map_writes.py``):

    a value the table does not accept (an event type, a frequency, a state that is not a
    US state) is left empty, never guessed (rule 7);
    a sponsor of an event, or the organization a person works for, is linked only when it
    is already in the Directory under exactly that name or website; otherwise its name
    stays as text (no record is made for it).

Nothing here writes: the runner holds each card in Review (``writer.agent.hold_new`` /
``hold_possible``), and a person verifies it.
"""
from __future__ import annotations

import re

EVENT_TYPES = ("Conference", "Summit", "Workshop", "Forum", "Symposium", "Expo", "Webinar",
               "Hackathon", "Training")
FREQUENCIES = {"one-time": "One-time", "one time": "One-time", "annual": "Annual", "yearly": "Annual",
               "biennial": "Every two years", "every two years": "Every two years",
               "twice a year": "Twice a year", "semiannual": "Twice a year", "quarterly": "Quarterly",
               "monthly": "Monthly", "irregular": "Irregular"}
ACCESS = ("Open registration", "Members only", "Invitation only", "Paid", "Free")
NOT_FOUND = {"", "not found", "not_found", "none", "null", "n/a", "unknown", "not stated"}
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def get(candidate, key, default=None):
    if isinstance(candidate, dict):
        return candidate.get(key, default)
    return getattr(candidate, key, default)


def text(value, limit: int = 2000) -> str | None:
    out = " ".join(str(value if value is not None else "").split())[:limit]
    return None if out.casefold() in NOT_FOUND else out


def items(value) -> list[str] | None:
    raw = value if isinstance(value, (list, tuple)) else str(value or "").split(";")
    out = [t for t in (text(v, 300) for v in raw if not isinstance(v, dict)) if t]
    return list(dict.fromkeys(out)) or None


def day(value) -> str | None:
    out = str(value or "").strip()[:10]
    return out if _DAY.match(out) else None


def one_of(value, allowed) -> str | None:
    wanted = (text(value) or "").casefold()
    return next((a for a in allowed if a.casefold() == wanted), None)


def state_code(cur, value) -> str | None:
    wanted = text(value, 80)
    if not wanted:
        return None
    from writer import washington_dc
    if washington_dc(wanted):
        return "DC"                       # Washington DC: state DC, city "Washington, DC" (migration 017)
    cur.execute("SELECT state_code FROM directory.state WHERE state_code = upper(%s) "
                "OR lower(name) = lower(%s) LIMIT 1", (wanted, wanted))
    row = cur.fetchone()
    return row["state_code"] if row else None


def country(value) -> str | None:
    from writer.review import _full_country             # the writer's own list
    return _full_country(text(value, 80))


def sector_name(cur, candidate, scope: dict) -> str | None:
    """The first active sector the record (or else the request) names."""
    preview = dict(get(candidate, "record_preview") or {})
    codes = [*(get(candidate, "sector_codes") or ()), *(preview.get("sector_codes") or ()),
             *(scope.get("sector_codes") or [])]
    codes = [str(c).upper() for c in codes if c]
    if not codes:
        return None
    cur.execute("SELECT name FROM directory.sector WHERE upper(code) = ANY(%s) AND active "
                "ORDER BY array_position(%s, upper(code)) LIMIT 1", (codes, codes))
    row = cur.fetchone()
    return row["name"] if row else None


def event(cur, candidate, scope: dict) -> tuple[dict, dict, list[tuple]]:
    """An event's columns, the run_item's payload, and the links it asks for."""
    p = dict(get(candidate, "record_preview") or {})
    name = text(p.get("title") or p.get("name") or get(candidate, "title"), 300)
    access = [a for a in (one_of(v, ACCESS) for v in items(p.get("access_type")) or []) if a]
    city = text(p.get("city"), 120)
    location = text(p.get("location"), 300)
    columns = {
        "name": name, "event_type": one_of(p.get("event_type"), EVENT_TYPES),
        "description": text(p.get("description")), "topics": items(p.get("thematic_focus")),
        "start_date": day(p.get("start_date")), "end_date": day(p.get("end_date")),
        "frequency": FREQUENCIES.get((text(p.get("recurring_pattern")) or "").casefold()),
        "venue": location if location and location != city else None, "city": city,
        "state": state_code(cur, p.get("state")), "country": country(p.get("country")),
        "website": text(p.get("website") or get(candidate, "url"), 500),
        "access_type": access or None, "sponsors": items(p.get("sponsoring_orgs")),
    }
    columns = {k: v for k, v in columns.items() if v not in (None, "", [])}
    payload = {"name": name, "url": get(candidate, "url"), "website": columns.get("website"),
               "event_type": columns.get("event_type"), "start_date": columns.get("start_date"),
               "city": city, "state": columns.get("state"), "description": columns.get("description")}
    wanted = [("sponsors", n, False, None) for n in columns.get("sponsors") or []]
    return columns, payload, wanted


def person(cur, candidate, scope: dict) -> tuple[dict, dict, list[tuple]]:
    """A person's columns, the run_item's payload, and the link to their organization."""
    p = dict(get(candidate, "record_preview") or {})
    name = text(p.get("name") or p.get("full_name"), 200)
    columns = {"full_name": name, "title": text(p.get("role") or p.get("title"), 300),
               "organization": text(p.get("affiliation") or p.get("organization"), 300),
               "public_profile_url": text(p.get("public_profile_url") or get(candidate, "url"), 500),
               "topics": items(p.get("research_area"))}
    columns = {k: v for k, v in columns.items() if v not in (None, "", [])}
    payload = {"name": name, "url": get(candidate, "url"), "title": columns.get("title"),
               "organization": columns.get("organization"),
               "public_profile_url": columns.get("public_profile_url")}
    wanted = ([("affiliated with", columns["organization"], True, columns.get("title"))]
              if columns.get("organization") else [])
    return columns, payload, wanted


def links(matcher, wanted: list[tuple]):
    """Links to organizations already in the Directory, and the names left as text."""
    from writer.save import Link

    found, missing = [], []
    for kind, name, outgoing, role in wanted:
        hit = matcher.parent(name)
        if hit.get("actor_id"):
            found.append(Link(type=kind, other_record_id=hit["actor_id"], outgoing=outgoing, role=role))
        else:
            missing.append(name)
    return found, missing


def match(matcher, entity: str, columns: dict) -> dict:
    """Which record it may already be, by the one rule the map and Data Feed use."""
    if entity == "event":
        return matcher.flag("event", matcher.event({"name": columns.get("name"),
                                                     "start_date": columns.get("start_date")}))
    return matcher.flag("person", matcher.person({"name": columns.get("full_name"),
                                                   "affiliation": columns.get("organization")}))


# ---------------------------------------------------------------- Light Pull
def light_pull(cur, columns: dict, *, category_code: str | None, reader, topic_terms=(),
               read_at=None) -> dict:
    """Read a found organization's own pages once, before its card is held (11 Dec 2026).

    Only a field the card leaves empty is filled, with the page it was read on as its
    source, and only in the form its column takes (``writer.boxes.shape_value``); what is
    not found stays empty (rule 7). Returns the card's new columns, the pages to keep as
    sources, and which fields were filled."""
    from datetime import UTC, datetime

    from agents.collection import actor_updates as au
    from agents.collection import directory_updates as du
    from writer.boxes import shape_value
    from writer.save import Source

    read_at = read_at or datetime.now(UTC)
    kinds = du.column_kinds(cur)
    every = [b for b in du.read_fields(category_code) if b == "location" or du.column_of(b)]
    reader.sector_names = du.sector_names(cur)
    reader.other_names = tuple(n for n in columns.get("other_names") or () if n)   # 16 Dec 2026
    wanted = [b for b in every
              if (b == "location" and not (columns.get("city") or columns.get("state")))
              or (b != "location" and columns.get(du.column_of(b)) in (None, "", []))]
    if not wanted:
        return {"columns": columns, "sources": [], "filled": [], "new_sectors": [], "pages": [],
                "error": None}
    read = reader.read(name=columns["name"], website=columns.get("website"),
                       actor_category=category_code or "", category_type="",
                       topic_terms=list(topic_terms), read_at=read_at, fields=wanted,
                       state=str(columns.get("state") or ""))
    out, sources, filled, new_sectors = dict(columns), {}, [], []
    for box in wanted:
        evidence = (getattr(read, "evidence", {}) or {}).get(box) or {}
        if evidence.get("collection_state") != "found" or evidence.get("value") in (None, ""):
            continue
        if box == "location":
            values = {k: v for k, v in du._location_columns(cur, evidence["value"]).items()
                      if not out.get(k)}
        else:
            column = du.column_of(box)
            if column == "other_sectors":
                # A suggested new sector waits with the card; approving it adds it to the
                # list (16 Dec 2026, writer.save.add_sector).
                shaped, suggested = du.sector_choice(evidence["value"], out.get("primary_sector"),
                                                     reader.sector_names)
                known = [n for n in shaped or [] if n not in {s["name"] for s in suggested}]
                shaped = known or None
                if suggested:
                    new_sectors.extend(suggested)
                    filled.append(box)
                    if page := evidence.get("source_url"):
                        sources.setdefault(page, []).append(box)
            else:
                shaped = shape_value(kinds.get(column), evidence["value"])
            values = {column: shaped} if shaped not in (None, "", []) else {}
        if not values:
            continue
        out.update(values)
        filled.append(box)
        page = evidence.get("source_url")
        if page:
            sources.setdefault(page, []).append(box)
    # Its Category Type, when the search page did not settle it (16 Dec 2026: cards reached
    # Review as "Pending Classification"). Chosen from its category's list on the official
    # pages just read, as an update run does (directory_proposals.type_of); none when the
    # pages do not show enough.
    if out.get("category") and not out.get("category_type") and getattr(reader, "client", None):
        from agents.collection import directory_proposals as dp

        org = {"name": out["name"], "category_code": category_code, "category": out["category"],
               "category_type": None}
        typed, _note = dp.type_of(cur, reader.client, org, read)
        if typed:
            out["category_type"] = typed["type_name"]
            if typed.get("category_note"):
                out["classification_note"] = typed["category_note"]
            filled.append("category_type")
            sources.setdefault(typed["source_url"], []).append("category_type")
    return {"columns": out, "filled": list(dict.fromkeys(filled)), "new_sectors": new_sectors,
            "pages": list(getattr(read, "pages", []) or []),
            "error": getattr(read, "error", None),
            "sources": [Source(url=url, supports="Light Pull: " + ", ".join(dict.fromkeys(boxes)))
                        for url, boxes in sources.items()]}
