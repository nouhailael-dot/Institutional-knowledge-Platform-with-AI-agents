"""Dashboard reads on the new database (8 Dec 2026): what a person did in the Ecosystem
Directory, and spending.

Read only. Who is asking is their account id, never a typed name:

    activity  the records they added (record.created_by) and their decisions on records
              (decision.by_user_id: Verify, Edit, Park, Remove, Restore, Delete)
    spending  every AI call (decision 8, 8 Dec 2026), one row each in ``usage``: maps and
              their people searches and Ask today; Data Feed research, update requests and
              one-off checks once they write there. Nothing is estimated: a feature not
              connected yet is named as not counted, never filled in.
"""

from __future__ import annotations

from src.browse import _readonly

# What a decision did to a record, as the Dashboard words it.
DECISION_ACTIONS = {"Verify": "verified", "Edit": "updated", "Park": "parked",
                    "Remove from directory": "removed", "Restore": "restored",
                    "Delete": "deleted", "Reject": "rejected"}
PAGE_TYPE = {"organization": "actor", "event": "event", "person": "person", "hub": "hub"}

# usage.kind -> the feature named on the pages.
FEATURES = {"Explore and Map": "Explore and Map", "Ask": "Ask COMPASS",
            "Data Feed": "Data Feed research", "Update request": "Monitor and Update",
            "Record check": "One-off organization updates"}
# Features that spend money but do not write ``usage`` on the new database yet.
NOT_COUNTED_YET = ("Data Feed research", "Monitor and Update", "One-off organization updates")

_ACTIVITY_SQL = """
WITH acts AS (
  SELECT r.record_id, r.record_type, 'added' AS action, r.created_at AS decided_at
    FROM directory.record r
   WHERE r.created_by = %(me)s AND r.created_at >= now() - make_interval(days => %(days)s)
  UNION ALL
  SELECT d.record_id, r.record_type, d.action, d.decided_at
    FROM directory.decision d JOIN directory.record r ON r.record_id = d.record_id
   WHERE d.by_user_id = %(me)s AND d.decided_at >= now() - make_interval(days => %(days)s)
)
SELECT entity_id, record_type, action, decided_at, name FROM (
  -- One row per record: its latest action; added and verified in one save show as added.
  SELECT DISTINCT ON (a.record_id) a.record_id::text AS entity_id, a.record_type, a.action,
         a.decided_at, r.name
    FROM acts a JOIN directory.record r ON r.record_id = a.record_id
   WHERE r.record_type IN ('organization', 'event', 'person')
     -- A rejected record is shown nowhere (30 Nov 2026); a deleted one only under Pending Deletion.
     AND lower(r.status) <> 'rejected' AND r.deleted_at IS NULL AND r.merged_into IS NULL
   ORDER BY a.record_id, a.decided_at DESC, (a.action = 'added') DESC
) latest
 ORDER BY decided_at DESC
 LIMIT %(limit)s
"""

_MONTH_SQL = """
SELECT u.kind, count(*) AS calls, COALESCE(sum(u.cost_usd), 0) AS spent,
       count(*) FILTER (WHERE u.status IN ('pending', 'unknown')) AS unsettled
  FROM directory.usage u
 WHERE u.user_id = %(me)s
   AND u.occurred_at >= date_trunc('month', now())
 GROUP BY u.kind
"""

_BY_MONTH_SQL = """
SELECT to_char(date_trunc('month', u.occurred_at), 'YYYY-MM') AS month,
       COALESCE(a.full_name, 'not recorded') AS person, u.kind,
       count(*) AS calls, COALESCE(sum(u.cost_usd), 0) AS spent
  FROM directory.usage u LEFT JOIN directory.app_user a ON a.user_id = u.user_id
 GROUP BY 1, 2, 3
 ORDER BY 1 DESC, 5 DESC
"""


def directory_activity(user_id: str | None, *, days: int = 30, limit: int = 5) -> list[dict]:
    """The person's latest Directory contributions, newest first. Nobody signed in: none."""
    if not user_id:
        return []
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(_ACTIVITY_SQL, {"me": user_id, "days": int(days), "limit": int(limit)})
        rows = cur.fetchall()
    return [{"entity_type": PAGE_TYPE[t], "entity_id": rid,
             "action": DECISION_ACTIONS.get(action, action), "name": name,
             "decided_at": when.isoformat() if when else None}
            for rid, t, action, when, name in rows]


def my_spending(user_id: str | None) -> dict:
    """This month's spending of one person, from the 1st, by feature."""
    out = {"total_usd": 0.0, "by_feature": [], "not_counted": list(NOT_COUNTED_YET), "unsettled_calls": 0}
    if not user_id:
        return out
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(_MONTH_SQL, {"me": user_id})
        for kind, calls, spent, unsettled in cur.fetchall():
            out["by_feature"].append({"feature": FEATURES.get(kind, kind), "calls": int(calls),
                                      "spent_usd": round(float(spent), 4)})
            out["unsettled_calls"] += int(unsettled)
    out["total_usd"] = round(sum(f["spent_usd"] for f in out["by_feature"]), 4)
    return out


def spending_by_month() -> list[dict]:
    """Every month's spending, by person and feature. For the admin; months are never reset."""
    months: dict[str, dict] = {}
    with _readonly() as conn, conn.cursor() as cur:
        cur.execute(_BY_MONTH_SQL)
        for month, person, kind, calls, spent in cur.fetchall():
            entry = months.setdefault(month, {"month": month, "spent_usd": 0.0, "calls": 0, "by": []})
            entry["spent_usd"] = round(entry["spent_usd"] + float(spent), 4)
            entry["calls"] += int(calls)
            entry["by"].append({"person": person, "feature": FEATURES.get(kind, kind),
                                "calls": int(calls), "spent_usd": round(float(spent), 4)})
    return list(months.values())
