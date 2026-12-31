"""The Ecosystem Directory's buttons, from the page to the writer (new database, 8 Dec 2026).

The page keeps its field names (actor_type, alt_names, thematic_focus...); this module
turns them into the new database's columns, opens the connection, names who is acting
and turns what the database refuses into a sentence. Every write itself is
``writer.directory``: nothing here writes a table (AGENTS.md rule 1).
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src.db import get_connection
from src.identity import current_user_id
from writer import NotAllowed, NotFound, Who, WriterError, washington_dc
from writer import directory as buttons

# The page's tab -> the new database's record type.
KINDS = {"actors": "organization", "events": "event", "people": "person", "hubs": "hub"}
# The record type -> the word the page and the old routes use.
PAGE_TYPE = {"organization": "actor", "event": "event", "person": "person", "hub": "hub"}

# Page field -> (column, how the value is stored).
#   text: as typed; list: separated by ";" (as the page shows lists) or, when there is
#   no ";", by ","; names: separated by ";" only (organization names hold commas);
#   json: free text kept in a json column; state: a state's name or code -> its code;
#   region, frequency, access: only the values on their list (CHOICES).
PAGE_FIELDS = {
    "organization": {
        "name": ("name", "text"), "alt_names": ("other_names", "list"),
        "actor_type": ("category", "text"), "category_type": ("category_type", "text"),
        "website": ("website", "text"), "city": ("city", "text"), "state": ("state", "state"),
        "country_raw": ("country", "country"), "region": ("region", "region"),
        "description": ("description", "text"),
        # A sector on the list only, chosen from the dropdown (sectors document 2.7, 11 Dec 2026).
        "primary_sector": ("primary_sector", "sector"),
        "primary_technical_focus": ("technical_focus", "text"),
        "technical_approach": ("technical_approach", "text"),
        "current_activities": ("current_activities", "json"),
        "funding_summary": ("funding_summary", "text"), "ghus_notes": ("ghus_notes", "text"),
    },
    "hub": {
        "name": ("name", "text"), "official_websites": ("official_websites", "list"),
        "primary_city": ("city", "text"), "state": ("state", "state"), "country": ("country", "country"),
        **{f: (f, "text") for f in (
            "description", "strategic_value_summary", "core_topic_strengths",
            "programs_and_labs_narrative", "talent_narrative", "research_infrastructure_narrative",
            "industry_integration_narrative", "international_engagement_narrative",
            "funding_summary", "constraints_summary")},
    },
    "event": {
        "name": ("name", "text"), "website": ("website", "text"),
        "start_date": ("start_date", "text"), "end_date": ("end_date", "text"),
        "recurring_pattern": ("frequency", "frequency"), "access_type": ("access_type", "access"),
        "description": ("description", "text"), "thematic_focus": ("topics", "list"),
        "expected_attendance": ("attendance", "json"), "sponsoring_orgs": ("sponsors", "names"),
        "ghus_notes": ("ghus_notes", "text"),                     # migration 015
        "sectors": ("sectors", "sectors"),
    },
    "person": {"name": ("full_name", "text"), "title": ("title", "text"),
               "ghus_notes": ("ghus_notes", "text"),              # migration 015
               "sectors": ("sectors", "sectors")},
}
# A category field's column type -> how its typed text is stored (16 Dec 2026).
HOW_BY_TYPE = {"text": "text", "varchar": "text", "_text": "list", "jsonb": "json",
               "int2": "number", "int4": "number", "int8": "number", "numeric": "number",
               "bool": "yes_no", "date": "text"}
# Fields the page shows that the new tables keep differently: refused with a reason.
NOT_EDITABLE_HERE = {
    ("event", "location"): "Location is now venue, city and state; it can't be edited here yet.",
}


# The values a field may take (the field definitions, migration 001). "Not Found" on the
# page's Frequency list means nothing is known: saved as empty.
CHOICES = {
    "frequency": ("One-time", "Annual", "Every two years", "Twice a year", "Quarterly",
                  "Monthly", "Irregular"),
    "access": ("Open registration", "Members only", "Invitation only", "Paid", "Free"),
}
LABELS = {"frequency": "Frequency", "access": "Access", "region": "Region"}


_COUNTRIES = {"usa": "United States", "us": "United States", "u.s.": "United States",
              "u.s.a.": "United States", "united states of america": "United States",
              "uk": "United Kingdom", "u.k.": "United Kingdom"}


def full_country(value: str | None) -> str | None:
    """The country written in full, as the new tables require ("United States", never USA)."""
    text = " ".join(str(value or "").split())
    return _COUNTRIES.get(text.casefold(), text) or None


class NoAccount(WriterError):
    """The action needs a signed-in individual account."""


def acting() -> Who:
    user_id = current_user_id()
    if not user_id:
        raise NoAccount("This needs your own account: sign in so the change carries your name.")
    return Who.person(user_id)


def _run(action, *args, **kwargs):
    """One button: open, call the writer, close; the database's refusals as sentences."""
    who = acting()
    try:
        with get_connection() as conn:
            return action(conn, who, *args, **kwargs)
    except psycopg.errors.ForeignKeyViolation as exc:
        raise WriterError("A value is not on its list (a state, category or sector): "
                          "pick one from the list.") from exc
    except psycopg.errors.CheckViolation as exc:
        raise WriterError("A value is not one of the allowed ones.") from exc
    except (psycopg.errors.InvalidDatetimeFormat, psycopg.errors.DatetimeFieldOverflow) as exc:
        raise WriterError("A date is not a real date (use YYYY-MM-DD).") from exc
    except psycopg.errors.DataException as exc:
        raise WriterError("A value has the wrong form (a number, a date or a list).") from exc


