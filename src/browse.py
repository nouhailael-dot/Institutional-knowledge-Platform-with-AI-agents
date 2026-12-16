"""Browse — structured, filterable lists of the map's entities.

The Ask tab answers a question; Browse lets you *walk* the data: "show me the
startups in the Bay Area AI Hub".

Reads the new database (directory schema, 4 Dec 2026): each record's status
and origin from `record`, its data from `organization`, `event`, `person` or
`hub`, links from `relationship`. The API keeps its pre-V2 keys (`actor_type`,
`state`, `verification_status`) so the page did not have to change.

  - We browse the dimensions that are POPULATED: hub membership, category and
    status. Sector is not offered (the sector table is empty); country is an
    optional refinement (country is messy). TRL, Technology and IP, Key
    constraints and Lifecycle role are gone (migration 750, 24 Nov 2026: no agent
    collects them).
  - All filtering happens in memory. The live actor set is <1000 rows, so one
    read-only query + Python filtering is simpler and more robust than building
    WHERE clauses over the inconsistent `country` values.

Pure data, runnable on its own:  python -m src.browse
"""

from uuid import UUID

import os
import re

from src.assemble import _text
from src.db import apply_session_settings, get_readonly_connection, psycopg_database_url

# hub names contain commas, so we join them with a delimiter that can't appear in
# the data and split it back in Python.
_HUB_SEP = "||"

# Friendly, trust-ordered labels for verification_status. Used by the UI and as
# the canonical vocabulary for the Browse trust filter. Order = most to least
# trustworthy, which is also the order we show them in.
VERIFICATION_LABELS = {
    # Architecture V2 status (actor.status); every migrated actor is verified.
    "verified": "✅ Verified",
    "imported": "📥 Imported",
    "parked": "🅿️ Parked",
    "rejected": "⛔ Rejected",
    # Legacy verification_status values, read until the V2 cutover.
    "phase_1": "✅ Verified",
    "needs_review": "🔶 Needs review",
    "ai_inferred": "⚠️ AI-inferred",
    None: "— unset",
}


# Who made a record, in two words: GHUS supplied it (the Phase 1 map, a Data
# Feed spreadsheet or form) or the discovery agent found it.
ORIGIN_LABELS = {
    "claude_discovered": "AI-Mapped",
    "imported_phase1": "Imported", "imported": "Imported",
    "ghus_uploaded_doc": "Imported", "uploaded_document": "Imported",
    "ghus_manual": "Imported",
    # The new database's words (4 Dec 2026); the page still shows its two labels.
    "Explore and Map": "AI-Mapped", "Updating agent": "AI-Mapped",
    "Monitor and Update": "AI-Mapped", "Hub detection": "AI-Mapped",
    "Imported": "Imported", "Data Feed": "Imported", "Manual": "Imported",
}


# Every record has an owner column on the page; there are no accounts yet, so
# it reads "Not recorded" until logins exist (decided 28 Oct 2026).
OWNER_NOT_RECORDED = None


def origin_label(origin: str | None) -> str | None:
    return ORIGIN_LABELS.get(str(origin or "").strip()) if origin else None


def _readonly():
    """Browse's read-only connection.

    BROWSE_DATABASE_URL when an instance names one - the isolated demo does, so
    Browse shows the database that instance writes to - else the platform's own.
    """
    url = os.environ.get("BROWSE_DATABASE_URL")
    if not url:
        return get_readonly_connection()
    from src.db import connect_resilient

    conn = connect_resilient(psycopg_database_url(url), connect_timeout=10,
                             options="-c statement_timeout=8000")
    apply_session_settings(conn, timeout_ms=8000)   # the new tables, and the time limit
    conn.read_only = True
    return conn


def verification_label(status: str | None) -> str:
    """Human label for a raw verification_status (falls back to the raw value)."""
    return VERIFICATION_LABELS.get(status, status or "— unset")


# --- country normalization -------------------------------------------------
# The `country` column is inconsistent (see the data-quality scan): 'USA' vs
# 'United States', US states mislabeled as countries, and free-text leaks. We
# canonicalize on READ for browsing only — the database is never modified.

_US_STATES = {
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
    "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho",
    "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
    "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
    "missouri", "montana", "nebraska", "nevada", "new hampshire", "new jersey",
    "new mexico", "new york", "north carolina", "north dakota", "ohio",
    "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina",
    "south dakota", "tennessee", "texas", "utah", "vermont", "virginia",
    "washington", "west virginia", "wisconsin", "wyoming",
    "district of columbia", "d.c.", "dc", "washington dc", "washington d.c.",
}
_WORD = r"[^\W\d_](?:[^\W\d_]|['’.\-])*"
_COUNTRY_NAME = re.compile(rf"{_WORD}(?:\s{_WORD})*")
# Words that are not a country, though they look like one.
_NOT_A_COUNTRY = {"unknown", "various", "global", "worldwide", "international", "multiple", "none",
                  "not found", "not recorded", "online", "remote", "other", "n/a", "na", "tbd"}
