"""The Ecosystem Directory's buttons on the new database (8 Dec 2026).

Edit, Verify, Reject, Park, Remove from the Directory, Restore to the Directory,
Delete (kept 30 days) and Restore deleted. Each is one transaction that changes the
record and adds its ``decision``; change_log is written by the database itself
(migration 004) from who is set on the transaction.

Every button is a person's action, so each takes ``Who.person(...)`` and checks the
account's role. Each returns what the page needs to show the result.
"""
from __future__ import annotations

from psycopg import sql

from ._core import (Who, WriterError, NotAllowed, add_decision, change, clean_text,
                    lock_record, require_permission)

KEEP_DELETED_DAYS = 30                     # GHUS policy, 17 Nov 2026
DECIDED_TYPES = ("organization", "event", "person")    # Verify / Reject / Park
NEVER_EDITED = {"record_id", "record_type"}


def _result(record: dict, **extra) -> dict:
    return {"record_id": str(record["record_id"]), "record_type": record["record_type"],
            "name": record["name"], "status": record["status"], **extra}


def _set_status(cur, record_id, status: str) -> None:
    cur.execute("UPDATE directory.record SET status = %s WHERE record_id = %s", (status, record_id))


# ----------------------------------------------------------------------- Verify, Reject, Park
def _decide(conn, who: Who, record_id: str, *, status: str, action: str,
            reason: str | None = None, notes: str | None = None) -> dict:
    with change(conn, who) as cur:
        require_permission(cur, who, "review.decide")
        record = lock_record(cur, record_id)
        if record["record_type"] not in DECIDED_TYPES:
            raise WriterError("Only organizations, events and people are verified here.")
        if record["status"] == status:                 # nothing to change, nothing to record
            return _result(record, decision_id=None, previous_status=status, unchanged=True)
        _set_status(cur, record["record_id"], status)
        decision_id = add_decision(cur, record_id=record["record_id"], action=action, who=who,
                                   reason=reason, notes=notes)
    return _result({**record, "status": status}, decision_id=decision_id,
                   previous_status=record["status"])


def verify(conn, who: Who, record_id: str, *, notes: str | None = None) -> dict:
    return _decide(conn, who, record_id, status="Verified", action="Verify",
                   notes=clean_text(notes, 2000) or None)


def reject(conn, who: Who, record_id: str, *, reason: str) -> dict:
    reason = clean_text(reason)
    if not reason:
        raise WriterError("Give a reason to reject: it is kept with the record.")
    return _decide(conn, who, record_id, status="Rejected", action="Reject", reason=reason)


def park(conn, who: Who, record_id: str, *, reason: str | None = None) -> dict:
    return _decide(conn, who, record_id, status="Parked", action="Park",
                   reason=clean_text(reason) or None)


# ------------------------------------------------------- Remove from / Restore to the Directory
REMOVED_STATUS = "Rejected"                # the Directory's "Removed" view: Rejected + this decision


def remove_from_directory(conn, who: Who, record_id: str, *, reason: str) -> dict:
    reason = clean_text(reason)
    if not reason:
        raise WriterError("Give a reason: it is kept with the record.")
    with change(conn, who) as cur:
        require_permission(cur, who, "records.remove")
        record = lock_record(cur, record_id)
        if record["status"] == REMOVED_STATUS:
            raise WriterError("This record is already off the Directory.")
        _set_status(cur, record["record_id"], REMOVED_STATUS)
        decision_id = add_decision(cur, record_id=record["record_id"], who=who,
                                   action="Remove from directory", reason=reason)
    return _result({**record, "status": REMOVED_STATUS}, decision_id=decision_id,
                   previous_status=record["status"])


def restore_to_directory(conn, who: Who, record_id: str) -> dict:
    """Back to the status it had before it was removed (from change_log)."""
    with change(conn, who) as cur:
        require_permission(cur, who, "records.remove")
        record = lock_record(cur, record_id)
        if record["status"] != REMOVED_STATUS:
            raise WriterError("This record is on the Directory already.")
        cur.execute(
            """SELECT old_value #>> '{}' AS before FROM directory.change_log
                WHERE record_id = %s AND field_name = 'status' AND new_value = to_jsonb(%s::text)
                ORDER BY changed_at DESC, change_id DESC LIMIT 1""",
            (record["record_id"], REMOVED_STATUS))
        row = cur.fetchone()
        status = (row and row["before"]) or "Pending review"
        if status == REMOVED_STATUS:
            status = "Pending review"
        _set_status(cur, record["record_id"], status)
        decision_id = add_decision(cur, record_id=record["record_id"], who=who, action="Restore",
                                   notes="Back on the Directory")
    return _result({**record, "status": status}, decision_id=decision_id)


# --------------------------------------------------------------------------------------- Edit
def _editable_columns(cur, record_type: str) -> dict[str, str]:
    cur.execute(
        """SELECT column_name, data_type FROM information_schema.columns
            WHERE table_schema = 'directory' AND table_name = %s""", (record_type,))
    return {r["column_name"]: r["data_type"] for r in cur.fetchall()
            if r["column_name"] not in NEVER_EDITED}


