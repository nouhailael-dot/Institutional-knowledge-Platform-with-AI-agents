"""One rule for "is this the same record?" (GHUS, 8 Dec 2026).

Every place that meets a duplicate asks this module and nothing else:

- Explore and Map, when two searches find the same card;
- Monitor and Update, when one run reads the same organization or event twice;
- the Data Feed, for two rows of one file and for the preview against the Directory;
- the final check before anything is stored (``agents.common.resolve_route``).

Before this, each had its own rule and they disagreed: the Data Feed called every
unit of a university "the same website" as the university, Monitor kept one
organization per university website in a run, and the final check merged a record
into any record whose other names listed it. The rule below keeps the good part of
each, from the cases that taught it (dates in the comments).

Pure Python: no database, no AI, no cost. The platform loads this same file
(``src/same_record.py``), so there is one copy.

Outcomes:
    SAME           the same record: merge it (or update the record it matches)
    POSSIBLE       maybe the same: never merged by guess, a person decides
    OTHER_EDITION  events only: the same event series, another edition
    DIFFERENT      not the same

Sectors never decide identity. When two records are the same, the merged record
keeps its own sectors and gains any sector only the other one had (``add_sectors``).
"""

from __future__ import annotations

import calendar
import json
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit

try:  # the platform and the backend share one Python image; difflib is the fallback
    from rapidfuzz import fuzz as _fuzz

    def _ratio(a: str, b: str) -> float:
        return float(_fuzz.ratio(a, b))

    def _token_sort(a: str, b: str) -> float:
        return float(_fuzz.token_sort_ratio(a, b))
except ImportError:  # pragma: no cover - rapidfuzz is installed everywhere GHUS runs
    from difflib import SequenceMatcher

    def _ratio(a: str, b: str) -> float:
        return 100.0 * SequenceMatcher(None, a, b).ratio()

    def _token_sort(a: str, b: str) -> float:
        return _ratio(" ".join(sorted(a.split())), " ".join(sorted(b.split())))


SAME, POSSIBLE, OTHER_EDITION, DIFFERENT = "same", "possible", "other_edition", "different"

SIMILAR_NAME = 85        # names this alike (0-100) may be one record
REORDERED_NAME = 95      # the same words in another order
SIMILAR_WORDS = 90       # the same words, a few letters apart, in any order
ALIAS_MIN = 4            # shorter other names ("UF", "MIT") are shared by a parent's units
EDITION_DAYS = 14        # one edition read a few days apart: a person decides
SAME_DAY_NAME = 90       # names this alike, dated the same days: one event
SAME_WORD = 90           # one long word spelled two ways ("WaterReuse", "WateReuse")


@dataclass(frozen=True)
class Verdict:
    outcome: str
    rule: str = ""
    reason: str = ""

    @property
    def same(self) -> bool:
        return self.outcome == SAME


_DIFFERENT = Verdict(DIFFERENT)


# ------------------------------------------------------------------ text
_GLUE = frozenset({"the", "of", "and", "for", "at", "in", "on", "a", "an", "de", "la", "le"})
_LEGAL = frozenset({"inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co",
                    "company", "plc", "lp", "llp", "pllc", "gmbh"})
_EDITION_WORDS = frozenset({"annual", "edition", "inaugural", "biennial"})
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
_ORDINAL = re.compile(r"\b\d+(st|nd|rd|th)\b")


