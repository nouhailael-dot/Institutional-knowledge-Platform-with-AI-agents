"""Hub detection on the new database (step D, 10 Dec 2026): Hub proposal cards.

The rules are the Phase 7 ones, unchanged (``agents.common.hub_detection``): within one
sector, at least 10 independent families of Verified organizations and 5 categories
close together, outside every Approved hub of that sector. Only the reading and the
writing are the new database's:

    organizations   Verified, not merged or deleted, with their category and type (the
                    type's code), their sectors (primary and other, as sector codes) and
                    their coordinates from the US city list (``city_id``, or exactly one
                    city of that name in their state)
    families        "unit of" and "operated by" links: a unit and its parent are one family
    hubs            Approved hubs, by their primary sector; an organization already in a
                    hub of a sector is not counted again for that sector
    already seen    every Hub proposal card (waiting, approved or rejected) by its sector
                    and membership fingerprint: the same group is never proposed twice

Each new cluster becomes a hub record, status Proposed, with its "Hub proposal" card,
through the approved writer (``writer.agent.propose_hub``), as the agent "Hub detection".
Nothing here approves a hub or makes anyone a member: a person decides. No page is read
and no model is called, so a run costs nothing; it is still a dry run unless ``--live``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from agents.collection import directory_proposals as dp
from agents.collection import directory_updates as du
from agents.common.hub_detection import DetectionActor, HubDetectionConfig, TrustedHub, detect_new_hubs
from agents.common.hub_families import FamilyEdge

AGENT = "Hub detection"
FAMILY_LINKS = {"unit of": "unit_of", "operated by": "operated_by"}

_ORGANIZATIONS = """
SELECT r.record_id::text AS record_id, o.name, r.status, (r.merged_into IS NOT NULL) AS merged,
       c.code AS category_code, COALESCE(t.code, o.category_type) AS type_code,
       o.city, o.city_id, trim(o.state) AS state, o.primary_sector, o.other_sectors
  FROM directory.record r JOIN directory.organization o ON o.record_id = r.record_id
  LEFT JOIN directory.category c ON c.name = o.category
  LEFT JOIN directory.category_type t ON t.category = o.category AND t.name = o.category_type
 WHERE r.deleted_at IS NULL AND r.status <> 'Rejected'
 ORDER BY r.record_id
