"""Funding boxes worked out by code from the checked funding facts (14 Dec 2026).

Agent optimization 9.6. The approved definition of ``funding_summary`` says it is
"generated from the Funding Signal entries only - never researched separately", and
``main_funders`` names the funders of those same entries. Both are therefore built here
from what the reader already checked, with no model call and no new search:

* only entries the organisation RECEIVED count (never money it distributed, administered,
  announced or offered, and never a consortium's award);
* a funder, an amount or a year appears only when an entry states it;
* no total is ever added up: a total is given only when one entry states it as a total;
* each derived box carries the funding entries' own quotes and page, and says it was
  derived, so Review sees where it came from.

A box the reader found on its own pages is never replaced.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from agents.common.fact_parts import entries_of

DERIVED_FROM = "funding_signal"


def received_entries(value) -> list[Mapping]:
    """The funding entries this organisation received itself."""
    out = []
    for entry in entries_of(value) if isinstance(value, (list, Mapping)) else []:
        if not isinstance(entry, Mapping):
            continue
        role = str(entry.get("role") or "received").casefold()
        if role != "received" or any("consortium" in str(k).casefold() for k in entry):
            continue
        out.append(entry)
    return out


def funders(entries: Sequence[Mapping]) -> list[str]:
    seen, out = set(), []
    for entry in entries:
        name = " ".join(str(entry.get("funder") or "").split())
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    return out


def _years(entries: Sequence[Mapping]) -> list[int]:
    years = []
    for entry in entries:
        found = re.search(r"\b(19|20)\d{2}\b", str(entry.get("date") or ""))
        if found:
            years.append(int(found.group(0)))
    return sorted(years)


def summary(entries: Sequence[Mapping]) -> str | None:
    """One sentence from the received entries alone; None when they name no funder."""
    names = funders(entries)
    if not names:
        return None
    shown = names[:4]
    who = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]
    more = f" and {len(names) - 4} other funder{'s' if len(names) - 4 > 1 else ''}" \
        if len(names) > 4 else ""
    years = _years(entries)
    when = "" if not years else (f" in {years[0]}" if years[0] == years[-1]
                                 else f" between {years[0]} and {years[-1]}")
    count = len(entries)
    return (f"Funded by {who}{more}{when} ({count} documented "
            f"{'entry' if count == 1 else 'entries'} in Funding Signal).")


def derive(evidence: dict, wanted: Sequence[str]) -> list[str]:
    """Add main_funders and funding_summary to ``evidence`` when asked and not found;
    returns the boxes derived."""
    source = evidence.get(DERIVED_FROM) or {}
    if source.get("collection_state") != "found":
        return []
    entries = received_entries(source.get("value"))
    if not entries:
        return []
    made = []
    values = {"main_funders": ({"funders": funders(entries)} if funders(entries) else None),
              "funding_summary": summary(entries)}
    for key, value in values.items():
        if key not in wanted or not value:
            continue
        if (evidence.get(key) or {}).get("collection_state") == "found":
            continue                          # what a page states is never replaced
        evidence[key] = {**{k: v for k, v in source.items()
                            if k in ("quotes", "source_url", "source_type", "confidence",
                                     "entry_sources", "checked_at")},
                         "collection_state": "found", "value": value,
                         "derived_from": DERIVED_FROM}
        made.append(key)
    return made
