"""Fetch an organization's own pages and check quotes against them (no model calls).

A page that refuses automated visitors is read from its latest Wayback Machine copy
(archive.org) when that copy is at most a year old; the page records where it came from.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html import unescape
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

try:  # rapidfuzz is in the platform's requirements; difflib is the fallback.
    from rapidfuzz import fuzz as _fuzz
except ImportError:  # pragma: no cover
    _fuzz = None

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
PAGE_CHARS = 12_000       # about 3,000 tokens per page
MAX_PAGES = 8             # home page plus up to seven linked pages
TIMEOUT = 15
SITEMAP_MAX_BYTES = 5_000_000
ARCHIVE_MAX_AGE_DAYS = 365   # older copies are not used
ARCHIVE_API = "https://archive.org/wayback/available"

# Words in a link or its text that point to pages worth reading, most useful first.
LINK_WORDS = (
    "about", "who-we-are", "mission", "overview", "facts", "history", "research", "program",
    "initiative", "project", "partner", "fund", "grant", "invest", "portfolio",
    "news", "press", "product", "solution", "technology", "facilit", "member",
    "leadership", "contact", "location",
)
# The pages most likely to state a field (8 Dec 2026): read first when the field is missing,
# within the same number of pages.
FIELD_PAGE_WORDS = {
    "description": ("about", "mission", "overview", "who-we-are"),
    "city": ("contact", "location", "about"),
    "state": ("contact", "location", "about"),
    "country": ("contact", "location", "about"),
    "other_locations": ("location", "office", "campus", "facilit"),
    "parent_organization": ("about", "governance", "leadership", "history"),
    "operated_by": ("about", "governance", "management", "history"),
    "founding_year": ("history", "about"),
    "funding_signal": ("fund", "grant", "award", "sponsor", "news", "press"),
    "funding_summary": ("fund", "grant", "award", "sponsor"),
    "main_funders": ("fund", "sponsor", "support", "partner"),
    "current_activities": ("research", "program", "project", "initiative"),
    "recent_activity": ("news", "press", "update", "announcement"),
    "international_connections": ("partner", "international", "global"),
    "named_members": ("member",),
    "member_types": ("member",),
    "products_segments": ("product", "solution"),
    "technology_use_case": ("technology", "solution", "product"),
    "fund_size": ("fund", "portfolio", "invest"),
    "investment_thesis": ("strategy", "approach", "invest", "thesis"),
    "testing_capabilities": ("capabilit", "facilit", "service", "testing"),
}


def page_words_for(missing: list[str]) -> list[str]:
    """Link words for the missing fields, the first missing field's words first."""
    words: list[str] = []
    for key in missing:
        words += [w for w in FIELD_PAGE_WORDS.get(key, ()) if w not in words]
    return words


ARTICLE_DIRS = {"news", "blog", "blogs", "press", "press-releases", "stories", "story",
                "posts", "post", "articles", "article", "events", "event", "insights",
                "updates", "publications", "media"}
SKIP_WORDS = ("login", "signin", "cart", "privacy", "cookie", "terms", "careers/",
              "job", "donate", "calendar", "event-calendar", "/tag/", "/feed",
              "mailto:", "tel:", "javascript:")
SKIP_EXT = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".zip", ".doc", ".docx",
            ".xls", ".xlsx", ".ppt", ".pptx", ".mp4", ".mp3", ".svg")


@dataclass
class Page:
    url: str
    title: str
    text: str
    status: str = "ok"  # ok | blocked | error | missing | robots | old_copy
    via: str = ""        # "" (read directly), "archived copy of <date>", "Claude web fetch"


def host(url: str | None) -> str:
    netloc = urlparse(url or "").netloc.casefold()
    return netloc.removeprefix("www.")


def same_site(url: str, home: str) -> bool:
    """Same host only: on a university or a group's domain, another subdomain is
    usually another unit (mnrc.ucdavis.edu is not UC Davis itself)."""
    a = host(url)
    return bool(a) and a == host(home)


