"""Copies a test sample from the live database into the new one (4 Dec 2026).

TEST DATA ONLY. The real load starts clean from the two spreadsheets (decision of
2 Dec 2026); this sample exists so the pages (Ask, Directory, Explore and Map) can be
checked on the new tables, and is removed with --wipe before the real load.

Run from the repository root:
    .venv/bin/python ghus-backend/scripts/new_database/copy_sample.py            # dry run
    .venv/bin/python ghus-backend/scripts/new_database/copy_sample.py --apply    # writes
    .venv/bin/python ghus-backend/scripts/new_database/copy_sample.py --wipe [--apply]

The live database is only read (DATABASE_URL, read-only session). The new one is
NEW_DATABASE_URL, or the setting named by --target-env. A dry run does every insert inside
one transaction, so the new tables' rules check every value, then rolls it back.

What is copied:
- organizations: every one not from the original mapping (Data Feed, Explore and Map),
  plus original-mapping ones up to --orgs in all, hub members first, spread over the
  categories;
- events: only those not from the original mapping (the 356 original events are to be
  deleted, decided 4 Dec 2026);
- people: all;
- hubs: all, with their members among the copied organizations ('member of hub').
Not copied: rejected or merged records, partnership_profile (dropped 4 Dec 2026).

A record keeps its live id, so --wipe removes exactly the records whose id exists in the
live database. Values the new tables do not accept are left empty, never guessed (rule 7),
and listed in the report.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path = [p for p in sys.path if "ghus-backend" not in p]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

import psycopg  # noqa: E402
from dotenv import dotenv_values  # noqa: E402

from src.db import get_readonly_connection  # noqa: E402

STATUS = {"verified": "Verified", "parked": "Parked", "imported": "Imported",
          "pending": "Pending review", "pending_review": "Pending review"}
ORIGIN = {"imported_phase1": "Imported", "ghus_manual": "Data Feed",
          "ghus_uploaded_doc": "Data Feed", "claude_discovered": "Explore and Map"}
US = {"usa", "us", "u.s.", "u.s.a.", "united states of america", "united states"}
EVENT_TYPES = {"Conference", "Summit", "Workshop", "Forum", "Symposium", "Expo", "Webinar",
               "Hackathon", "Training"}
EVENT_FORMATS = {"In person", "Online", "Hybrid"}
EVENT_STATUS = {"upcoming": "Scheduled", "past": "Completed", "unconfirmed": "Unannounced"}

report: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)


def left_empty(field: str, value) -> None:
    report[field][str(value)[:60]] += 1


def rows(cur, sql, args=()):
    cur.execute(sql, args)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def country(raw):
    if not raw:
        return None
    return "United States" if raw.strip().lower() in US else raw.strip()


class Target:
    """Reference lists of the new database, to translate live codes into its values."""

    def __init__(self, cur):
        self.category = dict(rows_kv(cur, "SELECT code, name FROM directory.category"))
        self.ctype = {(c, code): name for c, code, name in fetch(cur,
                      "SELECT c.code, t.code, t.name FROM directory.category_type t "
                      "JOIN directory.category c ON c.name = t.category")}
        self.state = dict(rows_kv(cur, "SELECT state_code, region FROM directory.state"))
        self.sector = dict(rows_kv(cur, "SELECT code, name FROM directory.sector"))
        self.city = collections.defaultdict(list)
        for cid, st, name in fetch(cur, "SELECT city_id, state_code, lower(name) FROM directory.us_city"):
            self.city[(st, name)].append(cid)

    def city_id(self, city, state):
        if not city or not state:
            return None
        found = self.city.get((state, city.strip().lower()), [])
        if len(found) != 1:
            left_empty("city_id (" + ("not on the city list" if not found else "two places") + ")",
                       f"{city}, {state}")
            return None
        return found[0]

    def state_code(self, code):
        if code and code in self.state:
            return code
        if code:
            left_empty("state", code)
        return None


def fetch(cur, sql, args=()):
    cur.execute(sql, args)
    return cur.fetchall()


def rows_kv(cur, sql):
    return fetch(cur, sql)


def choose_orgs(live, limit):
    orgs = rows(live, """
        SELECT a.*, ac.ghus_notes,
               EXISTS (SELECT 1 FROM hub_actor ha WHERE ha.actor_id = a.actor_id) AS in_hub
          FROM actor_read a JOIN actor ac USING (actor_id)
         WHERE a.merged_into_actor_id IS NULL AND coalesce(a.status, '') <> 'rejected'
         ORDER BY a.name""")
    chosen = [o for o in orgs if o["source_origin"] != "imported_phase1"]
    by_cat = collections.defaultdict(list)
    for o in orgs:
        if o["source_origin"] == "imported_phase1":
            by_cat[o["actor_category"]].append(o)
    for cat in by_cat:
        by_cat[cat].sort(key=lambda o: (not o["in_hub"], o["name"]))
    while len(chosen) < limit and any(by_cat.values()):
        for cat in sorted(by_cat):
            if by_cat[cat] and len(chosen) < limit:
                chosen.append(by_cat[cat].pop(0))
    return chosen


def insert(cur, table, values: dict):
    cols = list(values)
    cur.execute(f"INSERT INTO directory.{table} ({', '.join(cols)}) VALUES "
                f"({', '.join(['%s'] * len(cols))})", [values[c] for c in cols])


def record(cur, rid, kind, name, status, origin, created_at):
    if status not in ("Imported", "Pending review", "Parked", "Verified", "Rejected", "Proposed", "Approved"):
        left_empty("status (set to Pending review)", status)
        status = "Pending review"
    insert(cur, "record", {"record_id": rid, "record_type": kind, "name": name, "status": status,
                           "origin": origin, "created_at": created_at})


def copy(live, new, t: Target, n_orgs: int) -> dict:
    counts = collections.Counter()
    new.execute("SET LOCAL directory.agent = 'Sample copy (test data)'")
    # Organizations
    orgs = choose_orgs(live, n_orgs)
    ids = [o["actor_id"] for o in orgs]
    sectors = collections.defaultdict(list)
    for s in rows(live, """SELECT x.actor_id, s.code, x.is_primary, x.match_reason, x.match_strength
                             FROM actor_sector x JOIN sector s USING (sector_id)
                            WHERE x.actor_id = ANY(%s) ORDER BY x.is_primary DESC, s.code""", (ids,)):
        sectors[s["actor_id"]].append(s)
    for o in orgs:
        cat = t.category.get(o["actor_category"])
        if o["actor_category"] and not cat:
            left_empty("category", o["actor_category"])
        ctype = t.ctype.get((o["actor_category"], o["category_type"])) if o["category_type"] else None
        if o["category_type"] and not ctype:
            left_empty("category_type", f'{o["actor_category"]}/{o["category_type"]}')
        st = t.state_code(o["state_code"])
        names = [t.sector[s["code"]] for s in sectors[o["actor_id"]] if s["code"] in t.sector]
        primary = next((s for s in sectors[o["actor_id"]] if s["is_primary"]), None)
        if len(names) > 3:
            left_empty("other_sectors (beyond two)", o["name"])
        record(new, o["actor_id"], "organization", o["name"],
               STATUS.get(o["status"] or "", o["status"] or "Imported"),
               ORIGIN.get(o["source_origin"] or "", "Imported"), o["created_at"])
        insert(new, "organization", {
            "record_id": o["actor_id"], "name": o["name"], "other_names": o["alt_names"] or None,
            "website": o["website"], "website_domain": o["website_domain"],
            "description": o["description"], "category": cat, "category_type": ctype,
            "classification_note": o["category_note"],
            "primary_sector": names[0] if names else None, "other_sectors": names[1:3] or None,
            "match_reason": primary["match_reason"] if primary else None,
            "match_strength": (primary["match_strength"] or "").title() or None if primary else None,
            "city": o["city"], "state": st, "region": t.state.get(st) if st else None,
            "country": country(o["country"]), "city_id": t.city_id(o["city"], st),
            "is_multi_location": o["is_multi_location"],
            "technical_focus": o["primary_technical_focus"], "technical_approach": o["technical_approach"],
            "current_activities": json.dumps(o["current_activities"]) if o["current_activities"] else None,
            "funding_summary": o["funding_summary"], "ghus_notes": o["ghus_notes"],
        })
        counts["organizations"] += 1
    # Events (not the original-mapping ones)
    for e in rows(live, "SELECT * FROM event WHERE coalesce(source_origin, '') <> 'imported_phase1' ORDER BY name"):
        etype = e["event_type"] if e["event_type"] in EVENT_TYPES else None
        if e["event_type"] and not etype:
            left_empty("event_type", e["event_type"])
        if e["access_type"]:
            left_empty("access_type (free text in live)", e["access_type"])
        fmt = e["event_format"] if e["event_format"] in EVENT_FORMATS else None
        if e["event_format"] and not fmt:
            left_empty("event_format", e["event_format"])
        st = t.state_code(e["state_code"])
        esectors = [t.sector[c] for (c,) in fetch(live, "SELECT s.code FROM event_sector x JOIN sector s "
                    "USING (sector_id) WHERE x.event_id = %s", (e["event_id"],)) if c in t.sector]
        record(new, e["event_id"], "event", e["name"], STATUS.get(e["record_status"] or "", "Imported"),
               ORIGIN.get(e["source_origin"] or "", "Imported"), e["created_at"])
        insert(new, "event", {
            "record_id": e["event_id"], "name": e["name"], "event_type": etype,
            "description": e["description"], "sectors": esectors or None,
            "start_date": e["start_date"], "end_date": e["end_date"],
            "event_status": EVENT_STATUS.get(e["date_status"] or ""), "event_format": fmt,
            "venue": e["venue"], "city": e["city"], "state": st, "country": country(e["country"]),
            "city_id": t.city_id(e["city"], st), "website": e["website"],
            "registration_url": e["registration_url"],
            "organizers": [e["organizer"]] if e["organizer"] else None,
            "sponsors": [e["sponsoring_orgs"]] if e["sponsoring_orgs"] else None,
        })
        counts["events"] += 1
    # People
    for p in rows(live, "SELECT * FROM person ORDER BY full_name"):
        record(new, p["person_id"], "person", p["full_name"],
               STATUS.get(p["record_status"] or "", "Imported"),
               ORIGIN.get(p["source_origin"] or "", "Imported"), p["created_at"])
        insert(new, "person", {
            "record_id": p["person_id"], "full_name": p["full_name"], "title": p["title"],
            "bio": p["bio"], "email": p["email"], "phone": p["tel_num"],
            "linkedin_url": p["linkedin_url"], "public_profile_url": p["public_profile_url"],
            "country": country(p["country_code"]) if p["country_code"] and len(p["country_code"]) > 2 else None,
        })
        counts["people"] += 1
    # Hubs and their members among the copied organizations
    copied = set(ids)
    for h in rows(live, "SELECT * FROM hub ORDER BY name"):
        st = t.state_code(h["center_state_code"])
        record(new, h["hub_id"], "hub", h["name"], "Approved",
               ORIGIN.get(h["source_origin"] or "", "Imported"), h["created_at"])
        insert(new, "hub", {
            "record_id": h["hub_id"], "name": h["name"], "description": h["description"],
            "primary_sectors": [t.sector[c] for c in (h["primary_sectors"] or []) if c in t.sector] or None,
            "secondary_sectors": [t.sector[c] for c in (h["secondary_sectors"] or []) if c in t.sector] or None,
            "city": h["center_city"] or h["primary_city"], "state": st, "country": country(h["country"]),
            "city_id": t.city_id(h["center_city"] or h["primary_city"], st),
            "center_latitude": h["center_latitude"], "center_longitude": h["center_longitude"],
            "radius_miles": h["radius_miles"],
            "official_websites": [h["official_websites"]] if h["official_websites"] else None,
            **{k: h[k] for k in ("composition_narrative", "programs_and_labs_narrative", "talent_narrative",
                                 "research_infrastructure_narrative", "industry_integration_narrative",
                                 "international_engagement_narrative", "strategic_value_summary",
                                 "core_topic_strengths", "upstream_inputs", "downstream_outputs",
                                 "integrated_flow_description", "constraints_summary",
                                 "funding_summary", "cross_hub_themes")},
        })
        counts["hubs"] += 1
        for m in rows(live, "SELECT actor_id, distance_miles FROM hub_actor WHERE hub_id = %s", (h["hub_id"],)):
            if m["actor_id"] in copied:
                insert(new, "relationship", {"from_record_id": m["actor_id"], "type": "member of hub",
                                             "to_record_id": h["hub_id"], "distance_miles": m["distance_miles"]})
                counts["hub members"] += 1
    return counts


def wipe(live, new) -> int:
    """Remove the sample: every record whose id exists in the live database, with
    everything that points to it, its index text and its history (test data too).

    Once migration 004 is applied, its rules refuse exactly this (a record removed
    before its purge date, history removed); the wipe switches them off for its own
    transaction only (session_replication_role = replica, which needs the database
    owner's connection) and nowhere else."""
    ids = [r[0] for r in fetch(live, "SELECT actor_id FROM actor UNION ALL SELECT event_id FROM event "
                               "UNION ALL SELECT person_id FROM person UNION ALL SELECT hub_id FROM hub")]
    if not ids:
        raise RuntimeError("The live database returned no ids: nothing to match the sample by, nothing removed.")
    return remove_records(new, ids)


def remove_records(new, ids: list) -> int:
    """These test records for good, with what points to them and their history. Also used
    by load_batches.py --replace-test-data (29 Dec 2026)."""
    new.execute("SET LOCAL session_replication_role = replica")
    new.execute("DELETE FROM directory.relationship WHERE from_record_id = ANY(%s) OR to_record_id = ANY(%s)",
                (ids, ids))
    for table, column in (("record_source", "record_id"), ("search_doc", "record_id"),
                          ("review_item", "record_id"), ("review_item", "other_record_id"),
                          ("change_log", "record_id"), ("decision", "record_id")):
        new.execute(f"DELETE FROM directory.{table} WHERE {column} = ANY(%s)", (ids,))
    for table in ("organization", "event", "person", "hub"):
        new.execute(f"DELETE FROM directory.{table} WHERE record_id = ANY(%s)", (ids,))
    new.execute("DELETE FROM directory.record WHERE record_id = ANY(%s)", (ids,))
    removed = new.rowcount
    new.execute("SET LOCAL session_replication_role = origin")
    return removed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true", help="write (default: dry run, rolled back)")
    ap.add_argument("--wipe", action="store_true", help="remove the sample instead of copying it")
    ap.add_argument("--orgs", type=int, default=50, help="organizations in all (default 50)")
    ap.add_argument("--target-env", default="NEW_DATABASE_URL", help="setting holding the new database URL")
    args = ap.parse_args()
    target = os.environ.get(args.target_env) or dotenv_values(ROOT / ".env").get(args.target_env)
    if not target:
        sys.exit(f"{args.target_env} is not set")
    with get_readonly_connection() as live_conn, psycopg.connect(target) as new_conn:
        live, new = live_conn.cursor(), new_conn.cursor()
        if args.wipe:
            n = wipe(live, new)
            print(f"Sample records removed: {n}")
        else:
            counts = copy(live, new, Target(new), args.orgs)
            print("Copied:", dict(counts))
            for field, values in sorted(report.items()):
                print(f"Left empty - {field}: {sum(values.values())}  e.g. {list(values)[:4]}")
        if args.apply:
            new_conn.commit()
            print("Written.")
        else:
            new_conn.rollback()
            print("Dry run: nothing written.")


if __name__ == "__main__":
    main()
