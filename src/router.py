"""SQL side-path (v0.2). Route counting / aggregation / membership questions to
SQL instead of RAG.

Why this exists: RAG retrieves ~10 chunks, so it structurally cannot count or
list-all — it undercounts (the assessment showed "8" for a hub that has 14, and
"4" for a filter that has 34). Structured questions instead have Claude write
a read-only SELECT, which Postgres executes for an EXACT, authoritative answer.

Flow:
    question -> plan() -> ("sql", <SELECT>)  or  ("semantic", None)
         if sql:  is_safe_select() -> run_sql() -> format_sql_answer()
         else:    caller falls back to the RAG path (retrieve + generate)

Safety (this runs LLM-written SQL against a colleague's DB — belt AND braces):
    1. Executed on a READ-ONLY session with an 8s timeout (db.get_readonly_connection).
    2. Validated here to be a single SELECT with no write/DDL keywords.
Either guard alone blocks writes; both together make it safe.
"""

import re
import time
from decimal import Decimal

from src.db import get_readonly_connection
from src.claude_models import HAIKU, apply_model_rules, declined, tell_usage
from src.generate import _get_client, MODEL

# A compact schema so Claude writes correct SQL. Only the tables useful for
# counting/filtering — with the gotchas that matter for correctness.
SCHEMA = """\
Postgres schema (answer with standard PostgreSQL). Key tables and columns:

record(record_id uuid PK, record_type text, name text, status text, origin text,
       deleted_at timestamptz, merged_into uuid)
  - One row per organization, event, person and hub; the type tables below share
    its record_id. ALWAYS join record r and keep only live records:
        r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected'
  - status is one of 'Verified', 'Parked', 'Imported', 'Pending review' (and for
    hubs 'Approved', 'Proposed'). "verified" means r.status = 'Verified'.
  - origin is 'Explore and Map', 'Data Feed', 'Monitor and Update' (found by a
    request), 'Hub detection' (a proposed hub), 'Updating agent' (older agent rows),
    'Manual' or 'Imported' (the original mapping).

organization(record_id uuid, name text, category text, category_type text,
      primary_sector text, other_sectors text[], topics text[], description text,
      city text, state text, region text, country text, website text,
      technical_focus text, founding_year smallint, trl smallint)
  - category is one of: 'University / Academic Institution',
    'Research Center / Institute / Laboratory', 'National Laboratory',
    'Applied Research Facility / Testbed / Field Site',
    'Hospital / Clinical System / Medical Center', 'Company / Corporate Organization',
    'Startup / Emerging Technology Company', 'Innovation & Entrepreneurship (E&I) Platform',
    'Investor / Funding Platform', 'Government Agency / Public Authority',
    'Foundation / Nonprofit', 'Association / Consortium / Network'.
    "universities" means 'University / Academic Institution'; "labs" usually means
    'Research Center / Institute / Laboratory' or 'National Laboratory'.
  - primary_sector is one of: {sectors}. An organization is "in" a sector when it
    is its primary_sector OR in other_sectors (s = ANY(other_sectors)). A question
    may name a sector another way ("healthcare", "AI", "energy transition"): use the
    sector on this list that means the same.
  - state is the two-letter code of one of the 50 states ('TX', 'CA'), never a full name.
    Washington DC is in no state: its records have state = 'DC' (the district) and
    city = 'Washington, DC'.
  - region is one of: 'Northeast', 'Mid-Atlantic', 'Southeast',
    'Midwest / Great Lakes', 'South Central / Texas Gulf',
    'Mountain West / Rocky Mountain', 'West Coast / Pacific'.
  - country is written in full: 'United States'.

hub(record_id uuid, name text, city text, state text, country text,
    primary_sectors text[], secondary_sectors text[])

relationship(from_record_id uuid, type text, to_record_id uuid, role text)
  - Hub membership: type = 'member of hub', from = the organization, to = the hub.
    Join record for both sides to keep only live records.

event(record_id uuid, name text, event_type text, start_date date, end_date date,
      event_status text, event_format text, city text, state text, country text,
      sectors text[], topics text[], organizers text[], sponsors text[])
  - event_type is one of 'Conference', 'Summit', 'Workshop', 'Forum', 'Symposium',
    'Expo', 'Webinar', 'Hackathon', 'Training'.
  - event_status is 'Scheduled', 'Postponed', 'Cancelled', 'Unannounced' or
    'Completed'. "Upcoming" means start_date >= current_date.

person(record_id uuid, full_name text, title text, organization text, city text,
       state text, country text, sectors text[], topics text[])

"""