_CLEAN_COUNTRIES = {
    "india", "brazil", "switzerland", "canada", "italy", "united kingdom",
    "france", "austria", "ethiopia", "kenya", "new zealand",
}


def normalize_country(raw: str | None) -> str | None:
    """Best-effort canonical country for browsing. Returns None if we can't tell.

    Not authoritative — a display convenience. Anything US-flavored collapses to
    'USA' (GHUS's one form, 24 Nov 2026); recognizable foreign countries pass through; messy free-text
    that we can't confidently classify returns None (shown as 'Unknown')."""
    if not raw or not raw.strip():
        return None
    low = raw.strip().lower()
    if (low in {"usa", "united states", "united states of america", "u.s.",
                "u.s.a.", "us", "america"}
            or low in _US_STATES
            or low.startswith("usa ")
            or "united states" in low):
        return "USA"
    if low in _CLEAN_COUNTRIES:
        return raw.strip().title() if low != "united kingdom" else "United Kingdom"
    # startswith match for the "India; major operations..." style leaks
    for c in _CLEAN_COUNTRIES:
        if low.startswith(c):
            return c.title() if c != "united kingdom" else "United Kingdom"
    # The new database writes each country in full (15 Dec 2026: "Morocco" read as no
    # country and was listed under USA). A plain country name is kept as written;
    # free text with notes, numbers or several places still reads as unknown.
    text = " ".join(raw.split())
    if (_COUNTRY_NAME.fullmatch(text) and len(text.split()) <= 4 and text[0].isupper()
            and text.casefold() not in _NOT_A_COUNTRY):
        return text
    return None


# --- loaders ---------------------------------------------------------------

def load_actors() -> list[dict]:
    """Every live organization with the fields the Directory shows. One read.

    New database (4 Dec 2026): a record (status, origin) and its organization
    row, which holds what the old tables spread over six joins and the fact
    store: sectors, notes, the descriptive fields and GHUS's own edits. The
    page keeps its old keys (actor_type, verification_status...)."""
    sql = f"""
        SELECT o.*, r.status, r.origin, r.updated_at, s.name AS state_name,
               c.code AS category_code,
               (SELECT string_agg(h.name, '{_HUB_SEP}' ORDER BY h.name)
                  FROM relationship m
                  JOIN hub h ON h.record_id = m.to_record_id
                  JOIN record hr ON hr.record_id = h.record_id
                 WHERE m.from_record_id = o.record_id AND m.type = 'member of hub'
                   AND {_live('hr')}) AS hub_names
        FROM organization o
        JOIN record r ON r.record_id = o.record_id
        LEFT JOIN state s ON s.state_code = o.state
        LEFT JOIN category c ON c.name = o.category
        WHERE {_live('r')}
        ORDER BY r.name
    """
    from src.org_fields import PAGE_KEYS, category_fields, display

    out = []
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(sql)
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            sectors = [s for s in [r["primary_sector"], *(r["other_sectors"] or [])] if s]
            # Every field its category has, in the definitions' order and sections
            # (16 Dec 2026): [column, label, section, text or None].
            details = [[key, label, section, display(r.get(key), key)]
                       for key, label, section in category_fields(r["category_code"], cols)]
            out.append({
                "id": str(r["record_id"]),
                "name": r["name"],
                "actor_type": r["category"],
                "category_type": r["category_type"],
                "verification_status": _status_code(r["status"]),
                "origin": origin_label(r["origin"]), "origin_raw": r["origin"],
                "city": r["city"],
                "state": r["state_name"] or r["state"],
                "country_raw": r["country"],
                "country": normalize_country(r["country"]),
                "website": r["website"],
                "description": r["description"],
                # The partnership profiles were dropped (4 Dec 2026).
                "has_profile": False,
                "hubs": r["hub_names"].split(_HUB_SEP) if r["hub_names"] else [],
                "own_sectors": sectors,
                "primary_sector": r["primary_sector"],
                "region": r["region"],
                "primary_technical_focus": r["technical_focus"],
                "technical_approach": r["technical_approach"],
                "current_activities": display(r["current_activities"], "current_activities"),
                "funding_summary": r["funding_summary"],
                "alt_names": ", ".join(r["other_names"] or []),
                "ghus_notes": r["ghus_notes"],
                "updated_at": r["updated_at"].isoformat() if r.get("updated_at") else None,
                "owner": OWNER_NOT_RECORDED,
                "details": details,
                # A field the page knows by another name keeps that key's value.
                **{key: text for key, _, _, text in details if key not in PAGE_KEYS},
            })
    return out


def _live(alias: str) -> str:
    """A record that is on the Directory: not deleted, not merged, not Rejected."""
    return (f"{alias}.deleted_at IS NULL AND {alias}.merged_into IS NULL "
            f"AND {alias}.status <> 'Rejected'")


def _status_code(status: str | None) -> str | None:
    """The page's status word ('verified', 'parked'...) from the record's ('Verified')."""
    return str(status).strip().lower() if status else None


