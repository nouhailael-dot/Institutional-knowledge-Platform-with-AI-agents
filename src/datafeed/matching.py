"""Find what a Data Feed record may already be, on the map. Read-only.

    existing  - the same record: same website domain, or the same name (or one
                of its other names) - Review is offered "Same as existing"
    possible  - a close name (and, for events, a close date): Review decides
    new       - nothing close

A match only suggests; Review decides identity, and the backend's admission
routes every record through entity resolution again. Reads the new database's
record, organization, event, person and relationship tables (4 Dec 2026). Parent organisations are
resolved here to an actor already on the map, or the row says why not.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from rapidfuzz import fuzz

POSSIBLE_SCORE = 90
EVENT_DAYS = 7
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


def _first_token(name: str) -> str:
    words = [w for w in core_name(name).split() if len(w) > 2]
    return words[0] if words else core_name(name)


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

    # ---------------------------------------------------------------- actors
    # 8 Dec 2026: units of one university share its main domain (soils.ifas.ufl.edu,
    # swfrec.ifas.ufl.edu), so a shared main domain no longer makes two organizations
    # the same one. In order:
    #   1 same name (or other name), same state or one state missing  -> existing
    #   3 the same address (host and path), not a blog or news page      -> existing
    #   2 same name, different states                                     -> possible
    #   4 same main domain, different name, the other is the card's parent -> new, with
    #     "unit_of" naming that record so the save links it
    #   5 same main domain, different name                                -> possible
    #   7 a name at least 90% similar                                     -> possible
    #   8 nothing close                                                   -> new
    # A blog, news or press address (6) never counts as the organization's website.
    def actor(self, payload: dict[str, Any]) -> dict[str, Any]:
        names = [payload.get("name"), *(payload.get("alternate_names") or [])]
        wanted = {core_name(n) for n in names if core_name(n)}
        state = (payload.get("state_code") or payload.get("state") or "").strip().upper()[:2]
        parents = {core_name(p) for p in [*(payload.get("parents") or []), payload.get("parent_name")]
                   if core_name(p)}
        token = _first_token(payload.get("name"))
        # 9 Dec 2026: the same name always comes first, then the names closest in length,
        # so a common first word ("University") can never push it past the limit.
        typed = [" ".join(str(n).split()).casefold() for n in names if str(n or "").strip()]
        candidates = self._rows(
            "SELECT o.record_id::text, o.name, r.status, COALESCE(o.other_names, ARRAY[]::text[]), "
            f"o.state FROM organization o JOIN record r ON r.record_id = o.record_id "
            f"WHERE {_NOT_MERGED} AND (o.name ILIKE %s OR lower(o.name) = ANY(%s) OR "
            "EXISTS (SELECT 1 FROM unnest(COALESCE(o.other_names, ARRAY[]::text[])) a "
            "WHERE a ILIKE %s OR lower(a) = ANY(%s))) "
            "ORDER BY (lower(o.name) = ANY(%s)) DESC, abs(length(o.name) - %s), o.name LIMIT 200",
            (f"%{token}%", typed, f"%{token}%", typed, typed,
             len(str(payload.get("name") or "")))) if token else []
        same_name = [r for r in candidates
                     if wanted & {core_name(r[1]), *(core_name(a) for a in r[3])}]
        same_state = [r for r in same_name if not state or not r[4] or r[4].strip().upper() == state]
        if same_state:                                                          # 1
            return self._found("existing", same_state[0], 0.97, "same name", same_state)
        address = site_address(payload.get("website"))
        site = domain(payload.get("website")) if address else ""
        on_domain = self._rows(
            "SELECT o.record_id::text, o.name, r.status, o.website, "
            "COALESCE(o.other_names, ARRAY[]::text[]) FROM organization o "
            f"JOIN record r ON r.record_id = o.record_id WHERE {_NOT_MERGED} "
            "AND (lower(o.website_domain) = %s OR lower(o.website) LIKE %s OR lower(o.website) "
            "LIKE %s) ORDER BY o.name LIMIT 50", (site, f"%//{site}%", f"%.{site}%")) if site else []
        on_domain = [r for r in on_domain if site_address(r[3])]        # 6, on their side too
        exact = [r for r in on_domain if site_address(r[3]) == address]
        if exact:                                                               # 3
            return self._found("existing", exact[0], 1.0, f"same website ({address})", exact)
        if same_name:                                                           # 2
            return self._found("possible", same_name[0], 0.9,
                               f"same name, different state ({same_name[0][4]})", same_name)
        if on_domain:
            parent = [r for r in on_domain
                      if parents & {core_name(r[1]), *(core_name(a) for a in r[4])}]
            if parent:                                                          # 4
                return {"kind": "new", "unit_of": {"entity_id": parent[0][0], "name": parent[0][1]},
                        "reason": f"its parent {parent[0][1]} shares its website ({site})"}
            return self._found("possible", on_domain[0], 0.9,                   # 5
                               f"same main website ({site}), different name", on_domain)
        own = core_name(payload.get("name"))
        scored = sorted(((max([fuzz.token_sort_ratio(own, core_name(r[1])),
                               *(fuzz.token_sort_ratio(own, core_name(a)) for a in r[3])]), r)
                         for r in candidates), key=lambda item: item[0], reverse=True)
        close = [r for score, r in scored if score >= POSSIBLE_SCORE]
        if close:                                                               # 7
            return self._found("possible", close[0], round(scored[0][0] / 100, 3),
                               "similar name", close)
        return {"kind": "new"}                                                  # 8

    def parent(self, name_or_site: str) -> dict[str, Any]:
        """The actor a 'Parent organization' cell names, or why it cannot be linked."""
        raw = " ".join(str(name_or_site or "").split())
        if not raw:
            return {}
        site = domain(raw) if ("." in raw and " " not in raw) else ""
        if site:
            rows = self._rows("SELECT o.record_id::text, o.name FROM organization o "
                              f"JOIN record r ON r.record_id = o.record_id WHERE {_NOT_MERGED} "
                              "AND r.deleted_at IS NULL AND (lower(o.website_domain) = %s OR "
                              "lower(o.website) LIKE %s OR lower(o.website) LIKE %s) LIMIT 3",
                              (site, f"%//{site}%", f"%.{site}%"))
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

    # ---------------------------------------------------------------- events
    def event(self, payload: dict[str, Any]) -> dict[str, Any]:
        name, start = core_name(payload.get("name")), payload.get("start_date")
        token = _first_token(payload.get("name"))
        if not token:
            return {"kind": "new"}
        typed = " ".join(str(payload.get("name") or "").split()).casefold()
        rows = self._rows(
            "SELECT e.record_id::text, e.name, e.start_date::text FROM event e "
            f"JOIN record r ON r.record_id = e.record_id WHERE {_NOT_MERGED} "
            "AND (e.name ILIKE %s OR lower(e.name) = %s) "
            "ORDER BY (lower(e.name) = %s) DESC, abs(length(e.name) - %s), e.name LIMIT 200",
            (f"%{token}%", typed, typed, len(typed)))
        best: tuple[float, tuple] | None = None
        for row in rows:
            same_day = bool(start and row[2] and row[2][:10] == start)
            if core_name(row[1]) == name and same_day:
                return self._found("existing", row, 1.0, "same name and start date", [row])
            score = fuzz.token_sort_ratio(name, core_name(row[1]))
            near = (start and row[2] and abs((date.fromisoformat(row[2][:10])
                                              - date.fromisoformat(start)).days) <= EVENT_DAYS)
            if score >= POSSIBLE_SCORE and (near or not row[2] or not start) and \
                    (best is None or score > best[0]):
                best = (score, row)
        if best:
            return self._found("possible", best[1], round(best[0] / 100, 3),
                               "similar name, close date", [best[1]])
        return {"kind": "new"}

    # ---------------------------------------------------------------- people
    def person(self, payload: dict[str, Any]) -> dict[str, Any]:
        name = norm(payload.get("name"))
        if not name:
            return {"kind": "new"}
        rows = self._rows(
            "SELECT p.record_id::text, p.full_name, concat_ws('; ', p.organization, "
            "(SELECT string_agg(o.name, '; ') FROM relationship m "
            "JOIN organization o ON o.record_id = m.to_record_id "
            "WHERE m.from_record_id = p.record_id AND m.type = 'affiliated with')) "
            f"FROM person p JOIN record r ON r.record_id = p.record_id WHERE {_NOT_MERGED} "
            "AND lower(p.full_name) = lower(%s) LIMIT 5",
            (" ".join(str(payload.get("name") or "").split()),))
        affiliation = core_name(payload.get("affiliation"))
        for row in rows:
            if affiliation and affiliation in {core_name(a) for a in row[2].split("; ")}:
                return self._found("existing", row, 1.0, "same name and organization", rows)
        if rows:
            return self._found("possible", rows[0], 0.9, "same name, organization not confirmed",
                               rows)
        return {"kind": "new"}

    @staticmethod
    def _found(kind, row, score, why, rows) -> dict[str, Any]:
        return {"kind": kind, "entity_id": row[0], "name": row[1], "score": score,
                "reason": why, "others": [{"entity_id": r[0], "name": r[1]} for r in rows[1:3]]}
