# New database - connection test (4 Dec 2026)

Two checks, no code changed, nothing written to either database. The new database is the
US East Supabase project (`directory` schema, migrations 000-003 applied).

## Test 1 - can the platform reach it?

Run with the platform's own connection code (`src/db.py`), from this laptop.

| Check | Result |
|---|---|
| Connects through the Session pooler (`aws-2-us-east-1.pooler.supabase.com`) | OK - PostgreSQL 17.12 |
| Encrypted (SSL) | OK - in use. `sslmode` is not set, so it is the default `prefer`: it would fall back to unencrypted if SSL failed. `sslmode=require` would forbid that |
| Sees the new tables | OK - 26 tables in `directory`, ledger 000-003 |
| Reads them | OK - 12 categories, 51 states, 32,058 cities, 0 records |
| pgvector (for Ask) | OK - 0.8.2 |
| Read-only connection refuses writes | OK |
| Speed | Simple query 40 ms (slowest 93 ms), new connection 276 ms, city lookup by name 175 ms (no index on the name alone) |

Not tested: the connection from Render (that means changing a live setting; left for switch day).

## Test 2 - what breaks when the platform runs on it?

The platform ran locally (port 8040) with all eight database settings on the new database
(`DATABASE_URL`, `DATAFEED_`, `REVIEW_ADMISSION_`, `DISCOVERY_REQUESTS_`, `BROWSE_`,
`GHUS_ACCOUNTS_`, `REVIEW_SOURCE_`, `COPY_DATABASE_URL`), with the AI keys blank, Map research,
purge, e-mail and login off, and throwaway Review/Map files. Every page's data request
without an id was called (37 of 45); the 52 write requests were not called.

It starts, and the screens load, but **no page can read or save records**: the code looks
for the old table names in `public` (`actor`, `event`, `person`, `hub`, `sector`...), and the new
database has none of them.

| Page | What happens |
|---|---|
| Dashboard | Opens. Spending fails ("could not be read"); Recent Requests fails |
| Ecosystem Directory | "This list could not be loaded" on all four tabs (Organizations, Hubs, People, Events): tables `actor`, `hub`, `person`, `event`, `sector` not found |
| Explore and Map | Opens; maps live in a separate SQLite file, so the list itself works. The request options fail (the backend looks for `collection_run`); saving a map's results writes to the old tables |
| Monitor and Update | Requests and update requests fail (backend: `collection_run`, `scrape_run`) |
| Data Feed | The template opens (it is in the code). Import history says "unavailable" (`scrape_run`). An import writes to the old tables |
| Review Results | Opens, empty (candidates are in the SQLite review file). **Hides the failure:** the category list and the sector list show built-in lists from the code (`_fallback_sectors`, `src/review/taxonomy.py`), not the database - e.g. "Energy" and "Chemistry", which the database does not have |
| Ask COMPASS | Not run (needs a question and the Voyage key); reads `search_doc`, which is now `directory.search_doc` |
| Accounts | Not run (login is off locally); the accounts code reads and writes `user_profile`, `invitation`, `notification`, `record_owner`, `usage_event`, `audit_event` |

Several requests answer "OK" with an empty list when the database fails (cities, removed
records, Directory activity, discovery actors): an empty page is not proof that it works.

## Size of the code work

A scan of the code (tests and migrations excluded) for SQL that names a live table:

| Area | Files | Live tables read | Live tables written |
|---|---|---|---|
| `ghus-backend/agents` (agents, save path, Verify, Data Feed import, hubs) | 86 | 48 | 47 |
| `ghus-backend/scripts` | 29 | 27 | 5 |
| `src/accounts` | 2 | 16 | 6 |
| `src/review` | 1 | 24 | 0 |
| `src/datafeed` | 3 | 13 | 0 |
| Other `src`, `backend`, `scripts` | 17 | up to 24 | 1 |
| **Total** | **138** | **67 of the 74 live tables and views** | |

This is a floor: about 50 backend files use SQLAlchemy models, whose queries do not name the
tables in SQL. The earlier estimate (63 code files) was too low.

Most-used tables: `actor` (50 files), `hub` (28), `sector`, `hub_actor`, `actor_fact` (22 each),
`search_candidate` (18), `actor_sector` (15), `actor_update_subscription` (14).

## Would compatibility views help?

Views in the new database with the old names (`actor` showing `organization` + `record`, and
so on) would let the **Directory, Ask and Review reads** work with few code changes: `actor`,
`event`, `person`, `hub`, `sector`, `actor_sector`, `hub_actor`, the category lists,
`region_state`, `us_city_coord`.

They do not help the agents. About half the tables the code uses are the agents' own working
tables, with no one-to-one table in the new design (`actor_fact` 22 files, `search_candidate`
18, `scrape_run` 13, `collection_run` 12, `staged_record` 12, `actor_fact_current_pointer`,
`field_proposal`, `fact_resolution`...). The new design replaces them with `request`, `run`,
`run_item`, `review_item`, `change_log`. Every agent that writes (the 86 files above) has to
be rewritten for the new tables, views or not.

So the code work is in two parts:
1. **Reads** (Directory, Ask, Review lists, filters): views, or rewriting about 20 files.
2. **Agents and writers** (Explore and Map save, Verify/Park/Reject/Delete, Data Feed import,
   Updating agent, hubs, accounts): a rewrite on the new tables, about 90-120 files. This part
   belongs to Ismail's code (rule 1 writers `promote.py` and `decisions.py`) and to the Map
   agent's save path.
