"""Fixed data for the Explore and Map eval (15 Dec 2026): docs/evals/explore_map.md.

    .venv/bin/python -m scripts.seed_eval_explore_map --rebuild

Rebuilds the local eval database with the Directory's eval records (so a map card can
match one), then loads three finished maps from the paid test of 14 Dec 2026 -
organizations, events and people on farm water in Arizona, $1.82 of research - from
``docs/evals/fixtures/explore_map_maps.json``. Every card starts unsaved, so the eval
can verify, reject and save cards without paying for research again.

    .venv/bin/python -m scripts.seed_eval_explore_map --export-from <local test database>

writes that file once from a database holding those maps (read only).

Refuses anything but a local ``ghus_v2_*_test`` database.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from scripts.reset_writer_test_database import check
from scripts.seed_eval_directory import EVAL_URL, EVAL_USER
from scripts.seed_eval_directory import main as seed_directory

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "docs" / "evals" / "fixtures" / "explore_map_maps.json"
RUNS = ("342bebac-35a7-4f67-a268-5d28b8dc6c90",   # organizations, 7 cards
        "efbf9f0f-c3b6-49c5-80cd-8b17a3b6541d",   # events, 9 cards
        "59aafb13-7df7-4184-bee3-95e6407cf54f")   # people, 16 cards
SAVED_KEYS = ("_db_save", "_review", "_sector_pick")   # what a save or a decision adds to a card


def _rows(conn, sql, params):
    cur = conn.execute(sql, params)
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _unsaved(card):
    return {k: v for k, v in card.items() if k not in SAVED_KEYS} if isinstance(card, dict) else card


def export(source: str) -> None:
    check(source)
    with psycopg.connect(source) as conn:
        runs = _rows(conn, "SELECT * FROM directory.run WHERE run_id = ANY(%s::uuid[])", (list(RUNS),))
        requests = _rows(conn, "SELECT * FROM directory.request WHERE request_id = ANY(%s::uuid[])",
                         ([r["request_id"] for r in runs],))
        items = _rows(conn, "SELECT * FROM directory.run_item WHERE run_id = ANY(%s::uuid[]) "
                            "ORDER BY run_id, created_at", (list(RUNS),))
        # Every spending column but the model's full reply (large, and not shown anywhere).
        usage = _rows(conn, "SELECT * FROM directory.usage WHERE run_id = ANY(%s::uuid[])", (list(RUNS),))
        for row in usage:
            row.pop("response", None)
        workflow = _rows(conn, "SELECT run_id, key, value FROM directory.run_cache "
                               "WHERE run_id = ANY(%s::uuid[]) AND key = 'workflow'", (list(RUNS),))
    if len(runs) != len(RUNS):
        raise SystemExit(f"Found {len(runs)} of the {len(RUNS)} maps in that database.")
    for run in runs:                                  # every card starts unsaved
        result = (run.get("state") or {}).get("result") or {}
        for kind, cards in (result.get("entities") or {}).items():
            result["entities"][kind] = [_unsaved(c) for c in cards or []]
    for item in items:
        item.update(payload=_unsaved(item["payload"]), outcome="Not saved", outcome_note=None,
                    saved_record_id=None)
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps({"requests": requests, "runs": runs, "run_items": items, "usage": usage,
                                   "run_cache": workflow}, default=str, ensure_ascii=False, indent=1))
    print(f"Wrote {FIXTURE.relative_to(ROOT)}: {len(runs)} maps, {len(items)} cards, {len(usage)} usage rows.")


def load(url: str) -> None:
    data = json.loads(FIXTURE.read_text())
    owner = {"owner_user_id": EVAL_USER, "started_by": EVAL_USER, "user_id": EVAL_USER}
    with psycopg.connect(url) as conn:
        for table, rows in (("request", data["requests"]), ("run", data["runs"]),
                            ("run_item", data["run_items"]), ("usage", data["usage"]),
                            ("run_cache", data["run_cache"])):
            for row in rows:
                row = {k: (owner[k] if k in owner and v is not None else v) for k, v in row.items()}
                if table == "usage":
                    row["user_id"] = EVAL_USER
                cols = list(row)
                vals = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in row.values()]
                conn.execute(f"INSERT INTO directory.{table} ({', '.join(cols)}) "
                             f"VALUES ({', '.join(['%s'] * len(cols))})", vals)
    print(f"Loaded {len(data['runs'])} maps with {len(data['run_items'])} cards, all unsaved.")


def add_known_organization(url: str) -> str:
    """One map card is already in the Directory (same name and state), so Verify on it
    takes the "already in the Directory" path."""
    from psycopg.rows import dict_row
    from writer import Who
    from writer import save as w
    card = w.Card(record_type="organization", origin="Manual", sector="Water",
                  columns={"name": "Agribusiness & Water Council of Arizona", "state": "AZ",
                           "country": "United States", "category": "Association / Consortium / Network"},
                  note="Eval data (scripts/seed_eval_explore_map.py)")
    with psycopg.connect(url, row_factory=dict_row) as conn:
        return w.add_record(conn, Who.person(EVAL_USER), card)["record_id"]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default=EVAL_URL, help="a local ghus_v2_*_test database")
    parser.add_argument("--rebuild", action="store_true", help="rebuild it and add the Directory eval records first")
    parser.add_argument("--export-from", help="write the fixture from this local test database, then stop")
    args = parser.parse_args(argv)
    if args.export_from:
        return export(args.export_from)
    check(args.url)
    if args.rebuild:
        seed_directory(["--url", args.url, "--rebuild"])
        add_known_organization(args.url)
    load(args.url)


if __name__ == "__main__":
    main()