# Linked records on each page (14 Dec 2026, link, don't copy: sectors document Part 2.9):
# an organization's people and events, a person's organizations and events, an event's
# organizers, sponsors, participants and speakers. Each comes with its id, so its name
# opens its own page; a name typed in a field that matches a record on the Directory
# exactly (case aside) is linked the same way, and one that matches none stays text.
def _links(cur, record_id: str | None = None) -> dict[str, list[dict]]:
    """Current links between two records on the Directory, from each side: for each
    record, {type, outgoing, kind, id, name, role, date}. One record, or all of them."""
    one = "AND (m.from_record_id = %(r)s::uuid OR m.to_record_id = %(r)s::uuid)" if record_id else ""
    cur.execute(f"""
        SELECT m.type, m.role, m.from_record_id::text, fr.record_type, fr.name, fe.start_date,
               m.to_record_id::text, tr.record_type, tr.name, te.start_date
          FROM relationship m
          JOIN record fr ON fr.record_id = m.from_record_id
          JOIN record tr ON tr.record_id = m.to_record_id
          LEFT JOIN event fe ON fe.record_id = fr.record_id
          LEFT JOIN event te ON te.record_id = tr.record_id
         WHERE m.is_current IS NOT FALSE AND {_live('fr')} AND {_live('tr')} {one}""",
                {"r": record_id})
    out: dict[str, list[dict]] = {}
    for kind, role, a, a_type, a_name, a_date, b, b_type, b_name, b_date in cur.fetchall():
        out.setdefault(a, []).append({"type": kind, "outgoing": True, "kind": b_type, "id": b,
                                      "name": b_name, "role": role, "date": b_date})
        out.setdefault(b, []).append({"type": kind, "outgoing": False, "kind": a_type, "id": a,
                                      "name": a_name, "role": role, "date": a_date})
    return out


def _organizations_by_name(cur) -> dict[str, dict]:
    """Organizations on the Directory by their name, case aside: a typed organizer or
    organization is linked only to an exact match, never guessed (rule 7)."""
    cur.execute(f"SELECT r.record_id::text, r.name FROM record r WHERE r.record_type = 'organization' "
                f"AND {_live('r')}")
    found: dict[str, dict] = {}
    for rid, name in cur.fetchall():
        found.setdefault(str(name or "").strip().casefold(), {"id": rid, "name": name})
    return found


def _named(links: list[dict], kind: str, types: tuple[str, ...], outgoing: bool) -> list[dict]:
    """The linked records of one kind, through the given link types, in one direction."""
    seen, out = set(), []
    for x in links:
        if x["kind"] == kind and x["type"] in types and x["outgoing"] == outgoing and x["id"] not in seen:
            seen.add(x["id"])
            out.append({"id": x["id"], "name": x["name"], "role": x["role"],
                        "date": x["date"].isoformat() if x["date"] else None})
    return out


def _with_typed(linked: list[dict], typed: list[str] | None, orgs: dict[str, dict]) -> list[dict]:
    """Linked organizations, then each typed name: linked when an organization has
    exactly that name, else kept as text (no id)."""
    out, ids = list(linked), {x["id"] for x in linked}
    names = {str(x["name"] or "").casefold() for x in linked}
    for name in typed or []:
        name = str(name or "").strip()
        if not name or name.casefold() in names:
            continue
        hit = orgs.get(name.casefold())
        if hit and hit["id"] in ids:
            continue
        out.append({"id": hit["id"] if hit else None, "name": hit["name"] if hit else name})
        names.add(name.casefold())
        if hit:
            ids.add(hit["id"])
    return out


# What a Directory removal records (decision action); the "Removed" view lists
# only these, not records rejected in Review.
REMOVED_REASON_PREFIX = "Remove from directory"


def load_removed_actors() -> list[dict]:
    """Organizations removed from the Directory, newest first, with who removed
    them, when and why. Read-only."""
    sql = """
        SELECT o.record_id, o.name, o.category, o.city, coalesce(s.name, o.state) AS state,
               o.website, o.description, r.origin,
               coalesce(u.full_name, u.email) AS decided_by, d.decided_at, d.reason
        FROM organization o
        JOIN record r ON r.record_id = o.record_id
        JOIN LATERAL (
            SELECT action, by_user_id, decided_at, reason FROM decision d
             WHERE d.record_id = o.record_id
             ORDER BY d.decided_at DESC LIMIT 1) d ON true
        LEFT JOIN app_user u ON u.user_id = d.by_user_id
        LEFT JOIN state s ON s.state_code = o.state
        WHERE r.status = 'Rejected' AND r.merged_into IS NULL AND r.deleted_at IS NULL
          AND d.action = %s
        ORDER BY d.decided_at DESC
    """
    out = []
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(sql, (REMOVED_REASON_PREFIX,))
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            out.append({
                "id": str(r["record_id"]), "name": r["name"], "actor_type": r["category"],
                "city": r["city"], "state": r["state"], "website": r["website"],
                "description": r["description"], "origin": origin_label(r["origin"]), "origin_raw": r["origin"],
                "status": "removed", "hubs": [], "sectors": [], "owner": OWNER_NOT_RECORDED,
                "removed_by": r["decided_by"], "removed_reason": r["reason"],
                "removed_at": r["decided_at"].isoformat() if r["decided_at"] else None,
            })
    return out


