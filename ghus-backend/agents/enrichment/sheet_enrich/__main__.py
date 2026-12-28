"""Command line for the sheet enrichment agent.

Dry run (default, free): fetch the organizations' own pages and estimate the cost.
    python -m agents.enrichment.sheet_enrich INPUT.xlsx --rows 2-26

Live run (calls Claude, writes an enriched copy of the spreadsheet, never the database):
    python -m agents.enrichment.sheet_enrich INPUT.xlsx --rows 2-26 --live --budget 10
    add --batch to send the reading and checking calls through the Batch API (half price).

Runs resume: every organization's progress is saved in the run folder, so a rerun
continues where the last one stopped and pays nothing twice.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import claude_calls as cc
from .catalog import DEFAULT_CATEGORIES, DEFAULT_DEFINITIONS, Catalog
from .pages import Fetcher, prompt_pages
from .pipeline import (
    FAILED,
    BudgetStop,
    Pipeline,
    Settings,
    Store,
    blank,
    cross_checks,
    decide,
    known_names,
    names_org,
    sheet_inventory,
)
from .reconcile import DECIDE, ELIGIBLE, NOT_ELIGIBLE, reconcile
from .workbook import read_orgs, write_output

REPO = Path(__file__).resolve().parents[4]

# Assumptions for the dry-run estimate (tokens), from the field definitions' size and
# earlier agent runs. The live run reports the real cost from the API's usage counts.
CHARS_PER_TOKEN = 4.0
ASSUME = {
    "read_output": 2500, "classify_output": 400, "classify_system": 3500,
    "identity_input": 15000, "identity_output": 800, "identity_searches": 2,
    "no_site_pages_tokens": 6000,
    "rescue_input": 1200, "rescue_output": 150,
    "screen_input": 6000, "screen_output": 250,
    # Measured 4 Dec 2026 with the basic search: 22,500 input tokens for two searches.
    "follow_up_share": 0.7, "follow_up_input": 22500, "follow_up_output": 1700,
    "follow_up_searches": 2,
    # 28 Dec 2026: about 900 tokens more to read (the questions on who received the money,
    # two more fields) and 200 more to write.
    "check_input": 5900, "check_output": 1700,
}


def tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN)


def cost(model: str, inp: float, out: float, cache_read: float = 0, cache_write: float = 0,
         searches: float = 0, batch: bool = False) -> float:
    p = cc.PRICES[model]
    usd = (inp * p["input"] + out * p["output"] + cache_read * p["cache_read"]
           + cache_write * p["cache_write"]) / 1e6
    return usd * (cc.BATCH_DISCOUNT if batch else 1) + searches * cc.WEB_SEARCH_USD


def estimate(states, store: Store, catalog: Catalog, batch: bool) -> dict:
    s_model, o_model = cc.READER_MODEL, cc.CHECKER_MODEL
    system = tokens(cc.RULES + catalog.definitions_text(catalog.read_keys(None)))
    per_org, totals = [], {"identity": 0.0, "rescue": 0.0, "screen": 0.0, "classify": 0.0,
                           "read": 0.0, "follow_up": 0.0, "check": 0.0}
    pipe = Pipeline(catalog, store, None)
    pages_tokens_seen = []
    for s in states:
        row = {"name": s.name, "rows": s.rows}
        pages = store.load_pages(s.key)
        text = prompt_pages(pages)
        page_tok = tokens(text) if text else 0
        if not blank(s.website) and pages and (
                pages[0].status in FAILED or (pages[0].status == "ok"
                                              and not names_org(s.name, known_names(s), pages[0]))):
            # The sheet's website is searched again when it cannot be opened or does
            # not name the organization (the archive may still save the search).
            row["identity"] = cost(s_model, ASSUME["identity_input"], ASSUME["identity_output"],
                                   searches=ASSUME["identity_searches"])
        if blank(s.website):
            row["identity"] = cost(s_model, ASSUME["identity_input"], ASSUME["identity_output"],
                                   searches=ASSUME["identity_searches"])
            page_tok = ASSUME["no_site_pages_tokens"]
        elif page_tok:
            pages_tokens_seen.append(page_tok)
        rescue = len(pipe.rescue_urls(s)) if not blank(s.website) else 0
        if rescue:
            row["rescue"] = cost(s_model, ASSUME["rescue_input"] + rescue * cc.FETCH_PAGE_TOKENS,
                                 ASSUME["rescue_output"])
        if page_tok:
            row["screen"] = cost(s_model, ASSUME["screen_input"], ASSUME["screen_output"],
                                 batch=batch)
        if blank(s.category):
            row["classify"] = cost(s_model, page_tok + 500, ASSUME["classify_output"],
                                   cache_read=ASSUME["classify_system"], batch=batch)
        # The rules and definitions are cached across organizations; pages are not.
        row["read"] = cost(s_model, page_tok + 1500, ASSUME["read_output"],
                           cache_read=system, batch=batch)
        row["follow_up"] = ASSUME["follow_up_share"] * cost(
            s_model, ASSUME["follow_up_input"], ASSUME["follow_up_output"],
            searches=ASSUME["follow_up_searches"])
        row["check"] = cost(o_model, ASSUME["check_input"], ASSUME["check_output"], batch=batch)
        row["total"] = sum(v for k, v in row.items() if k in totals)
        for k in totals:
            totals[k] += row.get(k, 0.0)
        per_org.append(row)
    total = sum(totals.values())
    return {
        "organizations": len(states),
        "without_website": sum(blank(s.website) for s in states),
        "without_category": sum(blank(s.category) for s in states),
        "pages_read_ok": sum(bool(prompt_pages(store.load_pages(s.key))) for s in states),
        "avg_page_tokens": (sum(pages_tokens_seen) / len(pages_tokens_seen)
                            if pages_tokens_seen else 0),
        "batch": batch,
        "by_stage_usd": {k: round(v, 2) for k, v in totals.items()},
        "total_usd": round(total, 2),
        "per_org_usd": round(total / max(1, len(states)), 3),
        "per_org": per_org,
    }


def parse_rows(text: str | None) -> set[int] | None:
    """Spreadsheet rows: "2-26", or a list such as "40,77,130-132"."""
    if not text:
        return None
    rows: set[int] = set()
    for part in text.split(","):
        a, _, b = part.strip().partition("-")
        rows.update(range(int(a), int(b or a) + 1))
    return rows


def api_key() -> str:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        from dotenv import dotenv_values
        key = dotenv_values(REPO / ".env").get("ANTHROPIC_API_KEY") or ""
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY is not set (environment or the repository .env)")
    return key


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agents.enrichment.sheet_enrich",
                                 description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path)
    ap.add_argument("--sheet", default="Organizations")
    ap.add_argument("--rows", help="spreadsheet rows, e.g. 2-26 or 40,77,130-132")
    ap.add_argument("--limit", type=int, help="first N organizations only")
    ap.add_argument("--out", type=Path, help="enriched copy (default: <input>_AI_Enriched.xlsx)")
    ap.add_argument("--run-dir", type=Path, help="progress folder (default: ~/GHUS-data/...)")
    ap.add_argument("--live", action="store_true", help="call Claude (costs money)")
    ap.add_argument("--batch", action="store_true", help="Batch API for read/classify/check")
    ap.add_argument("--budget", type=float, default=25.0, help="stop at this total (USD)")
    ap.add_argument("--per-org-cap", type=float, default=1.0, help="USD per organization")
    ap.add_argument("--no-follow-up", action="store_true", help="skip the web-search follow-up")
    ap.add_argument("--no-fetch", action="store_true", help="dry run without fetching pages")
    ap.add_argument("--no-screen", action="store_true",
                    help="enrich every entry, without checking it is a real organization")
    ap.add_argument("--screen-only", action="store_true",
                    help="only check that each entry is a real, current organization")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--definitions", type=Path, default=DEFAULT_DEFINITIONS)
    ap.add_argument("--categories", type=Path, default=DEFAULT_CATEGORIES)
    args = ap.parse_args(argv)

    catalog = Catalog.load(args.definitions, args.categories)
    states = read_orgs(args.input, args.sheet, parse_rows(args.rows))
    if args.limit:
        states = states[:args.limit]
    run_dir = args.run_dir or Path.home() / "GHUS-data" / "sheet_enrich" / args.input.stem
    store = Store(run_dir)
    states = [store.load(s.key) or s for s in states]
    print(f"{len(states)} organizations from {args.input.name} "
          f"({'LIVE' if args.live else 'dry run'}); progress in {run_dir}")

    fetcher = Fetcher()
    settings = Settings(live=args.live, follow_up=not args.no_follow_up,
                        budget_usd=args.budget, per_org_cap_usd=args.per_org_cap,
                        screen=not args.no_screen,
                        stop_after="screen" if args.screen_only else None)

    if not args.live:
        if not args.no_fetch:
            Pipeline(catalog, store, fetcher, settings=settings).pages(states)
        result = estimate(states, store, catalog, batch=args.batch)
        (run_dir / "estimate.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        summary = {k: v for k, v in result.items() if k != "per_org"}
        print(json.dumps(summary, indent=1))
        print("Dry run: no model was called and nothing was written. Add --live to run.")
        return 0

    import anthropic

    client = anthropic.Anthropic(api_key=api_key(), max_retries=4)
    pipeline = Pipeline(catalog, store, fetcher,
                        live_caller=cc.LiveCaller(client, workers=args.workers),
                        batch_caller=cc.BatchCaller(client) if args.batch else None,
                        settings=settings)
    try:
        pipeline.run(states)
    except BudgetStop as stop:
        print(f"STOPPED: {stop}. Rerun with a higher --budget to continue.")
    # The existence check alone writes no field: only its report sheet.
    # Parents and the final checks look at every organization of the sheet, not only the
    # rows of this run: a parent may have its record in another batch.
    everyone = read_orgs(args.input, args.sheet)
    inventory = sheet_inventory(everyone)
    results = [(s, [] if args.screen_only else decide(s, catalog, inventory)) for s in states]
    issues = []
    if not args.screen_only:
        cross_checks(results)
        kinds = {", ".join(str(r) for r in s.rows): s.screen.get("kind", "") for s in states}
        issues = reconcile(sheet_inventory(everyone, results), catalog, kinds)
    out = args.out or args.input.with_name(args.input.stem + "_AI_Enriched.xlsx")
    counts = write_output(args.input, out, args.sheet, catalog, results, issues)
    spent = sum(s.spent for s in states)
    print(f"written {counts.get('written', 0)} cells, added to {counts.get('added', 0)} lists, "
          f"proposed {counts.get('proposed', 0)}, for review {counts.get('review', 0)}, "
          f"not written {counts.get('not_written', 0)}; cost ${spent:.2f}")
    print(f"Directory: {counts.get(ELIGIBLE, 0)} eligible, {counts.get(DECIDE, 0)} need a "
          f"decision, {counts.get(NOT_ELIGIBLE, 0)} not eligible (sheet AI admission, which "
          f"says apart what each record lacks and how much of it is verified); {len(issues)} "
          "findings over the whole sheet (AI reconciliation)")
    print(f"enriched copy: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
