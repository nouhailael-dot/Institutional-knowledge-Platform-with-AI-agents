"""Checks made by code over the whole inventory (28 Dec 2026, quality audit of batches 1-5).

No model, no network, no cost. One organization at a time, a value can look right and still
be wrong for the inventory: a parent written differently from its own record, "Yes" for
several sites with none listed, money a law only authorized. These checks read every row of
the sheet, name what does not hold together, and answer three separate questions: may the
entry have a record in the Directory, how complete is it, and how much of it is verified.
Nothing is merged, removed or rewritten here: a person decides.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from .catalog import Catalog, category_issue, geography_issues, valid_website
from .pages import host, normalize

# --- names --------------------------------------------------------------------------
_SMALL = {"the", "of", "and", "for", "at", "in", "on", "a", "an"}


def _words(text: Any) -> list[str]:
    return re.findall(r"\w+", normalize(str(text or "").replace("&", " and ")))


def _is_short_name(inside: str, base: str) -> bool:
    """"(UC Davis)" and "(MIT)" repeat the name before them; "(Freeport)" and "(U.S.
    operations)" say which part of it is meant, so they belong to the name."""
    base_words = _words(base)
    initials = "".join(w[0] for w in base_words)
    for token in re.findall(r"[\w.]+", inside):
        plain = token.replace(".", "")
        if plain.casefold() in base_words:
            continue
        letters = iter(initials)
        if len(plain) < 2 or not plain.isupper() \
                or not all(c in letters for c in plain.casefold()):
            return False
    return True


def name_key(name: Any) -> frozenset[str]:
    """A name without its small words, order, "&" or a short form in brackets, so that
    "College of Earth and Mineral Sciences, Penn State" is "Penn State College of Earth &
    Mineral Sciences"."""
    text = str(name or "")
    for inside in re.findall(r"\(([^()]*)\)", text):
        if _is_short_name(inside, text.split("(")[0]):
            text = text.replace(f"({inside})", " ")
    return frozenset(w for w in _words(text) if w not in _SMALL)


@dataclass
class Record:
    ref: Any  # the row, or rows, of the sheet
    name: str
    values: dict[str, Any]

    def get(self, key: str) -> str:
        return str(self.values.get(key) or "").strip()

    @property
    def other_names(self) -> list[str]:
        return [n.strip() for n in self.get("other_names").split(";") if n.strip()]


class Inventory:
    """Every organization of the sheet, found by its name or one of its other names."""

    def __init__(self, records: Iterable[Record]):
        self.records = list(records)
        self.by_name: dict[frozenset, list[Record]] = {}
        self.by_alias: dict[frozenset, list[Record]] = {}
        for r in self.records:
            self.by_name.setdefault(name_key(r.name), []).append(r)
            for other in r.other_names:
                self.by_alias.setdefault(name_key(other), []).append(r)

    def find(self, name: Any) -> Record | None:
        """The record of that name; None when there is none, or when it could be several.

        One organization can be listed twice, once per mapping (Penn State University is
        rows 231 and 448). The two are not merged, and either one answers for the name."""
        key = name_key(name)
        if not key:
            return None
        for index in (self.by_name, self.by_alias):
            found = list({id(r): r for r in index.get(key, [])}.values())
            if found:
                parents = {name_key(r.get("parent_organization")) for r in found} - {frozenset()}
                if len({name_key(r.name) for r in found}) > 1 or len(parents) > 1:
                    return None  # two departments of the same name, or a shared short name
                return next((r for r in found if r.name == str(name).strip()), found[0])
        # "College of Agricultural and Environmental Sciences, UC Davis": the unit's own
        # name, then its university, which that record's parent or website must name.
        head, comma, tail = str(name).rpartition(",")
        if not comma:
            return None
        words = [w for w in _words(tail) if w not in _SMALL]
        inside = [r for r in self.by_name.get(name_key(head), [])
                  if set(words) <= set(_words(r.get("parent_organization")))
                  or "".join(words) in host(r.get("website"))]
        return inside[0] if len(inside) == 1 else None

    def chain(self, record: Record) -> list[Record]:
        """The record's parents that have a record, nearest first (stops at a loop)."""
        out: list[Record] = []
        current = self.find(record.get("parent_organization"))
        while current is not None and current is not record and current not in out:
            out.append(current)
            current = self.find(current.get("parent_organization"))
        return out