_DECISION_WORDS = {"Verify": "verified", "Park": "parked", "Reject": "rejected",
                   "Remove from directory": "rejected", "Restore": "verified"}

# Linked Ecosystem Intelligence (Zahra's sectors document, Part 2.9; meeting of 8 Dec
# 2026): on a parent's page, its units - organizations that are a unit of it, or that it
# operates - in one box per sector each unit works in (its Primary Sector and Other
# Sectors), grouped by category. Names only: each opens the unit's own page, which holds
# its details and links back to the parent. Nothing is copied from the unit.
PARENT_LINKS = ("unit of", "operated by")
NO_SECTOR = "No Sector Yet"
NO_CATEGORY = "No Category Yet"


def sector_boxes(own_primary: str | None, own_other: list[str] | None, units: list[dict],
                 suggested: set[str] | frozenset[str] = frozenset()) -> list[dict]:
    """One box per sector that has units: the parent's Primary Sector first, then its Other
    Sectors, then the units' other sectors A to Z, and units with no sector last. A unit
    with several sectors is listed in each of their boxes. Inside a box, units are grouped
    by category (A to Z) and sorted by name.

    `units`: dicts with id, name, category, category_type, primary_sector, other_sectors and
    link ("unit of" or "operated by"). `suggested`: sector names not approved yet."""
    own_other = [s for s in (own_other or []) if s]
    # A unit linked twice (unit of and operated by) is listed once, as a unit.
    once: dict[str, dict] = {}
    for unit in units:
        if unit["id"] not in once or unit.get("link") == "unit of":
            once[unit["id"]] = unit
    by_sector: dict[str | None, list[dict]] = {}
    for unit in once.values():
        sectors = list(dict.fromkeys(
            s for s in [unit.get("primary_sector"), *(unit.get("other_sectors") or [])] if s))
        for sector in sectors or [None]:
            by_sector.setdefault(sector, []).append(unit)
    rank = {s: i for i, s in enumerate(dict.fromkeys([own_primary, *own_other])) if s}

    def order(sector):
        if sector is None:
            return (2, 0, "")
        return (0, rank[sector], "") if sector in rank else (1, 0, sector.casefold())

    boxes = []
    for sector in sorted(by_sector, key=order):
        groups: dict[str, list[dict]] = {}
        for unit in by_sector[sector]:
            groups.setdefault(unit.get("category") or NO_CATEGORY, []).append(unit)
        boxes.append({
            "sector": sector,
            "label": sector or NO_SECTOR,
            "role": ("Primary Sector" if sector and sector == own_primary
                     else "Other Sector" if sector in own_other else None),
            "suggested": bool(sector and sector in suggested),
            "count": len(by_sector[sector]),
            "groups": [{"category": category,
                        "units": [{"id": u["id"], "name": u["name"],
                                   "category_type": u.get("category_type"),
                                   "link": u.get("link")}
                                  for u in sorted(members, key=lambda u: u["name"].casefold())]}
                       for category, members in sorted(
                           groups.items(),
                           key=lambda kv: (kv[0] == NO_CATEGORY, kv[0].casefold()))],
        })
    return boxes


def _load_sector_boxes(cur, actor_id: str) -> list[dict]:
    """The parent's units, read from current 'unit of' / 'operated by' links to live records."""
    cur.execute(f"""
        SELECT DISTINCT u.record_id::text, u.name, u.category, u.category_type,
               u.primary_sector, u.other_sectors, m.type
          FROM relationship m
          JOIN organization u ON u.record_id = m.from_record_id
          JOIN record ur ON ur.record_id = u.record_id
         WHERE m.to_record_id = %s::uuid AND m.type = ANY(%s) AND m.is_current
           AND {_live('ur')}""", (actor_id, list(PARENT_LINKS)))
    units = [{"id": i, "name": n, "category": c, "category_type": t, "primary_sector": p,
              "other_sectors": list(o or []), "link": link}
             for i, n, c, t, p, o, link in cur.fetchall()]
    if not units:
        return []
    cur.execute("SELECT primary_sector, other_sectors FROM organization WHERE record_id = %s::uuid",
                (actor_id,))
    row = cur.fetchone() or (None, None)
    # Status exists from migration 011 (sector list); before it, every sector counts as approved.
    cur.execute("SELECT name FROM sector s WHERE to_jsonb(s) ->> 'status' = 'Suggested'")
    suggested = {name for (name,) in cur.fetchall()}
    return sector_boxes(row[0], list(row[1] or []), units, suggested)


