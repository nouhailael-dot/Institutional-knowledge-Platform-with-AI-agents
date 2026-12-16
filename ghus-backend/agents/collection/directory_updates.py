"""Organization updates on the new database (schema ``directory``, 9 Dec 2026).

The same three steps as ``actor_updates``, with the same arguments and answers, so the
Monitor page is unchanged:

    plan   which fields would be read, and why the others are not. Free; writes nothing.
    check  read the organization's pages once, within its cost cap, and compare each
           field. Writes no database row: the findings wait in a file for 24 hours.
    apply  write what the check found, through the writer (``writer.agent``), as the
           Updating agent:
             - an empty field is filled, with the page that states it as its source;
             - a field that holds something else is never changed: the new value waits
               in Review Results as a "New value" card for the person to choose;
             - a confirmed value gets the page as one more source.
           The check is recorded as a "Record check" request with its run and run_item;
           every card names them, and whose check it was.

What is read is the agents' research, unchanged: the update reader with the approved
field definitions (``update_reader.DefinitionsUpdateReader``), the plan rules
(``actor_updates.plan_fields``) and the comparison (``actor_updates.classify``). Only
where a value is read from and written to is new: the organization's own row, its
change log (who set a field, and when) and its sources.

Deep Pull (9 Dec 2026) reads as on the old platform (``deep_pull_reader``) and writes nothing
when it reads: its result waits at the end of the organization's profile in Review until a
person verifies, edits or rejects it as one record. The new database has no column for the
Deep items, so a verified Deep Pull is kept with its run - the run_item's payload holds each
box, its value, its page and who verified it - and Review shows the latest verified boxes.
Only a Verified organization gets one, as before.

Update requests (10 Dec 2026): several organizations or a group, once or on a schedule, are
saved as "Update request" rows (``directory_request_store``) and planned organization by
organization with the same rules (``choose_organizations``).

Proposals beyond the fields (10 Dec 2026, ``directory_proposals``): the organizations its
checked values name (a link card when exactly one is in the Directory), a Category Type for an
organization with none (a New value card), and its hubs reassessed (a hub membership card for
a sector it has no hub in). Each waits in Review; none is written here.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from agents.collection import actor_updates as au
from agents.collection import directory_proposals as dp

ROOT = au.ROOT
REPO = ROOT.parent
RUNS_DIR = ROOT / "agents" / "runs" / "directory-updates"
AGENT = "Updating agent"
KIND = "Record check"
# A field the check found a value for, by what apply does with it.
FILL = "new"
CARD = frozenset({"proposed", "changed", "conflict", "protected", "additional"})
CONFIRM = "corroborated"
LOCATION = ("city", "state", "country")
NOT_YET = {
    "deep_unverified": ("A Deep Pull runs on organizations GHUS has verified. Verify this one "
                        "in Review first; the Deep Pull is offered afterwards."),
    "deep_hubs": "A Deep Pull reads its items only; hub membership is checked by a Light update.",
}
# Where a verified Deep Pull is kept on the new database, said wherever it is verified.
DEEP_KEPT = ("The new database has no field for Deep Pull items yet, so a verified Deep Pull "
             "is kept with its run (each item, its value and its page) and shown in Review "
             "until a field is added.")
COUNTRIES = {"us": "United States", "usa": "United States", "u.s.": "United States",
             "u.s.a.": "United States", "united states of america": "United States",
             "uk": "United Kingdom"}


def _repo_on_path() -> None:
    """The writer (and its column map, ``writer.boxes``) live at the repository root."""
    if str(REPO) not in sys.path:
        sys.path.append(str(REPO))          # last: the backend's own ``src`` keeps winning


def connect(url: str | None = None):
    import psycopg
    from psycopg.rows import dict_row

    raw = str(url or os.environ.get("DATABASE_URL") or "").replace("postgresql+psycopg://",
                                                                    "postgresql://")
    if not raw:
        raise au.ActorUpdateError("DATABASE_URL is not set.")
    return psycopg.connect(raw, row_factory=dict_row, autocommit=True)


# ------------------------------------------------------------------ the columns

def column_of(box: str) -> str | None:
    """The organization column a reader box is kept in on the new database
    (``writer.boxes.column_of``, shared with Explore and Map's save)."""
    _repo_on_path()
    from writer.boxes import column_of as shared

    return shared(box)


# 16 Dec 2026 (GHUS): every approved field of the organization's category that the new
# database stores is read, not the short Light Pull list. Current Activities is the one
# list of projects for every category (approved definition), so the old per-category
# project boxes read into it, and a research centre's research focus is its Technical
# Focus (``writer.boxes.READ_AS``).
EVERY_ORGANIZATION = ("current_activities", "primary_technical_focus", "technical_approach",
                      "alternate_names", "additional_sectors")
_repo_on_path()
from writer.boxes import READ_AS  # noqa: E402 - the repository root is on the path now


def read_fields(category: str | None) -> list[str]:
    """The boxes an organization of this category is read for on the new database.

    16 Dec 2026 (Nouhaila): the list comes from GHUS's agreed fields file
    (``writer.boxes.agreed_boxes``), the same list Explore and Map asks, not a list in
    code: every agreed field of its category read from pages, the address as "location"
    first. Before, the file gave only the wording, so Description and Parent Organization
    were never asked and five old boxes with no field were read and dropped."""
    from writer.boxes import agreed_boxes

    boxes = [b["box"] for b in agreed_boxes(category)]
    return (["location"] if "location" in boxes else []) + [b for b in boxes if b != "location"]


def category_read_fields(category: str | None) -> list[str]:
    """The boxes of read_fields that belong to this category only."""
    from writer.boxes import agreed_boxes

    return [b["box"] for b in agreed_boxes(category) if not b["common"]]


def sector_names(cur) -> tuple[str, ...]:
    """GHUS's approved sectors, by name: Other Sectors is chosen from these only."""
    cur.execute("SELECT name FROM directory.sector WHERE status = 'Approved' ORDER BY name")
    return tuple(row["name"] for row in cur.fetchall())


def sector_choice(value, primary: str | None, allowed) -> tuple[list[str] | None, list[dict]]:
    """Other Sectors as the reader gave them (16 Dec 2026, GHUS): GHUS's sectors by their
    listed names, and new sectors it suggests, each with its one-line definition. Returns
    (the names for the column, never the primary sector, at most two; the new ones as
    {name, definition}). A new sector is written only once a person approves it in Review,
    which adds it to the list; one without a definition is dropped."""
    from writer.save import sector_key

    by = {sector_key(s): s for s in allowed}
    names, new = [], []
    for item in value or ():
        if isinstance(item, dict):
            name, definition = str(item.get("name") or "").strip(), str(item.get("definition") or "").strip()
        else:
            name, definition = str(item or "").strip(), ""
        if not name:
            continue
        known = by.get(sector_key(name))
        if known:
            if known != primary and known not in names:
                names.append(known)
        elif definition and name not in names:
            names.append(" ".join(name.split()))
            new.append({"name": names[-1], "definition": " ".join(definition.split())})
    names = names[:2]
    return names or None, [n for n in new if n["name"] in names]


def new_sector_note(new_sectors) -> str:
    """What a Review card says about the sectors it suggests."""
    return " ".join(f"New sector suggested: {n['name']}, {n['definition'].rstrip('.')}."
                    for n in new_sectors) + " Approving adds it to GHUS's sector list."


def fit_sectors(names, primary: str | None, allowed) -> list[str] | None:
    """Other Sectors as the database takes them: approved names, never the primary
    sector, at most two."""
    by = {str(s).casefold(): s for s in allowed}
    out = []
    for name in names or ():
        found = by.get(str(name or "").strip().casefold())
        if found and found != primary and found not in out:
            out.append(found)
    return out[:2] or None


def column_kinds(cur) -> dict[str, str]:
    cur.execute("SELECT column_name, udt_name FROM information_schema.columns "
                "WHERE table_schema = 'directory' AND table_name = 'organization'")
    return {r["column_name"]: r["udt_name"] for r in cur.fetchall()}


def load_organization(cur, record_id: str) -> dict | None:
    try:
        record_id = str(uuid.UUID(str(record_id)))
    except ValueError:
        return None
    cur.execute(
        "SELECT o.*, r.record_id::text AS record_id, r.status, r.deleted_at, r.merged_into, "
        "c.code AS category_code FROM directory.record r "
        "JOIN directory.organization o ON o.record_id = r.record_id "
        "LEFT JOIN directory.category c ON c.name = o.category "
        "WHERE r.record_id = %s AND r.record_type = 'organization'", (record_id,))
    return cur.fetchone()


def summary_of(org: dict) -> dict:
    """The organization as the page shows it (the old ``actor`` keys)."""
    return {"actor_id": org["record_id"], "name": org["name"], "website": org.get("website"),
            "actor_category": org.get("category_code"), "category_type": org.get("category_type"),
            "city": org.get("city"), "state": (org.get("state") or "").strip() or None,
            "country": org.get("country"), "status": org.get("status")}


def sectors_of(cur, org: dict) -> list[dict]:
    names = [n for n in [org.get("primary_sector"), *(org.get("other_sectors") or [])] if n]
    if not names:
        return []
    cur.execute("SELECT code, name FROM directory.sector WHERE name = ANY(%s)", (names,))
    found = {r["name"]: r for r in cur.fetchall()}
    return [{"code": found[n]["code"], "name": n,
             "source": "primary sector" if n == org.get("primary_sector") else "other sector"}
            for n in names if n in found]


def sector_by_code(cur, code: str | None) -> dict | None:
    if not code:
        return None
    cur.execute("SELECT code, name FROM directory.sector WHERE upper(code) = upper(%s)", (code,))
    row = cur.fetchone()
    return {"code": row["code"], "name": row["name"], "source": "chosen"} if row else None


def _value(org: dict, box: str):
    if box == "location":
        parts = {c: (str(org.get(c) or "").strip() or None) for c in LOCATION}
        return parts if parts["city"] or parts["state"] else None
    column = column_of(box)
    value = org.get(column) if column else None
    return None if value in (None, "", [], {}) else value


def current_values(cur, org: dict, boxes) -> dict[str, dict]:
    """What the record holds now for each box, in the form ``classify`` compares: the
    value, when it was last set and by whom (a person's value is GHUS's), and its page."""
    out = {}
    for box in boxes:
        value = _value(org, box)
        if value is None:
            continue
        fields = list(LOCATION) if box == "location" else [column_of(box)]
        cur.execute(
            "SELECT l.changed_at, l.changed_by_user_id, s.url FROM directory.change_log l "
            "LEFT JOIN directory.source s ON s.source_id = l.source_id "
            "WHERE l.record_id = %s AND l.field_name = ANY(%s) "
            "ORDER BY l.changed_at DESC LIMIT 1", (org["record_id"], fields))
        last = cur.fetchone() or {}
        cur.execute(
            "SELECT s.url FROM directory.record_source rs JOIN directory.source s USING (source_id) "
            "WHERE rs.record_id = %s AND rs.field_name = ANY(%s) AND s.url IS NOT NULL "
            "ORDER BY rs.created_at DESC LIMIT 1", (org["record_id"], fields))
        page = cur.fetchone() or {}
        out[box] = {"collection_state": "found", "fact_value": value, "confidence": None,
                    "retrieved_at": last.get("changed_at"),
                    "creator_class": "ghus_human" if last.get("changed_by_user_id") else "agent",
                    "source_url": page.get("url") or last.get("url")}
    return out


def deep_current(cur, record_id: str) -> dict[str, dict]:
    """Each Deep box as last verified for this organization (a Deep Pull reads a few boxes
    at a time, so the newest verified run that holds the box wins)."""
    cur.execute(
        "SELECT i.payload->'deep_pull' AS boxes, u.finished_at "
        + _CHECKS.replace("WHERE", "JOIN directory.run_item i ON i.run_id = u.run_id WHERE")
        + "AND q.scope->>'record_id' = %s AND q.scope->>'depth' = 'deep' "
          "AND i.payload ? 'deep_pull' AND u.status = 'Finished' "
          "ORDER BY u.finished_at DESC", (KIND, record_id))
    out: dict[str, dict] = {}
    for row in cur.fetchall():
        for box, fact in (row["boxes"] or {}).items():
            if box in out or not isinstance(fact, dict):
                continue
            out[box] = {"collection_state": fact.get("collection_state") or "not_found",
                        "fact_value": fact.get("value"), "confidence": fact.get("confidence"),
                        "retrieved_at": row["finished_at"], "source_url": fact.get("source_url"),
                        "creator_class": ("ghus_human" if fact.get("origin") == "ghus_manual"
                                          else "agent")}
    return out


# ------------------------------------------------------------------ past checks

_CHECKS = ("FROM directory.run u JOIN directory.request q ON q.request_id = u.request_id "
           "WHERE q.kind = %s ")


def last_tried(cur, record_id: str) -> dict[str, list[str]]:
    cur.execute("SELECT u.state->'tried' AS tried " + _CHECKS +
                "AND q.scope->>'record_id' = %s AND u.state ? 'tried' "
                "ORDER BY u.started_at DESC LIMIT 1", (KIND, record_id))
    row = cur.fetchone()
    return row["tried"] if row and isinstance(row["tried"], dict) else {}


def last_update(cur, record_id: str) -> dict | None:
    cur.execute("SELECT u.finished_at, u.status, u.cost_usd " + _CHECKS +
                "AND q.scope->>'record_id' = %s AND u.status = 'Finished' "
                "ORDER BY u.finished_at DESC NULLS LAST LIMIT 1", (KIND, record_id))
    row = cur.fetchone()
    if row is None:
        return None
    return {"finished_at": str(row["finished_at"] or "")[:19], "status": "succeeded",
            "spent_usd": float(row["cost_usd"] or 0)}


def cost_estimate(cur, limits: dict, *, runs_dir: Path = RUNS_DIR) -> dict:
    """The cap, and what past checks really cost (never invented: no history, no figure)."""
    cur.execute("SELECT u.cost_usd " + _CHECKS + "AND u.cost_usd > 0 "
                "ORDER BY u.started_at DESC LIMIT 50", (KIND,))
    spent = [float(r["cost_usd"]) for r in cur.fetchall()]
    for path in sorted(Path(runs_dir).glob("*.json"))[-50:] if Path(runs_dir).is_dir() else ():
        try:
            check = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not check.get("applied_run_id") and float(check.get("cost_usd") or 0) > 0:
            spent.append(float(check["cost_usd"]))
    cap = float(limits["max_usd_per_actor"])
    if not spent:
        return {"cap_usd": cap, "runs": 0, "low_usd": None, "typical_usd": None, "high_usd": None,
                "basis": f"No update has run yet, so there is no history; it can never "
                         f"cost more than the ${cap:.2f} cap."}
    return {"cap_usd": cap, "runs": len(spent), "low_usd": round(min(spent), 4),
            "typical_usd": round(statistics.median(spent), 4), "high_usd": round(max(spent), 4),
            "basis": f"From the last {len(spent)} organization update read(s); capped at ${cap:.2f}."}


# ------------------------------------------------------------------ plan

def plan_update(cur, *, actor_id: str, topic_code: str | None = None, scope: str = "general",
                depth: str = "light", fields=(), categories=(), focus: str = "",
                config: dict | None = None, today: datetime | None = None,
                runs_dir: Path = RUNS_DIR) -> dict:
    """What an update would do. Free: no page is read and nothing is written."""
    if depth not in au.DEPTHS:
        raise au.ActorUpdateError(f"Unknown depth {depth!r}.")
    if scope not in au.SCOPES:
        raise au.ActorUpdateError(f"Unknown update scope {scope!r}.")
    unknown = [c for c in categories or () if c not in au.CATEGORY_CHOICES]
    if unknown:
        raise au.ActorUpdateError(f"Unknown change category: {', '.join(unknown)}.")
    limits = au.settings(config)
    today = today or datetime.now(UTC)
    org = load_organization(cur, actor_id)
    if org is None:
        return {"ok": False, "error": "No organization with that id."}
    actor = summary_of(org)
    topics = sectors_of(cur, org)
    chosen = sector_by_code(cur, topic_code)
    if topic_code and chosen is None:
        return {"ok": False, "actor": actor, "error": f"No sector with code {topic_code}."}
    if scope == "topic" and chosen is None:
        return {"ok": False, "actor": actor, "needs_topic": True,
                "error": "A topic update needs the sector to update it for."}
    # On the new database a field is not kept per sector: the sector only steers which
    # topic page is read. An organization with no sector is still updated.
    topic = chosen or (topics[0] if topics else None)
    base = {"actor": actor, "topics": [{"code": t["code"], "name": t["name"]} for t in topics],
            "scope": scope, "depth": depth, "categories": list(categories or ()),
            "focus": focus.strip()[:200], "last_update": last_update(cur, org["record_id"])}
    if org.get("merged_into") or org.get("deleted_at"):
        return {**base, "ok": False, "error": "This organization was merged or deleted, so it is "
                                              "not updated."}
    if not str(org.get("website") or "").strip():
        return {**base, "ok": False,
                "error": "This organization has no website on record, so there are no pages "
                         "of its own to read. Add the website in Review first."}
    deep = ({"permitted": True, "reason": None} if org.get("status") == "Verified"
            else {"permitted": False, "reason": NOT_YET["deep_unverified"]})
    if depth == "deep":
        return _deep_plan(cur, {**base, "topic": topic, "deep": deep}, org, fields=fields,
                          limits=limits, runs_dir=runs_dir)
    every = read_fields(org.get("category_code"))
    schema = [b for b in every if b == "location" or column_of(b)]
    no_field = [{"field": b, "reason": "The new database has no field for it, so it is not read."}
                for b in every if b not in schema]
    current = current_values(cur, org, schema)
    to_read, skipped = au.plan_fields(
        scope, schema, current, fields=fields, categories=categories,
        category_fields=category_read_fields(org.get("category_code")),
        today=today, limits=limits, tried=last_tried(cur, org["record_id"]))
    from agents.collection.site_access import BLOCKED_SITES, BlockedSites

    held = BlockedSites(BLOCKED_SITES).blocked(org["website"])
    searches = int(limits["fallback_web_searches"])
    access = {
        "blocked": ({"plain": held["plain"], "since": held["first_seen"][:10],
                     "retry_after": held["retry_after"][:10]} if held else None),
        "fallback": (
            "If its own website refuses the agent, it reads its parent organisation's official "
            "pages that name it (free)"
            + (f", then at most {searches} web search (about "
               f"${float(limits['web_search_usd_per_request']):.2f} plus reading)" if searches
               else "")
            + ": three pages at most, each naming this organisation, within the same cost cap."),
    }
    plan = {
        **base, "ok": True, "topic": topic,
        "deep": deep,
        "fields": to_read, "skipped": [*skipped, *no_field], "schema": schema,
        "schema_size": len(schema), "cost": cost_estimate(cur, limits, runs_dir=runs_dir),
        "pages": ("Up to 10 pages of its own website: home, About, the topic pages, then news, "
                  "funding or projects; then public registers and the web for what is still "
                  "missing. " + access["fallback"]),
        "can_check": bool(to_read),
        "hubs": dp.assess_hubs(cur, org),
        "access": access,
    }
    plan["summary"] = au.describe(plan)
    return plan


def _deep_plan(cur, plan: dict, org: dict, *, fields, limits: dict, runs_dir: Path) -> dict:
    """A selected set of Deep boxes for a Verified organization, or the refusal."""
    from agents.collection.deep_pull_reader import MAX_DEEP_FIELDS, deep_schema, select_fields

    schema = deep_schema(org.get("category_code"))
    plan.update({"ok": True, "schema": schema, "schema_size": len(schema), "fields": [],
                 "skipped": [], "can_check": False,
                 "cost": cost_estimate(cur, limits, runs_dir=runs_dir),
                 "hubs": {"proposals": [], "note": NOT_YET["deep_hubs"]}, "kept": DEEP_KEPT})
    if not plan["deep"]["permitted"]:
        plan["refusal"] = plan["deep"]["reason"]
    elif not schema:
        plan["refusal"] = ("This organization's type has no Deep Pull items, so there is nothing "
                           "deeper to read. Run a Light update instead.")
    else:
        chosen = select_fields(org.get("category_code"), deep_current(cur, org["record_id"]),
                               wanted=fields)
        plan["fields"] = chosen
        plan["skipped"] = [{"field": f, "reason": (
            f"Not in this Deep Pull: it reads at most {MAX_DEEP_FIELDS} items at a time, those "
            "with nothing recorded first. Run it again for this one.")}
            for f in schema if f not in chosen]
        plan["can_check"] = bool(chosen)
        plan["pages"] = ("Its own website and the pages matching each selected Deep item, then "
                         "up to two web searches per item still missing, reading only pages "
                         "that name it in full.")
    plan["summary"] = au.describe(plan)
    return plan


# ------------------------------------------------------------------ check

def _check_path(runs_dir: Path, check_id: str) -> Path:
    return au._check_path(runs_dir, check_id)


def check_update(cur, *, actor_id: str, topic_code: str | None = None, scope: str = "general",
                 depth: str = "light", fields=(), categories=(), focus: str = "",
                 max_usd: float | None = None, config: dict | None = None, reader_factory=None,
                 runs_dir: Path = RUNS_DIR, today: datetime | None = None) -> dict:
    """Read the organization's pages once and compare every field. Writes no database row."""
    if config is None:
        from agents.discovery.search.run import load_open_web_config

        config = load_open_web_config(ROOT)
    limits = au.settings(config)
    plan = plan_update(cur, actor_id=actor_id, topic_code=topic_code, scope=scope, depth=depth,
                       fields=fields, categories=categories, focus=focus, config=config,
                       today=today, runs_dir=runs_dir)
    if not plan.get("ok"):
        return plan
    deep = depth == "deep"
    if deep and not plan["can_check"]:
        return {**plan, "ok": False, "error": plan.get("refusal")
                or "Nothing is selected for this Deep Pull."}
    if not plan["fields"]:
        return {**plan, "ok": True, "findings": [], "counts": {}, "cost_usd": 0.0,
                "pages_read": [], "check_id": None,
                "note": "Every field in scope is filled and fresh, so nothing was read."}
    cap = float(limits["max_usd_per_actor"])
    cap = min(cap, float(max_usd)) if max_usd else cap
    if reader_factory is None:
        from agents.collection.deep_pull_reader import DeepPullReader
        from agents.collection.light_pull_candidates import _reader
        from agents.collection.update_reader import DefinitionsUpdateReader

        reader, meter, model = _reader(
            config, cap, reader_class=DeepPullReader if deep else DefinitionsUpdateReader)
    else:
        reader, meter, model = reader_factory(cap)
    reader.sector_names = sector_names(cur)
    # Its other names (16 Dec 2026): a page or quote naming it by one of them names it
    # (page_reader.naming, the rule Explore and Map uses too).
    reader.other_names = tuple(n for n in org.get("other_names") or () if n)
    org = load_organization(cur, actor_id)
    actor = summary_of(org)
    topic = plan["topic"]
    terms = [topic["name"]] if topic else []
    if plan["focus"]:
        terms.append(plan["focus"])
    for category in plan["categories"]:
        terms += list(au.CHANGE_CATEGORIES.get(category, {}).get("pages", ()))
    if deep:
        recorded = deep_current(cur, org["record_id"])
        before = {f: recorded[f] for f in plan["fields"]
                  if recorded.get(f, {}).get("collection_state") == "found"}
    else:
        before = current_values(cur, org, plan["fields"])
    read_at = datetime.now(UTC)
    try:
        read = reader.read(name=actor["name"], website=actor["website"],
                           actor_category=actor["actor_category"],
                           category_type=str(actor.get("category_type") or ""),
                           topic_terms=terms, read_at=read_at, fields=plan["fields"],
                           state=str(actor.get("state") or ""))
    except Exception as exc:  # noqa: BLE001 - a stalled call or the cost cap; say what was spent
        from agents.collection.site_access import failure_of

        spent = round(float(meter.spent_usd), 4)
        reason = ("it reached its spending limit" if "cost" in str(exc).casefold()
                  or "budget" in str(exc).casefold()
                  else "the AI service did not answer in time" if "timeout" in str(exc).casefold()
                  else failure_of(exc)["plain"].rstrip(".").lower())
        return {**plan, "ok": False, "cost_usd": spent,
                "error": f"{actor['name']} could not be checked: {reason}. Nothing was written.",
                "technical": type(exc).__name__}
    spent = round(float(meter.spent_usd), 4)
    attempts = list(getattr(read, "attempts", []) or [])
    if not read.pages:
        return {**plan, "ok": False, "cost_usd": spent, "attempts": attempts,
                "error": f"Nothing could be read about {actor['name']}. "
                         f"{read.error or ''} Nothing was compared or written.".replace("  ", " ")}
    topic_name = topic["name"] if topic else ""
    findings = [au.classify(f, before.get(f), read.evidence.get(f), read.rejected.get(f),
                            read_at=read_at, topic_name=topic_name) for f in plan["fields"]]
    description = None
    client = getattr(reader, "client", None)
    from agents.collection import description_upgrade

    try:
        if not deep:                            # a Deep Pull reads its items only
            description = description_upgrade.propose(
                client, name=actor["name"], current=org.get("description"),
                texts=dict(getattr(read, "texts", {}) or {}), topic=topic_name)
    except Exception as exc:  # noqa: BLE001 - the fields stand without it; say so
        description = {"skipped": f"No description was written: {type(exc).__name__}"}
    related, related_error, proposed_type, type_error = [], None, None, None
    if not deep:                                # within the same client and cost cap
        related, related_error = dp.related_of(cur, client, org, findings)
        proposed_type, type_error = dp.type_of(cur, client, org, read)
    spent = round(float(meter.spent_usd), 4)
    schema = plan["schema"]
    others = (deep_current(cur, org["record_id"]) if deep else
              current_values(cur, org, [f for f in schema if f not in plan["fields"]]))
    unread = [au.classify(f, None, None, None, read_at=read_at, topic_name=topic_name)
              for f in schema if f not in plan["fields"] and f not in others]
    check_id = uuid.uuid4().hex
    steps = list(getattr(read, "followups", []) or [])
    record = {
        "check_id": check_id, "database": "directory", "created_at": read_at.isoformat(),
        "read_at": read_at.isoformat(), "actor_id": actor["actor_id"],
        "actor_name": actor["name"], "actor_category": actor["actor_category"],
        "topic_code": topic and topic["code"], "topic_name": topic_name, "scope": scope,
        "depth": depth, "categories": plan["categories"], "focus": plan["focus"],
        "fields": plan["fields"], "pages_read": read.pages, "cost_usd": spent, "cap_usd": cap,
        "sources": dict(getattr(read, "sources", {}) or {}), "attempts": attempts,
        "model": model, "summary": plan["summary"], "findings": findings,
        "applied_run_id": None, "written_fields": [],
        "description_proposal": description if description and description.get("text") else None,
        "description_written": False, "steps": steps, "tried": au.tried_sources(steps),
        "related": related, "type_proposal": proposed_type, "hubs": plan.get("hubs"),
        "proposals_written": False,
    }
    Path(runs_dir).mkdir(parents=True, exist_ok=True)
    _check_path(runs_dir, check_id).write_text(json.dumps(record, default=str, indent=1),
                                               encoding="utf-8")
    writes = sum(1 for f in findings if f["outcome"] == FILL or f["outcome"] in CARD
                 or f["outcome"] == CONFIRM)
    deep_check = None
    if deep:
        deep_check = {**au.deep_view(record, valid_hours=float(limits["check_valid_hours"])),
                      "kept": DEEP_KEPT}
    return {**plan, "ok": True, "check_id": check_id, "pages_read": read.pages,
            "deep_check": deep_check, "sources": record["sources"], "attempts": attempts,
            "findings": [au.public(f) for f in findings], "unread": [au.public(f) for f in unread],
            "tried": record["tried"], "counts": au.counts_of(findings), "cost_usd": spent,
            "model": model, "related": related, "related_error": related_error,
            "type_proposal": proposed_type, "type_error": type_error, "description": description,
            "proposals": (sum(1 for r in related if r.get("status") == "on_map")
                          + len((plan.get("hubs") or {}).get("proposals") or ())
                          + (1 if proposed_type else 0)
                          + (1 if record["description_proposal"] else 0)),
            "writes": writes, "error": read.error}


# ------------------------------------------------------------------ apply

def _country(value) -> str | None:
    text = " ".join(str(value or "").split())
    return COUNTRIES.get(text.casefold(), text) or None


def _location_columns(cur, value) -> dict:
    city, state, country = au.location_parts(value)
    out = {"city": " ".join(str(city or "").split()) or None, "country": _country(country)}
    state = str(state or "").strip().upper()
    from writer import washington_dc
    if washington_dc(state):
        out["state"] = "DC"               # Washington DC: state DC, city "Washington, DC" (migration 017)
    elif state:
        cur.execute("SELECT state_code FROM directory.state WHERE state_code = %s "
                    "OR upper(name) = %s LIMIT 1", (state[:2] if len(state) == 2 else "", state))
        row = cur.fetchone()
        out["state"] = row["state_code"] if row else None
    return {k: v for k, v in out.items() if v}


def _start(conn, record: dict, owner: str | None) -> tuple[str, str]:
    """The check's request, run and run_item: written once, before any field."""
    from psycopg.types.json import Jsonb

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO directory.request (kind, title, owner_user_id, scope, status) "
            "VALUES (%s, %s, %s, %s, 'Ended') RETURNING request_id",
            (KIND, f"{'Deep Pull' if record['depth'] == 'deep' else 'Update'} "
                   f"{record['actor_name']}"[:160], owner,
             Jsonb({"record_id": record["actor_id"], "check_id": record["check_id"],
                    "scope": record["scope"], "depth": record["depth"],
                    "fields": record["fields"], "categories": record["categories"],
                    "focus": record["focus"], "sector": record.get("topic_code")})))
        request_id = cur.fetchone()["request_id"]
        cur.execute(
            "INSERT INTO directory.run (request_id, status, trigger, started_by, started_at, "
            "cost_usd, budget_usd, state) VALUES (%s, 'Running', 'Manual', %s, %s, %s, %s, %s) "
            "RETURNING run_id",
            (request_id, owner, record["read_at"], record["cost_usd"],
             record["cap_usd"] or None, Jsonb({"check_id": record["check_id"],
                                               "pages_read": record["pages_read"],
                                               "model": record.get("model")})))
        run_id = str(cur.fetchone()["run_id"])
        # The check's cost, recorded in usage when it was read (decision 8), now on its run.
        cur.execute("UPDATE directory.usage SET run_id = %s WHERE kind = %s AND reference = %s "
                    "AND run_id IS NULL", (run_id, KIND, record["check_id"]))
        cur.execute(
            "INSERT INTO directory.run_item (run_id, record_type, payload, card_key) "
            "VALUES (%s, 'organization', %s, %s) RETURNING run_item_id",
            (run_id, Jsonb({"name": record["actor_name"], "record_id": record["actor_id"]}),
             record["actor_id"]))
        return run_id, str(cur.fetchone()["run_item_id"])


