# New database - what each page needs (4 Dec 2026)

Pages traced from the screen to the database: the requests each page makes
(`frontend/`), the routes that answer them (`backend/app.py`), and every table they read
or write. Old table -> new table, file by file. No code changed.

## Common to all three pages (do first)

| # | Change | Where | Why |
|---|---|---|---|
| C1 | Point the connection at the new tables: `search_path = directory` on every connection | `src/db.py` (one place) | The code writes `FROM organization`, not `FROM directory.organization`; with the search path set, unqualified names find the new tables, and an old name (`actor`) fails loudly |
| C2 | One place that turns the new words into the ones the screens use, and back: status ("Verified" / "verified"), category (display name / code `university_academic`), country ("United States" / "USA"), region (name / `northeast`) | new small module, e.g. `src/labels_v3.py` | The new tables store the words of the field definitions; the screens and filters use the old codes |
| C3 | **Sectors must be filled** | migration (decision on hold) | The Directory filter, the Map's sector choice (`auto_sector`) and its request form all read the sector list; it is empty |
| C4 | Records to test with | copy script, or a handful of test records | All three pages are empty without records: nothing can be checked |
| C5 | Stop hiding failures: built-in lists shown when the database fails | `backend/app.py` `_fallback_sectors`, `src/review/taxonomy.py` | Otherwise a broken page looks fine (see the connection test) |

## 1. Ask COMPASS - read only, the smallest

What it does: two searches over `search_doc` (by meaning and by words), live facts for
the records found, and for counting questions ("how many universities in Texas") the AI
writes a SQL query from a description of the tables (`src/router.py`).

| File | Reads today | Reads in the new database | Change |
|---|---|---|---|
| `src/retrieve.py` | `search_doc` (entity_id, entity_type, name), `actor_read` (live check), `event` | `search_doc` (record_id only) joined to `record` (type, name, status, deleted, merged), `organization`, `event` | Rewrite the 4 queries (~60 lines) |
| `src/router.py` | The table description the AI writes SQL from: `actor_read`, `hub`, `hub_actor`, `event`, `partnership_profile`, with old codes | `organization`+`record`, `hub`, `relationship` (member of hub), `event`, `person` | Rewrite the description (`SCHEMA`) and test the counting questions again |
| `src/assemble.py` | Builds each record's text for the index from `actor_read`, `partnership_profile`, `hub`, `hub_actor`, `event`, `region_state`, `actor_category_definition` | `organization` (now with all 75 fields), `event`, `person` (new: people were not in Ask), `hub`, `relationship`, `state` | Rewrite (~200 lines); richer text than today |
| `src/embed.py` | Writes `search_doc` (entity_id, entity_type, name...) | `search_doc` (record_id, doc_text, embedding, content_sha256) | Small change; needs the Voyage key to rebuild |
| `backend/app.py` `_ask_visible`, `_deleted_ids` | Deleted records from `deleted_record` (accounts store) | `record.deleted_at` | Small |
| Parked map results | SQLite map file | unchanged | None |

Gaps in the new design:
- **`partnership_profile`** ("why valuable for UM6P", "key entry points", ~28 records) has no
  place in the new tables; Ask and the Directory both use it. Decide: a column on
  organization, or drop it.
- Ask's cost is recorded through the accounts code (`usage_event` -> new `usage`); only works
  once accounts are moved too (otherwise Ask still answers, the cost is not recorded).

Estimate: 5 files, read only, no writer involved. **Can be done first.**

## 2. Ecosystem Directory - reads are one file, the buttons are the writer

### Reads (the four tabs and the card)

| What | Reads today (`src/browse.py`) | New database |
|---|---|---|
| Organizations list | `actor_read` + `actor` (notes) + `actor_category_definition` + `region_state` + `region_definition` + `partnership_profile` + `hub_actor`/`hub` (hub names) + `actor_sector`/`sector` + `actor_fact` (GHUS edits) | `record` + `organization` (one row has everything: sectors, notes, edits are in the row) + `relationship` (member of hub) + `category`, `state` |
| Removed organizations | `actor` + `actor_verification_event` | `record` + `decision` (action "Remove from directory") |
| Organization card | `actor_fact` + `source` (sources per field), `actor_verification_event` (history), `entity_edge` + `event` + `actor` (links) | `record_source` + `source`, `decision` + `change_log`, `relationship` |
| Hubs | `hub` + topics + `hub_actor` count | `hub` + `relationship` count |
| Events | `event` + `actor_read` (host) | `event` (organizers are in the row) + `relationship` |
| People | `person` + `person_fact` (title...) + `actor_person` + `actor_read` + `region_state` | `person` (title, organization in the row) + `relationship` |
| City list for the filter | `us_city_coord` | `us_city` |
| Sectors per organization (app.py) | `sector`, `hub_sector` | `organization.primary_sector`/`other_sectors` |