"""


def _codes(cur) -> dict[str, str]:
    """Each sector name (and code) -> its code."""
    cur.execute("SELECT code, name FROM directory.sector")
    out = {}
    for row in cur.fetchall():
        out[row["name"]] = out[row["code"].upper()] = row["code"].upper()
    return out


def _points(cur, rows) -> dict[str, tuple[float, float]]:
    """Coordinates by record, from the US city list, by the rule ``dp.point_of`` uses."""
    states = sorted({r["state"].upper() for r in rows if r.get("state")})
    ids = sorted({r["city_id"] for r in rows if r.get("city_id")})
    cur.execute("SELECT city_id, state_code, normalized_name, lower(name) AS lname, latitude, longitude "
                "FROM directory.us_city WHERE state_code = ANY(%s) OR city_id = ANY(%s)", (states, ids))
    by_id, by_name = {}, {}
    for c in cur.fetchall():
        point = (float(c["latitude"]), float(c["longitude"]))
        by_id[c["city_id"]] = point
        for name in {c["normalized_name"], c["lname"]}:
            by_name.setdefault((c["state_code"], name), set()).add(point)
    out = {}
    for r in rows:
        if r.get("city_id") in by_id:
            out[r["record_id"]] = by_id[r["city_id"]]
        elif r.get("city") and r.get("state"):
            found = (by_name.get((r["state"].upper(), dp._norm(r["city"])), set())
                     | by_name.get((r["state"].upper(), str(r["city"]).strip().lower()), set()))
            if len(found) == 1:                    # not on the list, or more than one such city
                out[r["record_id"]] = next(iter(found))
    return out


def load_snapshot(cur) -> dict:
    """Everything detection needs, read once."""
    codes = _codes(cur)
    cur.execute(_ORGANIZATIONS)
    rows = cur.fetchall()
    points = _points(cur, rows)
    cur.execute("SELECT l.from_record_id::text AS record_id, h.primary_sectors "
                "FROM directory.relationship l JOIN directory.hub h ON h.record_id = l.to_record_id "
                "JOIN directory.record r ON r.record_id = h.record_id "
                "WHERE l.type = 'member of hub' AND r.status = 'Approved'")
    held: dict[str, set[str]] = {}
    for row in cur.fetchall():
        held.setdefault(row["record_id"], set()).update(
            codes[s] for s in row["primary_sectors"] or () if s in codes)
    actors = []
    for r in rows:
        sectors = [codes[s] for s in [r["primary_sector"], *(r["other_sectors"] or [])] if s in codes]
        lat, lon = points.get(r["record_id"], (None, None))
        actors.append(DetectionActor(
            actor_id=r["record_id"], name=r["name"],
            topic_id=sectors[0] if sectors else "", topic_name=r["primary_sector"] or "",
            city=r["city"], state_code=(r["state"] or None), latitude=lat, longitude=lon,
            record_status=r["status"], actor_category=r["category_code"], category_type=r["type_code"],
            merged=bool(r["merged"]), sector_codes=frozenset(sectors),
            assigned_sector_codes=frozenset(held.get(r["record_id"], ()))))
    cur.execute("SELECT from_record_id::text AS child, to_record_id::text AS parent, type "
                "FROM directory.relationship WHERE type = ANY(%s) ORDER BY 1, 2, 3", (list(FAMILY_LINKS),))
    edges = [FamilyEdge(r["child"], r["parent"], FAMILY_LINKS[r["type"]]) for r in cur.fetchall()]
    cur.execute("SELECT h.record_id::text AS hub_id, h.name, h.primary_sectors, h.center_latitude, "
                "h.center_longitude, h.radius_miles FROM directory.hub h "
                "JOIN directory.record r ON r.record_id = h.record_id "
                "WHERE r.status = 'Approved' AND r.deleted_at IS NULL ORDER BY 1")
    hubs = []
    for h in cur.fetchall():
        sectors = [codes[s] for s in h["primary_sectors"] or () if s in codes] or [None]
        for sector in sectors:          # a hub of two sectors covers both
            hubs.append(TrustedHub(
                h["hub_id"], h["name"], None,
                float(h["center_latitude"]) if h["center_latitude"] is not None else None,
                float(h["center_longitude"]) if h["center_longitude"] is not None else None,
                float(h["radius_miles"]) if h["radius_miles"] is not None else None, sector))
    cur.execute("SELECT payload->>'dimension_key' AS k, payload->>'membership_fingerprint' AS f "
                "FROM directory.review_item WHERE kind = 'Hub proposal' "
                "AND payload ? 'membership_fingerprint' ORDER BY 1, 2")
    seen = [(r["k"], r["f"]) for r in cur.fetchall()]
    names = {code: name for name, code in codes.items() if name != code}
    return {"actors": actors, "edges": edges, "hubs": hubs, "seen": seen, "sector_names": names}


def detect(cur, config: HubDetectionConfig | None = None) -> tuple[dict, object]:
    config = config or HubDetectionConfig()
    snapshot = load_snapshot(cur)
    result = detect_new_hubs(snapshot["actors"], snapshot["edges"], snapshot["hubs"], snapshot["seen"], config)
    return snapshot, result


def card_of(proposal, snapshot: dict, config: HubDetectionConfig) -> tuple[dict, dict]:
    """The hub's columns and its card's payload, in the page's words."""
    names = {a.actor_id: a.name for a in snapshot["actors"]}
    sector = snapshot["sector_names"].get(proposal.dimension_key, proposal.dimension_key)
    # The detector names a hub by its sector code ("Fresno WATER Hub"); the page says the
    # sector's own name.
    name = proposal.suggested_name.replace(proposal.dimension_key, sector)
    columns = {"name": name, "primary_sectors": [sector],
               "city": proposal.center_city, "state": proposal.center_state_code,
               "country": "United States", "center_latitude": round(proposal.center_latitude, 6),
               "center_longitude": round(proposal.center_longitude, 6),
               "radius_miles": proposal.radius_miles}
    matched = dict(proposal.family_category_pairs)
    payload = {
        "dimension": proposal.dimension, "dimension_key": proposal.dimension_key, "sector": sector,
        "membership_fingerprint": proposal.membership_fingerprint,
        "fingerprint_version": proposal.fingerprint_version, "method_version": proposal.method_version,
        "rationale": proposal.independence_statement,
        "primary_city": proposal.center_city, "state": proposal.center_state_code,
        "country": "United States",
        "family_count": proposal.independent_family_count, "families_required": config.minimum_families,
        "category_count": proposal.matched_category_count, "categories_required": config.minimum_categories,
        "core_radius_miles": proposal.core_radius_miles, "radius_miles": proposal.radius_miles,
        "topic_mix": [list(t) for t in proposal.topic_mix],
        "members": [{"actor_id": m.actor_id, "name": names.get(m.actor_id, m.actor_id),
                     "actor_category": m.actor_category, "category_type": m.category_type,
                     "family_id": m.family_id, "matched_category": matched.get(m.family_id),
                     "distance_miles": round(m.distance_miles_raw, 1)} for m in proposal.members],
    }
    return columns, payload


