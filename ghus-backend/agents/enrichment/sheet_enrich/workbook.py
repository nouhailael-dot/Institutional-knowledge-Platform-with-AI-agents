"""Read organizations from the spreadsheet and write the enriched copy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Font, PatternFill

from .catalog import DERIVED, NEVER_FILLED, Catalog
from .pipeline import Decision, OrgState, blank, final_values, org_key
from .reconcile import Issue, admission, verification

FILLED = PatternFill("solid", fgColor="E2EFDA")  # light green: written by the agent
# Where a value comes from (AI provenance).
SHEET_VALUE = "sheet value, not verified by this run"
FOUND_AGAIN = "sheet value, found again on a page"
ADDED_TO = "sheet value with items the agent added"
FOUND = "found by the agent"
REPORT_SHEETS = ("AI screening", "AI admission", "AI evidence", "AI provenance",
                 "AI proposed changes", "AI review", "AI reconciliation", "AI not written",
                 "AI completeness", "AI run cost")


def read_orgs(path: Path, sheet: str = "Organizations",
              rows: set[int] | None = None) -> list[OrgState]:
    """One state per organization; duplicate rows of the same organization share it."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet]
    it = ws.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(it)]
    states: dict[str, OrgState] = {}
    for n, raw in enumerate(it, start=2):
        if rows and n not in rows:
            continue
        values = {h: v for h, v in zip(header, raw) if h}
        name = str(values.get("name") or "").strip()
        if not name:
            continue
        website = str(values.get("website") or "").strip()
        key = org_key(name, website)
        if key in states:
            states[key].rows.append(n)
            for k, v in values.items():  # a duplicate row may know more
                if blank(states[key].values.get(k)) and not blank(v):
                    states[key].values[k] = v
            continue
        clean = {k: (v.strip() if isinstance(v, str) else v) for k, v in values.items()}
        states[key] = OrgState(key=key, name=name, rows=[n], values=clean, website=website,
                               category=str(clean.get("category") or ""))
    wb.close()
    return list(states.values())


# Fields the agent never fills, so they are not counted as missing.
NOT_EXPECTED = {"ghus_notes", "match_reason", "match_strength"}
COST_STAGES = ("identity", "rescue", "screen", "classify", "read", "follow_up", "check")


def expected_keys(catalog: Catalog, state: OrgState, category_label: str) -> list[str]:
    cat = catalog.category_by_label(category_label)
    keys = catalog.common_keys() + catalog.category_keys(cat.code if cat else None)
    return [k for k in keys if k not in NOT_EXPECTED]


def provenance(state: OrgState, decisions: list[Decision]) -> list[list[Any]]:
    """Where each value of the final row comes from: one line per filled field.

    A value the agent did not touch is the sheet's own, and is said to be unverified unless
    this run found the same value on a page: nothing is called verified that was not."""
    by_key = {d.key: d for d in decisions if d.status in ("written", "added", "same")}
    out = []
    for key, value in final_values(state, decisions).items():
        if blank(value) or key in NEVER_FILLED:
            continue
        d = by_key.get(key)
        if d is None:
            basis = SHEET_VALUE
        elif key in DERIVED:
            basis = "derived by code"
        elif d.status == "same":
            basis = FOUND_AGAIN
        elif d.status == "added":
            basis = ADDED_TO
        else:
            basis = FOUND
        out.append([key, str(value), basis, d.quote if d else "", d.url if d else "",
                    state.read_on if d and d.url else "", d.check if d else ""])
    return out


