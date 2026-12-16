"""Read an organisation's own pages for EVERY Light Pull box, within the 3-page bound.

Until 2026-10-15 nothing passed ``run_light_pull`` a fetcher or an extractor, so
Layer 1 only ever restated the single discovery page: every box that page did
not happen to mention - recent activity, funding, international links and the
whole category-specific column - came back ``not_found`` without any page
having been read for it.

This module is that fetcher and extractor:

* ``choose_pages``   the homepage, its About page, and one page on the topic
                     (or, failing that, on the category's typical subject:
                     research, programmes, members, portfolio...). Three pages,
                     never more - Architecture V2's Light Pull bound.
* ``LightPullReader`` one model call per organisation over those pages. It
                     answers EVERY requested box: found, with a short quote
                     copied from a page, or not stated. A quote that cannot be
                     found on the page it names is not evidence: the box is
                     recorded ``not_found`` and the rejection is kept.

Nothing is inferred from the category, the sector, the organisation's fame or
outside knowledge. A box no page states is ``not_found`` - with the list of
pages that were read, so "not found" always means "these pages were read and
none of them says it", never "nobody looked".

``FIELD_CRITERIA`` is the single source for what each box needs; the model
prompt and docs/LIGHT_PULL_BOX_CRITERIA.md are both made from it.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from agents.collection import field_specs as _field_specs
from agents.collection.org_rules import ORG_OTHER_SOURCES, ORG_REGISTERS, ORG_SYSTEM
from agents.collection.light_pull import (
    CATEGORY_LIGHT_FIELDS,
    MAX_LIGHT_PULL_FETCHES,
    LightDocument,
    _fact,
)
from agents.collection.site_access import (
    _NOT_SOURCES,
    PLAIN,
    SOURCE_TYPES,
    BoundedFetch,
    distinct_terms,
    failure_of,
    host_of,
    identity,
    source_type,
)
from agents.common.fact_parts import (
    ENTRY_BOXES,
    MAX_ENTRIES_PER_READ,
    entries_of,
    entry_value,
    same_entry,
    FACT_PARTS,
    missing_core,
    part_schema,
    part_supported,
    supported_parts,
)
from agents.discovery.search.actor_official import _HREF, about_link, homepage
from agents.discovery.search.actor_quality import registrable_domain
from agents.discovery.search.actor_scoring import _visible_html_text

logger = logging.getLogger(__name__)

# Boxes whose value is the reviewer-confirmed record (or is computed by the
# pipeline: classification, geocoding, hub assignment, relationships). The
# reader never overrides them; it only fills them when the record is silent.
RECORD_OWNED = frozenset({
    "official_identity", "actor_category_type", "parent_connection", "website",
    "description", "sector_topic", "hub_assignment",
})
# Boxes the reader is asked about. Location and why-matched are asked so that a
# record without them can still be filled from the organisation's own pages.
COMMON_READ_FIELDS = (
    "location", "why_matched", "recent_activity", "funding_signal",
    "international_connection", "um6p_ocp_connection",
)

# Each box's instruction is its definition in field_specs (29 Nov 2026): what to bring,
# what never counts and what a good answer looks like.
FIELD_CRITERIA: dict[str, str] = _field_specs.criteria()

# Pages most likely to state a category's boxes, by link path or label.
_CATEGORY_PAGE_HINTS: dict[str, tuple[str, ...]] = {
    "university_academic": ("research", "centers", "institutes", "programs", "departments"),
    "research_center": ("research", "projects", "funding", "sponsors", "partners"),
    "national_laboratory": ("research", "programs", "capabilities", "facilities"),
    "applied_facility": ("capabilities", "services", "facilities", "testing", "projects"),
    "hospital_clinical": ("research", "clinical-trials", "innovation", "programs"),
    "company": ("solutions", "products", "projects", "locations", "company"),
    "startup": ("technology", "solution", "product", "news", "company"),
    "innovation_platform": ("programs", "portfolio", "startups", "cohort", "impact"),
    "investor": ("portfolio", "strategy", "approach", "funds", "investments"),
    "government": ("programs", "grants", "funding", "incentives", "initiatives"),
    "foundation_nonprofit": ("programs", "grants", "initiatives", "impact", "projects"),
    "association_network": ("members", "membership", "initiatives", "working-groups",
                            "programs"),
}
_GENERIC_HINTS = ("programs", "projects", "research", "initiatives", "news")
# A site that refuses the agent is read through other pages naming it: three at
# most, so a parent's site is not read further than it was.
MAX_FALLBACK_PAGES = 3
# Where funding, awards and recent work are announced: read beside the topic page.
_EVIDENCE_HINTS = ("news", "press", "funding", "grants", "awards", "announcements",
                   "projects", "impact", "annual-report", "stories", "media")
# Boxes about the organisation as a whole, judged on the page even when it does
# not repeat the organisation's name.
_ABOUT_ITSELF = frozenset({"why_matched", "location"})
MAX_PAGE_CHARS = 7000


def light_criteria_rows(actor_category: str | None = None) -> list[tuple[str, str]]:
    """(box, criterion) for the common boxes and one category's boxes, or all."""
    categories = [actor_category] if actor_category else list(CATEGORY_LIGHT_FIELDS)
    keys = list(COMMON_READ_FIELDS)
    for category in categories:
        keys += [k for k in CATEGORY_LIGHT_FIELDS[category] if k not in keys]
    return [(key, FIELD_CRITERIA[key]) for key in keys]


@dataclass
class LightRead:
    """What was read for one organisation, and what each box got."""

    pages: list[str] = field(default_factory=list)
    evidence: dict[str, dict] = field(default_factory=dict)
    rejected: dict[str, str] = field(default_factory=dict)
    cost_usd: float = 0.0
    error: str | None = None
    # url -> official | official_parent | government | third_party
    sources: dict[str, str] = field(default_factory=dict)
    # What was tried when its own site was closed, in plain words.
    attempts: list[dict] = field(default_factory=list)
    # url -> the page's text, kept for the run (never written to a record).
    texts: dict[str, str] = field(default_factory=dict)
    # Its recorded address no longer exists and this is its current site (4 Nov 2026).
    moved_to: str | None = None
    # 6 Nov 2026: the targeted follow-ups made for boxes the first read left
    # unstated, and how many of the category's essential boxes are filled.
    followups: list[dict] = field(default_factory=list)
    completeness: dict = field(default_factory=dict)
    # 7 Dec 2026: box -> {value, reason}: found, but below its definition's bar
    # (field_standard) - not kept, so the registers and searches look further.
    weak: dict[str, dict] = field(default_factory=dict)
    # 8 Dec 2026 (Complete and Update): what the first read's own answer says about the
    # record itself - who it is, its kind, its category - checked by code afterwards
    # (update_reader.DefinitionsUpdateReader). Empty for the other readers.
    record_check: dict[str, dict] = field(default_factory=dict)
    # Whether its recorded website opened and named it (update_reader).
    website_check: dict = field(default_factory=dict)

    def as_record(self, *, model: str, read_at: datetime) -> dict:
        return {
            "pages_read": list(self.pages),
            "sources": dict(self.sources),
            "attempts": list(self.attempts),
            "read_at": read_at.isoformat(),
            "model": model,
            "cost_usd": round(self.cost_usd, 6),
            "rejected_answers": dict(self.rejected),
            "error": self.error,
            "moved_to": self.moved_to,
            "followups": list(self.followups),
            "completeness": dict(self.completeness),
        }


# ------------------------------------------------------------------ pages

def _stems(text: str) -> set[str]:
    return {w[:4] for w in re.findall(r"[a-z]{4,}", (text or "").casefold())}


# A street address on a page: a ZIP code, or "City, ST".
_ADDRESS = re.compile(r"(?<!\d)\d{5}(?:-\d{4})?(?!\d)|\b[A-Z][a-z]+(?: [A-Z][a-z]+)*, [A-Z]{2}\b")
_CONTACT_HINTS = ("contact", "locations", "offices", "headquarters", "find-us", "visit")


def _states_an_address(docs) -> bool:
    return any(_ADDRESS.search(_page_text(d.content or "")) for d in docs)


def choose_pages(fetch, website: str, *, topic_terms: Sequence[str] = (),
                 actor_category: str | None = None, want_location: bool = False,
                 max_pages: int = MAX_LIGHT_PULL_FETCHES, topic_pages: int = 1,
                 name: str = "") -> list:
    """Homepage, About page, topic or category pages, evidence pages: same site.

    ``max_pages`` bounds the pages (Light Pull: MAX_LIGHT_PULL_FETCHES); an
    organization update reads more (``update_reader``), with ``topic_pages``
    topic pages instead of one.

    ``fetch(url)`` returns a FetchedDoc (url, content). A page that cannot be
    fetched is skipped; the homepage failing means nothing can be read.

    When the location is asked for and no page read so far states an address,
    a page still free within the three (often no About page was found) goes to
    the organisation's contact page: Chevron, ExxonMobil and Shell were read on
    two pages each, with the headquarters on neither.
    """
    home = fetch(homepage(website) or website)
    docs = [home]
    site = registrable_domain(home.url)
    # 6 Nov 2026: a unit whose website is a page of its parent's site
    # (watereuse.org/sections/watereuse-arizona) had only its parent's pages
    # read. Its own page is read right after the site's home page.
    unit = None
    if urlsplit(website).path.strip("/") and website.rstrip("/") != home.url.rstrip("/"):
        try:
            unit = fetch(website)
            docs.append(unit)
        except Exception as exc:  # noqa: BLE001 - the parent's pages still count
            logger.info("unit page unavailable for %s: %s", website, exc)
    # 15 Dec 2026: the rest of a unit's pages are its own section's, chosen from its own
    # page. Texas Tech's water center was read on the university's student-media and
    # admissions pages, picked from the university's home page.
    # Only on its parent's site: a deep page of its own site (imagineh2o.org/accelerator,
    # whose site title names it) keeps the whole site.
    title = re.search(r"<title[^>]*>(.*?)</title>", home.content or "", re.S | re.I)
    own_site = bool(name) and bool(title) and quotes_name(name, [title.group(1)])
    section = unit_section(website) if unit is not None and not own_site else ""
    sources = [unit, home] if unit is not None else [home]

    def in_scope(target: str) -> bool:
        return not section or urlsplit(target).path.casefold().startswith(section)

    about = about_link(unit) if unit is not None else about_link(home)
    if about and in_scope(about):
        try:
            docs.append(fetch(about))
        except Exception as exc:  # noqa: BLE001 - the homepage alone still counts
            logger.info("about page unavailable for %s: %s", website, exc)
    topic = _stems(" ".join(topic_terms))
    hints = _CATEGORY_PAGE_HINTS.get(actor_category or "", _GENERIC_HINTS)
    seen = {d.url.rstrip("/") for d in docs}
    scored: dict[str, tuple[int, str]] = {}
    for href, label, source in ((h, l, doc) for doc in sources
                                for h, l in _HREF.findall(doc.content or "")):
        target = urljoin(source.url, href.strip())
        if registrable_domain(target) != site or target.rstrip("/") in seen or not in_scope(target):
            continue
        if re.search(r"\.(pdf|jpg|png|zip|docx?)$|^mailto:|/(login|cart|donate)", target, re.I):
            continue
        words = f"{urlsplit(target).path} {re.sub(r'<[^>]+>', ' ', label)}".casefold()
        score = 2 * len(_stems(words) & topic) + sum(h in words for h in hints)
        if score and score > scored.get(target.rstrip("/"), (0, ""))[0]:
            scored[target.rstrip("/")] = (score, target)
    # The best-scoring first; ties keep the order of the home page's links.
    ranked = sorted(scored.values(), key=lambda pair: -pair[0])
    for _score, target in ranked[:max(1, topic_pages)]:
        if len(docs) >= max_pages:
            break
        try:
            docs.append(fetch(target))
        except Exception as exc:  # noqa: BLE001
            logger.info("topic page unavailable for %s: %s", website, exc)
    # Then the pages where funding, awards and recent work are announced (news,
    # funding, projects), leaving a place for the contact page when the location
    # is still unstated.
    reserve = 1 if want_location and not _states_an_address(docs) else 0
    evidence = [t for doc in sources for t in _evidence_pages(doc, site, {d.url.rstrip("/") for d in docs})
                if in_scope(t)]
    for target in dict.fromkeys(evidence):
        if len(docs) >= max_pages - reserve:
            break
        try:
            docs.append(fetch(target))
        except Exception as exc:  # noqa: BLE001
            logger.info("evidence page unavailable for %s: %s", website, exc)
    if want_location and len(docs) < max_pages and not _states_an_address(docs):
        seen = {d.url.rstrip("/") for d in docs}
        for href, label in _HREF.findall(home.content or ""):
            target = urljoin(home.url, href.strip())
            if registrable_domain(target) != site or target.rstrip("/") in seen:
                continue
            words = f"{urlsplit(target).path} {re.sub(r'<[^>]+>', ' ', label)}".casefold()
            if any(hint in words for hint in _CONTACT_HINTS):
                try:
                    docs.append(fetch(target))
                except Exception as exc:  # noqa: BLE001
                    logger.info("contact page unavailable for %s: %s", website, exc)
                break
    return docs[:max_pages]


