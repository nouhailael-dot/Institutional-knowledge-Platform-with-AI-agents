"""Save UM6P's standing requests on Monitor, Paused (18 Dec 2026).

Each request in ``agents/common/um6p_profile.json`` (``standing_requests``) searches for
one thing UM6P needs, for example "US agtech startups that could join Filaha Innovation".
This script saves them as Monitor "Find New Records" requests through the page's own rules
(``directory_requests.create``) and pauses each one at once, so nothing runs and nothing
is spent until a person presses Resume on Monitor and sees the request's spend ceiling.

    python scripts/um6p_standing_requests.py                 dry run: what would be saved
    python scripts/um6p_standing_requests.py --live --owner USER_ID --email ADDRESS

Dry run by default (standing rule 3). A request already saved under the same title is
left as it is. Nothing here reads a page or calls a model.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agents.collection import directory_request_store as store  # noqa: E402
from agents.collection import directory_requests  # noqa: E402
from agents.common import um6p_profile  # noqa: E402

DEFAULT_CADENCE = "monthly"
DEFAULT_DAYS = 180
DEFAULT_PER_RUN = 10


def drafts(*, start: date, days: int, cadence: str, per_run: int,
           email: str | None) -> list[dict]:
    """Each standing request as the page's draft (the same fields a person fills in)."""
    out = []
    for item in um6p_profile.standing_requests():
        draft = {"title": item["title"], "sector_codes": list(item["sector_codes"]),
                 "focus_terms": list(item["focus_terms"])[:8],
                 "start_date": start.isoformat(),
                 "end_date": (start + timedelta(days=days)).isoformat(),
                 "cadence": cadence, "max_new_actors_per_run": per_run,
                 "discovery_entity": "actor"}
        if email:
            draft["requested_by"] = email
        out.append(draft)
    return out


def save(cur, items: list[dict], *, owner: str | None, live: bool) -> list[dict]:
    """Save each request Paused; one already saved under its title is skipped."""
    cur.execute("SELECT title FROM directory.request WHERE kind = %s "
                "AND scope->>'mode' = %s", (store.KIND, store.FIND))
    existing = {str(r["title"]).casefold() for r in cur.fetchall()}
    report = []
    for draft in items:
        if draft["title"].casefold() in existing:
            report.append({"title": draft["title"], "outcome": "already saved"})
            continue
        made = directory_requests.create(cur, draft, owner=owner, live=live)
        row = {"title": draft["title"], "searches": made.get("queries", [])[:4],
               "live": made["live"]}
        if live:
            store.change_status(cur, made["subscription_id"], "pause", mode=store.FIND,
                                owner=owner, live=True)
            row.update(outcome="saved, Paused", request_id=made["subscription_id"])
        else:
            row["outcome"] = "would be saved, Paused"
        report.append(row)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="save them (Paused)")
    parser.add_argument("--owner", default=None, help="the account the requests belong to")
    parser.add_argument("--email", default=None, help="told by email when a run finds records")
    parser.add_argument("--cadence", default=DEFAULT_CADENCE)
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--per-run", type=int, default=DEFAULT_PER_RUN)
    args = parser.parse_args(argv)
    if args.live and not args.owner:
        parser.error("--live needs --owner: a request belongs to the person who asked")
    start = datetime.now(UTC).date() + timedelta(days=1)
    items = drafts(start=start, days=args.days, cadence=args.cadence,
                   per_run=args.per_run, email=args.email)
    from agents.collection import directory_updates as du

    with du.connect() as conn, conn.transaction(), conn.cursor() as cur:
        report = save(cur, items, owner=args.owner, live=args.live)
    print(json.dumps({"live": args.live, "requests": report}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
