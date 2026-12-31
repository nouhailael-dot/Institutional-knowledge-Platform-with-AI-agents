"""Remove for good the records deleted more than 30 days ago (new database). Dry run unless --live.

    python -m scripts.remove_deleted_records                      # what is due, and what would go
    python -m scripts.remove_deleted_records --live --expect 3    # remove them: exactly 3 are due

The platform's server does this every day once GHUS_PURGE_MODE=live is set; this is the same
job by hand (writer/purge.py). The dry run does the work and undoes it, so its numbers are
exact. --live needs --expect with the number the dry run gave, so nothing else goes with them.
Runs on DATABASE_URL with DATABASE_SCHEMA=directory. Prints no address and no person's name.
"""
from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Remove for good the records deleted more than 30 days ago")
    parser.add_argument("--live", action="store_true", help="remove them (default: dry run)")
    parser.add_argument("--expect", type=int, metavar="N", help="with --live: how many are due")
    args = parser.parse_args(argv)
    if args.live and args.expect is None:
        parser.error("--live needs --expect N, the number of records the dry run found")
    from src import db
    if db.DATABASE_SCHEMA != "directory":
        parser.error("this is the new database's job: set DATABASE_SCHEMA=directory (the live platform's is "
                     "agents.review.purge)")
    from writer import purge

    def connect():
        return db.connect_resilient(db.psycopg_database_url(db.DATABASE_URL), connect_timeout=30, autocommit=True)
    report = purge.run(connect, live=args.live, expect=args.expect)
    json.dump(report, sys.stdout, indent=1, default=str)
    sys.stdout.write("\n")
    return 1 if report.get("error") or report["outcomes"].get("error") else 0


if __name__ == "__main__":
    sys.exit(main())
