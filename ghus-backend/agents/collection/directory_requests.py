"""Monitor's "Find New Records" requests on the new database (schema ``directory``), for now.

The new database's ``request`` table has no kind for them yet (only Explore and Map,
Update request, Data Feed import and Record check): which kind they become is a decision
still to take. Until then the Monitor page still opens on the new database: this
command gives it its choices (the new database's sectors, the regions and states, the
cadences) and an empty list, and refuses to save a new request, in plain words.
Nothing is written. Same commands and answers as ``discovery_requests``.
"""
from __future__ import annotations

import argparse
import json
import sys

from agents.collection import discovery_requests as dr

NOT_YET = ("Find New Records requests are not on the new database yet; they come with its "
           "request runner. Checking and updating one organization works now.")


def options(cur) -> dict:
    cur.execute("SELECT sector_id::text AS topic_id, code, name FROM directory.sector "
                "WHERE active AND is_thematic ORDER BY name")
    topics = cur.fetchall()
    return {
        "topics": topics,
        "regions": [{"code": code, "name": dr.REGION_NAMES.get(code, code), "states": list(states)}
                    for code, states in dr.REGION_STATES.items()],
        "states": [{"code": code, "name": name}
                   for code, name in sorted(dr.STATE_NAMES.items(), key=lambda item: item[1])],
        "cadences": list(dr.CADENCE_DAYS),
        "max_focus_terms": dr.MAX_FOCUS_TERMS,
        "max_new_actors_per_run": dr.MAX_NEW_ACTORS_PER_RUN,
        "default_new_actors_per_run": dr.DEFAULT_NEW_ACTORS_PER_RUN,
        "max_duration_days": dr._max_duration_days(),
        "entities": list(dr.DISCOVERY_ENTITIES),
        "entity_requests_ready": True,
        "event_types": list(dr.EVENT_TYPES),
        "max_event_types": dr.MAX_EVENT_TYPES,
        "pull_depths": list(dr.PULL_DEPTHS),
        "default_pull_depth": dr.DEFAULT_PULL_DEPTH,
        "requests_ready": False,
        "requests_note": NOT_YET,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["list", "options", "preview", "create",
                                            "pause", "resume", "cancel", "end-date"])
    parser.add_argument("subscription_id", nargs="?")
    parser.add_argument("--json", dest="payload", default="{}")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "list":
        print(json.dumps({"ok": True, "requests": [], "note": NOT_YET}))
        return 0
    if args.command != "options":
        print(json.dumps({"ok": False, "error": NOT_YET}))
        return 2
    from agents.collection import directory_updates as du

    try:
        with du.connect() as conn, conn.cursor() as cur:
            result = {"ok": True, **options(cur)}
    except Exception as exc:  # noqa: BLE001 - the page shows the reason, never a traceback
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
