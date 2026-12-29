"""Try the platform on the NEW database, on this computer only (8 Dec 2026).

    .venv/bin/python -m scripts.run_new_database_local [--port 8040]

- Reads and writes the new project (NEW_DATABASE_URL, schema ``directory``); the
  Directory's buttons save through the writer.
- Nobody signs in: the buttons act as COMPASS_LOCAL_TEST_USER_ID, or, when that is not
  set, as the one Active account in ``directory.app_user``. The decision and change log
  carry that account, as they would after a real sign-in.
- Everything that still writes the LIVE database is switched off for this run: Data
  Feed, Review's admission bridge and paid map research. Those pages are not on the
  new database yet; here they fail or show nothing instead of writing live.
- Monitor and Update (15 Dec 2026) run on the new database, through ghus-backend's
  Python (GHUS_DISCOVERY_PYTHON, default ghus-backend/.venv). Run now is paid.
- Its own map and review files, outside the repository.
- --research (14 Dec 2026): paid map research stays on for this run (Explore and Map's
  Claude web search, within each map's budget). Maps live in the database this run
  points at, so it is for a controlled test; off by default.

The live settings in .env (DATABASE_URL, SUPABASE_*) are not changed: this run
overrides them in its own process only.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_FILES = Path.home() / "compass-db-copies" / "new-database-local"

# Everything that would still write the live database: empty for this run, so the
# .env values are not loaded over them (python-dotenv never replaces a set variable).
SWITCHED_OFF = ("DATAFEED_DATABASE_URL", "REVIEW_ADMISSION_DATABASE_URL",
                "DISCOVERY_REQUESTS_DATABASE_URL", "COPY_DATABASE_URL", "BROWSE_DATABASE_URL",
                "GHUS_ACCOUNTS_DATABASE_URL", "GHUS_ADMISSION_PROJECT_ROOT",
                "GHUS_DISCOVERY_PROJECT_ROOT", "GHUS_AUTH_MODE", "SUPABASE_URL",
                "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_JWT_SECRET")


def _the_one_active_account(url: str) -> str:
    from src.db import connect_resilient     # retried: one slow connection stopped the start
    with connect_resilient(url, connect_timeout=15) as conn:
        rows = conn.execute("SELECT user_id::text FROM directory.app_user "
                            "WHERE status = 'Active' ORDER BY created_at").fetchall()
    if len(rows) != 1:
        raise SystemExit(f"{len(rows)} active accounts in the new database: set "
                         "COMPASS_LOCAL_TEST_USER_ID to the one to act as.")
    return rows[0][0]


def _backend_python(backend: Path) -> str:
    """ghus-backend's own Python when it has one (Mac/Linux or Windows folder), else this
    one: a path that does not exist made every Monitor and Update call fail (29 Dec 2026)."""
    own = (backend / ".venv" / "bin" / "python", backend / ".venv" / "Scripts" / "python.exe")
    return str(next((p for p in own if p.is_file()), sys.executable))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8040)
    parser.add_argument("--research", action="store_true",
                        help="leave paid map research on for this run (a controlled test)")
    args = parser.parse_args()

    from dotenv import dotenv_values
    settings = dotenv_values(ROOT / ".env")
    new_url = (os.environ.get("NEW_DATABASE_URL") or settings.get("NEW_DATABASE_URL")
               or settings.get("COMPASS_NEW_DATABASE_URL"))
    if not new_url:
        raise SystemExit("NEW_DATABASE_URL is not set in .env.")
    if new_url == (settings.get("DATABASE_URL") or ""):
        raise SystemExit("NEW_DATABASE_URL is the same as DATABASE_URL: refusing.")

    for name in SWITCHED_OFF:
        os.environ[name] = ""
    # Monitor and Update (15 Dec 2026): its requests run on the new database since
    # 9-11 Dec, so they are on here too, through ghus-backend's own Python. Run now is
    # paid, within each request's own limit; scheduled runs stay off.
    from scripts.run_hosted_server import _driver_urls
    backend = ROOT / "ghus-backend"
    os.environ["DISCOVERY_REQUESTS_DATABASE_URL"] = _driver_urls(new_url)[0]
    os.environ["GHUS_DISCOVERY_PROJECT_ROOT"] = str(backend)
    os.environ.setdefault("GHUS_DISCOVERY_PYTHON", _backend_python(backend))
    os.environ["DATABASE_URL"] = new_url
    os.environ["DATABASE_SCHEMA"] = "directory"
    os.environ["MAP_RESEARCH_ENABLED"] = "1" if args.research else "false"
    if not os.environ.get("COMPASS_LOCAL_TEST_USER_ID"):     # looked up only when not given
        os.environ["COMPASS_LOCAL_TEST_USER_ID"] = _the_one_active_account(new_url)
    LOCAL_FILES.mkdir(parents=True, exist_ok=True)
    os.environ["MAP_RUN_DB"] = str(LOCAL_FILES / "runs.sqlite3")
    os.environ["REVIEW_STORE_DB"] = str(LOCAL_FILES / "review.sqlite3")
    os.environ["GHUS_DATAFEED_ORIGINALS"] = str(LOCAL_FILES / "originals")

    sys.path.insert(0, str(ROOT))
    print(f"COMPASS on the new database: http://127.0.0.1:{args.port} (local only, "
          "acting as the local test account)", flush=True)
    import uvicorn
    uvicorn.run("backend.app:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
