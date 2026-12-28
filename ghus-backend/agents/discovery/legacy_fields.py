"""Discovery's free-text organisation fields, held to the page (14 Dec 2026).

The discovery record still carries the old free-text columns. They are read from one
page with no quote, so on their own they could carry a fact the page does not state.
Two rules, applied by code to every discovery record (no model call):

* ``NEVER_FROM_DISCOVERY`` are never filled by discovery:
  - ``estimated_trl``: only a stage or TRL the organisation or a reliable source
    publishes counts (approved rule), and that is read, with its quote, by the Light
    Pull's Stage or TRL box - never estimated from one page;
  - ``funding_summary``: its approved definition says it is built from the Funding
    Signal entries only, never researched separately (``funding_derivations``).
* ``CHECKED_TEXT`` are kept only as far as the page supports them: each sentence must
  be on the page or have 80% of its words there (``page_facts.grounded_sentences``);
  a short label must have every word of three or more letters on the page. What the
  page does not support is dropped, never kept as a guess.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

NEVER_FROM_DISCOVERY = ("estimated_trl", "funding_summary")
CHECKED_TEXT = ("primary_technical_focus", "technical_approach", "current_activities",
                "technology_ip_notes", "key_constraints", "primary_lifecycle_role",
                "actor_type_raw")
_WORD = re.compile(r"[a-z0-9]+")


def _label_on_page(value: str, page_words: set[str]) -> bool:
    words = [w for w in _WORD.findall(value.casefold()) if len(w) > 2]
    return bool(words) and all(w in page_words for w in words)


def ground_record(record: Mapping, page: str) -> tuple[dict, list[str]]:
    """The record with only what the page supports, and the fields changed or dropped."""
    from agents.discovery.page_facts import grounded_sentences

    out, changed = dict(record), []
    for key in NEVER_FROM_DISCOVERY:
        if out.get(key) not in (None, "", [], {}):
            changed.append(key)
        if key in out:
            out[key] = None
    page_words = set(_WORD.findall(str(page or "").casefold()))
    for key in CHECKED_TEXT:
        value = " ".join(str(out.get(key) or "").split())
        if not value:
            continue
        kept = grounded_sentences(value, page)
        if not kept and _label_on_page(value, page_words):
            kept = value
        if kept != value:
            changed.append(key)
            out[key] = kept or None
    return out, changed
