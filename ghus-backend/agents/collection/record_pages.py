"""Fetch the right pages for an event or a person (GHUS, 7 Dec 2026: plan, fetch, read, check).

The 3-record test showed the reader's weakness was what it read, not the model:
ARPA-E's summit got two pages and never its Register, Sponsors or About page;
Sarah Porter got two third-party profiles and never her university's; most
search results were thrown away for not repeating the record's full name word
for word. This module gathers pages the way a researcher would:

1. the record's own pages (its website, registration page, profile page);
2. more of its OWN site - the links (or, failing that, the sitemap addresses)
   whose words match the fields still missing (``field_standard.page_hints``);
3. for a person, their organization's own site: one search names the site, one
   search restricted to it finds their profile;
4. web searches, kept when the result names the record's key words (not only
   its full name), so a summit called "2027 ARPA-E Energy Innovation Summit" is
   found as "ARPA-E Energy Innovation Summit";
5. when a site refuses the agent, its latest copy in the Internet Archive.

Every page carries the event or person data built into it (schema.org, which
most event sites publish for search engines: dates, venue, price, organizer) as
plain lines at the top of its text, so a quote can be copied from it and checked
like any other. Fetching costs nothing in AI terms; which pages are read is
decided later, field group by field group.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
from urllib.parse import quote as urlquote
from urllib.parse import urljoin, urlsplit

from agents.collection.field_standard import registrable

# Pages of a record's own site read beyond the pages it names.
OWN_SITE_PAGES = 8
# Pages a person's organization's site gives beyond their profile.
EMPLOYER_PAGES = 3
# Everything fetched for one record (fetching is free; reading is chosen later).
MAX_FETCHED = 16
PAGE_CHARS = 16000
STRUCTURED_TYPES = frozenset({
    "event", "businessevent", "educationevent", "exhibitionevent", "socialevent",
    "eventseries", "person", "organization", "place", "offer", "aggregateoffer",
})
_HREF = re.compile(r"""<a\b[^>]*?href\s*=\s*["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.I | re.S)
_TAGS = re.compile(r"<[^>]+>")
_STOP = frozenset({
    "the", "and", "for", "of", "in", "on", "at", "to", "a", "an", "&", "with", "by", "from",
    "conference", "summit", "symposium", "forum", "expo", "workshop", "annual", "meeting",
    "international", "national", "global", "edition", "event", "week",
})
# Sites that are never anyone's own site or profile.
_NOT_OWN = re.compile(r"(^|\.)(linkedin|facebook|twitter|x|instagram|youtube|wikipedia|"
                      r"eventbrite|10times|allevents|meetup|zoominfo|rocketreach|crunchbase|"
                      r"glassdoor|indeed|bloomberg|signalhire|contactout)\.", re.I)


@dataclass
class Page:
    url: str
    text: str                 # structured data lines, then the page's visible text
    html: str = ""
    kind: str = "own"         # own | own_site | employer | search | archived
    title: str = ""
    archived_at: str = ""     # the Internet Archive's date, for an archived copy


@dataclass
class Gathered:
    pages: list[Page] = field(default_factory=list)
    employer_site: str = ""   # a person's organization's registrable domain
    notes: list[dict] = field(default_factory=list)
    own_sufficient: bool = False   # its own pages opened and name it (8 Dec 2026)

    def note(self, step: str, **what) -> None:
        self.notes.append({"step": step, **what})


# ------------------------------------------------------------------ one page

def structured_lines(html: str) -> list[str]:
    """schema.org data built into the page (JSON-LD), as "type field: value" lines."""
    lines: list[str] = []
    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html or "",
                            re.I | re.S):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for item in _ld_items(data):
            kind = item.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if not any(str(k or "").casefold() in STRUCTURED_TYPES for k in kinds):
                continue
            label = "/".join(str(k) for k in kinds if k)
            for key, value in _flat(item):
                if value and len(lines) < 60:
                    lines.append(f"{label} {key}: {value}")
    return list(dict.fromkeys(lines))


def _ld_items(data: Any) -> list[dict]:
    if isinstance(data, list):
        return [i for d in data for i in _ld_items(d)]
    if isinstance(data, dict):
        if "@graph" in data:
            return _ld_items(data["@graph"])
        return [data]
    return []


def _flat(item: Mapping, prefix: str = "", depth: int = 0) -> Iterable[tuple[str, str]]:
    for key, value in item.items():
        if key.startswith("@") or key in ("image", "logo", "sameAs", "potentialAction"):
            continue
        name = f"{prefix}{key}"
        if isinstance(value, Mapping) and depth < 2:
            yield from _flat(value, f"{name}.", depth + 1)
        elif isinstance(value, list) and depth < 2:
            for v in value[:6]:
                if isinstance(v, Mapping):
                    yield from _flat(v, f"{name}.", depth + 1)
                else:
                    yield name, " ".join(str(v).split())[:300]
        elif not isinstance(value, (Mapping, list)):
            yield name, " ".join(_TAGS.sub(" ", str(value)).split())[:400]


