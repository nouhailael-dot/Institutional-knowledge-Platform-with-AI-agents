"""Parent links after a load: which Parent Organization and Operated By values became links,
and which did not and why (migration 012, first numbered 011, 8 Dec 2026).

Migration 012 links a unit to its parent by itself as the organizations are written, in any
order. This script only reports, from directory.parent_link_check:
    Linked / Linked by hand
    No organization with this name        - the parent is not in the directory (yet)
    Several organizations with this name  - the same organization mapped twice: merge them
    Names itself
and lists organizations that share a name (they block links until merged).

Run from the repository root:
    .venv/bin/python ghus-backend/scripts/new_database/check_parent_links.py
    .venv/bin/python ghus-backend/scripts/new_database/check_parent_links.py --csv out.csv
    .venv/bin/python ghus-backend/scripts/new_database/check_parent_links.py --relink [--apply]

--relink reruns the rule on every organization (only needed if rows were written with the
database's triggers switched off); it is a dry run, rolled back, unless --apply is given.
The new database is NEW_DATABASE_URL, or the setting named by --target-env.
"""
from __future__ import annotations

import argparse
import collections
import csv
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

import psycopg  # noqa: E402
from dotenv import dotenv_values  # noqa: E402

STATES = ("Linked", "Linked by hand", "No organization with this name",
          "Several organizations with this name", "Names itself")


def report(cur) -> list[dict]:
    cur.execute("""SELECT name, field, value, state, linked_to_name,
                          (SELECT string_agg(r.name || ' (' || r.record_id || ')', '; ')
                             FROM directory.record r WHERE r.record_id = ANY (c.candidates)) AS candidates
                     FROM directory.parent_link_check c
                    ORDER BY state, field, value, name""")
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def same_name(cur) -> list[tuple[str, int]]:
    cur.execute("""SELECT min(o.name), count(*)
                     FROM directory.organization o JOIN directory.record r USING (record_id)
                    WHERE r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected'
                    GROUP BY directory.name_key(o.name) HAVING count(*) > 1
                    ORDER BY 2 DESC, 1""")
    return cur.fetchall()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--csv", help="also write every value and its state to this CSV file")
    ap.add_argument("--relink", action="store_true", help="rerun the rule on every organization")
    ap.add_argument("--apply", action="store_true", help="with --relink: keep the links (default: rolled back)")
    ap.add_argument("--target-env", default="NEW_DATABASE_URL", help="setting holding the new database URL")
    args = ap.parse_args()
    target = os.environ.get(args.target_env) or dotenv_values(ROOT / ".env").get(args.target_env)
    if not target:
        sys.exit(f"{args.target_env} is not set")
    with psycopg.connect(target) as conn, conn.cursor() as cur:
        if not args.relink:
            cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SELECT to_regclass('directory.parent_link_check')")
        if cur.fetchone()[0] is None:
            sys.exit("directory.parent_link_check does not exist: migration 012 is not applied.")
        if args.relink:
            cur.execute("SET LOCAL directory.agent = 'Parent link rule (relink)'")
            cur.execute("""SELECT count(*) FROM (SELECT directory.link_from_fields(record_id)
                                                   FROM directory.organization
                                                  WHERE nullif(btrim(parent_organization), '') IS NOT NULL
                                                     OR nullif(btrim(operated_by), '') IS NOT NULL) x""")
            print(f"Rule rerun on {cur.fetchone()[0]} organizations.")
        rows = report(cur)
        counts = collections.Counter((r["field"], r["state"]) for r in rows)
        for field in ("Parent Organization", "Operated By"):
            print(field)
            for state in STATES:
                if counts[(field, state)]:
                    print(f"  {state:38} {counts[(field, state)]}")
        cur.execute("SELECT count(*), count(DISTINCT to_record_id) FROM directory.relationship "
                    "WHERE type IN ('unit of', 'operated by') AND is_current")
        links, parents = cur.fetchone()
        print(f"Unit links in the directory: {links}, to {parents} parents.")
        missing = collections.Counter(r["value"] for r in rows if r["state"] == STATES[2])
        if missing:
            print("Parents named most often that are not in the directory:")
            for value, n in missing.most_common(15):
                print(f"  {n:3}  {value}")
        twice = same_name(cur)
        if twice:
            print(f"Organizations that share a name ({len(twice)}), to merge:")
            for name, n in twice:
                print(f"  {n}x  {name}")
        if args.csv:
            with open(args.csv, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["name"])
                w.writeheader()
                w.writerows(rows)
            print(f"Written: {args.csv} ({len(rows)} rows)")
        if args.relink and args.apply:
            conn.commit()
            print("Links written.")
        else:
            conn.rollback()
            if args.relink:
                print("Dry run: nothing written.")


if __name__ == "__main__":
    main()
