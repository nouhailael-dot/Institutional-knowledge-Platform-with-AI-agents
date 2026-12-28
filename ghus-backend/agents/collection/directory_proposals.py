"""What an update proposes beyond its fields, on the new database (step C, 10 Dec 2026).

The old update's three proposals, by the new tables' own logic. Each is a card in Review
Results, raised through the approved writer (``writer.agent``) as the Updating agent;
none is a link, a membership or a type until a person accepts it.

    related organisations   a box the update checked names another organization (a
                            partner, a funder, a parent...). The names come from
                            ``related_actors`` (one small model call, kept only when the
                            name is word for word in the checked value). Each is routed
                            mapped-first against the Directory by its exact name or one of
                            its other names: one match is a "link" Proposal (the
                            relationship's own type, from the page that names it); several
                            are listed for a person; none is listed, with no record made.
    Category Type           an organization with no type gets one read from its own
                            official pages, within its category (``au.type_proposal``),
                            as a New value card for category_type. The category itself
                            never changes here.
    hubs                    the hub contract (``hub_assignment``: the sector is Test 1,
                            then the hub's radius) on the organization today. A membership
                            that no longer fits is reported, never removed; for a sector it
                            has no hub in, the nearest Approved hub that contains it is a
                            "hub membership" Proposal. No hub is created here.

Coordinates: an organization has none of its own; they come from the US city list
(``city_id``, or its city and state when exactly one city matches). Without them no
radius can be checked, and the answer says so.
"""
from __future__ import annotations

import re

from agents.collection import related_actors

# The old relationship names -> the new database's relationship types.
LINK_TYPES = {
    "collaborates_with": "collaborates with", "funded_by": "funded by", "unit_of": "unit of",
    "member_of": "member of", "operated_by": "operated by", "portfolio_of": "portfolio of",
}
NO_COORDINATES = "No coordinates on record (its city is not on the US city list), so no hub radius can be checked."
NO_SECTOR = "Not linked to a sector, so no hub can be matched (sector is Test 1)."
NO_HUB = "In no hub, and no hub of its sector contains it today. It stays eligible."


def _norm(value) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w&]+", " ", str(value or "").casefold())).strip()


# ------------------------------------------------------------------ related organisations
_NAMED = """
SELECT o.record_id::text AS record_id, o.name, o.other_names
  FROM directory.organization o JOIN directory.record r ON r.record_id = o.record_id
 WHERE r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected'
   AND o.record_id <> %(me)s::uuid
   AND (lower(o.name) = ANY(%(names)s)
        OR EXISTS (SELECT 1 FROM unnest(COALESCE(o.other_names, '{}')) n WHERE lower(n) = ANY(%(names)s)))
"""


def route_related(cur, org: dict, related: list[dict]) -> list[dict]:
    """Mapped-first: on the map (one exact match), ambiguous, or not on the map."""
    if not related:
        return []
    names = sorted({" ".join(str(i["name"]).split()).lower() for i in related})
    cur.execute(_NAMED, {"me": org["record_id"], "names": names})
    rows = cur.fetchall()
    routed = []
    for item in related:
        key = _norm(item["name"])
        matches = [r for r in rows
                   if _norm(r["name"]) == key or key in {_norm(n) for n in r.get("other_names") or ()}]
        status = "on_map" if len(matches) == 1 else "ambiguous" if matches else "not_on_map"
        entry = {**item, "status": status,
                 "relationship_type": LINK_TYPES.get(item["relationship_type"], item["relationship_type"]),
                 "matches": [{"actor_id": m["record_id"], "name": m["name"],
                              "match_rule": "same name" if _norm(m["name"]) == key else "other name"}
                             for m in matches[:5]]}
        if status == "on_map":
            other = matches[0]["record_id"]
            first, second = ((org["record_id"], other) if item["actor_is_subject"]
                             else (other, org["record_id"]))
            entry["proposal"] = {"type": entry["relationship_type"], "from_record_id": first,
                                 "to_record_id": second, "other_record_id": other,
                                 "other_name": matches[0]["name"]}
        routed.append(entry)
    return routed


