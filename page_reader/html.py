"""A web page as the agents read it - one reader for Explore and Map and for Monitor
(16 Dec 2026).

Moved unchanged from ghus-backend (``actor_scoring._visible_html_text``,
``light_pull_reader._footer_text``, ``page_facts.page_text``), which now call this, so
Monitor's quote checks see exactly the text they saw before. Explore and Map read pages
with a simpler parser of its own (every text node, navigation and scripts' neighbours
included, no title or description, no structured data); it now reads the same text.

    reading_text(html, max_chars)   title and description, the main text, then the
                                    page's schema.org Event/Person data, its registration,
                                    agenda and LinkedIn links, and its footer
    visible_text(html)              the title, description and main text only
    footer_text(html)               the footer (addresses, legal names), at most 1,200
"""
from __future__ import annotations

import json
import re

FOOTER_CHARS = 1200
READING_MAX_CHARS = 16000
_STRUCTURED_TYPES = ("event", "person", "educationevent", "businessevent")
_KEY_LINK = re.compile(r"regist|ticket|rsvp|agenda|program|linkedin\.com/in/", re.I)


def _soup(html: str):
    from bs4 import BeautifulSoup

    return BeautifulSoup(html or "", "html.parser")


def _normalize(content: str) -> str:
    lines = [" ".join(line.split()) for line in content.splitlines()]
    return "\n".join(line for line in lines if line)


def visible_text(html: str) -> str:
    """The page's title, description and main text: no scripts, navigation, header or
    footer."""
    soup = _soup(html)
    metadata: list[str] = []
    if soup.title:
        title = " ".join(soup.title.get_text(" ", strip=True).split())
        if title:
            metadata.append(title)
    for attributes in ({"name": "description"}, {"property": "og:description"}):
        tag = soup.find("meta", attrs=attributes)
        description = " ".join(str(tag.get("content") or "").split()) if tag else ""
        if description and description not in metadata:
            metadata.append(description)
    for element in soup.find_all(["script", "style", "noscript", "nav", "header", "footer", "template"]):
        element.decompose()
    for element in soup.find_all(attrs={"role": ["navigation", "banner", "contentinfo"]}):
        element.decompose()
    root = soup.find("main") or soup.find(attrs={"role": "main"}) or soup.body or soup
    return _normalize("\n".join([*metadata, *root.stripped_strings]))


def footer_text(html: str) -> str:
    """The footer's text, once per line, at most FOOTER_CHARS."""
    soup = _soup(html)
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


def structured_data(soup) -> list[str]:
    """schema.org Event or Person blocks (JSON-LD), compact: dates, place, organiser, status."""
    blocks: list[str] = []
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")
        except (TypeError, ValueError):
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) \
            if isinstance(data, dict) else []
        for item in items:
            kind = item.get("@type") if isinstance(item, dict) else None
            kinds = kind if isinstance(kind, list) else [kind]
            if any(str(k or "").lower() in _STRUCTURED_TYPES for k in kinds):
                blocks.append(json.dumps(item, ensure_ascii=False)[:2000])
    return blocks[:3]


def key_links(soup) -> list[str]:
    links, seen = [], set()
    for a in soup.find_all("a", href=True):
        text = " ".join(a.get_text(" ", strip=True).split())[:80]
        href = str(a["href"]).strip()
        if href not in seen and (_KEY_LINK.search(text) or _KEY_LINK.search(href)):
            seen.add(href)
            links.append(f"{text or 'link'}: {href}")
    return links[:12]


def reading_text(html: str, max_chars: int = READING_MAX_CHARS) -> str:
    """What the agent reads of a page: its readable text, not the raw HTML - title and
    description, main text, then its schema.org Event/Person data, its registration,
    agenda and LinkedIn links and its footer (at most a third of ``max_chars``)."""
    soup = _soup(html)
    structured = structured_data(soup)
    links = key_links(soup)
    footer = footer_text(html or "")
    tail = "".join([
        f"\nStructured data: {' | '.join(structured)}" if structured else "",
        f"\nLinks: {' | '.join(links)}" if links else "",
        f"\nFooter: {footer}" if footer else "",
    ])[:max_chars // 3]
    body = visible_text(html or "")[:max_chars - len(tail)]
    return body + tail