def load_actor_profile(actor_id: str) -> dict:
    """What an organization's card adds to the list: the sources behind its
    fields, its latest decision, the events it organizes and its links to other
    organizations. Read-only; unknown ids give empty lists."""
    empty = {"sources": [], "verification": None, "events": [], "relationships": [],
             "origin_source": None, "sector_boxes": [], "people": [],
             "events_by_role": {"organizes": [], "sponsors": [], "participates": []}}
    try:
        actor_id = str(UUID(str(actor_id)))
    except ValueError:
        return empty
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT s.url, array_remove(array_agg(DISTINCT x.field_name ORDER BY x.field_name), NULL),
                   max(s.read_at)
              FROM record_source x JOIN source s ON s.source_id = x.source_id
             WHERE x.record_id = %s::uuid AND s.url IS NOT NULL AND s.url <> ''
             GROUP BY s.url ORDER BY count(*) DESC LIMIT 12""", (actor_id,))
        sources = [{"url": url, "supports": keys or [],
                    "retrieved_at": when.isoformat() if when else None}
                   for url, keys, when in cur.fetchall()]
        cur.execute("""
            SELECT d.action, coalesce(u.full_name, u.email), d.decided_at
              FROM decision d LEFT JOIN app_user u ON u.user_id = d.by_user_id
             WHERE d.record_id = %s::uuid ORDER BY d.decided_at DESC LIMIT 1""", (actor_id,))
        row = cur.fetchone()
        verification = None if row is None else {
            "decision": _DECISION_WORDS.get(row[0], str(row[0]).lower()), "decided_by": row[1],
            "origin": None, "at": row[2].isoformat() if row[2] else None}
        # Events it organizes: a link, or its name among the event's organizers.
        cur.execute(f"""
            SELECT DISTINCT e.record_id::text, e.name, e.start_date
              FROM event e JOIN record er ON er.record_id = e.record_id
              JOIN organization o ON o.record_id = %s::uuid
             WHERE {_live('er')}
               AND (EXISTS (SELECT 1 FROM relationship m WHERE m.from_record_id = o.record_id
                              AND m.to_record_id = e.record_id AND m.type = 'organizes')
                    OR o.name = ANY(e.organizers))
             ORDER BY e.start_date DESC NULLS LAST LIMIT 20""", (actor_id,))
        events = [{"id": i, "name": n, "start_date": d.isoformat() if d else None}
                  for i, n, d in cur.fetchall()]
        # Its people and its events by role (14 Dec 2026): linked, or naming it exactly.
        mine = _links(cur, actor_id).get(actor_id, [])
        cur.execute(f"""
            SELECT DISTINCT p.record_id::text, p.full_name, p.title
              FROM person p JOIN record pr ON pr.record_id = p.record_id
              JOIN record o ON o.record_id = %s::uuid
             WHERE {_live('pr')} AND lower(btrim(p.organization)) = lower(btrim(o.name))""", (actor_id,))
        typed_people = [{"id": i, "name": n, "title": t} for i, n, t in cur.fetchall()]
        people = [{"id": x["id"], "name": x["name"], "title": x["role"]}
                  for x in _named(mine, "person", ("affiliated with",), False)]
        people += [p for p in typed_people if p["id"] not in {x["id"] for x in people}]
        people.sort(key=lambda p: str(p["name"] or "").casefold())
        cur.execute(f"""
            SELECT DISTINCT e.record_id::text, e.name, e.start_date
              FROM event e JOIN record er ON er.record_id = e.record_id
              JOIN record o ON o.record_id = %s::uuid
             WHERE {_live('er')} AND lower(o.name) = ANY (SELECT lower(x) FROM unnest(e.sponsors) x)""",
                    (actor_id,))
        typed_sponsored = [{"id": i, "name": n, "date": d.isoformat() if d else None}
                           for i, n, d in cur.fetchall()]
        by_date = lambda xs: sorted(xs, key=lambda x: x.get("date") or "", reverse=True)
        def joined(linked, typed):
            ids = {x["id"] for x in linked}
            return by_date([{"id": x["id"], "name": x["name"], "date": x["date"]} for x in linked]
                           + [x for x in typed if x["id"] not in ids])
        events_by_role = {
            "organizes": joined(_named(mine, "event", ("organizes",), True),
                                [{"id": e["id"], "name": e["name"], "date": e["start_date"]} for e in events]),
            "sponsors": joined(_named(mine, "event", ("sponsors",), True), typed_sponsored),
            "participates": joined(_named(mine, "event", ("participates in",), True), []),
        }
        cur.execute(f"""
            SELECT m.type, (m.from_record_id = %s::uuid) AS outgoing, o.name, o.record_id::text
              FROM relationship m
              JOIN organization o ON o.record_id = CASE WHEN m.from_record_id = %s::uuid
                                                       THEN m.to_record_id ELSE m.from_record_id END
              JOIN record r ON r.record_id = o.record_id
             WHERE (m.from_record_id = %s::uuid OR m.to_record_id = %s::uuid) AND {_live('r')}
             LIMIT 30""", (actor_id,) * 4)
        # The other record's id: its name opens its own page (Part 2.9, link, don't copy).
        relationships = [{"type": t.replace(" ", "_"), "outgoing": bool(out), "name": n, "id": i}
                         for t, out, n, i in cur.fetchall()]
        # A parent named on the record but not linked to one in the Directory (14 Dec 2026):
        # shown as text, with no id, so the page says it and opens nothing. When a parent of
        # that kind is linked, the text is that link, perhaps spelled otherwise: not repeated.
        cur.execute("SELECT parent_organization, operated_by FROM organization WHERE record_id = %s::uuid",
                    (actor_id,))
        row = cur.fetchone() or (None, None)
        for kind, typed in zip(("unit_of", "operated_by"), row):
            typed = " ".join(str(typed or "").split())
            if typed and not any(x["outgoing"] and x["type"] == kind for x in relationships):
                relationships.append({"type": kind, "outgoing": True, "name": typed, "id": None})
        cur.execute("SELECT origin FROM record WHERE record_id = %s::uuid", (actor_id,))
        row = cur.fetchone()
        origin_source = {"type": row[0], "description": None} if row else None
        boxes = _load_sector_boxes(cur, actor_id)
    return {"sources": sources, "verification": verification, "events": events,
            "relationships": relationships, "origin_source": origin_source,
            "sector_boxes": boxes, "people": people, "events_by_role": events_by_role}


# Our own US city list (GHUS, 23 Nov 2026: Directory filters use our lists, not the
# records'): the census places in us_city, by state, the census word already
# dropped there ("Savannah CDP" is "Savannah"). Read once per state.
_cities: dict[str, list[str]] = {}


def us_cities(state_code: str) -> list[str]:
    """Every place in our US city list for a two-letter state code, A to Z."""
    code = str(state_code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", code):
        return []
    if code not in _cities:
        with _readonly() as conn, conn.cursor() as cur:
            cur.execute("SELECT DISTINCT name FROM us_city WHERE state_code = %s", (code,))
            _cities[code] = sorted(r[0] for r in cur.fetchall() if r[0])
    return _cities[code]


# The hub keys the page reads, from the new hub row.
_HUB_KEYS = ("hub_id", "name", "description", "primary_city", "center_city", "state",
             "center_state_code", "region", "country", "sector", "primary_sectors",
             "secondary_sectors", "official_websites", "actor_count", "approved_at",
             "approved_by", "origin", "owner")


def load_hubs() -> list[dict]:
    """Every live hub with all its columns, the names the page uses (hub_id,
    center_city...) and its number of live member organizations."""
    sql = f"""
        SELECT h.*, r.status, r.origin, s.name AS state_name, s.region AS state_region,
               (SELECT count(*) FROM relationship m JOIN record mr ON mr.record_id = m.from_record_id
                 WHERE m.to_record_id = h.record_id AND m.type = 'member of hub'
                   AND {_live('mr')}) AS actor_count,
               (SELECT d.decided_at FROM decision d WHERE d.record_id = h.record_id
                   AND d.action = 'Approve hub' ORDER BY d.decided_at DESC LIMIT 1) AS approved_at,
               (SELECT coalesce(u.full_name, u.email) FROM decision d
                  LEFT JOIN app_user u ON u.user_id = d.by_user_id
                 WHERE d.record_id = h.record_id AND d.action = 'Approve hub'
                 ORDER BY d.decided_at DESC LIMIT 1) AS approved_by
        FROM hub h
        JOIN record r ON r.record_id = h.record_id
        LEFT JOIN state s ON s.state_code = h.state
        WHERE {_live('r')}
        ORDER BY r.name
    """
    out = []
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(sql)
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            sectors = r.get("primary_sectors") or []
            hub = {k: v for k, v in r.items() if k not in ("record_id", "record_type")}
            for k, v in hub.items():
                if isinstance(v, list):          # Postgres ARRAY columns
                    hub[k] = ", ".join(str(x) for x in v)
                elif isinstance(v, UUID):
                    hub[k] = str(v)
            hub.update({
                "hub_id": str(r["record_id"]), "primary_city": r["city"], "center_city": r["city"],
                "center_state_code": r["state"], "state": r["state_name"] or r["state"],
                "region": r["state_region"], "sector": sectors[0] if sectors else None,
                # The page knows Verified, not Approved: an approved hub shows as Verified,
                # as the Phase 1 hubs did.
                "status": "verified" if r["status"] == "Approved" else _status_code(r["status"]),
                "origin": origin_label(r["origin"]), "origin_raw": r["origin"], "owner": OWNER_NOT_RECORDED,
            })
            out.append(hub)
    return out


def hub_columns() -> list[str]:
    """Ordered column names for the hub view: the page's names, then the hub table's."""
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute("""SELECT column_name FROM information_schema.columns
                       WHERE table_schema = current_schema() AND table_name = 'hub'
                       ORDER BY ordinal_position""")
        table = [r[0] for r in cur.fetchall() if r[0] not in ("record_id", "record_type")]
    return list(dict.fromkeys([*_HUB_KEYS, *table]))


_DATE_STATUS = {"Scheduled": "upcoming", "Completed": "past", "Unannounced": "unconfirmed"}


def load_events() -> list[dict]:
    """Every live event, with the page's keys and the new event fields."""
    sql = f"""
        SELECT e.*, r.status, r.origin, s.name AS state_name
        FROM event e
        JOIN record r ON r.record_id = e.record_id
        LEFT JOIN state s ON s.state_code = e.state
        WHERE {_live('r')}
        ORDER BY r.name
    """
    out = []
    join = lambda v: "; ".join(v) if v else None
    with _readonly() as conn, conn.cursor() as cur:
        links, orgs = _links(cur), _organizations_by_name(cur)
        cur.execute(sql)
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            mine = links.get(str(r["record_id"]), [])
            # The country in the Directory's one form ("USA", as the lists write it; 15 Dec 2026).
            country = normalize_country(r["country"]) or r["country"]
            place = ", ".join(p for p in (r["venue"], r["city"], r["state"], country) if p)
            out.append({
                "id": str(r["record_id"]),
                "name": r["name"],
                "event_type": r["event_type"],
                "location": place or None,
                "next_date": r["start_date"],
                "website": r["website"],
                "recurring_pattern": r["frequency"],
                "description": r["description"],
                "status": _status_code(r["status"]),
                "start_date": r["start_date"].isoformat() if r["start_date"] else None,
                "end_date": r["end_date"].isoformat() if r["end_date"] else None,
                "thematic_focus": join(r["topics"]),
                "expected_attendance": _text(r["attendance"]) or None,
                "access_type": join(r["access_type"]),
                "sponsoring_orgs": join(r["sponsors"]),
                "organizer": join(r["organizers"]),
                "origin": origin_label(r["origin"]), "origin_raw": r["origin"],
                "ghus_notes": r.get("ghus_notes"),                 # migration 015
                "owner": OWNER_NOT_RECORDED,
                # New event fields (field definitions, 3 Dec 2026).
                "event_status": r["event_status"],
                "date_status": _DATE_STATUS.get(r["event_status"] or ""),
                "event_format": r["event_format"],
                "venue": r["venue"], "city": r["city"], "state": r["state_name"] or r["state"],
                "country": r["country"], "registration_url": r["registration_url"],
                "audience": r["audience"], "sectors": r["sectors"] or [],
                # Linked records (14 Dec 2026): each opens its own page.
                "organizer_links": _with_typed(_named(mine, "organization", ("organizes",), False),
                                               r["organizers"], orgs),
                "sponsor_links": _with_typed(_named(mine, "organization", ("sponsors",), False),
                                             r["sponsors"], orgs),
                "participant_links": _named(mine, "organization", ("participates in",), False),
                "people_links": [{**x, "role": x["role"] or ("Speaker" if t == "speaks at" else None)}
                                 for t in ("speaks at", "participates in")
                                 for x in _named(mine, "person", (t,), False)],
            })
    return out