def plain(value) -> str:
    """Lower case ASCII words: "Florida Industrial & Phosphate" -> "florida industrial and phosphate"."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = text.replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _bare(name) -> str:
    """The name without its bracketed parts."""
    return re.sub(r"\([^)]*\)", " ", str(name or ""))


def _brackets(name) -> list[str]:
    return [m.strip() for m in re.findall(r"\(([^)]*)\)", str(name or "")) if m.strip()]


def _words(value, drop=frozenset()) -> list[str]:
    return [w for w in plain(value).split() if w not in drop]


def org_key(name) -> str:
    """An organization's name for comparing: no brackets, no "The", "of", "Inc"...
    "The Mosaic Company (Florida Phosphate Operations)" -> "mosaic"."""
    return " ".join(_words(_bare(name), _GLUE | _LEGAL))


def _org_full_key(name) -> str:
    return " ".join(_words(name, _GLUE | _LEGAL))


def event_key(name) -> str:
    """An event series' name: no years, edition numbers or "Annual".
    "42nd Annual WateReuse Symposium 2027" -> "watereuse symposium"."""
    text = _ORDINAL.sub(" ", _YEAR.sub(" ", plain(name)))
    return " ".join(w for w in text.split() if w not in _GLUE | _EDITION_WORDS)


def _event_bare_key(name) -> str:
    return event_key(_bare(name))


_TITLES = frozenset({"dr", "prof", "professor", "mr", "mrs", "ms", "miss", "phd", "md"})
_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv"})


def person_key(name) -> str:
    """A person's name: titles and degrees dropped ("Dr. Sarah Porter, PhD" -> "sarah porter")."""
    text = re.sub(r"\bph\.?\s?d\.?", " ", str(name or ""), flags=re.I)
    return " ".join(_words(text, _TITLES))


# Words that never tell two names apart.
_SAME_WORDS = _GLUE | _LEGAL | _EDITION_WORDS


def _own_words(a, b) -> tuple[set[str], set[str]]:
    """The words each name has that the other lacks. A shortened word ("Lab",
    "Ag") is not a different word."""
    def words(value):
        text = _ORDINAL.sub(" ", _YEAR.sub(" ", plain(value)))
        return {w for w in text.split() if w not in _SAME_WORDS and not w.isdigit()}

    wa, wb = words(a), words(b)

    def twin(w, o):
        # A shortened word ("Lab", "Ag") or a long word spelled another way.
        return o.startswith(w) or w.startswith(o) or (
            min(len(w), len(o)) >= 6 and _ratio(w, o) >= SAME_WORD)

    def own(mine, other):
        return {w for w in mine - other if not any(twin(w, o) for o in other)}

    return own(wa, wb), own(wb, wa)


def _both_have_own_words(a, b) -> bool:
    """Two names that each carry a word the other lacks name two places (29 Nov
    2026: UF's "Range Cattle" and "Tropical" research centers)."""
    mine, theirs = _own_words(a, b)
    return bool(mine) and bool(theirs)


# ------------------------------------------------------------------ websites
def site(url) -> str:
    """The website's host without "www.": the whole host, never just the university's
    domain ("kylcenter.asu.edu", not "asu.edu": 8 Dec 2026, two ASU units were
    called the same website)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        host = urlsplit(raw if "://" in raw else f"https://{raw}").hostname or ""
    except ValueError:
        return ""
    return host.casefold().strip(".").removeprefix("www.")


def _path(url) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw if "://" in raw else f"https://{raw}")
    except ValueError:
        return ""
    path = (parts.path or "").strip("/").casefold()
    return re.sub(r"(^|/)(index|home|default)(\.\w+)?$", "", path).strip("/")


def is_homepage(url) -> bool:
    """A site's front page. A deeper page is often where a record was found (a lab
    listing, a news story) and several records can share it."""
    raw = str(url or "").strip()
    if not site(raw):
        return False
    try:
        query = urlsplit(raw if "://" in raw else f"https://{raw}").query
    except ValueError:
        return False
    return not _path(raw) and not query


# Pages that speak for the whole site, as its front page does.
_ABOUT_PATH = re.compile(r"^(en(-us)?/)?(about|about-?us|who-?we-?are|our-?story|mission)$")


def is_front_page(url) -> bool:
    """A site's front page or its "about" page: either one speaks for the
    organization that owns the site."""
    raw = str(url or "").strip()
    return is_homepage(raw) or (bool(site(raw)) and bool(_ABOUT_PATH.match(_path(raw))))


def page(url) -> str:
    """One page's address for comparing: host and path, no "www." or query."""
    host = site(url)
    return f"{host}/{_path(url)}" if host else ""


