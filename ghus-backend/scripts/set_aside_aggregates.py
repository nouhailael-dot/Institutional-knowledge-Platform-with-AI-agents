"""Set aside the aggregate records: kept in the database, shown nowhere (GHUS, 30 Nov 2026).

    python -m scripts.set_aside_aggregates                       # dry run: the list only
    python -m scripts.set_aside_aggregates --live --backup PATH  # writes

An aggregate is a record that is not one organization: a group, a category or a
synthetic placeholder ("Aggregate category for ... actors associated with ...",
"Parent UN body (synthetic ...)", "Representative or aggregate actor row", ...).
It is recognised only by what the record says about itself - never by a word in
its name - so a real organization named "... Growers" is never caught.

Live, each one gets a GHUS rejection through the approved writer
(``decisions.record_verification_decision``) with the reason below: the record,
its facts and its history stay in the database, untouched; the platform shows no
rejected organization (Directory, Ask, hubs, Review, updates). Reversible: a later
GHUS decision restores any of them. The backup CSV lists each record's id, name
and status before, written before anything changes.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REASON = ("Aggregate: a group of organizations, not one - kept in the database until GHUS "
          "decides what to do with it (30 Nov 2026).")

# What a record says about itself that makes it a group, not one organization
# (the Phase 1 export's markers, scripts/export_phase1_dataset.py).
DESCRIPTION_MARKERS = (r"^\s*Aggregate category", r"^\s*Parent UN body \(synthetic",
                       r"is an aggregate actor label")
FACT_MARKERS = {
    "key_constraints": (r"Not directly actionable as one partner",
                        r"Requires identification of the specific constituent"),
    "funding_summary": (r"Representative or aggregate actor row",),
    "technology_ip_notes": (r"Aggregate/category row",),
    "current_activities": (r"Aggregate mapping row", r"Used as a GHUS mapping label"),
    "primary_technical_focus": (r"Representative .* category for actors",),
}
NAME_MARKERS = (r"^\s*Similar .* (startups|companies|organizations)\s*$",)

# Named, specific organizations the original sheet labelled "aggregate" by mistake
# (checked by name, 30 Nov 2026): one laboratory, institute, association, agency or
# body each, so they stay shown. Groups ("Catalysis Research Labs") and program
# clusters of a named organization ("UCLA Sustainability Programs") are set aside.
KEEP_SHOWN = frozenset({
    "Argonne National Laboratory", "Broad Institute", "Joint BioEnergy Institute",
    "MIT Lincoln Laboratory", "Texas Heart Institute", "Illinois Corn Growers Association",
    "Illinois Soybean Association", "Missouri Department of Agriculture",
    "Midwest Alliance for Clean Hydrogen", "Texas International Educational Consortium",
    "Greentown Labs Houston", "ECONOMIC AND SOCIAL COUNCIL", "UNITED NATIONS GENERAL ASSEMBLY",
    # A single named site or body whose status GHUS has to confirm; shown until then.
    "Dow Texas Operations (Freeport)", "Kennecott Smelter Operations",
    "Greentown Labs Bay Area", "Missouri Plant Science Consortium",
})


def aggregates(session) -> list[dict]:
    """The organizations still shown that describe themselves as a group. Read only."""
    desc = " OR ".join(f"a.description ~* '{m}'" for m in DESCRIPTION_MARKERS)
    names = " OR ".join(f"a.name ~* '{m}'" for m in NAME_MARKERS)
    facts = " OR ".join(
        f"(f.fact_key = '{key}' AND COALESCE(f.fact_value #>> '{{}}', f.fact_value::text) ~* '{m}')"
        for key, markers in FACT_MARKERS.items() for m in markers)
    rows = session.execute(text(f"""
        SELECT a.actor_id::text AS actor_id, a.name, a.status, left(a.description, 160) AS description
          FROM actor a
         WHERE a.merged_into_actor_id IS NULL AND COALESCE(a.status, '') <> 'rejected'
           AND ({desc} OR {names} OR EXISTS (
                 SELECT 1 FROM actor_fact_current_pointer p
                   JOIN actor_fact f ON f.actor_fact_id = p.actor_fact_id
                  WHERE p.actor_id = a.actor_id AND ({facts})))
         ORDER BY a.name
    """)).mappings()
    return [dict(r) for r in rows if r["name"].strip() not in KEEP_SHOWN]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="write the rejections")
    parser.add_argument("--backup", help="CSV written before anything changes (required live)")
    parser.add_argument("--by", default="Ismail Sabbar", help="who decides")
    args = parser.parse_args(argv)
    if args.live and not args.backup:
        parser.error("--live needs --backup PATH")
    from agents.collection.discovery_requests import open_session
    from agents.enrichment.decisions import record_verification_decision

    session = open_session()
    try:
        found = aggregates(session)
        print(f"{len(found)} aggregate record(s) still shown:")
        for r in found:
            print(f"  {r['name']}  [{r['status']}]  {r['description'] or ''}"[:200])
        if not args.live:
            print("Dry run: nothing was written. Add --live --backup PATH to set them aside.")
            session.rollback()
            return 0
        path = Path(args.backup)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["actor_id", "name", "status", "description"])
            writer.writeheader()
            writer.writerows(found)
        written = record_verification_decision(
            session, entity_type="actor", entity_ids=[r["actor_id"] for r in found],
            decision="rejected", decided_by=args.by, rejection_reason=REASON,
            notes="Set aside as an aggregate (not one organization); kept for GHUS to decide.")
        session.commit()
        print(f"Set aside {written}; backup: {path}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
