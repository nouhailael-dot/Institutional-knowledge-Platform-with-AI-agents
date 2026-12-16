"""Bounded Claude search and page reads. No redirects or automatic retries.

Claude web search is $10/1000 searches plus model tokens (checked 2026-09-13).
Every request hard-caps `max_uses` at one. Ambiguous responses retain their
whole budget reservation and are never retried automatically.
"""
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import anthropic
from dotenv import load_dotenv

from page_reader import MAX_PDF_BYTES, is_pdf, might_be_pdf, pdf_text  # noqa: F401 - pdf_text re-exported
from page_reader.html import reading_text
from src.map_agent.costs import paid_message
from src.map_agent.run_store import BudgetStopped, MapStopped

MAX_BYTES = 1_000_000
MAX_PAGE_CHARS = 24_000
MAX_REDIRECTS = 3            # same-site redirects followed per page (16 Dec 2026)
ROBOTS_MAX_BYTES = 64_000
AGENT_PRODUCT = "UM6P-MapResearch"
load_dotenv()


def user_agent():
    """How the map identifies itself to websites: product, plus the contact
    address in GHUS_AGENT_CONTACT_EMAIL (shared with Discovery) when it is set."""
    contact = os.environ.get("GHUS_AGENT_CONTACT_EMAIL", "").strip()
    return f"{AGENT_PRODUCT}/1.0" + (f" ({contact})" if contact else "")


def operation_key(kind, value):
    return kind + ":" + hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def availability():
    if os.environ.get("MAP_RESEARCH_ENABLED") != "1":
        return False, "Live research is disabled until a controlled test is approved."
    if os.environ.get("MAP_SEARCH_PROVIDER", "claude").lower() != "claude":
        return False, "This build is configured to use Claude web search only."
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False, "The Claude API key is not configured."
    return True, ""


def canonical_url(url):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username or parts.password or parts.port not in (None, 80, 443)):
        raise ValueError("Only public HTTP(S) pages on standard ports are supported")
    if any(ord(c) < 33 for c in url):
        raise ValueError("Invalid URL")
    host = parts.hostname.encode("idna").decode("ascii").lower()
    netloc = "[" + host + "]" if ":" in host else host
    if parts.port:
        netloc += ":" + str(parts.port)
    return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def plain_text(value):
    parser = PageText()
    parser.feed(value)
    return "\n".join(parser.parts)


def _pinned_connection(parts, timeout=12):
    """Pin a validated public IP to prevent DNS rebinding; TLS still checks hostname."""
    host, port = parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise ValueError("Non-public destination blocked")
    family, socktype, proto, _, address = addresses[0]
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    sock = socket.socket(family, socktype, proto)
    sock.settimeout(timeout)
    return conn, sock, address, host


def _same_site(a, b):
    """The same host, allowing for "www." (http to https and moved paths are same-site)."""
    def bare(url):
        host = urlsplit(url).hostname or ""
        return host[4:] if host.startswith("www.") else host
    return bare(a) == bare(b)


def fetch_page(url):
    """No environment proxies, cookies, authorization, JS, or downloads.

    A redirect within the same site (http to https, "www.", a moved page) is followed,
    at most MAX_REDIRECTS times, each new address checked like the first (public
    address, robots.txt); one to another site is reported as a gap, not followed
    (16 Dec 2026: before this, every redirect lost the page). The result keeps the
    address that was asked for, so the map's sources stay the ones it searched.
    """
    start = current = canonical_url(url)
    for _ in range(MAX_REDIRECTS + 1):
        result = _fetch_once(current)
        if "redirect" not in result:
            result["url"] = start
            if current != start:
                result["final_url"] = current
            return result
        target = canonical_url(urljoin(current, result["redirect"]))
        if not _same_site(start, target):
            raise ValueError("Page redirects to another site; not followed")
        if not robots_allows(target):
            raise ValueError("Site asks automated readers not to read this page (robots.txt)")
        current = target
    raise ValueError("Too many redirects; not followed")