def load_people() -> list[dict]:
    """Every live person: their organization, place, sectors and topics.

    Read-only. Email and phone are never selected: the Directory is a directory,
    and the people-privacy rules keep contact details out of general views."""
    sql = f"""
        SELECT p.record_id, p.full_name, p.title, p.organization, p.city, p.state, s.name AS state_name,
               p.sectors, p.topics, p.public_profile_url, p.linkedin_url, r.status, r.origin,
               to_jsonb(p)->>'ghus_notes' AS ghus_notes,         -- migration 015; empty before it
               (SELECT array_agg(o.name ORDER BY o.name) FROM relationship m
                  JOIN organization o ON o.record_id = m.to_record_id
                  JOIN record orr ON orr.record_id = o.record_id
                 WHERE m.from_record_id = p.record_id AND m.type = 'affiliated with'
                   AND m.is_current AND {_live('orr')}) AS linked_organizations
        FROM person p
        JOIN record r ON r.record_id = p.record_id
        LEFT JOIN state s ON s.state_code = p.state
        WHERE {_live('r')}
        ORDER BY r.name
    """
    out = []
    with _readonly() as conn, conn.cursor() as cur:
        links, orgs = _links(cur), _organizations_by_name(cur)
        cur.execute(sql)
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            mine = links.get(str(r["record_id"]), [])
            organizations = list(r["linked_organizations"] or [])
            if r["organization"] and r["organization"] not in organizations:
                organizations.append(r["organization"])
            out.append({
                "id": str(r["record_id"]),
                "name": r["full_name"],
                "title": r["title"],
                "status": _status_code(r["status"]),
                "organizations": organizations,
                "states": [r["state_name"] or r["state"]] if r["state"] else [],
                "city": r["city"],
                # The page's names (15 Dec 2026: they were swapped): "topics" are the person's
                # sectors (Sector filter and tags), "research_areas" their topics (Expertise).
                "topics": list(r["sectors"] or []),
                "research_areas": list(r["topics"] or []),
                "profile_url": r["public_profile_url"] or r["linkedin_url"],
                "ghus_notes": r["ghus_notes"],
                "origin": origin_label(r["origin"]), "origin_raw": r["origin"],
                "owner": OWNER_NOT_RECORDED,
                # Linked records (14 Dec 2026): each opens its own page.
                "organization_links": _with_typed(
                    _named(mine, "organization", ("affiliated with",), True),
                    [r["organization"]] if r["organization"] else [], orgs),
                "event_links": [{**x, "role": "Speaker" if t == "speaks at" else "Takes part"}
                                for t in ("speaks at", "participates in")
                                for x in _named(mine, "event", (t,), True)],
            })
    return out