def _finish(conn, record: dict, run_id: str, run_item_id: str, results: list[dict],
            cards: int, failed: list[dict]) -> None:
    from psycopg.types.json import Jsonb

    filled = any(r.get("actual") == "new" for r in results)
    outcome = ("Updated existing" if filled else "Waiting in Review" if cards else "Not saved")
    counts: dict[str, int] = {}
    for r in results:
        if r.get("written"):
            counts[r["actual"]] = counts.get(r["actual"], 0) + 1
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE directory.run SET status = 'Finished', finished_at = now(), counts = %s, "
            "error = %s, state = COALESCE(state, '{}'::jsonb) || %s WHERE run_id = %s",
            (Jsonb({**counts, "review_items": cards, "failed": len(failed)}),
             (f"{len(failed)} field(s) failed; apply the same check again to retry them."
              if failed else None),
             Jsonb({"tried": record.get("tried") or {},
                    "outcomes": {r["field"]: r.get("actual") for r in results}}), run_id))
        cur.execute(
            "UPDATE directory.run_item SET outcome = %s, saved_record_id = %s, outcome_note = %s "
            "WHERE run_item_id = %s",
            (outcome, record["actor_id"] if filled else None,
             None if filled or cards else "Nothing new to write.", run_item_id))


def _deep_boxes(record: dict, edits: dict, reviewer: str | None) -> tuple[dict, list[dict]]:
    """The Deep Pull as verified: each box with its value and page, the reviewer's edits as
    GHUS's own, emptied boxes left out, and items no page states kept as not_found."""
    boxes, results = {}, []
    first_page = (record["pages_read"] or [None])[0]
    for finding in record["findings"]:
        field = finding["field"]
        if field in edits and edits[field] is None:
            continue                                    # the reviewer left it out
        evidence = finding.get("_evidence") or {}
        result = au.public(finding)
        if edits.get(field) is not None:
            boxes[field] = {"collection_state": "found", "value": edits[field],
                            "source_url": evidence.get("source_url") or first_page,
                            "confidence": "high", "origin": "ghus_manual",
                            "by": str(reviewer or "").strip()}
            result.update(written=True, actual="edited")
        elif finding["outcome"] == "not_found" and not finding.get("reason"):
            boxes[field] = {"collection_state": "not_found", "value": None, "source_url": None,
                            "origin": "newly_found"}
            result.update(written=True, actual="not_found")
        elif finding["outcome"] in au.WRITTEN and finding["outcome"] != "not_found":
            value = (finding["_write_value"] if finding.get("_write_value") is not None
                     else evidence.get("value"))
            boxes[field] = {"collection_state": "found", "value": value,
                            "source_url": evidence.get("source_url") or first_page,
                            "confidence": evidence.get("confidence") or "medium",
                            "origin": "newly_found"}
            result.update(written=True, actual="new")
        else:
            continue
        results.append(result)
    return boxes, results


