"""What a good Complete and Update run brings, field by field (GHUS, 7 Dec 2026).

GHUS: "based on the field definitions the agent should know how a good run should
be and what information to bring". The approved definitions
(``field_definitions``) already say, for each field, what a complete value holds,
where it comes from and what never counts. This module turns those sentences
into rules the agents use three times:

* **plan**   - which kind of source owns the fact and which pages of a site hold
               it (``sources``, ``page_hints``), so the right pages are fetched;
* **read**   - a short brief per field, added to the prompt (``brief``);
* **check**  - the bar a value must clear to count (``grade``): a quote that
               states the role, a page of the right kind, the parts the
               definition requires. A value below its bar is **weak**: reported,
               never written, and it does not stop the agent from looking further.

Every rule names the words of the definition it encodes (``cites``); the tests
check those words are still in the approved document, so a change to a
definition shows which rule to look at. Nothing here is a definition of its own:
where a rule is stricter or looser than the document, its ``note`` says so.

``run_grade`` scores a finished run against the same standard - good, weak,
missing - with no hand-made answer key.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlsplit

from agents.common import um6p_profile

# ------------------------------------------------------------------ sources

# Kinds of source, as the plan and the brief name them.
EDITION_SITE = "the event's own site, the page for this edition"
STRUCTURED = "the event data built into the event's own pages (schema.org)"
ORGANIZER_NEWS = "the organizer's announcement of this edition"
SPONSOR_NEWS = "the sponsors' or partners' own announcements"
EMPLOYER_PROFILE = "their profile on their organization's own site"
EMPLOYER_SITE = "their organization's other pages"
OWN_WORK = "their documented work: projects, grants, publications they lead"
ORG_SITE = "the organization's own site"
REGISTERS = "public registers (IRS filings, SEC, USAspending, NSF, ROR, Wikidata)"
FUNDER_NEWS = "the funder's or awarding agency's announcement"
RELIABLE_THIRD_PARTY = "reliable third-party pages that name it"

# ------------------------------------------------------------------ the standard


@dataclass(frozen=True)
class Standard:
    record_type: str
    key: str                              # the field as the reader names it
    doc_key: str                          # the definition it comes from
    essential: bool = False               # a good run brings it whenever a source states it
    sources: tuple[str, ...] = ()         # best first
    page_hints: tuple[str, ...] = ()      # words in a page's address or link that point to it
    bring: str = ""                       # what a complete value holds, in a line
    roles: tuple[str, ...] = ()           # a quote must state one of these relations
    bar: tuple[str, ...] = ()             # named checks (see _BARS)
    cites: tuple[str, ...] = ()           # the definition's own words this encodes
    note: str = ""                        # where the rule departs from the document


_PLACE_HINTS = ("venue", "location", "travel", "hotel", "logistics", "plan-your-visit",
                "attend", "about", "dates")
_REGISTER_HINTS = ("register", "registration", "tickets", "ticket", "rsvp", "pricing",
                   "fees", "rates", "pass", "attend")
_ABOUT_HINTS = ("about", "overview", "who-we-are", "history", "organizer", "organiser",
                "host", "contact")
_SPONSOR_HINTS = ("sponsor", "sponsors", "sponsorship", "partners", "supporters")
_PARTNER_HINTS = ("partners", "exhibitors", "exhibit", "participants", "expo")
_SPEAKER_HINTS = ("speakers", "speaker", "presenters", "keynote", "faculty")
_PROGRAM_HINTS = ("agenda", "program", "programme", "schedule", "sessions", "tracks", "topics")
_PAST_HINTS = ("past", "previous", "archive", "history", "editions")
_PROFILE_HINTS = ("people", "staff", "faculty", "team", "directory", "profile", "profiles",
                  "bio", "experts", "leadership", "about")
_WORK_HINTS = ("research", "publications", "projects", "bio", "cv", "grants", "work")

# 8 Dec 2026 (GHUS V3): organizers, hosts, sponsors, partners and participants are told
# apart. "In partnership with" names a partner, and a venue host ("hosted at") is not an
# organizer: only a host that runs the event ("hosted by") is.
_ORGANIZER_ROLES = ("organized by", "organised by", "organizer", "organiser", "organizing",
                    "organising", "hosted by", "host organization", "host institution",
                    "hosts the", "is hosting", "presented by", "presents",
                    "convened by", "convenes", "produced by", "brought to you by",
                    "an event of", "an initiative of", "a program of", "a programme of",
                    "run by", "co-hosted", "cohosted", "co-host")
_SPONSOR_ROLES = ("sponsor", "sponsored", "sponsors", "sponsorship", "underwrit",
                  "supported by", "support from", "thank you to", "thanks to")
_PARTNER_ROLES = ("partner", "exhibitor", "exhibiting", "participant", "participating",
                  "in partnership with", "collaborat", "member", "host", "venue")
_FREQUENCY_ROLES = ("annual", "annually", "every year", "each year", "yearly", "biennial",
                    "every two years", "twice a year", "twice-yearly", "quarterly", "monthly",
                    "one-time", "inaugural", "first-ever", "edition", "held since", "since 19",
                    "since 20", "returns", "return", "again this year")

STANDARDS: dict[str, dict[str, Standard]] = {"event": {}, "person": {}, "actor": {}}


# UM6P's distinctive unit names, so a reader knows a page naming one names UM6P.
_UNITS = um6p_profile.units_line()


def _add(record_type: str, key: str, doc_key: str | None = None, **kw) -> None:
    STANDARDS[record_type][key] = Standard(record_type=record_type, key=key,
                                           doc_key=doc_key or key, **kw)


# ---- events -----------------------------------------------------------------

_add("event", "name", essential=True, sources=(EDITION_SITE,),
     bring="the official name as the organizer writes it, with its edition when part of the name",
     cites=("The event's official name as its organizer writes it",))
_add("event", "event_type", essential=True, sources=(EDITION_SITE, ORGANIZER_NEWS),
     page_hints=_ABOUT_HINTS, bring="one listed type, the organizer's own word or the closest",
     cites=("Choose the type the organizer uses",))
_add("event", "description", essential=True, sources=(EDITION_SITE, ORGANIZER_NEWS),
     page_hints=_ABOUT_HINTS,
     bring="purpose, organizer, main topics, kind of program, who it is for, what is notable "
           "about this edition",
     bar=("sentences:2",),
     cites=("its purpose, who organizes it, its main topics",),
     note="The definition asks for four to six sentences; the bar is two well-supported "
          "sentences, so a short true summary is not lost.")
_add("event", "sectors", sources=(EDITION_SITE,), page_hints=_ABOUT_HINTS,
     bring="one or two broad fields, the main one first",
     cites=("in one or two common words",))
_add("event", "themes", "topics", sources=(EDITION_SITE,), page_hints=_PROGRAM_HINTS,
     bring="specific subjects from the agenda or program, narrower than the sector",
     bar=("not_sector_only",),
     cites=("never repeat it alone", "Take it from the agenda or program"))
_add("event", "start_date", essential=True, sources=(STRUCTURED, EDITION_SITE, ORGANIZER_NEWS),
     page_hints=_PLACE_HINTS, bring="the first day of this edition",
     cites=("The first day of the edition you found",))
_add("event", "end_date", essential=True, sources=(STRUCTURED, EDITION_SITE, ORGANIZER_NEWS),
     page_hints=_PLACE_HINTS, bring="the last day of the same edition",
     cites=("The last day of the same edition",))
_add("event", "event_status", sources=(EDITION_SITE, ORGANIZER_NEWS),
     bring="Scheduled, Postponed, Cancelled, Unannounced or Completed",
     cites=("Write Postponed or Cancelled only when the organizer says so",))
_add("event", "recurring_pattern", "frequency", sources=(EDITION_SITE, ORGANIZER_NEWS),
     page_hints=_ABOUT_HINTS + _PAST_HINTS,
     bring="how often it is held, from the organizer's statement or past editions",
     roles=_FREQUENCY_ROLES, bar=("role_quote", "not_title_only"),
     cites=("Base it on the organizer's statement or on past editions you can see",),
     note="The event's name alone (\"Annual ...\") is not the organizer's statement: a "
          "quote that is only the title does not count.")
_add("event", "event_format", essential=True, sources=(STRUCTURED, EDITION_SITE),
     page_hints=_PLACE_HINTS + _REGISTER_HINTS, bring="In person, Online or Hybrid",
     cites=("Hybrid only when the source says",))
_add("event", "venue", essential=True, sources=(STRUCTURED, EDITION_SITE),
     page_hints=_PLACE_HINTS, bring="the building or site",
     cites=("The name of the building or site",))
_add("event", "city", essential=True, sources=(STRUCTURED, EDITION_SITE), page_hints=_PLACE_HINTS,
     bring="the city where it takes place", cites=("The city where it takes place",))
_add("event", "state_code", "state", sources=(STRUCTURED, EDITION_SITE), page_hints=_PLACE_HINTS,
     bring="the two-letter US state code", cites=("as its two-letter code",))
_add("event", "country", essential=True, sources=(STRUCTURED, EDITION_SITE),
     page_hints=_PLACE_HINTS, bring="the country's full English name",
     cites=("Write the country's full name in English",))
_add("event", "website", essential=True, sources=(EDITION_SITE,),
     bring="the event's own page, preferably this edition's",
     cites=("Not a listing site or news article",))
_add("event", "registration_url", essential=True, sources=(EDITION_SITE,),
     page_hints=_REGISTER_HINTS, bring="the registration page the official site links to",
     cites=("as the official site gives it",),
     note="A registration page on a ticketing platform counts when the official site "
          "links to it.")
_add("event", "registration_deadline", sources=(EDITION_SITE,), page_hints=_REGISTER_HINTS,
     bring="the last day to register, never an early-bird deadline, even the only one",
     cites=("Not an early-bird price deadline unless it's the only deadline",),
     note="8 Dec 2026 (GHUS V3): the document's exception for an only early-bird deadline "
          "is removed - an early-bird deadline is never the registration deadline.")
_add("event", "access_type", essential=True, sources=(EDITION_SITE, STRUCTURED),
     page_hints=_REGISTER_HINTS, bring="who can attend and on what terms",
     cites=("Use only what the registration information states",))
_add("event", "expected_attendance", "attendance", sources=(EDITION_SITE, ORGANIZER_NEWS),
     page_hints=_ABOUT_HINTS + ("sponsor", "exhibit", "why-attend", "prospectus"),
     bring="each figure labelled Expected or Actual, with its edition's year and who said it",
     bar=("labelled",), cites=("Give each figure as Expected",))
_add("event", "audience", sources=(EDITION_SITE,), page_hints=_ABOUT_HINTS + ("who-attends",),
     bring="who attends, as the sources describe them",
     cites=("Who attends, as the sources describe them",))
_add("event", "organizer", "organizers", essential=True,
     sources=(EDITION_SITE, ORGANIZER_NEWS), page_hints=_ABOUT_HINTS,
     bring="the organization that runs or hosts it, by its full official name",
     roles=_ORGANIZER_ROLES, bar=("role_quote", "not_title_only"),
     cites=("The organization that runs or hosts the event",
            "A sponsor or partner isn't an organizer"),
     note="A quote must say who organizes or hosts it: an organization's name in the "
          "event's title is not enough.")
_add("event", "sponsoring_orgs", "sponsors", sources=(EDITION_SITE, SPONSOR_NEWS),
     page_hints=_SPONSOR_HINTS, bring="the organizations named as sponsors, as written",
     roles=_SPONSOR_ROLES, bar=("role_quote",),
     cites=("The organizations named as sponsors",))
_add("event", "participating_organizations", sources=(EDITION_SITE, SPONSOR_NEWS),
     page_hints=_PARTNER_HINTS,
     bring="the other organizations it names, each \"Name (role)\": partner, exhibitor, host "
           "(a venue host that does not run it) or participant, up to 12",
     roles=_PARTNER_ROLES, bar=("role_quote",),
     cites=("names as partners, exhibitors or participants",))
_add("event", "speakers", sources=(EDITION_SITE,), page_hints=_SPEAKER_HINTS,
     bring="confirmed speakers, each as name, role, organization, up to 12",
     bar=("name_role_org",), cites=("Confirmed speakers named by the event",))
_add("event", "agenda", sources=(EDITION_SITE,), page_hints=_PROGRAM_HINTS,
     bring="the agenda link and up to 10 relevant sessions, in program order",
     cites=("Only from a published program",))
_add("event", "um6p_ocp_connection", sources=(EDITION_SITE, SPONSOR_NEWS),
     page_hints=_SPONSOR_HINTS + _SPEAKER_HINTS,
     bring="UM6P (or one of its units: " + _UNITS + "), OCP or INNOVX involvement and how", bar=("names_entity",),
     cites=("doesn't count",))
_add("event", "other_editions", sources=(EDITION_SITE,), page_hints=_PAST_HINTS,
     bring="other editions a source shows, upcoming first, each with dates and place",
     cites=("never assume an annual event will take place again",))

# ---- people -----------------------------------------------------------------

_add("person", "role", "title", essential=True, sources=(EMPLOYER_PROFILE, EMPLOYER_SITE),
     page_hints=_PROFILE_HINTS, bring="their current title, with their unit when given",
     bar=("official_page",), cites=("as their official profile states it",),
     note="From another page it is weak; when no page of their organization could be found, "
          "it is proposed for Review (8 Dec 2026, GHUS V3).")
_add("person", "affiliation", "organization", essential=True,
     sources=(EMPLOYER_PROFILE, EMPLOYER_SITE, RELIABLE_THIRD_PARTY), page_hints=_PROFILE_HINTS,
     bring="the organization they work for, by its full official name",
     cites=("Name the organization itself, not a team, department or role",))
_add("person", "city", essential=True, sources=(EMPLOYER_PROFILE, EMPLOYER_SITE),
     page_hints=_PROFILE_HINTS + ("contact", "location", "campus"),
     bring="the city of their office or campus, from their official page",
     bar=("official_page",), cites=("as their official page shows it",))
_add("person", "state_code", "state", sources=(EMPLOYER_PROFILE, EMPLOYER_SITE),
     bring="the US state of their workplace", cites=("The US state of their workplace",))
_add("person", "country", essential=True, sources=(EMPLOYER_PROFILE, EMPLOYER_SITE),
     bring="the country of their workplace, full English name",
     cites=("The country of their workplace",))
_add("person", "last_confirmed_year", sources=(EMPLOYER_PROFILE,),
     bring="the year of the most recent dated source showing them there",
     cites=("Leave empty if the source is undated",))
_add("person", "sectors", sources=(EMPLOYER_PROFILE, OWN_WORK),
     bring="one or two broad fields", cites=("The broad field their work belongs to",))
_add("person", "expertise", "topics", essential=True, sources=(EMPLOYER_PROFILE, OWN_WORK),
     page_hints=_WORK_HINTS, bring="what they specifically work on, narrower than the sector",
     bar=("not_sector_only",), cites=("Be more specific than the sector",))
_add("person", "bio", essential=True, sources=(EMPLOYER_PROFILE, OWN_WORK),
     page_hints=_PROFILE_HINTS, bring="role, background and focus in up to three sentences",
     bar=("sentences:1",), cites=("Summarize their official biography if they have one",))
_add("person", "relevant_work", sources=(OWN_WORK, EMPLOYER_PROFILE), page_hints=_WORK_HINTS,
     bring="named projects, programs, grants or publications with years, up to five",
     cites=("each as a short title with its year when stated",))
_add("person", "bio_url", "public_profile_url", essential=True, sources=(EMPLOYER_PROFILE,),
     page_hints=_PROFILE_HINTS, bring="their profile page on their organization's own site",
     bar=("official_page",), cites=("Their profile page on their organization's own site",))
_add("person", "linkedin_url", sources=(EMPLOYER_PROFILE,),
     bring="their LinkedIn profile, only when sure it is the same person",
     cites=("only when you can be sure it's the same person",))
_add("person", "um6p_ocp_connection", sources=(OWN_WORK, EMPLOYER_PROFILE),
     bring="a work link with UM6P (or one of its units: " + _UNITS + "), OCP or INNOVX and what it is", bar=("names_entity",),
     cites=("doesn't count",))
_add("person", "applied_experience", sources=(EMPLOYER_PROFILE, OWN_WORK),
     page_hints=("teaching", "courses", "extension", "outreach"),
     bring="courses, training, field trials, advisory roles, with organization and years",
     cites=("Practical work on the topic beyond research",))
_add("person", "international_activity", sources=(OWN_WORK, EMPLOYER_PROFILE),
     page_hints=_WORK_HINTS, bring="real work outside the United States, with country and years",
     bar=("outside_us",), cites=("Work this person has done outside the United States",))
_add("person", "email", sources=(EMPLOYER_PROFILE,),
     bring="their published work email, only when contact details are asked for",
     cites=("only if it's publicly listed on an official page",))
_add("person", "phone", sources=(EMPLOYER_PROFILE,),
     bring="their published work phone, only when contact details are asked for",
     cites=("only if it's publicly listed on an official page",))

# ---- organizations (the boxes the definitions set a bar for) ------------------

_add("actor", "funding_signal", sources=(REGISTERS, FUNDER_NEWS, ORG_SITE),
     page_hints=("funding", "grants", "awards", "news", "press", "annual-report", "supporters"),
     bring="each grant, award, contract, investment or budget it received: type, funder, "
           "purpose, amount as written, timeline",
     bar=("money_stated",),
     cites=("a sponsor named without an amount, is not funding unless the source states money "
            "under it",))
_add("actor", "international_connection", "international_connections",
     sources=(ORG_SITE, RELIABLE_THIRD_PARTY),
     page_hints=("international", "global", "partners", "projects", "offices"),
     bring="named partners, offices, programmes or projects outside the United States, with "
           "the country", bar=("outside_us",),
     cites=("outside the United States",))
_add("actor", "recent_activity", sources=(ORG_SITE, RELIABLE_THIRD_PARTY),
     page_hints=("news", "press", "announcements", "stories", "media"),
     bring="up to five dated milestones it reached recently, newest first",
     cites=("each with the date of the milestone as the page gives it",),
     note="The date and recency are checked by the Light Pull rule (light_pull_reader."
          "_not_recent).")
_add("actor", "primary_technical_focus", "technical_focus", sources=(ORG_SITE,),
     page_hints=("research", "technology", "focus", "areas", "programs"),
     bring="the technical subjects it works on, narrower than its sector",
     bar=("not_sector_only",), cites=("narrower than its sector",))
_add("actor", "why_matched", "match_reason", sources=(ORG_SITE,),
     bring="why it fits, citing what its own pages say it does on the topic",
     cites=("citing what its own pages say it does on the requested topic",))
_add("actor", "um6p_ocp_connection", sources=(ORG_SITE, RELIABLE_THIRD_PARTY),
     bring="a specific, evidenced link with UM6P (or one of its units: " + _UNITS + "), OCP or INNOVX", bar=("names_entity",),
     cites=("both names merely mentioned on the same page",))


def standard(record_type: str, key: str) -> Standard | None:
    return STANDARDS.get(record_type, {}).get(key)


def essential(record_type: str) -> tuple[str, ...]:
    return tuple(k for k, s in STANDARDS.get(record_type, {}).items() if s.essential)


# ------------------------------------------------------------------ groups

# Fields read together: each group is one short question over only its pages.
GROUPS: dict[str, tuple[tuple[str, tuple[str, ...]], ...]] = {
    "event": (
        ("when and where", ("name", "start_date", "end_date", "event_status", "event_format",
                            "venue", "city", "state_code", "country", "website",
                            "other_editions")),
        ("registration", ("registration_url", "registration_deadline", "access_type",
                          "expected_attendance", "audience")),
        ("who", ("organizer", "sponsoring_orgs", "participating_organizations", "speakers",
                 "um6p_ocp_connection")),
        ("what", ("event_type", "recurring_pattern", "description", "sectors", "themes",
                  "agenda")),
    ),
    "person": (
        ("position", ("role", "affiliation", "city", "state_code", "country", "bio_url",
                      "last_confirmed_year", "linkedin_url", "email", "phone")),
        ("work", ("expertise", "sectors", "bio", "relevant_work", "applied_experience",
                  "international_activity", "um6p_ocp_connection")),
    ),
}


def groups(record_type: str, fields: Sequence[str]) -> list[tuple[str, list[str]]]:
    """The fields asked, in their groups; a field no group names joins the last group."""
    out, placed = [], set()
    for name, keys in GROUPS.get(record_type, ()):
        chosen = [k for k in keys if k in fields]
        placed.update(chosen)
        out.append((name, chosen))
    rest = [k for k in fields if k not in placed]
    if out:
        out[-1] = (out[-1][0], out[-1][1] + rest)
    elif rest:
        out.append(("all", rest))
    return [(n, ks) for n, ks in out if ks]


def page_hints(record_type: str, fields: Iterable[str]) -> tuple[str, ...]:
    hints: list[str] = []
    for key in fields:
        s = standard(record_type, key)
        if s:
            hints += [h for h in s.page_hints if h not in hints]
    return tuple(hints)


# ------------------------------------------------------------------ the brief


def brief(record_type: str, fields: Sequence[str] | None = None) -> str:
    """What a good answer brings for each field and where it comes from, for the prompt."""
    rows = []
    for key, s in STANDARDS.get(record_type, {}).items():
        if fields is not None and key not in fields:
            continue
        line = f"- {key}: {s.bring}"
        if s.sources:
            line += f". Best source: {s.sources[0]}" + (
                f", then {', then '.join(s.sources[1:])}" if len(s.sources) > 1 else "")
        if "role_quote" in s.bar:
            line += ". A quote must say the role itself (e.g. " + ", ".join(
                f'"{r}"' for r in s.roles[:3]) + "); a name in the title is not enough"
        if "official_page" in s.bar:
            line += ". Only their organization's own pages count for this"
        rows.append(line + ".")
    if not rows:
        return ""
    return ("What a good answer brings, field by field (from the approved definitions):\n"
            + "\n".join(rows))


# ------------------------------------------------------------------ the bar

_SECTOR_WORDS = frozenset({
    "agriculture", "agritech", "agtech", "water", "energy", "health", "healthcare", "finance",
    "education", "ai", "artificial intelligence", "ai & data", "data", "mining", "chemicals",
    "specialty chemicals", "technology", "sustainability", "climate", "environment",
    "innovation", "research", "science", "policy", "food", "business",
})
# Money stated: an amount, or words that say money changed hands. "Support from" or a
# logo is not money (the funding definition: "a sponsor named without an amount").
_MONEY = re.compile(
    r"[$€£¥]|\b(usd|eur|dollars?|cents?|million|billion|thousand|grant(ed|s)?|"
    r"award(ed|s)?|contract(s|ed)?|loan|invest(ed|ment|ments)?|"
    r"fund(ed|ing)? (of|totall?ing|worth|from|by|via|through)|funded|"
    r"raised|budget|appropriat\w*|financ(ed|ing))\b", re.I)
# 18 Dec 2026: UM6P's units count as UM6P (the approved definition says "UM6P and its
# units"): a page naming Green Energy Park or Africa Business School alone is kept.
_ENTITY = um6p_profile.entity_pattern()
_US = frozenset({"us", "u.s.", "usa", "u.s.a.", "united states", "united states of america",
                 "america"})


@dataclass(frozen=True)
class GradeContext:
    """What the checks need to know about the record."""

    title: str = ""
    employer_domains: frozenset[str] = frozenset()   # a person's organization's sites
    sectors: tuple[str, ...] = ()


def _items(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v or "").strip()]
    if isinstance(value, Mapping):
        return [" ".join(str(v) for v in value.values() if v)]
    return [p.strip() for p in re.split(r";", str(value)) if p.strip()] or (
        [str(value).strip()] if str(value).strip() else [])


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).strip()


def registrable(url_or_host: str) -> str:
    """example.edu for https://morrisoninstitute.asu.edu/x - the site a page belongs to."""
    host = urlsplit(url_or_host if "//" in url_or_host else f"//{url_or_host}").hostname or ""
    host = host.casefold().removeprefix("www.")
    parts = host.split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in ("co", "ac", "gov", "edu",
                                                                 "org", "com", "net"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _sentences(text: str) -> int:
    pieces = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    return sum(1 for p in pieces if len(p.split()) >= 4)


def _only_title(quote: str, title: str) -> bool:
    """The quote is the record's name (a heading), perhaps with a date or place."""
    q = _norm(quote)
    return not q or q in title or (title in q and len(q) - len(title) <= 24)


def _foreign(text: str) -> bool:
    from agents.discovery.search.us_scope import _FOREIGN

    return bool(_FOREIGN.search(str(text or "")))


def _check(bar: str, s: Standard, value: Any, quotes: Sequence[str], source_url: str,
           ctx: GradeContext) -> str | None:
    """Why the value is below this bar, or None."""
    items = _items(value)
    joined = " ".join(items)
    if bar.startswith("sentences:"):
        need = int(bar.split(":")[1])
        if _sentences(joined) < need:
            return (f"{need} full sentence{'s' if need > 1 else ''} at least; the value is "
                    "too thin to be a summary")
    elif bar == "not_sector_only":
        sectors = _SECTOR_WORDS | {_norm(x) for x in ctx.sectors}
        if items and all(_norm(i) in sectors for i in items):
            return "only a broad field, not the specific subject the definition asks for"
    elif bar == "role_quote":
        text = " ".join(quotes).casefold()
        if not any(r in text for r in s.roles):
            return ("no quote states the role (" + ", ".join(f'"{r}"' for r in s.roles[:3])
                    + "...)")
    elif bar == "not_title_only":
        title = _norm(ctx.title)
        if title and quotes and all(_only_title(q, title) for q in quotes):
            return "the only evidence is the record's own name"
    elif bar == "labelled":
        if not re.search(r"\b(expected|actual)\b", joined, re.I):
            return "the figure is not labelled Expected or Actual"
    elif bar == "official_page":
        if ctx.employer_domains and registrable(source_url) not in ctx.employer_domains:
            return "not from their organization's own pages"
    elif bar == "name_role_org":
        named = [i for i in items if "," in i]
        if items and len(named) * 2 < len(items):
            return "speakers are not given as name, role, organization"
    elif bar == "names_entity":
        if not _ENTITY.search(joined + " " + " ".join(quotes)):
            return "it names no UM6P, OCP or INNOVX entity"
    elif bar == "outside_us":
        if items and not any(_foreign(i) for i in items):
            return "no place outside the United States is named"
    elif bar == "money_stated":
        if not _MONEY.search(joined + " " + " ".join(quotes)):
            return "no money is stated: a sponsor named without an amount is not funding"
    return None


def grade(record_type: str, key: str, value: Any, *, quotes: Sequence[str] = (),
          source_url: str = "", ctx: GradeContext = GradeContext()) -> str | None:
    """Why a found value is weak by its definition, or None when it clears the bar."""
    s = standard(record_type, key)
    if s is None or value in (None, "", [], {}):
        return None
    entries = value.get("entries") if isinstance(value, Mapping) else None
    if isinstance(entries, list) and entries:
        # An organization's entry box: weak only when no entry clears the bar.
        why = [entry_weakness(record_type, key, e, " ".join(quotes)) for e in entries]
        return why[0] if all(why) else None
    for bar in s.bar:
        reason = _check(bar, s, value, quotes, source_url, ctx)
        if reason:
            return reason
    return None


def entry_weakness(record_type: str, key: str, entry: Any, quotes_text: str) -> str | None:
    """An organization box entry below its definition's bar (funding with no money,
    an "international" link inside the United States)."""
    s = standard(record_type, key)
    if s is None:
        return None
    if "money_stated" in s.bar:
        amount = str(entry.get("amount") or "") if isinstance(entry, Mapping) else ""
        if not amount.strip() and not _MONEY.search(quotes_text):
            return "no money is stated: a sponsor named without an amount is not funding"
    if "outside_us" in s.bar:
        country = str(entry.get("country") or "") if isinstance(entry, Mapping) else str(entry)
        if not country.strip():
            return "no country is given, so it is not shown to be outside the United States"
        if country.strip().casefold() in _US or (not _foreign(country)
                                                 and not isinstance(entry, Mapping)):
            return "not outside the United States"
    return None


# ------------------------------------------------------------------ a run's grade

GOOD, WEAK, MISSING, NOT_APPLICABLE, REVIEW = "good", "weak", "missing", "not_applicable", "review"


def run_grade(record_type: str, fields: Sequence[str], *, found: Iterable[str] = (),
              weak: Mapping[str, str] | None = None, not_applicable: Iterable[str] = (),
              review: Iterable[str] = (), had: Iterable[str] = (),
              essential_keys: Sequence[str] | None = None) -> dict:
    """How good a run was, by the standard: each field good, weak, missing, not
    applicable or sent to Review; and how many of the essential fields a good run
    brings were brought. ``had`` are fields the record already held (not missing).
    An organization's essential boxes depend on its category (``essential_keys``)."""
    found, weak = set(found), dict(weak or {})
    na, review, had = set(not_applicable), set(review), set(had)
    rows = {}
    for key in fields:
        if key in found:
            rows[key] = {"grade": GOOD}
        elif key in weak:
            rows[key] = {"grade": WEAK, "reason": weak[key]}
        elif key in review:
            rows[key] = {"grade": REVIEW}
        elif key in na:
            rows[key] = {"grade": NOT_APPLICABLE}
        elif key in had:
            rows[key] = {"grade": GOOD, "note": "already recorded"}
        else:
            rows[key] = {"grade": MISSING}
    wanted = essential(record_type) if essential_keys is None else tuple(essential_keys)
    ess = [k for k in wanted if k in fields and rows[k]["grade"] != NOT_APPLICABLE]
    ess_good = [k for k in ess if rows[k]["grade"] == GOOD]
    counts: dict[str, int] = {}
    for row in rows.values():
        counts[row["grade"]] = counts.get(row["grade"], 0) + 1
    return {"fields": rows, "counts": counts,
            "essential": {"good": len(ess_good), "of": len(ess),
                          "missing": [k for k in ess if rows[k]["grade"] != GOOD]},
            "essential_share": round(len(ess_good) / len(ess), 3) if ess else None}