def page_of(doc, kind: str, *, chars: int = PAGE_CHARS) -> Page | None:
    from agents.collection.light_pull_reader import _page_text

    html = str(getattr(doc, "content", "") or "")
    text = _page_text(html, chars)
    data = structured_lines(html)
    if data:
        text = "Event data built into this page:\n" + "\n".join(data) + "\n\n" + text
    if not text.strip():
        return None
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    return Page(url=str(getattr(doc, "url", "") or ""), text=text, html=html, kind=kind,
                title=" ".join(_TAGS.sub(" ", title.group(1)).split())[:200] if title else "")


# ------------------------------------------------------------------ the record's own site

def _score(path_and_label: str, hints: Sequence[str], key_hints: Sequence[str] = ()) -> int:
    """How well a link's address and words match the fields still missing; the hints
    of essential fields (``key_hints``) count three times."""
    words = re.findall(r"[a-z]+", path_and_label.casefold())
    joined = " ".join(words)
    return sum(3 if h in key_hints else 1 for h in hints if h.replace("-", " ") in joined)


def site_links(page: Page, hints: Sequence[str], seen: set[str], limit: int,
               key_hints: Sequence[str] = ()) -> list[str]:
    """The links on a page to the same site whose address or words match the hints,
    best first."""
    site = registrable(page.url)
    scored: dict[str, int] = {}
    for href, label in _HREF.findall(page.html or ""):
        target = urljoin(page.url, href.strip()).split("#")[0]
        if not target.startswith("http") or registrable(target) != site:
            continue
        if re.search(r"\.(pdf|jpe?g|png|gif|zip|docx?|xlsx?|pptx?|ics|mp4)(\?|$)", target, re.I):
            continue
        key = target.rstrip("/")
        if key in seen or key == page.url.rstrip("/"):
            continue
        label_text = " ".join(_TAGS.sub(" ", label).split())
        score = _score(urlsplit(target).path + " " + label_text, hints, key_hints)
        if score:
            scored[target] = max(score, scored.get(target, 0))
    return [u for u, _ in sorted(scored.items(), key=lambda kv: -kv[1])][:limit]


def sitemap_links(fetch: Callable, url: str, hints: Sequence[str], seen: set[str],
                  limit: int, key_hints: Sequence[str] = ()) -> list[str]:
    """Addresses from the site's sitemap whose words match the hints (one request, or
    two when it is an index)."""
    parts = urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}"
    try:
        xml = str(getattr(fetch(f"{root}/sitemap.xml"), "content", "") or "")
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)
        if locs and all(l.endswith(".xml") for l in locs[:3]):
            xml = str(getattr(fetch(locs[0]), "content", "") or "")
            locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)
    except Exception:  # noqa: BLE001 - no sitemap is the usual case
        return []
    scored = [(u, _score(urlsplit(u).path, hints, key_hints)) for u in locs
              if registrable(u) == registrable(url) and u.rstrip("/") not in seen]
    return [u for u, s in sorted(scored, key=lambda kv: -kv[1]) if s][:limit]


def home_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/"


# ------------------------------------------------------------------ searches

def key_words(name: str) -> list[str]:
    """The words that identify a record by name: no years, no generic event words."""
    words = re.findall(r"[a-z0-9][a-z0-9\-]*", str(name or "").casefold())
    return [w for w in words if w not in _STOP and not re.fullmatch(r"(19|20)\d{2}|\d+(st|nd|rd|th)",
                                                                       w) and len(w) > 1]


def names_it(record_type: str, name: str, text: str) -> bool:
    """A search result names the record: for a person, their first and last name; for
    an event, most of the key words of its name (allowing a missing year or edition)."""
    hay = " ".join(re.findall(r"[a-z0-9][a-z0-9\-]*", str(text or "").casefold()))
    words = key_words(name)
    if not words:
        return False
    if record_type == "person":
        parts = [w for w in re.findall(r"[a-z]+", name.casefold()) if len(w) > 1]
        return bool(parts) and parts[-1] in hay.split() and parts[0] in hay.split()
    found = sum(1 for w in words if w in hay.split() or w in hay)
    return found / len(words) >= (1.0 if len(words) <= 2 else 0.7)


def hit_parts(hit) -> tuple[str, str]:
    get = (lambda k: hit.get(k)) if isinstance(hit, Mapping) else (lambda k: getattr(hit, k, None))
    url = str(get("url") or "")
    text = " ".join(str(get(k) or "") for k in ("title", "snippet")) + " " + url
    return url, text