def _apply_deep(conn, path: Path, record: dict, *, owner: str | None, edits: dict | None,
                reviewer: str | None, now: datetime) -> dict:
    """A Deep Pull verified in Review: kept with its own request, run and run_item."""
    from psycopg.types.json import Jsonb

    check_id = record["check_id"]
    if record.get("applied_run_id"):
        return {"ok": True, "check_id": check_id, "run_id": record["applied_run_id"],
                "results": [], "note": "This Deep Pull was already verified."}
    try:
        edits = au.clean_edits(edits or {}, record["fields"])
    except au.ActorUpdateError as exc:
        return {"ok": False, "check_id": check_id, "error": str(exc)}
    if edits and not str(reviewer or "").strip():
        return {"ok": False, "check_id": check_id,
                "error": "An edited Deep Pull needs the name of the person who edited it."}
    with conn.cursor() as cur:
        org = load_organization(cur, record["actor_id"])
    # Checked again at the moment of writing: a verification reversed after the read
    # stops the Deep Pull here.
    if not org or org.get("status") != "Verified" or org.get("deleted_at") or org.get("merged_into"):
        return {"ok": False, "check_id": check_id, "error": (
            "GHUS no longer has this organization verified, so the Deep Pull is not kept. "
            "Nothing was changed.")}
    boxes, results = _deep_boxes(record, edits, reviewer)
    verified = {"by": str(reviewer or "").strip() or None, "at": now.isoformat(),
                "edited": sorted(f for f, v in edits.items() if v is not None),
                "left_out": sorted(f for f, v in edits.items() if v is None)}
    run_id, run_item_id = _start(conn, record, owner)
    counts: dict[str, int] = {}
    for r in results:
        counts[r["actual"]] = counts.get(r["actual"], 0) + 1
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "UPDATE directory.run_item SET payload = payload || %s, outcome = 'Not saved', "
            "outcome_note = %s WHERE run_item_id = %s",
            (Jsonb({"deep_pull": boxes, "verified": verified}), DEEP_KEPT, run_item_id))
        cur.execute(
            "UPDATE directory.run SET status = 'Finished', finished_at = now(), counts = %s, "
            "state = COALESCE(state, '{}'::jsonb) || %s WHERE run_id = %s",
            (Jsonb({**counts, "review_items": 0, "failed": 0}),
             Jsonb({"tried": record.get("tried") or {}, "verified": verified}), run_id))
    record.update(applied_run_id=run_id, applied_run_item_id=run_item_id,
                  written_fields=sorted(boxes), verified=verified)
    path.write_text(json.dumps(record, default=str, indent=1), encoding="utf-8")
    return {"ok": True, "check_id": check_id, "run_id": run_id, "results": results,
            "counts": counts, "failed": 0, "error": None, "proposals": [], "location": None,
            "review_items": 0, "kept": DEEP_KEPT}


