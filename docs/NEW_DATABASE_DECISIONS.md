# New database - decisions and changes

The record of every decision taken for the new database and every change made to it, newest
last in each section. Kept up to date as we go. Errors and conflicts found along the way are
in `docs/CHECKLIST.md`; the design is `docs/DATABASE_NEW_DESIGN.md`, the plan
`docs/DATABASE_NEW_BUILD_PLAN.md`, the page-by-page work `docs/NEW_DATABASE_PAGE_BY_PAGE.md`.

Status words: **Done** (built and applied), **Written** (in a file, not applied), **On hold**,
**Open** (to decide).

## 1. Decisions

| Date | Decision | Why | Where | Status |
|---|---|---|---|---|
| 2 Dec | Start clean: agree tables and data fields first, load from the two spreadsheets, then enrich | Old import errors were slower to fix than to rebuild (team meeting) | - | Done (agreed) |
| 2 Dec | Organization category and category type stay reference tables | One list for the agent's prompt, the dropdowns, the Data Feed checks and Review | 002 `category`, `category_type` | Done |
| 3 Dec | Build the new database from scratch in a **separate Supabase project, US East** (`rkpgdvplechkqlhbxoej`), schema `directory`, reached through `NEW_DATABASE_URL`; the live database and its settings stay until switch day | A clean build next to the live one; same region as Render (Virginia) | `.env` | Done |
| 3 Dec | Nouhaila owns the build; no need to tell Ismail about it | Her decision | - | Done |
| 3 Dec | The first project (US West) deleted | Region mismatch with Render | - | Done |
| 3 Dec | One column per data field of "Field definitions.docx", with its definition as the column comment, plus the columns the platform needs | The approved data fields are the contract | 001 | Done |
| 3 Dec | Sectors and topics are list columns on each record (no record-sector table) | Simpler; filters still work | 001 | Done |
| 3 Dec | `state` and `us_city` reference tables kept | State filter and region; city spelling and map coordinates | 002, 003 | Done |
| 3 Dec | The new project keeps its own migration ledger (`directory.migration_ledger`) | Approved by Nouhaila | 000 | Done |
| 3 Dec | Only the 69 active category types copied (37 old inactive ones left out) | They match the field definitions | 003 | Done |
| 3 Dec | A city name is not unique within a state (84 Census pairs, e.g. two "Mount Olive" in Alabama); the Census ID is | The Census list has them | 003 | Done |
| 4 Dec | The code for the new database goes on **one branch, `new-database`**, page by page; it goes into `main` only on switch day, together with the database settings on Render; `main` is brought into the branch from time to time | Render runs the live platform from `main` | branch `new-database` | Done (in use) |
| 4 Dec | Pages are tested with a **sample copied read-only from the live database** (test data only, removed before the real load) | Realistic checks before the real load | `copy_sample.py` | Done |
| 4 Dec | The 356 original-mapping events are to be deleted: not copied | Team plan | `copy_sample.py` | Done |
| 4 Dec | Sectors: today's 8 active names as they are (Agriculture, Water, Energy Transition, Healthcare, Artificial Intelligence, Mining, Specialty Chemicals, Sustainability) | Matches the live data; a name can be changed later | 005 | Done |
| 4 Dec | The partnership profiles (28 organizations, June 2026) are dropped | Original-mapping data; no agent fills them | Ask, Directory | Done |
| 4 Dec | People are in Ask | Part of what the new design is for | `src/assemble.py` | Done |
| 4 Dec | Ask's AI-written SQL is told never to select email or phone | Privacy | `src/router.py` | Done |
| 4 Dec | Approved hubs show as Verified in the Directory; the page keeps its two origin labels for now | The page knows those words | `src/browse.py` | Done |
| 4 Dec | **Keep the history of a record removed for good**: its decisions (with the copy taken at deletion) and change log stay, keeping the record's id; the removal itself is written to `audit` | Who deleted what and why stays known, as `deleted_record` does today | 004 | Done (applied 4 Dec) |
| 4 Dec | **`source_ref` on record**: which map, import or Review item brought each record (`map:<id>`, `datafeed:<id>`, `review:<id>`), as `record_owner.source_ref` does today | "Brought in by which map", "My Records"; until maps move into `request`/`run`/`run_item` | 006 | Done (applied 4 Dec) |
| 4 Dec | Invitation history (accepted, revoked, by whom) goes in `audit`, not a new table | `app_user` keeps the current state | - | Agreed (to build with accounts) |
| 4 Dec | The sample wipe switches the safety rules off for its own transaction only, and removes the sample's history too | Test data, including its history, must be removable before the real load | `copy_sample.py --wipe` | Done (tested) |
| 4 Dec | This log is kept up to date with every decision and change | Asked by Nouhaila | this file | Done |
| 4 Dec | Explore and Map's reading side on the new database: the sector list, and the "already in the Directory?" check with the same rules (same website, same or other name, close name, event within 7 days, person with organization; a deleted record still matches and says who deleted it) | Next page after Ask and the Directory | `src/datafeed/matching.py`, `src/db.py`, `src/datafeed/service.py` | Done (`4ade04b`) |
| 4 Dec | Every connection the platform opens goes through one helper that points it at the new tables and sets the time limit | One place; the Data Feed and Browse had their own | `src/db.py` `apply_session_settings` | Done (`4ade04b`) |