def summary(snapshot: dict, result) -> dict:
    return {"organizations": len({a.actor_id for a in snapshot["actors"]}),
            "eligible": len(set(result.eligible_actor_ids)),
            "not_eligible": _reasons(result.prerequisite_exclusions),
            "unresolved_families": len(result.unresolved_hierarchy),
            "covered_or_seen": [{"reason": s.reason, "sector": s.dimension_key, "city": s.center_city,
                                 "organizations": len(s.actor_ids)} for s in result.suppressions],
            "proposals": [{"name": p.suggested_name.replace(p.dimension_key, snapshot["sector_names"].get(
                               p.dimension_key, p.dimension_key)), "sector": p.dimension_key,
                           "city": f"{p.center_city}, {p.center_state_code}",
                           "families": p.independent_family_count, "categories": p.matched_category_count,
                           "members": len(p.members)} for p in result.proposals]}


def _reasons(exclusions: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for reason in exclusions.values():
        out[reason] = out.get(reason, 0) + 1
    return dict(sorted(out.items()))


def run(conn, *, live: bool = False, config: HubDetectionConfig | None = None,
        owner: str | None = None) -> dict:
    """Detect; with ``live``, raise each new hub as a Proposed hub and its card."""
    config = config or HubDetectionConfig()
    with conn.cursor() as cur:
        snapshot, result = detect(cur, config)
    answer = {"ok": True, "live": live, **summary(snapshot, result)}
    if not live:
        return answer
    du._repo_on_path()
    from writer import Who
    from writer import agent as wa

    who, raised = Who.named_agent(AGENT), []
    for proposal in result.proposals:
        columns, payload = card_of(proposal, snapshot, config)
        out = wa.propose_hub(conn, who, columns, payload, owner_user_id=owner)
        raised.append({"name": columns["name"], **out})
    return {**answer, "raised": raised}


def main(argv: list[str] | None = None) -> int:
    from agents.collection.directory_request_runner import _local_test_database

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="raise the Hub proposal cards")
    parser.add_argument("--allow-shared-database", action="store_true")
    parser.add_argument("--owner", default=None, help="the account whose Review page shows the cards")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(du.ROOT))
    url = os.environ.get("DATABASE_URL", "")
    if args.live and not _local_test_database(url) and not args.allow_shared_database:
        print(json.dumps({"ok": False, "error": "A live run outside a local *_test database needs "
                                                "--allow-shared-database."}))
        return 2
    with du.connect() as conn:
        print(json.dumps(run(conn, live=args.live, owner=args.owner), default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