def apply_check(conn, check_id: str, *, owner: str | None = None, runs_dir: Path = RUNS_DIR,
                config: dict | None = None, now: datetime | None = None,
                edits: dict | None = None, reviewer: str | None = None) -> dict:
    """Write what a check found, through the writer, as the Updating agent. No second read.
    A Deep Pull is verified (with the reviewer's edits) and kept with its run instead."""
    _repo_on_path()
    from psycopg import Error as DatabaseError
    from writer.boxes import shape_value
    from writer import Who, WriterError
    from writer import agent as wa

    path = _check_path(runs_dir, check_id)
    if not path.is_file():
        return {"ok": False, "error": "That check was not found; run the check again."}
    record = json.loads(path.read_text(encoding="utf-8"))
    limits = au.settings(config)
    now = now or datetime.now(UTC)
    if now - datetime.fromisoformat(record["created_at"]) > timedelta(
            hours=float(limits["check_valid_hours"])):
        return {"ok": False, "error": (
            f"This check is older than {limits['check_valid_hours']} hours; its pages may "
            "have changed. Run the check again.")}
    if record.get("rejected"):
        return {"ok": False, "check_id": check_id, "error": (
            "This Deep Pull was rejected in Review, so nothing of it is kept.")}
    if record.get("depth") == "deep":
        return _apply_deep(conn, path, record, owner=owner, edits=edits, reviewer=reviewer,
                           now=now)
    if edits:
        return {"ok": False, "check_id": check_id,
                "error": "Only a Deep Pull is edited before it is written."}
    done = set(record.get("written_fields") or ())
    pending = [f for f in record["findings"]
               if (f["outcome"] in (FILL, CONFIRM) or f["outcome"] in CARD)
               and f["field"] not in done]
    description_due = bool(record.get("description_proposal")) and not record.get(
        "description_written")
    proposals_due = not record.get("proposals_written") and bool(
        any(r.get("status") == "on_map" for r in record.get("related") or ())
        or (record.get("hubs") or {}).get("proposals") or record.get("type_proposal"))
    if not pending and not description_due and not proposals_due:
        return {"ok": True, "check_id": check_id, "run_id": record.get("applied_run_id"),
                "results": [], "note": "Everything in this check was already written."}
    if record.get("applied_run_id"):
        run_id, run_item_id = record["applied_run_id"], record["applied_run_item_id"]
    else:
        run_id, run_item_id = _start(conn, record, owner)
        record["applied_run_id"], record["applied_run_item_id"] = run_id, run_item_id
    who = Who.named_agent(AGENT)
    rid = record["actor_id"]
    with conn.cursor() as cur:
        kinds = column_kinds(cur)
    results, cards = [], 0
    for finding in pending:
        evidence = finding.get("_evidence") or {}
        page = evidence.get("source_url") or (record["pages_read"] or [None])[0]
        value = (finding["_write_value"] if finding.get("_write_value") is not None
                 else evidence.get("value"))
        result = au.public(finding)
        new_sectors = []
        try:
            if finding["field"] == "location":
                with conn.cursor() as cur:
                    values = _location_columns(cur, value)
            else:
                column = column_of(finding["field"])
                if column == "other_sectors":
                    with conn.cursor() as cur:
                        shaped, new_sectors = sector_choice(value, load_organization(cur, rid).get(
                            "primary_sector"), sector_names(cur))
                else:
                    shaped = shape_value(kinds.get(column), value) if column else None
                values = {column: shaped} if shaped not in (None, "", [], {}) else {}
            if not values:
                result.update(written=False, error="The value read does not fit the field's form, "
                                                   "so nothing was written.")
                results.append(result)
                continue
            if new_sectors:
                # A sector not on GHUS's list yet: never written by an agent; a person
                # approves it in Review, which adds it to the list (16 Dec 2026).
                answer = wa.propose_value(
                    conn, who, rid, "other_sectors", values["other_sectors"], source_url=page,
                    note=new_sector_note(new_sectors), run_id=run_id, run_item_id=run_item_id,
                    owner_user_id=owner, new_sectors=new_sectors)
                raised = answer["outcome"] in ("raised", "already_waiting")
                cards += raised
                result.update(written=True, actual="proposed" if raised else "unchanged")
            elif finding["outcome"] == CONFIRM:
                for column in values:
                    wa.confirm_value(conn, who, rid, column, page, run_id=run_id)
                result.update(written=True, actual="corroborated")
            else:
                # Empty parts are filled (a location's city beside its recorded state); a
                # part that holds something else waits in Review.
                filled = wa.fill_empty(conn, who, rid, values, pages={c: page for c in values},
                                       run_id=run_id)["filled"]
                raised = 0
                for column in (c for c in values if c not in filled):
                    answer = wa.propose_value(conn, who, rid, column, values[column],
                                              source_url=page, note=finding.get("what_changed"),
                                              run_id=run_id, run_item_id=run_item_id,
                                              owner_user_id=owner)
                    raised += answer["outcome"] in ("raised", "already_waiting")
                cards += raised
                result.update(written=True, actual="new" if filled else
                              "proposed" if raised else "unchanged")
        except (WriterError, DatabaseError) as exc:
            result.update(written=False, error=str(exc)[:300])
        results.append(result)
    if description_due:
        proposal = record["description_proposal"]
        try:
            answer = wa.propose_value(conn, who, rid, "description", proposal["text"],
                                      source_url=(record["pages_read"] or [None])[0],
                                      note="A better description, written from the pages read.",
                                      run_id=run_id, run_item_id=run_item_id, owner_user_id=owner)
            cards += answer["outcome"] in ("raised", "already_waiting")
            record["description_written"] = True
        except (WriterError, DatabaseError) as exc:
            results.append({"field": "description", "written": False, "error": str(exc)[:300]})
    proposals = []
    if proposals_due:
        proposals = dp.raise_proposals(conn, who, record, run_id=run_id, run_item_id=run_item_id,
                                       owner=owner)
        cards += sum(1 for p in proposals if p["action"] in ("raised", "already_waiting"))
        record["proposals_written"] = not any(p["action"] == "failed" for p in proposals)
    failed = [r for r in results if not r.get("written")
              and r.get("error") and "does not fit" not in r["error"]]
    _finish(conn, record, run_id, run_item_id, results, cards, failed)
    record["written_fields"] = sorted(done | {r["field"] for r in results if r.get("written")})
    path.write_text(json.dumps(record, default=str, indent=1), encoding="utf-8")
    counts: dict[str, int] = {}
    for r in results:
        if r.get("written"):
            counts[r["actual"]] = counts.get(r["actual"], 0) + 1
    return {"ok": not failed, "check_id": check_id, "run_id": run_id, "results": results,
            "counts": counts, "failed": len(failed),
            "error": (f"{len(failed)} field(s) failed; apply the same check again to retry them."
                      if failed else None),
            "proposals": proposals, "location": None, "review_items": cards}