# --------------------------------------------------------------------------------- Edit
def _state_code(cur, value: str) -> str | None:
    value = " ".join(str(value or "").split())
    if not value:
        return None
    if washington_dc(value):
        return "DC"                       # Washington DC: state DC, city "Washington, DC" (migration 017)
    cur.execute("SELECT state_code FROM directory.state WHERE state_code = upper(%s) "
                "OR lower(name) = lower(%s) LIMIT 1", (value, value))
    row = cur.fetchone()
    if row is None:
        raise WriterError(f"Unknown US state: {value}.")
    return row["state_code"]


def _items(value, *, commas: bool) -> list[str]:
    if isinstance(value, list):
        items = [str(v) for v in value]
    else:
        text = str(value or "")
        items = text.split(";") if ";" in text or not commas else text.split(",")
    return [" ".join(v.split()) for v in items if v.strip()]


def _one_of(how: str, value: str, allowed) -> str:
    match = {a.lower(): a for a in allowed}.get(value.lower())
    if match is None:
        raise WriterError(f"{LABELS[how]} must be one of: {', '.join(allowed)}.")
    return match


def _sector(cur, value) -> str | None:
    """A sector on the list (approved), whatever its case; empty means no sector."""
    text = " ".join(str(value or "").split())
    if not text:
        return None
    cur.execute("SELECT name FROM directory.sector WHERE lower(name) = lower(%s) "
                "AND coalesce(to_jsonb(sector) ->> 'status', 'Approved') = 'Approved'", (text,))
    row = cur.fetchone()
    if row is None:
        raise WriterError(f"{text} is not on the sector list.")
    return row["name"]


def _value(cur, how: str, value):
    if how == "sector":
        return _sector(cur, value)
    if how == "sectors":
        return [s for s in (_sector(cur, v) for v in _items(value, commas=True)) if s] or None
    if how in ("list", "names"):
        return _items(value, commas=how == "list") or None
    if how == "frequency":
        text = " ".join(str(value or "").split())
        if not text or text.lower() == "not found":
            return None
        return _one_of(how, text, CHOICES[how])
    if how == "access":
        return [_one_of(how, v, CHOICES[how]) for v in _items(value, commas=True)] or None
    if how == "region":
        text = " ".join(str(value or "").split())
        if not text:
            return None
        cur.execute("SELECT DISTINCT region FROM directory.state WHERE region IS NOT NULL ORDER BY 1")
        return _one_of(how, text, [r["region"] for r in cur.fetchall()])
    if how == "json":
        text = " ".join(str(value or "").split())
        return Jsonb(text) if text else None
    if how == "number":
        text = str(value or "").strip().replace(",", "")
        if not text:
            return None
        try:
            return int(text) if text.isdigit() else float(text)
        except ValueError:
            raise WriterError(f"“{value}” is not a number.") from None
    if how == "yes_no":
        text = str(value or "").strip().casefold()
        if not text:
            return None
        if text not in ("yes", "no", "true", "false"):
            raise WriterError("Answer Yes or No.")
        return text in ("yes", "true")
    if how == "state":
        return _state_code(cur, value)
    if how == "country":
        return full_country(value)
    return value