# A path naming a unit of the site's institution ("centers/water"), not a page about it.
_UNIT_PATH = re.compile(r"(^|/)(centers?|centres?|institutes?|labs?|laborator(y|ies)|"
                        r"departments?|schools?|colleges?|programs?|initiatives?)(/|$)", re.I)


# ------------------------------------------------------------------ acronyms
_ACRONYM_STOP = frozenset({"of", "the", "and", "for", "at", "in", "on", "&", "a", "an"})


def acronym_of(name: str) -> str:
    """The initials of a multi-word name: "National Renewable Energy Laboratory" -> NREL."""
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'\-]*", str(name or ""))
             if w.casefold() not in _ACRONYM_STOP]
    return "".join(w[0] for w in words).upper() if len(words) >= 2 else ""


def is_acronym_pair(a: str, b: str) -> bool:
    """One name is the other's acronym (2-8 capitals, written as such), or the other
    states it in brackets: "USGS" and "U.S. Geological Survey (USGS)"."""
    for short, long in ((a, b), (b, a)):
        letters = re.sub(r"[^A-Za-z]", "", str(short or ""))
        if not (2 <= len(letters) <= 8 and letters.isupper() and " " not in str(short).strip()):
            continue
        stated = re.findall(r"\(([A-Z][A-Za-z&.]{1,9})\)", str(long or ""))
        bare = re.sub(r"\([^)]*\)", " ", str(long or ""))
        if letters == acronym_of(bare) or letters in {re.sub(r"[^A-Za-z]", "", s) for s in stated}:
            return True
    return False


# ------------------------------------------------------------------ record fields
def _first(record: Mapping, *keys):
    for key in keys:
        value = record.get(key)
        if value not in (None, "", [], ()):
            return value
    return None


def _list(value) -> list[str]:
    """Other names, sectors or affiliations: a list, a "; " string or a JSON list."""
    if value in (None, ""):
        return []
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    return [str(v).strip() for v in parsed if str(v or "").strip()]
            except ValueError:
                pass
        return [p.strip() for p in text.split(";") if p.strip()]
    if isinstance(value, Iterable):
        return [str(v).strip() for v in value if str(v or "").strip()]
    return [str(value).strip()]


def _name(record: Mapping) -> str:
    return str(_first(record, "name", "full_name", "title") or "").strip()


def _website(record: Mapping) -> str:
    return str(_first(record, "website", "website_domain") or "").strip()


def _other_names(record: Mapping) -> list[str]:
    return _list(_first(record, "other_names", "alternate_names", "alt_names"))


def _state(record: Mapping) -> str:
    value = str(_first(record, "state_code", "state") or "").strip().upper()
    return value if re.fullmatch(r"[A-Z]{2}", value) else ""


_US = frozenset({"us", "usa", "u s", "u s a", "united states", "united states of america"})


def _country(record: Mapping) -> str:
    value = plain(_first(record, "country") or "")
    return "us" if value in _US else value


# ------------------------------------------------------------------ organizations
def _org_names(record: Mapping) -> tuple[str, str, set[str], set[str]]:
    """(full key, key without brackets, other names, short names in brackets)."""
    name = _name(record)
    alts = {org_key(n) for n in _other_names(record)}
    alts = {a for a in alts if len(a.replace(" ", "")) >= ALIAS_MIN}
    short = {org_key(b) for b in _brackets(name) if len(b.split()) <= 4}
    short = {s for s in short if len(s.replace(" ", "")) >= ALIAS_MIN}
    return _org_full_key(name), org_key(name), alts, short


