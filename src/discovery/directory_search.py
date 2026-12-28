"""Organizations to update, on the new database (9 Dec 2026): the Monitor page's search.

The same answer as ``PostgresReviewSource.search_actors`` (the old tables), read from
``directory.record`` and ``directory.organization``. Read-only. Merged, deleted and
rejected records are never offered; ``updatable_only`` keeps to those with a website,
the only ones an update can read.
"""
from __future__ import annotations

from typing import Any

from psycopg.rows import dict_row

from src.db import get_readonly_connection

_SQL = """
WITH base AS (
  SELECT r.record_id::text AS actor_id, o.name, NULLIF(o.website, '') AS website,
         c.code AS actor_category, o.city, NULLIF(trim(o.state), '') AS state, r.status,
         ARRAY(SELECT upper(s.code) FROM directory.sector s
                WHERE s.name = o.primary_sector OR s.name = ANY(COALESCE(o.other_sectors, '{}')))
           AS sectors,
         o.funding_signal, o.recent_activity
    FROM directory.record r
    JOIN directory.organization o ON o.record_id = r.record_id
    LEFT JOIN directory.category c ON c.name = o.category
   WHERE r.record_type = 'organization' AND r.deleted_at IS NULL AND r.merged_into IS NULL
     AND r.status <> 'Rejected'
     AND (o.name ILIKE %(like)s OR COALESCE(o.website, '') ILIKE %(like)s
          OR array_to_string(COALESCE(o.other_names, '{}'), ' ') ILIKE %(like)s)
     AND (NOT %(updatable)s OR COALESCE(o.website, '') <> '')
     AND (%(category)s::text IS NULL OR c.code = %(category)s::text)
     AND (%(state)s::text IS NULL OR upper(trim(o.state)) = upper(%(state)s::text))
), matched AS (
  SELECT * FROM base WHERE %(sector)s::text IS NULL OR upper(%(sector)s::text) = ANY(sectors)
)
SELECT m.*, count(*) OVER () AS total,
       (SELECT max(l.changed_at) FROM directory.change_log l
         WHERE l.record_id = m.actor_id::uuid AND l.changed_by_agent IS NOT NULL) AS last_read,
       (SELECT max(u.finished_at) FROM directory.run u
          JOIN directory.request q ON q.request_id = u.request_id
         WHERE q.kind = 'Record check' AND q.scope->>'record_id' = m.actor_id
           AND u.status = 'Finished') AS last_checked
  FROM matched m
 ORDER BY (m.name ILIKE %(prefix)s) DESC, length(m.name), m.name
 LIMIT %(limit)s
"""


def search_organizations(query: str = "", *, sector: str | None = None,
                         category: str | None = None, state: str | None = None,
                         updatable_only: bool = True, limit: int = 12,
                         connect=get_readonly_connection) -> dict[str, Any]:
    needle = " ".join(str(query or "").split())
    if len(needle) < 2 and not (sector or category or state):
        return {"actors": [], "total": 0}
    params = {"like": f"%{needle}%" if needle else "%", "prefix": f"{needle}%" if needle else "%",
              "updatable": bool(updatable_only), "category": category or None,
              "state": state or None, "sector": sector or None, "limit": int(limit)}
    with connect() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(_SQL, params)
        rows = cur.fetchall()
    return {"total": int(rows[0]["total"]) if rows else 0, "actors": [
        {**{k: v for k, v in row.items() if k != "total"},
         "sectors": list(row["sectors"] or []),
         "last_read": str(row["last_read"])[:10] if row["last_read"] else None,
         "last_checked": str(row["last_checked"])[:10] if row["last_checked"] else None}
        for row in rows]}
