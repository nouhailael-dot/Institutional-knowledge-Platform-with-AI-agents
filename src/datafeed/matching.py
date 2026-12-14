"""Find what a Data Feed record may already be, on the map. Read-only.

    existing  - the same record - Review is offered "Same as existing"
    possible  - maybe the same: Review decides
    new       - nothing close (another edition of an event is new too)

Since 8 Dec 2026 the answer comes from the one duplicate rule
(``src.same_record``, the backend's ``agents.common.same_record``), the rule
Explore and Map, Monitor and Update and the final check before storing all use.
A match only suggests; Review decides identity, and the backend's admission
routes every record through the same rule again. Parent organisations are
resolved here to an actor already on the map, or the row says why not.
"""

from __future__ import annotations

import re
from typing import Any

from src import same_record

_KIND_OF = {same_record.SAME: "existing", same_record.POSSIBLE: "possible"}


class Matcher:
    """One read-only connection; ``conn.execute(sql, params).fetchall()``."""

    def __init__(self, conn):
        self.conn = conn
        # V2 final name, or its pre-cutover name on an older copy.
        columns = {r[0] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
            "AND table_name = 'actor'").fetchall()}
        self.alt = "alt_names" if "alt_names" in columns else "alternate_names"
        # Records waiting for permanent deletion (migration 710), when the table exists.
        self.deletions = bool(conn.execute(
            "SELECT to_regclass('compass.deleted_record') IS NOT NULL").fetchall()[0][0])

    def flag(self, record_type: str, match: dict[str, Any]) -> dict[str, Any]:
        """A match to a record waiting for permanent deletion is kept, and says so
        (GHUS, 24 Nov 2026): who deleted it, when, and when it goes for good, so the
        reviewer knows before anything is sent."""
        if not self.deletions or match.get("kind") not in ("existing", "possible") or not match.get("entity_id"):
            return match
        rows = self._rows(
            "SELECT d.deleted_at::date::text, d.purge_after::date::text, p.full_name "
            "FROM compass.deleted_record d LEFT JOIN compass.user_profile p ON p.user_id = d.deleted_by "
            "WHERE d.entity_type = %s AND d.entity_id = %s::uuid "
            "AND d.restored_at IS NULL AND d.purged_at IS NULL", (record_type, match["entity_id"]))
        if rows:
            deleted_at, purge_after, who = rows[0]
            match = {**match, "pending_deletion": {"deleted_at": deleted_at, "purge_after": purge_after,
                                                   "deleted_by": who or "someone"}}
        return match

    def _rows(self, sql: str, params: tuple) -> list[tuple]:
        return list(self.conn.execute(sql, params).fetchall())

    # ---------------------------------------------------------------- the Directory, once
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
        # As the backend's final check reads them: live records, never aggregates.
        rows = self._rows(
            "SELECT a.actor_id::text, a.name, a.website, COALESCE(to_jsonb(a)->'alt_names', "
            "to_jsonb(a)->'alternate_names', '[]'::jsonb), COALESCE(to_jsonb(a)->>'state_code', ''), "
            "COALESCE(to_jsonb(a)->>'country', '') FROM actor a WHERE a.merged_into_actor_id IS NULL "
            "AND COALESCE(to_jsonb(a)->>'actor_category', to_jsonb(a)->>'actor_type', '') "
            "<> 'aggregate'", ())
        return [{"id": r[0], "name": r[1], "website": r[2], "alternate_names": r[3],
                 "state_code": r[4], "country": r[5]} for r in rows]

    def _load_event(self) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT e.event_id::text, e.name, to_jsonb(e)->>'start_date', e.next_date::text, "
            "to_jsonb(e)->>'end_date', to_jsonb(e)->>'website' FROM event e", ())
        return [{"id": r[0], "name": r[1], "start_date": r[2] or r[3], "end_date": r[4],
                 "website": r[5]} for r in rows]

    def _load_person(self) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT p.person_id::text, p.full_name, p.linkedin_url, a.actor_id::text, a.name "
            "FROM person p LEFT JOIN actor_person ap ON ap.person_id = p.person_id "
            "AND ap.is_current IS NOT FALSE LEFT JOIN actor a ON a.actor_id = ap.actor_id", ())
        people: dict[str, dict[str, Any]] = {}
        for person_id, name, linkedin, actor_id, organization in rows:
            person = people.setdefault(person_id, {"id": person_id, "name": name,
                                                   "linkedin_url": linkedin, "affiliations": [],
                                                   "affiliation_actor_ids": []})
            if organization:
                person["affiliations"].append(organization)
            if actor_id:
                person["affiliation_actor_ids"].append(actor_id)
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
        return self._decide("actor", payload)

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
            rows = self._rows("SELECT actor_id::text, name FROM actor WHERE merged_into_actor_id "
                              "IS NULL AND lower(website) ~ %s LIMIT 3",
                              (rf"^(https?://)?(www\.)?{re.escape(host)}(:[0-9]+)?(/|$)",))
        else:
            rows = self._rows(
                f"SELECT actor_id::text, name FROM actor WHERE merged_into_actor_id IS NULL AND "
                f"(lower(name) = lower(%s) OR EXISTS (SELECT 1 FROM unnest(COALESCE({self.alt}, "
                f"ARRAY[]::text[])) a WHERE lower(a) = lower(%s))) LIMIT 3", (raw, raw))
        if len(rows) == 1:
            return {"actor_id": rows[0][0], "name": rows[0][1]}
        if len(rows) > 1:
            return {"error": f"Parent Organization '{raw}' matches several records in the Directory; "
                             "give its website instead."}
        return {"error": f"Parent Organization '{raw}' is not in the Directory yet. Add it first "
                         "(or in this file, then link it in Review), or leave it empty."}