PLANNER_SYSTEM = """You route questions about a research database to the right \
engine. {schema}

Decide which kind of question this is:

- STRUCTURED — answerable by an exact SQL query: counts ("how many..."), \
aggregations, filters by a structured field (type, state, region, country, hub membership), \
"which X have/lack Y", "list all X in Y". For these, write ONE read-only SELECT.

- SEMANTIC — about meaning, topics, descriptions, or "why valuable" — better \
served by document search. Examples: "who works on phosphogypsum?", "tell me \
about Mosaic", "which labs research soil health?".

Respond in EXACTLY one of two ways:
- If STRUCTURED: output only a single SQL statement inside a ```sql code block. \
Use a SELECT only. Always join record and keep only live records \
(deleted_at IS NULL, merged_into IS NULL, status <> 'Rejected') when \
counting/listing. Add a LIMIT (<=100) to list queries. Never select email or phone.

  CRITICAL name-matching rule: when filtering by a name (hub, actor, event), you \
MUST use ILIKE with surrounding wildcards on the SHORTEST distinctive fragment, \
e.g. `h.name ILIKE '%California Water%'`. Names in this database carry suffixes \
like 'California Water Hub (UC Davis - Berkeley - Stanford)', so an exact match, \
`=`, or ILIKE without `%` wildcards will WRONGLY return 0. Never match a full \
name literally; always wrap a distinctive fragment in `%...%`.
- If SEMANTIC: output only the single word SEMANTIC (nothing else)."""

# The sector names come from the sector list itself (directory.sector), never written
# here: a renamed or added sector (migration 011, 11 Dec 2026) reaches Ask at once.
_SECTORS_TTL = 600.0
_sectors_cache: tuple[float, str] | None = None


def sector_names() -> str:
    """The sector list as the planner reads it ('Agriculture', 'Water', ...)."""
    global _sectors_cache
    now = time.monotonic()
    if _sectors_cache and now - _sectors_cache[0] < _SECTORS_TTL:
        return _sectors_cache[1]
    try:
        with get_readonly_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT name FROM directory.sector WHERE active ORDER BY name")
            names = [r[0] for r in cur.fetchall()]
    except Exception:
        names = []
    if not names:   # not read: say where the names are rather than guess them
        return "a name in the sector table (sector.name)"
    text = ", ".join("'" + n.replace("'", "''") + "'" for n in names)
    _sectors_cache = (now, text)
    return text


def planner_system() -> str:
    return PLANNER_SYSTEM.replace("{schema}", SCHEMA.replace("{sectors}", sector_names()))


# Anything that isn't a plain read: reject before it reaches the database.
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|"
    r"merge|call|do|vacuum|reindex)\b", re.IGNORECASE)
_SQL_FENCE = re.compile(r"```sql\s*(.*?)```", re.IGNORECASE | re.DOTALL)


def _extract_sql(text: str) -> str | None:
    m = _SQL_FENCE.search(text)
    if m:
        return m.group(1).strip().rstrip(";").strip()
    return None


def _with_background(system):
    """The SQL path reads questions with the UM6P / OCP background (18 Dec 2026)."""
    from src import um6p_profile

    return um6p_profile.with_context(system, "answer")