def _conflict(a: Mapping, b: Mapping) -> str:
    """Evidence that two same-named records are two places: another state, another
    country, or two different front pages (8 Dec 2026: one rule for all paths)."""
    if _state(a) and _state(b) and _state(a) != _state(b):
        return f"different states ({_state(a)}, {_state(b)})"
    if _country(a) and _country(b) and _country(a) != _country(b):
        return "different countries"
    wa, wb = _website(a), _website(b)
    if is_front_page(wa) and is_front_page(wb) and site(wa) != site(wb):
        return f"different websites ({site(wa)}, {site(wb)})"
    return ""


def _strong_name(a: Mapping, b: Mapping, held: bool) -> tuple[str, str] | Verdict | None:
    """(rule, reason) when the names alone say "the same", a POSSIBLE verdict when
    they say "maybe", None when they say nothing."""
    full_a, core_a, alts_a, short_a = _org_names(a)
    full_b, core_b, alts_b, short_b = _org_names(b)
    if not core_a or not core_b:
        return None
    if full_a == full_b:
        return "same_name", "same name"
    if core_a == core_b:
        # "University of Florida" and "University of Florida (UF)" are one place;
        # "WRRI (NMSU)" and "WRRI (Texas A&M)" may not be, and a long bracket
        # ("NMSU (Water Institute / Dept. of Civil Engineering lab)") names a unit.
        br_a, br_b = set(map(org_key, _brackets(_name(a)))), set(map(org_key, _brackets(_name(b))))
        short = lambda names: all(len(n.split()) <= 4 for n in names)  # noqa: E731
        if br_a == br_b or (not br_a and short(_brackets(_name(b)))) \
                or (not br_b and short(_brackets(_name(a)))):
            return "same_name", "same name"
        return Verdict(POSSIBLE, "same_name_other_unit",
                       "the same name with a different part in brackets")
    if alts_a & alts_b:
        return "other_name", f"same other name ({sorted(alts_a & alts_b)[0]})"
    # "(FIPR Institute)" in one name, "FIPR Institute" listed as the other's other
    # name. Brackets are not compared with brackets: two units can both carry
    # "(University of Florida)".
    if (short_a & alts_b) or (short_b & alts_a):
        return "other_name", "the name in brackets is the other's other name"
    if _token_sort(full_a, full_b) >= REORDERED_NAME:
        return "reordered_name", "the same words in another order"
    if core_a in alts_b:
        # The Directory knows the held record by this name; a new card's own list of
        # other names may name its parent instead (a department naming its school).
        if held:
            return "other_name", "listed as the record's other name"
        return Verdict(POSSIBLE, "listed_as_other_name", "one lists the other's name as its other name")
    if core_b in alts_a:
        return Verdict(POSSIBLE, "listed_as_other_name", "one lists the other's name as its other name")
    return None


def _related_names(a: Mapping, b: Mapping) -> bool:
    """Names that can belong to one organization: alike, an acronym, or neither
    has a word of its own."""
    names_a = [_name(a), *_other_names(a)]
    names_b = [_name(b), *_other_names(b)]
    if _ratio(org_key(_name(a)), org_key(_name(b))) >= SIMILAR_NAME:
        return True
    if any(is_acronym_pair(x, y) for x in names_a if x for y in names_b if y):
        return True
    return not _both_have_own_words(_bare(_name(a)), _bare(_name(b)))