Change: rewrite `src/browse.py` (674 lines) - simpler than today, because the new rows hold
what took six joins and `actor_fact` lookups. Plus the helpers in `backend/app.py`
(`_sector_code_to_name`, `_sectors_by_hub`, `_deleted_ids`).

### Buttons (Edit, Verify, Remove, Restore, Delete, Restore deleted)

Today every button goes `backend/app.py` -> the admission bridge (a separate backend
process) -> `ghus-backend/agents/review/admission.py` -> `ghus-backend/agents/enrichment/decisions.py`
(2,847 lines), which writes `actor`, `actor_fact`, `actor_fact_current_pointer`,
`actor_sector`, `actor_verification_event`, `deleted_record`, `entity_edge`, `hub_actor`,
`record_verification`, `review_item`, `review_item_decision`, `fact_resolution`,
`fact_corroboration`, `staged_record`.

In the new database each button is one short transaction:

| Button | Writes |
|---|---|
| Edit | the changed columns of `organization`/`event`/`person` (change_log is written by the database itself, migration 004) |
| Verify | `record.status`, `decision` (Verify) |
| Remove / Restore | `record.status`, `decision` |
| Delete / Restore deleted | `record.deleted_at`, `deleted_by`, `purge_after`, `decision` (with the snapshot) |

Change: a new writer (one module, a few hundred lines) instead of `decisions.py` for these
buttons. **AGENTS.md rule 1 says only `promote.py` and `decisions.py` may write records**:
a new writer needs that rule changed, and both files are Ismail's.

Estimate: reads 2 files; buttons 1 new module + the routes in `backend/app.py`.

## 3. Explore and Map - research unchanged, saving is the long chain

| Part | Today | New database | Change |
|---|---|---|---|
| Planning, web research, Verify, people research, export | AI and the web; no database | unchanged | None |
| Maps, cards, budgets | SQLite file (`src/map_agent/run_store.py`) | can stay in SQLite for now (the design moves them to `request`/`run`/`run_item` later) | None now |
| Sector choice for a request (`discovery_brief.sectors`, `auto_sector`) | `sector` | `sector` | Works once sectors are filled (C3); column names to check |
| "Already in the Directory?" on cards (`src/datafeed/matching.py`) | `actor`, `event`, `person`, `actor_person`, `deleted_record`, `user_profile` | `record` + `organization`/`event`/`person` + `relationship` | Rewrite the matching queries |
| **Save to Directory** | 5 stages: `src/map_agent/save.py` -> Data Feed `service.validate_manual` / `confirm` (`src/datafeed/service.py`, `reference.py`) -> backend `agents/datafeed/stage_import.py` (writes `scrape_run`, `search_candidate`, `staged_record`, `event_review_queue`, `person_review_queue`) -> `agents/review/admission.py` (`review_admission_decision`) -> `agents/discovery/promote.py` (2,426 lines; writes `actor`, `actor_fact`, `actor_sector`, `actor_person`, `event`, `event_sector`, `person`, `hub_actor`, `review_item`, `index_dirty`...) | one transaction: `record` + `organization`/`event`/`person` + `source` + `record_source` + `relationship` (a person's organization, an event's organizers) | A new save writer; `save.py` maps a card's fields onto the new columns (most names now match the agent's data fields) |
| Parked cards for Ask | SQLite | unchanged | None |

Estimate: 2 files of reads (matching, sectors), and the save writer. The save writer and the
Directory buttons' writer are the same new module (both save or change a record).

## Order I would suggest

1. Common steps C1-C5 (C3 and C4 need decisions: sector names, and copy or test records).
2. **Ask** (5 files, read only) - proves the connection, the search index and the new columns.
3. **Directory reads** (`browse.py`) - the four tabs and the card.
4. **The new writer**, then the **Directory buttons** and **Explore and Map Save** on it -
   after the rule 1 question is settled with Ismail.

Not covered here: Monitor and Update, Data Feed imports, Review Results, accounts, hubs'
detection, the Updating agent (they share the writer and the agents' working tables).
