"""What UM6P needs, as the agents read it (18 Dec 2026, from UM6P's institutional deck;
21 Dec 2026: updated from the 2026 institutional deck, see "sources" in the JSON).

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


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").casefold()))


# Words that make a request one about AI, and words a term may share with the request
# without naming its field.
_AI_WORDS = {"ai", "artificial", "intelligence", "machine", "learning", "ml"}
_LINK_WORDS = {"for", "in", "of", "and", "the", "a"}


def _is_ai(words: set[str]) -> bool:
    return "ai" in words or "ml" in words or {"artificial", "intelligence"} <= words or \
        {"machine", "learning"} <= words


def terms_for(sector_codes=(), text: str = "", limit: int = 8) -> tuple[str, ...]:
    """UM6P's words for the subject a request names. Empty when it names none.

    A theme counts only when the request's own words name it: one of its
    ``request_words``, or one of its terms. Its sectors alone never count (22 Dec 2026
    test: words given by field widened the subject), so ``sector_codes`` is no longer
    read; callers still pass it.

    A request about AI is about AI itself or AI in a field, so a field's words widen it
    (22 Dec 2026 test: "AI in healthcare" planned medical devices, "AI in Education"
    data-science training courses). It gets only the terms that are AI in a field it
    names ("AI for agriculture" for AI in agriculture), else none.

    Themes in UM6P's order; inside a theme the words sharing a word with the request
    come first."""
    del sector_codes  # kept in the signature for callers; see above
    said = _words(text)
    low = (text or "").casefold()
    if _is_ai(said):
        out = [term for theme in themes() for term in theme.get("vocabulary") or ()
               if _is_ai(_words(term)) and (_words(term) - _AI_WORDS - _LINK_WORDS) & said]
        return tuple(dict.fromkeys(out))[:limit]
    out = []
    for theme in themes():
        vocab = list(theme.get("vocabulary") or ())
        if said & {w.casefold() for w in theme.get("request_words") or ()} or \
                any(term.casefold() in low for term in vocab):
            out.extend(sorted(vocab, key=lambda term: not (_words(term) & said)))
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


# ---------------------------------------------------------------- every agent
# 18 Dec 2026 (GHUS): every agent - discovery, Light Pull, Complete and Update, the update
# agent, Deep Pull, Explore and Map, Ask - reads the same short description of the UM6P /
# OCP ecosystem, with one line on how its own task uses it. It is added once, where the
# agents' calls are made (agents/common/llm.py, src/map_agent/costs.py, src/generate.py,
# src/router.py, the web-search provider), at the start of the system prompt, which is the
# part of a call reused (cached) between calls. Nothing an agent returns changes shape.

CONTEXT_HEADER = "Background: the UM6P / OCP ecosystem GHUS works for"

CONTEXT_RULE = (
    "Use this background to understand UM6P and OCP names, to recognise what matters to the "
    "team, and to aim searches. It is never evidence about anyone: a link with UM6P or OCP "
    "counts only when the sources in front of you state it. It never widens what was asked: "
    "the request and your own instructions below decide."
)

# What each kind of task does with the background.
ROLE_TIPS = {
    "plan": ("For searches: use UM6P's own words for the field and its programmes' subjects "
             "where they fit the request, so the searches reach the specialist pages, labs, "
             "startups and events the team wants."),
    "judge": ("For judging: an organisation, person or event doing what one of UM6P's themes or "
              "programmes needs is closer to what the team wants; a page naming a UM6P or OCP "
              "unit is about UM6P or OCP. Judge the request first, as instructed."),
    "read": ("For reading: a page naming one of UM6P's units, programmes or hubs (for example "
             "Green Energy Park, Africa Business School, Filaha Innovation, UM6P New York) names "
             "UM6P; one naming OCP Africa, OCP Nutricrops or the OCP Foundation names OCP. Report "
             "such a link only as the page states it."),
    "classify": ("For classifying: UM6P's units, schools, programmes and hubs are parts of UM6P, "
                 "and OCP's units are parts of OCP."),
    "write": ("For writing: never mention UM6P or OCP unless the sources state a link; the "
              "background only helps you read their names correctly."),
    "answer": ("For answering: read questions that name UM6P units, programmes, hubs or themes "
               "with this background, and answer only from the records and sources given."),
}

# Tool names (the backend's calls) by the kind of task; any other call is a "read".
_TOOL_ROLES = {
    "plan": ("record_search_topics", "generate_open_web_queries", "people_search_terms",
             "web_search"),
    "judge": ("triage_open_web_candidates", "record_actor_rubric_and_record",
              "record_event_rubric_and_record", "record_person_rubric_and_record",
              "list_named_organisations", "record_named_organisations"),
    "classify": ("classify_actor_category", "classify_actor_category_type",
                 "classify_existing_actor_category_type", "classify_record_kind",
                 "classify_sector"),
    "write": ("write_description",),
}


def role_for(tool_name: str | None) -> str:
    name = str(tool_name or "")
    for role, names in _TOOL_ROLES.items():
        if name in names:
            return role
    return "read"


def _themes_line() -> str:
    return "; ".join(f"{t['name']} ({', '.join(t['vocabulary'][:5])})" for t in themes())


@lru_cache(maxsize=1)
def ecosystem_brief() -> str:
    """The deck's description of UM6P and OCP, short and the same for every call."""
    data = profile()
    eco = data.get("ecosystem") or {}
    us = data.get("us_partners") or {}
    partners = us.get("readable") or []
    lines = [eco[k]["text"] for k in ("ocp", "um6p", "infrastructure", "industry", "sites",
                                      "hubs", "entrepreneurship", "networks", "sustainability")
             if k in eco]
    lines.append("UM6P's research themes and their words: " + _themes_line() + ".")
    lines.append("Distinctive UM6P unit names: " + units_line() + ".")
    if partners:
        lines.append("US universities shown as UM6P partners (logos, kind of link not stated): "
                     + ", ".join(partners) + ".")
    if us.get("companies"):
        lines.append("US companies the deck names as partners: " + "; ".join(
            f"{c['name']} ({c['link']})" for c in us["companies"]) + ".")
    lines.append("What the team looks for in the US: " + "; ".join(
        n["name"] for n in data.get("needs") or ()) + ".")
    return "\n".join(f"- {line}" for line in lines)


# Closes the background, so the agent's own instructions after it can be told apart.
CONTEXT_END = "(End of background. Your own instructions follow.)"


def context_text(role: str = "read") -> str:
    tip = ROLE_TIPS.get(role, ROLE_TIPS["read"])
    return f"{CONTEXT_HEADER}\n{ecosystem_brief()}\n{CONTEXT_RULE}\n{tip}\n\n{CONTEXT_END}"


def with_context(system, role: str = "read"):
    """The system prompt with the background first. A string stays a string; a list of
    blocks gets one more block in front (its own cache marks are kept). Added once."""
    text = context_text(role)
    if isinstance(system, list):
        if system and isinstance(system[0], dict) and \
                str(system[0].get("text", "")).startswith(CONTEXT_HEADER):
            return system
        return [{"type": "text", "text": text}, *system]
    system = str(system or "")
    if system.startswith(CONTEXT_HEADER):
        return system
    return f"{text}\n\n{system}" if system else text