# ------------------------------------------------------------------ update requests
# "Update Existing Records" requests (10 Dec 2026): several organizations, or a group, once
# or on a schedule. Saved as "Update request" rows with scope.mode "update"
# (directory_request_store); the draft is checked by the old rules (au.request_options)
# and each organization is planned exactly as a one-organization update (plan_update).

_GROUP_SQL = """
SELECT r.record_id::text AS record_id
  FROM directory.record r JOIN directory.organization o ON o.record_id = r.record_id
  LEFT JOIN directory.category c ON c.name = o.category
 WHERE r.record_type = 'organization' AND r.deleted_at IS NULL AND r.merged_into IS NULL
   AND r.status <> 'Rejected' AND COALESCE(o.website, '') <> ''
   AND EXISTS (SELECT 1 FROM directory.sector s WHERE upper(s.code) = upper(%(sector)s)
               AND (s.name = o.primary_sector OR s.name = ANY(COALESCE(o.other_sectors, '{}'))))
   AND (%(category)s::text IS NULL OR c.code = %(category)s::text)
   AND (%(state)s::text IS NULL OR upper(trim(o.state)) = upper(%(state)s::text))
 ORDER BY o.name
"""


def group_organizations(cur, *, sector: str, category: str | None, state: str | None) -> list[str]:
    """The organizations of a sector (primary or other), with a website, never merged,
    deleted or rejected."""
    if sector_by_code(cur, sector) is None:
        raise au.ActorUpdateError(f"No sector with code {sector}.")
    cur.execute(_GROUP_SQL, {"sector": sector, "category": category, "state": state})
    return [r["record_id"] for r in cur.fetchall()]