def people_filter_options(people: list[dict]) -> dict:
    """Dropdown values for the People filters, each sorted."""
    pick = lambda key: sorted({v for p in people for v in p[key] if v})
    return {"organizations": pick("organizations"), "states": pick("states"),
            "topics": pick("topics")}


def filter_people(people: list[dict], *, organization: str | None = None,
                  state: str | None = None, topic: str | None = None,
                  text: str | None = None) -> list[dict]:
    """Organization/state/topic are exact values from the dropdowns; `text` is a
    case-insensitive match on name, title, topics and research areas."""
    result = people
    if organization:
        result = [p for p in result if organization in p["organizations"]]
    if state:
        result = [p for p in result if state in p["states"]]
    if topic:
        result = [p for p in result if topic in p["topics"]]
    if text:
        needle = text.strip().lower()
        result = [p for p in result if needle in " ".join(
            [p["name"] or "", p["title"] or "", *p["topics"], *p["research_areas"]]).lower()]
    return result


# --- filtering (pure, in memory) -------------------------------------------

def filter_actors(actors: list[dict], *, hub: str | None = None,
                  types: list[str] | None = None,
                  country: str | None = None,
                  state: str | None = None,
                  profiled_only: bool = False,
                  text: str | None = None) -> list[dict]:
    """Apply the Browse filters. Any arg left None/empty/False is ignored.

    `hub`/`country`/`state` are exact matches on values the UI got from this same
    data, so no fuzzy logic is needed. `profiled_only` keeps only the deeply-profiled actors. `text` is a
    case-insensitive name/description substring."""
    result = actors
    if hub:
        result = [a for a in result if hub in a["hubs"]]
    if types:
        result = [
            a for a in result
            if (a.get("actor_category") or a.get("actor_type")) in types
        ]
    if country:
        result = [a for a in result if a["country"] == country]
    if state:
        result = [a for a in result if a["state"] == state]
    if profiled_only:
        result = [a for a in result if a["has_profile"]]
    if text:
        t = text.strip().lower()
        result = [a for a in result
                  if t in (a["name"] or "").lower()
                  or t in (a["description"] or "").lower()]
    return result


