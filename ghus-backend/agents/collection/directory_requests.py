"""Monitor's "Find New Records" requests on the new database (schema ``directory``).

The same commands and answers as ``discovery_requests``, so the Monitor page is unchanged:

    options                  the choices: the new database's sectors, regions, states, cadences
    list                     every request, with its runs, what they found and what they set aside
    preview  --json '{...}'  the searches a draft would run. Free: nothing read or written
    create   --json '{...}'  save it (with --live; a dry run otherwise)
    pause|resume|cancel ID   change its status (with --live)
    end-date ID --json '{"end_date": ...}'   extend or shorten it (with --live)

A request is a ``directory.request`` row of kind "Update request" with ``scope.mode`` =
"find" (``directory_request_store``); it names its owner (``--owner``, the account that
asked), and only that person changes it. The draft is checked by the old rules
(``discovery_requests._draft_fields``), and a run searches only the scope it asked for.

Every command prints one JSON object. Errors are ``{"ok": false, "error": "..."}``, exit 2.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date

from agents.collection import directory_request_store as store
from agents.collection import discovery_requests as dr
from agents.collection.subscriptions import SubscriptionError

MODE = store.FIND


def topic_codes(cur) -> dict[str, str]:
    """The new database's thematic sectors, by id (a request's topic_ids are sector ids)."""
    cur.execute("SELECT sector_id::text AS topic_id, code FROM directory.sector "
                "WHERE active AND is_thematic")
    return {r["topic_id"]: r["code"] for r in cur.fetchall()}


def options(cur) -> dict:
    # The definition and its examples: the form finds the sectors a request relates to.
    cur.execute("SELECT sector_id::text AS topic_id, code, name, description, examples_included "
                "FROM directory.sector WHERE active AND is_thematic AND status = 'Approved' "
                "ORDER BY name")
    topics = cur.fetchall()
    return {
        "topics": topics,
        "regions": [{"code": code, "name": dr.REGION_NAMES.get(code, code), "states": list(states)}
                    for code, states in dr.REGION_STATES.items()],
        # The 50 states to choose from; Washington DC (the district) is not offered (migration 017).
        "states": [{"code": code, "name": name}
                   for code, name in sorted(dr.STATE_NAMES.items(), key=lambda item: item[1]) if code != "DC"],
        "cadences": list(dr.CADENCE_DAYS),
        "max_focus_terms": dr.MAX_FOCUS_TERMS,
        "max_new_actors_per_run": dr.MAX_NEW_ACTORS_PER_RUN,
        "default_new_actors_per_run": dr.DEFAULT_NEW_ACTORS_PER_RUN,
        "max_duration_days": dr._max_duration_days(),
        "entities": list(dr.DISCOVERY_ENTITIES),
        "entity_requests_ready": True,
        "event_types": list(dr.EVENT_TYPES),
        "max_event_types": dr.MAX_EVENT_TYPES,
        # Organizations found are read on their own sites before Review (Light Pull, 11 Dec
        # 2026), within the request's spend ceiling, unless the person opts out.
        "pull_depths": ["light", "none"],
        "default_pull_depth": "light",
    }


def list_requests(cur) -> dict:
    rows = store.load(cur, MODE)
    runs = store.runs_for(cur, [r["request_id"] for r in rows])
    items = store.items_for(cur, [run["search_run_id"] for rs in runs.values() for run in rs])
    out = []
    for row in rows:
        mine = runs.get(str(row["request_id"]), [])
        item = store.listed(row, mine)
        ids = [run["search_run_id"] for run in mine]
        item["results"] = store.results_from(items, ids, entity=item["discovery_entity"])
        item["excluded"] = store.exclusions_from(items, ids, entity=item["discovery_entity"])
        out.append(item)
    return {"requests": out}


def draft(cur, payload: dict) -> tuple[dict, dict]:
    """The page's draft, checked and normalised the old way, and its preview."""
    from agents.collection.people_brief import apply_brief

    fields = apply_brief(dr._draft_fields(payload))
    codes = topic_codes(cur)
    fields = dr.expand_any_sector(fields, codes)
    # The new database names its sectors in its own list: a code it does not have is refused.
    known = {c.upper() for c in codes.values()}
    unknown = [c for c in fields["sector_codes"] if c.upper() not in known]
    if unknown:
        raise SubscriptionError(f"unknown sector(s): {unknown}")
    return fields, dr._preview(fields, codes, None)


def create(cur, payload: dict, *, owner: str | None, live: bool) -> dict:
    fields, preview = draft(cur, payload)
    scope = {k: fields[k] for k in ("sector_codes", "topic_ids", "focus_terms", "region_code",
                                    "state_code", "city", "max_new_actors_per_run",
                                    "discovery_entity", "discovery_options", "requested_by")}
    written = store.create(cur, mode=MODE, title=fields["title"], owner=owner, scope=scope,
                           cadence=fields["cadence"], start_date=fields["start_date"],
                           end_date=fields["end_date"], live=live)
    return {**preview, "live": written["live"], "subscription_id": written["subscription_id"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["list", "options", "preview", "create",
                                            "pause", "resume", "cancel", "end-date"])
    parser.add_argument("subscription_id", nargs="?")
    parser.add_argument("--json", dest="payload", default="{}")
    parser.add_argument("--owner", default=None, help="the account that asks (its requests)")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    from agents.collection import directory_updates as du

    try:
        with du.connect() as conn, conn.transaction(), conn.cursor() as cur:
            if args.command == "options":
                result = options(cur)
            elif args.command == "list":
                result = list_requests(cur)
            elif args.command == "preview":
                result = draft(cur, json.loads(args.payload))[1]
            elif args.command == "create":
                result = create(cur, json.loads(args.payload), owner=args.owner, live=args.live)
            elif not args.subscription_id:
                raise SubscriptionError("a request id is required")
            elif args.command == "end-date":
                end = date.fromisoformat(str(json.loads(args.payload).get("end_date") or ""))
                result = store.set_end_date(cur, args.subscription_id, end, mode=MODE,
                                            max_days=dr._max_duration_days(), owner=args.owner,
                                            live=args.live)
            else:
                result = store.change_status(cur, args.subscription_id, args.command, mode=MODE,
                                             owner=args.owner, live=args.live)
    except (SubscriptionError, dr.DiscoveryRequestError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    except Exception as exc:  # noqa: BLE001 - the page shows the reason, never a traceback
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}))
        return 2
    print(json.dumps({"ok": True, **dr._jsonable(result)}, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
