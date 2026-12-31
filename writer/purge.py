"""Removing a deleted record for good, 30 days after it was deleted (31 Dec 2026).

GHUS policy (17 Nov 2026): a deleted record is hidden at once and can be restored for 30 days;
then a scheduled job removes it. This is that job on the new database; it is part of the writer
because nothing else may remove a record (AGENTS.md rule 1). The database itself refuses to
remove a record that is not deleted or whose 30 days are not over (migration 004).

What goes     the record, its organization, event, person or hub row, its links to other
              records, its sources and its text for Ask. A card still waiting in Review about
              it is withdrawn; a card that thought another record might be a duplicate of it
              becomes an ordinary new record again.
What stays    who created, changed, verified and deleted it, and when; for an organization,
              event or hub also the copy taken when it was deleted (decided 4 Dec 2026); the
              runs that found it and their costs; and one line in audit about the removal.
A person      nothing personal stays. Their values are blanked wherever the platform kept them:
              the copy, the change log, the reasons and notes, the Review cards and the run
              results saved as them, the notifications about them, and the sources only they
              used. History then says that a person was deleted, by whom and when, never who
              the person was.
Not touched   a saved map (with the pages it read) or an uploaded file that named the record:
              they are somebody's own work. A person who was only ever a card in Review was
              never a record, so was never deleted.

One record, one transaction. Safe to run again at any time: a record restored meanwhile, not
due yet or already gone is left alone, one failure never stops the others, and two servers never
run it at once. A dry run does exactly the same work and undoes it, so its report is exact.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from typing import Callable, Iterator
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb

from ._core import Who, change

LABEL = "Scheduled cleanup"
LOCK_KEY = 710_030                    # the live platform's job uses the same: never both at once
PAGE_TYPE = {"organization": "actor", "event": "event", "person": "person", "hub": "hub"}
ERASED = {"erased": True, "record_type": "person"}
NOT_READY = ("Migration 020 is not applied to this database: nothing can be removed for good yet. "
             "Deleted records stay hidden.")
# Every link the database holds to a record, and that this job deals with it. A table added later
# that points at records stops the job instead of being missed.
HANDLED_LINKS = {
    ("organization", "record_id"), ("event", "record_id"), ("person", "record_id"), ("hub", "record_id"),
    ("relationship", "from_record_id"), ("relationship", "to_record_id"), ("record_source", "record_id"),
    ("search_doc", "record_id"), ("record", "merged_into")}


def not_ready(cur) -> str | None:
    """Why nothing can be removed on this database, or None."""
    cur.execute("SELECT to_regprocedure('directory.person_being_erased(uuid)') IS NOT NULL AS applied")
    if not cur.fetchone()["applied"]:
        return NOT_READY
    cur.execute("""
        SELECT c.relname, a.attname FROM pg_constraint k
          JOIN pg_class c ON c.oid = k.conrelid
          JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1]
         WHERE k.contype = 'f' AND k.confrelid = 'directory.record'::regclass""")
    unknown = sorted(f"{r['relname']}.{r['attname']}" for r in cur.fetchall()
                     if (r["relname"], r["attname"]) not in HANDLED_LINKS)
    if unknown:
        return f"Links to records this job does not know yet: {', '.join(unknown)}. Nothing was removed."
    return None


def due(cur, limit: int = 200) -> list[str]:
    """The records whose 30 days are over, the longest overdue first."""
    cur.execute("SELECT record_id::text AS id FROM directory.record WHERE deleted_at IS NOT NULL "
                "AND purge_after <= now() ORDER BY purge_after, record_id LIMIT %s", (limit,))
    return [r["id"] for r in cur.fetchall()]


@contextmanager
def _undone_unless(conn: psycopg.Connection, live: bool) -> Iterator[None]:
    with conn.transaction(force_rollback=not live):
        yield


def remove(conn: psycopg.Connection, record_id: str, *, live: bool = False) -> dict:
    """Remove one deleted record for good, or (dry, the default) do it and undo it."""
    record_id = str(UUID(str(record_id)))
    with _undone_unless(conn, live), change(conn, Who.named_agent(LABEL)) as cur:
        cur.execute("SELECT r.*, coalesce(r.purge_after <= now(), false) AS over, "
                    "coalesce(u.full_name, u.email) AS deleted_by_name FROM directory.record r "
                    "LEFT JOIN directory.app_user u ON u.user_id = r.deleted_by "
                    "WHERE r.record_id = %s FOR UPDATE OF r", (record_id,))
        record = cur.fetchone()
        if record is None:
            return {"entity_id": record_id, "outcome": "already_removed"}
        person = record["record_type"] == "person"
        said = {"entity_type": PAGE_TYPE[record["record_type"]], "entity_id": record_id,
                **({} if person else {"name": record["name"]})}
        if record["deleted_at"] is None:
            return {**said, "outcome": "restored"}
        if not record["over"]:
            return {**said, "outcome": "not_due", "purge_after": record["purge_after"].isoformat()}
        cur.execute("SELECT count(*) AS n FROM directory.record WHERE merged_into = %s", (record_id,))
        merged = cur.fetchone()["n"]
        if merged:
            return {**said, "outcome": "blocked", "reason": f"{merged} other record(s) were merged into it."}

        rows: Counter = Counter()

        def do(label: str, query: str, *params) -> list[dict]:
            cur.execute(query, params)
            rows[label] += max(cur.rowcount, 0)
            return cur.fetchall() if cur.description else []

        _review_cards(do, record_id)
        if person:
            _person_results(do, record_id, record["name"])
        do("links", "DELETE FROM directory.relationship WHERE from_record_id = %s OR to_record_id = %s",
           record_id, record_id)
        sources = [r["source_id"] for r in do(
            "sources", "DELETE FROM directory.record_source WHERE record_id = %s RETURNING source_id", record_id)]
        do("text for Ask", "DELETE FROM directory.search_doc WHERE record_id = %s", record_id)
        do(record["record_type"], f"DELETE FROM directory.{record['record_type']} WHERE record_id = %s", record_id)
        do("record", "DELETE FROM directory.record WHERE record_id = %s", record_id)
        if person:
            _person_history(cur, do, record_id, sources)
        kept = {"entity_type": said["entity_type"], "entity_id": record_id,
                **({} if person else {"record_name": record["name"]}), "deleted_at": record["deleted_at"],
                "deleted_by": record["deleted_by_name"], "removed": {k: n for k, n in rows.items() if n}}
        cur.execute("INSERT INTO directory.audit (user_label, action, detail) VALUES (%s, 'cleanup.removed', %s)",
                    (LABEL, Jsonb(kept, dumps=_dumps)))
        return {**said, "outcome": "removed" if live else "would_remove", "rows": kept["removed"]}


def _dumps(value) -> str:
    import json
    return json.dumps(value, default=str)


# The records a Proposal card names (a link, a hub membership).
_NAMED_BY_CARD = "(payload->>'from_record_id', payload->>'to_record_id', payload->>'hub_record_id')"


def _review_cards(do, record_id: str) -> None:
    """Cards about the record: a waiting one is withdrawn, a decided one is history. A waiting
    candidate that might have been the same as it is simply new now."""
    do("cards made new again", """
        UPDATE directory.review_item SET kind = 'New record', other_record_id = NULL, payload = payload - 'reason'
         WHERE other_record_id = %s AND kind = 'Possible duplicate' AND status IN ('Waiting', 'Parked')""", record_id)
    closed = do("cards withdrawn", f"""
        UPDATE directory.review_item SET status = 'Withdrawn', decided_at = now()
         WHERE status IN ('Waiting', 'Parked') AND (record_id = %s OR other_record_id = %s OR %s IN {_NAMED_BY_CARD})
        RETURNING run_item_id""", record_id, record_id, record_id)
    do("run results withdrawn", "UPDATE directory.run_item SET outcome = 'Withdrawn', "
       "outcome_note = 'Its record was removed for good.' WHERE run_item_id = ANY(%s) "
       "AND outcome = 'Waiting in Review'", [r["run_item_id"] for r in closed if r["run_item_id"]])


def _person_results(do, record_id: str, name: str) -> None:
    """What the runs and Review kept about a person: the cards about them or that added them, and
    the results saved as them or that the platform itself recognized as them (its note says so)."""
    erased = Jsonb(ERASED)
    cards = [r["review_item_id"] for r in do("cards blanked", f"""
        UPDATE directory.review_item SET payload = %s, current_value = NULL, proposed_value = NULL, source_id = NULL
         WHERE record_id = %s OR %s IN {_NAMED_BY_CARD}
            OR review_item_id IN (SELECT d.review_item_id FROM directory.decision d WHERE d.record_id = %s)
        RETURNING review_item_id""", erased, record_id, record_id, record_id)]
    # Somebody else's card that was compared with them: only the sentence that named them goes.
    do("cards that named them", "UPDATE directory.review_item SET payload = payload - 'reason' "
       "WHERE other_record_id = %s AND payload ? 'reason'", record_id)
    do("run results blanked", """
        UPDATE directory.run_item i SET why_matched = NULL, outcome_note = NULL,
               -- an import still says which row of the file it was
               payload = %s || jsonb_strip_nulls(jsonb_build_object('row_number', i.payload->'row_number'))
         WHERE i.saved_record_id = %s
            OR i.run_item_id IN (SELECT run_item_id FROM directory.review_item WHERE review_item_id = ANY(%s))
            OR (i.record_type = 'person' AND (
                    strpos(i.outcome_note, 'Already in the Directory as ' || %s || ' (') = 1
                 OR strpos(i.outcome_note, 'It matches ' || %s || ', deleted by ') = 1))""",
       erased, record_id, cards, name, name)
    # "A person you brought in was rejected. Reason: ..." (backend/app.py names the record in the key)
    do("notifications", """
        DELETE FROM directory.notification WHERE strpos(dedupe_key, %s) > 0 OR dedupe_key IN (
            SELECT 'deleted:' || d.decision_id FROM directory.decision d WHERE d.record_id = %s)""",
       record_id, record_id)


def _person_history(cur, do, record_id: str, sources: list) -> None:
    """Their history, once the record is gone: who did what and when, without the values (020).
    Then the pages only they were read from, whose address or title may name them."""
    cur.execute("SELECT set_config('directory.erasing_person', %s, true)", (record_id,))
    cur.execute("SELECT DISTINCT source_id FROM directory.change_log WHERE record_id = %s AND source_id IS NOT NULL",
                (record_id,))
    sources = {*sources, *(r["source_id"] for r in cur.fetchall())}
    do("change log blanked", "UPDATE directory.change_log SET old_value = NULL, new_value = NULL, source_id = NULL "
       "WHERE record_id = %s", record_id)
    do("decisions blanked", "UPDATE directory.decision SET reason = NULL, notes = NULL, "
       "snapshot = CASE WHEN snapshot IS NULL THEN NULL ELSE %s END WHERE record_id = %s", Jsonb(ERASED), record_id)
    cur.execute("SELECT set_config('directory.erasing_person', '', true)")
    do("their own pages", """
        DELETE FROM directory.source s WHERE s.source_id = ANY(%s)
           AND NOT EXISTS (SELECT 1 FROM directory.record_source x WHERE x.source_id = s.source_id)
           AND NOT EXISTS (SELECT 1 FROM directory.relationship x WHERE x.source_id = s.source_id)
           AND NOT EXISTS (SELECT 1 FROM directory.change_log x WHERE x.source_id = s.source_id)
           AND NOT EXISTS (SELECT 1 FROM directory.review_item x WHERE x.source_id = s.source_id)""", list(sources))


def run(connect: Callable[[], psycopg.Connection], *, live: bool = False, limit: int = 200,
        expect: int | None = None) -> dict:
    """Remove (or, dry, try and undo) everything that is due. ``connect`` opens a connection in
    autocommit. ``expect`` refuses unless exactly that many records are due."""
    from psycopg.rows import dict_row
    with connect() as guard, connect() as conn:
        # Held by a transaction, so it also holds through a transaction pooler.
        with guard.transaction(), guard.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT pg_try_advisory_xact_lock(%s) AS got", (LOCK_KEY,))
            if not cur.fetchone()["got"]:
                return {"live": live, "due": 0, "skipped": "Another cleanup is running.", "outcomes": {}, "results": []}
            reason = not_ready(cur)
            if reason:
                return {"live": live, "due": 0, "error": reason, "outcomes": {}, "results": []}
            ids = due(cur, limit)
            if expect is not None and len(ids) != expect:
                return {"live": live, "due": len(ids), "outcomes": {}, "results": [],
                        "error": f"{len(ids)} record(s) are due, {expect} expected. Nothing was removed."}
            results = []
            for record_id in ids:
                try:
                    results.append(remove(conn, record_id, live=live))
                except Exception as exc:  # noqa: BLE001 - one record never stops the others
                    # The kind of error only: the database's text can quote the record's values.
                    results.append({"entity_id": record_id, "outcome": "error", "reason": type(exc).__name__})
    return {"live": live, "due": len(ids), "outcomes": dict(Counter(r["outcome"] for r in results)),
            "results": results}
