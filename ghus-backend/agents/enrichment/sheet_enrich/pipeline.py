"""The stages run for every organization, and the rules that decide what is written."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import claude_calls as cc
from .catalog import (
    FOLLOW_UP,
    NEVER_FILLED,
    NO_PAGES_EXTRA,
    NUMERIC,
    OPUS_CHECKED,
    Catalog,
    derive_region,
)
from .pages import (
    MAX_PAGES,
    Fetcher,
    Page,
    collect_site,
    context_around,
    host,
    normalize,
    numbers_in,
    page_from_text,
    pick_links,
    prompt_pages,
    quote_on_page,
)

STAGES = ("identity", "pages", "rescue", "screen", "classify", "read", "follow_up", "verify",
          "check")
# Not run for an entry the screening found is not a real, current organization.
GATED = ("classify", "read", "follow_up", "verify", "check")
RESCUE_MAX_URLS = 5          # pages per organization read by Claude's web fetch
FAILED = ("blocked", "error")  # worth another reader; missing (404) and robots are not


@dataclass
class Finding:
    value: str
    evidence: list[dict]  # {url, quote, verified, how}
    source: str           # identity | classify | read | follow_up
    check: dict | None = None  # {verdict, corrected_value, reason}
    note: str = ""


@dataclass
class OrgState:
    key: str
    name: str
    rows: list[int]
    values: dict[str, Any]
    website: str = ""
    website_found: bool = False
    category: str = ""   # category label in use (sheet or classify)
    done: list[str] = field(default_factory=list)
    pages: list[dict] = field(default_factory=list)  # {url, title, status}
    findings: dict[str, dict] = field(default_factory=dict)
    rejected: list[dict] = field(default_factory=list)  # {key, value, why, url, quote}
    costs: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    citations: list[list[str]] = field(default_factory=list)  # [url, cited text]
    other_pages: list[str] = field(default_factory=list)  # from the identity search
    answers: dict[str, str] = field(default_factory=dict)  # each stage's raw answer
    usage: dict[str, dict] = field(default_factory=dict)  # tokens per stage (cache check)
    screen: dict = field(default_factory=dict)  # kind, status, official_name, note, source

    @property
    def excluded(self) -> str:
        """Why this entry is not enriched ("" when it is): the screening's verdict."""
        kind, status = self.screen.get("kind"), self.screen.get("status")
        if kind and kind != "organization":
            return f"not enriched: {kind.replace('_', ' ')}"
        if status in ("closed", "merged"):
            return f"not enriched: {status}"
        return ""

    @property
    def spent(self) -> float:
        return round(sum(self.costs.values()), 6)

    def add_cost(self, stage: str, usd: float) -> None:
        self.costs[stage] = round(self.costs.get(stage, 0.0) + usd, 6)


def org_key(name: str, website: str | None) -> str:
    base = normalize(name) + "|" + host(website)
    slug = re.sub(r"[^a-z0-9]+", "-", normalize(name))[:40].strip("-")
    return f"{slug}-{hashlib.sha1(base.encode()).hexdigest()[:8]}"


def blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