def columns_for(cur, record_type: str, changes: dict, ghus_notes: str | None,
                current: dict | None = None) -> dict:
    """The page's changes as the new table's columns. ``current``: the record's row, so an
    edited json field keeps its form (``org_fields.edited_value``)."""
    wanted = dict(changes or {})
    if ghus_notes is not None:
        wanted["ghus_notes"] = ghus_notes
    fields = dict(PAGE_FIELDS[record_type])
    if record_type == "organization" and any(k not in fields for k in wanted):
        # A category's own fields (16 Dec 2026), by their column, stored by its type.
        from src.org_fields import every_category_column, organization_columns

        kinds = organization_columns(cur)
        fields.update({c: (c, HOW_BY_TYPE.get(kinds[c], "text"))
                       for c in every_category_column(kinds)})
    out = {}
    for key, value in wanted.items():
        if (record_type, key) in NOT_EDITABLE_HERE:
            raise WriterError(NOT_EDITABLE_HERE[(record_type, key)])
        if key not in fields:
            raise WriterError(f"{key.replace('_', ' ').capitalize()} can't be edited here.")
        column, how = fields[key]
        if how == "json" and record_type == "organization":
            from src.org_fields import edited_value

            shaped = edited_value(column, value, (current or {}).get(column))
            out[column] = Jsonb(shaped) if shaped is not None else None
            continue
        out[column] = _value(cur, how, value)
    if record_type == "organization" and "state" in out:
        # The region follows the state, never typed in (field definitions; 14 Dec 2026).
        # No state: no region. Washington DC's region (Mid-Atlantic) comes from its state DC.
        region = None
        if out["state"]:
            cur.execute("SELECT region FROM directory.state WHERE state_code = %s", (out["state"],))
            row = cur.fetchone()
            region = row["region"] if row else None
        out["region"] = region
    return out


def _edit(conn, who, record_id, record_type, changes, ghus_notes):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT record_type FROM directory.record WHERE record_id = %s",
                    (_uuid(record_id),))
        row = cur.fetchone()
        if row is None or row["record_type"] != record_type:
            raise NotFound("Unknown record.")
        current = None
        if record_type == "organization":
            cur.execute("SELECT * FROM directory.organization WHERE record_id = %s", (_uuid(record_id),))
            current = cur.fetchone()
        columns = columns_for(cur, record_type, changes, ghus_notes, current)
    conn.commit()                                  # end the read before the writer's change
    result = buttons.edit(conn, who, record_id, columns)
    if record_type == "organization" and {"city", "state"} & set(columns):
        # What the database made of the place (a region from the state; the state DC for a
        # city in Washington DC, migration 017), so the page shows it at once (14 Dec 2026).
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT o.city, o.state, s.name AS state_name, o.region "
                        "FROM directory.organization o LEFT JOIN directory.state s ON s.state_code = o.state "
                        "WHERE o.record_id = %s", (_uuid(record_id),))
            row = cur.fetchone()
        conn.commit()
        if row:
            result = {**result, "saved": {"city": row["city"], "state": row["state_name"] or row["state"],
                                          "region": row["region"]}}
    return result


def edit(kind: str, record_id: str, changes: dict, ghus_notes: str | None) -> dict:
    out = _run(_edit, record_id, KINDS[kind], changes, ghus_notes)
    return {**out, "status": "applied" if out["changed"] else "unchanged"}


def _uuid(value) -> str:
    from uuid import UUID
    try:
        return str(UUID(str(value)))
    except ValueError as exc:
        raise NotFound("Unknown record.") from exc


# ------------------------------------------------------------------- Verify / Reject
def verify(record_id: str, *, verified: bool, reason: str = "") -> dict:
    out = (_run(buttons.verify, record_id) if verified
           else _run(buttons.reject, record_id, reason=reason))
    return {**out, "status": "unchanged" if out.get("unchanged") else "applied",
            "current_status": "verified" if verified else "rejected"}


