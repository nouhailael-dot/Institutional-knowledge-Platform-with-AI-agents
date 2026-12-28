"""A People request's description, read into what the search uses.

Monitor and Update -> New request -> People asks one question, "Who would you
like to find?", answered in a paragraph: expertise, roles, affiliations,
experience, preferences and exclusions (GHUS, 2026-10-29). People searches are
built from a few short themes, a role and, when named, an institution
(agents/discovery/search/people_targets.py), so the paragraph is read once,
when the request is previewed or created, into exactly those:

    themes       up to three short search phrases ("water reuse", ...)
    role         the professional role, when the description names one
    institution  one institution, only when the description restricts to it
    title        a short name for the request

Everything comes from the person's own words: nothing is added. The whole
description is kept on the request (discovery_options.brief).

14 Dec 2026 (agent optimization 2.1): the same call also lists every other
criterion the description states - the topics beyond the three searched, every
role, institution and place, and the requirements, preferences and exclusions -
kept on the request as discovery_options.criteria for scoring to check. Up to
three themes stay the search budget. A request that names only a role (no
expertise) is read too: its search falls back to the request's sectors.
One small Claude call; no web search.
"""

from __future__ import annotations

import re

MODEL = "claude-haiku-5-5"
PRICING = {"input_usd_per_million": 0.1, "output_usd_per_million": 0.5}
MAX_BRIEF = 2000
MAX_THEMES = 3
MAX_CRITERIA = 8
# Criteria kept for scoring, in the order the schema asks for them.
CRITERIA_KEYS = ("other_topics", "roles", "institutions", "places", "requirements",
                 "preferences", "exclusions")


def _list(description: str) -> dict:
    return {"type": "array", "maxItems": MAX_CRITERIA, "items": {"type": "string"},
            "description": description + " Each item in the description's own words; an "
                                         "empty list when it states none."}

_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "title": {"type": "string",
                  "description": "A short name for the request, at most 80 characters, "
                                 "e.g. 'Water reuse researchers in the Southwest'."},
        "themes": {"type": "array", "maxItems": MAX_THEMES,
                   "items": {"type": "string"},
                   "description": "The expertise to search for: short phrases of two to four "
                                  "words, each stated in the description. One or two is fine; "
                                  "never pad the list with broader or related topics. Empty "
                                  "only when the description names no expertise at all."},
        "role": {"type": ["string", "null"],
                 "description": "The professional role, if the description names one "
                                "(e.g. 'professor', 'program director'); else null."},
        "institution": {"type": ["string", "null"],
                        "description": "One institution, only if the description restricts the "
                                       "search to it; else null."},
        "other_topics": _list("Every other topic of expertise the description states beyond "
                              "the themes."),
        "roles": _list("Every professional role the description names."),
        "institutions": _list("Every institution or kind of institution the description "
                              "names, whether it restricts to it or only prefers it."),
        "places": _list("Every place the description names (a state, a city, a region)."),
        "requirements": _list("What a person must have: experience, credentials, "
                              "activities ('with field projects')."),
        "preferences": _list("What the description prefers without requiring it."),
        "exclusions": _list("What or whom the description excludes ('not pure "
                            "modelling')."),
    },
    "required": ["title", "themes", "role", "institution", *CRITERIA_KEYS],
}

_SYSTEM = (
    "You turn a request for people into search terms for GHUS, the UM6P Global Hubs team "
    "in the United States. Use only what the description says; never add a topic, role, "
    "place or institution it does not state. Themes are areas of expertise or research "
    "topics only - short phrases a search engine can match on a faculty or staff profile "
    "page. Preferences, experience, requirements and exclusions ('with field projects', "
    "'not pure modelling') are not themes, and neither are places: list them under their "
    "own criteria, so none of the request is lost. Answer only by calling the tool."
)


class BriefError(ValueError):
    """The description cannot be read into a search."""


def _clean(value: object, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit].strip()


def read_brief(brief: str, *, client=None) -> dict:
    """{title, themes, role, institution} from a People description."""

    text = _clean(brief, MAX_BRIEF)
    if len(text) < 10:
        raise BriefError("Describe who you would like to find in a sentence or two.")
    if client is None:
        from agents.common.llm import ClaudeToolClient

        client = ClaudeToolClient(MODEL, **PRICING)
    try:
        answer = client.extract_with_tool(
            system=_SYSTEM,
            user=f"<description>\n{text}\n</description>",
            tool_name="people_search_terms",
            tool_description="Return the search terms for this request.",
            input_schema=_SCHEMA,
            max_tokens=900,
        )
    except RuntimeError as exc:
        raise BriefError(f"The description could not be read just now: {exc}") from exc
    themes = []
    for theme in answer.get("themes") or []:
        cleaned = _clean(theme, 60)
        if cleaned and cleaned.casefold() not in {t.casefold() for t in themes}:
            themes.append(cleaned)
    role = _clean(answer.get("role"), 120) or None
    if not themes and not role:
        raise BriefError("Name the expertise or the role you are looking for in the "
                         "description.")
    title = _clean(answer.get("title"), 80) or _clean(text, 80)
    criteria = {}
    for key in CRITERIA_KEYS:
        items = []
        for item in answer.get(key) or []:
            cleaned = _clean(item, 120)
            if cleaned and cleaned.casefold() not in {i.casefold() for i in items}:
                items.append(cleaned)
        if items:
            criteria[key] = items[:MAX_CRITERIA]
    # A theme beyond the search budget is kept as a criterion, never dropped.
    extra = [t for t in themes[MAX_THEMES:]
             if t.casefold() not in {i.casefold() for i in criteria.get("other_topics", [])}]
    if extra:
        criteria["other_topics"] = [*criteria.get("other_topics", []), *extra][:MAX_CRITERIA]
    return {
        "title": re.sub(r"[.\s]+$", "", title),
        "themes": themes[:MAX_THEMES],
        "role": role,
        "institution": _clean(answer.get("institution"), 120) or None,
        "criteria": criteria,
    }


def apply_brief(fields: dict, *, client=None) -> dict:
    """A People draft whose description is read into its themes, role and name.

    Only a People draft with a description and no themes of its own is read;
    anything the person set explicitly (a name, a role, an institution) wins.
    """

    options = dict(fields.get("discovery_options") or {})
    brief = str(options.get("brief") or "").strip()
    if fields.get("discovery_entity") != "person" or not brief or fields.get("focus_terms"):
        return fields
    read = read_brief(brief, client=client)
    options["brief"] = _clean(brief, MAX_BRIEF)
    for key in ("role", "institution"):
        if read[key] and not options.get(key):
            options[key] = read[key]
    if read.get("criteria") and not options.get("criteria"):
        options["criteria"] = read["criteria"]
    return {**fields, "title": fields.get("title") or read["title"],
            "focus_terms": read["themes"], "discovery_options": options}