class Fetcher:
    """requests session with robots.txt respected and a per-run page cache."""

    def __init__(self, session: requests.Session | None = None, min_gap: float = 1.0,
                 retry_wait: float = 5.0):
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT,
                                     "Accept-Language": "en-US,en;q=0.8"})
        self._robots: dict[str, robotparser.RobotFileParser | None] = {}
        self.cache: dict[str, tuple[Page, str]] = {}
        self._last: dict[str, float] = {}
        self.min_gap, self.retry_wait = min_gap, retry_wait

    def _allowed(self, url: str) -> bool:
        parts = urlparse(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            parser = robotparser.RobotFileParser()
            try:
                resp = self.session.get(base + "/robots.txt", timeout=TIMEOUT)
                parser.parse(resp.text.splitlines() if resp.status_code == 200 else [])
            except requests.RequestException:
                parser.parse([])
            self._robots[base] = parser
        parser = self._robots[base]
        return parser is None or parser.can_fetch(USER_AGENT, url)

    def _wait_turn(self, url: str) -> None:
        """At most one request per second to the same site."""
        site = host(url)
        gap = self.min_gap - (time.monotonic() - self._last.get(site, 0.0))
        if gap > 0:
            time.sleep(gap)
        self._last[site] = time.monotonic()

    def _fetch(self, url: str) -> requests.Response:
        self._wait_turn(url)
        resp = self.session.get(url, timeout=TIMEOUT, allow_redirects=True)
        if resp.status_code in (429, 503):  # busy: one polite retry
            time.sleep(self.retry_wait)
            self._wait_turn(url)
            resp = self.session.get(url, timeout=TIMEOUT, allow_redirects=True)
        return resp

    def get(self, url: str) -> tuple[Page, str]:
        """Return the page and its raw HTML ("" when it could not be read)."""
        if url in self.cache:
            return self.cache[url]
        result = self._get(url)
        if result[0].status == "error" and urlparse(url).path in ("", "/"):
            # A home page that fails (often a certificate on www.) gets the other host.
            parts = urlparse(url)
            other = (parts.netloc[4:] if parts.netloc.startswith("www.")
                     else "www." + parts.netloc)
            alt = self._get(parts._replace(netloc=other).geturl())
            if alt[0].status == "ok":
                result = alt
        self.cache[url] = result
        return result

    def _get(self, url: str) -> tuple[Page, str]:
        if not self._allowed(url):
            return Page(url, "", "", "robots"), ""
        try:
            resp = self._fetch(url)
        except requests.RequestException:
            return Page(url, "", "", "error"), ""
        kind = resp.headers.get("content-type", "")
        if resp.status_code in (401, 403, 429, 503):
            return Page(url, "", "", "blocked"), ""
        if resp.status_code in (404, 410):
            return Page(url, "", "", "missing"), ""
        if resp.status_code >= 400 or "html" not in kind:
            return Page(url, "", "", "error"), ""
        html = resp.text
        title, text = html_to_text(html)
        if _is_challenge(title, text) or "_incapsula_resource" in html[:3000].casefold() \
                or len(text) < 80:
            return Page(resp.url or url, title, "", "blocked"), ""
        return Page(resp.url or url, title, text), html

    def archive_copy(self, url: str, today: date | None = None) -> tuple[Page, str]:
        """The latest Wayback Machine copy of a page, if at most a year old.

        The page keeps its own address (quotes cite it); `via` names the copy's date.
        """
        key = "archive:" + url
        if key in self.cache:
            return self.cache[key]
        today = today or datetime.now(UTC).date()
        result: tuple[Page, str] = (Page(url, "", "", "error"), "")
        snap: dict = {}
        for _ in range(2):  # the lookup service is often slow: one retry
            try:
                self._wait_turn(ARCHIVE_API)
                resp = self.session.get(ARCHIVE_API, timeout=30, params={
                    "url": url, "timestamp": today.strftime("%Y%m%d")})
                snap = (resp.json().get("archived_snapshots") or {}).get("closest") or {}
                break
            except (requests.RequestException, ValueError):
                continue
        stamp = str(snap.get("timestamp", ""))
        if snap.get("available") and str(snap.get("status")) == "200" and len(stamp) >= 8:
            taken = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))
            if (today - taken).days > ARCHIVE_MAX_AGE_DAYS:
                result = (Page(url, "", "", "old_copy", f"archived copy of {taken}"), "")
            else:
                raw = f"https://web.archive.org/web/{stamp}id_/{url}"  # the page as captured
                try:
                    self._wait_turn(raw)
                    resp = self.session.get(raw, timeout=40)
                    if resp.status_code == 200 and "html" in resp.headers.get("content-type", ""):
                        title, text = html_to_text(resp.text)
                        if not _is_challenge(title, text) and len(text) >= 80:
                            result = (Page(url, title, text, "ok", f"archived copy of {taken}"),
                                      resp.text)
                except requests.RequestException:
                    pass
        self.cache[key] = result
        return result


    def sitemap_urls(self, home: str, max_files: int = 4) -> list[str]:
        """Page addresses from the site's sitemap (robots.txt Sitemap lines, else
        /sitemap.xml). A sitemap index is followed to a few of its sitemaps, pages first."""
        parts = urlparse(home)
        base = f"{parts.scheme}://{parts.netloc}"
        self._allowed(home)  # reads robots.txt, which names the sitemaps
        parser = self._robots.get(base)
        queue = list((parser.site_maps() if parser else None) or [base + "/sitemap.xml"])
        urls: list[str] = []
        seen: set[str] = set()
        while queue and len(seen) < max_files:
            sitemap = queue.pop(0)
            if sitemap in seen:
                continue
            seen.add(sitemap)
            text = self._raw_text(sitemap)
            locs = [unescape(u.strip()) for u in
                    re.findall(r"<loc>(.*?)</loc>", text, re.DOTALL | re.IGNORECASE)]
            if "<sitemapindex" in text[:3000].casefold():
                queue += sorted(locs, key=lambda u: ("page" not in u.casefold(), len(u)))
            else:
                urls += locs
        return urls

    def _raw_text(self, url: str) -> str:
        """A text file (a sitemap), robots.txt respected; "" when it cannot be read."""
        if url.casefold().endswith(".gz") or not self._allowed(url):
            return ""
        try:
            resp = self._fetch(url)
        except requests.RequestException:
            return ""
        if resp.status_code != 200 or len(resp.content) > SITEMAP_MAX_BYTES:
            return ""
        return resp.text