def search_hits(search: Callable | None, query: str, record_type: str, name: str, *,
                allowed_domains: Sequence[str] | None = None) -> list[str]:
    if search is None or not query.strip():
        return []
    try:
        hits = (search(query, allowed_domains=list(allowed_domains)) if allowed_domains
                else search(query)) or []
    except TypeError:                        # a search that takes no site restriction
        hits = [] if allowed_domains else (search(query) or [])
    except Exception:  # noqa: BLE001 - a failed search leaves the other pages
        return []
    urls = []
    for hit in hits:
        url, text = hit_parts(hit)
        if url.startswith("http") and names_it(record_type, name, text):
            urls.append(url)
    return urls


def institution(affiliation: str) -> str:
    """The institution in "Kyl Center for Water Policy, Arizona State University"."""
    parts = [p.strip() for p in re.split(r",|\bat\b|\|", str(affiliation or "")) if p.strip()]
    return parts[-1] if parts else ""


def employer_site(search: Callable | None, affiliation: str, *,
                  known: Sequence[str] = ()) -> str:
    """A person's organization's site (registrable domain): from a known address, or
    from one search for the organization, kept only when the result's title names it."""
    for url in known:
        if str(url or "").startswith("http") and not _NOT_OWN.search(urlsplit(url).hostname or ""):
            return registrable(url)
    org = institution(affiliation)
    if search is None or not org:
        return ""
    try:
        hits = search(f"{org} official website") or []
    except Exception:  # noqa: BLE001
        return ""
    words = [w for w in key_words(org) if len(w) > 2]
    for hit in hits:
        url, text = hit_parts(hit)
        host = urlsplit(url).hostname or ""
        if not url.startswith("http") or _NOT_OWN.search(host + "."):
            continue
        title = text.casefold()
        if words and sum(1 for w in words if w in title) / len(words) >= 0.7:
            return registrable(url)
    return ""


# ------------------------------------------------------------------ a closed site

def archived_copy(fetch: Callable, url: str) -> tuple[str, str] | None:
    """(address of the latest Internet Archive copy, its date) when there is one."""
    try:
        doc = fetch(f"https://archive.org/wayback/available?url={urlquote(url, safe='')}")
        data = json.loads(str(getattr(doc, "content", "") or "{}"))
        snap = ((data.get("archived_snapshots") or {}).get("closest") or {})
    except Exception:  # noqa: BLE001 - no copy, or the archive cannot be reached
        return None
    if not snap.get("available") or not snap.get("url"):
        return None
    stamp = str(snap.get("timestamp") or "")
    # "id_" asks for the page as it was, without the archive's own toolbar.
    raw = re.sub(r"/web/(\d{14})/", r"/web/\1id_/", str(snap["url"]), count=1)
    return raw.replace("http://", "https://", 1), (f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}"
                                                   if len(stamp) >= 8 else "")


# ------------------------------------------------------------------ gathering

