# COMPASS - Plan to build the new database, connect it and test it (draft, 2 Dec 2026)

Builds the design in `docs/DATABASE_NEW_DESIGN.md` (26 tables). The new database is built
**next to the current one**; the platform keeps running on the current one until the switch
day. Points from `docs/CHECKLIST.md` are named by their section where a task closes them.

Owners: **N** Nouhaila, **I** Ismail, **N + I** together, **G** a GHUS decision.
Each phase ends with its tests, a short report and a stop for approval before the next one
(AGENTS.md rule 8). Every new script runs as a dry run unless told otherwise (rule 3).

---

## Phase 0 - Agree before building

| # | Task | Owner | Done when |
|---|---|---|---|
| 0.1 | Go through the design with Ismail: the 26 tables, the rules for city, topic, units and sources | N + I | Both agree, written in the design document |
| 0.2 | Settle the open decisions: remove `actor_fact`; the 12,429 imported facts (5 kinds kept, the rest archived?); category fields as columns or JSON; one sector rule for all record types; Imported status; `partnership_profile` (keep, move into columns, archive); hub narratives | G + N + I | Each answered in the design document |
| 0.3 | Fix the seven design gaps found on 2 Dec: migration ledger, hub narratives, `record_source` with an optional field name and `source.trust_tier`, a page store and seen domains for the web agent, scores in `run_item`, `sector.code` and `is_thematic`, the account columns (`auth.users` link, `sessions_valid_after`, `dedupe_key`, `cost_basis`, `trigger`) | N | Design document updated |
| 0.4 | Choose the schema name for the new tables (e.g. `directory`; not `compass`, which already holds the accounts) and decide that it is **not** exposed to Supabase's web API | N + I | Written in the design document |
| 0.5 | Decide the database users: one for the platform, one read-only for Ask's AI-written SQL, one writer for the backend writers, instead of `postgres` everywhere | N + I | Users and their rights listed |
| 0.6 | Freeze new work on the current database: only bugs that affect users get fixed there | N + I | Agreed |

## Phase 1 - Create the tables (local copy first)

| # | Task | Owner | Done when |
|---|---|---|---|
| 1.1 | Write the schema as numbered migration files in `ghus-backend/migrations/proposed/`: the schema, the 26 tables, their keys and links | N | Files reviewed by Ismail |
| 1.2 | Add the reference data: the 12 categories and their types with definitions (no `aggregate`, rule 5), the sectors, the 51 states with regions and other spellings, the US cities | N | Counts match today's lists. **3 Dec: done except sectors** (migration 003: 12 categories, 69 types, 51 states, 108 other spellings, 32,058 cities); sectors wait for the name decision |
| 1.3 | Add the indexes: the Directory filters (status, category, sector, state, city, region), the duplicate check (website domain, name), `run_item` by run, `change_log` by record, and Ask's embedding index (`vector` extension) | N | Each Directory filter query uses an index |
| 1.4 | Apply it to the **local copy** (`compass_copy`, 127.0.0.1:54317), not Supabase | N | All tables created, no errors |

## Phase 2 - Rebuild the safety rules