def related_of(cur, client, org: dict, findings) -> tuple[list[dict], str | None]:
    """The organizations the checked values name, routed. No model call when none can."""
    if client is None or not related_actors.relation_values(findings):
        return [], None
    try:
        named = related_actors.extract(client, actor_name=org["name"], findings=findings)
        return route_related(cur, org, named), None
    except Exception as exc:  # noqa: BLE001 - the fields stand without it; say so
        return [], f"Related organisations were not listed: {type(exc).__name__}"


# ---------------------------------------------------------------------- Category Type
def type_of(cur, client, org: dict, read) -> tuple[dict | None, str | None]:
    """A Category Type for an organization with none, named as the new list names it."""
    from agents.collection import actor_updates as au

    actor = {"name": org["name"], "actor_category": org.get("category_code"),
             "category_type": org.get("category_type")}
    try:
        proposed = au.type_proposal(client, actor, read)
    except Exception as exc:  # noqa: BLE001
        return None, f"No Category Type was proposed: {type(exc).__name__}"
    if not proposed:
        return None, None
    cur.execute("SELECT name FROM directory.category_type WHERE category = %s AND code = %s",
                (org.get("category"), proposed["category_type"]))
    row = cur.fetchone()
    if row is None:
        return None, (f"The type read ({proposed['type_label']}) is not on this category's list, "
                      "so none was proposed.")
    return {**proposed, "type_name": row["name"], "category": org.get("category")}, None


# ------------------------------------------------------------------------------- hubs
def point_of(cur, org: dict) -> tuple[float | None, float | None]:
    """The organization's coordinates, from the US city list."""
    if org.get("city_id"):
        cur.execute("SELECT latitude, longitude FROM directory.us_city WHERE city_id = %s",
                    (org["city_id"],))
        rows = cur.fetchall()
    elif org.get("city") and (org.get("state") or "").strip():
        cur.execute("SELECT latitude, longitude FROM directory.us_city WHERE state_code = %s "
                    "AND (normalized_name = %s OR lower(name) = %s) LIMIT 2",
                    (org["state"].strip().upper(), _norm(org["city"]), str(org["city"]).strip().lower()))
        rows = cur.fetchall()
    else:
        rows = []
    if len(rows) != 1:                       # not on the list, or more than one such city
        return None, None
    return float(rows[0]["latitude"]), float(rows[0]["longitude"])


def _sector_codes(cur, values) -> list[str]:
    values = [v for v in values or () if v]
    if not values:
        return []
    cur.execute("SELECT code, name FROM directory.sector WHERE name = ANY(%s) OR upper(code) = ANY(%s)",
                (values, [str(v).upper() for v in values]))
    by = {}
    for row in cur.fetchall():
        by[row["name"]] = by[row["code"].upper()] = row["code"].upper()
    return [by[v] if v in by else by.get(str(v).upper()) for v in values
            if v in by or str(v).upper() in by]