def organization(a: Mapping, b: Mapping, *, held: bool = False) -> Verdict:
    """Whether two organization records are one. ``held`` means ``b`` is already
    in the Directory (its other names were kept by GHUS)."""
    if not _name(a) or not _name(b):
        return _DIFFERENT
    strong = _strong_name(a, b, held)
    if isinstance(strong, tuple):
        rule, reason = strong
        conflict = _conflict(a, b)
        if conflict:
            return Verdict(POSSIBLE, rule, f"{reason}, but {conflict}")
        return Verdict(SAME, rule, reason)

    wa, wb = _website(a), _website(b)
    host = site(wa)
    if host and host == site(wb):
        if is_front_page(wa) and is_front_page(wb):
            # The same front page: one organization, unless the names are two places.
            if _related_names(a, b):
                return Verdict(SAME, "same_website", f"same website ({host})")
            return Verdict(POSSIBLE, "same_website_other_name",
                           f"same website ({host}) under two different names")
        if _ratio(org_key(_name(a)), org_key(_name(b))) >= SIMILAR_NAME:
            return Verdict(SAME, "same_website", f"same website ({host}) and a similar name")
        if any(_UNIT_PATH.search(p) for p in (_path(wa), _path(wb))):
            # 6 Nov 2026: one site, two organizations - a university and its centre.
            return Verdict(POSSIBLE, "same_site_other_unit",
                           f"another unit on the same website ({host})")
        # Two organizations found on one listing page stay apart (29 Nov 2026).
    if isinstance(strong, Verdict):
        return strong

    names_a = [_name(a), *_other_names(a)]
    names_b = [_name(b), *_other_names(b)]
    if any(is_acronym_pair(x, y) for x in names_a if x for y in names_b if y):
        # "NREL" and "National Renewable Energy Laboratory": most likely one, but an
        # acronym is never enough to merge (6 Nov 2026).
        return Verdict(POSSIBLE, "acronym", "one name is the other's acronym")
    full_a, core_a = _org_full_key(_name(a)), org_key(_name(a))
    full_b, core_b = _org_full_key(_name(b)), org_key(_name(b))
    if _ratio(full_a, full_b) >= SIMILAR_NAME or _token_sort(core_a, core_b) >= SIMILAR_WORDS:
        if _both_have_own_words(_bare(_name(a)), _bare(_name(b))):
            return _DIFFERENT
        return Verdict(POSSIBLE, "similar_name", "similar name")
    return _DIFFERENT


# ------------------------------------------------------------------ events
_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_US_DAY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")


def _day_range(value) -> tuple[date, date, bool] | None:
    """(first day, last day, exact) for "2026-11-08", "2026-11", "2026" or "11/08/2026"."""
    text = str(value or "").strip()
    try:
        if m := _DAY.match(text):
            day = date(int(m[1]), int(m[2]), int(m[3]))
            return day, day, True
        if m := _US_DAY.match(text):
            day = date(int(m[3]), int(m[1]), int(m[2]))
            return day, day, True
        if m := _MONTH.match(text):
            year, month = int(m[1]), int(m[2])
            return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]), False
        if re.fullmatch(r"(19|20)\d{2}", text):
            return date(int(text), 1, 1), date(int(text), 12, 31), False
    except ValueError:
        return None
    return None


def _event_span(record: Mapping) -> tuple[date, date] | None:
    start = _day_range(_first(record, "start_date", "next_date"))
    if start is None:
        return None
    end = _day_range(_first(record, "end_date"))
    last = end[1] if end and end[1] >= start[0] else start[1]
    return start[0], last


def _named_years(record: Mapping) -> set[str]:
    return {m.group(0) for m in _YEAR.finditer(_name(record))}


def _edition(a: Mapping, b: Mapping) -> str:
    """"same", "near" (a few days apart) or "other" for two readings of one series."""
    span_a, span_b = _event_span(a), _event_span(b)
    if span_a is None or span_b is None:
        years_a = _named_years(a) | ({str(span_a[0].year)} if span_a else set())
        years_b = _named_years(b) | ({str(span_b[0].year)} if span_b else set())
        if years_a and years_b and not years_a & years_b:
            return "other"
        return "same"
    gap = (max(span_a[0], span_b[0]) - min(span_a[1], span_b[1])).days
    if gap <= 0:
        return "same"
    return "near" if gap <= EDITION_DAYS else "other"


def _same_days(a: Mapping, b: Mapping) -> bool:
    """Both readings carry a day, and the days agree."""
    day_a = _day_range(_first(a, "start_date", "next_date"))
    day_b = _day_range(_first(b, "start_date", "next_date"))
    return bool(day_a and day_b and day_a[2] and day_b[2]) and _edition(a, b) == "same"