The current database enforces Architecture V2 with triggers (checklist: "New database design
vs the current platform", first point). Each is rebuilt on the new tables, with a test that
tries to break it.

| # | Rule | Tables | Owner |
|---|---|---|---|
| 2.1 | History is only added to, never edited or deleted | `decision`, `change_log`, `usage`, `audit` | N |
| 2.2 | No hard delete, except through the purge job's door | `record` and the record tables | N |
| 2.3 | GHUS notes are written by people only | `record.ghus_notes`, `event.ghus_*` | N |
| 2.4 | Only a person sets Verified or Rejected; the status follows the last `decision` | `record`, `decision` | N |
| 2.5 | No parent loop (an organization can't end up its own parent) | `relationship` | N |
| 2.6 | A link's type must suit its two records (affiliated with: person to organization; organizes: organization to event...) | `relationship` | N |
| 2.7 | The owner of a record does not change once set | `record.owner_user_id` | N |
| 2.8 | Category and type must exist in `category_type`; state in `state` | the record tables | N |

Done when each rule has a test that tries to break it and is refused.

## Phase 3 - Copy the data

| # | Task | Owner | Done when |
|---|---|---|---|
| 3.1 | Write the copy script, old tables to new, dry run by default; it reports what it would copy and what it leaves behind | N | A dry run lists every table with its counts |
| 3.2 | Organizations: the `actor` columns to `record` + `organization`; the imported facts of the kinds kept to their columns; sectors to `record_sector`; parents, members, people links and hub members to `relationship`; city matched to `city_id` | N | 982 organizations, values checked on a sample |
| 3.3 | People, events, hubs (with their narratives) the same way | N | Counts match |
| 3.4 | Sources to `source` + `record_source`; verifications, merges and deletions to `decision`; the person change log to `change_log` | N | Every Verified record has its `decision` row |
| 3.5 | Review, map runs and Data Feed imports: from `review_item`, the queues, `staged_record`, `collection_run`, the subscriptions **and the two SQLite files** (`runs.sqlite3`, `review.sqlite3`) to `review_item`, `request`, `run`, `run_item` | N + I | Every saved map can be reopened |
| 3.6 | Accounts: users, roles, notifications, usage, audit, **with the same user ids** as Supabase Auth | N | The 5 accounts are there with their ids |
| 3.7 | Fix on the way: country "USA" to "United States" (checklist A11); aggregates stay set aside | N | No "USA" left |
| 3.8 | Archive what is not copied (the seven Phase 1 summaries, TRL, raw pages) in a dump file | N | Dump saved with the backups |
| 3.9 | Run the copy on the local copy, then compare old and new: counts per type, 20 records read side by side, every Directory filter gives the same records | N | Comparison report, no unexplained difference |

## Phase 4 - Change the code

On a short-lived branch with a Pull Request for Ismail's review (AGENTS.md allows it for a
large change). Small commits, each with its tests passing.

**4A - The connections**

| # | Task | Owner |
|---|---|---|
| 4.1 | One setting for the schema (e.g. `DATABASE_SCHEMA`), set in both connections: `src/db.py` and `ghus-backend/src/db/session.py` | N + I |
| 4.2 | The new database users (0.5) in the settings: platform, Ask read-only, backend writer | N + I |
| 4.3 | The `compass.` account names (about 89 places) changed to the new schema | N |
| 4.4 | Supabase Storage for uploaded files: the client and its key | N |

**4B - The writers (rule 1: only these two write records)**

| # | Task | Owner |
|---|---|---|
| 4.5 | `agents/discovery/promote.py`: a new record writes `record` + its table, `record_source`, `record_sector`, `relationship` (the parent too, so a unit can be saved with its parent), `change_log`; an existing one gets additions or a `review_item` | I |
| 4.6 | `agents/enrichment/decisions.py`: Verify, Park, Reject, Edit, Delete, Restore, Merge, hub approval write `decision` + `record.status` + `change_log` | I |
| 4.7 | Their "permitted writes" tests rewritten for the new tables | I |
| 4.8 | The backend's table models (`models.py`, `models_v2.py`, 62 tables) replaced by the 26 new ones | I |

**4C - The agents**

| # | Task | Owner |
|---|---|---|
| 4.9 | Explore and Map: its run store moves from `runs.sqlite3` to `request` / `run` / `run_item` / `usage`; save sends the new fields (four place fields, city, topic list, dates as day/month/year) | N |
| 4.10 | Data Feed: template, checks and staging for the new columns; previews and imports in `request` / `run` / `run_item`; files in Storage | I |
| 4.11 | Web agent and updating agent: pages fetched and domains seen in their new home; scores in `run_item`; sources per value in `record_source` | I |
| 4.12 | Hub detection: hubs as records, members as `relationship` | I |

**4D - The pages**

| # | Task | Owner |
|---|---|---|
| 4.13 | Directory (`src/browse.py`): lists, filters, record page (units beneath it, Found by, sources, history), edit, delete, restore, Attended | N |
| 4.14 | Review (`src/review/`): its store moves from `review.sqlite3` to `review_item` / `decision` | N + I |
| 4.15 | Monitor and Updates: requests and runs | N |
| 4.16 | Ask: `src/assemble.py` and `src/embed.py` build `search_doc` from the new tables; `src/retrieve.py` reads them; **the router's table description (`src/router.py`, `SCHEMA`) rewritten** | N |
| 4.17 | Dashboard and Account pages: usage, decisions, my records | N |
| 4.18 | The legacy Streamlit `app.py`: retire it, or accept it stops working | G |

**4E - The tests**

| # | Task | Owner |
|---|---|---|
| 4.19 | The platform's tests (93 files in `tests/`) and the backend's (`ghus-backend/tests/`) changed to the new tables; the test databases (`ghus_v2_*_test`) built from the new migration files | N + I |

## Phase 5 - Connect the platform to the new database and test it locally

**How the connection works:** the code is the same as today; only the settings change. In
`.env`: `DATABASE_URL` points to the local copy, and `DATABASE_SCHEMA` names the new schema.
Going back to the old database is changing those two lines back.

| # | Test | How | Done when |
|---|---|---|---|
| 5.1 | Automatic tests | `pytest` for the platform and for `ghus-backend/` against the new schema on the local copy | All pass |
| 5.2 | Start the platform on the local copy | The `compass-copy-test` entry of `.claude/launch.json`, with the new settings | Every page opens with no error in the log |
| 5.3 | Every button | Go through section 5 of the design document, page by page: Explore and Map, Directory, Review, Monitor, Data Feed, Ask, Dashboard, Account and Admin. Note each result | Every line works |
| 5.4 | The safety rules | Try what must be refused: edit a decision, hard-delete a record, an agent setting Verified, an agent writing GHUS notes, a parent loop | Each is refused |
| 5.5 | Ask | Re-run the questions of the last Ask test (`docs/COMPASS Ask test - Soil health and phosphate brief.pdf`) and a set of structured questions ("how many universities in Arizona?") on old and new | Same or better answers |
| 5.6 | Explore and Map | One small paid map with a cost cap agreed first: cards, save (a new record, an existing one, a unit with its parent), download | Records saved in the right tables |
| 5.7 | Data Feed | Import a sample file for each record type: preview, confirm, withdraw | Rows land in the right columns |
| 5.8 | Accounts | Sign in, invite a test user, change a role, sign out everywhere | All work, with the same accounts |
| 5.9 | Speed | Time the Directory, a record page and Ask on old and new | New is not slower |

## Phase 6 - Rehearse on a copy of the real setup

| # | Task | Owner | Done when |
|---|---|---|---|
| 6.1 | Fresh backup of Supabase (`C:\Users\Ismail\GHUS-data\backups` or `~/compass-db-copies/`) | N | Backup checked |
| 6.2 | Create the new schema on Supabase (a numbered migration, approved by one of you, the other told, recorded in `architecture_v2_migration_ledger`); the platform still runs on the old tables | N + I | Schema there, platform unchanged |
| 6.3 | Run the copy script on Supabase into the new schema | N | Comparison report as in 3.9 |
| 6.4 | A test Render service on the branch, pointing to the new schema | N | It runs |
| 6.5 | The team tries it for a day: the button list of 5.3 on real data | N + G | Every problem is fixed or written down |

## Phase 7 - Switch over (one day)

| # | Task | Owner |
|---|---|---|
| 7.1 | Tell the team the time; pause saving (no maps, imports or edits) for about an hour | N |
| 7.2 | Fresh backup | N |
| 7.3 | Final run of the copy script (it brings what changed since 6.3); comparison report | N |
| 7.4 | Merge the Pull Request into `main`, deploy on Render with the new settings | N + I |
| 7.5 | Quick check of the main buttons (sign in, Directory, a record page, Ask, open a map) | N |
| 7.6 | Record the switch in the ledger; set the old tables to read-only | N |
| 7.7 | If something important fails: put the old settings back on Render and redeploy the previous version; the old tables are untouched | N + I |

## Phase 8 - After the switch

| # | Task | Owner |
|---|---|---|
| 8.1 | Watch the logs and the team's reports for a week | N |
| 8.2 | Keep the old tables read-only for a month, then archive them in a dump and remove them (with a backup and the ledger) | N + I |
| 8.3 | Update AGENTS.md (application shape, tables), the handoff and the checklist | N |
| 8.4 | Remove the SQLite files and the server's file folder once nothing reads them | N |
