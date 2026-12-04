"""Fetch an organization's own pages and check quotes against them (no model calls)."""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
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

# Words in a link or its text that point to pages worth reading, most useful first.
LINK_WORDS = (
    "about", "who-we-are", "mission", "overview", "history", "research", "program",
    "initiative", "project", "partner", "fund", "grant", "invest", "portfolio",
    "news", "press", "product", "solution", "technology", "facilit", "member",
    "leadership", "contact", "location",
)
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
    status: str = "ok"  # ok | blocked | error | robots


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
        if resp.status_code >= 400 or "html" not in kind:
            return Page(url, "", "", "error"), ""
        html = resp.text
        title, text = html_to_text(html)
        if _is_challenge(title, text) or "_incapsula_resource" in html[:3000].casefold()                 or len(text) < 80:
            return Page(resp.url or url, title, "", "blocked"), ""
        return Page(resp.url or url, title, text), html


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


def pick_links(html: str, base_url: str, limit: int = MAX_PAGES - 1) -> list[str]:
    """Same-site links whose address or text suggests about/research/funding pages."""
    soup = BeautifulSoup(html, "html.parser")
    scored: dict[str, int] = {}
    for a in soup.find_all("a", href=True):
        url = urljoin(base_url, a["href"]).split("#")[0].rstrip("/")
        low = url.casefold()
        if not low.startswith("http") or not same_site(url, base_url):
            continue
        if any(w in low for w in SKIP_WORDS) or low.endswith(SKIP_EXT):
            continue
        if url.rstrip("/") == base_url.rstrip("/"):
            continue
        probe = low + " " + " ".join(a.get_text(" ").split()).casefold()
        for rank, word in enumerate(LINK_WORDS):
            if word in probe:
                score = len(LINK_WORDS) - rank - urlparse(url).path.count("/")
                scored[url] = max(scored.get(url, -99), score)
                break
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
                 max_pages: int = MAX_PAGES) -> list[Page]:
    """Home page, the best linked pages and any extra URLs, trimmed for the prompt."""
    pages: list[Page] = []
    home, html = fetcher.get(website)
    pages.append(home)
    links = pick_links(html, home.url) if html else []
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
            blocks.append(f'<page url="{page.url}" title="{page.title}">\n'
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