def gather(record_type: str, payload: Mapping[str, Any], *, fetch: Callable,
           search: Callable | None, own_urls: Sequence[str], hints: Sequence[str],
           searches: Sequence[str], name: str, max_fetched: int = MAX_FETCHED,
           key_hints: Sequence[str] = (), search_only_if_needed: bool = False) -> Gathered:
    """Every page worth reading for one event or person, own pages first.

    ``search_only_if_needed`` (Complete and Update, 8 Dec 2026: "trigger additional
    searches only when existing sources are incorrect, inaccessible or insufficient"):
    when the record's own pages opened and name it, no web search is made here - the
    gap round searches later for the essential fields its pages did not state."""
    out = Gathered()
    seen: set[str] = set()

    def take(url: str, kind: str) -> Page | None:
        key = url.rstrip("/")
        if len(out.pages) >= max_fetched or key in seen or "linkedin.com" in url:
            return None
        seen.add(key)
        try:
            try:
                doc = fetch(url)
            except Exception as exc:  # noqa: BLE001
                # 7 Dec 2026: ARPA-E's site timed out once and answered at once after:
                # a time-out or a dropped connection is tried a second time.
                if not re.search(r"timeout|connect", type(exc).__name__, re.I):
                    raise
                doc = fetch(url)
        except Exception as exc:  # noqa: BLE001 - one page must not stop the others
            out.note("fetch_failed", url=url, reason=type(exc).__name__)
            return None
        page = page_of(doc, kind)
        if page is None:
            return None
        seen.add(page.url.rstrip("/"))
        out.pages.append(page)
        return page

    # 1. The record's own pages; a page that cannot be read: its archived copy.
    own_pages = []
    for url in own_urls:
        page = take(url, "own")
        if page is None and record_type == "event" and url.rstrip("/") in seen:
            copy = archived_copy(fetch, url)
            if copy:
                page = take(copy[0], "archived")
                if page:
                    page.archived_at = copy[1]
                    out.note("archived_copy", url=url, copy=copy[0], date=copy[1])
        if page is not None and page.kind == "own":
            own_pages.append(page)

    # 2. More of its own site: matching links, then its home page's, then the sitemap.
    if own_pages and hints:
        links: list[str] = []
        for page in own_pages:
            links += site_links(page, hints, seen, OWN_SITE_PAGES, key_hints)
        home = home_of(own_pages[0].url)
        if len(links) < OWN_SITE_PAGES and home.rstrip("/") not in seen:
            home_page = take(home, "own_site")
            if home_page is not None:
                links += site_links(home_page, hints, seen, OWN_SITE_PAGES, key_hints)
        if not links:
            links = sitemap_links(fetch, own_pages[0].url, hints, seen, OWN_SITE_PAGES,
                                  key_hints)
        ranked = sorted(dict.fromkeys(links), key=lambda u: -_score(
            urlsplit(u).path, hints, key_hints))
        added = [p.url for p in (take(u, "own_site") for u in ranked[:OWN_SITE_PAGES])
                 if p is not None]
        out.note("own_site", pages=added)

    # Its own pages opened and name it: they are the sources; searching is left to the
    # gap round, for what they do not state.
    own_named = [p for p in own_pages if names_it(record_type, name, f"{p.title} {p.text}")]
    out.own_sufficient = bool(own_named)
    if search_only_if_needed and own_named:
        if record_type == "person":
            # Their own profile names their organization: its site is their employer's.
            org_words = [w for w in key_words(institution(str(payload.get("affiliation") or "")))
                         if len(w) > 2]
            page = own_named[0]
            host = urlsplit(page.url).hostname or ""
            hay = f"{page.title} {page.text}".casefold()
            if org_words and not _NOT_OWN.search(host + ".") and (
                    sum(1 for w in org_words if w in hay) / len(org_words) >= 0.7):
                out.employer_site = registrable(page.url)
        out.note("search", skipped="its own pages opened and name it; the gap round searches "
                                   "for what they do not state")
        out.pages = without_repeat_lines(out.pages)
        return out

    # 3. A person's organization's own site: their profile there.
    if record_type == "person":
        known = [payload.get(k) for k in ("affiliation_website", "organization_website")]
        out.employer_site = employer_site(search, str(payload.get("affiliation") or ""),
                                          known=[u for u in known if u])
        if out.employer_site:
            urls = search_hits(search, f'"{name}"', "person", name,
                               allowed_domains=[out.employer_site])
            added = [p.url for p in (take(u, "employer") for u in urls[:EMPLOYER_PAGES])
                     if p is not None]
            out.note("employer_site", site=out.employer_site, pages=added)

    # 4. Web searches, kept when they name the record.
    for query in searches:
        if len(out.pages) >= max_fetched:
            break
        urls = search_hits(search, query, record_type, name)
        added = [p.url for p in (take(u, "search") for u in urls) if p is not None]
        out.note("search", query=query, pages=added)
    out.pages = without_repeat_lines(out.pages)
    return out


def without_repeat_lines(pages: Sequence[Page]) -> list[Page]:
    """Each page without the lines an earlier page of the same site already gave - its
    menus, footer and banners - so the AI reads each line once and is billed once.
    The event data block at the top of a page is always kept. Quotes are checked
    against this same text, so nothing the AI is shown is lost to the check."""
    seen: dict[str, set[str]] = {}
    out = []
    for page in pages:
        site = seen.setdefault(registrable(page.url), set())
        head, sep, body = page.text.partition("\n\n") if page.text.startswith(
            "Event data built into this page:") else ("", "", page.text)
        kept = []
        for line in body.split("\n"):
            key = " ".join(line.split()).casefold()
            if key and key in site:
                continue
            site.add(key)
            kept.append(line)
        text = (head + sep if head else "") + "\n".join(kept)
        out.append(Page(url=page.url, text=text, html=page.html, kind=page.kind, title=page.title,
                        archived_at=page.archived_at))
    return out


def more(record_type: str, *, fetch: Callable, search: Callable | None, queries: Sequence[str],
         name: str, seen: Iterable[str], allowed_domains: Sequence[str] | None = None,
         room: int = 4) -> list[Page]:
    """The gap round: pages from targeted searches, none already read."""
    done = {u.rstrip("/") for u in seen}
    pages: list[Page] = []
    for query in queries:
        for url in search_hits(search, query, record_type, name, allowed_domains=allowed_domains):
            if len(pages) >= room or url.rstrip("/") in done or "linkedin.com" in url:
                continue
            done.add(url.rstrip("/"))
            try:
                page = page_of(fetch(url), "search")
            except Exception:  # noqa: BLE001
                continue
            if page is not None:
                pages.append(page)
    return pages