# --- wording that shows a value says more than its source ------------------------------
# A planned, online or partner site is not one of the organization's own physical sites.
NOT_A_SITE = re.compile(r"\b(planned|proposed|future|upcoming|under construction|online|"
                        r"virtual|study (?:site|location)|partner(?:'s)? (?:site|campus))\b",
                        re.IGNORECASE)
_AUTHORIZED = re.compile(r"\b(authori[sz]\w*|approved by [\w ]*voters|voters approved|"
                         r"bond measure|proposed|would (?:provide|authori[sz]e))\b", re.IGNORECASE)
_PLEDGED = re.compile(r"\bpledg\w*", re.IGNORECASE)
_TAKES_PART = re.compile(r"\b(contributes to|participat\w+ in|tak(?:es|ing) part in|"
                         r"help(?:s|ed)? lead|co-leads?|(?:is|are) part of)\b", re.IGNORECASE)
_SPONSORED = re.compile(r"\bsponsor\w*", re.IGNORECASE)
_MONEY = re.compile(r"\$|\b(grants?|contracts?|gifts?|awards?|awarded|donat\w+|funding|funds|"
                    r"contributions?|budget|loans?|invest\w+)\b", re.IGNORECASE)
_SHARED = re.compile(r"\b(consorti\w+|multi-institution\w*|shared among|jointly awarded|"
                     r"joint award|[\w-]+-led team|multi-\w+ team)\b", re.IGNORECASE)
_SHARE_SAID = re.compile(r"share (?:is )?not stated|\bown share\b|subscription", re.IGNORECASE)
_IPO = re.compile(r"\binitial public offering\b|\bIPO\b")
_IPO_SAID = re.compile(r"proceeds|how much|selling shareholders|from the company", re.IGNORECASE)
AVOIDED_SECTOR = "sustainability"  # 27 Dec 2026, platform owner: it may be removed
# A funding value of the original sheet that no source supports yet starts with this word,
# in the cell itself, so that it is never read as a verified fact wherever it is copied.
UNVERIFIED = "Unverified"


def funding_wording(signal: Any) -> list[str]:
    """What keeps a value out of Funding Signal, which holds only money this organization
    received (approved definition): saying "authorized" or "pledged" does not make it so."""
    text = str(signal or "")
    out = []
    if _AUTHORIZED.search(text):
        out.append("money authorized by a law or by voters is not funding received")
    if _PLEDGED.search(text):
        out.append("a pledge is not funding received")
    if _TAKES_PART.search(text):
        out.append("taking part in a funded project, or being part of a funded program, is an "
                   "activity, not funding received")
    if _SPONSORED.search(text) and not _MONEY.search(
            re.sub(r"federally funded", " ", text, flags=re.IGNORECASE)):
        out.append("sponsorship is not funding unless a source states money under it")
    if _SHARED.search(text) and not _SHARE_SAID.search(text):
        out.append("a shared award does not say what this organization's own share is")
    if _IPO.search(text) and not _IPO_SAID.search(text):
        out.append("a share offering does not say what the company itself received")
    return out


def _amounts(text: Any) -> set[str]:
    found = re.findall(r"\$\s?([\d.,]*\d)\s*(billion|million|thousand|[BMK]\b)?", str(text or ""),
                       re.IGNORECASE)
    return {n.replace(",", "") + (unit[:1].casefold() if unit else "") for n, unit in found}


# --- the checks ------------------------------------------------------------------------
FIX, REVIEW, INFO = "to correct", "for review", "for information"


@dataclass
class Issue:
    ref: Any
    name: str
    check: str
    detail: str
    level: str = REVIEW


