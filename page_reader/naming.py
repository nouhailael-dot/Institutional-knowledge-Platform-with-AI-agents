"""Does this text name this organization? One rule for Explore and Map and for Monitor
(16 Dec 2026).

The two pages disagreed. Monitor's identity quote needed the full recorded name, or an
acronym written in brackets inside it, so a page saying "ABWC", "CAP" or "Maricopa
Agricultural Center" (recorded as "UA Maricopa Agricultural Center") failed: 3 of 7 false
stops in the 15 Dec comparison. The map accepted most of the name's words, which Monitor
rightly refuses ("The Water Council" would match on "water" alone).

The text names it when it writes, as words (not inside other words):

1. its full name, a leading "The" aside;
2. a part of its name of two or more words, the name split at " - ", "|", ":" or ","
   ("Kyl Center for Water Policy" of "Arizona State University - Kyl Center for Water
   Policy"); bracketed parts aside;
3. its name without a short capitalised prefix naming its parent ("UA", "UC", "ASU"),
   when two or more words remain;
4. one of its other names (two or more words), or an acronym it is known by (in brackets
   in its name, or an other name in capitals), written in capitals in the text;
5. a link to its website (in the page's HTML), when one is given.

Shared words alone never count.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from urllib.parse import urlsplit

_PARTS = re.compile(r"\s[-–—|]\s|:|,")
_PREFIX = re.compile(r"^(?:the\s+)?[A-Z]{2,5}\s+(?=\S)")
# 16 Dec 2026 (Ismail): an acronym has at least 3 letters, so "EP" or "PG" in ordinary
# text never names an organization; "CAP" and "ABWC" still do.
_ACRONYM = re.compile(r"^[A-Z][A-Z0-9&]{2,9}$")
_GENERIC_ACRONYMS = frozenset({"AI", "ML", "US", "USA", "IT", "AG", "LLC", "INC", "UC", "UA", "THE"})


def _norm(value: str) -> str:
    plain = unicodedata.normalize("NFKD", str(value or "")).casefold().replace("&", " and ")
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def _phrase_in(phrase: str, body: str) -> bool:
    phrase = re.sub(r"^the ", "", _norm(phrase))
    return bool(phrase) and f" {phrase} " in body


def _two_words(phrase: str) -> bool:
    return len(_norm(phrase).split()) >= 2


def acronyms_of(name: str, other_names: Iterable[str] = ()) -> set[str]:
    out = set(re.findall(r"\(([A-Z][A-Za-z0-9&\-]{2,10})\)", name or ""))
    out |= {n.strip() for n in other_names or () if _ACRONYM.match(str(n or "").strip())}
    return {a for a in out if a.upper() not in _GENERIC_ACRONYMS}


def names_organization(text: str, name: str, *, other_names: Iterable[str] = (),
                       website: str = "", html: str = "") -> bool:
    """True when ``text`` names this organization by the rules above."""
    body = f" {_norm(text)} "
    other_names = [str(n or "").strip() for n in other_names or () if str(n or "").strip()]
    plain = re.sub(r"\(.*?\)", " ", name or "").strip()
    if _phrase_in(plain, body):                                          # 1
        return True
    if any(_two_words(part) and _phrase_in(part, body) for part in _PARTS.split(plain)):   # 2
        return True
    rest = _PREFIX.sub("", plain)
    if rest != plain and _two_words(rest) and _phrase_in(rest, body):    # 3
        return True
    if any(_two_words(n) and _phrase_in(n, body) for n in other_names):  # 4
        return True
    if any(re.search(rf"(?<![A-Za-z0-9]){re.escape(a)}(?![A-Za-z0-9])", text or "")
           for a in acronyms_of(name, other_names)):
        return True
    host = (urlsplit(website if "//" in (website or "") else f"//{website}").hostname or "").casefold()
    host = host[4:] if host.startswith("www.") else host
    return bool(host and html and host in (html or "").casefold())     # 5
