"""Public registers an organization update consults before any paid web search.

Exact, dated and free: what Wikidata, ROR (the Research Organization Registry),
NSF's award search, USAspending (every federal grant), the IRS filings ProPublica
publishes and the SEC state about an organization (GHUS, 29 Nov 2026).

A register's record is used only when it is provably THIS organization:

* its website's domain is the organization's own (the strongest proof), or
* its name is the organization's exact name (case, punctuation, "The" and a
  company suffix aside) and, when both are known, the same state.

A similar name is never enough. Each record becomes one page of text - the
register's own facts, written plainly, under the register's own public address
- which the reader then reads like any other page: the model answers the boxes
from it with quotes, and every quote is checked against that text. Nothing is
inferred; a register that has nothing, or a record that is not provably this
organization, adds nothing.
"""

from __future__ import annotations

import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

logger = logging.getLogger(__name__)

TIMEOUT_S = 20.0
USER_AGENT = "GHUS-Compass-organization-research/1.0"
MAX_AWARDS = 8

# The categories each register can know about (others are never asked).
REGISTER_CATEGORIES: dict[str, frozenset[str] | None] = {
    "wikidata": None,                                    # every category
    "ror": frozenset({"university_academic", "research_center", "national_laboratory",
                      "applied_facility", "hospital_clinical", "government",
                      "foundation_nonprofit", "association_network"}),
    "nsf_awards": None,
    "usaspending": None,
    "propublica": frozenset({"foundation_nonprofit", "association_network",
                             "innovation_platform", "research_center", "hospital_clinical",
                             "applied_facility"}),
    "sec": frozenset({"company", "startup", "investor"}),
}
REGISTER_NAMES = {
    "wikidata": "Wikidata", "ror": "ROR (Research Organization Registry)",
    "nsf_awards": "NSF Award Search", "usaspending": "USAspending.gov",
    "propublica": "IRS filings (ProPublica Nonprofit Explorer)", "sec": "SEC EDGAR",
}

_SUFFIXES = re.compile(r"\b(inc|incorporated|llc|l l c|ltd|limited|corp|corporation|co|"
                       r"company|plc|lp|llp|the)\b")
_US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina",
    "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
    "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin",
    "WY": "Wyoming",
}
_STATE_CODES = {v.casefold(): k for k, v in _US_STATES.items()}


def name_key(name: str) -> str:
    """A name as the same name: accents, case, punctuation, '&', 'The' and a company
    suffix do not count."""
    text = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = _SUFFIXES.sub(" ", text)
    return " ".join(text.split())


def name_forms(name: str) -> tuple[str, set[str]]:
    """The name to search with (without a bracket) and every form that counts as it:
    "Carnegie Mellon University (CMU)" is "Carnegie Mellon University"; "ADM (Archer
    Daniels Midland)" is also "Archer Daniels Midland"."""
    text = str(name or "").strip()
    inside = [m.strip() for m in re.findall(r"\(([^)]*)\)", text)]
    main = re.sub(r"\s*\([^)]*\)", "", text).strip() or text
    forms = {name_key(main)} | {name_key(i) for i in inside if len(i.split()) >= 2}
    return main, {f for f in forms if f}


def state_code(value: str | None) -> str:
    text = str(value or "").strip()
    if len(text) == 2 and text.upper() in _US_STATES:
        return text.upper()
    return _STATE_CODES.get(text.casefold(), "")