def _parents(r: Record, inv: Inventory) -> list[tuple[str, str]]:
    parent = r.get("parent_organization")
    if not parent:
        return []
    if name_key(parent) == name_key(r.name):
        return [(REVIEW, "it is its own parent")]
    found = inv.find(parent)
    if found is None:
        return [(INFO, f"{parent} has no record of its own")]
    if found is r:
        return [(REVIEW, f"{parent} is one of its own other names")]
    out = []
    known = {" ".join(n.split()).casefold() for n in (found.name, *found.other_names)}
    if " ".join(parent.split()).casefold() not in known:
        # The platform links a parent by its record's exact name or one of its other names.
        out.append((FIX, f"{parent} is recorded as {found.name} (row {found.ref})"))
    if r in inv.chain(found):
        out.append((REVIEW, f"{found.name} is also below it: the two are each other's parent"))
    return out


def _places(r: Record) -> list[tuple[str, str]]:
    out = [(REVIEW, issue) for issue in geography_issues(
        r.get("city"), r.get("state"), r.get("region"), r.get("country"))]
    several, others = r.get("is_multi_location").casefold(), r.get("other_locations")
    if several == "yes" and not others:
        out.append((FIX, "Multi-Location is Yes but no other location is listed"))
    if others and several != "yes":
        out.append((FIX, "other locations are listed but Multi-Location is not Yes"))
    for item in others.split(";"):
        word = NOT_A_SITE.search(item)
        if word:
            why = f"not a current physical site of its own ({word.group(1)}): {item.strip()}"
            out.append((REVIEW, why))
    return out


def _funding(r: Record) -> list[tuple[str, str]]:
    signal, summary = r.get("funding_signal"), r.get("funding_summary")
    if signal.startswith(UNVERIFIED):
        out = [(INFO, "funding from the original sheet, unverified until a source supports it")]
        if summary and not summary.startswith(UNVERIFIED):
            out.append((FIX, "its funding summary does not say that the funding is unverified"))
    else:
        out = [(REVIEW, issue) for issue in funding_wording(signal)]
    if summary and not signal:
        out.append((REVIEW, "a funding summary without any funding signal"))
    extra = _amounts(summary) - _amounts(signal)
    if signal and extra:
        amounts = ", ".join(sorted(extra))
        out.append((REVIEW, f"the summary has an amount the signal does not: {amounts}"))
    return out


def _category(r: Record, catalog: Catalog, kind: str) -> list[tuple[str, str]]:
    category, ctype = r.get("category"), r.get("category_type")
    out = []
    issue = category_issue(catalog, category, ctype)
    if issue:
        out.append((REVIEW, issue))
    cat = catalog.category_by_label(category)
    if not category:
        out.append((REVIEW, "no category"))
    elif not ctype:
        out.append((INFO, "no category type"))
    if ctype.casefold() == "not applicable" and not r.get("classification_note"):
        out.append((REVIEW, "Not Applicable needs a Classification Note"))
    if kind == "commercial_site" and ctype.casefold() == "subsidiary / business unit" \
            and "legal entity" not in r.get("classification_note").casefold():
        why = ("a production site is typed as a business unit without a legal entity or formal "
               "unit named in the Classification Note")
        out.append((REVIEW, why))
    if cat is not None:
        other = sorted(k for k, f in catalog.fields.items()
                       if f.category not in ("*", cat.code) and r.get(k))
        if other:
            out.append((INFO, f"fields of another category are filled: {', '.join(other)}"))
    return out


def _sectors(r: Record) -> list[tuple[str, str]]:
    sectors = [s.strip().casefold() for key in ("primary_sector", "other_sectors")
               for s in r.get(key).split(";")]
    return [(REVIEW, "Sustainability is assigned as a sector")] if AVOIDED_SECTOR in sectors \
        else []


def reconcile(inv: Inventory, catalog: Catalog,
              kinds: dict[Any, str] | None = None) -> list[Issue]:
    """Every check over every record. ``kinds``: what the screening found, by row."""
    kinds, issues = kinds or {}, []

    def add(r: Record, check: str, found: list[tuple[str, str]]) -> None:
        issues.extend(Issue(r.ref, r.name, check, detail, level) for level, detail in found)

    sites: dict[str, list[Record]] = {}
    for r in inv.records:
        same = [o for o in inv.by_name.get(name_key(r.name), []) if o is not r]
        same += [o for o in inv.by_alias.get(name_key(r.name), []) if o is not r and o not in same]
        add(r, "name", [(REVIEW, f"the same name as {o.name} (row {o.ref})") for o in same])
        add(r, "parent", _parents(r, inv))
        add(r, "place", _places(r))
        add(r, "funding", _funding(r))
        add(r, "category", _category(r, catalog, kinds.get(r.ref, "")))
        add(r, "sector", _sectors(r))
        website = r.get("website")
        if website and not valid_website(website):
            add(r, "website", [(REVIEW, f"not a web address: {website}")])
        key = page_key(website)
        if key:
            sites.setdefault(key, []).append(r)
    for group in sites.values():
        for r in group:
            # A plant on its company's page is the plant's question, not the company's; and
            # the same organization listed twice is already said by the name check.
            others = "; ".join(f"{o.name} (row {o.ref})" for o in group
                               if o is not r and r not in inv.chain(o)
                               and name_key(o.name) != name_key(r.name))
            if others:
                add(r, "website", [(REVIEW, f"the same website as {others}")])
    return issues


