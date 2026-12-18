"""What UM6P needs, as the agents read it (18 Dec 2026, from UM6P's institutional deck).

``um6p_profile.json`` holds what the deck gives: UM6P's research themes, the names of
its units, the kinds of US partner it wants ("needs") and the saved requests that
search for them. It GUIDES the agents - where to look and what to rank first - and is
never evidence about a record: a record's UM6P/OCP Connection still needs a page that
states it.

Four uses read it:
  1. ``entity_pattern``: the UM6P/OCP Connection check knows UM6P's units by name, so a
     page saying "partnered with Green Energy Park" is no longer thrown away.
  2. ``standing_requests``: saved Find requests per need (scripts/um6p_standing_requests.py),
     saved Paused until a person resumes them.
  3. ``terms_for``: the topic step gets UM6P's own words for the request's field.
  4. ``need_names`` / ``needs_brief``: the scoring call names the needs a page could
     serve, with the page's words; it adds to engagement priority and to why a record
     matched.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

PROFILE_PATH = Path(__file__).with_name("um6p_profile.json")

# The names the connection check has always known.
CORE_NAMES = ("um6p", "ocp", "innovx", "mohammed vi polytechnic", "mohammed 6 polytechnic",
              "universite mohammed vi", "université mohammed vi", "office cherifien",
              "office chérifien")


@lru_cache(maxsize=1)
def profile() -> dict:
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


def recognised_unit_names() -> tuple[str, ...]:
    """Unit names distinctive enough to show a UM6P unit on their own (see ``unit_rule``)."""
    names: list[str] = []
    for unit in profile().get("units") or ():
        if unit.get("recognised"):
            names.append(unit["name"])
        if unit.get("recognised_aliases", unit.get("recognised")):
            names.extend(unit.get("aliases") or ())
    return tuple(dict.fromkeys(n for n in names if n.strip()))


def _name_regex(name: str) -> str:
    """A name as a pattern: any spacing, '&' or 'and', straight or curly apostrophe."""
    words = re.split(r"\s+", name.strip())
    parts = []
    for word in words:
        if word == "&":
            parts.append(r"(?:&|and)")
        else:
            parts.append(re.escape(word).replace("'", "['’]").replace(r"\-", r"[-\s]?"))
    return r"\s+".join(parts)


@lru_cache(maxsize=1)
def entity_pattern() -> re.Pattern:
    """UM6P, OCP, INNOVX or one of UM6P's recognised units, named in a text."""
    # The core names match as they always did ("UM6P-led", "OCP's"); a unit name must
    # stand as its own words, so "1337 Labs" is not found inside another name.
    core = "|".join(re.escape(n) for n in CORE_NAMES)
    units = "|".join(_name_regex(n)
                     for n in sorted(recognised_unit_names(), key=len, reverse=True))
    return re.compile(rf"\b(?:{core})|(?<!\w)(?:{units})(?!\w)", re.I)


def units_line(limit: int | None = None) -> str:
    """UM6P's distinctive unit names, for a reader's instruction."""
    names = [u["name"] for u in profile().get("units") or () if u.get("recognised")]
    return ", ".join(names[:limit] if limit else names)


def themes() -> list[dict]:
    return list(profile().get("themes") or ())


def terms_for(sector_codes=(), text: str = "", limit: int = 8) -> tuple[str, ...]:
    """UM6P's words for the fields a request names: its sectors, or a theme's own words
    in its title. Empty when the request is outside every theme."""
    codes = {str(c).upper() for c in sector_codes or ()}
    low = (text or "").casefold()
    out: list[str] = []
    for theme in themes():
        hit = codes & {c.upper() for c in theme.get("sector_codes") or ()}
        if not hit and low:
            hit = any(term.casefold() in low for term in theme.get("vocabulary") or ())
        if hit:
            out.extend(theme.get("vocabulary") or ())
    return tuple(dict.fromkeys(out))[:limit]


def need_names() -> list[str]:
    return [n["name"] for n in profile().get("needs") or ()]


def needs_brief() -> list[dict]:
    """The needs as the scoring call reads them: name, what kind, for whom, the themes'
    subjects. Short, the same for every page (it sits in the cached part)."""
    by_key = {t["key"]: t for t in themes()}
    rows = []
    for need in profile().get("needs") or ():
        subjects = [term for key in need.get("themes") or ()
                    for term in (by_key.get(key) or {}).get("vocabulary", ())[:4]]
        rows.append({"name": need["name"], "kind": need["kind"], "for": need.get("for", ""),
                     "subjects": subjects})
    return rows


NEEDS_RULE = (
    "um6p_needs lists what UM6P (Mohammed VI Polytechnic University, Morocco) looks for "
    "in US organisations. In um6p_matches name each need this organisation could serve, "
    "only from that list, with the page's own words showing why (what it does that the "
    "need asks for). Empty when none fits. This is a fit, not a connection: it never "
    "says the organisation works with UM6P, and it never fills the record."
)


def standing_requests() -> list[dict]:
    return list(profile().get("standing_requests") or ())