class Store:
    """One JSON file per organization (resumable), plus page texts kept apart."""

    def __init__(self, run_dir: Path):
        self.dir = Path(run_dir)
        (self.dir / "orgs").mkdir(parents=True, exist_ok=True)
        (self.dir / "pages").mkdir(parents=True, exist_ok=True)

    def load(self, key: str) -> OrgState | None:
        path = self.dir / "orgs" / f"{key}.json"
        if not path.exists():
            return None
        return OrgState(**json.loads(path.read_text(encoding="utf-8")))

    def save(self, state: OrgState) -> None:
        path = self.dir / "orgs" / f"{state.key}.json"
        path.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=1),
                        encoding="utf-8")

    def save_pages(self, key: str, pages: list[Page]) -> None:
        data = [{"url": p.url, "title": p.title, "text": p.text, "status": p.status,
                 "via": p.via} for p in pages]
        (self.dir / "pages" / f"{key}.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def load_pages(self, key: str) -> list[Page]:
        path = self.dir / "pages" / f"{key}.json"
        if not path.exists():
            return []
        return [Page(**p) for p in json.loads(path.read_text(encoding="utf-8"))]


@dataclass
class Settings:
    live: bool = False
    follow_up: bool = True
    budget_usd: float = 25.0
    per_org_cap_usd: float = 1.0
    reader_model: str = cc.READER_MODEL
    checker_model: str = cc.CHECKER_MODEL
    screen: bool = True            # check that each entry is a real, current organization
    stop_after: str | None = None  # "screen": the existence check only


class BudgetStop(Exception):
    pass


class Pipeline:
    def __init__(self, catalog: Catalog, store: Store, fetcher: Fetcher,
                 live_caller: Any = None, batch_caller: Any = None,
                 settings: Settings | None = None, log: Callable[[str], None] = print):
        self.catalog, self.store, self.fetcher = catalog, store, fetcher
        self.live = live_caller
        self.bulk = batch_caller or live_caller  # stages without search tools
        self.settings = settings or Settings()
        self.log = log
        self.spent_before = 0.0

    # --- helpers -------------------------------------------------------------
    def total_spent(self, states: list[OrgState]) -> float:
        return sum(s.spent for s in states)

    def _eligible(self, states: list[OrgState], stage: str) -> list[OrgState]:
        out = []
        for s in states:
            if stage in s.done:
                continue
            if stage in GATED and s.excluded:
                s.done.append(stage)
                self.store.save(s)
                continue
            if s.spent >= self.settings.per_org_cap_usd:
                if f"cap:{stage}" not in s.notes:
                    s.notes.append(f"cap:{stage}")
                s.done.append(stage)
                self.store.save(s)
                continue
            out.append(s)
        return out

    def _send(self, caller: Any, states: list[OrgState], stage: str,
              build: Callable[[OrgState], dict | None], handle: Callable[[OrgState, Any], None],
              chunk: int = 20) -> None:
        todo = self._eligible(states, stage)
        for i in range(0, len(todo), chunk):
            if self.total_spent(states) >= self.settings.budget_usd:
                raise BudgetStop(f"budget ${self.settings.budget_usd:.2f} reached in {stage}")
            part = todo[i:i + chunk]
            requests = {}
            for s in part:
                params = build(s)
                if params is None:
                    s.done.append(stage)
                    self.store.save(s)
                else:
                    requests[s.key] = params
            results = caller.run(requests) if requests else {}
            for s in part:
                if s.key not in results:
                    continue
                result = results[s.key]
                s.add_cost(stage, result.cost_usd)
                used = s.usage.setdefault(stage, {})
                for k, v in result.usage.items():
                    used[k] = used.get(k, 0) + v
                for url, cited in result.citations:
                    s.citations.append([url, cited])
                s.answers[stage] = result.text[-6000:]
                if result.error:
                    s.notes.append(f"{stage} error: {result.error}")
                else:
                    handle(s, result)
                s.done.append(stage)
                self.store.save(s)
            self.log(f"  {stage}: {min(i + chunk, len(todo))}/{len(todo)} "
                     f"(spent ${self.total_spent(states):.2f})")

    def _add_finding(self, s: OrgState, key: str, value: str, evidence: list[dict],
                     source: str, note: str = "") -> None:
        value = " ".join(str(value or "").split())
        if not value or value.casefold() in ("not_found", "not found", "n/a", "unknown"):
            return
        ev = [{"url": str(e.get("url", "")), "quote": str(e.get("quote", "")),
               "verified": False, "how": ""} for e in evidence or [] if e.get("quote")]
        if key in s.findings and s.findings[key]["source"] == "read":
            return  # the organization's own pages win over a later search
        s.findings[key] = asdict(Finding(value, ev, source, None, note))

    # --- stages ---------------------------------------------------------------
    def identity(self, states: list[OrgState]) -> None:
        def build(s):
            if not blank(s.website):
                return None
            return cc.identity_request(s.name, s.values, self.settings.reader_model)

        def handle(s, result):
            data = result.json() or {}
            url = str(data.get("website", "")).strip()
            if data.get("status") and data.get("status") != "active":
                s.notes.append(f"identity: {data.get('status')} - {data.get('note', '')}")
            kind = data.get("kind") if data.get("kind") in cc.SCREEN_KINDS else ""
            status = str(data.get("status") or "")
            if status == "not_found" or str(data.get("website", "")) == "not_found":
                kind = kind if kind and kind != "organization" else "not_found"
            if (kind or status) and self.settings.screen:
                s.screen = {"kind": kind or "organization",
                            "status": status if status in cc.SCREEN_STATUS else "unknown",
                            "official_name": str(data.get("official_name") or ""),
                            "note": str(data.get("note") or ""), "source": "web search",
                            "evidence": []}
            if not url.startswith("http"):
                return
            other = [u for u in data.get("other_pages", [])
                     if isinstance(u, str) and u.startswith("http")][:3]
            page, _ = self.fetcher.get(url)
            if page.status in FAILED:
                copy, _ = self.fetcher.archive_copy(url)
                page = copy if copy.status == "ok" else page
            if page.status != "ok":
                # A site that refuses us is read by the later stages (archive, web fetch)
                # and confirmed once its pages are in (confirm_website).
                s.website, s.other_pages = url, other
                s.notes.append(f"identity: {url} refused our reader; to be confirmed")
                return
            if not names_org(s.name, known_names(s, data.get("official_name")), page):
                s.rejected.append({"key": "website", "value": url,
                                   "why": "the page does not name the organization",
                                   "url": url, "quote": page.title})
                return
            s.website, s.website_found = page.url, True
            how = "page names the organization" + (f" ({page.via})" if page.via else "")
            s.findings["website"] = asdict(Finding(
                page.url, [{"url": page.url, "quote": page.title or page.text[:200],
                            "verified": True, "how": how}], "identity"))
            s.other_pages = other

        self._send(self.live, states, "identity", build, handle, chunk=8)

    def pages(self, states: list[OrgState]) -> None:
        for n, s in enumerate(self._eligible(states, "pages"), 1):
            if not s.website and "identity" not in s.done:
                continue  # its website is looked for first (live run)
            extra = list(s.other_pages)
            if s.website:
                pages = collect_site(self.fetcher, s.website, extra_urls=None)
                pages += [self.fetcher.get(u)[0] for u in extra
                          if not any(p.url == u for p in pages)]
            else:
                pages = [self.fetcher.get(u)[0] for u in extra]
            pages = self.archive_fill(s, pages)
            self.store.save_pages(s.key, pages)
            s.pages = [{"url": p.url, "title": p.title, "status": p.status, "via": p.via}
                       for p in pages]
            if not any(p.status == "ok" for p in pages):
                s.notes.append("pages: none could be read")
            s.done.append("pages")
            self.store.save(s)
            if n % 10 == 0:
                self.log(f"  pages: {n} organizations fetched")

    def archive_fill(self, s: OrgState, pages: list[Page]) -> list[Page]:
        """Pages that refused us are read from a recent archive copy (free).

        When the home page refused us, its archive copy also gives the links to follow.
        """
        if not pages or sum(p.status == "ok" for p in pages) >= MAX_PAGES:
            return pages
        if s.website and pages[0].status in FAILED:
            copy, html = self.fetcher.archive_copy(s.website)
            if copy.status == "ok":
                pages[0] = copy
                for url in pick_links(html, s.website):
                    if not any(p.url.rstrip("/") == url for p in pages):
                        pages.append(Page(url, "", "", "blocked"))  # not tried directly:
                        # a site that refused its home page refuses the rest too
        out = []
        for p in pages:
            if p.status in FAILED and sum(q.status == "ok" for q in out) < MAX_PAGES:
                copy, _ = self.fetcher.archive_copy(p.url)
                if copy.status == "ok" or copy.status == "old_copy":
                    p = copy if copy.status == "ok" else Page(p.url, "", "", p.status,
                                                               copy.via + " (too old)")
            out.append(p)
        return out

    def rescue_urls(self, s: OrgState) -> list[str]:
        """Pages still unread after the archive: tried with Claude's web fetch."""
        pages = self.store.load_pages(s.key)
        urls = [p.url for p in pages if p.status in FAILED]
        if s.website and not any(p.status == "ok" for p in pages):
            base = s.website.rstrip("/")
            urls = [s.website] + urls + [base + "/about", base + "/about-us"]
        return list(dict.fromkeys(urls))[:RESCUE_MAX_URLS]

    def rescue(self, states: list[OrgState]) -> None:
        def build(s):
            if "pages" not in s.done:
                return None
            urls = self.rescue_urls(s)
            return cc.fetch_request(urls, self.settings.reader_model) if urls else None

        def handle(s, result):
            pages = self.store.load_pages(s.key)
            got = {d["url"].rstrip("/"): d for d in result.fetched}
            read = 0
            for i, p in enumerate(pages):
                d = got.pop(p.url.rstrip("/"), None)
                if d and p.status != "ok":
                    new = page_from_text(p.url, d["title"] or p.title, d["text"],
                                         "Claude web fetch")
                    if new.status == "ok":
                        pages[i], read = new, read + 1
            for url, d in got.items():  # a guessed page (/about) that exists
                if host(url) == host(s.website):
                    new = page_from_text(url, d["title"], d["text"], "Claude web fetch")
                    if new.status == "ok":
                        pages.append(new)
                        read += 1
            self.store.save_pages(s.key, pages)
            s.pages = [{"url": p.url, "title": p.title, "status": p.status, "via": p.via}
                       for p in pages]
            s.notes.append(f"rescue: {read} page(s) read by Claude web fetch")

        self._send(self.live, states, "rescue", build, handle, chunk=8)

    def confirm_website(self, s: OrgState) -> None:
        """A website found by search but refused at first: confirmed from its pages."""
        if not s.website or "website" in s.findings or not blank(s.values.get("website")):
            return
        pages = self.store.load_pages(s.key)
        home = next((p for p in pages if p.status == "ok" and host(p.url) == host(s.website)
                     and names_org(s.name, known_names(s), p)), None)
        if home is None:
            # No reader could open it: a search result from the site that names the
            # organization (Anthropic's copy of that page) confirms it too.
            cited = next((Page(u, "", t, "ok", "search result") for u, t in s.citations
                          if host(u) == host(s.website)
                          and names_org(s.name, known_names(s), Page(u, "", t))), None)
            home = cited
        if home is None:
            s.rejected.append({"key": "website", "value": s.website,
                               "why": "no page of it could be read that names the "
                                      "organization", "url": s.website, "quote": ""})
            # Its pages are not read: they may be about someone else.
            self.store.save_pages(s.key, [p for p in pages if host(p.url) != host(s.website)])
            s.website = ""
            self.store.save(s)
            return
        s.website_found = True
        how = "page names the organization" + (f" ({home.via})" if home.via else "")
        s.findings["website"] = asdict(Finding(
            s.website, [{"url": home.url, "quote": home.title or home.text[:200],
                         "verified": True, "how": how}], "identity"))
        self.store.save(s)

    def screen(self, states: list[OrgState]) -> None:
        """Is the entry a real, current organization? Read from its own pages; when none
        could be read, the identity search's answer (if any) stands."""
        def build(s):
            if not self.settings.screen:
                return None
            pages = [p for p in self.store.load_pages(s.key) if p.status == "ok"][:3]
            text = prompt_pages(pages)
            if not text:
                return None
            return cc.screen_request(s.name, s.values, text[:24000],
                                     self.settings.reader_model)

        def handle(s, result):
            data = result.json() or {}
            if data.get("kind") not in cc.SCREEN_KINDS:
                return
            if data["kind"] == "not_found" and s.screen.get("kind") == "organization"                     and s.screen.get("source") == "web search":
                # A few of its (or its parent's) pages cannot overrule a web search that
                # found it.
                s.notes.append("screen: its pages do not show it; the web search did")
                return
            s.screen = {"kind": data["kind"],
                        "status": data.get("status") if data.get("status") in cc.SCREEN_STATUS
                        else "unknown",
                        "official_name": str(data.get("official_name") or ""),
                        "note": str(data.get("note") or ""), "source": "own pages",
                        "evidence": [e for e in data.get("evidence", [])
                                     if isinstance(e, dict)][:2]}
            if s.excluded:
                s.notes.append(f"screen: {s.excluded} - {s.screen['note']}")

        self._send(self.bulk, states, "screen", build, handle)

    def classify(self, states: list[OrgState]) -> None:
        for s in states:
            if "classify" not in s.done:
                self.confirm_website(s)

        def build(s):
            if not blank(s.category):
                return None
            text = prompt_pages(self.store.load_pages(s.key))
            if not text:
                return None
            return cc.classify_request(self.catalog, s.name, s.values, text,
                                       self.settings.reader_model)

        def handle(s, result):
            data = result.json() or {}
            cat = self.catalog.category_by_label(data.get("category"))
            if cat is None:
                return
            self._add_finding(s, "category", cat.label, data.get("evidence", []), "classify")
            ctype = str(data.get("category_type", "")).strip()
            if ctype:
                match = next((t for t in cat.type_labels if t.casefold() == ctype.casefold()),
                             None)
                if match:
                    self._add_finding(s, "category_type", match, data.get("evidence", []),
                                      "classify")
                else:
                    s.rejected.append({"key": "category_type", "value": ctype,
                                       "why": f"not a type of {cat.label}", "url": "",
                                       "quote": ""})
            if str(data.get("classification_note", "")).strip():
                self._add_finding(s, "classification_note", data["classification_note"],
                                  data.get("evidence", []), "classify")
            s.category = cat.label

        self._send(self.bulk, states, "classify", build, handle)

    def read_keys(self, s: OrgState) -> list[str]:
        cat = self.catalog.category_by_label(s.category)
        keys = self.catalog.read_keys(cat.code if cat else None)
        if cat is not None and blank(s.values.get("category_type")) \
                and "category_type" not in s.findings:
            keys.append("category_type")
        return keys

    def read(self, states: list[OrgState]) -> None:
        def build(s):
            text = prompt_pages(self.store.load_pages(s.key))
            if not text:
                return None
            cat = self.catalog.category_by_label(s.category)
            return cc.reader_request(self.catalog, cat, s.name, s.values, text,
                                     self.read_keys(s), self.settings.reader_model)

        def handle(s, result):
            data = result.json() or {}
            if data.get("pages_are_about_this_organization") is False:
                s.notes.append("read: the pages are not about this organization; "
                               "nothing taken from them")
                return
            cat = self.catalog.category_by_label(s.category)
            for item in data.get("fields", []):
                key = item.get("key")
                if key == "category_type":
                    labels = cat.type_labels if cat else []
                    value = next((t for t in labels
                                  if t.casefold() == str(item.get("value", "")).casefold()),
                                 None)
                    if value is None:
                        s.rejected.append({"key": key, "value": item.get("value"),
                                           "why": "not a type of the category", "url": "",
                                           "quote": ""})
                        continue
                    item["value"] = value
                self._add_finding(s, key, item.get("value", ""), item.get("evidence", []),
                                  "read")

        self._send(self.bulk, states, "read", build, handle)

    def follow_up_keys(self, s: OrgState) -> list[str]:
        allowed = set(self.read_keys(s))
        wanted = list(FOLLOW_UP)
        if not any(p.get("status") == "ok" for p in s.pages):
            wanted += [k for k in NO_PAGES_EXTRA if k not in wanted]  # nothing was read
        return [k for k in wanted if k in allowed and k not in s.findings
                and blank(s.values.get(k))]

    def follow_up(self, states: list[OrgState]) -> None:
        def build(s):
            if not self.settings.follow_up:
                return None
            keys = self.follow_up_keys(s)
            if not keys:
                return None
            return cc.follow_up_request(self.catalog, s.name, s.website, s.values, keys,
                                        self.settings.reader_model)

        def handle(s, result):
            data = result.json() or {}
            allowed = set(self.follow_up_keys(s))
            for item in data.get("fields", []) if isinstance(data.get("fields"), list) else []:
                if item.get("key") in allowed:
                    self._add_finding(s, item["key"], item.get("value", ""),
                                      item.get("evidence", []), "follow_up")

        self._send(self.live, states, "follow_up", build, handle, chunk=8)

    def verify(self, states: list[OrgState]) -> None:
        """Every quote must be on the page it cites (or in a search citation)."""
        for s in self._eligible(states, "verify"):
            pages = {p.url.rstrip("/"): p for p in self.store.load_pages(s.key)}
            for f in s.findings.values():
                if f["source"] == "identity":
                    continue
                for ev in f["evidence"]:
                    url = ev["url"].rstrip("/")
                    page = pages.get(url)
                    if page is None and ev["url"].startswith("http"):
                        page, _ = self.fetcher.get(ev["url"])
                        if page.status in FAILED:
                            copy, _ = self.fetcher.archive_copy(ev["url"])
                            page = copy if copy.status == "ok" else page
                        pages[url] = page
                    if page is not None and page.status == "ok" \
                            and quote_on_page(ev["quote"], page.text):
                        where = f" ({page.via})" if page.via else ""
                        ev["verified"], ev["how"] = True, "quote found on the page" + where
                        ev["context"] = context_around(ev["quote"], page.text)
                    elif any(quote_on_page(ev["quote"], cited) for u, cited in s.citations
                             if u.rstrip("/") == url):
                        ev["verified"], ev["how"] = True, "quote found in the search result"
                        ev["context"] = ev["quote"]
                    else:
                        ev["how"] = ("page could not be opened" if page is not None
                                     and page.status != "ok" else "quote not found on the page")
            s.done.append("verify")
            self.store.save(s)

    def check_items(self, s: OrgState) -> list[dict]:
        items = []
        for key, f in s.findings.items():
            verified = [e for e in f["evidence"] if e.get("verified")]
            if key not in OPUS_CHECKED or not verified or f.get("check"):
                continue
            item = {"key": key, "value": f["value"],
                    "quotes": [{"url": e["url"], "quote": e["quote"],
                                "context": e.get("context", e["quote"])[:900]}
                               for e in verified[:2]]}
            if key == "website":  # pages that may be the organization's own page
                item["pages_read_on_this_site"] = [
                    {"url": p["url"], "title": p.get("title", "")} for p in s.pages
                    if p.get("status") == "ok" and host(p["url"]) == host(f["value"])][:10]
            items.append(item)
        return items

    def check(self, states: list[OrgState]) -> None:
        def build(s):
            items = self.check_items(s)
            if not items:
                return None
            return cc.check_request(self.catalog, s.name, items, self.settings.checker_model)

        def handle(s, result):
            data = result.json() or {}
            for v in data.get("verdicts", []):
                if v.get("key") in s.findings and v.get("verdict") in ("keep", "correct",
                                                                        "reject"):
                    s.findings[v["key"]]["check"] = {
                        "verdict": v["verdict"],
                        "corrected_value": v.get("corrected_value", ""),
                        "reason": v.get("reason", "")}

        self._send(self.bulk, states, "check", build, handle)

    def run(self, states: list[OrgState]) -> None:
        for stage in STAGES:
            self.log(f"stage {stage}")
            getattr(self, stage)(states)
            if stage == self.settings.stop_after:
                break


# --- identity check ---------------------------------------------------------
_COMMON = {
    "the", "of", "and", "for", "at", "in", "on", "a", "an", "inc", "llc", "ltd", "corp",
    "corporation", "company", "co", "group", "university", "college", "school", "institute",
    "center", "centre", "laboratory", "lab", "national", "department", "association",
    "foundation",
}


def names_org(name: str, other_names: Any, page: Page) -> bool:
    """The page's title or opening text carries the organization's name or acronym."""
    probe = normalize(page.title + " " + page.text[:3000])
    candidates = [name] + [n for n in str(other_names or "").split(";") if n.strip()]
    for cand in candidates:
        acronyms = re.findall(r"\(([A-Z][A-Za-z&\-]{1,10})\)", cand)
        if any(re.search(rf"\b{re.escape(a.casefold())}\b", probe) for a in acronyms):
            return True
        plain = normalize(re.sub(r"\(.*?\)", " ", cand))
        if plain and plain in probe:
            return True
        words = [w for w in plain.split() if w not in _COMMON and len(w) > 2]
        if words and sum(w in probe for w in words) >= max(1, round(0.75 * len(words))):
            return True
        # A long name is often shortened to its head: "Russell Ranch" for "Russell Ranch
        # Sustainable Agriculture Facility". (Opus still checks every website.)
        head = re.escape(" ".join(words[:2]))
        if len(words) >= 3 and re.search(r"\b" + head + r"\b", probe):
            return True
    return False


def known_names(s: OrgState, *extra: Any) -> str:
    """Other names from the sheet plus the official names found by search or screening."""
    names = [str(s.values.get("other_names") or ""), str(s.screen.get("official_name") or "")]
    names += [str(e) for e in extra if e]
    return "; ".join(n for n in names if n.strip())


# --- final decision ---------------------------------------------------------
def _listed_label(catalog: Catalog, s: OrgState, key: str, value: str) -> str | None:
    """The catalog's own spelling of a category or type label, or None if not listed."""
    if key == "category":
        cat = catalog.category_by_label(value)
        return cat.label if cat else None
    cat = catalog.category_by_label(s.category or s.values.get("category"))
    labels = cat.type_labels if cat else []
    return next((t for t in labels if t.casefold() == value.casefold()), None)


@dataclass
class Decision:
    key: str
    value: str
    status: str   # written | proposed | same | not_written
    why: str
    url: str = ""
    quote: str = ""
    check: str = ""


def _read_or_its_home(s: OrgState, url: str) -> bool:
    """A website correction is used only for a page that was read, or for the home page
    of a site one of whose pages was read (Opus moving an inner page such as
    russellranch.ucdavis.edu/information to the site's root)."""
    read = [p["url"] for p in s.pages if p.get("status") == "ok"]
    if url.rstrip("/") in {u.rstrip("/") for u in read}:
        return True
    parts = urlparse(url)
    is_home = parts.path in ("", "/") and not parts.query and not parts.fragment
    return is_home and bool(host(url)) and any(host(u) == host(url) for u in read)


def decide(s: OrgState, catalog: Catalog) -> list[Decision]:
    """What is written for one organization. Filled cells are never overwritten."""
    if s.excluded:  # a reviewer decides what happens to the entry first
        return []
    out: list[Decision] = []
    kept: dict[str, tuple[str, dict]] = {}
    for key, f in s.findings.items():
        if key in NEVER_FILLED:  # e.g. saved by an earlier run, before the rule changed
            continue
        verified = [e for e in f["evidence"] if e.get("verified")]
        first = (verified or f["evidence"] or [{"url": "", "quote": ""}])[0]
        check = f.get("check") or {}
        check_text = (f"{check.get('verdict')}: {check.get('reason')}" if check else "")
        value, why = f["value"], ""
        if not verified:
            why = ((f["evidence"][0]["how"] or "quote not checked") if f["evidence"]
                   else "no quote given")
        elif key in OPUS_CHECKED and key != "website" and not check:
            why = "not checked by Opus (budget, cap or error)"
        elif check.get("verdict") == "reject":
            why = "rejected by the Opus check"
        elif check.get("verdict") == "correct":
            value = " ".join(str(check.get("corrected_value", "")).split())
            if not value:
                why = "Opus asked for a correction but gave no value"
            elif key == "website":
                if not _read_or_its_home(s, value):
                    why = "Opus proposed a page that was not read"
            elif key in ("category", "category_type"):
                listed = _listed_label(catalog, s, key, value)
                if listed:
                    value = listed
                else:  # a label outside the list is never written; the checked one stays
                    value = f["value"]
                    check_text += " (its correction is not in the category list: not used)"
        if not why and key in NUMERIC:
            nums = set().union(*(numbers_in(e["quote"]) for e in verified))
            if not numbers_in(value) or not numbers_in(value) <= nums:
                why = "the number is not in the quote"
        if why:
            out.append(Decision(key, f["value"], "not_written", why, first["url"],
                                first["quote"], check_text))
            continue
        kept[key] = (value, {"url": first["url"], "quote": first["quote"], "check": check_text,
                             "how": first.get("how", "")})

    # Dependent fields.
    if "funding_summary" in kept and "funding_signal" not in kept \
            and blank(s.values.get("funding_signal")):
        value, ev = kept.pop("funding_summary")
        out.append(Decision("funding_summary", value, "not_written",
                            "its funding signal was not kept", ev["url"], ev["quote"]))
    if "category_type" in kept and blank(s.values.get("category")) and "category" not in kept:
        value, ev = kept.pop("category_type")
        out.append(Decision("category_type", value, "not_written",
                            "its category was not kept", ev["url"], ev["quote"]))
    if "classification_note" in kept and "category" not in kept:
        kept.pop("classification_note")

    for key, (value, ev) in kept.items():
        current = s.values.get(key)
        if key == "classification_note" and not blank(current):
            out.append(Decision(key, f"{current}; 4 Dec 2026 AI: {value}", "written",
                                "note added", ev["url"], ev["quote"], ev["check"]))
        elif blank(current):
            out.append(Decision(key, value, "written", ev["how"], ev["url"], ev["quote"],
                                ev["check"]))
        elif normalize(str(current)) == normalize(value):
            out.append(Decision(key, value, "same", "", ev["url"], ev["quote"], ev["check"]))
        else:
            out.append(Decision(key, value, "proposed", "the cell already has a value",
                                ev["url"], ev["quote"], ev["check"]))

    final = {k: s.values.get(k) for k in s.values}
    for d in out:
        if d.status == "written":
            final[d.key] = d.value
    # Derived: region from the state, multi-location from other locations, sources.
    if blank(s.values.get("region")):
        region = derive_region(final.get("country"), final.get("state"))
        if region:
            out.append(Decision("region", region, "written", "derived from the state"))
    if blank(s.values.get("is_multi_location")) and not blank(final.get("other_locations")):
        out.append(Decision("is_multi_location", "Yes", "written",
                            "derived from other locations"))
    # Values found without a website: said plainly, for a reviewer.
    found = [d for d in out if d.status == "written" and d.key not in ("region",
                                                                       "is_multi_location")]
    if blank(s.values.get("website")) and found             and not any(d.key == "website" and d.status == "written" for d in out):
        out.append(Decision("website", "", "not_written",
                            f"no website could be confirmed although {len(found)} values were "
                            "found from other sources: review"))
    urls = [d.url for d in out if d.status == "written" and d.url]
    have = [u.strip() for u in str(s.values.get("source_urls") or "").split(";") if u.strip()]
    new = [u for u in dict.fromkeys(urls) if u not in have]
    if new:
        out.append(Decision("source_urls", "; ".join(have + new), "written",
                            f"{len(new)} source(s) added"))
    return out