# Words every event has: they do not make a name its own.
_EVENT_STOP = frozenset({"conference", "summit", "symposium", "forum", "expo", "exhibition",
                         "meeting", "workshop", "convention", "congress", "week", "show",
                         "festival", "event", "series", "webinar", "and"})


def event(a: Mapping, b: Mapping, *, held: bool = False) -> Verdict:  # noqa: ARG001 - one signature
    """Whether two event records are one edition, two editions of one series, or apart."""
    key_a, key_b = event_key(_name(a)), event_key(_name(b))
    if not key_a or not key_b:
        return _DIFFERENT
    page_a, page_b = page(_first(a, "source_url")), page(_first(b, "source_url"))
    same_page = bool(page_a) and page_a == page_b and not is_homepage(_first(a, "source_url"))
    if key_a == key_b or (same_page and _ratio(key_a, key_b) >= SIMILAR_NAME):
        edition = _edition(a, b)
        rule = "same_name" if key_a == key_b else "same_page"
        if edition == "same":
            return Verdict(SAME, rule, "same event and the same dates")
        if edition == "near":
            # 6 Nov 2026: one edition read with dates a few days apart - a person decides.
            return Verdict(POSSIBLE, "same_name_close_dates", "same event, dates a few days apart")
        return Verdict(OTHER_EDITION, rule, "another edition of the same event")

    host = site(_website(a))
    same_home = bool(host) and host == site(_website(b)) \
        and is_homepage(_website(a)) and is_homepage(_website(b))
    alike = _ratio(key_a, key_b) >= SIMILAR_NAME
    bare_a, bare_b = _event_bare_key(_name(a)), _event_bare_key(_name(b))
    words_a = {w for w in key_a.split() if w not in _EVENT_STOP}
    words_b = {w for w in key_b.split() if w not in _EVENT_STOP}
    contained = bool(words_a and words_b) and (words_a == words_b or (
        min(len(words_a), len(words_b)) >= 2 and (words_a <= words_b or words_b <= words_a)))
    if (alike or contained) and same_home and _edition(a, b) == "same":
        # 4 Nov 2026: "World Agri-Tech Innovation Summit San Francisco" on its own
        # site and "... Summit 2027" on a listing naming that site, same dates.
        return Verdict(SAME, "similar_name_same_website", f"similar name on the same website ({host})")
    if _both_have_own_words(_name(a), _name(b)):
        return _DIFFERENT
    if _ratio(key_a, key_b) >= SAME_DAY_NAME and _same_days(a, b):
        # 28 Oct 2026: "WaterReuse" and "WateReuse" Symposium, both dated 1 March 2027.
        return Verdict(SAME, "similar_name_same_dates", "nearly the same name and the same dates")
    if alike or (bare_a and bare_a == bare_b) or contained:
        # "RE+ (Renewable Energy Plus)" and "RE+"; "CLEANPOWER" and "CLEANPOWER
        # Conference & Exhibition" (29 Nov 2026).
        return Verdict(POSSIBLE, "similar_name", "similar name")
    if site(_website(a)) and page(_website(a)) == page(_website(b)):
        # A shared website is often the organizer's list of all its events.
        return Verdict(POSSIBLE, "same_website", "same website")
    return _DIFFERENT


# ------------------------------------------------------------------ people
def _person_orgs(record: Mapping) -> set[str]:
    names = _list(_first(record, "affiliation", "organization_name", "organization"))
    names += _list(record.get("affiliations"))
    return {org_key(n) for n in names if org_key(n)}


def _person_org_ids(record: Mapping) -> set[str]:
    ids = _list(_first(record, "affiliation_actor_id", "actor_id"))
    ids += _list(record.get("affiliation_actor_ids"))
    return {i for i in ids if i}