def _fetch_once(url):
    """One request: the page's text, or {"redirect": location} for a redirect."""
    parts = urlsplit(url)
    conn, sock, address, host = _pinned_connection(parts)
    try:
        sock.connect(address)  # Uses the validated address; never resolves again.
        if parts.scheme == "https":
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        conn.sock = sock
        conn.request("GET", urlunsplit(("", "", parts.path or "/", parts.query, "")),
                     headers={"User-Agent": user_agent(),
                              "Accept": "text/html,text/plain,application/pdf",
                              "Accept-Encoding": "identity"})
        response = conn.getresponse()
        if response.status in (301, 302, 303, 307, 308):
            location = response.getheader("Location")
            if not isinstance(location, str) or not location.strip():
                raise ValueError("Page returned HTTP " + str(response.status) + " with no address; not followed")
            return {"redirect": location.strip()}
        if response.status != 200:
            raise ValueError("Page returned HTTP " + str(response.status) + "; not followed")
        mime = response.getheader("Content-Type", "").lower()
        maybe_pdf = might_be_pdf(mime)
        if not maybe_pdf and not any(t in mime for t in ("text/html", "text/plain", "application/xhtml+xml")):
            raise ValueError("Unsupported page type")
        if response.getheader("Content-Encoding", "identity") not in ("", "identity"):
            raise ValueError("Compressed page skipped")
        # Both byte and elapsed-time limits; never execute page content.
        limit = MAX_PDF_BYTES if maybe_pdf else MAX_BYTES
        data, deadline = bytearray(), time.monotonic() + (30 if maybe_pdf else 20)
        while len(data) <= limit:
            if time.monotonic() > deadline:
                raise TimeoutError("Page read deadline reached")
            chunk = response.read1(min(65536, limit + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if maybe_pdf:
            if not is_pdf(mime, bytes(data)):
                raise ValueError("Unsupported page type")
            text, more = pdf_text(bytes(data))       # Unreadable (a ValueError) when it cannot
            return {"url": url, "text": text, "kind": "page", "format": "pdf", "truncated": more}
        text = bytes(data[:MAX_BYTES]).decode("utf-8", errors="replace")
        # 16 Dec 2026: the platform's one HTML reader (page_reader.html), the text Monitor
        # reads: title and description, the main text without navigation, then the page's
        # structured data, key links and footer.
        text = reading_text(text, MAX_PAGE_CHARS) if "html" in mime else text
        return {"url": url, "text": text[:MAX_PAGE_CHARS], "kind": "page",
                "truncated": len(data) > MAX_BYTES or len(text) > MAX_PAGE_CHARS}
    finally:
        conn.close()
        sock.close()


_ROBOTS = {}


def robots_allows(url):
    """Whether the site's robots.txt lets this agent read `url`.

    Only an explicit Disallow refuses: a missing, unreadable, redirected or
    failing robots.txt counts as no rule (as for a 4xx under RFC 9309), so a
    flaky file never costs evidence. One read per site per server run, through
    the same pinned connection as page reads."""
    parts = urlsplit(canonical_url(url))
    site = (parts.scheme, parts.netloc)
    if site not in _ROBOTS:
        rules = None
        try:
            conn, sock, address, host = _pinned_connection(parts, timeout=5)
            try:
                sock.connect(address)
                if parts.scheme == "https":
                    sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
                conn.sock = sock
                conn.request("GET", "/robots.txt", headers={"User-Agent": user_agent(),
                                                           "Accept-Encoding": "identity"})
                response = conn.getresponse()
                if response.status == 200:
                    rules = RobotFileParser()
                    rules.parse(response.read(ROBOTS_MAX_BYTES).decode("utf-8", "replace").splitlines())
            finally:
                conn.close()
                sock.close()
        except Exception:
            rules = None
        _ROBOTS[site] = rules
    rules = _ROBOTS[site]
    return rules is None or rules.can_fetch(AGENT_PRODUCT, url)


def _field(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


class ClaudeSearch:
    tracked = True

    def __init__(self, run, client=None):
        self.run = run
        self.client = client or anthropic.Anthropic()

    def search(self, query, links_only=False):
        # links_only (29 Nov 2026): the website lookup needs the result links, not an
        # overview. On the cheaper model with no summary, one costs about half: the
        # overview was a quarter of a $0.044 search and the model's reading half.
        if links_only:
            key = operation_key("claude-links-search-v1", query.casefold())
            # Searched word for word (29 Nov 2026): Haiku dropped "official website" and
            # the -site: exclusions and searched the topic, so FIPR, Florida Poly and
            # Nutrien came back with reports and SEC filings instead of their sites.
            model, max_tokens, system = "claude-haiku-5-5", 100, (
                "Run exactly one web search whose query is the user's query text, word for "
                "word: do not rewrite, shorten or add to it, and keep every -site: part. "
                "Then stop: do not summarize or comment on the results, and do not search again.")
        else:
            key = operation_key("claude-search-v1", query.casefold())
            model, max_tokens, system = "claude-sonnet-5-5", 1200, (
                "Run exactly one web search using the user's query. Return a concise, "
                "source-cited overview of the strongest relevant results. Do not broaden "
                "the query and do not attempt another search if the first is insufficient.")
        response = paid_message(self.client, self.run, "Website search" if links_only else "Web search",
            operation_key=key, model=model, max_tokens=max_tokens, system=system,
            tools=[{"type": "web_search_20250305", "name": "web_search", "max_uses": 1,
                    "allowed_callers": ["direct"]}],
            messages=[{"role": "user", "content": "SEARCH QUERY:\n" + query}])
        by_url = {}

        def add(item, text=""):
            try:
                url = canonical_url(_field(item, "url", ""))
            except (ValueError, TypeError):
                return
            row = by_url.setdefault(url, {"url": url, "title": str(_field(item, "title", ""))[:300],
                                          "text": "", "kind": "search_snippet"})
            snippet = plain_text(str(text or ""))[:5000]
            if snippet and snippet not in row["text"]:
                row["text"] = (row["text"] + "\n" + snippet).strip()[:5000]

        for block in response.content:
            if _field(block, "type") == "web_search_tool_result":
                content = _field(block, "content", [])
                if isinstance(content, list):
                    for item in content[:10]:
                        add(item, _field(item, "cited_text", ""))
            if _field(block, "type") == "text":
                for citation in _field(block, "citations", []) or []:
                    if _field(citation, "type") == "web_search_result_location":
                        add(citation, _field(citation, "cited_text", ""))
        return list(by_url.values())[:10]


class ResearchSources:
    """Per-map persistent cache; no cross-user or stale cross-map evidence reuse."""
    def __init__(self, run, provider=None, fetcher=None, robots=None):
        self.run = run
        self.provider = provider or ClaudeSearch(run)
        self.fetcher = fetcher or fetch_page
        # The real page reader asks robots.txt first; an injected test fetcher
        # does not touch the network unless a robots check is given too.
        self.robots = robots if robots is not None else (None if fetcher else robots_allows)

    def search(self, query):
        self.run.check()
        query = re.sub(r"\s+", " ", query).strip()[:400]
        if getattr(self.provider, "tracked", False) is True:
            return self.provider.search(query)
        key = operation_key("search-v1", query.casefold())
        saved = self.run.store.operation(self.run.id, key)
        if saved is not None:
            return saved["results"]
        # Test/local adapters still use a fixed simulated search price so the
        # budget/caching behavior can be exercised without any network calls.
        call = self.run.store.reserve(self.run.id, "Web search", "test-search",
                5_000, {"per_request_usd": .005, "date": "simulated"},
                operation_key=key, attempt=self.run.attempt)
        try:
            self.run.check()
        except Exception:
            self.run.store.settle(call, 0, {}, None, "Cancelled before dispatch")
            raise
        try:
            results = self.provider.search(query)
        except Exception as exc:
            self.run.store.settle(call, None, None, None, type(exc).__name__)
            raise
        self.run.store.settle(call, 5_000, {"search_requests": 1}, {"results": results})
        return results

    def website_search(self, query):
        """One search for an organization's own website: links only, cheaper model.
        If that model refuses the request, the regular search runs instead."""
        self.run.check()
        query = re.sub(r"\s+", " ", query).strip()[:400]
        if getattr(self.provider, "tracked", False) is not True:
            return self.search(query)
        try:
            return self.provider.search(query, links_only=True)
        except (MapStopped, BudgetStopped):
            raise
        except Exception:
            return self.provider.search(query)

    def page(self, url):
        self.run.check()
        try:
            url = canonical_url(url)
        except ValueError:
            return {"url": url, "text": "", "error": "Unsupported URL"}
        key = operation_key("page-v1", url)
        saved = self.run.store.cached(self.run.id, key)
        if saved is not None:
            return saved
        try:
            if self.robots and not self.robots(url):
                result = {"url": url, "text": "",
                          "error": "Site asks automated readers not to read this page (robots.txt)"}
            else:
                result = self.fetcher(url)
        except Exception as exc:
            result = {"url": url, "text": "", "error": type(exc).__name__ + ": page unavailable"}
        # Failed reads are cached too: no repeat attempts during this map.
        self.run.store.cache(self.run.id, key, result)
        return result


def excerpt(page, query, limit=3500):
    """Retain an introduction and relevant paragraphs, within a fixed input size."""
    text = page.get("text", "")
    words = set(re.findall(r"[a-z]{4,}", query.lower()))
    chunks = [text[i:i+700] for i in range(0, len(text), 700)]
    if not chunks:
        return {**page, "text": ""}
    ranked = sorted(range(1, len(chunks)), key=lambda i: -sum(w in chunks[i].lower() for w in words))
    indices = sorted([0] + ranked[:max(0, limit // 700 - 1)])
    return {**page, "text": "\n[…]\n".join(chunks[i] for i in indices)[:limit]}
