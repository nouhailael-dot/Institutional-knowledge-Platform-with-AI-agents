"""Complete and Update: bring every field of a record up to date (GHUS, 2 Dec 2026).

The Data Feed's "Complete and Update" option. For each record of an import -
organization, event or person - COMPASS reads what the record's own pages (and,
when they are silent, a web search) state about every field the approved field
definitions document defines (``field_definitions``), then decides, field by
field, with one rule shared by the three record types (``decide``):

* empty field                      -> filled with the value read;
* field that holds several values  -> the new values are added, none removed;
* same value                       -> confirmed (kept);
* different value, from the file or
  from data already recorded       -> replaced (GHUS 2 Dec 2026: "it is okay to
                                      overwrite old or outsourced data"); the value
                                      it replaces stays in the report and the
                                      record's history;
* value a GHUS person set          -> kept; the new value is proposed;
* identity field (name, website,
  category, dates of an event)     -> never changed here; a difference is reported.

Nothing is inferred: a value counts only when the model quotes the sentence that
states it and that quote is found on the page it names (``quote_on_page``), the
same evidence rule as the Light Pull. Fields the document defines but today's
database has no place for are read and reported, never written.

Organizations use the organization readers (``update_reader``: own site, public
registers, searches); this module reads events and people, and holds the rule.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable, Mapping, Sequence

from agents.collection import field_definitions as defs

# What happened to one field.
FILLED, APPENDED, REPLACED, CONFIRMED = "filled", "appended", "replaced", "confirmed"
PROPOSED, IDENTITY_DIFFERS, NOT_FOUND, UNCHANGED = (
    "proposed", "identity_differs", "not_found", "unchanged")
WRITES = frozenset({FILLED, APPENDED, REPLACED})

# Where a current value came from.
FROM_FILE, FROM_RECORD, FROM_GHUS = "file", "record", "ghus"

# Read wide (GHUS, 2 Dec 2026: a higher ceiling for more and better data): up to
# eight pages - the record's own, then what two searches find naming it in full.
MAX_PAGES = 8
PAGE_CHARS = 16000
MAX_TOKENS = 6000
# The searches, after the record's own pages: one for the record, one for the
# details its own pages often leave out.
SEARCHES = {
    "event": ('"{title}" {context}', '"{title}" speakers agenda registration sponsors'),
    "person": ('"{title}" {context}', '"{title}" profile biography research'),
}


# ------------------------------------------------------------------ the rule

def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value in ([], {})


def _items(value: Any) -> list[str]:
    if _empty(value):
        return []
    if isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = re.split(r"\s*[;\n]\s*", str(value))
    return [" ".join(str(v).split()) for v in raw if str(v).strip()]


def _same(a: Any, b: Any) -> bool:
    norm = lambda v: re.sub(r"[^a-z0-9]+", " ", str(v).casefold()).strip()
    return norm(a) == norm(b)


@dataclass
class Change:
    field: str
    action: str
    value: Any = None            # what the field holds after the decision
    previous: Any = None         # what it held before
    proposed: Any = None         # a value read but not written (identity, GHUS, weak)
    source_url: str | None = None
    quote: str | None = None
    previous_from: str | None = None

    @property
    def writes(self) -> bool:
        return self.action in WRITES


def decide(record_type: str, key: str, current: Any, found: Mapping[str, Any] | None, *,
           current_from: str | None = None) -> Change:
    """One field: what it holds now, what the pages state, and what is kept.

    ``found`` is the checked evidence ({"value", "source_url", "quote",
    "confidence"}) or None when the pages state nothing about the field.
    ``current_from`` says who set the current value (FROM_FILE, FROM_RECORD,
    FROM_GHUS).
    """
    had = not _empty(current)
    base = dict(field=key, previous=current if had else None, previous_from=current_from if had else None)
    if not found or _empty(found.get("value")):
        return Change(action=UNCHANGED if had else NOT_FOUND, value=current if had else None, **base)
    new, evidence = found["value"], dict(source_url=found.get("source_url"), quote=found.get("quote"))
    if not had:
        return Change(action=FILLED, value=new, **base, **evidence)
    if defs.is_list(record_type, key):
        old = _items(current)
        added = [v for v in _items(new) if not any(_same(v, o) for o in old)]
        if not added:
            return Change(action=CONFIRMED, value=current, **base, **evidence)
        return Change(action=APPENDED, value=old + added, **base, **evidence)
    if _same(current, new):
        return Change(action=CONFIRMED, value=current, **base, **evidence)
    if defs.is_identity(record_type, key):
        return Change(action=IDENTITY_DIFFERS, value=current, proposed=new, **base, **evidence)
    if current_from == FROM_GHUS or str(found.get("confidence") or "").lower() == "low":
        return Change(action=PROPOSED, value=current, proposed=new, **base, **evidence)
    return Change(action=REPLACED, value=new, **base, **evidence)


def apply_changes(payload: Mapping[str, Any], changes: Sequence[Change]) -> dict[str, Any]:
    """The payload with every written change; nothing else is touched."""
    out = dict(payload)
    for change in changes:
        if change.writes:
            out[change.field] = change.value
    return out


def report(changes: Sequence[Change], *, not_stored: Mapping[str, Any] | None = None,
           pages: Sequence[str] = (), error: str | None = None, cost_usd: float = 0.0) -> dict:
    """What a completion did, kept with the import (Import History shows it)."""
    def row(c: Change) -> dict:
        return {k: v for k, v in {
            "field": c.field, "action": c.action, "value": c.value, "previous": c.previous,
            "previous_from": c.previous_from, "proposed": c.proposed,
            "source_url": c.source_url, "quote": c.quote}.items() if v not in (None, "", [])}
    counts: dict[str, int] = {}
    for c in changes:
        counts[c.action] = counts.get(c.action, 0) + 1
    return {"fields": [row(c) for c in changes], "counts": counts,
            "read_but_not_stored": dict(not_stored or {}), "pages_read": list(pages),
            "error": error, "cost_usd": round(cost_usd, 4),
            "definitions": defs.document()}


# ---------------------------------------------------------------- reading

# Where a record's own pages are, by record type.
PAGE_FIELDS = {
    "event": ("website", "registration_url", "source_url"),
    "person": ("bio_url", "source_url", "linkedin_url"),
}
NEVER_READ = frozenset({"ghus_notes", "source_url"})


def _title(record_type: str, payload: Mapping[str, Any]) -> str:
    if record_type == "person":
        name = " ".join(str(payload.get(k) or "").strip() for k in ("first_name", "last_name")).strip()
        return name or str(payload.get("name") or "")
    return str(payload.get("name") or payload.get("title") or "")


def _context(record_type: str, payload: Mapping[str, Any]) -> str:
    keys = ("affiliation", "role") if record_type == "person" else ("organizer", "city", "start_date")
    return " ".join(str(payload.get(k) or "") for k in keys).strip()


SYSTEM = (
    "You complete and update one record for GHUS's ecosystem directory from the web pages "
    "given. For every field listed, report what the pages STATE about this exact {kind} - "
    "never a guess, an estimate, or a value about another {kind}. A value counts only with "
    "the exact sentence from the page that states it (quote) and that page's address "
    "(source_url, one of the pages given). If the pages say nothing about a field, mark it "
    "not_stated. The current values are given only so you can say whether the pages confirm "
    "or change them; never copy a current value as if the page stated it. Dates are written "
    "YYYY-MM-DD. Follow each field's definition exactly: it is GHUS's approved definition.")


def _schema(fields: Sequence[str]) -> dict:
    one = {"type": "object", "additionalProperties": False,
           "properties": {"state": {"type": "string", "enum": ["found", "not_stated"]},
                          "value": {"type": ["string", "array", "null"],
                                    "items": {"type": "string"}},
                          "quote": {"type": ["string", "null"]},
                          "source_url": {"type": ["string", "null"]},
                          "confidence": {"type": "string", "enum": ["high", "medium", "low"]}},
           "required": ["state"]}
    return {"type": "object", "additionalProperties": False,
            "properties": {f: one for f in fields}, "required": list(fields)}


@dataclass
class RecordRead:
    evidence: dict[str, dict] = field(default_factory=dict)
    rejected: dict[str, str] = field(default_factory=dict)
    pages: list[str] = field(default_factory=list)
    error: str | None = None


class RecordReader:
    """Reads an event's or a person's own pages (and, if they have none or say too
    little, the pages a web search finds that name them in full) against the
    approved definitions, and keeps only answers whose quote is on their page."""

    def __init__(self, client, fetch: Callable[[str], Any], *,
                 search: Callable[[str], list] | None = None, max_pages: int = MAX_PAGES):
        self.client, self.fetch, self.search, self.max_pages = client, fetch, search, max_pages

    def _pages(self, record_type: str, payload: Mapping[str, Any]) -> list[tuple[str, str]]:
        from agents.collection.light_pull_reader import _page_text

        urls = [str(payload.get(k) or "").strip() for k in PAGE_FIELDS[record_type]]
        urls = [u for u in dict.fromkeys(urls) if u.startswith("http")]
        title = _title(record_type, payload)
        if self.search is not None and title:
            for query in SEARCHES[record_type]:
                try:
                    hits = self.search(query.format(
                        title=title, context=_context(record_type, payload)).strip()) or []
                except Exception:  # noqa: BLE001 - a failed search leaves the own pages
                    hits = []
                for hit in hits:
                    url = str(getattr(hit, "url", None)
                              or (hit.get("url") if isinstance(hit, dict) else "") or "")
                    text = " ".join(str(getattr(hit, k, "") or "") for k in ("title", "snippet"))
                    if url.startswith("http") and title.casefold() in text.casefold():
                        urls.append(url)
        # LinkedIn is not readable without signing in: never fetched, never counted.
        urls = [u for u in dict.fromkeys(urls) if "linkedin.com" not in u]
        pages = []
        for url in urls[: self.max_pages]:
            try:
                doc = self.fetch(url)
            except Exception:  # noqa: BLE001 - one page must not stop the others
                continue
            text = _page_text(getattr(doc, "content", "") or "", PAGE_CHARS)
            if text.strip():
                pages.append((str(getattr(doc, "url", url) or url), text))
        return pages

    def read(self, record_type: str, payload: Mapping[str, Any],
             criteria: Mapping[str, str]) -> RecordRead:
        from agents.collection.light_pull_reader import quote_on_page

        result = RecordRead()
        fields = [k for k in criteria if k not in NEVER_READ]
        pages = self._pages(record_type, payload)
        result.pages = [url for url, _ in pages]
        if not pages:
            result.error = "No page of this record could be read."
            return result
        current = {k: payload.get(k) for k in fields if not _empty(payload.get(k))}
        kind = "person" if record_type == "person" else "event"
        user = "\n\n".join([
            f"The {kind}: {_title(record_type, payload)} ({_context(record_type, payload)})",
            "Fields and GHUS's approved definitions:\n" + "\n".join(
                f"- {k}: {criteria[k]}" for k in fields),
            "Current values (to confirm or change, never to copy):\n" + json.dumps(
                current, ensure_ascii=False, default=str),
            *[f"PAGE {url}\n{text}" for url, text in pages]])
        try:
            answer = self.client.extract_with_tool(
                system=SYSTEM.format(kind=kind), user=user, tool_name="record_fields",
                tool_description="What the pages state about each field, with the quote.",
                input_schema=_schema(fields), max_tokens=MAX_TOKENS) or {}
        except Exception as exc:  # noqa: BLE001
            result.error = f"{type(exc).__name__}: {exc}"[:300]
            return result
        texts = dict(pages)
        for key in fields:
            item = answer.get(key) or {}
            if item.get("state") != "found" or _empty(item.get("value")):
                continue
            url, quote = str(item.get("source_url") or ""), str(item.get("quote") or "")
            page = texts.get(url)
            if page is None or not quote_on_page(quote, page):
                result.rejected[key] = "the quote was not found on the page it names"
                continue
            result.evidence[key] = {"value": item["value"], "quote": quote, "source_url": url,
                                    "confidence": item.get("confidence") or "medium"}
        return result


def complete_record(record_type: str, payload: Mapping[str, Any], reader: RecordReader, *,
                    existing: Mapping[str, Any] | None = None,
                    ghus_set: frozenset[str] = frozenset(), typed_by_ghus: bool = False,
                    record_replaceable: bool = False) -> tuple[dict, dict]:
    """One event or person: (the payload to store, its completion report).

    ``existing`` holds the directory record's current values when the row matches
    one (an update); a field the file leaves empty is compared with it.

    * Values from a spreadsheet are old or outside data: a newer stated value
      replaces them. Values a GHUS person typed (``typed_by_ghus``: the Data Feed
      form) and fields in ``ghus_set`` are only proposed - the writer's rule
      (decisions._fact_creator_class: ghus_manual is a person's value).
    * A value already stored on the matched record is replaced only when the
      record's writer can replace it (``record_replaceable``); today events are
      absorbed and people linked, which fill empty fields only, so such a change is
      reported as proposed, never claimed as written.
    """
    criteria = defs.criteria(record_type)
    # Fields the document defines but today's database cannot hold: read and
    # reported (with their quote), never written.
    extra = {d.doc_key: d.definition for d in defs.not_stored(record_type)
             if d.doc_key not in criteria and d.doc_key != "full_name"}
    meter = getattr(reader.client, "cost_meter", None)
    spent_before = float(getattr(meter, "spent_usd", 0.0) or 0.0)
    read = reader.read(record_type, payload, {**criteria, **extra})
    changes = []
    for key in criteria:
        if key in NEVER_READ:
            continue
        mine, theirs = payload.get(key), (existing or {}).get(key)
        if not _empty(mine):
            current, source = mine, (FROM_GHUS if typed_by_ghus else FROM_FILE)
        else:
            current, source = theirs, FROM_RECORD
        if key in ghus_set and not _empty(theirs):
            current, source = theirs, FROM_GHUS
        change = decide(record_type, key, current, read.evidence.get(key), current_from=source)
        if (source == FROM_RECORD and change.action in (REPLACED, APPENDED)
                and not record_replaceable):
            change = Change(field=key, action=PROPOSED, value=current, previous=current,
                            previous_from=FROM_RECORD, proposed=change.value,
                            source_url=change.source_url, quote=change.quote)
        changes.append(change)
    labels = {d.doc_key: d.label for d in defs.not_stored(record_type)}
    not_stored = {key: {"label": labels.get(key, key), **read.evidence[key]}
                  for key in extra if key in read.evidence}
    completed = apply_changes(payload, changes)
    spent = float(getattr(meter, "spent_usd", 0.0) or 0.0) - spent_before
    return completed, report(changes, not_stored=not_stored, pages=read.pages, error=read.error,
                             cost_usd=spent)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