def assess_hubs(cur, org: dict) -> dict:
    """Memberships with their fit today, and hubs the organization is newly eligible for."""
    from agents.common.hub_assignment import (ASSIGNED, ActorHubContext, HubCandidate,
                                              evaluate_hub_candidate)

    lat, lon = point_of(cur, org)
    sectors = frozenset(_sector_codes(cur, [org.get("primary_sector"), *(org.get("other_sectors") or [])]))
    cur.execute(
        "SELECT h.record_id::text AS hub_id, h.name, h.primary_sectors, h.center_latitude, "
        "h.center_longitude, COALESCE(h.radius_miles, 200) AS radius_miles, "
        "EXISTS (SELECT 1 FROM directory.relationship l WHERE l.from_record_id = %s "
        "        AND l.type = 'member of hub' AND l.to_record_id = h.record_id) AS member "
        "FROM directory.hub h JOIN directory.record r ON r.record_id = h.record_id "
        "WHERE r.status = 'Approved' AND r.deleted_at IS NULL ORDER BY h.name",
        (org["record_id"],))
    hubs = cur.fetchall()
    context = ActorHubContext(org["record_id"], None, lat, lon, sectors)
    memberships, eligible = [], []
    for hub in hubs:
        codes = _sector_codes(cur, hub.get("primary_sectors"))
        sector = next((c for c in codes if c in sectors), codes[0] if codes else None)
        candidate = HubCandidate(
            hub_id=hub["hub_id"], name=hub["name"], topic_id=None,
            center_latitude=(float(hub["center_latitude"]) if hub["center_latitude"] is not None else None),
            center_longitude=(float(hub["center_longitude"]) if hub["center_longitude"] is not None else None),
            radius_miles=float(hub["radius_miles"]), sector_code=sector)
        evaluation = evaluate_hub_candidate(context, candidate)
        distance = (round(evaluation.distance_miles, 1)
                    if evaluation.distance_miles is not None else None)
        if hub["member"]:
            fit = ("fits" if evaluation.outcome == ASSIGNED else
                   "sector_no_longer_matches" if not evaluation.sector_matched else
                   "outside_radius" if evaluation.outside_radius else "location_unknown")
            memberships.append({"hub_id": hub["hub_id"], "name": hub["name"], "sector": sector,
                                "fit": fit, "distance_miles": distance,
                                "radius_miles": candidate.radius_miles, "preserved": False,
                                "action": "Kept. " + ("" if fit == "fits" else
                                                      "Reported for a person to look at; "
                                                      "never removed automatically.")})
        elif evaluation.outcome == ASSIGNED:
            eligible.append({"hub_id": hub["hub_id"], "name": hub["name"], "sector": sector,
                             "distance_miles": distance, "radius_miles": candidate.radius_miles})
    held = {m["sector"] for m in memberships}
    proposals = []
    for sector in sorted({e["sector"] for e in eligible} - held):
        nearest = min((e for e in eligible if e["sector"] == sector),
                      key=lambda e: (e["distance_miles"] or 0.0, e["hub_id"]))
        proposals.append({**nearest, "action": "Proposed to Review; a member only if a person "
                                               "accepts."})
    note = (NO_COORDINATES if lat is None else NO_SECTOR if not sectors else
            NO_HUB if not memberships and not proposals else None)
    return {"ok": True, "memberships": memberships, "proposals": proposals,
            "unassigned": not memberships, "sectors": sorted(sectors), "note": note}


# ------------------------------------------------------------------------ the cards
def raise_proposals(conn, who, record: dict, *, run_id: str, run_item_id: str,
                    owner: str | None = None) -> list[dict]:
    """Each proposal of a check as a card, through the writer. One failing never stops
    the others; each says what happened."""
    from psycopg import Error as DatabaseError
    from writer import WriterError
    from writer import agent as wa

    rid, out = record["actor_id"], []

    def card(kind, name, raise_it, **extra):
        try:
            answer = raise_it()
            out.append({"kind": kind, "name": name, **extra,
                        "action": answer["outcome"], "review_item_id": answer.get("review_item_id")})
        except (WriterError, DatabaseError) as exc:
            out.append({"kind": kind, "name": name, **extra, "action": "failed",
                        "error": str(exc)[:300]})

    for item in record.get("related") or ():
        if item.get("status") != "on_map":
            continue
        if not item.get("source_url"):
            out.append({"kind": "relationship", "name": item["name"], "action": "not raised",
                        "error": "No page names it, so the link has no source."})
            continue
        payload = {**item["proposal"], "source_url": item["source_url"], "box": item.get("box"),
                   "name": item["name"]}
        card("relationship", item["name"],
             lambda payload=payload: wa.propose(conn, who, rid, "link", payload, run_id=run_id,
                                                run_item_id=run_item_id, owner_user_id=owner),
             relationship_type=item["relationship_type"])
    for hub in (record.get("hubs") or {}).get("proposals") or ():
        payload = {"hub_record_id": hub["hub_id"], "hub_name": hub["name"], "sector": hub["sector"],
                   "distance_miles": hub["distance_miles"], "radius_miles": hub["radius_miles"]}
        card("hub", hub["name"],
             lambda payload=payload: wa.propose(conn, who, rid, "hub membership", payload,
                                                run_id=run_id, run_item_id=run_item_id,
                                                owner_user_id=owner))
    proposed = record.get("type_proposal")
    if proposed:
        note = " ".join(x for x in (f"Read from its own pages: {proposed.get('main_job') or ''}".strip(),
                                    proposed.get("category_note") or "") if x)
        card("category_type", proposed["type_name"],
             lambda: wa.propose_value(conn, who, rid, "category_type", proposed["type_name"],
                                      source_url=proposed.get("source_url"), note=note,
                                      run_id=run_id, run_item_id=run_item_id, owner_user_id=owner))
    return out
