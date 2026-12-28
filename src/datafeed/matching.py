"""Find what a Data Feed record may already be, on the map. Read-only.

    existing  - the same record - Review is offered "Same as existing"
    possible  - maybe the same: Review decides
    new       - nothing close (another edition of an event is new too)

Since 8 Dec 2026 the answer comes from the one duplicate rule
(``src.same_record``, the backend's ``agents.common.same_record``), the rule
Explore and Map, Monitor and Update and the final check before storing all use.
A match only suggests; Review decides identity, and the backend's admission
routes every record through the same rule again. It reads the new database's
record, organization, event, person and relationship tables (4 Dec 2026). Parent organisations are
resolved here to an actor already on the map, or the row says why not.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any
from urllib.parse import urlsplit

try:
    from src import same_record
except ImportError:
    # Loaded by the backend's request runner, whose own ``src`` has no copy: the
    # same rule from its home module.
    from agents.common import same_record

_LEGAL = re.compile(r"\b(inc|llc|ltd|corp|corporation|co|company|the|of|and)\b")


def norm(value: Any) -> str:
    text_ = unicodedata.normalize("NFKD", " ".join(str(value or "").split()).casefold())
    text_ = "".join(ch for ch in text_ if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", text_).strip()


def core_name(value: Any) -> str:
    return " ".join(_LEGAL.sub(" ", norm(value)).split())


def domain(url: Any) -> str:
    raw = str(url or "").strip().casefold()
    if not raw:
        return ""
    host = urlsplit(raw if "://" in raw else f"https://{raw}").hostname or ""
    host = host.removeprefix("www.")
    labels = host.split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in {"co.uk", "ac.uk", "com.au", "co.ma",
                                                      "ac.ma", "org.uk", "edu.au"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:]) if len(labels) >= 2 else host


# Addresses that are a blog, news or press page, never an organization's own website.
_NOT_A_HOMEPAGE = {"blog", "blogs", "news", "newsroom", "press", "media", "stories", "magazine"}


def site_address(url: Any) -> str:
    """The address two organizations must share to be the same one: host (without www)
    and path, lower case, no trailing slash. Empty for a blog, news or press page."""
    raw = str(url or "").strip().casefold()
    if not raw:
        return ""
    parts = urlsplit(raw if "://" in raw else f"https://{raw}")
    host = (parts.hostname or "").removeprefix("www.")
    if not host or host.split(".")[0] in _NOT_A_HOMEPAGE:
        return ""
    path = parts.path.rstrip("/")
    if path.split("/")[1:2] and path.split("/")[1] in _NOT_A_HOMEPAGE:
        return ""
    return host + path


def identity_keys(record_type: str, payload: dict[str, Any]) -> list[str]:
    """The keys two rows of one file share when they are the same record."""
    if record_type == "actor":
        keys = []
        if domain(payload.get("website")):
            keys.append(f"website|{domain(payload.get('website'))}")
        keys.append(f"name|{core_name(payload.get('name'))}|{payload.get('state_code') or ''}")
        return keys
    if record_type == "event":
        return [f"event|{core_name(payload.get('name'))}|{payload.get('start_date') or ''}"]
    return [f"person|{norm(payload.get('name'))}|{core_name(payload.get('affiliation'))}"]


_KIND_OF = {same_record.SAME: "existing", same_record.POSSIBLE: "possible"}


# The records a match may be: every record not merged into another one. A record
# waiting for permanent deletion is still found, and flagged (see Matcher.flag).
_NOT_MERGED = "r.merged_into IS NULL"


class Matcher:
    """One read-only connection; ``conn.execute(sql, params).fetchall()``.

    New database (4 Dec 2026): records are `record` plus their organization, event
    or person row; a person's organization is their row's `organization` or an
    'affiliated with' link. The matching rules are unchanged."""

    def __init__(self, conn):
        self.conn = conn
        self.deletions = True

    def flag(self, record_type: str, match: dict[str, Any]) -> dict[str, Any]:
        """A match to a record waiting for permanent deletion is kept, and says so
        (GHUS, 24 Nov 2026): who deleted it, when, and when it goes for good, so the
        reviewer knows before anything is sent."""
        if not self.deletions or match.get("kind") not in ("existing", "possible") or not match.get("entity_id"):
            return match
        rows = self._rows(
            "SELECT r.deleted_at::date::text, r.purge_after::date::text, "
            "coalesce(u.full_name, u.email) FROM record r "
            "LEFT JOIN app_user u ON u.user_id = r.deleted_by "
            "WHERE r.record_id = %s::uuid AND r.deleted_at IS NOT NULL", (match["entity_id"],))
        if rows:
            deleted_at, purge_after, who = rows[0]
            match = {**match, "pending_deletion": {"deleted_at": deleted_at, "purge_after": purge_after,
                                                   "deleted_by": who or "someone"}}
        return match

    def _rows(self, sql: str, params: tuple) -> list[tuple]:
        return list(self.conn.execute(sql, params).fetchall())

    # ---------------------------------------------------------------- the Directory, once
    def forget(self) -> None:
        """Read the Directory again at the next question (a matcher kept between runs)."""
        self.__dict__.pop("_held", None)

    def _directory(self, record_type: str) -> tuple[list[dict[str, Any]], dict[str, list[int]]]:
        """The Directory's records of one kind, read once per preview, with the
        rule's cheap keys so each row is compared only with records it may be."""
        cache = self.__dict__.setdefault("_held", {})
        if record_type not in cache:
            held = getattr(self, f"_load_{record_type}")()
            index: dict[str, list[int]] = {}
            for i, record in enumerate(held):
                for key in same_record.block_keys(record_type, record):
                    index.setdefault(key, []).append(i)
            cache[record_type] = (held, index)
        return cache[record_type]

    def _load_actor(self) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT o.record_id::text, o.name, o.website, COALESCE(o.other_names, ARRAY[]::text[]), "
            "COALESCE(o.state, ''), COALESCE(o.country, '') FROM organization o "
            f"JOIN record r ON r.record_id = o.record_id WHERE {_NOT_MERGED}", ())
        return [{"id": r[0], "name": r[1], "website": r[2], "alternate_names": list(r[3] or []),
                 "state_code": (r[4] or "").strip(), "country": r[5]} for r in rows]

    def _load_event(self) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT e.record_id::text, e.name, e.start_date::text, e.end_date::text, e.website "
            f"FROM event e JOIN record r ON r.record_id = e.record_id WHERE {_NOT_MERGED}", ())
        return [{"id": r[0], "name": r[1], "start_date": r[2], "end_date": r[3],
                 "website": r[4]} for r in rows]

    def _load_person(self) -> list[dict[str, Any]]:
        # A person's organization is their row's ``organization`` or an
        # 'affiliated with' link to an organization record.
        rows = self._rows(
            "SELECT p.record_id::text, p.full_name, p.linkedin_url, p.organization, "
            "o.record_id::text, o.name FROM person p JOIN record r ON r.record_id = p.record_id "
            "LEFT JOIN relationship m ON m.from_record_id = p.record_id AND m.type = 'affiliated with' "
            f"LEFT JOIN organization o ON o.record_id = m.to_record_id WHERE {_NOT_MERGED}", ())
        people: dict[str, dict[str, Any]] = {}
        for person_id, name, linkedin, own_org, org_id, org_name in rows:
            person = people.setdefault(person_id, {"id": person_id, "name": name,
                                                   "linkedin_url": linkedin, "affiliations": [],
                                                   "affiliation_actor_ids": []})
            for organization in (own_org, org_name):
                if organization and organization not in person["affiliations"]:
                    person["affiliations"].append(organization)
            if org_id and org_id not in person["affiliation_actor_ids"]:
                person["affiliation_actor_ids"].append(org_id)
        return list(people.values())

    def _decide(self, record_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        held, index = self._directory(record_type)
        near = sorted({i for key in same_record.block_keys(record_type, payload)
                       for i in index.get(key, ())})
        found = same_record.best_match(record_type, payload, [held[i] for i in near])
        kind = _KIND_OF.get(found.outcome)
        if kind is None or found.target is None:
            return {"kind": "new"}
        return {"kind": kind, "entity_id": found.target["id"], "name": found.target["name"],
                "reason": found.verdict.reason, "rule": found.verdict.rule,
                "others": [{"entity_id": o["id"], "name": o["name"]} for o in found.others[:2]]}

    # ---------------------------------------------------------------- records
    def actor(self, payload: dict[str, Any]) -> dict[str, Any]:
        decided = self._decide("actor", payload)
        if decided["kind"] == "existing":
            return decided
        # 8 Dec 2026: a unit on its parent's website (soils.ifas.ufl.edu under UF) is a new
        # record, and "unit_of" names the parent so the save links it.
        parents = {core_name(p) for p in [*(payload.get("parents") or []), payload.get("parent_name")]
                   if core_name(p)}
        site = domain(payload.get("website")) if site_address(payload.get("website")) else ""
        if parents and site:
            held, _ = self._directory("actor")
            for record in held:
                if (domain(record.get("website")) == site and parents & {
                        core_name(record["name"]), *(core_name(a) for a in record["alternate_names"])}):
                    return {"kind": "new", "unit_of": {"entity_id": record["id"], "name": record["name"]},
                            "reason": f"its parent {record['name']} shares its website ({site})"}
        return decided

    def event(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._decide("event", payload)

    def person(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._decide("person", payload)

    def parent(self, name_or_site: str) -> dict[str, Any]:
        """The actor a 'Parent organization' cell names, or why it cannot be linked."""
        raw = " ".join(str(name_or_site or "").split())
        if not raw:
            return {}
        host = same_record.site(raw) if ("." in raw and " " not in raw) else ""
        if host:
            # That website's own records: the whole host, so a university's units on
            # their own subdomains are not its parent (the one duplicate rule).
            rows = self._rows("SELECT o.record_id::text, o.name FROM organization o "
                              f"JOIN record r ON r.record_id = o.record_id WHERE {_NOT_MERGED} "
                              "AND r.deleted_at IS NULL AND lower(o.website) ~ %s LIMIT 3",
                              (rf"^(https?://)?(www\.)?{re.escape(host)}(:[0-9]+)?(/|$)",))
        else:
            rows = self._rows(
                "SELECT o.record_id::text, o.name FROM organization o "
                f"JOIN record r ON r.record_id = o.record_id WHERE {_NOT_MERGED} "
                "AND r.deleted_at IS NULL AND (lower(o.name) = lower(%s) OR EXISTS (SELECT 1 FROM "
                "unnest(COALESCE(o.other_names, ARRAY[]::text[])) a WHERE lower(a) = lower(%s))) "
                "LIMIT 3", (raw, raw))
        if len(rows) == 1:
            return {"actor_id": rows[0][0], "name": rows[0][1]}
        if len(rows) > 1:
            return {"error": f"Parent Organization '{raw}' matches several records in the Directory; "
                             "give its website instead."}
        return {"error": f"Parent Organization '{raw}' is not in the Directory yet. Add it first "
                         "(or in this file, then link it in Review), or leave it empty."}
