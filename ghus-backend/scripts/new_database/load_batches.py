"""Load the enriched batches workbook into the new database's organizations (29 Dec 2026).

    # what would happen: everything is written, checked, then rolled back
    .venv/Scripts/python.exe ghus-backend/scripts/new_database/load_batches.py WORKBOOK.xlsx
    # the real load
    ... load_batches.py WORKBOOK.xlsx --apply --backup C:/Users/Ismail/GHUS-data/backups/<file>.dump
    # a local test database instead of the new one
    ... load_batches.py WORKBOOK.xlsx --local postgresql://...@127.0.0.1:57432/ghus_v2_load_test

Not the Data Feed: each row goes straight through the writer (AGENTS.md rule 1), in one
transaction for the whole file, so it is all in or nothing is.

- Which rows: those the workbook's "Readiness" sheet calls Eligible. The others are listed.
- Values: exactly as in the sheet, in each column's own form (a list column gets its ";"
  items, Yes/No becomes true/false). Every value is read back and compared before the
  commit; one difference undoes the load.
- Match Reason and Match Strength stay empty: they explain an AI agent's own find ("Why
  COMPASS Identified This Organization"), and these came from the original mapping.
- Status "Imported", origin "Imported": on the Directory, and not claimed as verified by a
  person. Each record's source_ref (compass_batches:1-5/row-<row>) finds the load again; a
  second run adds only what is missing.
- A row that is, or may be, an organization already in the database is left out and
  listed: nothing there is overwritten or doubled.
- --replace-test-data (the user, 29 Dec 2026: what was there "was just test"): every record
  not from this workbook (organizations, events, people, hubs) is removed first, in the same
  transaction, and listed. Accounts, lists, requests and maps stay. The dry run names them.
  --keep "NAME" keeps one (exact name, repeated for each); --expect-removed N undoes
  everything if another number would go.
- Made by the agent "Compass batches import", with no owner, unless --account names one.
- Sources: the workbook itself, and each address in Source URLs with the fields the
  workbook's "Provenance" sheet says it supports.
- Sectors not on the list yet are added with the definitions below.
- Parent and Operated By links are made by the database (migration 012).

The address is COMPASS_NEW_DATABASE_URL and is never printed; the live one is refused.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from openpyxl import load_workbook
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
sys.path.insert(1, str(Path(__file__).resolve().parent))

from apply_migrations import FRESH_SECONDS, connect, database_url  # noqa: E402
from copy_sample import remove_records  # noqa: E402
from src import same_record  # noqa: E402
from src.datafeed.matching import domain  # noqa: E402
from src.org_fields import organization_columns  # noqa: E402
from writer import Who  # noqa: E402
from writer import save as w  # noqa: E402
from writer._core import change, require_permission  # noqa: E402
from writer.boxes import split_items  # noqa: E402

DATA, READY, PROVENANCE = "Batches 1-5", "Readiness", "Provenance"
IMPORT = "Compass batches import"
NOT_LOADED = ("batch", "status", "db_row")                 # the workbook's own columns
AI_ONLY = ("match_reason", "match_strength")
REF = "compass_batches:1-5/row-"
SECTORS = {
    "Environment": "Protecting and managing air, land, ecosystems and climate, and the science and rules behind it.",
    "Defense": "National defense and security research, technologies and systems.",
    "Space": "Space exploration, spacecraft and satellites, and the science done with them.",
    "Earth Science": "Studying the Earth's atmosphere, oceans, land and climate.",
    "Automotive": "Designing and making vehicles and their systems.",
    "Public Safety": "Emergency response, disaster preparedness and the training of the people who do it.",
}


def read(path: Path) -> tuple[list[dict], dict, dict]:
    """The rows, each row's eligibility, and the fields each page supports, by row."""
    book = load_workbook(path, read_only=True, data_only=True)

    def table(name):
        lines = book[name].iter_rows(values_only=True)
        head = list(next(lines))
        return [dict(zip(head, line)) for line in lines if any(v not in (None, "") for v in line)]

    supports: dict = defaultdict(lambda: defaultdict(list))
    for line in table(PROVENANCE):
        for url in split_items(line["Source URL"]) or []:
            if line["Field"] not in supports[line["Row"]][url]:
                supports[line["Row"]][url].append(line["Field"])
    return table(DATA), {r["Row"]: r for r in table(READY)}, supports


def shaped(kind: str, column: str, value):
    """The sheet's value in the column's form; the words themselves are never changed."""
    text = str(value).strip()
    if column == "source_urls" or kind == "_text":
        return split_items(text)
    if kind == "bool":
        return {"yes": True, "no": False}[text.casefold()]
    if kind in ("int2", "int4"):
        return int(text)
    return text


