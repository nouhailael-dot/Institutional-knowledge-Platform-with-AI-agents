"""Rebuild the throwaway local database the new-database tests use (9 Dec 2026).

    .venv/bin/python -m scripts.reset_writer_test_database \\
        postgresql://postgres@127.0.0.1:55433/ghus_v2_writer_test

Drops that database, creates it again with Supabase's two stand-ins (``auth.users``
and the ``extensions`` schema with pgvector) and applies the new database's
migrations 000 onwards from ghus-backend/migrations/proposed/new_database/. The tests
add rows on every run and never remove them (the history rules forbid it), so the
database is rebuilt rather than emptied.

Refuses anything but a local ``ghus_v2_*_test`` database: never the new Supabase
project, the live one or the local copy.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "ghus-backend" / "migrations" / "proposed" / "new_database"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
TEST_NAME = re.compile(r"^ghus_v2_[a-z0-9_]*_test$")


def check(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    name = parts.path.lstrip("/")
    if parts.hostname not in LOCAL_HOSTS or not TEST_NAME.match(name):
        raise SystemExit(f"Refusing: {parts.hostname}/{name} is not a local ghus_v2_*_test database.")
    admin = urlunsplit(parts._replace(path="/postgres"))
    return name, admin


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="the local test database, e.g. postgresql://postgres@127.0.0.1:55433/ghus_v2_writer_test")
    args = parser.parse_args(argv)
    name, admin = check(args.url)
    files = sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql"))
    if not files:
        raise SystemExit(f"No migrations in {MIGRATIONS}.")

    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}" ENCODING \'UTF8\' LC_COLLATE \'C\' LC_CTYPE \'C\' TEMPLATE template0')
    with psycopg.connect(args.url, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA auth")
        conn.execute("CREATE TABLE auth.users (id uuid PRIMARY KEY)")
        conn.execute("CREATE SCHEMA extensions")
        for path in files:
            conn.execute(path.read_text(encoding="utf-8"))
            print(f"applied {path.name}")
    print(f"{name}: rebuilt with {len(files)} migrations.")


if __name__ == "__main__":
    sys.exit(main())