def page_key(url: Any) -> str:
    """A page without its scheme, www., case, port or trailing slash: the same page is one
    source however its address is written."""
    text = str(url or "").strip()
    if not host(text):
        return ""
    rest = re.sub(r"^\w+://[^/?#]*", "", text).split("#")[0]
    path, mark, query = rest.partition("?")
    return re.sub(r":\d+$", "", host(text)) + path.rstrip("/").casefold() + mark + query


# --- eligibility, completeness and verification: three questions, three answers -----------
ELIGIBLE, DECIDE, NOT_ELIGIBLE = "Eligible", "Needs a decision", "Not eligible"
# What a useful record has. Missing ones make it incomplete, never ineligible.
CORE = ("category", "description", "website", "country", "primary_sector")
_NOT_A_RECORD = {
    "company_location": "a location of its company with no staff or work of its own shown: "
                        "it belongs in the company's Other Locations",
    "regional_presence": "an organization's presence in a place, with no unit named",
    "program_or_initiative": "a program or initiative, not an organization of its own",
    "group_of_units": "several units under one name",
    "place_or_district": "a place, not an organization",
}
_SITE = "a named site of its company with work of its own; it needs no separate legal entity"
# These findings are about which organization the record is; the others are about one value.
_IDENTITY_CHECKS = ("name", "website", "category")


@dataclass
class Admission:
    eligibility: str
    reasons: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)     # of CORE
    to_correct: list[str] = field(default_factory=list)  # values that do not hold together


def admission(kind: str, status: str, issues: Iterable[Issue], values: dict[str, Any],
              successor: str = "") -> Admission:
    """Whether the entry may have its own record, and apart from that what it still lacks.

    "Eligible" is about what the entry is. It never says that its values are verified (see
    ``verification``) or that it is complete. Nothing is removed: a person decides."""
    issues = [i for i in issues if i.level != INFO]
    missing = [k for k in CORE if not str(values.get(k) or "").strip()]
    to_correct = [f"{i.check}: {i.detail}" for i in issues if i.check not in _IDENTITY_CHECKS]
    identity = [f"{i.check}: {i.detail}" for i in issues
                if i.check in _IDENTITY_CHECKS and i.detail != "no category"]
    if kind in _NOT_A_RECORD:
        found, reasons = NOT_ELIGIBLE, [_NOT_A_RECORD[kind]]
    elif status in ("closed", "merged"):
        found, reasons = NOT_ELIGIBLE, [status + (f" into {successor}" if successor else "")]
    elif kind == "not_found":
        found, reasons = DECIDE, ["not identified: no organization by this name was found"]
    elif status == "acquired":
        found, reasons = DECIDE, [
            "acquired" + (f" by {successor}" if successor else "") + ": it keeps a record of "
            "its own only if its brand, team, product or facility goes on"]
    elif identity:
        found, reasons = DECIDE, identity
    else:
        found, reasons = ELIGIBLE, [_SITE] if kind == "commercial_site" else []
    return Admission(found, list(dict.fromkeys(reasons)), missing,
                     list(dict.fromkeys(to_correct)))


def verification(verified: int, unverified: int) -> str:
    """How many of a record's values a source supports, in words for the report."""
    total = verified + unverified
    if not total:
        return "no values"
    if not unverified:
        return f"all {total} values verified on a source"
    return f"{verified or 'none'} of {total} values verified on a source"