def columns(row: dict, kinds: dict) -> dict:
    out = {}
    for name, value in row.items():
        if name in NOT_LOADED or name in AI_ONLY or value in (None, ""):
            continue
        if name not in kinds:
            raise SystemExit(f"Row {row['db_row']}: the database has no field {name}.")
        out[name] = shaped(kinds[name], name, value)
    if row.get("website"):
        out["website_domain"] = domain(row["website"]) or None
    return out


def maker(cur, given: str | None, replace: bool) -> Who:
    """The account named, if it may do this; else the import itself."""
    if given is None:
        return Who.named_agent(IMPORT)
    cur.execute("SELECT user_id::text FROM directory.app_user WHERE lower(email) = lower(%s) "
                "OR user_id::text = lower(%s)", (given, given))
    row = cur.fetchone()
    if row is None:
        raise SystemExit("--account names no account.")
    who = Who.person(row["user_id"])
    require_permission(cur, who, "review.decide")
    if replace:
        require_permission(cur, who, "records.delete_permanent")
    return who


def remove_old(cur, who: Who, keep: list[str], expected: int | None) -> list[str]:
    """Every record that is not from this workbook nor kept, removed for good; one line in audit."""
    cur.execute("SELECT record_id, record_type, name, status, origin, created_at::date AS day "
                "FROM directory.record WHERE coalesce(source_ref, '') NOT LIKE %s "
                "ORDER BY record_type, name", (f"{REF}%",))
    old = cur.fetchall()
    for name in keep:
        if sum(r["name"] == name for r in old) != 1:
            raise SystemExit(f"--keep {name}: not exactly one old record has this name.")
    old = [r for r in old if r["name"] not in keep]
    if expected is not None and len(old) != expected:
        raise SystemExit(f"Undone: {len(old)} old records would go, {expected} expected.")
    if not old:
        return ["Old records removed: 0"]
    removed = remove_records(cur, [r["record_id"] for r in old])
    if removed != len(old):
        raise SystemExit(f"Undone: {removed} old records removed, {len(old)} expected.")
    kinds = dict(Counter(r["record_type"] for r in old))
    cur.execute("INSERT INTO directory.audit (user_id, user_label, action, detail) VALUES (%s, %s, %s, %s)",
                (who.user_id, who.agent, "Test data replaced", Jsonb({"removed": kinds, "kept": keep})))
    return [f"Old records kept: {len(keep)}", f"Old records removed: {removed} {kinds}"] + [
        f"  {r['record_type']}: {r['name']} [{r['status']}, {r['origin']}, {r['day']}]" for r in old]


