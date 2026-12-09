"""One row in the new database's ``usage`` table per AI call that is not part of a run
(Ask today), so every spending page reads one place (decision 8, 8 Dec 2026).

Maps write their calls themselves (src/map_agent/pg_run_store.py). ``usage`` is a
platform table, not a record table: AGENTS.md rule 1's writer is not involved.
Recording never fails the answer it follows.
"""
from __future__ import annotations

import json
import logging

from psycopg.types.json import Jsonb

logger = logging.getLogger(__name__)


def on_new_database() -> bool:
    from src.db import DATABASE_SCHEMA
    return DATABASE_SCHEMA == "directory"


def record(kind: str, *, user_id: str | None, cost_usd: float | None, cost_basis: str,
           input_tokens: int | None = None, output_tokens: int | None = None,
           detail: dict | None = None, reference: str | None = None, model: str | None = None) -> bool:
    try:
        from src.db import get_connection
        with get_connection() as conn:
            conn.execute(
                "INSERT INTO directory.usage (user_id, kind, trigger, reference, input_tokens, "
                "output_tokens, cost_usd, cost_basis, detail, status, model) "
                "VALUES (%s, %s, 'Manual', %s, %s, %s, %s, %s, %s, %s, %s)",
                (user_id, kind, reference, input_tokens, output_tokens, cost_usd or 0,
                 cost_basis, Jsonb(detail or {}, dumps=lambda v: json.dumps(v, default=str)),
                 "complete" if cost_usd is not None else "unknown", model))
        return True
    except Exception:  # noqa: BLE001 - spending is recorded, never blocks the answer
        logger.exception("Could not record a %s call in usage", kind)
        return False
