"""How well organization updates fill the boxes, read from the database. Read only.

    python -m scripts.update_agent_report [--since 2026-11-01] [--json]

Nothing is written and nothing is paid for: it reads the current facts, the
update runs and the Review decisions, and reports (GHUS, 29 Nov 2026):

* each box's fill rate - of the organizations whose category has the box, how many
  have a value (found), how many were looked for and not found, how many never;
* where the current values came from - the organization's own site, a public
  register (Wikidata, ROR, NSF, USAspending, IRS filings, SEC) or another website;
* the update runs - organizations read, boxes filled (new or changed), what they
  cost and the cost per filled box;
* how Review decided the changes the updates proposed (fact conflicts, pending
  updates): accepted, refused, waiting.

It is the measure for every change to the update agent: a change is better only
if it fills more boxes, with values Review accepts, at a cost per box GHUS accepts.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REGISTER_HOSTS = {
    "wikidata.org": "Wikidata", "ror.org": "ROR", "nsf.gov": "NSF",
    "usaspending.gov": "USAspending", "propublica.org": "IRS filings (ProPublica)",
    "sec.gov": "SEC",
}


def source_kind(url: str | None, website: str | None) -> str:
    host = (urlsplit(str(url or "")).hostname or "").casefold().removeprefix("www.")
    own = (urlsplit(str(website or "") if "://" in str(website or "") else "https://" + str(website or ""))
           .hostname or "").casefold().removeprefix("www.")
    if not host:
        return "no source"
    for suffix, name in REGISTER_HOSTS.items():
        if host == suffix or host.endswith("." + suffix):
            return "register: " + name
    if own and (host == own or host.endswith("." + own) or own.endswith("." + host)):
        return "its own site"
    return "another website"


def report(conn, *, since: str | None = None) -> dict:
    from agents.collection import field_specs
    from agents.collection.light_pull import CATEGORY_LIGHT_FIELDS
    from agents.collection.light_pull_reader import COMMON_READ_FIELDS

    cur = conn.cursor()
    cur.execute("SELECT actor_id::text, actor_category, website FROM actor_read "
                "WHERE merged_into_actor_id IS NULL")
    actors = {a: (cat, site) for a, cat, site in cur.fetchall()}
    cur.execute("""
        SELECT p.actor_id::text, p.fact_key, f.collection_state, s.url
          FROM actor_fact_current_pointer p
          JOIN actor_fact f ON f.actor_fact_id = p.actor_fact_id
          LEFT JOIN source s ON s.source_id = f.source_id
    """)
    state: dict[tuple[str, str], tuple[str, str | None]] = {}
    for actor_id, key, collection_state, url in cur.fetchall():
        state[(actor_id, key)] = (collection_state, url)

    boxes = []
    sources: Counter = Counter()
    for key, spec in field_specs.FIELDS.items():
        if not spec.sought and key != "why_matched":
            continue
        having = [a for a, (cat, _) in actors.items()
                  if key in COMMON_READ_FIELDS or key in CATEGORY_LIGHT_FIELDS.get(cat or "", ())]
        if not having:
            continue
        found = not_found = 0
        for a in having:
            st, url = state.get((a, key), (None, None))
            if st == "found":
                found += 1
                sources[source_kind(url, actors[a][1])] += 1
            elif st == "not_found":
                not_found += 1
        boxes.append({"box": key, "label": spec.label, "organizations": len(having),
                      "found": found, "not_found": not_found,
                      "never_looked": len(having) - found - not_found,
                      "fill_rate": round(found / len(having), 3)})
    boxes.sort(key=lambda b: b["fill_rate"])

    where = "WHERE c.config_snapshot ? 'actor_results'"
    params: list = []
    if since:
        where += " AND c.started_at >= %s"
        params.append(since)
    cur.execute(f"""SELECT c.collection_run_id::text, c.started_at, c.spent_usd,
                           c.config_snapshot->'actor_results'
                      FROM collection_run c {where} ORDER BY c.started_at""", params)
    runs = []
    for run_id, started, spent, results in cur.fetchall():
        results = results or []
        filled = sum((r.get("counts") or {}).get("new", 0) + (r.get("counts") or {}).get("changed", 0)
                     for r in results)
        not_found = sum((r.get("counts") or {}).get("not_found", 0) for r in results)
        spent = float(spent or 0)
        runs.append({"run": run_id[:8], "date": str(started)[:10], "organizations": len(results),
                     "filled": filled, "not_found": not_found, "spent_usd": round(spent, 2),
                     "usd_per_filled_box": round(spent / filled, 3) if filled else None})
    totals = {"organizations": sum(r["organizations"] for r in runs),
              "filled": sum(r["filled"] for r in runs),
              "spent_usd": round(sum(r["spent_usd"] for r in runs), 2)}
    totals["usd_per_filled_box"] = (round(totals["spent_usd"] / totals["filled"], 3)
                                    if totals["filled"] else None)

    cur.execute("""SELECT payload->>'field_key', status, count(*) FROM review_item
                    WHERE review_kind IN ('fact_conflict', 'pending_update') GROUP BY 1, 2""")
    decisions: dict[str, Counter] = defaultdict(Counter)
    for key, status, n in cur.fetchall():
        decisions[key or "unknown"][status] += n
    review = [{"box": k, **dict(v)} for k, v in sorted(decisions.items())]
    return {"boxes": boxes, "sources": dict(sources.most_common()), "runs": runs,
            "totals": totals, "review": review}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", help="only update runs from this date (YYYY-MM-DD)")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    from sqlalchemy import text

    from agents.collection.discovery_requests import open_session

    session = open_session()
    try:
        session.execute(text("SET TRANSACTION READ ONLY"))      # it can change nothing
        result = report(session.connection().connection, since=args.since)
    finally:
        session.rollback()
        session.close()
    if args.json:
        print(json.dumps(result, indent=1, default=str))
        return 0
    print("Fill rate by box (lowest first):")
    for b in result["boxes"]:
        print(f"  {b['label'][:52]:52} {b['found']:4}/{b['organizations']:<4} "
              f"{b['fill_rate'] * 100:5.1f}%  not found {b['not_found']:4}  never looked {b['never_looked']:4}")
    print()
    print("Where current values came from:")
    for kind, n in result["sources"].items():
        print(f"  {kind:40} {n}")
    t = result["totals"]
    print()
    print(f"Update runs: {len(result['runs'])}; organizations read {t['organizations']}; boxes filled "
          f"{t['filled']}; spent ${t['spent_usd']}; per filled box "
          f"{'$' + str(t['usd_per_filled_box']) if t['usd_per_filled_box'] is not None else '-'}")
    for r in result["runs"][-10:]:
        print(f"  {r['date']} {r['run']} orgs {r['organizations']:3} filled {r['filled']:4} "
              f"not found {r['not_found']:4} ${r['spent_usd']}")
    print()
    print("Review of proposed changes (by box):")
    for row in result["review"]:
        print("  " + ", ".join(f"{k}: {v}" for k, v in row.items()))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