def choose_organizations(cur, prepared: dict, *, config: dict | None = None,
                         today: datetime | None = None, runs_dir: Path = RUNS_DIR) -> dict:
    """Which organizations a run updates, most gaps first, and why the others wait.

    An organization with nothing missing or out of date in the request's scope is not read,
    so it costs nothing; one whose website refuses the agent comes after every readable one;
    the cap is applied last, so a run is spent on those that need it most."""
    limits = au.settings(config)
    today = today or datetime.now(UTC)
    options = prepared["options"]
    ids = prepared["actor_ids"] or group_organizations(
        cur, sector=prepared["sector"], category=options.get("category"), state=prepared["state"])
    ready, waiting, matched = [], [], 0
    for record_id in ids:
        org = load_organization(cur, record_id)
        if org is None:
            continue
        matched += 1
        name = org["name"]
        if org.get("category_code") == "aggregate":
            waiting.append({"actor_id": record_id, "name": name,
                            "reason": "An aggregate placeholder, not an organisation; never updated."})
            continue
        sectors = sectors_of(cur, org)
        topic = options.get("topic") or (sectors[0]["code"] if sectors else None)
        plan = plan_update(cur, actor_id=record_id, topic_code=topic, scope=options["scope"],
                           fields=options["fields"], categories=options["categories"],
                           focus=options["focus"], config=config, today=today,
                           runs_dir=runs_dir)
        if not plan.get("ok"):
            waiting.append({"actor_id": record_id, "name": name, "reason": plan.get("error")})
            continue
        if not plan["fields"]:
            waiting.append({"actor_id": record_id, "name": name,
                            "reason": "Nothing to read: every box in scope is filled and fresh."})
            continue
        current = current_values(cur, org, plan["schema"])
        gaps = {f for gap in ("missing", "outdated")
                for f in au.plan_fields(gap, plan["schema"], current, today=today,
                                        limits=limits)[0]}
        held = (plan.get("access") or {}).get("blocked")
        ready.append({"actor_id": record_id, "name": name,
                      "actor_category": org.get("category_code"),
                      "topic": (plan.get("topic") or {}).get("code"), "boxes": len(plan["fields"]),
                      "fields": plan["fields"], "gaps": len(gaps & set(plan["fields"])),
                      **({"blocked_until": held["retry_after"]} if held else {})})
    ready.sort(key=lambda a: ("blocked_until" in a, -a["gaps"], -a["boxes"], a["name"]))
    cap = int(options["max_actors_per_run"])
    for org in ready[cap:]:
        waiting.append({"actor_id": org["actor_id"], "name": org["name"], "reason": (
            f"Its website refuses automated access; it waits behind readable organizations "
            f"until {org['blocked_until']}." if "blocked_until" in org else
            f"Over this run's cap of {cap} organizations; it comes first next run if it still "
            "has the most gaps.")})
    return {"matched": matched, "chosen": ready[:cap], "waiting": waiting}