def plan(question: str, on_usage=None) -> tuple[str, str | None]:
    """Return ("sql", <query>) for structured questions, else ("semantic", None).
    ``on_usage(model, usage)`` receives the call's token usage (30 Dec 2026)."""
    resp = _get_client().messages.create(**apply_model_rules(dict(
        model=MODEL,
        max_tokens=600,
        system=_with_background(planner_system()),
        messages=[{"role": "user", "content": question}],
    )))   # the SQL plan decides the answer: Opus at its default effort
    tell_usage(on_usage, MODEL, resp)
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    sql = _extract_sql(text)
    if sql and is_safe_select(sql):
        return "sql", sql
    return "semantic", None


def is_safe_select(sql: str) -> bool:
    """Guard #2 (guard #1 is the read-only DB session): allow only a single
    SELECT/WITH statement with no write or DDL keywords."""
    s = sql.strip().rstrip(";").strip()
    if ";" in s:                       # no stacked statements
        return False
    if not re.match(r"^(select|with)\b", s, re.IGNORECASE):
        return False
    if _FORBIDDEN.search(s):
        return False
    return True


def run_sql(sql: str) -> tuple[list[str], list[tuple]]:
    """Execute on the read-only session. Returns (column_names, rows)."""
    with get_readonly_connection() as conn, conn.cursor() as cur:
        cur.execute(sql)
        cols = [c.name for c in cur.description] if cur.description else []
        rows = cur.fetchmany(200)      # hard cap on rows returned
    return cols, rows


def found_nothing(rows: list[tuple]) -> bool:
    """The lookup matched no record: no row, or one row of counts that are all zero."""
    return not rows or (len(rows) == 1 and all(v is None or (isinstance(v, (int, float, Decimal)) and not isinstance(v, bool) and not v)
                                               for v in rows[0]))


# What the answer is told when the exact lookup matched nothing and the records are then
# searched by meaning (30 Dec 2026): "who is in the Midwest hydrogen hub?" was looked up in
# the hub list only and answered "none", while the alliance itself is a record.
NOTHING_FOUND_NOTE = (
    "An exact lookup of the database for this question matched no record (a count of 0). It may "
    "have looked in the wrong place, for example for a hub when the name is an organization's. "
    "If the sources above answer the question, answer from them. If they do not, say plainly that "
    "Compass has none, and never present a source as a match when it does not fit the question.")


def format_sql_answer(question: str, sql: str, cols: list[str],
                      rows: list[tuple], on_usage=None) -> str:
    """Phrase the query result as a concise answer. The number/list is EXACT
    (it came straight from the database), so the answer can be authoritative."""
    table = " | ".join(cols) + "\n" + "\n".join(
        " | ".join(str(v) for v in r) for r in rows[:100])
    resp = _get_client().messages.create(**apply_model_rules(dict(
        model=HAIKU,   # only puts an exact result into a sentence (30 Nov 2026)
        max_tokens=800,
        system=(
            "You state the result of a database query in plain English. The "
            "numbers are exact (computed directly from the database), so be "
            "definitive — do not hedge about completeness. Lead with the answer. "
            "If the result is a list, present it clearly. If the result is empty "
            "or zero, say so, and note it may mean nothing in the database matched "
            "the filter (for example, a name that isn't in the database) rather "
            "than asserting a true count of zero.\n"
            "IMPORTANT: Never explain how the SQL query works, what filters or "
            "ILIKE patterns were used, or comment on potential false positives in "
            "the matching. Just state the answer directly."
        ),
        messages=[{"role": "user", "content":
                   f"Question: {question}\n\nSQL run:\n{sql}\n\nResult:\n{table}"}],
    ), effort="low"))
    tell_usage(on_usage, HAIKU, resp)
    return declined(resp) or "".join(b.text for b in resp.content if b.type == "text")


def sql_answer(question: str, sql: str) -> str:
    """Convenience: run a planned SQL query and return the phrased answer."""
    cols, rows = run_sql(sql)
    return format_sql_answer(question, sql, cols, rows)


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "How many universities are in Texas?"
    mode, sql = plan(q)
    print(f"Q: {q}\nrouted to: {mode}")
    if mode == "sql":
        print(f"\nSQL:\n{sql}\n")
        print(sql_answer(q, sql))
    else:
        print("(would use the RAG semantic path)")