def domain_of(url: str | None) -> str:
    """The registrable domain of an address ('www.cmu.edu/x' -> 'cmu.edu')."""
    text = str(url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    host = (urlsplit(text).hostname or "").casefold().removeprefix("www.")
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in {"co", "com", "ac", "org", "gov", "edu", "net"} \
            and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def site_key(url: str | None) -> str:
    """The site an address proves, for matching a register's record to an organization:
    its host without "www." ("wrrc.arizona.edu" stays a unit's own site, never
    "arizona.edu", its university's). An address that is a page inside a larger site
    ("example.edu/water-center") proves nothing: it is the parent's site."""
    text = str(url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    path = parts.path.strip("/").casefold()
    if path and not re.fullmatch(r"(en|en-us|us|home|index\.html?|default\.aspx?)", path):
        return ""
    return (parts.hostname or "").casefold().removeprefix("www.")


@dataclass
class RegistryDoc:
    """One register record, as a page the reader can quote."""
    url: str
    text: str
    register: str
    proof: str                       # "website" or "name and state"


@dataclass
class Lookup:
    docs: list[RegistryDoc] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)


class Registries:
    """The registers, with one HTTP client. ``get``/``post`` may be replaced in tests."""

    def __init__(self, *, timeout: float = TIMEOUT_S, sec_user_agent: str | None = None,
                 http=None, today: datetime | None = None):
        self.timeout = timeout
        self.sec_user_agent = sec_user_agent if sec_user_agent is not None else os.environ.get(
            "SEC_EDGAR_USER_AGENT", "")
        self._http = http                 # a callable(request) -> json, for tests
        self.today = today or datetime.now(UTC)
        self._tickers: list[dict] | None = None

    # ------------------------------------------------------------------ http
    # The standard library's client: Wikimedia refuses httpx's requests outright
    # (403, 29 Nov 2026) and accepts urllib's with the same User-Agent.
    def _open(self, request):
        import urllib.error
        import urllib.request

        if self._http is not None:                     # tests
            return self._http(request)
        for attempt in (1, 2):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    import json

                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError:
                raise
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if attempt == 2:
                    raise
                time.sleep(1.5)                       # one retry for a dropped connection
        return {}

    def get_json(self, url: str, *, headers: dict | None = None) -> dict | list:
        import urllib.request

        return self._open(urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}))

    def post_json(self, url: str, body: dict) -> dict:
        import json
        import urllib.request

        return self._open(urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                     "Content-Type": "application/json"}))

    # ---------------------------------------------------------------- lookup
    def lookup(self, registers, *, name: str, website: str, category: str | None,
               state: str | None = None, topic_words=()) -> Lookup:
        """The records of the given registers that are provably this organization."""
        out = Lookup()
        for register in registers:
            allowed = REGISTER_CATEGORIES.get(register, frozenset())
            if allowed is not None and (category or "") not in allowed:
                continue
            method = getattr(self, f"_{register}", None)
            if method is None:
                continue
            started = time.monotonic()
            main, forms = name_forms(name)
            try:
                docs, note = method(name=main, forms=forms, website=website,
                                    state=state_code(state), topic_words=topic_words)
            except Exception as exc:  # noqa: BLE001 - one register down is one source fewer
                docs, note = [], f"{REGISTER_NAMES[register]} could not be reached ({type(exc).__name__})."
                logger.info("register %s failed for %s: %s", register, name, exc)
            out.docs += docs
            out.notes.append({"register": register, "found": len(docs), "note": note,
                              "seconds": round(time.monotonic() - started, 1)})
        return out

    # -------------------------------------------------------------- wikidata
    _WIKIDATA_PROPS = {
        "P571": "Founded (inception)", "P740": "Place of founding", "P159": "Headquarters location",
        "P131": "Located in", "P17": "Country", "P749": "Parent organization",
        "P127": "Owned by", "P355": "Subsidiaries", "P31": "Instance of", "P1454": "Legal form",
        "P452": "Industry", "P414": "Listed on stock exchange", "P1128": "Number of employees",
        "P2139": "Total revenue", "P2124": "Number of members", "P6801": "Number of hospital beds",
        "P2196": "Number of students", "P112": "Founded by", "P1830": "Owner of",
    }

    def _wikidata(self, *, name, forms, website, state, topic_words):
        api = "https://www.wikidata.org/w/api.php"
        found = self.get_json(f"{api}?action=wbsearchentities&search={quote(name)}"
                              f"&language=en&type=item&limit=7&format=json")
        ids = [hit["id"] for hit in found.get("search", [])]
        if not ids:
            return [], "Wikidata has no item with this name."
        entities = self.get_json(f"{api}?action=wbgetentities&ids={'|'.join(ids)}"
                                 f"&props=claims|labels&languages=en&format=json").get("entities", {})
        own = site_key(website)
        chosen, proof = None, ""
        for qid in ids:
            entity = entities.get(qid) or {}
            sites = [_snak_value(c) for c in entity.get("claims", {}).get("P856", [])]
            if own and any(site_key(str(s)) == own for s in sites if s):
                chosen, proof = entity, "website"
                break
        if chosen is None and not own:
            exact = [entities[q] for q in ids if name_key(_label(entities.get(q))) in forms]
            if len(exact) == 1:
                chosen, proof = exact[0], "name"
        if chosen is None:
            return [], "No Wikidata item is provably this organization (its website does not match)."
        claims = chosen.get("claims", {})
        refs = {str(_snak_value(c)) for p in self._WIKIDATA_PROPS for c in claims.get(p, [])
                if isinstance(_snak_value(c), str) and str(_snak_value(c)).startswith("Q")}
        labels = {}
        refs = sorted(refs)
        for start in range(0, len(refs), 45):
            batch = refs[start:start + 45]
            got = self.get_json(f"{api}?action=wbgetentities&ids={'|'.join(batch)}"
                                f"&props=labels&languages=en&format=json").get("entities", {})
            labels.update({q: _label(e) for q, e in got.items()})
        lines = [f"{_label(chosen) or name} - Wikidata item {chosen.get('id')}."]
        for prop, title in self._WIKIDATA_PROPS.items():
            dated = []
            for claim in claims.get(prop, [])[:40]:
                value = _render_value(_snak_value(claim), labels)
                if value:
                    dated.append((_qualifier_year(claim), value))
            if any(year for year, _ in dated):
                # A yearly figure (revenue, employees): the three latest, newest first.
                dated = sorted(dated, key=lambda pair: pair[0], reverse=True)[:3]
            values = [f"{v} ({y})" if y else v for y, v in dated[:8]]
            if values:
                lines.append(f"{title}: {'; '.join(dict.fromkeys(values))}.")
        if len(lines) == 1:
            return [], "The Wikidata item states none of the facts read."
        url = f"https://www.wikidata.org/wiki/{chosen.get('id')}"
        return [RegistryDoc(url, "\n".join(lines), "wikidata", proof)], "Matched by " + proof + "."

    # ------------------------------------------------------------------- ror
    def _ror(self, *, name, forms, website, state, topic_words):
        found = self.get_json(f"https://api.ror.org/v2/organizations?query={quote(name)}")
        own = site_key(website)
        chosen, proof = None, ""
        for item in (found.get("items") or [])[:10]:
            domains = {site_key(d) for d in item.get("domains") or []}
            domains |= {site_key(link.get("value")) for link in item.get("links") or []}
            if own and own in domains:
                chosen, proof = item, "website"
                break
        if chosen is None and not own:
            for item in (found.get("items") or [])[:10]:
                names = {name_key(n.get("value")) for n in item.get("names") or []}
                place = (item.get("locations") or [{}])[0].get("geonames_details") or {}
                if names & forms and place.get("country_code") == "US":
                    chosen, proof = item, "name"
                    break
        if chosen is None:
            return [], "No ROR record is provably this organization (its website does not match)."
        display = next((n["value"] for n in chosen.get("names") or []
                        if "ror_display" in (n.get("types") or [])), name)
        lines = [f"{display} - ROR record {chosen.get('id')}."]
        if chosen.get("types"):
            lines.append(f"Type: {', '.join(chosen['types'])}.")
        if chosen.get("established"):
            lines.append(f"Established: {chosen['established']}.")
        for loc in chosen.get("locations") or []:
            g = loc.get("geonames_details") or {}
            place = ", ".join(p for p in (g.get("name"), g.get("country_subdivision_name"),
                                          g.get("country_name")) if p)
            if place:
                lines.append(f"Location: {place}.")
        groups: dict[str, list[str]] = {}
        for rel in chosen.get("relationships") or []:
            groups.setdefault(rel.get("type", "related"), []).append(rel.get("label", ""))
        titles = {"parent": "Parent organization", "child": "Units (children)",
                  "related": "Related organizations", "successor": "Successor",
                  "predecessor": "Predecessor"}
        for kind, members in groups.items():
            members = [m for m in members if m][:12]
            if members:
                lines.append(f"{titles.get(kind, kind.title())}: {'; '.join(members)}.")
        return [RegistryDoc(str(chosen.get("id")), "\n".join(lines), "ror", proof)], \
            "Matched by " + proof + "."

    # ----------------------------------------------------------------- awards
    def _nsf_awards(self, *, name, forms, website, state, topic_words):
        since = f"01/01/{self.today.year - 6}"
        fields = ("id,title,agency,awardeeName,awardeeCity,awardeeStateCode,fundsObligatedAmt,"
                  "estimatedTotalAmt,startDate,expDate,date")
        # The name in quotes: without them NSF matches any awardee with one of its words.
        data = self.get_json(f"https://api.nsf.gov/services/v1/awards.json?awardeeName="
                             f"{quote(chr(34) + name + chr(34))}&dateStart={since}"
                             f"&printFields={fields}&rpp=50")
        awards = [a for a in (data.get("response") or {}).get("award", [])
                  if name_key(a.get("awardeeName")) in forms
                  and (not state or not a.get("awardeeStateCode") or a["awardeeStateCode"] == state)]
        if not awards:
            return [], "NSF has no award to exactly this organization since " + since[-4:] + "."
        awards.sort(key=lambda a: (_topic_hits(a.get("title"), topic_words),
                                   _us_date_key(a.get("startDate"))), reverse=True)
        docs = []
        for a in awards[:MAX_AWARDS]:
            amount = a.get("fundsObligatedAmt") or a.get("estimatedTotalAmt")
            text = (f"NSF award {a.get('id')} to {a.get('awardeeName')}"
                    f" ({a.get('awardeeCity', '')}, {a.get('awardeeStateCode', '')}): "
                    f"\"{a.get('title', '').strip()}\". Funder: National Science Foundation. "
                    f"Amount obligated: {_usd(amount)}. Award period: {a.get('startDate', '')} "
                    f"to {a.get('expDate', '')}. Recipient: {a.get('awardeeName')}.")
            docs.append(RegistryDoc(f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={a.get('id')}",
                                    text, "nsf_awards", "name and state" if state else "name"))
        return docs, f"{len(awards)} NSF award(s) to exactly this name."

    def _usaspending(self, *, name, forms, website, state, topic_words):
        start = f"{self.today.year - 6}-01-01"
        body = {
            "filters": {"recipient_search_text": [name],
                        "award_type_codes": ["02", "03", "04", "05"],
                        "time_period": [{"start_date": start,
                                         "end_date": self.today.strftime("%Y-%m-%d")}]},
            "fields": ["Award ID", "Recipient Name", "Award Amount", "Awarding Agency",
                       "Awarding Sub Agency", "Start Date", "End Date", "Description",
                       "generated_internal_id", "Place of Performance State Code"],
            "sort": "Start Date", "order": "desc", "limit": 50, "page": 1,
        }
        data = self.post_json("https://api.usaspending.gov/api/v2/search/spending_by_award/", body)
        awards = [a for a in data.get("results") or []
                  if name_key(a.get("Recipient Name")) in forms
                  # NSF's own awards are read from NSF, with their titles.
                  and "national science foundation" not in str(a.get("Awarding Agency", "")).casefold()]
        if not awards:
            return [], "USAspending has no federal grant to exactly this organization since " \
                       + start[:4] + "."
        awards.sort(key=lambda a: (_topic_hits(a.get("Description"), topic_words),
                                   str(a.get("Start Date") or "")), reverse=True)
        docs = []
        for a in awards[:MAX_AWARDS]:
            agency = " - ".join(p for p in (a.get("Awarding Agency"), a.get("Awarding Sub Agency")) if p)
            text = (f"Federal grant {a.get('Award ID')} to {a.get('Recipient Name')}: "
                    f"\"{str(a.get('Description') or '').strip()[:400]}\". Funder: {agency}. "
                    f"Award amount: {_usd(a.get('Award Amount'))}. Period: {a.get('Start Date')} "
                    f"to {a.get('End Date')}. Recipient: {a.get('Recipient Name')}.")
            docs.append(RegistryDoc(f"https://www.usaspending.gov/award/{a.get('generated_internal_id')}",
                                    text, "usaspending", "name"))
        return docs, f"{len(awards)} federal grant(s) to exactly this name."

    # ------------------------------------------------------------ propublica
    def _propublica(self, *, name, forms, website, state, topic_words):
        url = f"https://projects.propublica.org/nonprofits/api/v2/search.json?q={quote(name)}"
        if state:
            url += f"&state%5Bid%5D={state}"
        found = self.get_json(url)
        matches = [o for o in found.get("organizations") or []
                   if name_key(o.get("name")) in forms
                   and (not state or o.get("state") == state)]
        if len(matches) != 1:
            return [], ("No IRS filing is provably this organization."
                        if not matches else "Several IRS filers have this exact name.")
        ein = matches[0].get("ein")
        org = self.get_json(f"https://projects.propublica.org/nonprofits/api/v2/organizations/{ein}.json")
        o = org.get("organization") or {}
        lines = [f"{o.get('name') or name} - IRS tax-exempt filer, EIN {ein}."]
        if o.get("city") or o.get("state"):
            lines.append(f"Address on file: {', '.join(p for p in (o.get('city'), o.get('state')) if p)}.")
        if o.get("subsection_code"):
            lines.append(f"Tax-exempt status: 501(c)({o['subsection_code']}).")
        if o.get("ntee_code"):
            lines.append(f"NTEE category code: {o['ntee_code']}.")
        filings = sorted(org.get("filings_with_data") or [], key=lambda f: f.get("tax_prd_yr") or 0,
                         reverse=True)
        if filings:
            f = filings[0]
            parts = [f"total revenue {_usd(f.get('totrevenue'))}" if f.get("totrevenue") is not None else "",
                     f"total expenses {_usd(f.get('totfuncexpns'))}" if f.get("totfuncexpns") is not None else "",
                     f"total assets {_usd(f.get('totassetsend'))}" if f.get("totassetsend") is not None else ""]
            parts = [p for p in parts if p]
            if parts:
                lines.append(f"Latest filing (tax year {f.get('tax_prd_yr')}): {'; '.join(parts)}.")
        return [RegistryDoc(f"https://projects.propublica.org/nonprofits/organizations/{ein}",
                            "\n".join(lines), "propublica", "name and state" if state else "name")], \
            "Matched by exact name" + (" and state." if state else ".")

    # -------------------------------------------------------------------- sec
    def _sec(self, *, name, forms, website, state, topic_words):
        if not self.sec_user_agent:
            return [], "SEC EDGAR is not set up (SEC_EDGAR_USER_AGENT is not configured)."
        headers = {"User-Agent": self.sec_user_agent}
        if self._tickers is None:
            data = self.get_json("https://www.sec.gov/files/company_tickers.json", headers=headers)
            self._tickers = list(data.values()) if isinstance(data, dict) else list(data)
        hits = [t for t in self._tickers if name_key(t.get("title")) in forms]
        ciks = list(dict.fromkeys(int(t["cik_str"]) for t in hits))
        if len(ciks) != 1:
            return [], ("No SEC registrant has exactly this name."
                        if not ciks else "Several SEC registrants have this exact name.")
        cik = ciks[0]
        sub = self.get_json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=headers)
        business = (sub.get("addresses") or {}).get("business") or {}
        own = site_key(website)
        if sub.get("website") and own and site_key(sub["website"]) != own:
            return [], "The SEC registrant with this name has another website."
        if state and business.get("stateOrCountry") and business["stateOrCountry"] != state \
                and not (sub.get("website") and own):
            return [], "The SEC registrant with this name is in another state."
        lines = [f"{sub.get('name') or name} - SEC registrant, CIK {cik}."]
        tickers = [t for t in sub.get("tickers") or [] if t]
        exchanges = [e for e in sub.get("exchanges") or [] if e]
        if tickers:
            lines.append(f"Publicly traded: {', '.join(f'{e}: {t}' for e, t in zip(exchanges or [''] * len(tickers), tickers))}.")
        if sub.get("sicDescription"):
            lines.append(f"Industry (SIC): {sub['sicDescription']}.")
        if business.get("city"):
            lines.append(f"Business address: {business.get('city')}, {business.get('stateOrCountry', '')}.")
        if sub.get("stateOfIncorporation"):
            lines.append(f"State of incorporation: {sub['stateOfIncorporation']}.")
        return [RegistryDoc(f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}",
                            "\n".join(lines), "sec", "website" if sub.get("website") else "name")], \
            "Matched by exact name."


