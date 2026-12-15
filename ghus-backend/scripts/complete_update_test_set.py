"""The Complete and Update test set: run it, check it once, score every change against it.

GHUS, 7 Dec 2026: "how are we sure of the accuracy of the agent that it will bring
data?" - a fixed set of real records (``evals/complete_update_records.json``), whose
right answers GHUS checks once, so every change to the prompts, the model or the
cost settings is measured the same way: values written that are right, values
written that are wrong, values missed, and cost.

    python -m scripts.complete_update_test_set run   --out RESULTS.json [--spend] [--only actor|event|person] [--ids org-01,event-03]
    python -m scripts.complete_update_test_set sheet RESULTS.json CHECK.xlsx
    python -m scripts.complete_update_test_set score CHECK.xlsx RESULTS.json [--out SCORE.json]
    python -m scripts.complete_update_test_set grade RESULTS.json [--out GRADE.json]

A live run (``--spend``) reads only the records named with ``--ids``; the whole set
needs ``--all-records`` as well (GHUS, 7 Dec 2026).

``grade`` needs no answer key: it holds a run to the approved definitions
(``agents/collection/field_standard.py``) - each field good, weak (found but below
its definition's bar), missing, not applicable or sent to Review - and counts the
essential fields a good run brings.

``run`` reads the web and asks the AI, exactly as an import's Complete and Update
does, and writes only the results file: it never opens a database (the database
address is removed before anything is imported). Without ``--spend`` it is a dry
run: it lists the records and the most they could cost, and asks nothing.

``sheet`` turns a run into the checking workbook: one row per record and field,
with the value found, its page and its quote. GHUS gives each row a verdict -
Correct, Wrong, Missed, Correctly empty or Can't tell - and types the right value
where the answer was wrong or missed. That checked workbook is the answer key.

``score`` compares any later run with the answer key, field by field:

    correct          a value written that matches the right one
    wrong            a value written that does not match, or a value where there is none
    missed           no value written where there is one
    correctly empty  no value written, and none exists

A value matches when the dates agree (YYYY-MM-DD), or when every number in the
right value appears in the one written and at least 60% of its words do. Rows
marked "Can't tell" and rows not checked are left out of the score.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "evals" / "complete_update_records.json"
CEILING_USD = {"actor": 1.00, "event": 0.60, "person": 0.60}   # stage_import's per-record ceilings
VERDICTS = ("Correct", "Wrong", "Missed", "Correctly empty", "Can't tell")
TYPE_NAMES = {"actor": "Organization", "event": "Event", "person": "Person"}
WRITTEN = {"new", "additional", "changed", "corroborated"}     # an event's or person's value kept


# ---------------------------------------------------------------- reading a value

def flat_text(value: Any) -> str:
    """Any value - text, a list, a box's entries - as one readable line."""
    if value is None:
        return ""
    if isinstance(value, dict):
        parts = [flat_text(v) for k, v in value.items() if k not in ("strength", "status")]
        return "; ".join(p for p in parts if p)
    if isinstance(value, (list, tuple)):
        return "; ".join(p for p in (flat_text(v) for v in value) if p)
    return " ".join(str(value).split())


def _words(text: str) -> set[str]:
    return {w for w in re.sub(r"[^a-z0-9]+", " ", text.casefold()).split() if len(w) > 2}


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?", text.replace(",", "")))


def matches(found: Any, right: Any) -> bool:
    """The value written says the right value (see the module's scoring rule)."""
    a, b = flat_text(found), flat_text(right)
    if not a or not b:
        return False
    iso = re.compile(r"^\d{4}-\d{2}-\d{2}")
    if iso.match(a) and iso.match(b):
        return a[:10] == b[:10]
    if _numbers(b) - _numbers(a):
        return False
    need = _words(b)
    if not need:
        return a.casefold().strip() == b.casefold().strip()
    return len(need & _words(a)) / len(need) >= 0.6


# ---------------------------------------------------------------- run