def same_person_name(a: str, b: str) -> bool:
    """The same name, a middle name or initial aside ("Sarah J. Porter" is "Sarah Porter")."""
    if a == b:
        return True
    wa, wb = a.split(), b.split()
    if len(wa) < 2 or len(wb) < 2 or wa[0] != wb[0] or wa[-1] != wb[-1]:
        return False
    mid_a, mid_b = wa[1:-1], wb[1:-1]
    if not mid_a or not mid_b:
        return True
    return all(x[0] == y[0] for x, y in zip(mid_a, mid_b)) and len(mid_a) == len(mid_b)


def _profiles(record: Mapping) -> set[str]:
    urls = [_first(record, "bio_url", "profile_url"), _first(record, "linkedin_url")]
    return {page(u) for u in urls if u and not is_homepage(u) and page(u)}


def person(a: Mapping, b: Mapping, *, held: bool = False) -> Verdict:  # noqa: ARG001 - one signature
    """Whether two person records are one: the same name at the same organization, or
    the same profile page. A name alone is never enough (two people can share it)."""
    name_a, name_b = person_key(_name(a)), person_key(_name(b))
    if not name_a or not name_b:
        return _DIFFERENT
    same_name = same_person_name(name_a, name_b)
    shared_profile = _profiles(a) & _profiles(b)
    if shared_profile and (same_name or _ratio(name_a, name_b) >= SIMILAR_NAME):
        return Verdict(SAME, "same_profile", "same profile page")
    orgs_a, orgs_b = _person_orgs(a), _person_orgs(b)
    same_org = bool(orgs_a & orgs_b) or bool(_person_org_ids(a) & _person_org_ids(b))
    if same_name:
        if same_org:
            return Verdict(SAME, "same_name_same_organization", "same name and organization")
        if orgs_a and orgs_b:
            return Verdict(POSSIBLE, "same_name_other_organization",
                           "same name at another organization")
        return Verdict(POSSIBLE, "same_name_no_organization",
                       "same name, organization not confirmed")
    base_a = " ".join(w for w in name_a.split() if w not in _SUFFIXES)
    base_b = " ".join(w for w in name_b.split() if w not in _SUFFIXES)
    if base_a and same_person_name(base_a, base_b):
        # "Timothy Townsend" and "Timothy Townsend Jr": maybe one person, maybe two.
        return Verdict(POSSIBLE, "similar_name", "the same name apart from Jr. or Sr.")
    if same_org and _ratio(name_a, name_b) >= SIMILAR_WORDS:
        return Verdict(POSSIBLE, "similar_name", "similar name at the same organization")
    return _DIFFERENT


# ------------------------------------------------------------------ one entry point
_RULES = {"actor": organization, "organization": organization, "event": event, "person": person}


def compare(kind: str, a: Mapping, b: Mapping, *, held: bool = False) -> Verdict:
    """The verdict for two records of one kind ("actor", "event" or "person")."""
    return _RULES[kind](a, b, held=held)


@dataclass(frozen=True)
class Match:
    """What one record is, against a list of held records."""
    outcome: str                       # SAME, POSSIBLE, OTHER_EDITION or DIFFERENT
    target: Mapping | None = None      # the record it is (SAME) or may be (POSSIBLE)
    verdict: Verdict = _DIFFERENT
    others: tuple = ()                 # further records it may be


def best_match(kind: str, record: Mapping, held: Iterable[Mapping]) -> Match:
    """One SAME is the record; two SAMEs, or any POSSIBLE, are for a person."""
    same, possible, editions = [], [], []
    for candidate in held:
        verdict = compare(kind, record, candidate, held=True)
        if verdict.outcome == SAME:
            same.append((candidate, verdict))
        elif verdict.outcome == POSSIBLE:
            possible.append((candidate, verdict))
        elif verdict.outcome == OTHER_EDITION:
            editions.append((candidate, verdict))
    # Several held records it may be: one with exactly its name comes first (16 Dec 2026:
    # the first one read was taken, and could be a near name instead of the same one).
    own = plain(_name(record))
    possible.sort(key=lambda pair: plain(_name(pair[0])) != own)
    same.sort(key=lambda pair: plain(_name(pair[0])) != own)
    if len(same) == 1:
        return Match(SAME, same[0][0], same[0][1], tuple(c for c, _ in possible))
    if len(same) > 1:
        return Match(POSSIBLE, same[0][0], Verdict(POSSIBLE, "several_same",
                     "matches more than one record"), tuple(c for c, _ in same[1:] + possible))
    if possible:
        return Match(POSSIBLE, possible[0][0], possible[0][1], tuple(c for c, _ in possible[1:]))
    if editions:
        return Match(OTHER_EDITION, editions[0][0], editions[0][1])
    return Match(DIFFERENT)