def unit_section(website: str) -> str:
    """The part of its parent's site a unit's pages sit under, from its own address:
    /waterresources/index.php -> /waterresources/; /research/texas-water-research-network
    -> /research/texas-water-research-network/."""
    path = urlsplit(website or "").path.casefold()
    if not path.strip("/"):
        return ""
    last = path.rstrip("/").rsplit("/", 1)[-1]
    if "." in last:
        path = path.rstrip("/").rsplit("/", 1)[0] + "/"
    return path if path.endswith("/") else path + "/"


def _evidence_pages(home, site: str, seen: set[str]) -> list[str]:
    """Same-site links whose path or label names news, funding, awards or projects,
    best first, one per kind of page."""
    scored: list[tuple[int, str]] = []
    for href, label in _HREF.findall(home.content or ""):
        target = urljoin(home.url, href.strip())
        if registrable_domain(target) != site or target.rstrip("/") in seen:
            continue
        if re.search(r"\.(pdf|jpg|png|zip|docx?)$|^mailto:|/(login|cart|donate)", target, re.I):
            continue
        words = f"{urlsplit(target).path} {re.sub(r'<[^>]+>', ' ', label)}".casefold()
        score = sum(hint in words for hint in _EVIDENCE_HINTS)
        if score:
            scored.append((score, target))
    picked, kinds = [], set()
    for _score, target in sorted(scored, key=lambda pair: -pair[0]):
        path = urlsplit(target).path.casefold()
        kind = next((hint for hint in _EVIDENCE_HINTS if hint in path), target)
        if kind in kinds or target.rstrip("/") in {p.rstrip("/") for p in picked}:
            continue
        kinds.add(kind)
        picked.append(target)
    return picked


def first_address(website: str) -> str:
    """The first web address in a website field.

    Phase 1 stored some websites as several addresses with labels ("https://www.
    arizona.edu College of Engineering: https://engineering.arizona.edu ..."),
    which no reader can open: the first address is the organisation's own.
    """
    text = str(website or "").strip()
    match = re.search(r"https?://[^\s,;|]+", text)
    if match:
        return match.group(0).rstrip(".)")
    return text.split()[0] if text else text


def address_variants(website: str) -> list[str]:
    """Other spellings of the same site address: with or without www, on https.

    "Could not be reached" was often the address as stored (no www, or http),
    not the site: the same site under its other spelling is tried - never a
    different site, and never a way around a refusal.
    """
    parts = urlsplit(website if "://" in website else f"https://{website}")
    host = parts.hostname or ""
    if not host:
        return []
    other = host[4:] if host.startswith("www.") else f"www.{host}"
    path = parts.path or "/"
    return [u for u in (f"https://{other}{path}", f"https://{host}{path}")
            if u.rstrip("/") != website.rstrip("/")]


_GENERIC_NAME_WORDS = frozenset({"the", "and", "for", "inc", "llc", "center", "centre",
                                 "institute", "university", "group", "company"})
# Words many organisations' names share. A name made only of them ("Water For
# Tomorrow Project") is also another organisation's: 6 Nov 2026, a searched page
# about an EU programme of the same name gave an Arizona nonprofit its funding.
_COMMON_NAME_WORDS = frozenset({
    "water", "energy", "power", "tomorrow", "future", "project", "projects", "council",
    "foundation", "network", "alliance", "association", "initiative", "program",
    "programme", "fund", "solutions", "resources", "technology", "technologies",
    "services", "partners", "partnership", "coalition", "society", "research", "global",
    "national", "international", "american", "clean", "green", "sustainable",
    "environmental", "community", "development", "innovation", "hub", "lab", "labs",
    "systems", "action", "trust", "agency", "authority", "board", "office", "district"})


def collision_prone(name: str) -> bool:
    """A name made only of common words, likely shared by another organisation."""
    words = {w for w in re.findall(r"[a-z0-9]+", str(name or "").casefold())
             if len(w) > 3 and w not in _GENERIC_NAME_WORDS}
    return not words or words <= _COMMON_NAME_WORDS


def corroborated(website: str, html: str, text: str, place: Sequence[str]) -> bool:
    """A second sign a page is about THIS organisation: it links its website, or
    names the city or state its own pages give."""
    domain = registrable_domain(website or "")
    if domain and domain.casefold() in (html or "").casefold():
        return True
    lowered = (text or "").casefold()
    return any(p and len(p) > 2 and p.casefold() in lowered for p in place)


def quotes_name(name: str, quotes: Sequence[str]) -> bool:
    """The quotes name this organisation: its full name, or every distinctive word of it."""
    text = " ".join(" ".join(str(q) for q in quotes).casefold().split())
    if not text or not name:
        return False
    if " ".join(name.casefold().split()) in text:
        return True
    words = {w for w in re.findall(r"[a-z0-9]+", name.casefold())
             if len(w) > 3 and w not in _GENERIC_NAME_WORDS}
    return bool(words) and all(w in text for w in words)


# A page's footer is where most organisations print their address. The shared
# text extractor drops <footer> (right for scoring a page's content), so the
# location box was "not stated" on sites that state it in every footer. The
# reader keeps it, labelled, after the main text.
FOOTER_CHARS = 1200


def _footer_text(content: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(content or "", "html.parser")
    parts = soup.find_all("footer") + soup.find_all(attrs={"role": "contentinfo"})
    seen, lines = set(), []
    for part in parts:
        for element in part.find_all(["script", "style", "noscript", "template"]):
            element.decompose()
        for line in part.stripped_strings:
            line = " ".join(line.split())
            if line and line not in seen:
                seen.add(line)
                lines.append(line)
    return " ".join(lines)[:FOOTER_CHARS]


def _page_text(content: str, chars: int = MAX_PAGE_CHARS) -> str:
    footer = _footer_text(content)
    room = chars - (len(footer) + 10 if footer else 0)
    text = _visible_html_text(content or "")[:room]
    return f"{text}\nFooter: {footer}" if footer else text


def light_documents(docs, *, read_at: datetime,
                    chars: int = MAX_PAGE_CHARS) -> tuple[LightDocument, ...]:
    return tuple(
        LightDocument(url=d.url, text=_page_text(d.content or "", chars), date_read=read_at)
        for d in docs
    )


def without_repeats(documents: Sequence[LightDocument],
                    seen: set[str] | None = None) -> tuple[LightDocument, ...]:
    """Each page's text without the lines an earlier page of the same read already
    gave: its menus, footer and banners (6 Nov 2026: 16% of the text sent was
    such repeats). The model sees each line once; a quote is judged against the
    page it was shown on, so an answer still names the page that states it."""
    seen = set() if seen is None else seen
    out = []
    for doc in documents:
        kept = []
        for line in doc.text.split("\n"):
            key = " ".join(line.split()).casefold()
            if key and key in seen:
                continue
            seen.add(key)
            kept.append(line)
        out.append(LightDocument(url=doc.url, text="\n".join(kept), date_read=doc.date_read))
    return tuple(out)


# ------------------------------------------------------------------ extraction

def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or "")).casefold()
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"') \
        .replace("”", '"').replace("–", "-").replace("—", "-")
    return " ".join(re.findall(r"[a-z0-9$%.,'&-]+", text))


def quote_on_page(quote: str, page_text: str) -> bool:
    """The quote (normalised) appears on the page, or 80% of its words in order-free form."""
    q, p = _norm(quote), _norm(page_text)
    if not q:
        return False
    if q in p:
        return True
    words = [w for w in q.split() if len(w) > 2]
    if len(words) < 4:
        return False
    page_words = set(p.split())
    return sum(w in page_words for w in words) / len(words) >= 0.8


# 16 Dec 2026: lists of names (Other Names, Other Sectors).
NAME_LIST_BOXES = frozenset({"alternate_names", "additional_sectors"})
_VALUE_SHAPES: dict[str, dict] = {
    "alternate_names": {"type": "array", "maxItems": 6, "items": {"type": "string"}},
    # 16 Dec 2026 (GHUS): a sector GHUS's list does not have yet may be suggested, with a
    # one-line definition; a person approves it in Review before it joins the list.
    "additional_sectors": {"type": "array", "maxItems": 2, "items": {
        "type": "object", "required": ["name"],
        "properties": {"name": {"type": "string"},
                       "definition": {"type": "string", "description": (
                           "Only for a sector not on GHUS's list: one line saying what the "
                           "sector covers, in general terms, not about this organization.")}}}},
    "location": {
        "type": "object", "additionalProperties": False,
        "properties": {"city": {"type": ["string", "null"]},
                       "state": {"type": ["string", "null"]},
                       "country": {"type": ["string", "null"]}},
    },
    "why_matched": {
        "type": "object", "additionalProperties": False,
        "properties": {"strength": {"type": "string", "enum": ["strong", "moderate"]},
                       "reason": {"type": "string"}},
        "required": ["strength", "reason"],
    },
    "recent_activity": {
        "type": "object", "additionalProperties": False,
        "properties": {"date": {"type": "string"}, "description": {"type": "string"}},
        "required": ["date", "description"],
    },
    "rankings": {
        "type": "array",
        "items": {"type": "object", "additionalProperties": False, "properties": {
            "publisher": {"type": "string", "enum": ["QS", "THE", "U.S. News", "ARWU"]},
            "ranking_name": {"type": "string"}, "year": {"type": "string"},
            "ranked_entity": {"type": "string"}, "position": {"type": "string"},
            "subject": {"type": ["string", "null"]}},
            "required": ["publisher", "ranking_name", "year", "ranked_entity", "position"]},
    },
    "published_stage_or_trl": {
        "type": "object", "additionalProperties": False,
        "properties": {"stage": {"type": ["string", "null"]}, "trl": {"type": ["integer", "null"]},
                       "evidence": {"type": "string"}},
        "required": ["evidence"],
    },
}