def park(record_id: str, reason: str = "") -> dict:
    """Park from the Directory (14 Dec 2026): kept for a later decision, through the writer."""
    out = _run(buttons.park, record_id, reason=reason or None)
    return {**out, "status": "unchanged" if out.get("unchanged") else "applied", "current_status": "parked"}


# --------------------------------------------------------------- Remove / Restore
def remove(record_id: str, reason: str) -> dict:
    return {**_run(buttons.remove_from_directory, record_id, reason=reason), "status": "applied"}


def restore(record_id: str) -> dict:
    return {**_run(buttons.restore_to_directory, record_id), "status": "applied"}


# ------------------------------------------------------- Delete / Pending Deletion
def delete(kind: str, record_id: str, reason: str) -> dict:
    def _delete(conn, who, rid, reason):
        with conn.cursor() as cur:
            cur.execute("SELECT record_type FROM directory.record WHERE record_id = %s", (_uuid(rid),))
            row = cur.fetchone()
        conn.commit()
        if row is None or row[0] != KINDS[kind]:
            raise NotFound("Unknown record.")
        return buttons.delete(conn, who, rid, reason=reason)
    out = _run(_delete, record_id, reason)
    return {**out, "status": "applied", "deletion_id": out["decision_id"]}


_DETAILS = ("website", "city", "country", "description", "title", "event_type", "venue",
            "start_date", "state")


def deletions(user_id: str) -> list[dict]:
    """This person's deleted records still waiting to be removed for good (Pending Deletion)."""
    sql = """
        SELECT DISTINCT ON (r.record_id)
               d.decision_id, r.record_id, r.record_type, r.name, d.reason, r.deleted_at,
               r.purge_after, u.full_name AS deleted_by, d.snapshot,
               CASE WHEN o.status = 'Deactivated' THEN NULL ELSE o.full_name END AS owner
          FROM directory.record r
          JOIN directory.decision d ON d.record_id = r.record_id AND d.action = 'Delete'
          LEFT JOIN directory.app_user u ON u.user_id = r.deleted_by
          LEFT JOIN directory.app_user o ON o.user_id = r.owner_user_id
         WHERE r.deleted_at IS NOT NULL AND r.deleted_by = %s
         ORDER BY r.record_id, d.decided_at DESC"""
    now = datetime.now(timezone.utc)
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, (user_id,))
        rows = cur.fetchall()
    out = []
    for r in sorted(rows, key=lambda r: r["deleted_at"], reverse=True):
        row = (r["snapshot"] or {}).get("row") or {}
        person = r["record_type"] == "person"
        out.append({
            "deletion_id": str(r["decision_id"]), "entity_type": PAGE_TYPE[r["record_type"]],
            "entity_id": str(r["record_id"]), "name": None if person else r["name"],
            "reason": r["reason"], "deleted_at": r["deleted_at"].isoformat(),
            "purge_after": r["purge_after"].isoformat() if r["purge_after"] else None,
            "deleted_by": r["deleted_by"],
            "days_remaining": max(0, (r["purge_after"] - now).days) if r["purge_after"] else None,
            "owner": r["owner"],
            "details": {k: (v.isoformat() if isinstance(v, date) else v)
                        for k in _DETAILS if (v := row.get(k))},
            "links": {},
        })
    return out


def restore_deleted(deletion_id: str) -> dict:
    def _restore(conn, who, deletion_id):
        with conn.cursor() as cur:
            cur.execute("SELECT record_id FROM directory.decision WHERE decision_id = %s "
                        "AND action = 'Delete'", (_uuid(deletion_id),))
            row = cur.fetchone()
        conn.commit()
        if row is None:
            raise NotFound("Unknown deletion.")
        return buttons.restore_deleted(conn, who, str(row[0]))
    out = _run(_restore, deletion_id)
    return {**out, "status": "applied", "entity_type": PAGE_TYPE[out["record_type"]],
            "entity_id": out["record_id"]}


def http_status(error: WriterError) -> int:
    if isinstance(error, NoAccount):
        return 409
    if isinstance(error, NotFound):
        return 404
    if isinstance(error, NotAllowed):
        return 403
    return 422