def write_output(src: Path, out: Path, sheet: str, catalog: Catalog,
                 results: list[tuple[OrgState, list[Decision]]],
                 issues: list[Issue] = ()) -> dict[str, int]:
    """``issues``: what the whole-inventory checks found (reconcile.py)."""
    if Path(out).resolve() == Path(src).resolve():
        raise ValueError("the output must be a new file; the input is never overwritten")
    wb = openpyxl.load_workbook(src)
    ws = wb[sheet]
    header = {str(c.value).strip(): c.column for c in ws[1] if c.value}
    for name in REPORT_SHEETS:
        if name in wb.sheetnames:
            del wb[name]
    evidence = _sheet(wb, "AI evidence", ["Rows", "Organization", "Field", "Value written",
                                          "Source URL", "Quote", "Opus check", "Note"])
    proposed = _sheet(wb, "AI proposed changes", ["Rows", "Organization", "Field",
                                                  "Current value", "Value found",
                                                  "Source URL", "Quote", "Opus check"])
    review = _sheet(wb, "AI review", ["Rows", "Organization", "Field", "Current value",
                                      "Value found", "Why it needs a person", "Source URL",
                                      "Quote", "Opus check"])
    rejected = _sheet(wb, "AI not written", ["Rows", "Organization", "Field", "Value",
                                             "Why not written", "Source URL", "Quote",
                                             "Opus check"])
    complete = _sheet(wb, "AI completeness", ["Rows", "Organization", "Category",
                                              "Fields", "Filled before", "Filled after",
                                              "Still not found", "Notes"])
    costs = _sheet(wb, "AI run cost", ["Organization", *COST_STAGES, "Total (USD)"])
    screening = _sheet(wb, "AI screening", ["Rows", "Organization", "Kind", "Status",
                                            "Official name", "Enriched", "Note",
                                            "Checked from", "Source URL", "Quote",
                                            "Successor"])
    # Three separate answers: an eligible entry is not thereby complete, nor verified.
    admitted = _sheet(wb, "AI admission", ["Rows", "Organization", "Directory eligibility",
                                           "Why", "Verification", "Missing",
                                           "Values to correct"])
    origin = _sheet(wb, "AI provenance", ["Rows", "Organization", "Field", "Value", "Basis",
                                          "Quote", "Source URL", "Page read on", "Check"])
    checks = _sheet(wb, "AI reconciliation", ["Rows", "Organization", "Check", "Finding",
                                              "Level"])
    for i in issues:
        checks.append([i.ref, i.name, i.check, i.detail, i.level])
    counts = {"written": 0, "added": 0, "proposed": 0, "review": 0, "not_written": 0,
              "same": 0}
    for state, decisions in results:
        rows = ", ".join(str(r) for r in state.rows)
        after = dict(state.values)
        for d in decisions:
            counts[d.status] = counts.get(d.status, 0) + 1
            if d.status in ("written", "added"):
                col = header.get(d.key)
                if col is None:
                    continue
                for r in state.rows:
                    cell = ws.cell(row=r, column=col)
                    # A list gains items after its own (added); other filled cells stay.
                    if blank(cell.value) or d.status == "added" \
                            or d.key in ("classification_note", "source_urls"):
                        cell.value = d.value
                        cell.fill = FILLED
                after[d.key] = d.value
                evidence.append([rows, state.name, d.key, d.value, d.url, d.quote, d.check,
                                 d.why])
            elif d.status == "proposed":
                proposed.append([rows, state.name, d.key, str(state.values.get(d.key)),
                                 d.value, d.url, d.quote, d.check])
            elif d.status == "review":
                current = state.values.get(d.key)
                review.append([rows, state.name, d.key, "" if blank(current) else str(current),
                               d.value, d.why, d.url, d.quote, d.check])
            elif d.status == "not_written":
                rejected.append([rows, state.name, d.key, d.value, d.why, d.url, d.quote,
                                 d.check])
        for r in state.rejected:
            rejected.append([rows, state.name, r["key"], str(r["value"]), r["why"],
                             r.get("url", ""), r.get("quote", ""), ""])
        category = str(after.get("category") or "")
        keys = expected_keys(catalog, state, category)
        before_n = sum(not blank(state.values.get(k)) for k in keys)
        after_n = sum(not blank(after.get(k)) for k in keys)
        missing = [k for k in keys if blank(after.get(k))]
        complete.append([rows, state.name, category, len(keys), before_n, after_n,
                         "; ".join(missing), "; ".join(state.notes)])
        sc = state.screen or {}
        quote = (sc.get("evidence") or [{}])[0]
        screening.append([rows, state.name, sc.get("kind", "not checked"),
                          sc.get("status", ""), sc.get("official_name", ""),
                          "no - " + state.excluded.removeprefix("not enriched: ")
                          if state.excluded else "yes", sc.get("note", ""),
                          sc.get("source", ""), quote.get("url", ""), quote.get("quote", ""),
                          sc.get("successor", "")])
        may = admission(sc.get("kind", ""), sc.get("status", ""),
                        [i for i in issues if i.ref == rows], after, sc.get("successor", ""))
        lines = provenance(state, decisions)
        for line in lines:
            origin.append([rows, state.name, *line])
        # A list the agent only added to still holds the sheet's own, unverified items.
        sourced = sum(line[2] in (FOUND, FOUND_AGAIN) for line in lines)
        own = sum(line[2] in (SHEET_VALUE, ADDED_TO) for line in lines)
        admitted.append([rows, state.name, may.eligibility, "; ".join(may.reasons),
                         verification(sourced, own), "; ".join(may.missing),
                         "; ".join(may.to_correct)])
        counts[may.eligibility] = counts.get(may.eligibility, 0) + 1
        costs.append([state.name] + [round(state.costs.get(k, 0.0), 4) for k in COST_STAGES]
                     + [round(state.spent, 4)])
    total = sum(s.spent for s, _ in results)
    costs.append(["TOTAL", *[None] * len(COST_STAGES), round(total, 2)])
    for c in costs[costs.max_row]:
        c.font = Font(bold=True)
    wb.save(out)
    return counts


def _sheet(wb: Any, name: str, header: list[str]):
    ws = wb.create_sheet(name)
    ws.append(header)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    return ws