# Funding attribution (GHUS, 6 Nov 2026): every funding entry says how this
# organisation stands to the money, and only funding it RECEIVED is kept. A
# programme it distributes, administers, announces for others or offers to
# applicants is not its funding (FirstLight's own grant programme, a state
# programme a nonprofit reported on, a scholarship an association runs).
FUNDING_ROLES = ("received", "distributed", "administered", "announced", "offered")
# 8 Dec 2026 (GHUS V3): a member of a funded consortium or multi-partner project. Its
# participation is kept, labelled; the award stays the consortium's, never its own.
# Asked only by the Complete and Update reader (``consortium_roles``).
CONSORTIUM_ROLE = "consortium_member"
CONSORTIUM_AWARD = "the consortium's total award, not its own share"
# Words that make it one of the project's members. "Consortium" alone does not: "the NSF
# awarded $15 million to the consortium" says nothing of who belongs to it.
_MEMBER_WORDS = re.compile(r"\b(?:members?|membership|partners?|partnering|collaborat\w*|"
                           r"participa\w*|co-?lead\w*|sub-?awards?|subrecipients?|part of)\b",
                           re.I)
_ROLE_WORDS = {
    "distributed": "funding it gives to others",
    "administered": "a programme it runs for a funder",
    "announced": "funding it reports for others",
    "offered": "an opportunity open to applicants",
}


def consortium_unconfirmed(quotes: Sequence[str], *, name: str, own_site: bool) -> str | None:
    """Why the quotes do not show the organisation in the funded consortium, or None: a
    quote must say it is a member or partner of it - and, on another site's page, name it
    in full. Its own name is left out of the check ("... Partnership" is not membership)."""
    own = re.compile(re.escape(" ".join(name.split())), re.I) if name.strip() else None
    stating = [q for q in quotes
               if _MEMBER_WORDS.search(own.sub(" ", str(q)) if own else str(q))]
    if not stating:
        return "no quote says it is a member or partner of the funded project"
    if not own_site and not any(names_in_full(name, "", "", q) for q in stating):
        return "the quote that names the consortium does not name this organisation"
    return None


def consortium_entry(item: Mapping) -> dict:
    """Its participation, labelled: the amount is marked as the consortium's whole award."""
    out = {k: v for k, v in item.items() if k != "role"}
    out["funding_type"] = "consortium participation" + (
        f" ({out['funding_type']})" if out.get("funding_type") else "")
    if out.get("amount"):
        out["amount"] = f"{out['amount']} ({CONSORTIUM_AWARD})"
    return out


def disagreement(raw, value, texts: Mapping[str, str]) -> list[dict]:
    """The other values pages give for a box, each kept only with its quote on a page read
    and only when it differs from the value given (8 Dec 2026, GHUS V3)."""
    from agents.common.fact_parts import same_text

    out = []
    for item in raw or ():
        if not isinstance(item, Mapping):
            continue
        other, quote = str(item.get("value") or "").strip(), str(item.get("quote") or "")
        page = str(item.get("page") or "")
        on = [u for u, t in texts.items() if quote and quote_on_page(quote, t)]
        if not other or not on or same_text(value, other):
            continue
        out.append({"value": other, "source_url": page if page in on else on[0],
                    "quote": quote[:300]})
    return out[:3]


def _value_shape(key: str, *, consortium: bool = False) -> dict:
    if key == "funding_signal":
        shape = dict(part_schema(key))
        shape["properties"] = {**shape["properties"], "role": {
            "type": "string",
            "enum": [*FUNDING_ROLES, *([CONSORTIUM_ROLE] if consortium else [])],
            "description": "How THIS organisation stands to this money, as the quotes show: "
                           "received (it is the recipient - awarded to it, raised by it, "
                           "granted to it), distributed (it gives or awards it to others), "
                           "administered (it runs the programme for a funder), announced "
                           "(it reports funding that went to others) or offered (an "
                           "opportunity open to applicants)."
                           + (" consortium_member: a funded consortium or multi-partner "
                              "project it belongs to; the amount is the whole award."
                              if consortium else "")}}
        shape["required"] = ["role"]
        return shape
    return _VALUE_SHAPES.get(key) or part_schema(key) or {"type": "string"}


# 14 Dec 2026 (agent optimization 9.2): the prompt asks each entry of an entry box for
# its own quotes, and an entry can be on another page than the first. Each entry may
# now name its own page and quotes; one that does not uses the box's. Each entry is
# then checked against the page it names, on its own.
ENTRY_EVIDENCE_KEYS = ("page", "quotes")


# How many other missing boxes the pages of one web search are also asked about.
SEARCH_EXTRA_BOXES = 4


def approved_criteria(base: Mapping[str, str], actor_category: str | None, *,
                      layer: str = "light") -> dict[str, str]:
    """A reader's box instructions, with GHUS's approved definition wherever the "Field
    definitions" document gives one (agent optimization 12): the approved document is
    the one source; the built-in instruction fills only what it does not define."""
    from agents.collection import field_definitions

    try:
        approved = field_definitions.criteria("actor", category=actor_category, layer=layer)
    except (KeyError, ValueError):
        approved = {}
    return {**base, **{key: text for key, text in approved.items() if key in base}}


RECORDED_CONTEXT_CHARS = 300


def _recorded_context(recorded: Mapping | None) -> dict:
    """The record's current values, short, as context (``recorded``), never evidence."""
    out = {}
    for key, value in dict(recorded or {}).items():
        if value in (None, "", [], {}):
            continue
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False,
                                                               default=str)
        out[str(key)] = " ".join(text.split())[:RECORDED_CONTEXT_CHARS]
    if out:
        out = {"note": "what the record holds now: context, not evidence", **out}
    return out


def _cited_entry_shape(shape: Mapping) -> dict:
    if shape.get("type") != "object":
        return dict(shape)
    return {**shape, "properties": {
        **shape.get("properties", {}),
        "page": {"type": "string", "description": "the url of the page that states this "
                 "entry, exactly as given; omit when it is the box's page"},
        "quotes": {"type": "array", "maxItems": 3, "items": {"type": "string"},
                   "description": "the sentences that state this entry, each up to 30 "
                                  "words copied exactly from its page; omit to use the "
                                  "box's quotes"}}}


def _entry_cites(value) -> bool:
    return any(isinstance(item, Mapping) and any(item.get(k) for k in ENTRY_EVIDENCE_KEYS)
               for item in entries_of(value))


# 8 Dec 2026 (GHUS V3): pages that disagree, with none clearly more authoritative, are
# reported beside the value given - never settled by date. Asked only by the Complete
# and Update reader (``report_disagreement``); an entry box lists every entry instead.
DISAGREEMENT_SCHEMA = {
    "type": "array", "maxItems": 3,
    "description": "only when pages disagree on this box and none is clearly more "
                   "authoritative: each other value, with its page and its quote copied "
                   "exactly; omit otherwise",
    "items": {"type": "object", "additionalProperties": False,
              "properties": {"value": {"type": "string"}, "page": {"type": "string"},
                             "quote": {"type": "string"}},
              "required": ["value", "page", "quote"]},
}


def _answer_schema(fields: Sequence[str], urls: Sequence[str],
                   criteria: Mapping[str, str] = FIELD_CRITERIA, *,
                   disagreement: bool = False, consortium: bool = False) -> dict:
    props = {}
    for key in fields:
        parts = FACT_PARTS.get(key)
        props[key] = {
            "type": "object", "additionalProperties": False,
            "description": criteria[key] + (
                " Fill each part separately; leave a part empty when no page states it."
                if parts else ""),
            "properties": {
                "stated": {"type": "boolean",
                           "description": "true only if one of the pages states this"},
                "value": ({"type": "array", "maxItems": MAX_ENTRIES_PER_READ,
                           "items": _cited_entry_shape(_value_shape(key, consortium=consortium)),
                           "description": "each one the pages state, newest first; "
                                          "omit if not stated. An entry found on another "
                                          "page than the box's gives its own page and "
                                          "quotes"}
                          if key in ENTRY_BOXES else
                          {**_value_shape(key),
                           "description": "the answer, from the page only; omit if not stated"}),
                # The URL as given; a page that was not read is refused when the
                # answer is judged. Not an enum of this read's URLs, so the tool
                # is the same for every organisation of a category and its prompt
                # is cached (6 Nov 2026).
                "page": {"type": "string",
                         "description": "the url of the page that states it, exactly as given"},
                "quotes": {"type": "array", "maxItems": 8 if key in ENTRY_BOXES else 4,
                           "items": {"type": "string"},
                           "description": "the sentences that state it, each up to 30 words "
                                          "copied exactly from that page"},
                **({"disagreement": DISAGREEMENT_SCHEMA}
                   if disagreement and key not in ENTRY_BOXES else {}),
            },
            "required": ["stated"],
        }
    return {"type": "object", "additionalProperties": False, "properties": props,
            "required": list(fields)}


# 14 Dec 2026 (agent optimization 7): the organisation rules Complete and Update
# reads with (``org_rules``); one standard for every organisation reader.
_SYSTEM = ORG_SYSTEM


RECENT_YEARS = 2
_MONTHS = {name: number for number, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"),
    ("may",), ("june", "jun"), ("july", "jul"), ("august", "aug"),
    ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
    ("december", "dec")), start=1) for name in names}
_UNDATED = re.compile(r"\b(not specified|unspecified|undated|unknown|no date|not stated|n/a)\b",
                      re.IGNORECASE)
# What the organisation's website did, not what the organisation did.
_NOT_AN_ACTIVITY = re.compile(
    r"\b(published|posted|updated|shared|added)\s+(new\s+)?(content|information|"
    r"(a |an )?(web ?page|page|post|blog post))\b|\bits (web ?site|newsroom)\b",
    re.IGNORECASE)