def page_from_text(url: str, title: str, text: str, via: str) -> Page:
    """A page read by another reader (Claude web fetch); refused pages stay refused."""
    text = "\n".join(" ".join(line.split()) for line in (text or "").splitlines()
                     if line.strip())
    if _is_challenge(title or "", text) or len(text) < 80:
        return Page(url, title or "", "", "blocked", via)
    return Page(url, title or "", text, "ok", via)


def _is_challenge(title: str, text: str) -> bool:
    probe = (title + " " + text[:400]).casefold()
    return any(s in probe for s in ("just a moment", "attention required",
                                    "access denied", "verify you are human"))


def html_to_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = " ".join((soup.title.string or "").split()) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "svg", "form", "iframe"]):
        tag.decompose()
    # Menus and footers repeat on every page; keep the footer once (address lines).
    for tag in soup(["nav", "header"]):
        tag.decompose()
    text = soup.get_text("\n")
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return title, "\n".join(line for line in lines if line)


def page_links(html: str, base_url: str) -> dict[str, str]:
    """Every link on a page: address -> link text."""
    soup = BeautifulSoup(html, "html.parser")
    links: dict[str, str] = {}
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"]).split("#")[0].rstrip("/")
        text = " ".join(a.get_text(" ").split())
        links[url] = (links.get(url, "") + " " + text).strip()
    return links


def pick_links(html: str, base_url: str, limit: int = MAX_PAGES - 1) -> list[str]:
    """Same-site links whose address or text suggests about/research/funding pages."""
    return rank_links(page_links(html, base_url), base_url, limit)