def filter_events(events: list[dict], *, location: str | None = None,
                  date_from=None, date_to=None) -> list[dict]:
    """Filter events by a location substring and/or a next_date range.

    `location` is a case-insensitive substring (the location column is free text,
    e.g. 'New York, USA' vs 'New York City, New York, USA', so a substring match
    is what catches all variants). When a date bound is given, events with no
    next_date are dropped — they can't fall inside a range."""
    result = events
    if location:
        loc = location.strip().lower()
        result = [e for e in result if loc in (e["location"] or "").lower()]
    if date_from:
        result = [e for e in result
                  if e["next_date"] is not None and e["next_date"] >= date_from]
    if date_to:
        result = [e for e in result
                  if e["next_date"] is not None and e["next_date"] <= date_to]
    return result


def event_date_bounds(events: list[dict]):
    """(earliest, latest) next_date across events, or (None, None) if none set."""
    dates = [e["next_date"] for e in events if e["next_date"] is not None]
    return (min(dates), max(dates)) if dates else (None, None)


def actor_filter_options(actors: list[dict]) -> dict:
    """The distinct values to populate the Browse dropdowns, each sorted.

    Types are ordered by frequency (most common first); hubs, countries and
    states alphabetically."""
    type_counts: dict[str, int] = {}
    hubs: set[str] = set()
    countries: set[str] = set()
    states: set[str] = set()
    for a in actors:
        category = a.get("actor_category") or a.get("actor_type")
        if category:
            type_counts[category] = type_counts.get(category, 0) + 1
        hubs.update(a["hubs"])
        if a["country"]:
            countries.add(a["country"])
        if a["state"] and a["state"].strip():
            states.add(a["state"].strip())
    types = sorted(type_counts, key=lambda t: (-type_counts[t], t))
    return {
        "types": types,
        "hubs": sorted(hubs),
        "countries": sorted(countries),
        "states": sorted(states),
    }


if __name__ == "__main__":
    actors = load_actors()
    opts = actor_filter_options(actors)
    print(f"Loaded {len(actors)} live actors, {len(load_hubs())} hubs, "
          f"{len(load_events())} events.")
    print(f"Actor types: {len(opts['types'])}  ·  hubs: {len(opts['hubs'])}  ·  "
          f"countries: {opts['countries']}")
    # Spot-check a few filter combos.
    startups = filter_actors(actors, types=["Startup / Emerging Technology Company"])
    print(f"\nStartups: {len(startups)} (first 3: "
          f"{[a['name'] for a in startups[:3]]})")
    profiled = filter_actors(actors, profiled_only=True)
    print(f"Deeply-profiled actors: {len(profiled)}")
    print(f"States available: {len(opts['states'])}")

    events = load_events()
    lo, hi = event_date_bounds(events)
    ny = filter_events(events, location="new york")
    dated = filter_events(events, date_from=lo, date_to=hi)
    print(f"\nEvents in 'new york': {len(ny)}  ·  date range {lo}..{hi}  ·  "
          f"with a date in range: {len(dated)}")