def _not_recent(key: str, value: object, read_at: datetime) -> str | None:
    """Recent activity must say when, and when must be recent.

    The first live read accepted a programme launch dated October 2021 as
    NEW Water's "recent activity". The date must name a year no more than
    RECENT_YEARS before the read; with a month, no more than RECENT_YEARS*12
    months (a year alone let "July 5, 2024" pass in October 2026). A date that
    says it is not given ("not specified, listed under October 2026 newsroom
    items") is no date, and the website publishing content is not something
    the organisation did.
    """
    if key != "recent_activity" or not isinstance(value, Mapping):
        return None
    date = str(value.get("date") or "")
    if _UNDATED.search(date):
        return "the page gives no date for it, so it cannot be shown to be recent"
    years = [int(y) for y in re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", date)]
    if not years:
        return "the date given names no year, so it cannot be shown to be recent"
    if max(years) < read_at.year - RECENT_YEARS:
        return (f"dated {max(years)}: more than {RECENT_YEARS} years before the read, "
                "so not recent activity")
    month_named = next((_MONTHS[word] for word in re.findall(r"[a-z]+", date.casefold())
                        if word in _MONTHS), None)
    if min(years) > read_at.year or (len(set(years)) == 1 and years[0] == read_at.year
                                     and month_named and month_named > read_at.month):
        # 6 Nov 2026: a webinar dated January 2027 was read as recent activity.
        return f"dated {date.strip()}: after the read, so upcoming, not recent activity"
    month = next((_MONTHS[word] for word in re.findall(r"[a-z]+", date.casefold())
                  if word in _MONTHS), None)
    if month and len(set(years)) == 1:
        months_ago = (read_at.year - years[0]) * 12 + read_at.month - month
        if months_ago > RECENT_YEARS * 12:
            return (f"dated {date.strip()}: more than {RECENT_YEARS} years before the read, "
                    "so not recent activity")
    if _NOT_AN_ACTIVITY.search(str(value.get("description") or "")):
        return "it describes the website's content, not something the organisation did"
    return None


def _field_standard_grade(key: str, value: object, quotes: Sequence[str], page: str) -> str | None:
    """Why a box's value is below its definition's bar (field_standard), or None."""
    from agents.collection.field_standard import grade

    return grade("actor", key, value, quotes=quotes, source_url=page)


def _normal_location(value: Mapping) -> dict:
    """The page's city and state, with the state as its USPS code and the US named.

    "Stanford, California" and "Montpelier, VT" were stored in two shapes, and
    with no country. Only the page's own words are used: a state is coded when
    it is one, and the country is the US only when the state is a US state.
    """
    from agents.common.geography import normalize_state

    city = " ".join(str(value.get("city") or "").split()) or None
    state_text = " ".join(str(value.get("state") or "").split()) or None
    country = " ".join(str(value.get("country") or "").split()) or None
    code = normalize_state(state_text) if state_text else None
    us_country = (country or "").casefold() in {"", "us", "usa", "united states",
                                                "united states of america"}
    out = {"city": city, "state": code if code and us_country else state_text,
           "country": "USA" if code and us_country else country}       # the one saved form
    return {key: item for key, item in out.items() if item}


# Boxes an organisation's own three pages rarely state (2026-11-02: four new
# Massachusetts research centres, funding found for none). When the first read
# leaves one of these not stated, one web search looks for it on other pages
# that name the organisation - its news, a funder's or agency's announcement -
# and those pages are judged by the same quote and evidence rules. Still not
# stated after that means: its own pages and the search results were read.
# The Light Pull's searches when a box is still missing: its first search, for these
# three boxes only (discovery keeps its bound). An update searches every missing box
# with each of its searches in turn (update_reader, field_specs).
EVIDENCE_SEARCHES: dict[str, tuple[str, ...]] = {
    key: _field_specs.FIELDS[key].searches[:1]
    for key in ("funding_signal", "recent_activity", "location")}

# Boxes a record is not useful without (GHUS, 6 Nov 2026): where it is, why it
# fits, and what makes it this kind of organisation. When the first read leaves
# one unstated, the reader looks further before the box stays not stated: first
# on the organisation's own site (the pages most likely to state the missing
# boxes, one call for all of them), then by the evidence searches above. It
# stops when the boxes are filled, the pages run out, or the budget is reached.
ESSENTIAL_COMMON = _field_specs.essential(None)
ESSENTIAL_BOXES: dict[str, tuple[str, ...]] = {
    category: _field_specs.essential(category)[len(ESSENTIAL_COMMON):]
    for category in CATEGORY_LIGHT_FIELDS}
# Looked for too when missing, though a record can be useful without them.
SOUGHT_WHEN_MISSING = ("funding_signal", "recent_activity")
# Own-site pages likely to state a box, by link path or label.
_BOX_PAGE_HINTS: dict[str, tuple[str, ...]] = _field_specs.page_hints()
_GENERIC_BOX_HINTS = ("about", "research", "projects", "programs", "overview", "what-we-do")
FOLLOWUP_PAGES = 2            # extra own-site pages, read once for every missing box
# A follow-up is made only while this much of the run's budget is left, so the
# organisations still to read keep theirs.
FOLLOWUP_MIN_LEFT_USD = 0.20


def essential_boxes(actor_category: str | None) -> tuple[str, ...]:
    return (*ESSENTIAL_COMMON, *ESSENTIAL_BOXES.get(actor_category or "", ()))


def completeness_of(evidence: Mapping[str, Mapping], actor_category: str | None,
                    wanted: Sequence[str]) -> dict:
    """How many of the category's essential boxes this read filled."""
    essential = [k for k in essential_boxes(actor_category) if k in wanted]
    found = [k for k in essential if (evidence.get(k) or {}).get("collection_state") == "found"]
    return {"essential": essential, "found": found,
            "missing": [k for k in essential if k not in found],
            "share": round(len(found) / len(essential), 2) if essential else None}


def _hints_for(missing: Sequence[str], box_hints: Mapping[str, Sequence[str]] | None) -> list[str]:
    """The link words most likely to lead to the missing boxes, in order."""
    box_hints = _BOX_PAGE_HINTS if box_hints is None else box_hints
    hints: list[str] = []
    for key in missing:
        hints += [h for h in box_hints.get(key, _GENERIC_BOX_HINTS) if h not in hints]
    return hints


def followup_targets(home, site: str, seen: set[str], missing: Sequence[str], *,
                     limit: int = FOLLOWUP_PAGES,
                     hints: Mapping[str, Sequence[str]] | None = None) -> list[str]:
    """Same-site links most likely to state the missing boxes, best first.

    ``hints`` are the page words per box; the Light boxes' own by default
    (``field_specs``), the Deep boxes' for a Deep Pull (``deep_pull_reader``).
    """
    hints = _hints_for(missing, hints)
    scored: list[tuple[int, str]] = []
    for href, label in _HREF.findall(getattr(home, "content", "") or ""):
        target = urljoin(home.url, href.strip()).split("#", 1)[0]
        if (registrable_domain(target) != site or target.rstrip("/") in seen
                or re.search(r"\.(pdf|jpg|png|zip|docx?)$|^mailto:|/(login|cart|donate)",
                             target, re.I)):
            continue
        words = f"{urlsplit(target).path} {re.sub(r'<[^>]+>', ' ', label)}".casefold()
        score = sum(len(hints) - i for i, h in enumerate(hints) if h in words)
        if score:
            scored.append((score, target))
    picked: list[str] = []
    for _score, target in sorted(scored, key=lambda pair: -pair[0]):
        if target.rstrip("/") not in {p.rstrip("/") for p in picked}:
            picked.append(target)
        if len(picked) >= limit:
            break
    return picked


_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)


def sitemap_targets(fetch, home_url: str, site: str, seen: set[str], missing: Sequence[str], *,
                    limit: int, hints: Mapping[str, Sequence[str]] | None = None) -> list[str]:
    """Pages of its sitemap whose address best matches the missing boxes' page hints.

    One request for /sitemap.xml (and, when it is an index, one for its first
    sitemap); nothing when the site has none. Only pages of the same site.
    """
    if limit <= 0:
        return []
    hints = _hints_for(missing, hints)
    root = f"{urlsplit(home_url).scheme or 'https'}://{urlsplit(home_url).netloc}"
    try:
        xml = getattr(fetch(f"{root}/sitemap.xml"), "content", "") or ""
        locs = _LOC.findall(xml)
        if locs and all(u.lower().endswith(".xml") for u in locs[:5]):
            xml = getattr(fetch(locs[0]), "content", "") or ""
            locs = _LOC.findall(xml)
    except Exception:  # noqa: BLE001 - no sitemap is the usual case
        return []
    scored = []
    for url in locs[:5000]:
        url = url.split("#", 1)[0]
        if (registrable_domain(url) != site or url.rstrip("/") in seen
                or re.search(r"\.(pdf|jpg|png|zip|xml|docx?)$", url, re.I)):
            continue
        path = urlsplit(url).path.casefold()
        depth = path.strip("/").count("/")
        score = sum(len(hints) - i for i, h in enumerate(hints) if h in path)
        if score:
            scored.append((score * 10 - depth, url))       # shallower pages first on a tie
    picked: list[str] = []
    for _score, url in sorted(scored, key=lambda pair: -pair[0]):
        if url.rstrip("/") not in {p.rstrip("/") for p in picked}:
            picked.append(url)
        if len(picked) >= limit:
            break
    return picked


MAX_EVIDENCE_PAGES = 2   # read per searched box
# Page requests per searched box, its own allowance (4 Nov 2026: two results not
# naming the company used the whole run's allowance before a news story about
# its $3 million award was read).
MAX_EVIDENCE_ATTEMPTS = 5


@dataclass
class ArchivedDoc:
    url: str
    content: str
    archived_at: str = ""


ARCHIVED_PAGES = 3   # its home page and the two pages it links that say most about it


def archived_site(fetch, website: str) -> list[ArchivedDoc]:
    """Its own site as the Internet Archive last copied it: the home page, then its
    About page and one page on its work, each the archive's latest copy."""
    from agents.collection.record_pages import archived_copy

    copy = archived_copy(fetch, website)
    if not copy:
        return []
    try:
        home = fetch(copy[0])
    except Exception:  # noqa: BLE001 - no copy can be read
        return []
    docs = [ArchivedDoc(copy[0], str(getattr(home, "content", "") or ""), copy[1])]
    wanted = ("about", "who-we-are", "mission", "programs", "work", "research", "projects")
    links = []
    for href, label in _HREF.findall(docs[0].content):
        target = urljoin(website, href.strip())
        if (registrable_domain(target) == registrable_domain(website)
                and any(w in (urlsplit(target).path + " " + label).casefold() for w in wanted)):
            links.append(target.split("#")[0])
    for link in list(dict.fromkeys(links))[:ARCHIVED_PAGES - 1]:
        more = archived_copy(fetch, link)
        if not more:
            continue
        try:
            doc = fetch(more[0])
        except Exception:  # noqa: BLE001
            continue
        docs.append(ArchivedDoc(more[0], str(getattr(doc, "content", "") or ""), more[1]))
    return [d for d in docs if _page_text(d.content).strip()]


def _names_it_first(hits, name: str) -> list:
    """Search results whose title or snippet names the organisation, first."""
    words = {w for w in re.findall(r"[a-z0-9]+", name.casefold())
             if len(w) > 3 and w not in _GENERIC_NAME_WORDS}

    def named(hit) -> int:
        text = f"{getattr(hit, 'title', '') or ''} {getattr(hit, 'snippet', '') or ''}".casefold()
        return sum(w in text for w in words)

    return sorted(hits, key=lambda hit: -named(hit))