# ------------------------------------------------------------------ helpers
def _label(entity) -> str:
    return ((entity or {}).get("labels") or {}).get("en", {}).get("value", "")


def _snak_value(claim):
    value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
    if isinstance(value, dict):
        if "id" in value:
            return value["id"]
        if "time" in value:
            return {"time": value["time"], "precision": value.get("precision", 9)}
        if "amount" in value:
            return {"amount": value["amount"], "unit": value.get("unit", "")}
        if "text" in value:
            return value["text"]
    return value


def _render_value(value, labels) -> str:
    if isinstance(value, str):
        return labels.get(value, "") if re.fullmatch(r"Q\d+", value) else value
    if isinstance(value, dict) and "time" in value:
        text = value["time"].lstrip("+")
        year, month = text[:4], text[5:7]
        return year if value.get("precision", 9) <= 9 or month == "00" else f"{month}/{year}"
    if isinstance(value, dict) and "amount" in value:
        amount = value["amount"].lstrip("+")
        try:
            number = float(amount)
            amount = f"{number:,.0f}"
        except ValueError:
            pass
        return ("US$" + amount) if value.get("unit", "").endswith("Q4917") else amount
    return ""


def _qualifier_year(claim) -> str:
    for snak in (claim.get("qualifiers") or {}).get("P585", []):
        value = (snak.get("datavalue") or {}).get("value") or {}
        if isinstance(value, dict) and value.get("time"):
            return value["time"].lstrip("+")[:4]
    return ""


def _usd(amount) -> str:
    try:
        return f"${float(amount):,.0f}"
    except (TypeError, ValueError):
        return "amount not stated"


def _us_date_key(value) -> str:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", str(value or ""))
    return f"{m.group(3)}{m.group(1)}{m.group(2)}" if m else ""


def _topic_hits(text, words) -> int:
    text = str(text or "").casefold()
    return sum(1 for w in words or () if w and w.casefold() in text)