def _commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True,
                              capture_output=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def _run_actor(record: dict, config: dict, ceiling: float | None = None) -> dict:
    from agents.collection.light_pull_candidates import _reader
    from agents.collection.update_reader import DefinitionsUpdateReader

    reader, meter, model = _reader(config, ceiling or CEILING_USD["actor"],
                                   reader_class=DefinitionsUpdateReader)
    read = reader.read(name=record["name"], website=record["website"],
                       actor_category=record.get("actor_category"),
                       category_type=record.get("category_type") or "",
                       topic_terms=[record["topic"]] if record.get("topic") else [],
                       read_at=datetime.now(UTC), state=record.get("state"))
    fields = {}
    for key, ev in read.evidence.items():
        found = ev.get("collection_state") == "found"
        quotes = ev.get("quotes") or []
        fields[key] = {"value": ev.get("value") if found else None,
                       "outcome": "new" if found else ev.get("collection_state") or "not_found",
                       "source_url": ev.get("source_url") if found else None,
                       "quote": (quotes[0] if quotes and isinstance(quotes[0], str) else
                                 (quotes[0] or {}).get("quote") if quotes else None) if found else None}
        if found and ev.get("disagreement"):
            # V3 (9 Dec 2026): pages that disagree - sent to Review with every value,
            # never written, as an import would do (actor_updates "disputed").
            row = fields[key]
            row.update(value=None, outcome="disputed", proposed=ev.get("value"),
                       disagreement=ev["disagreement"],
                       note="the pages disagree: " + "; ".join(
                           str(d.get("value")) for d in ev["disagreement"]))
    for key, weak in (getattr(read, "weak", None) or {}).items():
        if not fields.get(key, {}).get("value"):
            fields[key] = {"value": None, "outcome": "weak", "proposed": weak.get("value"),
                           "source_url": weak.get("source_url"), "note": weak.get("reason")}
    for key, why in (read.rejected or {}).items():
        fields.setdefault(key, {"value": None, "outcome": "rejected", "note": str(why)})
    # 8 Dec 2026: what an import then concludes (actor_updates.settle_findings) - a
    # record not confirmed is held, a box the budget stopped is budget_reached, the same
    # information is written in one box only. A held or repeated value is not written.
    from agents.collection.actor_updates import settle_findings

    findings = [{"field": k, "outcome": f["outcome"], "proposed": {"value": f.get("value")},
                 "previous": None} for k, f in fields.items()]
    check = settle_findings(findings, read)
    for finding in findings:
        row = fields[finding["field"]]
        if finding["outcome"] != row["outcome"]:
            if row.get("value") is not None:
                row["proposed"], row["value"] = row["value"], None
            row.update(outcome=finding["outcome"], note=finding.get("reason") or row.get("note"))
    steps = [{k: s.get(k) for k in ("step", "boxes", "found", "stopped", "for_category")
              if s.get(k) is not None} for s in getattr(read, "followups", []) or ()]
    return {"model": model, "cost_usd": round(float(meter.spent_usd or 0), 4),
            "pages": list(read.pages), "fields": fields, "error": read.error,
            "record_check": check, "steps": steps}


def _run_record(record: dict, config: dict, ceiling: float | None = None) -> dict:
    from agents.collection import complete_update as cu
    from agents.collection.light_pull_candidates import _fallback, _reader

    kind = record["type"]
    ceiling = ceiling or CEILING_USD[kind]
    reader0, meter, model = _reader(config, ceiling)
    reader = cu.PlannedRecordReader(reader0.client, reader0.fetch,
                                    search=_fallback(config, meter).search,
                                    max_usd=ceiling)
    given = {k: v for k, v in record.items() if k not in ("id", "type", "record_id", "topic")}
    _completed, report = cu.complete_record(kind, given, reader)
    fields = {}
    for row in report["fields"]:
        written = row["action"] in WRITTEN
        fields[row["field"]] = {
            "value": row.get("value") if written else None,
            "outcome": row["action"], "proposed": row.get("proposed"),
            "source_url": row.get("source_url"), "quote": row.get("quote"), "note": row.get("note")}
    return {"model": model, "cost_usd": report.get("cost_usd", 0.0), "pages": report.get("pages_read"),
            "fields": fields, "identity": report.get("identity"), "error": report.get("error"),
            "grade": report.get("grade"), "plan": report.get("plan"),
            "read_but_not_stored": report.get("read_but_not_stored")}