def edit(conn, who: Who, record_id: str, changes: dict, *, notes: str | None = None) -> dict:
    """Change some fields of an organization, event, person or hub.

    Only the fields whose value really changes are written; the database logs each
    one in change_log. A field the record type does not have is refused."""
    if not isinstance(changes, dict) or not changes:
        raise WriterError("Nothing to save: no field was changed.")
    with change(conn, who) as cur:
        require_permission(cur, who, "records.edit")
        record = lock_record(cur, record_id)
        table = record["record_type"]
        columns = _editable_columns(cur, table)
        unknown = sorted(set(changes) - set(columns))
        if unknown:
            raise WriterError(f"A {table} has no field {', '.join(unknown)}.")
        if "name" in changes and not clean_text(str(changes["name"] or "")):
            raise WriterError("The name cannot be empty.")
        cur.execute(sql.SQL("SELECT {} FROM directory.{} WHERE record_id = %s").format(
            sql.SQL(", ").join(sql.Identifier(c) for c in changes), sql.Identifier(table)),
            (record["record_id"],))
        current = cur.fetchone() or {}
        # Compare after the database has read the new value in the column's own type.
        cur.execute(sql.SQL("SELECT {}").format(sql.SQL(", ").join(
            sql.SQL("CAST({} AS {}) AS {}").format(
                sql.Placeholder(), sql.SQL(_cast_type(cur, table, c)), sql.Identifier(c))
            for c in changes)), [_param(v) for v in changes.values()])
        wanted = cur.fetchone()
        changed = [c for c in changes if wanted[c] != current.get(c)]
        if not changed:
            return _result(record, changed=[], decision_id=None)
        cur.execute(sql.SQL("UPDATE directory.{} SET {} WHERE record_id = %s").format(
            sql.Identifier(table),
            sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in changed)),
            [_param(changes[c]) for c in changed] + [record["record_id"]])
        decision_id = add_decision(cur, record_id=record["record_id"], who=who, action="Edit",
                                   notes=clean_text(notes, 2000) or None,
                                   reason="Changed: " + ", ".join(changed))
        cur.execute("SELECT name FROM directory.record WHERE record_id = %s", (record["record_id"],))
        name = cur.fetchone()["name"]
    return _result({**record, "name": name}, changed=changed, decision_id=decision_id)


def _cast_type(cur, table: str, column: str) -> str:
    cur.execute(
        """SELECT format_type(a.atttypid, a.atttypmod) AS t FROM pg_attribute a
            WHERE a.attrelid = %s::regclass AND a.attname = %s""",
        (f"directory.{table}", column))
    return cur.fetchone()["t"]


def _param(value):
    from psycopg.types.json import Jsonb
    if isinstance(value, dict) or (isinstance(value, list) and any(isinstance(v, dict) for v in value)):
        return Jsonb(value)
    if isinstance(value, str) and not value.strip():
        return None                                    # an emptied field is empty, not ""
    return value


# ------------------------------------------------------------- Delete and Restore deleted
def delete(conn, who: Who, record_id: str, *, reason: str | None = None) -> dict:
    """Hidden at once, restorable for 30 days, then the purge job removes it.

    The decision keeps a copy of the record, its links and its sources."""
    with change(conn, who) as cur:
        require_permission(cur, who, "records.delete_permanent")
        record = lock_record(cur, record_id)
        rid = record["record_id"]
        cur.execute(sql.SQL(
            """SELECT jsonb_build_object(
                   'record', (SELECT to_jsonb(r) FROM directory.record r WHERE r.record_id = %(id)s),
                   'row', (SELECT to_jsonb(t) FROM directory.{} t WHERE t.record_id = %(id)s),
                   'relationships', COALESCE((SELECT jsonb_agg(to_jsonb(l)) FROM directory.relationship l
                                       WHERE l.from_record_id = %(id)s OR l.to_record_id = %(id)s), '[]'),
                   'sources', COALESCE((SELECT jsonb_agg(to_jsonb(s)) FROM directory.record_source s
                                       WHERE s.record_id = %(id)s), '[]')) AS snapshot""").format(
            sql.Identifier(record["record_type"])), {"id": rid})
        snapshot = cur.fetchone()["snapshot"]
        cur.execute(
            """UPDATE directory.record
                  SET deleted_at = now(), deleted_by = %s,
                      purge_after = now() + make_interval(days => %s)
                WHERE record_id = %s RETURNING purge_after""",
            (who.user_id, KEEP_DELETED_DAYS, rid))
        purge_after = cur.fetchone()["purge_after"]
        decision_id = add_decision(cur, record_id=rid, who=who, action="Delete",
                                   reason=clean_text(reason) or None, snapshot=snapshot)
    return _result(record, decision_id=decision_id, purge_after=purge_after.isoformat(),
                   keep_days=KEEP_DELETED_DAYS)


def restore_deleted(conn, who: Who, record_id: str) -> dict:
    """Bring a deleted record back before its purge date, as it was."""
    with change(conn, who) as cur:
        require_permission(cur, who, "records.delete_permanent")
        record = lock_record(cur, record_id, deleted=True)
        cur.execute("SELECT purge_after <= now() AS over FROM directory.record WHERE record_id = %s",
                    (record["record_id"],))
        if cur.fetchone()["over"]:                          # the promise made when it was deleted
            raise WriterError(f"The {KEEP_DELETED_DAYS} days are over: this record can no longer be restored.")
        cur.execute(
            """UPDATE directory.record SET deleted_at = NULL, deleted_by = NULL
                WHERE record_id = %s""", (record["record_id"],))
        decision_id = add_decision(cur, record_id=record["record_id"], who=who, action="Restore",
                                   notes="Restored after deletion")
    return _result(record, decision_id=decision_id)


__all__ = ["verify", "reject", "park", "remove_from_directory", "restore_to_directory",
           "edit", "delete", "restore_deleted", "KEEP_DELETED_DAYS", "NotAllowed"]
