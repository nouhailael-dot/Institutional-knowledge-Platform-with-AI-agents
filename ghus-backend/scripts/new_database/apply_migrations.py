"""Apply the new database's waiting migrations, in order, each recorded in its ledger
(AGENTS.md rule 2; 11 Dec 2026).

    python ghus-backend/scripts/new_database/apply_migrations.py            # report only
    python ghus-backend/scripts/new_database/apply_migrations.py --apply \\
        --backup C:/Users/Ismail/GHUS-data/backups/newdb-before-010-015-<time>.dump

The connection is COMPASS_NEW_DATABASE_URL (the environment, else the repository's .env);
it is never printed. Without --apply nothing is written: it lists what the ledger holds,
what is waiting, and any applied file that changed since. --apply needs a backup made in
the last two hours, applies the waiting files one by one, writes each one's ledger row
right after it, and stops at the first error (that file's own BEGIN/COMMIT undoes it).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import psycopg

REPO = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO / "ghus-backend" / "migrations" / "proposed" / "new_database"
FRESH_SECONDS = 2 * 3600


def database_url() -> str:
    url = os.environ.get("COMPASS_NEW_DATABASE_URL", "")
    if not url:
        for env in (REPO / ".env", REPO.parent / "GHUS-Shared" / ".env"):
            if env.is_file():
                from dotenv import dotenv_values
                url = dotenv_values(env).get("COMPASS_NEW_DATABASE_URL") or ""
                if url:
                    break
    if not url:
        raise SystemExit("COMPASS_NEW_DATABASE_URL is not set.")
    return url


def connect(url: str) -> psycopg.Connection:
    """The platform's own connection (src/db.py): it gets past a DNS blip and a pooler's
    slow start, where a plain connect times out from this computer (14 Dec 2026)."""
    try:
        sys.path.insert(0, str(REPO))
        from src.db import connect_resilient
    except ImportError:
        return psycopg.connect(url, connect_timeout=30, autocommit=True)
    finally:
        sys.path.remove(str(REPO))
    return connect_resilient(url, connect_timeout=30, autocommit=True)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_sha256(path: Path) -> str:
    """The file's fingerprint without its whole-line comments: what the database ran."""
    lines = path.read_bytes().decode("utf-8").splitlines()
    return hashlib.sha256("\n".join(l for l in lines if not l.strip().startswith("--")).encode()).hexdigest()


# Applied files whose comments were corrected afterwards (14 Dec 2026: 014-016 named the
# wrong rollback file in their header). Ledger fingerprint -> fingerprint of the SQL alone,
# so the report still flags any change to the SQL itself.
COMMENTS_CORRECTED = {
    "014": ("9e92ce9fb023c2005a315f56375f2d72573b336a76a2c72fe383ca7afcc98c4d",
            "11d361529e0f5c76acfb65bea5621adbdb6e084891dbd118913af8a447c503fd"),
    "015": ("999d0a3443d35f714584ed4aadf99647a53cafdc9c46f38c209821140b41b09c",
            "2d577345f0f36ea056a2361e82a00a1b9b0a89c34298ae0062510335feb1dda9"),
    "016": ("9b121168ce06888d802107ae1870a0d5da2271a34e8c2efac32e2f41dcb39d41",
            "21a9c56a6dbf91acfa28bd3273cef0d68e064940cbd7b0333667cc6a743ab82f"),
}


def unchanged(key: str, ledger_sha: str, path: Path) -> bool:
    if ledger_sha == sha256(path):
        return True
    known = COMMENTS_CORRECTED.get(key)
    return bool(known) and known[0] == ledger_sha and known[1] == code_sha256(path)


def plan(conn) -> dict:
    ledger = {r[0]: r[1] for r in conn.execute(
        "SELECT migration_id, source_sha256 FROM directory.migration_ledger")}
    files = sorted(MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql"))
    applied, waiting, changed = [], [], []
    for f in files:
        key = next((k for k in (f.stem, f.stem[:3]) if k in ledger), None)
        if key is None:
            waiting.append(f)
        else:
            applied.append(f.stem)
            if not unchanged(key, ledger[key], f):
                changed.append(f.stem)
    style = "short" if ledger and all(len(k) == 3 for k in ledger) else "full"
    return {"ledger": sorted(ledger), "applied": applied, "waiting": waiting, "changed": changed, "style": style}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--by", default="Ismail Sabbar (platform owner)")
    parser.add_argument("--through", help="apply only up to this number, e.g. 012")
    parser.add_argument("--only", help="apply only this one, e.g. 019; the others keep waiting")
    args = parser.parse_args(argv)
    with connect(database_url()) as conn:
        p = plan(conn)
        waiting = [f for f in p["waiting"] if (not args.through or f.name[:3] <= args.through)
                   and (not args.only or f.name[:3] == args.only)]
        report = {"ledger": p["ledger"], "waiting": [f.name for f in waiting], "changed_since_applied": p["changed"]}
        if not args.apply:
            print(json.dumps({"applied_now": [], **report}, indent=1))
            return 0
        if p["changed"]:
            raise SystemExit(f"Refusing: applied files changed since: {p['changed']}")
        b = args.backup
        if not b or not b.is_file() or b.stat().st_size == 0 or time.time() - b.stat().st_mtime > FRESH_SECONDS:
            raise SystemExit("Refusing: --backup must name a non-empty backup made in the last two hours.")
        done = []
        for f in waiting:
            conn.execute(f.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO directory.migration_ledger (migration_id, source_path, source_sha256, applied_by) "
                         "VALUES (%s, %s, %s, %s)",
                         (f.name[:3] if p["style"] == "short" else f.stem,
                          f.relative_to(REPO).as_posix(), sha256(f), args.by))
            done.append(f.name)
            print(f"applied {f.name}", file=sys.stderr)
        print(json.dumps({"applied_now": done, "backup": b.name, **report}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