# ------------------------------------------------------------------ sectors
def add_sectors(kept: Iterable[str], incoming: Iterable[str]) -> tuple[list[str], list[str]]:
    """The sectors of a merged record: the kept record's, in order (its first stays
    the primary), then each sector only the other had. Returns (all, added).

    GHUS, 8 Dec 2026: the same record found under another sector is not a new
    record; it gains that sector."""
    out: list[str] = []
    seen: set[str] = set()
    for code in kept:
        key = str(code or "").strip()
        if key and key.casefold() not in seen:
            seen.add(key.casefold())
            out.append(key)
    added = []
    for code in incoming:
        key = str(code or "").strip()
        if key and key.casefold() not in seen:
            seen.add(key.casefold())
            out.append(key)
            added.append(key)
    return out, added


# ------------------------------------------------------------------ grouping
_COMMON = frozenset({"university", "institute", "center", "centre", "research", "national",
                     "department", "school", "college", "laboratory", "association", "council",
                     "foundation", "society", "program", "group", "international", "american",
                     "united", "states", "water", "energy", "state", "global"}) | _EVENT_STOP


def block_keys(kind: str, record: Mapping) -> set[str]:
    """Cheap keys two records must share before they are compared (a file of a
    thousand rows is not compared pair by pair)."""
    name = _name(record)
    keys: set[str] = set()
    if kind == "person":
        words = [w for w in person_key(name).split() if w not in _SUFFIXES]
        if words:
            keys.add(f"n|{words[-1]}")   # the surname, "Jr" or "III" aside
        keys |= {f"p|{p}" for p in _profiles(record)}
        return keys
    host = site(_website(record))
    if host:
        keys.add(f"s|{host}")
    names = [name, *(_other_names(record) if kind != "event" else [])]
    for value in names:
        key = event_key(value) if kind == "event" else _org_full_key(value)
        for index, word in enumerate(key.split()):
            # A short first word is the name itself ("RE+", "UF Water"): it groups too.
            if (len(word) >= 3 or index == 0 and len(word) == 2) and word not in _COMMON                     and not word.isdigit():
                keys.add(f"w|{word}")
        initials = acronym_of(_bare(value))
        if initials:
            keys.add(f"w|{initials.casefold()}")
        for text in (str(value or ""), _bare(value)):
            letters = re.sub(r"[^A-Za-z]", "", text)
            if 2 <= len(letters) <= 8 and letters.isupper():
                keys.add(f"w|{letters.casefold()}")
    if not keys:
        keys.add(f"k|{event_key(name) if kind == 'event' else org_key(name)}")
    return keys


def pairs(kind: str, records: list[Mapping]) -> list[tuple[int, int, Verdict]]:
    """(earlier index, later index, verdict) for every two records that are not
    DIFFERENT, in the order they were given."""
    blocks: dict[str, list[int]] = {}
    for index, record in enumerate(records):
        for key in block_keys(kind, record):
            blocks.setdefault(key, []).append(index)
    seen: set[tuple[int, int]] = set()
    found = []
    for members in blocks.values():
        for i, left in enumerate(members):
            for right in members[i + 1:]:
                if (left, right) in seen:
                    continue
                seen.add((left, right))
                verdict = compare(kind, records[left], records[right])
                if verdict.outcome != DIFFERENT:
                    found.append((left, right, verdict))
    return sorted(found, key=lambda item: (item[0], item[1]))
