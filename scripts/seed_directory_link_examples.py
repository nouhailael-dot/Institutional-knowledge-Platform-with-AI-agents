"""Example records for trying the Ecosystem Directory's linked records (14 Dec 2026).

A made-up university with three units in different sectors and a national lab it
operates, a foundation that funds one unit, an alliance the university belongs to, a
spinout and its investor, four people and three events, all linked to each other. Every
name ends with "(example)". On the Directory they show:

  - the university's page: Linked Ecosystem Intelligence (its units by sector), its
    links (member of, operates), its events and its people
  - a unit's page: its parent, its funder, its spinout, its people and events
  - an event's page: organizer, sponsors (one only typed, with no record), the
    organizations taking part and the speakers
  - a person's page: their organization and their events

Saved through the writer (AGENTS.md rule 1), as the one active account (or the account
given), each record Verified with its decision, origin "Manual". Dry run by default
(AGENTS.md rule 3): it says what it would add; --apply adds it. It adds nothing when the
examples are already there. Remove them later with the Directory's Delete.

    # the local test database
    .venv/bin/python scripts/seed_directory_link_examples.py postgresql://postgres@127.0.0.1:55433/ghus_v2_writer_test [--apply]
    # the new database (NEW_DATABASE_URL in .env, never typed or printed)
    .venv/bin/python scripts/seed_directory_link_examples.py --new-database [--apply]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg

TAG = " (example)"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

UNI = "Sierra Valley University" + TAG
WATER = "Sierra Valley Water Research Center" + TAG
CROPS = "Sierra Valley Crop Science Institute" + TAG
AI_LAB = "Sierra Valley AI for Farming Lab" + TAG
ENERGY = "Coastal Energy National Laboratory" + TAG
FOUNDATION = "Golden State Water Foundation" + TAG
ALLIANCE = "Pacific Agriculture Alliance" + TAG
STARTUP = "ClearDelta Desalination" + TAG
VENTURES = "Valley AgTech Ventures" + TAG

PLACE = {"country": "United States", "state": "CA", "region": "West Coast / Pacific"}

# Organizations, parents first: a unit's Parent Organization (or Operated By) becomes
# its link by the database's own rule (migration 012).
ORGANIZATIONS = [
    {"name": UNI, "category": "University / Academic Institution", "category_type": "Main Institution",
     "city": "Sacramento", "primary_sector": "Agriculture", "other_sectors": ["Water", "AI & Data"],
     "website": "https://sierravalley-university.example.org",
     "description": "A public research university in California's Central Valley, known for farming, "
                    "water and food research."},
    {"name": WATER, "category": "University / Academic Institution", "category_type": "Research Lab / Center",
     "city": "Sacramento", "primary_sector": "Water", "parent_organization": UNI,
     "website": "https://water.sierravalley-university.example.org",
     "description": "Studies groundwater, river flows and water reuse for farms and cities in the valley."},
    {"name": CROPS, "category": "University / Academic Institution", "category_type": "Research Lab / Center",
     "city": "Davis", "primary_sector": "Agriculture", "parent_organization": UNI,
     "website": "https://crops.sierravalley-university.example.org",
     "description": "Breeds and tests drought-tolerant crops and studies soil health."},
    {"name": AI_LAB, "category": "University / Academic Institution", "category_type": "Research Lab / Center",
     "city": "Sacramento", "primary_sector": "AI & Data", "other_sectors": ["Agriculture"],
     "parent_organization": UNI, "website": "https://ai.sierravalley-university.example.org",
     "description": "Builds machine-learning tools that forecast yields and plan irrigation."},
    {"name": ENERGY, "category": "National Laboratory", "category_type": "University-Operated / Affiliated",
     "city": "Fresno", "primary_sector": "Energy", "operated_by": UNI,
     "website": "https://coastal-energy-lab.example.org",
     "description": "A national laboratory for solar, storage and grid research, operated by the university."},
    {"name": FOUNDATION, "category": "Foundation / Nonprofit", "category_type": "Private Foundation",
     "city": "San Francisco", "primary_sector": "Water", "website": "https://gswater-foundation.example.org",
     "description": "Funds research and projects on safe and reliable water in California."},
    {"name": ALLIANCE, "category": "Association / Consortium / Network", "category_type": "Research Consortium",
     "city": "Fresno", "primary_sector": "Agriculture", "website": "https://pacific-ag-alliance.example.org",
     "description": "A network of universities and growers working on farm research in the western states."},
    {"name": STARTUP, "category": "Startup / Emerging Technology Company", "category_type": "University Spinout",
     "city": "Sacramento", "primary_sector": "Water", "website": "https://cleardelta.example.org",
     "description": "Makes small desalination units for brackish groundwater, from the water center's research."},
    {"name": VENTURES, "category": "Investor / Funding Platform", "category_type": "Venture Capital Firm",
     "city": "San Jose", "primary_sector": "Finance & Investment", "website": "https://valley-agtech-ventures.example.org",
     "description": "Invests in early-stage farm, food and water technology companies."},
]

PEOPLE = [
    {"full_name": "Elena Ramirez" + TAG, "title": "Director", "organization": WATER, "state": "CA",
     "sectors": ["Water"]},
    {"full_name": "James Whitaker" + TAG, "title": "Professor of Crop Science", "organization": CROPS,
     "state": "CA", "sectors": ["Agriculture"]},
    # Linked by name only: their organization is typed, with no link (shown linked all the same).
    {"full_name": "Priya Natarajan" + TAG, "title": "Chief Executive Officer", "organization": STARTUP,
     "state": "CA", "sectors": ["Water"]},
    {"full_name": "Marcus Bell" + TAG, "title": "Program Officer", "organization": FOUNDATION, "state": "CA",
     "sectors": ["Water"]},
]

EVENTS = [
    {"name": "Delta Water Forum 2027" + TAG, "event_type": "Forum", "start_date": "2027-04-15",
     "end_date": "2027-04-16", "event_status": "Scheduled", "frequency": "Annual", "event_format": "In person",
     "venue": "Sacramento Convention Center", "city": "Sacramento", "state": "CA", "country": "United States",
     "sectors": ["Water"], "organizers": [WATER],
     "sponsors": [FOUNDATION, "Delta Community Bank"],          # the bank has no record: stays text
     "website": "https://deltawaterforum.example.org",
     "description": "A two-day forum on groundwater, reuse and desalination in the Sacramento delta."},
    {"name": "Valley AgTech Summit 2026" + TAG, "event_type": "Summit", "start_date": "2026-09-22",
     "event_status": "Completed", "frequency": "Annual", "event_format": "Hybrid", "city": "Fresno",
     "state": "CA", "country": "United States", "sectors": ["Agriculture", "AI & Data"],
     "organizers": [ALLIANCE], "sponsors": [VENTURES], "website": "https://valleyagtechsummit.example.org",
     "description": "Growers, researchers and investors on new farm technology."},
    {"name": "AI in Agriculture Workshop" + TAG, "event_type": "Workshop", "start_date": "2027-02-10",
     "event_status": "Scheduled", "frequency": "One-time", "event_format": "Online", "country": "United States",
     "sectors": ["AI & Data", "Agriculture"], "organizers": [UNI],
     "sponsors": [VENTURES],                                    # named as sponsor only, no link
     "description": "A hands-on workshop on yield forecasting and irrigation planning with machine learning."},
]

# The order organizations are saved in: a parent, and the record a link points to,
# before the record that names it.
ORDER = [FOUNDATION, ALLIANCE, VENTURES, UNI, WATER, CROPS, AI_LAB, ENERGY, STARTUP]

# (from, link, to, role): who is linked to whom beyond the parent fields above.
LINKS = [
    (WATER, "funded by", FOUNDATION, None),
    (UNI, "member of", ALLIANCE, None),
    (STARTUP, "spinout of", WATER, None),
    (STARTUP, "portfolio of", VENTURES, None),
    (WATER, "collaborates with", ENERGY, None),
    ("Elena Ramirez" + TAG, "affiliated with", WATER, "Director"),
    ("James Whitaker" + TAG, "affiliated with", CROPS, "Professor of Crop Science"),
    ("Marcus Bell" + TAG, "affiliated with", FOUNDATION, "Program Officer"),
    (WATER, "organizes", "Delta Water Forum 2027" + TAG, None),
    (FOUNDATION, "sponsors", "Delta Water Forum 2027" + TAG, None),
    (STARTUP, "participates in", "Delta Water Forum 2027" + TAG, None),
    ("Elena Ramirez" + TAG, "speaks at", "Delta Water Forum 2027" + TAG, None),
    ("Priya Natarajan" + TAG, "speaks at", "Delta Water Forum 2027" + TAG, None),
    (ALLIANCE, "organizes", "Valley AgTech Summit 2026" + TAG, None),
    (VENTURES, "sponsors", "Valley AgTech Summit 2026" + TAG, None),
    (UNI, "participates in", "Valley AgTech Summit 2026" + TAG, None),
    (AI_LAB, "participates in", "Valley AgTech Summit 2026" + TAG, None),
    ("James Whitaker" + TAG, "participates in", "Valley AgTech Summit 2026" + TAG, None),
    (UNI, "organizes", "AI in Agriculture Workshop" + TAG, None),
]


def database_url(args) -> str:
    """A local test database typed on the line, or the new database from .env. A hosted
    address is never typed (it would stay in the shell's history), and the live database
    is refused."""
    if args.new_database:
        from dotenv import dotenv_values
        settings = dotenv_values(".env")
        url = settings.get("NEW_DATABASE_URL") or ""
        if not url:
            sys.exit("NEW_DATABASE_URL is not set in .env.")
        if url == (settings.get("DATABASE_URL") or ""):
            sys.exit("NEW_DATABASE_URL is the live database's address: refused.")
        return url
    url = args.database_url or ""
    host = urlparse(url).hostname or ""
    if host not in LOCAL_HOSTS or "supabase" in url:
        sys.exit(f"Refused: {host or 'that address'} is not a local test database "
                 "(use --new-database for the new database).")
    return url


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("database_url", nargs="?", help="a local test database")
    ap.add_argument("--new-database", action="store_true", help="the new database, from NEW_DATABASE_URL in .env")
    ap.add_argument("--account", help="the account id to save as (default: the one active account)")
    ap.add_argument("--apply", action="store_true", help="add the examples (default: say what would be added)")
    args = ap.parse_args()
    url = database_url(args)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from writer import Who
    from writer.save import Card, Link, add_record

    total = f"{len(ORGANIZATIONS)} organizations, {len(PEOPLE)} people, {len(EVENTS)} events and their links"
    with psycopg.connect(url, connect_timeout=15) as conn:
        if conn.execute("SELECT count(*) FROM directory.record WHERE name LIKE %s", (f"%{TAG}",)).fetchone()[0]:
            print("The examples are already there: nothing added.")
            return
        accounts = [r[0] for r in conn.execute(
            "SELECT user_id::text FROM directory.app_user WHERE status = 'Active'")]
        account = args.account or (accounts[0] if len(accounts) == 1 else None)
        if account not in accounts:
            sys.exit(f"{len(accounts)} active accounts: give the one to save as with --account.")
        conn.rollback()
        if not args.apply:
            print(f"Dry run: would add {total}, as one account. Run again with --apply to add them.")
            for kind, items, key in (("organization", ORGANIZATIONS, "name"), ("person", PEOPLE, "full_name"),
                                     ("event", EVENTS, "name")):
                for x in items:
                    print(f"  {kind:<13}", x[key])
            return
        who = Who.person(account)
        note = "Example record for trying linked records; to remove later."
        ids: dict[str, str] = {}
        links_of = lambda name: [(a, kind, b, role) for a, kind, b, role in LINKS if name in (a, b)]

        def save(kind: str, name: str, columns: dict, sector: str | None) -> None:
            # Each link once, from whichever of its two records is saved second.
            links = [Link(type=kind_, other_record_id=ids[b if a == name else a], outgoing=(a == name), role=role)
                     for a, kind_, b, role in links_of(name) if (b if a == name else a) in ids]
            done = add_record(conn, who, Card(record_type=kind, columns=columns, origin="Manual",
                                              sector=sector, links=links, note=note))
            ids[name] = done["record_id"]

        for o in sorted(ORGANIZATIONS, key=lambda o: ORDER.index(o["name"])):
            cols = {**PLACE, **{k: v for k, v in o.items() if k != "primary_sector"}}
            save("organization", o["name"], cols, o["primary_sector"])
        for p in PEOPLE:                        # sectors in their own column, on the list
            save("person", p["full_name"], {"country": "United States", **p}, None)
        for e in EVENTS:
            save("event", e["name"], e, None)
        made = conn.execute("SELECT count(*) FROM directory.relationship WHERE from_record_id = ANY (%s::uuid[]) "
                            "OR to_record_id = ANY (%s::uuid[])", (list(ids.values()),) * 2).fetchone()[0]
        conn.commit()
    print(f"Added {total}: {len(ids)} records and {made} links.")

if __name__ == "__main__":
    main()
