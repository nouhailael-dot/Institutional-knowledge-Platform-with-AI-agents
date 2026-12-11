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