def rank_links(candidates: dict[str, str], base_url: str,
               limit: int = MAX_PAGES - 1, wanted: list[str] | None = None) -> list[str]:
    """The most useful same-site pages among candidates (address -> link text, which is
    empty for sitemap entries): about, research, funding... one page per kind first.

    ``wanted`` are the link words of the fields still missing (``page_words_for``):
    a page they match comes before the general ones."""
    wanted = list(wanted or [])
    scored: dict[str, int] = {}
    for raw, text in candidates.items():
        url = raw.split("#")[0].rstrip("/")
        low = url.casefold()
        if not low.startswith("http") or not same_site(url, base_url):
            continue
        if any(w in low for w in SKIP_WORDS) or low.endswith(SKIP_EXT):
            continue
        if url.rstrip("/") == base_url.rstrip("/"):
            continue
        # An article (under news/, blog/... or with a long title as its address) is
        # matched on its link text only, and comes after the organization's own pages.
        segments = [p for p in urlparse(low).path.split("/") if p]
        words = [len(re.split(r"[-_]", p)) for p in segments]
        article = bool(segments) and (words[-1] >= 5 or (
            len(segments) >= 2 and any(p in ARTICLE_DIRS for p in segments[:-1])))
        address = " ".join(p for p, n in zip(segments, words) if n < 5 and not article)
        probe = address + " " + text.casefold()
        for rank, word in enumerate(LINK_WORDS):
            if word in probe:
                score = len(LINK_WORDS) - rank - len(segments) - (30 if article else 0)
                scored[url] = max(scored.get(url, -99), score)
                break
        hit = next((i for i, w in enumerate(wanted) if w in probe), None)
        if hit is not None:
            boost = 2 * len(LINK_WORDS) - hit - len(segments) - (30 if article else 0)
            scored[url] = max(scored.get(url, -99), boost)
    ordered = sorted(scored, key=lambda u: -scored[u])
    picked, seen_words = [], set()
    for url in ordered:  # one page per kind first, then the rest
        key = next((w for w in LINK_WORDS if w in url.casefold()), url)
        if key not in seen_words:
            picked.append(url)
            seen_words.add(key)
    picked += [u for u in ordered if u not in picked]
    return picked[:limit]


def collect_site(fetcher: Fetcher, website: str, extra_urls: list[str] | None = None,
                 max_pages: int = MAX_PAGES, wanted: list[str] | None = None) -> list[Page]:
    """Home page, the best pages linked from it or listed in the site's sitemap (the
    pages of the missing fields first, ``wanted``), and any extra URLs."""
    pages: list[Page] = []
    home, html = fetcher.get(website)
    pages.append(home)
    candidates = page_links(html, home.url) if html else {}
    if home.status == "ok":
        for url in fetcher.sitemap_urls(home.url):
            candidates.setdefault(url.split("#")[0].rstrip("/"), "")
    links = rank_links(candidates, home.url, wanted=wanted)
    for url in list(extra_urls or []) + links:
        if len([p for p in pages if p.status == "ok"]) >= max_pages:
            break
        if any(p.url.rstrip("/") == url.rstrip("/") for p in pages):
            continue
        page, _ = fetcher.get(url)
        pages.append(page)
    return pages


def prompt_pages(pages: list[Page]) -> str:
    blocks = []
    for page in pages:
        if page.status == "ok" and page.text:
            copy = f' copy="{page.via}"' if page.via.startswith("archived") else ""
            blocks.append(f'<page url="{page.url}" title="{page.title}"{copy}>\n'
                          f"{page.text[:PAGE_CHARS]}\n</page>")
    return "\n\n".join(blocks)


# --- quote check ------------------------------------------------------------
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                         "–": "-", "—": "-", " ": " ", "…": "..."})


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(_QUOTES).casefold()
    text = re.sub(r"[^\w\s$%.,'-]", " ", text)
    return " ".join(text.split())


def quote_on_page(quote: str, page_text: str, threshold: int = 92) -> bool:
    """True when the quote is on the page, allowing small formatting differences."""
    q, t = normalize(quote), normalize(page_text)
    if len(q) < 8:
        return False
    if q in t:
        return True
    if _fuzz is not None:
        return _fuzz.partial_ratio(q, t) >= threshold
    from difflib import SequenceMatcher  # pragma: no cover
    match = SequenceMatcher(None, t, q).find_longest_match(0, len(t), 0, len(q))
    return match.size >= 0.9 * len(q)


def context_around(quote: str, page_text: str, chars: int = 300) -> str:
    """The quote with the text around it, for the Opus check."""
    t = page_text or ""
    q = (quote or "").strip()
    i = t.casefold().find(q[:40].casefold()) if q else -1
    if i < 0:
        return q
    return t[max(0, i - chars): i + len(q) + chars]


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text or "")}
