"""Put the previous hubs back into the new database's hub table (30 Dec 2026).

    # what would happen: everything is written, checked, then rolled back
    .venv/Scripts/python.exe ghus-backend/scripts/new_database/restore_hubs.py OLD.dump
    # the real run
    ... restore_hubs.py OLD.dump --apply --backup C:/Users/Ismail/GHUS-data/backups/<fresh>.dump
    # a local test database instead of the new one
    ... restore_hubs.py OLD.dump --local postgresql://...@127.0.0.1:57432/ghus_v2_hubs_test

The 48 hubs of the original mapping were in the new database until 29 Dec 2026, when they
left with the test sample (load_batches.py --replace-test-data). OLD.dump is a backup of
schema ``directory`` that still holds them (newdb-before-batches-load-20261229T152142).

- Every hub comes back as it was: the same id, name, centre, radius, sectors, narratives,
  status Approved and origin Imported. Every value is read back and compared before the
  commit; one difference undoes everything.
- One thing is completed: a hub in a US state with no country is in the United States, the
  rule the writer applies to every record (writer.save._place, 17 Dec 2026).
- A hub already there (same id or same name) is left alone and listed: a second run adds
  only what is missing.
- Its text for Ask comes back with it, vector included, and is brought up to date for the
  countries completed here (hubs only, free: no call to Voyage).
- Members are not restored: the links named the test sample's organizations, which are gone.
- Made by the agent "Previous hubs restore", with no owner; one line in audit.

The address is COMPASS_NEW_DATABASE_URL and is never printed; the live one is refused.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from psycopg import sql
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
sys.path.insert(1, str(Path(__file__).resolve().parent))

from apply_migrations import FRESH_SECONDS, connect, database_url  # noqa: E402
from src.assemble import _assemble  # noqa: E402
from writer import Who  # noqa: E402
from writer._core import change  # noqa: E402

AGENT = "Previous hubs restore"
REF = "previous_hubs:"
US = "United States"
TABLES = ("record", "hub", "search_doc")


def pg_restore() -> str:
    found = shutil.which("pg_restore") or next(
        (str(p) for p in sorted(Path("C:/Program Files/PostgreSQL").glob("*/bin/pg_restore.exe"), reverse=True)), None)
    if not found:
        raise SystemExit("pg_restore is not installed: the old backup cannot be read.")
    return found


def rows_of(dump: Path, table: str) -> tuple[list[str], str]:
    """The table's columns and its rows, as the backup's own COPY text."""
    text = subprocess.run([pg_restore(), "-a", "-n", "directory", "-t", table, "-f", "-", str(dump)],
                          capture_output=True, check=True).stdout.decode("utf-8").replace("\r\n", "\n")
    found = re.search(rf"^COPY directory\.{table} \((.*?)\) FROM stdin;\n(.*?)^\\\.$", text, re.S | re.M)
    if not found:
        raise SystemExit(f"The backup holds no {table} rows.")
    return [c.strip().strip('"') for c in found[1].split(",")], found[2]


def restore(conn, dump: Path) -> list[str]:
    who, say = Who.named_agent(AGENT), []
    with change(conn, who) as cur:
        for table in TABLES:
            columns, text = rows_of(dump, table)
            cur.execute(sql.SQL("CREATE TEMP TABLE {} (LIKE directory.{}) ON COMMIT DROP").format(
                sql.Identifier(f"old_{table}"), sql.Identifier(table)))
            with cur.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(
                    sql.Identifier(f"old_{table}"), sql.SQL(", ").join(map(sql.Identifier, columns)))) as copy:
                copy.write(text)
        cur.execute("DELETE FROM old_record WHERE record_type <> 'hub' OR status <> 'Approved' "
                    "OR deleted_at IS NOT NULL OR merged_into IS NOT NULL")
        cur.execute("DELETE FROM old_hub WHERE record_id NOT IN (SELECT record_id FROM old_record)")
        cur.execute("SELECT count(*) AS n FROM old_hub")
        in_backup = cur.fetchone()["n"]
        cur.execute("""
            SELECT o.record_id, o.name FROM old_hub o
             WHERE EXISTS (SELECT 1 FROM directory.record r WHERE r.record_id = o.record_id)
                OR EXISTS (SELECT 1 FROM directory.hub h JOIN directory.record r USING (record_id)
                            WHERE r.merged_into IS NULL AND lower(h.name) = lower(o.name)) ORDER BY 2""")
        there = cur.fetchall()
        cur.execute("DELETE FROM old_hub WHERE record_id = ANY(%s)", ([r["record_id"] for r in there],))

        cur.execute("SELECT DISTINCT s FROM old_hub, unnest(coalesce(primary_sectors, '{}') || "
                    "coalesce(secondary_sectors, '{}')) s WHERE s NOT IN (SELECT name FROM directory.sector)")
        unknown = sorted(r["s"] for r in cur.fetchall())
        if unknown:
            raise SystemExit(f"Undone: not on the sector list: {', '.join(unknown)}.")
        cur.execute("UPDATE old_hub SET country = %s WHERE country IS NULL AND state IN "
                    "(SELECT state_code FROM directory.state) RETURNING name", (US,))
        placed = sorted(r["name"] for r in cur.fetchall())

        cur.execute("INSERT INTO directory.record (record_id, record_type, name, status, origin, created_at, "
                    "source_ref) SELECT r.record_id, 'hub', r.name, r.status, r.origin, r.created_at, "
                    "%s || r.record_id FROM old_record r JOIN old_hub h USING (record_id)", (REF,))
        cur.execute("INSERT INTO directory.hub SELECT * FROM old_hub")
        added = cur.rowcount
        cur.execute("INSERT INTO directory.search_doc SELECT d.* FROM old_search_doc d JOIN old_hub USING (record_id) "
                    "ON CONFLICT (record_id) DO NOTHING")
        indexed = cur.rowcount

        cur.execute("(SELECT * FROM old_hub EXCEPT SELECT * FROM directory.hub) LIMIT 5")
        different = [r["name"] for r in cur.fetchall()]
        cur.execute("SELECT count(*) AS n FROM directory.record r JOIN old_hub h USING (record_id) "
                    "WHERE r.name = h.name AND r.status = 'Approved' AND r.origin = 'Imported'")
        if different or cur.fetchone()["n"] != added:
            raise SystemExit(f"Undone: read back different from the backup: {different}")
        cur.execute("SELECT s, count(*) AS n FROM old_hub, unnest(primary_sectors) s GROUP BY 1 ORDER BY 2 DESC, 1")
        sectors = ", ".join(f"{r['s']} {r['n']}" for r in cur.fetchall())
        if added:
            cur.execute("INSERT INTO directory.audit (user_id, user_label, action, detail) VALUES (NULL, %s, %s, %s)",
                        (AGENT, "Previous hubs restored", Jsonb({"added": added, "backup": dump.name})))
        cur.execute("SELECT count(*) AS n FROM directory.hub")
        total = cur.fetchone()["n"]
        cur.execute("SELECT record_id::text, doc_text FROM directory.search_doc")
        held = {r["record_id"]: r["doc_text"] for r in cur.fetchall()}
        cur.execute("SET LOCAL search_path TO directory, extensions, public")
        with conn.cursor(row_factory=tuple_row) as plain:            # assemble reads plain rows
            texts = _assemble(plain, "hub", "Hub")
        if {str(d["entity_id"]) for d in texts} - set(held):
            raise SystemExit("Undone: a hub has no text for Ask.")
        stale = [d for d in texts if held[str(d["entity_id"])] != d["doc_text"]]
        for d in stale:                          # as src.embed.refresh_text does, vector kept
            cur.execute("UPDATE directory.search_doc SET doc_text = %s, doc_tsv = to_tsvector('english', %s), "
                        "indexed_at = now() WHERE record_id = %s", (d["doc_text"], d["doc_text"], d["entity_id"]))
    say += [f"{in_backup} approved hubs in the backup: {added} added, every value equal to the backup.",
            f"By sector: {sectors or 'none'}.", f"Text for Ask restored with its vector: {indexed}; brought up to date: {len(stale)}.",
            f"Country completed (a US state): {len(placed)}."] + [f"  {n}" for n in placed]
    say += [f"Already there, left alone: {len(there)}."] + [f"  {r['name']}" for r in there]
    return say + [f"Hubs in the database now: {total}."]


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dump", type=Path, help="the backup that still holds the hubs")
    ap.add_argument("--local", help="a local ghus_v2_*_test database instead of the new database")
    ap.add_argument("--apply", action="store_true", help="keep the hubs (default: rolled back)")
    ap.add_argument("--backup", type=Path, help="with --apply on the new database: a backup made in the last two hours")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not args.dump.is_file():
        raise SystemExit("The old backup was not found.")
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
            report = restore(conn, args.dump)
    print("RESTORED." if args.apply else "DRY RUN: everything below was tried, then rolled back.")
    print("\n".join(report))


if __name__ == "__main__":
    main()
