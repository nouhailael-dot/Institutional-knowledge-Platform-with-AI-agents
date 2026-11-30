"""Browse — structured, filterable lists of the map's entities.

The Ask tab answers a question; Browse lets you *walk* the data: "show me the
startups in the Bay Area AI Hub".

Reads actors through `actor_read`, the Architecture V2 read view (migrated
6 Oct 2026): the 12-category code is shown by its display name and the state
code by its full name. The API keeps its pre-V2 keys (`actor_type`, `state`,
`verification_status`) so the page did not have to change.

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

from src.db import get_readonly_connection, psycopg_database_url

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
    return None


# --- loaders ---------------------------------------------------------------

def load_actors() -> list[dict]:
    """Every live actor with the fields Browse needs. One read-only query.

    `has_profile` marks the ~28 deeply-profiled actors — those with a
    'why valuable for UM6P' write-up. These are the hand-curated, richest
    records, so Browse lets you filter down to just them."""
    # actor_read is the Architecture V2 read view: it excludes rejected records
    # (the 153 "collection of organizations" placeholders GHUS rejected) and
    # brings the descriptive fields back from actor_fact.
    sql = f"""
        SELECT a.actor_id, a.name,
               -- The word on screen is organization; the reference row keeps its old label.
               replace(coalesce(cd.display_name, a.actor_category), 'Corporate Actor',
                       'Corporate Organization') AS category,
               NULLIF(to_jsonb(a)->>'category_type', '') AS category_type,
               -- Migration 500 drops verification_status, estimated_trl and
               -- renames location_city -> city, state -> state_code, so each is
               -- read through to_jsonb. V2 status is authoritative.
               COALESCE(NULLIF(to_jsonb(a)->>'status', ''),
                        NULLIF(to_jsonb(a)->>'verification_status', '')) AS verification_status,
               NULLIF(to_jsonb(a)->>'source_origin', '') AS source_origin,
               COALESCE(NULLIF(to_jsonb(a)->>'location_city', ''),
                        NULLIF(to_jsonb(a)->>'city', '')) AS location_city,
               coalesce(rs.state_name,
                        NULLIF(to_jsonb(a)->>'state', ''),
                        NULLIF(to_jsonb(a)->>'state_code', '')) AS state,
               a.country,
               a.website, a.description,
               -- Every field the edit form shows (asked for on 27 Oct 2026),
               -- read through to_jsonb so a schema rename never breaks Browse.
               NULLIF(to_jsonb(a)->>'region_code', '') AS region_code,
               rd.display_name AS region,
               NULLIF(to_jsonb(a)->>'primary_technical_focus', '') AS primary_technical_focus,
               NULLIF(to_jsonb(a)->>'technical_approach', '') AS technical_approach,
               NULLIF(to_jsonb(a)->>'current_activities', '') AS current_activities,
               NULLIF(to_jsonb(a)->>'funding_summary', '') AS funding_summary,
               to_jsonb(a)->'alt_names' AS alt_names,
               NULLIF(to_jsonb(ac)->>'ghus_notes', '') AS ghus_notes,
               a.updated_at,
               (pp.why_valuable_for_um6p IS NOT NULL
                AND btrim(pp.why_valuable_for_um6p) <> '') AS has_profile,
               (SELECT string_agg(h.name, '{_HUB_SEP}')
                  FROM hub_actor ha JOIN hub h ON h.hub_id = ha.hub_id
                 WHERE ha.actor_id = a.actor_id) AS hub_names
               __SECTORS__
        FROM actor_read a
        LEFT JOIN actor_category_definition cd ON cd.category_code = a.actor_category
        LEFT JOIN region_state rs ON rs.state_code = a.state_code
        LEFT JOIN partnership_profile pp ON pp.actor_id = a.actor_id
        LEFT JOIN region_definition rd ON rd.region_code = to_jsonb(a)->>'region_code'
        LEFT JOIN actor ac ON ac.actor_id = a.actor_id
        WHERE a.merged_into_actor_id IS NULL
          -- GHUS-rejected records (e.g. collections of organizations) are not on the map.
          AND COALESCE(to_jsonb(a)->>'status', '') <> 'rejected'
        ORDER BY a.name
    """
    out = []
    with _readonly() as conn, conn.cursor() as cur:
        # An organization's own sectors (actor_sector, primary first; 29 Nov 2026).
        # A database without the table reads no sectors, and the hubs' are used.
        cur.execute("SELECT to_regclass('public.actor_sector') IS NOT NULL")
        own_sectors = bool(cur.fetchone()[0])
        cur.execute(sql.replace("__SECTORS__", (
            f", (SELECT string_agg(s.name, '{_HUB_SEP}' ORDER BY x.is_primary DESC, s.name) "
            "FROM actor_sector x JOIN sector s ON s.sector_id = x.sector_id "
            "WHERE x.actor_id = a.actor_id) AS sector_names")
            if own_sectors else ", NULL AS sector_names"))
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            hubs = r["hub_names"].split(_HUB_SEP) if r["hub_names"] else []
            out.append({
                "id": str(r["actor_id"]),
                "name": r["name"],
                # Category display name under the pre-V2 key, so Browse shows
                # guide names rather than codes.
                "actor_type": r["category"],
                "category_type": r["category_type"],
                "verification_status": r["verification_status"],
                "origin": origin_label(r["source_origin"]),
                "city": r["location_city"],
                "state": r["state"],
                "country_raw": r["country"],
                "country": normalize_country(r["country"]),
                "website": r["website"],
                "description": r["description"],
                "has_profile": bool(r["has_profile"]),
                "hubs": hubs,
                "own_sectors": r["sector_names"].split(_HUB_SEP) if r["sector_names"] else [],
                "region": r["region"],
                "primary_technical_focus": r["primary_technical_focus"],
                "technical_approach": r["technical_approach"],
                "current_activities": r["current_activities"],
                "funding_summary": r["funding_summary"],
                "alt_names": ", ".join(r["alt_names"]) if isinstance(r["alt_names"], list) else "",
                "ghus_notes": r["ghus_notes"],
                "updated_at": r["updated_at"].isoformat() if r.get("updated_at") else None,
                "owner": OWNER_NOT_RECORDED,
            })
        # A GHUS edit of a descriptive field (Directory Edit, 10 Nov 2026) is
        # read before the imported value: the newest 'ghus_edit' fact wins.
        cur.execute("""
            SELECT DISTINCT ON (actor_id, fact_key) actor_id::text, fact_key,
                   fact_value #>> '{}' AS value
              FROM actor_fact
             WHERE fact_type = 'ghus_edit' AND topic_id IS NULL AND fact_key = ANY(%s)
             ORDER BY actor_id, fact_key, created_at DESC
        """, (list(GHUS_EDIT_FACT_KEYS),))
        edits: dict[str, dict] = {}
        for actor_id, key, value in cur.fetchall():
            edits.setdefault(actor_id, {})[key] = value
    for item in out:
        item.update(edits.get(item["id"], {}))
    return out


# The descriptive fields an organization keeps in actor_fact; mirrors the
# backend's decisions.DIRECTORY_EDIT_ACTOR_FACTS.
GHUS_EDIT_FACT_KEYS = ("primary_technical_focus", "technical_approach", "current_activities",
                       "funding_summary")


# What a Directory removal records (backend agents/review/admission.py); the
# "Removed" view lists only these, not the placeholders rejected in September.
REMOVED_REASON_PREFIX = "Removed from the Ecosystem Directory"


def load_removed_actors() -> list[dict]:
    """Organizations removed from the Directory with its Delete, newest first,
    with who removed them, when and why (29 Oct 2026). Read-only."""
    sql = """
        SELECT a.actor_id, a.name, coalesce(cd.display_name, a.actor_category) AS category,
               COALESCE(NULLIF(to_jsonb(a)->>'city', ''), NULLIF(to_jsonb(a)->>'location_city', '')) AS city,
               coalesce(rs.state_name, NULLIF(to_jsonb(a)->>'state_code', '')) AS state,
               a.website, a.description, a.source_origin,
               e.decided_by, e.decided_at, e.rejection_reason
        FROM actor a
        JOIN LATERAL (
            SELECT decided_by, decided_at, rejection_reason, reason
              FROM actor_verification_event v
             WHERE v.actor_id = a.actor_id
             ORDER BY v.recorded_at DESC NULLS LAST, v.decided_at DESC NULLS LAST
             LIMIT 1) e ON true
        LEFT JOIN actor_category_definition cd ON cd.category_code = a.actor_category
        LEFT JOIN region_state rs ON rs.state_code = to_jsonb(a)->>'state_code'
        WHERE a.status = 'rejected' AND a.merged_into_actor_id IS NULL
          AND e.reason LIKE %s
        ORDER BY e.decided_at DESC
    """
    out = []
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(sql, (REMOVED_REASON_PREFIX + "%",))
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            out.append({
                "id": str(r["actor_id"]), "name": r["name"], "actor_type": r["category"],
                "city": r["city"], "state": r["state"], "website": r["website"],
                "description": r["description"], "origin": origin_label(r["source_origin"]),
                "status": "removed", "hubs": [], "sectors": [], "owner": OWNER_NOT_RECORDED,
                "removed_by": r["decided_by"], "removed_reason": r["rejection_reason"],
                "removed_at": r["decided_at"].isoformat() if r["decided_at"] else None,
            })
    return out


def load_actor_profile(actor_id: str) -> dict:
    """What an organization's profile adds to the list (29 Oct 2026): the sources
    behind its facts, its latest verification, the events it organizes and its
    sourced relationships. Read-only; unknown ids give empty lists."""
    try:
        actor_id = str(UUID(str(actor_id)))
    except ValueError:
        return {"sources": [], "verification": None, "events": [], "relationships": []}
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute("""
            SELECT s.url, array_agg(DISTINCT f.fact_key ORDER BY f.fact_key), max(s.retrieved_at)
              FROM actor_fact f JOIN source s ON s.source_id = f.source_id
             WHERE f.actor_id = %s::uuid AND s.url IS NOT NULL AND s.url <> ''
             GROUP BY s.url ORDER BY count(*) DESC LIMIT 12""", (actor_id,))
        sources = [{"url": url, "supports": keys or [],
                    "retrieved_at": when.isoformat() if when else None}
                   for url, keys, when in cur.fetchall()]
        cur.execute("""
            SELECT decision, decided_by, decided_at, recorded_at, decision_origin
              FROM actor_verification_event WHERE actor_id = %s::uuid
             ORDER BY recorded_at DESC NULLS LAST LIMIT 1""", (actor_id,))
        row = cur.fetchone()
        verification = None if row is None else {
            "decision": row[0], "decided_by": row[1], "origin": row[4],
            "at": (row[2] or row[3]).isoformat() if (row[2] or row[3]) else None}
        cur.execute("""
            SELECT DISTINCT e.event_id::text, e.name, e.next_date
              FROM event e
              LEFT JOIN entity_edge g ON g.object_type = 'event' AND g.object_id = e.event_id
                   AND g.subject_type = 'actor' AND g.relationship_type = 'organizes'
             WHERE e.host_actor_id = %s::uuid OR g.subject_id = %s::uuid
             ORDER BY e.next_date DESC NULLS LAST LIMIT 20""", (actor_id, actor_id))
        events = [{"id": i, "name": n, "start_date": d.isoformat() if d else None}
                  for i, n, d in cur.fetchall()]
        cur.execute("""
            SELECT g.relationship_type, (g.subject_id = %s::uuid) AS outgoing, o.name
              FROM entity_edge g
              JOIN actor o ON o.actor_id = CASE WHEN g.subject_id = %s::uuid
                                                THEN g.object_id ELSE g.subject_id END
             WHERE g.subject_type = 'actor' AND g.object_type = 'actor'
               AND (g.subject_id = %s::uuid OR g.object_id = %s::uuid)
             LIMIT 30""", (actor_id,) * 4)
        relationships = [{"type": t, "outgoing": bool(out), "name": n} for t, out, n in cur.fetchall()]
        # Where the record first came from (a Phase 1 spreadsheet, an agent run...).
        cur.execute("""
            SELECT s.source_type, s.description FROM actor a JOIN source s ON s.source_id = a.source_id
             WHERE a.actor_id = %s::uuid""", (actor_id,))
        row = cur.fetchone()
        origin_source = {"type": row[0], "description": row[1]} if row else None
    return {"sources": sources, "verification": verification, "events": events,
            "relationships": relationships, "origin_source": origin_source}


# Our own US city list (GHUS, 23 Nov 2026: Directory filters use our lists, not the
# records'): the census places in us_city_coord, by state, the census word dropped
# ("Savannah CDP" -> "Savannah"). Read once per state; the list does not change.
_CITY_SUFFIX = re.compile(
    r"\s+(city and borough|consolidated government|metropolitan government|unified government|"
    r"urban county|city|town|village|borough|municipality|plantation|CDP|comunidad|zona urbana)"
    r"(\s+\(balance\))?$", re.I)
_cities: dict[str, list[str]] = {}


def us_cities(state_code: str) -> list[str]:
    """Every place in our US city list for a two-letter state code, A to Z."""
    code = str(state_code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", code):
        return []
    if code not in _cities:
        with _readonly() as conn, conn.cursor() as cur:
            cur.execute("SELECT place_name FROM us_city_coord WHERE state_code = %s", (code,))
            names = {_CITY_SUFFIX.sub("", r[0]).strip() for r in cur.fetchall()}
        _cities[code] = sorted(n for n in names if n)
    return _cities[code]


def load_hubs() -> list[dict]:
    """Every hub with EVERY column from the hub table (plus a live-actor count).

    Browse shows the full record, so we SELECT * and pass all columns through.
    Array columns (primary_sectors, secondary_sectors) are joined to a string for
    display; everything else is returned as-is."""
    sql = """
        SELECT h.*, t.name AS sector,
               (SELECT count(*) FROM hub_actor ha JOIN actor a
                  ON a.actor_id = ha.actor_id AND a.merged_into_actor_id IS NULL
                 -- A rejected record (an aggregate set aside, 30 Nov 2026) is not a member shown.
                 AND COALESCE(to_jsonb(a)->>'status', '') <> 'rejected'
                 WHERE ha.hub_id = h.hub_id) AS actor_count
        FROM hub h LEFT JOIN {topics} t ON t.topic_id = h.topic_id
        ORDER BY h.name
    """
    out = []
    with _readonly() as conn, conn.cursor() as cur:
        from src.topics import topic_rows
        cur.execute(sql.replace("{topics}", topic_rows(cur)))
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            for k, v in r.items():
                if isinstance(v, list):          # Postgres ARRAY columns
                    r[k] = ", ".join(str(x) for x in v)
                elif isinstance(v, UUID):        # else Arrow renders it as junk
                    r[k] = str(v)
            r["origin"] = origin_label(r.get("source_origin"))
            r["owner"] = OWNER_NOT_RECORDED
            out.append(r)
    return out


def hub_columns() -> list[str]:
    """Ordered column names for the hub table, for laying out the Browse view."""
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute("""SELECT column_name FROM information_schema.columns
                       WHERE table_name = 'hub' ORDER BY ordinal_position""")
        return [r[0] for r in cur.fetchall()]


def load_events() -> list[dict]:
    sql = """
        SELECT e.event_id, e.name, e.event_type, e.location, e.next_date, e.website,
               e.recurring_pattern, e.description, e.record_status,
               NULLIF(to_jsonb(e)->>'start_date', '') AS start_date,
               NULLIF(to_jsonb(e)->>'end_date', '') AS end_date,
               NULLIF(to_jsonb(e)->>'thematic_focus', '') AS thematic_focus,
               NULLIF(to_jsonb(e)->>'expected_attendance', '') AS expected_attendance,
               NULLIF(to_jsonb(e)->>'access_type', '') AS access_type,
               NULLIF(to_jsonb(e)->>'sponsoring_orgs', '') AS sponsoring_orgs,
               NULLIF(to_jsonb(e)->>'source_origin', '') AS source_origin,
               NULLIF(to_jsonb(e)->>'ghus_notes', '') AS ghus_notes,
               host.name AS organizer
        FROM event e
        LEFT JOIN actor_read host ON host.actor_id::text = to_jsonb(e)->>'host_actor_id'
        -- A rejected event leaves the Directory, as a rejected organization or
        -- person does (re-review, 25 Nov 2026).
        WHERE COALESCE(e.record_status, '') <> 'rejected'
        ORDER BY e.name
    """
    out = []
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(sql)
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            out.append({
                "id": str(r["event_id"]),
                "name": r["name"],
                "event_type": r["event_type"],
                "location": r["location"],
                "next_date": r["next_date"],
                "website": r["website"],
                "recurring_pattern": r["recurring_pattern"],
                "description": r["description"],
                "status": r["record_status"],
                "start_date": r["start_date"] or (str(r["next_date"]) if r["next_date"] else None),
                "end_date": r["end_date"],
                "thematic_focus": r["thematic_focus"],
                "expected_attendance": r["expected_attendance"],
                "access_type": r["access_type"],
                "sponsoring_orgs": r["sponsoring_orgs"],
                "organizer": r["organizer"],
                "origin": origin_label(r["source_origin"]),
                "ghus_notes": r["ghus_notes"],
                "owner": OWNER_NOT_RECORDED,
            })
    return out


def load_people() -> list[dict]:
    """Every person in the database who is not rejected, with their current
    organizations (live actors only), those organizations' locations, and topics.

    Read-only. Email and phone are never selected: Browse is a directory, and the
    people-privacy rules keep contact details out of general views."""
    sql = f"""
        SELECT p.person_id, p.full_name, p.title, p.linkedin_url,
               COALESCE(NULLIF(p.record_status, ''), p.verification_status) AS status,
               p.source_origin,
               NULLIF(to_jsonb(p)->>'ghus_notes', '') AS ghus_notes,
               (SELECT string_agg(DISTINCT a.name, '{_HUB_SEP}')
                  FROM actor_person ap JOIN actor_read a ON a.actor_id = ap.actor_id
                 WHERE ap.person_id = p.person_id AND ap.is_current IS NOT FALSE
                   AND a.merged_into_actor_id IS NULL) AS organizations,
               (SELECT string_agg(DISTINCT coalesce(rs.state_name, a.state_code), '{_HUB_SEP}')
                  FROM actor_person ap JOIN actor_read a ON a.actor_id = ap.actor_id
                  LEFT JOIN region_state rs ON rs.state_code = a.state_code
                 WHERE ap.person_id = p.person_id AND ap.is_current IS NOT FALSE
                   AND a.merged_into_actor_id IS NULL) AS states,
               NULL::text AS topics,  -- person_topic was never filled; migration 810 removes it
               -- 820: research area and profile page are columns of person.
               NULLIF(to_jsonb(p)->>'research_area', '') AS research_areas,
               NULLIF(to_jsonb(p)->>'public_profile_url', '') AS profile_url
               {{pending}}
        FROM person p
        WHERE COALESCE(p.record_status, '') <> 'rejected'
          AND COALESCE(p.verification_status, '') <> 'rejected'
        ORDER BY p.full_name
    """
    split = lambda value: value.split(_HUB_SEP) if value else []
    out = []
    with get_readonly_connection() as conn, conn.cursor() as cur:
        # 13 Nov 2026: a person stored before their organization is in the
        # directory keeps its name as a fact; shown, marked, until it is linked.
        cur.execute("SELECT to_regclass('public.person_fact') IS NOT NULL")
        has_facts = bool(cur.fetchone()[0])
        cur.execute(sql.replace("{pending}", (
            ", (SELECT f.fact_value #>> '{}' FROM person_fact f WHERE f.person_id = p.person_id "
            "AND f.fact_key = 'affiliation_not_in_directory' ORDER BY f.created_at DESC LIMIT 1) "
            "AS pending_organization") if has_facts else ", NULL AS pending_organization"))
        cols = [c.name for c in cur.description]
        for row in cur.fetchall():
            r = dict(zip(cols, row))
            pending = str(r.get("pending_organization") or "").strip()
            organizations = split(r["organizations"]) or (
                [f"{pending} (not in the Directory yet)"] if pending else [])
            out.append({
                "id": str(r["person_id"]),
                "name": r["full_name"],
                "title": r["title"],
                "status": r["status"],
                "organizations": organizations,
                "states": split(r["states"]),
                "topics": split(r["topics"]),
                "research_areas": split(r["research_areas"]),
                "profile_url": r["profile_url"] or r["linkedin_url"],
                "ghus_notes": r["ghus_notes"],
                "origin": origin_label(r["source_origin"]),
                "owner": OWNER_NOT_RECORDED,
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