## 2. On hold

| Since | What | Waiting for |
|---|---|---|
| 3 Dec | City and state fixes (other spellings, common names, places added by hand, state abbreviations, city-in-its-state rule, region from the state) | Your go-ahead |
| 3 Dec | US territories (Puerto Rico...) in the state list | Decision |

## 3. Open

| Raised | Question |
|---|---|
| 4 Dec | Who writes records in the new database: one new writer module, and AGENTS.md rule 1 updated to name it; tell Ismail? |
| 4 Dec | Accounts in the new project: your own user now for testing; re-invite the team on switch day? |
| 4 Dec | `hub_assignment_evidence` (why an organization is or is not in a hub): decide when hub detection is rebuilt |
| 4 Dec | `discovered_domain` (websites the agents already read): decide when the Updating agent is rewritten |
| 4 Dec | Origin word "Imported" or "Original Mapping" (2 Dec renaming) |
| 4 Dec | The 48 hubs are copied as Approved: confirm for the real load |
| 4 Dec | Review Results has four card kinds with no review kind in the new design (a link between organizations, hub membership, a location that could not be placed, "please verify"): add four kinds or one generic "Proposal" kind |
| 4 Dec | Do the agents keep running as separate backend commands (the bridge stays) or inside the platform? |
| 4 Dec | Who rewrites what the agents write (`agents/collection`, `agents/discovery`, about 30,000 lines of backend code on the old working tables)? |
| 4 Dec | `run_item.outcome`: add `Updated existing` (Import History counts new and matched apart) and `Withdrawn` (today a rejection with a fixed reason)? |
| 4 Dec | Data Feed's original files: rebuild the Excel sheet from the `run_item`s, or keep them in a Supabase Storage bucket? (Today on the server's disk, emptied on redeploy) |
| 4 Dec | Dashboard spending: from `run.cost_usd` only, or every AI call in `usage` (Ask and the Directory included)? |

## 4. Changes made

### To the new database (US East project)

| Date | Change | Ledger |
|---|---|---|
| 3 Dec | 000 schema `directory` and the migration ledger | 000 |
| 3 Dec | 001 records: `record`, `organization`, `event`, `person` | 001 |
| 3 Dec | 002 the other 21 tables (hub, reference lists, accounts, requests and runs, sources, links, history, review, Ask) | 002 |
| 3 Dec | 003 reference lists: 12 categories, 69 types, 51 states, 108 spellings, 32,058 cities | 003 |
| 4 Dec | 005 the 8 sectors | 005 |
| 4 Dec | Test sample written: 50 organizations, 8 events, 7 people, 48 hubs, 41 hub links | (data, not a migration) |
| 4 Dec | Ask's index built for the 113 sample records | (data) |
| 4 Dec | 004 safety rules: updated_at, change log, purge guard, history append-only, names in step, history kept after purge (28 triggers) | 004 |
| 4 Dec | 006 `record.source_ref` | 006 |

### To the code (branch `new-database` unless said)

| Date | Commit | Change |
|---|---|---|
| 3 Dec | `c653545` (on `main`, not pushed) | Migrations 000-003, generator scripts, design, plan, checklist |
| 4 Dec | `9ff8f45` | Migration 005, migration 004 draft, the sample copy script, connection and page reports |
| 4 Dec | `5be33d7` | Ask COMPASS on the new database (`src/db.py`, `assemble.py`, `embed.py`, `retrieve.py`, `router.py`) |
| 4 Dec | `bc15ed3` | Ecosystem Directory lists and card on the new database (`src/browse.py`) |
| 4 Dec | `3ee4fa1` | Migrations 004 (with history kept) and 006 applied, sample wipe with the rules on, this decision log |
| 4 Dec | `4ade04b` | Explore and Map's reading side: matching and sector lists on the new database, one connection helper |