def run(args) -> int:
    records = json.loads(RECORDS.read_text(encoding="utf-8"))["records"]
    if args.only:
        records = [r for r in records if r["type"] == args.only]
    if args.ids:
        wanted = {i.strip() for i in args.ids.split(",") if i.strip()}
        records = [r for r in records if r["id"] in wanted]
    most = sum(CEILING_USD[r["type"]] for r in records)
    if args.max_usd is not None:
        # 15 Dec 2026: one limit for the whole run; each record stops within what is left.
        most = min(most, args.max_usd)
    if args.spend and not args.ids and not args.all_records:
        # GHUS, 7 Dec 2026: a live run covers only the records named for it.
        print(f"Refused: --spend would read {len(records)} records (up to ${most:.2f}). Name "
              "the records with --ids, or add --all-records when the whole set was asked for.")
        return 2
    if not args.spend:
        for r in records:
            print(f"{r['id']:10} {TYPE_NAMES[r['type']]:12} {r['name']}")
        print(f"\n{len(records)} records; at most ${most:.2f} (each within its ceiling). "
              "Dry run: nothing was read and nothing was spent. Add --spend to run.")
        return 0
    os.environ.pop("DATABASE_URL", None)       # never a database: results go to a file only
    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv

    load_dotenv(ROOT.parent / ".env", override=False)
    os.environ.pop("DATABASE_URL", None)
    from agents.discovery.search.run import load_open_web_config

    config = load_open_web_config(ROOT)
    config["light_pull_answer_cache"] = None   # a measurement asks afresh
    out = Path(args.out)
    results = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {
        "run_at": datetime.now(UTC).isoformat(timespec="seconds"), "code": _commit(), "records": {}}
    spent = sum(float(r.get("cost_usd") or 0) for r in results["records"].values())
    for record in records:
        if record["id"] in results["records"] and not results["records"][record["id"]].get("error"):
            continue                            # resume: a finished record is not paid for twice
        ceiling = CEILING_USD[record["type"]]
        if args.max_usd is not None:
            ceiling = min(ceiling, round(args.max_usd - spent, 4))
            if ceiling <= 0.01:
                print(f"{record['id']:10} not run: the run's ${args.max_usd:.2f} limit is reached")
                continue
        started = time.time()
        try:
            done = (_run_actor(record, config, ceiling) if record["type"] == "actor"
                    else _run_record(record, config, ceiling))
        except Exception as exc:  # noqa: BLE001 - one record must not stop the set
            done = {"error": f"{type(exc).__name__}: {exc}"[:300], "fields": {}, "cost_usd": 0.0}
        done.update({"type": record["type"], "name": record["name"],
                     "given": {k: v for k, v in record.items() if k not in ("id", "type")},
                     "seconds": round(time.time() - started)})
        results["records"][record["id"]] = done
        spent += float(done.get("cost_usd") or 0)
        out.write_text(json.dumps(results, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
        filled = sum(1 for f in done["fields"].values() if f.get("value") not in (None, "", [], {}))
        print(f"{record['id']:10} ${done.get('cost_usd', 0):.3f}  {filled:2} values  "
              f"{done.get('error') or ''}", flush=True)
    total = sum(float(r.get("cost_usd") or 0) for r in results["records"].values())
    print(f"\nTotal ${total:.2f} for {len(results['records'])} records -> {out}")
    return 0


# ---------------------------------------------------------------- the checking workbook

COLUMNS = ["Record ID", "Type", "Name", "Field", "What the field holds", "Found by Complete and Update",
           "Outcome", "Source page", "Quote", "Verdict", "Right value (when Wrong or Missed)",
           "Source of the right value", "Checked by"]


def _definitions() -> dict[str, dict[str, str]]:
    from agents.collection import field_definitions as fd
    from agents.collection.light_pull_reader import FIELD_CRITERIA

    out = {"actor": dict(FIELD_CRITERIA)}
    for kind in ("event", "person"):
        out[kind] = {**{d.doc_key: d.definition for d in fd.not_stored(kind)}, **fd.criteria(kind)}
    return out


def sheet(args) -> int:
    sys.path.insert(0, str(ROOT))
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    meanings = _definitions()
    wb = Workbook()
    guide = wb.active
    guide.title = "How to check"
    lines = [
        "Complete and Update test set: the answer key",
        "",
        f"Run of {results.get('run_at')} (code {results.get('code')}). Nothing was written to any database.",
        "",
        "In the Check sheet, give every row a Verdict (the yellow column):",
        "  Correct - the value found is right.",
        "  Wrong - the value found is wrong, or there should be no value: type the right value, or leave it empty if there is none.",
        "  Missed - nothing was found but a value exists publicly: type it, with its page.",
        "  Correctly empty - nothing was found and nothing is publicly stated.",
        "  Can't tell - left out of the score.",
        "",
        "Type only in the yellow columns. Each later run is scored against these answers:",
        "  python -m scripts.complete_update_test_set score CHECKED.xlsx NEW_RESULTS.json",
        "",
        "Example row: Event | city | Found: Orlando | Verdict: Correct.",
        "Example row: Person | city | Found: Tempe | Verdict: Wrong | Right value: Phoenix | Source: the centre's contact page.",
    ]
    for line in lines:
        guide.append([line])
    guide["A1"].font = Font(name="Arial", bold=True, size=12)
    for row in guide.iter_rows(min_row=2):
        row[0].font = Font(name="Arial", size=10)
    guide.column_dimensions["A"].width = 120

    ws = wb.create_sheet("Check")
    ws.append(COLUMNS)
    for rid, rec in sorted(results["records"].items()):
        kind = rec["type"]
        for field, f in sorted(rec.get("fields", {}).items()):
            outcome = f.get("outcome") or ""
            value = flat_text(f.get("value"))
            if not value and f.get("proposed") is not None:
                outcome = f"{outcome} (not written; proposed: {flat_text(f['proposed'])[:200]})"
            ws.append([rid, TYPE_NAMES[kind], rec["name"], field,
                       " ".join(str(meanings.get(kind, {}).get(field, "")).split())[:300],
                       value, outcome, f.get("source_url") or "", flat_text(f.get("quote"))[:300],
                       None, None, None, None])
        if rec.get("error"):
            ws.append([rid, TYPE_NAMES[kind], rec["name"], "(record)", "", "", f"error: {rec['error']}",
                       "", "", "Can't tell", None, None, None])
    header = Font(name="Arial", bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.font, cell.fill = header, PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    yellow = PatternFill("solid", fgColor="FFF2CC")
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.font = Font(name="Arial", size=10)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for cell in row[9:13]:
            cell.fill = yellow
    check = DataValidation(type="list", formula1='"' + ",".join(VERDICTS) + '"', allow_blank=True)
    ws.add_data_validation(check)
    check.add(f"J2:J{ws.max_row}")
    for letter, width in zip("ABCDEFGHIJKLM", (10, 12, 28, 22, 40, 45, 22, 35, 40, 16, 35, 30, 14)):
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = ws.dimensions

    costs = wb.create_sheet("Cost")
    costs.append(["Record ID", "Type", "Name", "Cost (USD)", "Ceiling (USD)", "Seconds", "Values found", "Error"])
    for rid, rec in sorted(results["records"].items()):
        filled = sum(1 for f in rec.get("fields", {}).values() if f.get("value") not in (None, "", [], {}))
        costs.append([rid, TYPE_NAMES[rec["type"]], rec["name"], float(rec.get("cost_usd") or 0),
                      CEILING_USD[rec["type"]], rec.get("seconds"), filled, rec.get("error") or ""])
    last = costs.max_row
    costs.append([])
    for kind in ("actor", "event", "person"):
        n = TYPE_NAMES[kind]
        costs.append([f"Average, {n.lower()}", n, "", f'=IFERROR(AVERAGEIF(B2:B{last},"{n}",D2:D{last}),0)'])
    costs.append(["Total", "", "", f"=SUM(D2:D{last})"])
    for row in costs.iter_rows():
        for cell in row:
            cell.font = Font(name="Arial", size=10, bold=cell.row == 1)
        for cell in row[3:5]:
            cell.number_format = "$0.000"
    for letter, width in zip("ABCDEFGH", (14, 12, 40, 12, 12, 10, 12, 50)):
        costs.column_dimensions[letter].width = width
    wb.save(args.out)
    print(f"{ws.max_row - 1} rows to check -> {args.out}")
    return 0


# ---------------------------------------------------------------- score

def answer_key(path: str) -> dict[tuple[str, str], Any]:
    """(record id, field) -> the right value ("" when there is none), from a checked workbook."""
    from openpyxl import load_workbook

    ws = load_workbook(path, read_only=True, data_only=True)["Check"]
    rows = ws.iter_rows(values_only=True)
    head = list(next(rows))
    at = {name: head.index(name) for name in COLUMNS if name in head}
    key: dict[tuple[str, str], Any] = {}
    for row in rows:
        verdict = str(row[at["Verdict"]] or "").strip()
        if verdict not in VERDICTS or verdict == "Can't tell":
            continue
        rid, field = str(row[at["Record ID"]]), str(row[at["Field"]])
        typed = row[at["Right value (when Wrong or Missed)"]]
        if verdict == "Correct":
            key[(rid, field)] = row[at["Found by Complete and Update"]] or ""
        elif verdict == "Correctly empty":
            key[(rid, field)] = ""
        else:                                   # Wrong or Missed: what GHUS typed (empty: none)
            key[(rid, field)] = "" if typed is None else typed
    return key


def score(args) -> int:
    key = answer_key(args.checked)
    results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    tally: dict[str, dict[str, float]] = {}
    rows = []
    for (rid, field), right in sorted(key.items()):
        rec = results["records"].get(rid)
        if rec is None:
            continue
        found = (rec.get("fields", {}).get(field) or {}).get("value")
        has_found, has_right = flat_text(found) != "", flat_text(right) != ""
        if has_found:
            verdict = "correct" if has_right and matches(found, right) else "wrong"
        else:
            verdict = "missed" if has_right else "correctly_empty"
        t = tally.setdefault(rec["type"], {"correct": 0, "wrong": 0, "missed": 0, "correctly_empty": 0,
                                           "exists": 0})
        t[verdict] += 1
        t["exists"] += has_right
        rows.append({"record": rid, "field": field, "verdict": verdict,
                     "found": flat_text(found)[:200], "right": flat_text(right)[:200]})
    summary = {}
    for kind, t in tally.items():
        written = t["correct"] + t["wrong"]
        exists = t.pop("exists")              # fields where a right value exists
        recs = [r for r in results["records"].values() if r["type"] == kind]
        cost = sum(float(r.get("cost_usd") or 0) for r in recs)
        summary[kind] = {**t, "right_when_written": round(t["correct"] / written, 3) if written else None,
                         "found_of_what_exists": round(t["correct"] / exists, 3) if exists else None,
                         "records": len(recs), "cost_usd": round(cost, 4),
                         "cost_per_record_usd": round(cost / len(recs), 4) if recs else None}
    print(f"{'':14}{'right when written':>20}{'found of what exists':>22}{'wrong':>7}{'missed':>8}{'$/record':>10}")
    for kind, s in summary.items():
        pct = lambda v: "-" if v is None else f"{v:.0%}"
        print(f"{TYPE_NAMES[kind]:14}{pct(s['right_when_written']):>20}{pct(s['found_of_what_exists']):>22}"
              f"{s['wrong']:>7}{s['missed']:>8}{s['cost_per_record_usd'] or 0:>10.3f}")
    if args.out:
        Path(args.out).write_text(json.dumps({"results": args.results, "code": results.get("code"),
                                              "summary": summary, "rows": rows}, indent=1), encoding="utf-8")
    return 0


# ---------------------------------------------------------------- grade (no answer key)

REVIEWED = {"conflict", "protected", "disputed"}


def grade_record(rid: str, rec: dict) -> dict:
    """One record's run, graded against the approved definitions (field_standard):
    each field good, weak, missing, not applicable or sent to Review."""
    from agents.collection import field_standard as fs

    kind = rec["type"]
    fields = rec.get("fields") or {}
    ctx = fs.GradeContext(title=str(rec.get("name") or ""))
    found, weak, na, review, had = [], {}, [], [], []
    for key, f in fields.items():
        outcome = str(f.get("outcome") or "")
        value = f.get("value")
        if outcome == "weak":
            weak[key] = str(f.get("note") or "below the definition's bar")
        elif value not in (None, "", [], {}) and (outcome in WRITTEN or kind == "actor"):
            reason = fs.grade(kind, key, value, quotes=[str(f.get("quote") or "")],
                              source_url=str(f.get("source_url") or ""), ctx=ctx)
            if reason:
                weak[key] = reason
            else:
                found.append(key)
        elif outcome == "not_applicable":
            na.append(key)
        elif outcome in REVIEWED:
            review.append(key)
        elif outcome == "unchanged":
            had.append(key)
    essential = None
    if kind == "actor":
        from agents.collection.light_pull_reader import essential_boxes

        essential = essential_boxes((rec.get("given") or {}).get("actor_category"))
    graded = fs.run_grade(kind, list(fields), found=found, weak=weak, not_applicable=na,
                          review=review, had=had, essential_keys=essential)
    return {"record": rid, "type": kind, "name": rec.get("name"),
            "cost_usd": float(rec.get("cost_usd") or 0), "error": rec.get("error"), **graded}


def grade(args) -> int:
    results = json.loads(Path(args.results).read_text(encoding="utf-8"))
    rows = [grade_record(rid, rec) for rid, rec in results["records"].items()]
    print(f"{'record':10} {'type':12} {'essential':>10} {'good':>5} {'weak':>5} {'missing':>8} "
          f"{'review':>7} {'cost':>7}  name")
    for r in rows:
        e, c = r["essential"], r["counts"]
        print(f"{r['record']:10} {TYPE_NAMES[r['type']]:12} {e['good']:>4} of {e['of']:<3} "
              f"{c.get('good', 0):>5} {c.get('weak', 0):>5} {c.get('missing', 0):>8} "
              f"{c.get('review', 0):>7} {r['cost_usd']:>7.3f}  {r['name']}")
    print()
    for kind in ("actor", "event", "person"):
        mine = [r for r in rows if r["type"] == kind]
        if not mine:
            continue
        ess = sum(r["essential"]["good"] for r in mine), sum(r["essential"]["of"] for r in mine)
        weak = sum(r["counts"].get("weak", 0) for r in mine)
        print(f"{TYPE_NAMES[kind]:12} essential fields brought: {ess[0]} of {ess[1]}"
              f" ({ess[0] / ess[1]:.0%})" if ess[1] else f"{TYPE_NAMES[kind]:12} -",
              f"| weak values: {weak} | ${sum(r['cost_usd'] for r in mine) / len(mine):.3f} "
              "per record")
    if args.out:
        Path(args.out).write_text(json.dumps({"results": args.results, "code": results.get("code"),
                                              "records": rows}, indent=1, ensure_ascii=False),
                                  encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run", help="run the set (a dry run unless --spend)")
    p.add_argument("--out", required=True)
    p.add_argument("--spend", action="store_true", help="read the web and ask the AI (costs money)")
    p.add_argument("--only", choices=("actor", "event", "person"))
    p.add_argument("--ids", help="only these record ids, comma-separated")
    p.add_argument("--all-records", action="store_true",
                   help="with --spend and no --ids: every record (only when asked for)")
    p.add_argument("--max-usd", type=float,
                   help="one spending limit for the whole run; each record stops within what is left")
    p = sub.add_parser("sheet", help="the checking workbook for a run")
    p.add_argument("results")
    p.add_argument("out")
    p = sub.add_parser("score", help="score a run against a checked workbook")
    p.add_argument("checked")
    p.add_argument("results")
    p.add_argument("--out")
    p = sub.add_parser("grade", help="grade a run against the field definitions (no answer key)")
    p.add_argument("results")
    p.add_argument("--out")
    args = parser.parse_args(argv)
    return {"run": run, "sheet": sheet, "score": score, "grade": grade}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