def names_in_full(name: str, website: str, html: str, text: str) -> bool:
    """A page from another site is about THIS organisation only if it writes its full
    name (a leading "The" aside) or links to its website. Its distinct words are not
    enough there: for "The Water Council" that is "water" alone."""
    def norm(value: str) -> str:
        return " ".join(re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", value).casefold()))
    full = re.sub(r"^the ", "", norm(name))
    domain = registrable_domain(website or "")
    return bool(full and f" {full} " in f" {norm(text)} ") or bool(
        domain and domain.casefold() in (html or "").casefold())

_REGISTERS = ORG_REGISTERS
_OTHER_SOURCES = ORG_OTHER_SOURCES


class LightPullReader:
    """Fetch the three pages and answer every requested box, with checked quotes.

    ``fallback`` (site_access.Fallback) is used when the organisation's own
    website refuses the agent or cannot be read: other sources open to it,
    within the same three pages. Without it, a refusal is reported.

    The class attributes are what a reader of another layer changes - the
    boxes' criteria, the instructions and the tool's name (``deep_pull_reader``);
    the pages, the quote check and the evidence rules stay the same.
    """

    criteria: Mapping[str, str] = FIELD_CRITERIA
    # GHUS's sector names, set by the caller from the database: Other Sectors is chosen
    # from them only (16 Dec 2026).
    sector_names: tuple[str, ...] = ()
    system = _SYSTEM
    # Added to the prompt when some pages are not its own site, or are registers.
    other_sources_note = _OTHER_SOURCES
    registers_note = _REGISTERS
    tool_name = "fill_light_pull_boxes"
    tool_description = "Answer every Light Pull box from these pages only."

    evidence_searches: Mapping[str, tuple[str, ...]] = EVIDENCE_SEARCHES
    # An update looks for EVERY missing box it was asked, not only the essential ones,
    # consults the public registers, and makes more than one search per box
    # (update_reader, 29 Nov 2026). Discovery's Light Pull keeps its bound.
    seek_all_missing: bool = False
    use_registries: bool = False
    # Off for discovery's Light Pull; the Complete and Update reader turns them on.
    # 14 Dec 2026 (agent optimization 7): every organisation reader reports pages that
    # disagree and a consortium's member's participation, as Complete and Update does.
    report_disagreement: bool = True
    consortium_roles: bool = True
    # Which layer of the approved field definitions this reader's boxes take.
    definitions_layer: str = "light"
    searches_per_box: int = 1
    # How much is read: the Light Pull bound. An organization update reads more
    # (update_reader.UpdateReader).
    max_pages: int = MAX_LIGHT_PULL_FETCHES
    topic_pages: int = 1
    page_chars: int = MAX_PAGE_CHARS
    followup_pages: int = FOLLOWUP_PAGES
    # The page words per box for those follow-ups: None = the Light boxes' own
    # (field_specs); a Deep Pull gives its own (deep_pull_reader, 7 Dec 2026).
    box_page_hints: Mapping[str, Sequence[str]] | None = None

    def __init__(self, client, fetch, *, max_tokens: int = 3000, fallback=None,
                 answer_cache: Path | None = None):
        self.client = client
        self.fetch = fetch
        self.max_tokens = max_tokens
        self.fallback = fallback
        # 6 Nov 2026: the same question over the same page texts is answered once
        # and the answer reused, so repeated reads of identical sources give the
        # same facts (and cost nothing). Off unless a folder is given.
        self.answer_cache = answer_cache
        self.registries = None               # registries.Registries, made when first used

    def _ask(self, **kwargs) -> dict:
        """The model's answer, from the cache when this exact question was asked."""
        if self.answer_cache is None:
            return self.client.extract_with_tool(**kwargs) or {}
        import hashlib

        key = hashlib.sha256(json.dumps(
            {"model": str(getattr(self.client, "model", "")), **kwargs},
            sort_keys=True, default=str).encode("utf-8")).hexdigest()
        path = Path(self.answer_cache) / f"{key}.json"
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        answer = self.client.extract_with_tool(**kwargs) or {}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(answer, sort_keys=True), encoding="utf-8")
        except OSError:  # a cache that cannot be written is only a missed saving
            logger.info("light pull answer not cached: %s", path)
        return answer

    def read(self, *, name: str, website: str, actor_category: str | None,
             category_type: str = "", topic_terms: Sequence[str] = (),
             read_at: datetime | None = None, fields: Sequence[str] | None = None,
             state: str = "", recorded: Mapping | None = None) -> LightRead:
        read_at = read_at or datetime.now(UTC)
        self.criteria = approved_criteria(type(self).criteria, actor_category,
                                          layer=self.definitions_layer)
        if self.sector_names and "additional_sectors" in self.criteria:
            self.criteria = {**self.criteria, "additional_sectors": (
                self.criteria["additional_sectors"] + " GHUS's sectors: "
                + "; ".join(self.sector_names) + ". Use one of these names when one fits. When "
                "it substantially works in a field none of them covers, name that field as a new "
                "sector, a short general name like those above, with a one-line definition; GHUS "
                "review decides whether it joins the list.")}
        self._recorded_values = _recorded_context(recorded)
        website = first_address(website)
        result = LightRead()
        self._topic_terms = [t for t in topic_terms if t]
        wanted = list(fields) if fields is not None else [
            *COMMON_READ_FIELDS, *CATEGORY_LIGHT_FIELDS.get(actor_category or "", ())]
        spent = float(getattr(getattr(self.client, "cost_meter", None), "spent_usd", 0.0) or 0.0)
        fetch = BoundedFetch(self.fetch, self.max_pages)
        fallback = self.fallback
        if fallback:
            fallback.start()
        docs, failure = [], None
        held = fallback.blocked.blocked(website) if fallback else None
        if held:
            # Refused recently: not knocked on again during its cooldown.
            failure = {"kind": held["kind"], "plain": held["plain"]}
            fallback.note(website, "skipped", f"{held['plain']} Not tried again until "
                                              f"{held['retry_after'][:10]}.")
        else:
            try:
                docs = choose_pages(fetch, website, topic_terms=topic_terms,
                                    actor_category=actor_category,
                                    want_location="location" in wanted,
                                    max_pages=self.max_pages, topic_pages=self.topic_pages,
                                    name=name)
            except Exception as exc:  # noqa: BLE001 - an unreachable site is a stated outcome
                failure = failure_of(exc)
            if failure is not None and failure["kind"] in ("unreachable", "not_found", "timeout"):
                # The same site under its other address spelling (www, https).
                for variant in address_variants(website):
                    try:
                        docs = choose_pages(fetch, variant, topic_terms=topic_terms,
                                            actor_category=actor_category,
                                            want_location="location" in wanted,
                                            max_pages=self.max_pages,
                                            topic_pages=self.topic_pages, name=name)
                    except Exception:  # noqa: BLE001 - the first failure is the one reported
                        continue
                    failure = None
                    break
            if (failure is not None and failure["kind"] == "unreachable"
                    and fallback is not None and fallback.search is not None):
                # The address no longer exists (it fails under every spelling): its
                # current official site, found by one search and named on its page.
                moved = self._current_site(name, website, fallback)
                if moved is not None:
                    docs, failure = moved, None
                    result.moved_to = moved[0].url
            if failure is not None:
                if fallback:
                    fallback.blocked.record(website, failure)
                    fallback.note(website, "refused", failure["plain"],
                                  status=failure.get("status"))
        if docs and not any(_page_text(d.content or "").strip() for d in docs):
            failure, docs = {"kind": "no_text", "plain": PLAIN["no_text"]}, []
            if fallback:
                fallback.blocked.record(website, failure)
                fallback.note(website, "refused", failure["plain"])
        elif docs and fallback:
            fallback.blocked.clear(website)
        kinds = {d.url: "official" for d in docs}
        partial: set[str] = set()
        # A sub-unit whose website is its parent's: what those pages state is the
        # parent's unless the quotes name the unit (4 Nov 2026: a fund's
        # "geographic focus" came from its parent's rehabilitation services page).
        def names_it(doc) -> bool:
            return names_in_full(name, website, doc.content or "", _page_text(doc.content or ""))

        # Only when its site's home page does not name it is the site its parent's;
        # on its own site a page need not repeat its name. A website that is a page
        # of a larger site (/sections/watereuse-arizona) is on its parent's site
        # even when that home page mentions it (6 Nov 2026: a contact line there).
        # Discovery often records a deep page of an organisation's own site as its
        # website (imagineh2o.org/accelerator): that is its own site when the
        # site's title names it ("Imagine H2O"); the WateReuse Association's
        # title does not name WateReuse Arizona.
        unit_path = urlsplit(website or "").path.strip("/").casefold()
        on_sub_page = bool(unit_path) and not re.fullmatch(
            r"(en|en-us|us|home|index\.html?|default\.aspx?|main)", unit_path)
        site_title = re.search(r"<title[^>]*>(.*?)</title>", (docs[0].content or "") if docs else "",
                               re.S | re.I)
        titled = bool(site_title) and quotes_name(name, [site_title.group(1)])
        self._parent_site = bool(docs) and ((on_sub_page and not titled)
                                            or not names_it(docs[0]))
        self._name = name
        self._unit_page = website if on_sub_page else ""
        if not docs and fallback:
            # Its own site is closed to the agent: other sources open to it, still
            # three pages at most, each naming this organisation.
            # Its own budget: the refused attempt counted as one of the old three.
            for doc, kind, named in fallback.pages(BoundedFetch(self.fetch, MAX_FALLBACK_PAGES - 1),
                                                   name=name, website=website,
                                                   room=MAX_FALLBACK_PAGES,
                                                   text_of=lambda d: _page_text(d.content or "")):
                if (kind == "third_party" and collision_prone(name)
                        and not corroborated(website, doc.content or "",
                                             _page_text(doc.content or ""), [])):
                    # A name others share, on someone else's page that neither links
                    # its website: perhaps another organisation (6 Nov 2026).
                    fallback.note(doc.url, "not_about_it",
                                  "Its name is shared by other organisations and this page "
                                  "does not link its website, so it was not used.")
                    continue
                docs.append(doc)
                kinds[doc.url] = kind
                if named == "partial":
                    partial.add(doc.url)
        if not docs and website and getattr(self, "read_archived_copy", False):
            # 7 Dec 2026 (RMI, the Atkinson Center: nothing at all): its own site as
            # the Internet Archive last copied it - its own words, marked as a copy
            # and never above medium confidence.
            for doc in archived_site(self.fetch, website):
                docs.append(doc)
                kinds[doc.url] = "archived"
                if fallback:
                    fallback.note(doc.url, "used", "Read from " + SOURCE_TYPES["archived"]
                                  + (f", copied {doc.archived_at}" if doc.archived_at else "")
                                  + ".", source_type="archived")
        result.attempts = list(fallback.attempts) if fallback else []
        if not docs:
            result.error = (failure or {}).get("plain") or PLAIN["error"]
            if fallback and result.attempts:
                result.error += " No other source open to the agent names it."
            return result
        documents = without_repeats(light_documents(docs, read_at=read_at, chars=self.page_chars))
        result.pages = [d.url for d in documents]
        result.sources = {d.url: kinds.get(d.url, "official") for d in documents}
        texts = {d.url: d.text for d in documents}
        result.texts = texts
        if not any(t.strip() for t in texts.values()):
            result.error = PLAIN["no_text"]
            return result
        others = any(kind != "official" for kind in result.sources.values())
        user = json.dumps({
            "organisation": name, "category": actor_category, "topic": list(topic_terms),
            **self._record_context(),
            "pages": [{"url": d.url, "source": SOURCE_TYPES[result.sources[d.url]], "text": d.text}
                      for d in documents],
        }, ensure_ascii=False)
        schema = self._schema(wanted, result.pages)
        extras = self._record_check_schema()
        if extras:
            # Asked in the same call, so checking the record costs no new call
            # (8 Dec 2026: "integrate semantic validation into existing AI calls").
            schema = {**schema, "properties": {**schema["properties"], **extras},
                      "required": [*schema["required"], *extras]}
        answers = self._ask(
            system=self.system + (self.other_sources_note if others else ""), user=user,
            tool_name=self.tool_name, tool_description=self.tool_description,
            input_schema=schema,
            max_tokens=self.max_tokens,
            # The instructions and boxes are the same for every organisation of a
            # category: billed at a tenth when read again within minutes.
            cache_prefix=True,
        )
        for key in extras:
            if isinstance(answers.get(key), Mapping):
                result.record_check[key] = dict(answers[key])
        result.website_check = self._website_check(website, docs, kinds, result)
        self._after_first_read(result, wanted, name=name, actor_category=actor_category)
        first = result.pages[0]
        for key in wanted:
            answer = answers.get(key) if isinstance(answers.get(key), Mapping) else {}
            self._judge(result, key, answer, texts, partial, first=first, read_at=read_at,
                        actor_category=actor_category, category_type=category_type)
        home = docs[0] if kinds.get(docs[0].url) == "official" else None
        self._follow_up_own_site(result, wanted, home, name=name, partial=partial,
                                 topic_terms=topic_terms, read_at=read_at,
                                 actor_category=actor_category, category_type=category_type)
        if self.use_registries:
            self._registry_evidence(result, wanted, name=name, website=website, state=state,
                                    partial=partial, topic_terms=topic_terms, read_at=read_at,
                                    actor_category=actor_category, category_type=category_type)
        self._search_evidence(result, wanted, name=name, website=website, partial=partial,
                              read_at=read_at, actor_category=actor_category,
                              category_type=category_type)
        # Boxes the approved definitions build from the checked funding entries (9.6).
        from agents.collection.funding_derivations import derive as derive_funding
        derive_funding(result.evidence, wanted)
        result.completeness = completeness_of(result.evidence, actor_category, wanted)
        # A weak value a later page or register replaced is no longer reported.
        result.weak = {k: v for k, v in result.weak.items()
                       if (result.evidence.get(k) or {}).get("collection_state") != "found"}
        cost_meter = getattr(self.client, "cost_meter", None)
        if cost_meter is not None:
            result.cost_usd = float(cost_meter.spent_usd) - spent
        return result

    # -- hooks a reader of another layer fills (update_reader, 8 Dec 2026); here they
    #    change nothing, so discovery's Light Pull and the Deep Pull read as before.

    def _schema(self, fields, urls) -> dict:
        """The answer tool for these boxes, with this reader's options."""
        return _answer_schema(fields, urls, self.criteria,
                              disagreement=self.report_disagreement,
                              consortium=self.consortium_roles)

    def _record_context(self) -> dict:
        """What the record holds now, for the first read's message: context for telling
        this organisation apart from others, never evidence (14 Dec 2026)."""
        values = getattr(self, "_recorded_values", None)
        return {"recorded": values} if values else {}

    def _record_check_schema(self) -> dict:
        """Answers about the record itself asked in the first read's tool."""
        return {}

    def _website_check(self, website: str, docs, kinds, result: LightRead) -> dict:
        return {}

    def _after_first_read(self, result: LightRead, wanted: list[str], *, name: str,
                          actor_category: str | None) -> None:
        """Called once the first read's answer is in, before its boxes are judged."""

    def _can_spend(self) -> bool:
        """Whether the run's budget leaves room for a follow-up."""
        meter = getattr(self.client, "cost_meter", None)
        cap = getattr(meter, "max_usd", None)
        if meter is None or cap is None:
            return True
        return float(cap) - float(meter.spent_usd) >= FOLLOWUP_MIN_LEFT_USD

    def _missing(self, result: LightRead, wanted: Sequence[str],
                 actor_category: str | None) -> list[str]:
        sought = [*essential_boxes(actor_category), *SOUGHT_WHEN_MISSING]
        if self.seek_all_missing:
            # Every box asked that can be looked for, essential ones first.
            sought += [k for k in wanted if _field_specs.sought(k)]
        return [k for k in dict.fromkeys(sought) if k in wanted
                and (result.evidence.get(k) or {}).get("collection_state") != "found"]

    def _follow_up_own_site(self, result: LightRead, wanted: Sequence[str], home, *,
                            name: str, partial: set[str], topic_terms: Sequence[str],
                            read_at: datetime, actor_category: str | None,
                            category_type: str) -> None:
        """Read up to FOLLOWUP_PAGES more of its own pages for the boxes still missing.

        The pages are the ones whose links best match the missing boxes (its
        contact page for a location, its news or grants page for funding, its
        projects page for projects); the model is asked those boxes only, in
        one call, and every answer is judged exactly as the first read's.
        """
        missing = self._missing(result, wanted, actor_category)
        # Boxes of a corrected category ride in this same call (14 Dec 2026): never a
        # second paid read. Empty for every reader but the update reader.
        extra = [k for k in self._extra_followup_boxes()
                 if k not in missing and (result.evidence.get(k) or {}).get(
                     "collection_state") != "found"]
        missing = [*missing, *extra]
        if not missing or home is None:
            return
        if not self._can_spend():
            result.followups.append({"step": "own_site", "boxes": missing, "pages": [],
                                     "found": [], "stopped": "budget"})
            return
        site = registrable_domain(home.url)
        seen = {u.rstrip("/") for u in result.pages} | {home.url.rstrip("/")}
        # The pages the two rounds read before, in one call: no more text than then.
        pages = self.followup_pages * (2 if extra else 1)
        targets = followup_targets(home, site, seen, missing, limit=pages,
                                   hints=self.box_page_hints)
        fetch = BoundedFetch(self.fetch, pages + 2)
        if self.seek_all_missing and len(targets) < pages:
            # Pages its home page does not link to, from its sitemap (29 Nov 2026).
            targets += sitemap_targets(fetch, home.url, site, seen | {t.rstrip("/") for t in targets},
                                       missing, limit=pages - len(targets),
                                       hints=self.box_page_hints)
        docs = []
        for target in targets:
            try:
                docs.append(fetch(target))
            except Exception as exc:  # noqa: BLE001 - one page fewer
                logger.info("follow-up page unavailable for %s: %s", name, exc)
        # The lines the first read already gave (menus, footer) are not sent again:
        # those pages did not answer these boxes.
        seen = {" ".join(line.split()).casefold() for text in result.texts.values()
                for line in text.split("\n")}
        documents = [d for d in without_repeats(
            [d for d in light_documents(docs, read_at=read_at) if d.url not in result.texts],
            seen) if d.text.strip()]
        if not documents:
            result.followups.append({"step": "own_site", "boxes": missing, "pages": [],
                                     "found": [], "stopped": "no further page"})
            return
        for d in documents:
            result.pages.append(d.url)
            result.sources[d.url] = "official"
            result.texts[d.url] = d.text
        urls = [d.url for d in documents]
        user = json.dumps({
            "organisation": name, "category": actor_category, "topic": list(topic_terms),
            "pages": [{"url": d.url, "source": SOURCE_TYPES["official"], "text": d.text}
                      for d in documents],
        }, ensure_ascii=False)
        answers = self._ask(
            system=self.system, user=user, tool_name=self.tool_name,
            tool_description=self.tool_description,
            input_schema=self._schema(missing, urls),
            max_tokens=min(self.max_tokens, 400 + 250 * len(missing)),
        )
        found = []
        for key in missing:
            answer = answers.get(key) if isinstance(answers.get(key), Mapping) else {}
            before = result.rejected.pop(key, None)
            judged_as = self._box_category(key, actor_category, category_type)
            self._judge(result, key, answer, {u: result.texts[u] for u in urls}, partial,
                        first=result.pages[0], read_at=read_at,
                        actor_category=judged_as[0], category_type=judged_as[1])
            if (result.evidence.get(key) or {}).get("collection_state") == "found":
                found.append(key)
            elif before and key not in result.rejected:
                result.rejected[key] = before
        result.followups.append({"step": "own_site", "boxes": missing, "pages": urls,
                                 "found": found})
        if extra:
            self._extra_boxes_read(result, extra)

    def _extra_followup_boxes(self) -> list[str]:
        """Boxes asked in the own-site follow-up besides the missing ones (none here)."""
        return []

    def _box_category(self, key: str, actor_category: str | None,
                      category_type: str) -> tuple[str | None, str]:
        """The category a box is judged by: the record's, unless a reader says otherwise."""
        return actor_category, category_type

    def _extra_boxes_read(self, result: LightRead, boxes: list[str]) -> None:
        """Called after the follow-up read the extra boxes."""

    def _current_site(self, name: str, website: str, fallback) -> list | None:
        """The organisation's current site when its recorded address is dead.

        One web search for its name; a result counts only if its page names the
        organisation in full and either sits on the same domain as the old
        address or names it in its title - never a social, directory or news
        page. Its About page is read beside it when it links one.
        """
        terms = distinct_terms(name, website)
        old_host, old_domain = host_of(website), registrable_domain(website)
        try:
            hits = fallback.search(f'"{name}" official website') or []
        except Exception as exc:  # noqa: BLE001 - the dead address is then reported
            fallback.note(website, "search_failed",
                          "The search for its current site could not be made: "
                          + failure_of(exc)["plain"])
            return None
        fetch = BoundedFetch(self.fetch, MAX_FALLBACK_PAGES)
        for hit in hits[:5]:
            url = str(getattr(hit, "url", "") or "")
            host = host_of(url)
            if (not url or host == old_host or _NOT_SOURCES.search(host + ".")
                    or re.search(r"/(news|article|story|press|blog)s?/", url, re.I)):
                continue
            doc = fallback.try_fetch(fetch, url)
            if doc is None:
                continue
            text = _page_text(doc.content or "")
            title = re.search(r"<title[^>]*>(.*?)</title>", doc.content or "", re.S | re.I)
            titled = bool(title) and identity(title.group(1), title.group(1), terms) == "full"
            if identity(doc.content or "", text, terms) != "full" or not (
                    registrable_domain(url) == old_domain or titled):
                fallback.note(url, "not_about_it", "This page is not its official site.")
                continue
            fallback.note(website, "moved", f"Its recorded address no longer exists; its "
                                             f"current site is {url}.")
            docs = [doc]
            about = about_link(doc)
            if about and registrable_domain(about) == registrable_domain(url):
                extra = fallback.try_fetch(fetch, about)
                if extra is not None:
                    docs.append(extra)
            return docs
        return None

    def _judge(self, result: LightRead, key: str, answer: Mapping, texts: Mapping[str, str],
               partial: set[str], *, first: str, read_at: datetime,
               actor_category: str | None, category_type: str) -> None:
        """Keep one box's answer only if its quotes are on the page it names and it
        passes the Light Pull's evidence rules; otherwise record it not stated."""
        value = answer.get("value")
        page = str(answer.get("page") or "")
        not_found = {"collection_state": "not_found", "value": None, "source_url": first,
                     "date_read": read_at.isoformat(), "confidence": "medium",
                     "source_origin": "newly_found"}

        def refuse(reason: str | None = None) -> None:
            if reason:
                result.rejected[key] = reason[:200]
            result.evidence[key] = not_found

        if not answer.get("stated") or value in (None, "", [], {}):
            return refuse()
        if key in ENTRY_BOXES and _entry_cites(value):
            return self._judge_cited_entries(
                result, key, answer, texts, partial, first=first, read_at=read_at,
                actor_category=actor_category, category_type=category_type, refuse=refuse)
        if page not in texts:
            return refuse("answer named no page that was read")
        quotes = [str(q) for q in (answer.get("quotes") or []) if str(q or "").strip()]
        if answer.get("quote"):
            quotes.append(str(answer["quote"]))
        limit = 8 if key in ENTRY_BOXES else 4
        if quotes and not all(quote_on_page(q, texts[page]) for q in quotes):
            # A line two pages share is shown once, on the first (without_repeats):
            # an answer naming the second is credited to the one page that does
            # state every quote, word for word (6 Nov 2026: press-release
            # headlines also listed on the newsletter page).
            holders = [u for u, t in texts.items()
                       if u != page and all(quote_on_page(q, t) for q in quotes)]
            if len(holders) == 1:
                page = holders[0]
        if not quotes or len(quotes) > limit or not all(quote_on_page(q, texts[page]) for q in quotes):
            return refuse("the quote given is not on the page it names")
        # On its parent's site only "why it matched" may go unnamed: a location
        # there is the parent's (6 Nov 2026: WateReuse Arizona, read on
        # watereuse.org, got the national association's Alexandria, VA address).
        # Its own page on that site (its recorded website) speaks for it without
        # repeating its full name (7 Nov 2026: Scottsdale Water Resources' own page
        # on scottsdaleaz.gov). A location there still needs a quote naming it.
        own_page = page.rstrip("/") == str(getattr(self, "_unit_page", "") or "").rstrip("/")
        if (getattr(self, "_parent_site", False) and result.sources.get(page) == "official"
                and key != "why_matched" and not own_page
                and not quotes_name(getattr(self, "_name", ""), quotes)):
            return refuse("the page does not name this organisation, so what it states is "
                          "its parent's or another organisation's")
        if (getattr(self, "_parent_site", False) and key == "location"
                and isinstance(value, Mapping)):
            # The quote that gives the place must itself name this organisation: a
            # second quote naming it elsewhere (a contact's title) does not make
            # the parent's address its own.
            place = [str(value.get(k) or "").casefold() for k in ("city", "state") if value.get(k)]
            stating = [q for q in quotes if any(p and p in q.casefold() for p in place)]
            if stating and not quotes_name(getattr(self, "_name", ""), stating):
                return refuse("the quote that gives this place names its parent, not this "
                              "organisation")
        if key == "location" and isinstance(value, Mapping) and (value.get("state")
                                                                 or value.get("city")):
            # Where it IS, not where it works (6 Nov 2026: "solutions for Arizona"
            # placed a Tampa company in Arizona): an address, a based phrase, a
            # contact line or its name must give the place.
            from agents.common.location_evidence import quote_places_it

            if not quote_places_it(getattr(self, "_name", ""), quotes,
                                   state=value.get("state"), city=value.get("city")):
                return refuse("the quote says where it works, not where it is based: no "
                              "address, 'based in' or office names this place")
        if key in ENTRY_BOXES:
            return self._judge_entries(result, key, value, quotes, page, partial,
                                       read_at=read_at, actor_category=actor_category,
                                       category_type=category_type, refuse=refuse)
        dropped: list[str] = []
        if key in FACT_PARTS and isinstance(value, str):
            # Plain words where parts were asked: kept as written, if quoted.
            if not part_supported(value, " ".join(quotes)):
                return refuse("the answer is not in the quotes given")
        elif key in FACT_PARTS:
            # Each part must be in the quotes: a number not quoted, or a name
            # the quotes do not contain, is dropped - never kept as a guess.
            value, dropped = supported_parts(key, value, " ".join(quotes))
            core = missing_core(key, value)
            if value and core:
                return refuse(f"it names no {' or '.join(core)}, so it is not this kind of fact")
            if not value:
                return refuse("no part of the answer is in the quotes given: " + "; ".join(dropped))
        if key == "alternate_names" and isinstance(value, list):
            # A name is kept only when the quotes give it, word for word.
            said = " ".join(quotes).casefold()
            value = [n for n in value if str(n or "").strip() and str(n).strip().casefold() in said]
            if not value:
                return refuse("no name given is in the quotes")
        elif key == "additional_sectors" and isinstance(value, list):
            # One of GHUS's sectors by its listed name, or a new one with its definition
            # (16 Dec 2026): a name off the list without a definition is not kept.
            # Near-duplicates of a listed name are matched later (directory_updates.
            # sector_choice); the limits are writer.save's SECTOR_NAME_MAX and _DEFINITION_MAX.
            SECTOR_NAME_MAX, SECTOR_DEFINITION_MAX = 60, 400

            def sector_key(text):
                return " ".join(str(text).casefold().split())

            allowed = {sector_key(s): s for s in self.sector_names}
            kept = []
            for item in value:
                name = " ".join(str((item.get("name") if isinstance(item, dict) else item) or "").split())
                definition = " ".join(str((item.get("definition") if isinstance(item, dict) else "")
                                          or "").split())
                if not name:
                    continue
                if sector_key(name) in allowed:
                    kept.append({"name": allowed[sector_key(name)]})
                elif (definition and len(name) <= SECTOR_NAME_MAX
                      and len(definition) <= SECTOR_DEFINITION_MAX):
                    kept.append({"name": name, "definition": definition})
            value = kept
            if not value:
                return refuse("no sector of GHUS's list, and no new sector with its definition")
        kind = result.sources.get(page, "official")
        candidate = {"collection_state": "found", "value": value, "source_url": page,
                     "date_read": read_at.isoformat(),
                     # Its own or its parent's official page naming it: high;
                     # a page naming it in part, or anyone else's: medium.
                     "confidence": "high" if kind in ("official", "official_parent", "registry")
                     and page not in partial else "medium",
                     "source_origin": "newly_found", "quotes": quotes[:4],
                     "source_type": kind}
        if dropped:
            candidate["dropped_parts"] = dropped
        try:  # the Light Pull's own evidence rules decide what is acceptable
            _fact(key, candidate, base_url=page, date_read=read_at,
                  actor_category=actor_category or "", category_type=category_type)
        except (ValueError, TypeError) as exc:
            return refuse(f"fails the Light Pull rule: {exc}")
        stale = _not_recent(key, value, read_at)
        if stale:
            return refuse(stale)
        weak = _field_standard_grade(key, value, quotes, page)
        if weak:
            result.weak[key] = {"value": value, "reason": weak, "source_url": page}
            return refuse(f"below the definition's bar: {weak}")
        if key == "location" and isinstance(value, Mapping):
            candidate["value"] = _normal_location(value)
        if self.report_disagreement:
            disputed = disagreement(answer.get("disagreement"), value, texts)
            if disputed:
                # 8 Dec 2026 (GHUS V3): not settled here - the box goes to Review with
                # every value and its quote, whatever the recorded value.
                candidate["disagreement"] = disputed
        result.evidence[key] = candidate

    def _judge_cited_entries(self, result: LightRead, key: str, answer: Mapping,
                             texts: Mapping[str, str], partial: set[str], *, first: str,
                             read_at: datetime, actor_category: str | None,
                             category_type: str, refuse) -> None:
        """An entry box whose entries cite their own pages: each entry is judged alone,
        against its own page and quotes (or the box's), by every rule of ``_judge``."""
        box_page = str(answer.get("page") or "")
        box_quotes = [str(q) for q in (answer.get("quotes") or []) if str(q or "").strip()]
        kept, cited, reasons, below = [], [], [], []
        found = []
        for item in entries_of(answer.get("value"))[:MAX_ENTRIES_PER_READ]:
            page, quotes = box_page, box_quotes
            if isinstance(item, Mapping):
                page = str(item.get("page") or "") or box_page
                own = [str(q) for q in (item.get("quotes") or []) if str(q or "").strip()]
                quotes = own or box_quotes
                item = {k: v for k, v in item.items() if k not in ENTRY_EVIDENCE_KEYS}
            one = LightRead(sources=result.sources)
            self._judge(one, key, {"stated": True, "value": [item], "page": page,
                                   "quotes": quotes}, texts, partial, first=first,
                        read_at=read_at, actor_category=actor_category,
                        category_type=category_type)
            got = one.evidence.get(key) or {}
            if got.get("collection_state") != "found":
                reasons.append(one.rejected.get(key) or "an entry is not in the quotes given")
                if key in one.weak:
                    below.extend(entries_of(one.weak[key].get("value")))
                continue
            found.append(got)
            for entry in entries_of(got.get("value")):
                if not any(same_entry(previous, entry) for previous in kept):
                    kept.append(entry)
                    cited.append({"entry": entry, "page": got.get("source_url"),
                                  "quotes": list(got.get("quotes") or [])[:3]})
        if not kept:
            if below:
                result.weak[key] = {"value": below, "reason": reasons[-1],
                                    "source_url": box_page or first}
            return refuse("; ".join(reasons) or "no entry is in the quotes given")
        quotes = list(dict.fromkeys(q for got in found for q in got.get("quotes") or []))
        result.evidence[key] = {
            "collection_state": "found",
            "value": entry_value(kept, today_year=read_at.year, key=key),
            "source_url": found[0]["source_url"], "date_read": read_at.isoformat(),
            "confidence": ("high" if all(g.get("confidence") == "high" for g in found)
                           else "medium"),
            "source_origin": "newly_found", "quotes": quotes[:8],
            "source_type": found[0].get("source_type"),
            "entry_sources": cited,
            **({"dropped_entries": reasons} if reasons else {})}

    def _judge_entries(self, result: LightRead, key: str, value, quotes: list[str], page: str,
                       partial: set[str], *, read_at: datetime, actor_category: str | None,
                       category_type: str, refuse) -> None:
        """An entry box: each entry is judged on its own; the ones that pass are kept."""
        kind = result.sources.get(page, "official")
        confidence = ("high" if kind in ("official", "official_parent", "registry")
                      and page not in partial else "medium")
        quotes_text = " ".join(quotes)
        items = entries_of(value)[:MAX_ENTRIES_PER_READ]
        kept, reasons, below = [], [], []
        for item in items:
            member = False
            if key == "funding_signal":
                role = (str(item.get("role") or "").strip().casefold()
                        if isinstance(item, Mapping) else "")
                member = role == CONSORTIUM_ROLE and self.consortium_roles
                if role != "received" and not member:
                    reasons.append(
                        f"not funding it received: {_ROLE_WORDS.get(role, 'its role is not stated')}")
                    continue
            if key in FACT_PARTS and isinstance(item, Mapping):
                item, _dropped = supported_parts(key, item, quotes_text)
                core = missing_core(key, item)
                if not item:
                    reasons.append("no part of the answer is in the quotes given")
                    continue
                if core:
                    reasons.append(f"it names no {' or '.join(core)}, so it is not this kind "
                                   "of fact")
                    continue
            elif isinstance(item, str) or len(items) > 1:
                # Several entries: each must be in the quotes, so a second one cannot
                # ride on the first one's quote. One entry is judged as before.
                said = (" ".join(str(v) for k, v in item.items() if k != "date")
                        if isinstance(item, Mapping) else item)
                if not part_supported(said, quotes_text):
                    reasons.append("an entry is not in the quotes given")
                    continue
            try:
                _fact(key, {"collection_state": "found", "value": item, "source_url": page,
                            "date_read": read_at.isoformat(), "confidence": confidence,
                            "source_origin": "newly_found"}, base_url=page, date_read=read_at,
                      actor_category=actor_category or "", category_type=category_type)
            except (ValueError, TypeError) as exc:
                reasons.append(f"fails the Light Pull rule: {exc}")
                continue
            stale = _not_recent(key, item, read_at)
            if stale:
                reasons.append(stale)
                continue
            if member and isinstance(item, Mapping):
                unconfirmed = consortium_unconfirmed(
                    quotes, name=str(getattr(self, "_name", "") or ""),
                    own_site=kind == "official" and not getattr(self, "_parent_site", False))
                if unconfirmed:
                    reasons.append(f"not confirmed as its consortium: {unconfirmed}")
                    continue
                item = consortium_entry(item)
            elif key == "funding_signal" and isinstance(item, Mapping):
                funder = str(item.get("funder") or "")
                own = str(getattr(self, "_name", "") or "")
                if funder and own and (names_in_full(own, "", "", funder)
                                       or names_in_full(funder, "", "", own)):
                    # 6 Nov 2026: "FirstLight Power" as the funder of FirstLight's
                    # own grant programme - funding it gives, not funding it received.
                    reasons.append("it names the organisation itself as the funder: funding "
                                   "it gives, not funding it received")
                    continue
                # The model's "received" is a claim; the quote that gives this
                # entry must show it (agents/common/funding_evidence.py). On its
                # parent's or anyone else's page that quote must also name it.
                from agents.common.funding_evidence import receipt_finding

                unconfirmed = receipt_finding(
                    item, quotes, name=str(getattr(self, "_name", "") or ""),
                    own_site=kind == "official" and not getattr(self, "_parent_site", False))
                if unconfirmed:
                    reasons.append(f"not confirmed as funding it received: {unconfirmed}")
                    continue
                if not str(item.get("date") or "").strip():
                    dated = re.search(r"/((?:19|20)\d{2})/(\d{1,2})/", page)
                    if dated:
                        item = {**item, "reported": f"{dated.group(1)}-{int(dated.group(2)):02d}"}
            from agents.collection.field_standard import entry_weakness

            weak = entry_weakness("actor", key, item, quotes_text)
            if weak:
                # Below the definition's bar (7 Dec 2026: "with support from" named
                # as funding; a US alliance as an international connection).
                reasons.append(f"below the definition's bar: {weak}")
                below.append(item)
                continue
            if not any(same_entry(previous, item) for previous in kept):
                kept.append(item)
        if not kept:
            if below:
                result.weak[key] = {"value": below, "reason": reasons[-1], "source_url": page}
            return refuse("; ".join(reasons) or "no entry is in the quotes given")
        result.evidence[key] = {
            "collection_state": "found",
            "value": entry_value(kept, today_year=read_at.year, key=key),
            "source_url": page, "date_read": read_at.isoformat(), "confidence": confidence,
            "source_origin": "newly_found", "quotes": quotes[:8], "source_type": kind,
            **({"dropped_entries": reasons} if reasons else {})}

    def _registry_evidence(self, result: LightRead, wanted: Sequence[str], *, name: str,
                           website: str, state: str, partial: set[str],
                           topic_terms: Sequence[str], read_at: datetime,
                           actor_category: str | None, category_type: str) -> None:
        """The public registers' records for the boxes still missing (29 Nov 2026).

        Wikidata, ROR, NSF, USAspending, the IRS filings ProPublica publishes and the
        SEC state some boxes exactly and for free (field_specs says which). Only a
        record that is provably this organization is used (registries.py); it is
        read like a page: the model answers those boxes from it, with quotes, and
        every answer is judged exactly as the first read's.
        """
        missing = self._missing(result, wanted, actor_category)
        by_register = _field_specs.registries_for(missing)
        if not by_register:
            return
        if not self._can_spend():
            result.followups.append({"step": "registers", "boxes": missing, "pages": [],
                                     "found": [], "stopped": "budget"})
            return
        if self.registries is None:
            from agents.collection.registries import Registries

            self.registries = Registries(today=read_at)
        words = [w for t in topic_terms for w in re.findall(r"[A-Za-z]{4,}", str(t))]
        looked = self.registries.lookup(list(by_register), name=name, website=website,
                                        category=actor_category, state=state, topic_words=words)
        boxes = list(dict.fromkeys(k for doc in looked.docs for k in by_register.get(doc.register, ())
                                   if (result.evidence.get(k) or {}).get("collection_state") != "found"))
        step = {"step": "registers", "boxes": missing, "registers": looked.notes,
                "pages": [d.url for d in looked.docs], "found": []}
        result.followups.append(step)
        if not looked.docs or not boxes:
            return
        from agents.collection.registries import REGISTER_NAMES

        for doc in looked.docs:
            if doc.url not in result.texts:
                result.pages.append(doc.url)
            result.sources[doc.url] = "registry"
            result.texts[doc.url] = doc.text
        urls = list(dict.fromkeys(d.url for d in looked.docs))
        user = json.dumps({
            "organisation": name, "category": actor_category, "topic": list(topic_terms),
            "pages": [{"url": d.url, "source": f"the public register {REGISTER_NAMES[d.register]}",
                       "text": d.text} for d in looked.docs],
        }, ensure_ascii=False)
        answers = self._ask(
            system=self.system + self.registers_note, user=user, tool_name=self.tool_name,
            tool_description=self.tool_description,
            input_schema=self._schema(boxes, urls),
            max_tokens=min(self.max_tokens, 600 + 350 * len(boxes)),
        )
        for key in boxes:
            answer = answers.get(key) if isinstance(answers.get(key), Mapping) else {}
            before = result.rejected.pop(key, None)
            self._judge(result, key, answer, {u: result.texts[u] for u in urls}, partial,
                        first=result.pages[0], read_at=read_at,
                        actor_category=actor_category, category_type=category_type)
            if (result.evidence.get(key) or {}).get("collection_state") == "found":
                step["found"].append(key)
            elif before and key not in result.rejected:
                result.rejected[key] = before

    def _search_evidence(self, result: LightRead, wanted: Sequence[str], *, name: str,
                         website: str, partial: set[str], read_at: datetime,
                         actor_category: str | None, category_type: str) -> None:
        """One web search for each searchable box the own pages left not stated.

        Only pages that name THIS organisation in full are read (at most
        MAX_EVIDENCE_PAGES per box, never a social or data-broker site), and the
        model is asked that one box over them alone. What it answers is judged
        exactly as the first read's answers are.
        """
        fallback = self.fallback
        if fallback is None or fallback.search is None:
            return
        if not {"official", "archived"} & set(result.sources.values()):
            # Its own site was closed and no copy of it was read: the fallback has
            # already searched for it.
            return
        order = (self._missing(result, wanted, actor_category) if self.seek_all_missing
                 else list(self.evidence_searches))
        missing = [key for key in order if key in wanted and self.evidence_searches.get(key)
                   and (result.evidence.get(key) or {}).get("collection_state") != "found"]
        if not missing:
            return
        own = host_of(website)
        topic = " ".join(self._topic_terms[:1]) if getattr(self, "_topic_terms", None) else ""
        search_name = re.sub(r"\s*\([^)]*\)", "", name).strip() or name
        plan = [(key, query) for key in missing
                for query in tuple(self.evidence_searches[key])[:self.searches_per_box]]

        for key, template in plan:
            if (result.evidence.get(key) or {}).get("collection_state") == "found":
                continue                          # an earlier search found it
            if not self._can_spend():
                result.followups.append({"step": "search", "boxes": [key], "pages": [],
                                         "found": [], "stopped": "budget"})
                break
            query = template.format(
                name=f'"{search_name}"', year=read_at.year, last_year=read_at.year - 1,
                topic=topic).replace("  ", " ").strip()
            try:
                hits = fallback.search(query) or []
            except Exception as exc:  # noqa: BLE001 - the box stays not stated
                fallback.note(query, "search_failed",
                              "The web search could not be made: " + failure_of(exc)["plain"])
                continue
            fallback.note(query, "searched",
                          f"Searched for {key.replace('_', ' ')}: {len(hits)} result(s).")
            docs = []
            fetch = BoundedFetch(self.fetch, MAX_EVIDENCE_ATTEMPTS)
            for hit in _names_it_first(hits, name):
                url = str(getattr(hit, "url", "") or "")
                if len(docs) >= MAX_EVIDENCE_PAGES:
                    break
                if (not url or url in result.texts or host_of(url) == own
                        or _NOT_SOURCES.search(host_of(url) + ".")):
                    continue
                doc = fallback.try_fetch(fetch, url)
                if doc is None:
                    continue
                if not names_in_full(name, website, doc.content or "", _page_text(doc.content or "")):
                    fallback.note(doc.url, "not_about_it",
                                  "This page does not name the organisation itself, so it "
                                  "was not used.")
                    continue
                if collision_prone(name):
                    loc = (result.evidence.get("location") or {})
                    place = ([str(v) for k, v in (loc.get("value") or {}).items()
                              if k in ("city", "state") and v]
                             if loc.get("collection_state") == "found"
                             and isinstance(loc.get("value"), Mapping) else [])
                    if not corroborated(website, doc.content or "",
                                        _page_text(doc.content or ""), place):
                        fallback.note(doc.url, "not_about_it",
                                      "Its name is shared by other organisations and this page "
                                      "neither links its website nor names its city or state, "
                                      "so it was not used.")
                        continue
                docs.append(doc)
            documents = [d for d in light_documents(docs, read_at=read_at) if d.text.strip()]
            if not documents:
                continue
            for d in documents:
                kind = source_type(d.url, website)
                result.sources[d.url] = kind
                result.texts[d.url] = d.text
                result.pages.append(d.url)
                fallback.note(d.url, "used", f"Read for {key.replace('_', ' ')} from "
                                             f"{SOURCE_TYPES[kind]}.", source_type=kind)
            user = json.dumps({
                "organisation": name, "category": actor_category,
                "pages": [{"url": d.url, "source": SOURCE_TYPES[result.sources[d.url]],
                           "text": d.text} for d in documents],
            }, ensure_ascii=False)
            urls = [d.url for d in documents]
            # 14 Dec 2026 (agent optimization 8.2): the pages one search found are asked
            # for the other boxes still missing too - a news story about a grant often
            # states the partner and the project - so one search can serve several
            # boxes, and a box found here is not searched for again.
            asked = [key, *[k for k in missing if k != key and (result.evidence.get(k) or {})
                            .get("collection_state") != "found"][:SEARCH_EXTRA_BOXES]]
            answers = self._ask(
                system=self.system + self.other_sources_note, user=user,
                tool_name=self.tool_name, tool_description=self.tool_description,
                input_schema=self._schema(asked, urls),
                max_tokens=1200 + 300 * (len(asked) - 1),
            )
            found_here = []
            for box in asked:
                answer = answers.get(box) if isinstance(answers.get(box), Mapping) else {}
                if box != key and not answer.get("stated"):
                    continue          # silence on an extra box changes nothing about it
                before = result.rejected.pop(box, None)
                self._judge(result, box, answer, {u: result.texts[u] for u in urls}, partial,
                            first=result.pages[0], read_at=read_at,
                            actor_category=actor_category, category_type=category_type)
                if box not in result.rejected and before and \
                        result.evidence[box]["collection_state"] != "found":
                    result.rejected[box] = before
                if result.evidence[box]["collection_state"] == "found":
                    found_here.append(box)
            result.followups.append({
                "step": "search", "boxes": asked, "pages": urls, "query": query,
                "found": found_here})
        result.attempts = list(fallback.attempts)