def load(conn, path: Path, given: str | None, replace: bool = False, keep: list[str] = (),
         expected: int | None = None) -> list[str]:
    """Everything, inside the caller's transaction. Returns the report's lines."""
    rows, ready, supports = read(path)
    say = []
    with conn.cursor(row_factory=dict_row) as cur:
        who = maker(cur, given, replace)
        if replace:
            say += remove_old(cur, who, list(keep), expected)
        kinds = organization_columns(cur)
        cur.execute("SELECT r.source_ref, o.record_id::text, o.name, o.other_names, o.website, o.city, "
                    "o.state, o.country, r.status FROM directory.organization o JOIN directory.record r "
                    "USING (record_id) WHERE r.merged_into IS NULL")
        held = cur.fetchall()
    before = {h["source_ref"] for h in held if h["source_ref"]}

    wanted, left, matched, again = [], [], [], 0
    for row in rows:
        state = (ready.get(row["db_row"]) or {}).get("Directory eligibility")
        if state != "Eligible":
            left.append(f"  row {row['db_row']}: {row['name']} ({state or 'not in Readiness'})")
        elif f"{REF}{row['db_row']}" in before:
            again += 1
        else:
            match = same_record.best_match("organization", row, held) if held else None
            if match and match.outcome in (same_record.SAME, same_record.POSSIBLE):
                matched.append(f"  row {row['db_row']}: {row['name']} = {match.target['name']} "
                               f"[{match.target['status']}] ({match.verdict.reason})")
            else:
                wanted.append(row)

    saved, new_sectors = {}, []
    with change(conn, who) as cur:
        cur.execute("SELECT name FROM directory.sector")
        listed = {r["name"] for r in cur.fetchall()}
        used = {r["primary_sector"] for r in wanted if r["primary_sector"]}
        used |= {s for r in wanted for s in split_items(r["other_sectors"]) or []}
        for name in sorted(used - listed):
            if name not in SECTORS:
                raise SystemExit(f"Sector {name} is not on the list and has no definition here.")
            if w.add_sector(cur, name, SECTORS[name])[0] != name:
                raise SystemExit(f"Sector {name} is on the list under a near name: use that one.")
            new_sectors.append(name)
        if wanted:
            cur.execute("INSERT INTO directory.source (title, kind, read_at) VALUES (%s, 'GHUS', now()) "
                        "RETURNING source_id", (path.name,))
            workbook = str(cur.fetchone()["source_id"])
        for row in wanted:
            cols = columns(row, kinds)
            pages = supports.get(row["db_row"], {})
            sources = [w.Source(url=None, source_id=workbook, supports=f"Row {row['db_row']} of the workbook")]
            sources += [w.Source(url=u, supports="; ".join(pages.get(u, [])) or None)
                        for u in dict.fromkeys([*(cols.get("source_urls") or []), *pages])]
            done = w.insert_record(cur, who, w.Card(
                record_type="organization", columns=cols, origin="Imported", sources=sources,
                source_ref=f"{REF}{row['db_row']}"), status="Imported")
            saved[done["record_id"]] = (row, cols)

        # Every value read back and compared with the sheet.
        cur.execute("SELECT o.*, r.status, r.origin FROM directory.organization o JOIN directory.record r "
                    "USING (record_id) WHERE record_id = ANY (%s::uuid[])", (list(saved),))
        wrong, derived, values = [], Counter(), 0
        stored = {str(r["record_id"]): r for r in cur.fetchall()}
        for rid, (row, cols) in saved.items():
            got = stored.get(rid) or {}
            for name in kinds:
                if name in ("record_id", "record_type", "um6p_ocp_status"):
                    continue
                if name in cols:
                    values += name != "website_domain"
                    if got.get(name) != cols[name]:
                        wrong.append(f"row {row['db_row']} {name}")
                elif got.get(name) not in (None, "", [], {}):
                    if name in AI_ONLY:
                        wrong.append(f"row {row['db_row']} {name} should be empty")
                    derived[name] += 1
        if wrong or len(stored) != len(saved):
            raise SystemExit(f"Undone: {len(wrong)} values differ from the sheet: {wrong[:10]}")

        cur.execute("SELECT field, state, count(*) AS n FROM directory.parent_link_check "
                    "WHERE name = ANY (%s) GROUP BY 1, 2 ORDER BY 1, 3 DESC",
                    ([row["name"] for row, _ in saved.values()],))
        links = cur.fetchall()

    say.append(f"{len(rows)} rows: {len(saved)} organizations added with {values} values, all equal to the sheet.")
    if again:
        say.append(f"Already loaded by an earlier run: {again}.")
    say.append(f"Filled by the database's own rules, not in the sheet: {dict(derived) or 'nothing'}.")
    say.append(f"Sectors added to the list: {', '.join(new_sectors) or 'none'}.")
    say += [f"{x['field']}: {x['state']} {x['n']}" for x in links]
    say.append(f"Left out, already or possibly in the database: {len(matched)}")
    say += matched
    say.append(f"Left out, not eligible or not decided: {len(left)}")
    return say + left


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workbook", type=Path)
    ap.add_argument("--account", help="load as this account, its owner (email or id)")
    ap.add_argument("--local", help="a local ghus_v2_*_test database instead of the new database")
    ap.add_argument("--replace-test-data", action="store_true",
                    help="first remove every record that is not from this workbook")
    ap.add_argument("--keep", action="append", default=[], metavar="NAME", help="an old record to keep")
    ap.add_argument("--expect-removed", type=int, metavar="N", help="undo everything unless N old records go")
    ap.add_argument("--apply", action="store_true", help="keep the load (default: rolled back)")
    ap.add_argument("--backup", type=Path, help="with --apply on the new database: a backup made in the last two hours")
    args = ap.parse_args(argv)
    workbook = args.workbook.resolve()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.local:
        parts = urlsplit(args.local)
        if (parts.hostname not in ("127.0.0.1", "localhost", "::1")
                or not re.fullmatch(r"/ghus_v2_[a-z0-9_]*_test", parts.path)):
            raise SystemExit("Refused: --local takes a local ghus_v2_*_test database only.")
        url = args.local
    else:
        url = database_url()
        from dotenv import dotenv_values
        if url == (dotenv_values(REPO / ".env").get("DATABASE_URL") or ""):
            raise SystemExit("Refused: that is the live database's address.")
        if args.apply and not (args.backup and args.backup.is_file() and args.backup.stat().st_size
                               and time.time() - args.backup.stat().st_mtime < FRESH_SECONDS):
            raise SystemExit("--apply needs --backup: a backup file made in the last two hours.")

    with connect(url) as conn:
        if conn.execute("SELECT to_regclass('directory.parent_link_check')").fetchone()[0] is None:
            raise SystemExit("Refused: this is not the new database (or migration 012 is missing).")
        with conn.transaction(force_rollback=not args.apply):
            report = load(conn, workbook, args.account, args.replace_test_data, args.keep, args.expect_removed)
    print("LOADED." if args.apply else "DRY RUN: everything below was tried, then rolled back.")
    print("\n".join(report))


if __name__ == "__main__":
    main()
