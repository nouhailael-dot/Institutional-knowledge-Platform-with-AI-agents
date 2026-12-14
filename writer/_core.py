"""What every change through the writer shares: who makes it, one transaction, the checks.

Who made a change is set on the transaction (``SET LOCAL directory.user_id`` or
``directory.agent``), so the safety rules of migration 004 write it into change_log
field by field. The writer never writes change_log itself.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator
from uuid import UUID

import psycopg
from psycopg.rows import dict_row


class WriterError(Exception):
    """A change the writer refused; the message can be shown to the person as it is."""


class NotFound(WriterError):
    pass


class NotAllowed(WriterError):
    pass


@dataclass(frozen=True)
class Who:
    """A person (their account id) or an agent or script (its name). Never both."""

    user_id: str | None = None
    agent: str | None = None

    def __post_init__(self):
        if bool(self.user_id) == bool(self.agent):
            raise ValueError("A change is made by one account or one agent.")
        if self.user_id:
            UUID(str(self.user_id))                   # refuses anything that is not an id

    @classmethod
    def person(cls, user_id: str) -> "Who":
        return cls(user_id=str(user_id))

    @classmethod
    def named_agent(cls, name: str) -> "Who":
        return cls(agent=" ".join(str(name).split()))


@contextmanager
def change(conn: psycopg.Connection, who: Who, *, run_id: str | None = None,
           source_id: str | None = None) -> Iterator[psycopg.Cursor]:
    """One transaction for one change, with who made it set for the safety rules.

    Everything inside is saved together or not at all."""
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        values = [str(v) if v else "" for v in (who.user_id, who.agent, run_id, source_id)]
        cur.execute("SELECT set_config('directory.user_id', %s, true), "
                    "set_config('directory.agent', %s, true), "
                    "set_config('directory.run_id', %s, true), "
                    "set_config('directory.source_id', %s, true)", values)   # one round trip
        yield cur


def require_permission(cur, who: Who, permission: str) -> dict:
    """The person's account, if it is active and its role allows ``permission``."""
    if not who.user_id:
        raise NotAllowed("Only a person can do this, not an agent.")
    cur.execute(
        """SELECT u.user_id, u.full_name, u.email, u.status, u.role, r.permissions
             FROM directory.app_user u JOIN directory.role r ON r.code = u.role
            WHERE u.user_id = %s""", (who.user_id,))
    account = cur.fetchone()
    if account is None:
        raise NotAllowed("This account is not set up in COMPASS.")
    if account["status"] != "Active":
        raise NotAllowed(f"This account is {account['status'].lower()}.")
    if permission not in (account["permissions"] or []):
        raise NotAllowed(f"The {account['role']} role cannot do this ({permission}).")
    return account


def lock_record(cur, record_id: str, *, deleted: bool | None = False) -> dict:
    """The record, locked until the change is saved.

    ``deleted``: False refuses a deleted record, True requires one, None takes either.
    A record merged into another is always refused: the change belongs on the other one."""
    try:
        record_id = str(UUID(str(record_id)))
    except ValueError as exc:
        raise NotFound("Unknown record.") from exc
    cur.execute("SELECT * FROM directory.record WHERE record_id = %s FOR UPDATE", (record_id,))
    record = cur.fetchone()
    if record is None:
        raise NotFound("Unknown record.")
    if record["merged_into"]:
        raise WriterError("This record was merged into another one; change that one instead.")
    if deleted is False and record["deleted_at"]:
        raise WriterError("This record was deleted. Restore it first.")
    if deleted is True and not record["deleted_at"]:
        raise WriterError("This record is not deleted.")
    return record


def add_decision(cur, *, record_id: str, action: str, who: Who, reason: str | None = None,
                 notes: str | None = None, snapshot=None, review_item_id: str | None = None) -> str:
    from psycopg.types.json import Jsonb
    cur.execute(
        """INSERT INTO directory.decision
               (record_id, review_item_id, action, by_user_id, reason, notes, snapshot)
           VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING decision_id""",
        (record_id, review_item_id, action, who.user_id, reason or None, notes or None,
         Jsonb(snapshot) if snapshot is not None else None))
    return str(cur.fetchone()["decision_id"])


# Washington DC belongs to no state; it is the district DC (migration 017, 14 Dec 2026). A
# value naming it is passed on as "DC": the database saves the state DC, city "Washington, DC".
_DC = {"dc", "washingtondc", "districtofcolumbia", "washingtondistrictofcolumbia"}


def washington_dc(value) -> bool:
    """True for DC, D.C., Washington DC, Washington, D.C. or District of Columbia."""
    return re.sub(r"[^a-z]", "", str(value or "").lower()) in _DC


def clean_text(value: str | None, limit: int = 500) -> str:
    return " ".join((value or "").split())[:limit]
