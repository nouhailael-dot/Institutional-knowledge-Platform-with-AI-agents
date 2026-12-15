"""Fixed data for the Ecosystem Directory eval (15 Dec 2026): docs/evals/directory.md.

    .venv/bin/python -m scripts.seed_eval_directory --rebuild

Rebuilds the local eval database (``ghus_v2_eval_test``, from the new database's
migrations, by scripts/reset_writer_test_database.py), adds the eval account and saves
the eval records through the writer (rule 1), so every run starts from the same data.
Every record's name starts with "Eval ", and the records cover each state a Directory
page has: a parent with a unit, an unlinked parent, no country, no category, a country
outside the US, Pending Review, Parked, records to delete, upcoming, past and undated
events, a linked and a typed person.

Refuses anything but a local ``ghus_v2_*_test`` database: never the new Supabase
project, the live one or the local copy. Hubs are not seeded (the writer makes no hubs).
"""
from __future__ import annotations

import argparse
import json

import psycopg
from psycopg.rows import dict_row

from scripts.reset_writer_test_database import check, main as rebuild
from writer import Who
from writer import save as w

EVAL_URL = "postgresql://postgres@127.0.0.1:55433/ghus_v2_eval_test"
EVAL_USER = "e7a1e7a1-0000-4000-8000-000000000001"   # the eval account; the server acts as it
UNI, CENTER, STARTUP = ("University / Academic Institution", "Research Center / Institute / Laboratory",
                        "Startup / Emerging Technology Company")
SOURCE = [w.Source(url="https://eval.example.org/about", supports="description")]


def org(name, status="Verified", sector="Water", links=(), **cols):
    return ("organization", name, status, sector, list(links), {"name": name, **cols})


# (record type, name, status, sector, links as (type, other name, outgoing, role), columns)
RECORDS = [
    org("Eval Desert Water University", category=UNI, city="Tucson", state="AZ", country="United States",
        website="https://eval-desert.edu", other_names=["EDWU"],
        description="A public university running irrigation and water reuse research in the Sonoran Desert.",
        technical_focus="Drip irrigation; brackish water desalination",
        current_activities="Field trials of subsurface drip irrigation (2026).",
        funding_summary="State water program grant, $3 million (2025).",
        ghus_notes="Met their water center director at the 2026 Water Summit."),
    org("Eval Desert Field Station", sector="Agriculture", category=UNI, city="Maricopa", state="AZ",
        country="United States", description="The university's agricultural field station.",
        links=[("unit of", "Eval Desert Water University", True, None)]),
    org("Eval Irrigation Lab", status="Pending review", category=CENTER, city="Yuma", state="AZ",
        country="United States", parent_organization="Eval Missing Parent University",
        description="A lab whose parent is not in the Directory."),
    org("Eval No Country Startup", status="Pending review", category=STARTUP,
        description="A startup with no country recorded."),
    org("Eval No Category Center", country="United States", state="CA", city="Davis",
        description="A center with no category recorded."),
    org("Eval Casablanca Phosphate Institute", category=CENTER, city="Casablanca", country="Morocco",
        description="A research institute outside the United States."),
    org("Eval Parked Org", status="Parked", category=CENTER, state="TX", city="Austin", country="United States"),
    org("Eval Delete Me One", category=STARTUP, state="CA", city="Fresno", country="United States"),
    org("Eval Delete Me Two", category=STARTUP, state="CA", city="Fresno", country="United States"),
    org("Eval Delete Me Three", category=STARTUP, state="CA", city="Fresno", country="United States"),
    ("event", "Eval Water Summit 2027", "Verified", "Water",
     [("organizes", "Eval Desert Water University", False, None)],
     {"name": "Eval Water Summit 2027", "event_type": "Conference", "start_date": "2027-05-04",
      "end_date": "2027-05-06", "city": "Phoenix", "state": "AZ", "country": "United States",
      "venue": "Phoenix Convention Center", "frequency": "Annual", "website": "https://eval-summit.org",
      "organizers": ["Eval Desert Water University"], "sponsors": ["Eval Unknown Sponsor"],
      "description": "An annual summit on water for farming in the Southwest.", "topics": ["water reuse"]}),
    ("event", "Eval Irrigation Workshop 2025", "Verified", "Agriculture", [],
     {"name": "Eval Irrigation Workshop 2025", "event_type": "Workshop", "start_date": "2025-03-10",
      "city": "Tucson", "state": "AZ", "country": "United States", "frequency": "One-time"}),
    ("event", "Eval Undated Forum", "Pending review", "Water", [],
     {"name": "Eval Undated Forum", "event_type": "Forum", "description": "A forum with no date announced."}),
    ("person", "Eval Ana Ruiz", "Verified", "Water",
     [("affiliated with", "Eval Desert Water University", True, "Director"),
      ("speaks at", "Eval Water Summit 2027", True, None)],
     {"full_name": "Eval Ana Ruiz", "title": "Director, Water Center", "organization": "Eval Desert Water University",
      "city": "Tucson", "state": "AZ", "country": "United States", "topics": ["irrigation", "water reuse"],
      "bio": "Directs the university's water center.", "public_profile_url": "https://eval-desert.edu/people/ana-ruiz"}),
    ("person", "Eval Ben Okoro", "Pending review", "Agriculture", [],
     {"full_name": "Eval Ben Okoro", "title": "Extension Agent", "organization": "Eval Desert Water University",
      "state": "CA", "country": "United States", "topics": ["soil health"]}),
]


def add_account(url: str) -> None:
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("INSERT INTO auth.users (id) VALUES (%s) ON CONFLICT DO NOTHING", (EVAL_USER,))
        conn.execute("INSERT INTO directory.app_user (user_id, email, full_name, role, status) "
                     "VALUES (%s, 'eval@test.invalid', 'Eval Tester', 'admin', 'Active') "
                     "ON CONFLICT (user_id) DO NOTHING", (EVAL_USER,))


def seed(url: str) -> dict[str, str]:
    """Saves the records in order (a link needs its other record first); returns name -> id."""
    who, ids = Who.person(EVAL_USER), {}
    with psycopg.connect(url, row_factory=dict_row) as conn:
        for kind, name, status, sector, links, columns in RECORDS:
            card = w.Card(record_type=kind, columns=columns, origin="Manual", sector=sector,
                          sources=SOURCE, note="Eval data (scripts/seed_eval_directory.py)",
                          links=[w.Link(type=t, other_record_id=ids[other], outgoing=out, role=role)
                                 for t, other, out, role in links])
            ids[name] = w.add_record(conn, who, card, status=status)["record_id"]
    return ids


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=EVAL_URL, help="a local ghus_v2_*_test database")
    parser.add_argument("--rebuild", action="store_true", help="drop and rebuild it first (recommended)")
    args = parser.parse_args(argv)
    check(args.url)                                   # refuses anything but a local test database
    if args.rebuild:
        rebuild([args.url])
    add_account(args.url)
    print(json.dumps(seed(args.url), indent=2))


if __name__ == "__main__":
    main()