def plan_request(cur, payload: dict, *, config: dict | None = None, runs_dir: Path = RUNS_DIR,
                 today: datetime | None = None) -> dict:
    """What a request would do on its first run. Free: nothing read or written."""
    prepared = au.request_options(payload, config=config, today=(today.date() if today else None))
    choice = choose_organizations(cur, prepared, config=config, today=today, runs_dir=runs_dir)
    limits = au.settings(config)
    cost = cost_estimate(cur, limits, runs_dir=runs_dir)
    n, ceiling = len(choice["chosen"]), prepared["max_usd_per_run"]
    per_actor = min(float(limits["max_usd_per_actor"]), ceiling)
    expected = (min(round(cost["typical_usd"] * n, 4), ceiling)
                if cost["typical_usd"] is not None else None)
    reachable = min(n, int(ceiling // per_actor)) if per_actor else n
    runs = au._runs_in_period(prepared)
    sector = sector_by_code(cur, prepared["sector"]) if prepared["sector"] else None
    title = au._request_title(prepared, choice["chosen"], sector["name"] if sector else None)
    frequency = {"once": "once", "weekly": "every week", "biweekly": "every two weeks",
                 "monthly": "every month", "quarterly": "every three months"}[prepared["cadence"]]
    summary = (
        f"“{title}”: re-read up to {prepared['options']['max_actors_per_run']} organization(s) "
        f"{frequency}"
        + (f" from {prepared['start_date']} to {prepared['end_date']} ({runs} runs)"
           if prepared["cadence"] != "once" else f" on {prepared['start_date']}")
        + f", each with a Light refresh. {choice['matched']} organization(s) match; {n} would be "
        f"read on the first run, those with the most missing or out-of-date boxes first. Each "
        f"run stops at ${ceiling:.2f}. Empty fields are filled with their page as source; a "
        f"field that holds something else waits in Review Results as a New value.")
    return {
        "ok": True, "title": title, "summary": summary, "cadence": prepared["cadence"],
        "start_date": prepared["start_date"].isoformat(),
        "end_date": prepared["end_date"].isoformat(), "runs": runs,
        "matched": choice["matched"], "chosen": choice["chosen"], "waiting": choice["waiting"],
        "options": prepared["options"], "max_usd_per_run": ceiling,
        "cost": {**cost, "per_actor_cap_usd": per_actor, "expected_usd": expected,
                 "reachable_actors": min(reachable, n)},
        "next_run": prepared["start_date"].isoformat(), "can_save": True, "needs_migration": None,
    }


def create_request(cur, payload: dict, *, owner: str | None = None, config: dict | None = None,
                   live: bool = False, runs_dir: Path = RUNS_DIR) -> dict:
    """Save a request (live) or say what would be saved. The request runner does the rest."""
    from agents.collection import directory_request_store as store
    from agents.collection.subscriptions import SubscriptionError

    plan = plan_request(cur, payload, config=config, runs_dir=runs_dir)
    prepared = au.request_options(payload, config=config)
    scope = {"actor_ids": prepared["actor_ids"],
             "sector_codes": [prepared["sector"]] if prepared["sector"] else [],
             "state_code": prepared["state"], "update_options": prepared["options"],
             "requested_by": prepared["requested_by"]}
    try:
        written = store.create(cur, mode=store.UPDATE, title=plan["title"], owner=owner,
                               scope=scope, cadence=prepared["cadence"],
                               start_date=prepared["start_date"], end_date=prepared["end_date"],
                               budget_usd=prepared["max_usd_per_run"], live=live)
    except SubscriptionError as exc:
        raise au.ActorUpdateError(str(exc)) from exc
    return {**plan, "live": written["live"], "subscription_id": written["subscription_id"]}


def change_request(cur, request_id: str, action: str, *, owner: str | None = None,
                   live: bool = False) -> dict:
    from agents.collection import directory_request_store as store
    from agents.collection.subscriptions import SubscriptionError

    try:
        written = store.change_status(cur, request_id, action, mode=store.UPDATE, owner=owner,
                                      live=live)
    except SubscriptionError as exc:
        raise au.ActorUpdateError(str(exc)) from exc
    return {"ok": True, **written}


def list_requests(cur) -> dict:
    """Every update request, with its next run and its runs, and the one-off updates."""
    from agents.collection import directory_request_store as store

    rows = store.load(cur, store.UPDATE)
    runs = store.runs_for(cur, [r["request_id"] for r in rows])
    ids = sorted({i for r in rows for i in (r.get("scope") or {}).get("actor_ids") or []})
    names = {}
    if ids:
        cur.execute("SELECT record_id::text AS record_id, name FROM directory.record "
                    "WHERE record_id::text = ANY(%s)", (ids,))
        names = {r["record_id"]: r["name"] for r in cur.fetchall()}
    requests = []
    for row in rows:
        item = store.listed(row, runs.get(str(row["request_id"]), []))
        item["actor_names"] = sorted(names[i] for i in item["actor_ids"] if i in names)
        item["test_sector"] = False
        requests.append(item)
    return {"ok": True, "requests": requests, "ready": True, "one_time": one_time_updates(cur)}


# ------------------------------------------------------------------ the one-off list

def one_time_updates(cur, *, limit: int = 30) -> list[dict]:
    """The single-organization updates written from the page, newest first."""
    cur.execute(
        "SELECT u.run_id::text AS run_id, u.started_at, u.status, u.cost_usd, u.counts, "
        "q.scope, q.owner_user_id::text AS owner_user_id, r.record_id::text AS actor_id, r.name "
        + _CHECKS.replace("WHERE", "LEFT JOIN directory.record r "
                          "ON r.record_id::text = q.scope->>'record_id' WHERE") +
        "ORDER BY u.started_at DESC LIMIT %s", (KIND, limit))
    out = []
    for row in cur.fetchall():
        counts = {k: v for k, v in (row["counts"] or {}).items()
                  if k not in ("review_items", "failed")}
        scope = row["scope"] or {}
        out.append({"run_id": row["run_id"], "started_at": str(row["started_at"] or "")[:19],
                    "status": "succeeded" if row["status"] == "Finished" else row["status"].lower(),
                    "spent_usd": float(row["cost_usd"] or 0), "actor_id": row["actor_id"],
                    "name": row["name"], "topic_name": None, "scope": scope.get("scope"),
                    "check_id": scope.get("check_id"), "owner_user_id": row["owner_user_id"],
                    "counts": counts})
    return out


# ------------------------------------------------------------------ CLI

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    au._common(sub.add_parser("plan"))
    check = sub.add_parser("check")
    au._common(check)
    check.add_argument("--max-usd", type=float, default=None)
    check.add_argument("--improve-description", action="store_true",
                       help="accepted for the page's sake; a weak description is always improved")
    apply = sub.add_parser("apply")
    apply.add_argument("--check-id", required=True)
    apply.add_argument("--owner", default=None, help="the account that asked (its cards)")
    apply.add_argument("--edits-json", default=None,
                       help="a Deep Pull's edited boxes, {box: text, lines, or null}")
    apply.add_argument("--reviewer", default=None)
    reject = sub.add_parser("reject")
    reject.add_argument("--check-id", required=True)
    reject.add_argument("--reviewer", required=True)
    reject.add_argument("--reason", default="")
    waiting = sub.add_parser("deep-pending")
    waiting.add_argument("--actor-id", required=True)
    sub.add_parser("requests")
    # Update requests: several organizations or a group, once or on a schedule (10 Dec 2026).
    for name in ("request-plan", "request-create"):
        command = sub.add_parser(name)
        command.add_argument("--json", dest="payload", required=True)
        command.add_argument("--owner", default=None, help="the account that asks")
        command.add_argument("--live", action="store_true")
    status = sub.add_parser("request-status")
    status.add_argument("--id", required=True)
    status.add_argument("--action", required=True, choices=["pause", "resume", "cancel"])
    status.add_argument("--owner", default=None, help="the account that asks")
    status.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    if args.command in ("reject", "deep-pending"):
        # The check files only: no page, no model, no database row.
        try:
            if args.command == "reject":
                result = au.reject_check(args.check_id, reviewer=args.reviewer,
                                         reason=args.reason, runs_dir=RUNS_DIR)
            else:
                result = au.pending_deep_check(args.actor_id, runs_dir=RUNS_DIR)
                if result.get("check"):
                    result["check"]["kept"] = DEEP_KEPT
        except (au.ActorUpdateError, ValueError) as exc:
            result = {"ok": False, "error": str(exc)}
        print(json.dumps(result, default=str))
        return 0

    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env", override=False)   # API key only; the caller's DATABASE_URL wins
    if args.command == "apply" and not au._local_test_database() \
            and os.environ.get("ACTOR_UPDATE_WRITES_ENABLED", "").lower() != "true":
        print(json.dumps({"ok": False, "error": (
            "Writing organization updates outside a local *_test database needs "
            "ACTOR_UPDATE_WRITES_ENABLED=true (the platform bridge sets it).")}))
        return 0
    from agents.common.config import load_sources_config

    config = dict(load_sources_config(ROOT).get("open_web_discovery") or {})
    try:
        with connect() as conn:
            if args.command == "apply":
                result = apply_check(conn, args.check_id, owner=args.owner or None, config=config,
                                     edits=(json.loads(args.edits_json) if args.edits_json
                                            else None),
                                     reviewer=args.reviewer)
            elif args.command == "requests":
                with conn.cursor() as cur:
                    result = list_requests(cur)
            elif args.command.startswith("request-"):
                with conn.transaction(), conn.cursor() as cur:
                    if args.command == "request-plan":
                        result = plan_request(cur, json.loads(args.payload), config=config)
                    elif args.command == "request-create":
                        result = create_request(cur, json.loads(args.payload), owner=args.owner,
                                                config=config, live=args.live)
                    else:
                        result = change_request(cur, args.id, args.action, owner=args.owner,
                                                live=args.live)
            else:
                fields = list(au.PRESETS.get(args.fields) or au._split(args.fields))
                options = dict(actor_id=args.actor_id, topic_code=args.topic, scope=args.scope,
                               depth=args.depth, fields=fields,
                               categories=au._split(args.categories), focus=args.focus,
                               config=config)
                with conn.cursor() as cur:
                    result = (plan_update(cur, **options) if args.command == "plan"
                              else check_update(cur, max_usd=args.max_usd, **options))
    except (au.ActorUpdateError, ValueError) as exc:
        result = {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - the page shows the reason, never a traceback
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
