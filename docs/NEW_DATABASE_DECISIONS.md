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
| 3 Dec | Sectors and topics are list columns on each record (no record-sector table) | Simpler; filters still work | 001 | Done; **replaced 7 Dec** (records link to sectors) |
| 3 Dec | `state` and `us_city` reference tables kept | State filter and region; city spelling and map coordinates | 002, 003 | Done |
| 3 Dec | The new project keeps its own migration ledger (`directory.migration_ledger`) | Approved by Nouhaila | 000 | Done |
| 3 Dec | Only the 69 active category types copied (37 old inactive ones left out) | They match the field definitions | 003 | Done |
| 3 Dec | A city name is not unique within a state (84 Census pairs, e.g. two "Mount Olive" in Alabama); the Census ID is | The Census list has them | 003 | Done |
| 4 Dec | The code for the new database goes on **one branch, `new-database`**, page by page; it goes into `main` only on switch day, together with the database settings on Render; `main` is brought into the branch from time to time | Render runs the live platform from `main` | branch `new-database` | Done (in use) |
| 4 Dec | Pages are tested with a **sample copied read-only from the live database** (test data only, removed before the real load) | Realistic checks before the real load | `copy_sample.py` | Done |
| 4 Dec | The 356 original-mapping events are to be deleted: not copied | Team plan | `copy_sample.py` | Done |
| 4 Dec | Sectors: today's 8 active names as they are (Agriculture, Water, Energy Transition, Healthcare, Artificial Intelligence, Mining, Specialty Chemicals, Sustainability) | Matches the live data; a name can be changed later | 005 | Done; **replaced 7 Dec** (7 priority sectors) |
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
| 7 Dec | **One writer for the new database**: every change to a record (Directory buttons, Review decisions, Map Save, Data Feed, agents, purge) goes through one module, one transaction per change, with who made it named (account or agent) so the safety rules log it | One set of rules instead of a copy per page; `promote.py` / `decisions.py` know only the old tables | `writer/` (to build) | Decided |
| 7 Dec | The writer lives in its own package, **`writer/` at the repository root** | Pages and agents can both import it directly; in `src/` it would be a frontend writer, in `ghus-backend/agents/` the pages could reach it only through the bridge (seconds per click) | `writer/` | Decided |
| 7 Dec | `promote.py` and `decisions.py` stay the live database's writers until switch day, unchanged | The live platform keeps working | - | Decided |
| 7 Dec | **AGENTS.md rule 1 changed**: `writer/` for the new database, the two backend writers for the live one until switch day | The rule named only the old writers | `AGENTS.md` | Done (not committed) |
| 7 Dec | **Sector list in three kinds**: the 7 **UM6P Priority Sectors** (Agriculture, Water, Energy, AI & Data, Mining, Specialty Chemicals, Health), **Verified** sectors added by the team (Finance and Investment first; Chemistry and others the team expects to map, to define now), and **Suggested** ones waiting for a person. Each has a definition, examples included and what belongs elsewhere | Meeting with Fatima Zahra and Ismail on Zahra's sectors document; Compass reads the list before naming a sector (no "AgTech" next to Agriculture) | migration 009 (to write) | Agreed (meeting) |
| 7 Dec | **A sector not on the list is Suggested**, with a definition Compass writes; a person approves it, edits its name or rejects it where it appears (a text box). What happens to rejected ones is open. A monthly 10-minute admin review of new sectors comes after the pilot | Stops sector sprawl and near-duplicates | Review, Explore and Map | Agreed (meeting) |
| 7 Dec | **Sustainability is not a sector**: Fatima Zahra relabels its records in the spreadsheet (e.g. Colorado State Water Center → Water) and deletes the ones not needed before the load | Data clean-up, before the load | spreadsheet | Agreed (meeting) |
| 7 Dec | **Investors and banks**: their sector is what they fund, never "Finance"; one with no other sector is **Finance and Investment**. Investment focus stays free text and Ask searches it | Consistency between VC firms and banks; "a VC firm in real estate" must still be found | Ask, prompts | Agreed (meeting) |
| 7 Dec | **One record per organization, whatever the sector.** Three checks on Save: (1) is the organization already in the Directory (name, not word for word; website; state; no sector)? If not, a new record and stop. (2) Does it already have this map's sector? If not, add the sector, never overwrite. (3) Is the item itself (lab, accelerator, event, person) already there? Then keep it once | Five people mapping UC Davis must not make five records | `writer/`, matching | Agreed (meeting) |
| 7 Dec | **Primary Sector** = the sector of the first map that found the organization, set by the code, never changed by a later map. **Other Sectors** = every other sector on the list it really works in, found the first time it is mapped, no limit. A later map's sector not yet on the record is added. Both count equally in Ask, the Directory filters and hubs; the Directory list shows "Water +3". Renaming the two fields (e.g. one "Sectors") is parked | Ask must find an organization by any of its sectors | 009, prompts, Ask, Directory | Agreed (meeting) |
| 7 Dec | **Parent organization pages**: only an organization that is a parent gets a section listing the verified organizations, events and people linked to it as parent, grouped by the sector of the map that found them, then by category, each clickable to its own page. A child's page has no such section; an event or person with no parent stands alone; the Directory's tabs stay as they are | One place to see everything mapped at UC Davis | Directory card | Agreed (meeting) |
| 7 Dec | **No parent organization is created automatically**: it is linked only if it is already in the Directory | Avoid empty records | `writer/`, prompts | Agreed (meeting) |
| 7 Dec | **Highlighted topics**: each map's topic is added to the records it verified, the way sectors are; no "Found for" field shown, the link to the maps stays in the back end | Keep what each organization was mapped for | to design | Agreed (meeting); how open |
| 7 Dec | **Description is about the organization only**, never the mapped sector (reverses the 2 Dec "descriptions fit the mapped sector"); Fatima Zahra adds a description prompt to her document. Current Activities may be dropped | A second map must not need a second description | prompts | Agreed (meeting) |
| 7 Dec | Match Reason / Match Strength: kept for now; moving them to the map link is for us to decide, not done if it breaks anything | Fatima Zahra | - | Agreed (meeting) |
| 7 Dec | Enrichment of the spreadsheet: Fatima Zahra deletes the rows not needed first, then Claude fills the simple fields (city, state, country, region, description) in batches of about 20, she checks them, then Ismail's enrichment agent does the last pass. Ismail sends the spreadsheet as it is and the agent's prompts | Cost: about $80 for 500 organizations with the agent alone | outside the platform | Agreed (meeting) |
| 8 Dec | **Parent links and hub members share one table, `relationship`**, told apart by `type` (`unit of`, `organizes`, `affiliated with` for parents; `member of hub` for hubs). No new table for parents; the parent page is a query on it | Every link gets the same duplicate check, source and "who saved it" | 002 (exists) | Decided |
| 8 Dec | **Roles are migration 007** (admin, editor, viewer, the live platform's permissions); the sector tables move to **009** (008 is the person-name fix) | `directory.role` was empty, so no account could be added | 007 | Done |
| 8 Dec | **The writer starts with the Directory buttons**: Verify, Reject, Park, Remove, Restore, Edit, Delete (kept 30 days), Restore deleted. Each is a person's action: active account, role checked in the writer (review.decide, records.edit, records.remove, records.delete_permanent) | They need neither migration 008 nor the agents | `writer/directory.py` | Built, tested locally |
| 8 Dec | Restore to the Directory puts back the status the record had before it was removed (from change_log); Pending review when unknown | Today Restore always shows Verified | `writer/directory.py` | Proposed |
| 8 Dec | An Edit saves only the fields whose value really changes, and an emptied field is saved as empty (not "") | No empty history rows | `writer/directory.py` | Proposed |
| 8 Dec | **The Directory's routes call the writer** (through `src/directory_writes.py`, which turns the page's fields into the new columns); the admission bridge is no longer used for these buttons on this branch. A button needs a signed-in account; without one nothing is saved ("sign in") | One writer; the branch reads only the new tables already | `backend/app.py`, `src/directory_writes.py` | Done (not committed) |
| 8 Dec | Fields the new tables keep differently are refused with a reason, not guessed: an event's Location (now venue, city, state), event notes (now Attended, Who attended, Presented, Recommend), people's GHUS Notes (none) | Never invent data (rule 7) | `src/directory_writes.py` | Proposed |
| 8 Dec | Owner notifications ("a record you brought in was edited / deleted") are not sent from these buttons for now: they read the old accounts tables | Come back with the accounts move | - | Proposed |
| 8 Dec | **Migration 008: people's names.** 004's name rule read `name`, which a person row does not have (`full_name`), so no person could be added or edited. 008 reads `full_name` for people | Bug found wiring Edit | 008 | Done |
| 8 Dec | **Testing the new database locally, without sign-in**: `scripts/run_new_database_local.py` (launch entry `compass-new-database`, port 8040) runs the platform on the new project and acts as the one Active account (`COMPASS_LOCAL_TEST_USER_ID`). Ignored on Render and with individual accounts on. Data Feed, Review's bridge, the discovery agents and map research are switched off for that run so nothing writes the live database. Supabase sign-in on the new project waits | You want to check the platform-database links now, not hosting | `src/identity.py`, script | Done |
| 8 Dec | Local check on the new project: Verify (3M Research Laboratories, Parked -> Verified), Edit (3M: Other Names, GHUS Notes), Remove + Restore (ADM, back to Parked), Delete + Pending Deletion + Restore deleted (42nd Annual WateReuse Symposium), a person's title edited and put back. Each saved with a decision and change_log rows under your name | Test data: 3M keeps Verified, its two Other Names and the test note | - | Done |
| 8 Dec | Every Directory button tested on the new project (Verify and Edit on an organization, event, person; hub Edit; bulk Delete; Reject, hub Delete/Restore and the error cases through the routes); 5 errors fixed. Edits put back; 3M, Advanced Light Source, ASTE 2027 and David Hayes stay Verified | Your request | `src/directory_writes.py`, `frontend/index.html`, `writer/_core.py` | Done |
| 8 Dec | **Explore and Map Save through the writer** (`src/map_writes.py` -> `writer/save.py`), no longer the Data Feed / staging / admission / promote chain. Per card, one transaction: new -> added Verified with sources, parent / organizer / organization links to records already in the Directory, a Verify decision; already there -> only empty fields filled and the map's sector added to Other Sectors, nothing overwritten; possible match -> not added, a Possible duplicate waits in Review; match waiting for deletion -> not saved. Organizations are saved first so a parent from the same map can be linked | Step 3 of the 4 Dec plan | `src/map_writes.py`, `writer/save.py`, `backend/app.py` | Done (not committed) |
| 8 Dec | Countries are written in full ("United States", never USA/US/UK), as the new tables require, for map saves and Directory edits | The tables refuse the short forms | `src/directory_writes.py` | Done |
| 8 Dec | Checked on the new project: FIPR and Coronet Industries saved from the Florida phosphate map by clicking Verify (Verified, origin Explore and Map, map:6328b59d..., sources, FIPR's parent kept as text) | - | - | Done |
| 8 Dec | **Organization matching, new rules** (Map Save and Data Feed): (1) same name, same state or one missing -> same record; (2) same name, other state -> possible; (3) the same address, host and path -> same record; (4) same main domain, different name, the other is the card's parent -> its own record, linked unit of; (5) same main domain, different name -> possible; (6) a blog, news or press address never counts, on either side; (7) name 90% similar -> possible; (8) otherwise new. Before: any shared main domain made them the same record | The UF test: UF/IFAS and Everglades REC were merged into SWES | `src/datafeed/matching.py`, `src/map_writes.py` | Done |
| 8 Dec | **Maps move into request / run / run_item (option A, the full move)**: a map is a request + a run (its 12 states in `run.map_status`, conversation, plan and results in `run.state`), a people search a run linked to its map, saved work in `run_cache`, each paid call in `usage` with the money held before it runs, each card in `run_item`. Same functions as the SQLite store, so the map agent is unchanged; used when the platform runs on the new database | Render empties the SQLite file on every deploy | `src/map_agent/pg_run_store.py`, migration 009 | Done |
| 8 Dec | **Decision 8: spending counts every AI call** (maps and their people searches, update requests, one-off checks, Data Feed completions, Ask), from `usage`, by person and by month | Your decision; the Dashboard card today leaves Ask and Data Feed out | `usage`, Dashboard | Decided |
| 8 Dec | **Dashboard on the new database**: Recent Directory Activity by account (records I added, my decisions; one row per record, its latest action; rejected and deleted left out); My Spending This Month from `usage` (every AI call of mine since the 1st, by feature), naming the features not counted yet; the admin's months by person and feature. Ask writes one `usage` row per answer | Decision 8 | `src/dashboard.py`, `src/usage_ledger.py`, `frontend/dashboard.js` | Done (not committed) |
| 8 Dec | Checked on the new project: one Ask question recorded at $0.057; the card shows $0.06 with "Not counted yet: Data Feed research, Monitor and Update, One-off organization updates" | - | - | Done |
| 8 Dec | The sector list follows Zahra's sectors document and the meeting of 8 Dec: names Energy, Health and AI & Data; each sector keeps its definition, Examples included, Belongs elsewhere, Status (Approved or Suggested), Created from and whether it is one of the 7 UM6P Priority Sectors; Chemistry and Finance & Investment join as approved non-priority sectors; Sustainability stays, not a priority, until its records are reassessed | Meeting of 8 Dec 2026 (Ismail) | 010 | Written (not applied) |
| 8 Dec | Sectors stay list columns (3 Dec), but a renamed sector is renamed in every list by a trigger, the lists take sectors on the list only (Other Sectors: approved ones only) and a sector in use cannot be removed | The document's "link, don't copy" (Part 2.9) without a record-sector table | 010 | Written (not applied) |
| 8 Dec | A parent's page shows Linked Ecosystem Intelligence: its units (`unit of`, `operated by`) in one box per sector, grouped by category, each name opening the unit's own page; a unit's links name the parent as a link back | Meeting of 8 Dec 2026 (Ismail) | `src/browse.py`, `frontend/index.html` | Written (branch `new-database-sectors`) |
| 8 Dec | Parent Organization and Operated By become `unit of` / `operated by` links by themselves, in any loading order: a name (case, spacing, dash, leading "The" or a bracketed acronym aside) that matches exactly one live organization's Name or Other Names is linked; none or several is not linked and is listed in `directory.parent_link_check`; a merge, rename, rejection or changed field rechecks the links; links a person made are never touched | Meeting of 8 Dec 2026 (Ismail): "get everything ready so that when the data is loaded it is done" | 011 | Written (not applied) |
| 8 Dec | Ismail's migrations follow Nouhaila's 009 (maps): the sector list is **010**, the parent links **011**; his branch is rebased on `new-database` (5785268) | 009 was applied for the maps the same day | 010, 011 | Done (not applied) |

## 2. On hold

| Since | What | Waiting for |
|---|---|---|
| 3 Dec | City and state fixes (other spellings, common names, places added by hand, state abbreviations, city-in-its-state rule, region from the state) | Your go-ahead |
| 3 Dec | US territories (Puerto Rico...) in the state list | Decision |

## 3. Open

| Raised | Question |
|---|---|
| 4 Dec | Tell Ismail about the writer and the rule 1 change (AGENTS.md: "with the other told"), with decisions 4 and 5 (decided 7 Dec: one writer, `writer/`, rule 1 changed) |
| 4 Dec | Accounts in the new project: your own user done 8 Dec; re-invite the team on switch day? |
| 4 Dec | `hub_assignment_evidence` (why an organization is or is not in a hub): decide when hub detection is rebuilt |
| 4 Dec | `discovered_domain` (websites the agents already read): decide when the Updating agent is rewritten |
| 4 Dec | Origin word "Imported" or "Original Mapping" (2 Dec renaming) |
| 4 Dec | The 48 hubs are copied as Approved: confirm for the real load |
| 4 Dec | Review Results has four card kinds with no review kind in the new design (a link between organizations, hub membership, a location that could not be placed, "please verify"): add four kinds or one generic "Proposal" kind |
| 4 Dec | Do the agents keep running as separate backend commands (the bridge stays) or inside the platform? |
| 4 Dec | Who rewrites what the agents write (`agents/collection`, `agents/discovery`, about 30,000 lines of backend code on the old working tables)? |
| 4 Dec | `run_item.outcome`: add `Updated existing` (Import History counts new and matched apart) and `Withdrawn` (today a rejection with a fixed reason)? |
| 4 Dec | Data Feed's original files: rebuild the Excel sheet from the `run_item`s, or keep them in a Supabase Storage bucket? (Today on the server's disk, emptied on redeploy) |
| 4 Dec | Dashboard spending: decided 8 Dec, every AI call |
| 7 Dec | Suggested sectors that are rejected: kept in a list, or dropped? |
| 7 Dec | Highlighted topics: stored per map (`request` has no sector or topic column today, only `scope`) or as a list on the record? |
| 7 Dec | Hubs: counting Other Sectors with no limit lets the same large universities fill every sector's hub; keep, or count Primary only? |
| 7 Dec | Sector summary at the top of each box (Zahra's document): still wanted now that the boxes list linked records? |
| 7 Dec | When a parent organization is added later, are its existing children linked to it? |
| 8 Dec | Chemistry's definition, and its line with Specialty Chemicals (Zahra) |
| 8 Dec | Parent links: migration 011 links units as the data is loaded. A dry run of the 528 spreadsheet organizations gives 143 links to 59 parents; 99 values name an organization not in the sheet (Northwestern, Rice, BASF...), and 14 organizations are in the sheet twice (Columbia, Duke, Texas A&M...) and should be merged at the load. The sheet's category "Company / Corporate Actor" is "Company / Corporate Organization" here (93 rows) |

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
| 8 Dec | 007 the three roles (admin 19 permissions, editor 15, viewer 5) | 007 |
| 8 Dec | 008 people's names in the name rule (checked: a person added and renamed in a transaction that was then undone) | 008 |
| 8 Dec | 009 maps in request / run / run_item: run's map columns, run_cache, usage's held and settled money, run_item.card_key. Checked: the Florida phosphate map put in the new store, The Mosaic Company saved from the page (record map:7462678455e44074b814ee618152ed45, its run_item Saved) | 009 |
| 8 Dec | Your account: Auth user (made by you) + `app_user` row, admin, Active | (data) |

### To the code (branch `new-database` unless said)

| Date | Commit | Change |
|---|---|---|
| 3 Dec | `c653545` (on `main`, not pushed) | Migrations 000-003, generator scripts, design, plan, checklist |
| 4 Dec | `9ff8f45` | Migration 005, migration 004 draft, the sample copy script, connection and page reports |
| 4 Dec | `5be33d7` | Ask COMPASS on the new database (`src/db.py`, `assemble.py`, `embed.py`, `retrieve.py`, `router.py`) |
| 4 Dec | `bc15ed3` | Ecosystem Directory lists and card on the new database (`src/browse.py`) |
| 4 Dec | `3ee4fa1` | Migrations 004 (with history kept) and 006 applied, sample wipe with the rules on, this decision log |
| 4 Dec | `4ade04b` | Explore and Map's reading side: matching and sector lists on the new database, one connection helper |
| 8 Dec | `765f016` | `writer/` (core + Directory buttons), migration 007 roles, `tests/test_writer_directory.py` (throwaway local database, port 55433, outside the repo), AGENTS.md rule 1 |
| 8 Dec | (this commit) | Directory routes on the writer (`backend/app.py`, `src/directory_writes.py`), Pending Deletion from the new tables, migration 008 drafted, `tests/test_directory_writes.py` replaces the three bridge tests |
| 8 Dec | branch `new-database-sectors` (Ismail, not pushed) | Migration 010 (sector list, first drafted as 009) and its rollback, rehearsed on a local copy built from 000-011 |
| 8 Dec | branch `new-database-sectors` (Ismail, not pushed) | Linked Ecosystem Intelligence on a parent's page; links between organizations open the other record |
| 8 Dec | branch `new-database-sectors` (Ismail, not pushed) | Migration 011 (parent links, first drafted as 010) and its rollback, rehearsed locally (25 scenarios, `tests/test_new_database_parent_links.py`); `check_parent_links.py` reports what was linked after a load |
| 9 Dec | branch `new-database-pages` (Ismail, not pushed) | Migration 012 (Proposal cards, Parked, outcomes Updated existing and Withdrawn) and its rollback, rehearsed locally; `writer/review.py` holds Review's decisions |
| 9 Dec | branch `new-database-pages` (Ismail, not pushed) | Review Results on the new database: cards read from `review_item` (`src/review/directory_review.py`), every button through `writer/review.py`; the page itself unchanged |
| 9 Dec | branch `new-database-pages` (Ismail, not pushed) | Data Feed on the new database (`src/datafeed/directory_feed.py`): an import is a request ("Data Feed import"), its run and one run_item per row; records added or filled through the writer as the uploader, possible duplicates held in Review with their run; the import's file (or GHUS, for records typed on the page) is every record's source; Withdraw closes what waits in Review (`writer.review.withdraw_run`). Template boxes go to the columns the approved field definitions give them; a value with no column is named in the import's answer, not guessed. Originals are kept locally and, when `DATAFEED_STORAGE_URL` / `DATAFEED_STORAGE_KEY` are set, in the new project's Storage (bucket `datafeed-originals`). Complete and Update is refused until the agents are on the new database |
| 9 Dec | branch `new-database-pages` (Ismail, not pushed) | One-organization updates on the new database (`ghus-backend/agents/collection/directory_updates.py`): Plan and Check as before (the update reader with the approved field definitions, the same plan rules and comparison), reading the organization's row, its change log (who set a field, when) and its sources; Write to the map goes through `writer/agent.py` as the Updating agent: an empty field is filled with its page as source, a field holding something else becomes a "New value" card for whoever wrote the check, a confirmed value gets the page as one more source. The check is a "Record check" request with its run and run_item; its cost is one `usage` row, linked to the run when written (decision 8). Search reads the new tables (`src/discovery/directory_search.py`). The bridge runs each command's new-database counterpart (`NEW_DATABASE_COMMANDS`). Not yet on the new database, and said so on the page: Deep Pull, related organisations, Category Type proposals, hub reassessment, update requests and Find New Records requests (their request kind is still to decide), Run now |
| 9 Dec | branch `new-database-pages` (Ismail, not pushed) | The box-to-column map and value shaping moved to `writer/boxes.py`, shared by the Data Feed and the Updating agent (the backend has a `src` package of its own, so it cannot import the platform's) |
| 9 Dec | branch `new-database-pages` (Ismail, not pushed) | Brought onto the branch from main: the uncommitted Claude model upgrade (Haiku 5.5, Sonnet 5.5, Opus 5.5, `claude_models.py`), unchanged; and main's two Deep Pull commits (3c0ef57 Run a Deep Pull at the end of an organization's profile, 681ec6b a Deep Pull verified, edited or rejected as one record), merged with the new-database apply (the owner is passed only on the new database). Main's other commits (sheet enrichment) stay on main |
| 9 Dec | branch `new-database-pages` (Ismail, not pushed) | Deep Pull on the new database (`directory_updates.py`): offered for a Verified organization only, it reads as before (`deep_pull_reader`, at most 4 items, unrecorded first) and writes nothing when it reads; the result waits at the end of the profile in Review until a person verifies, edits or rejects it as one record (Reject and the waiting Deep Pull use the check files only). **The new database has no column for the 37 Deep items**, so a verified Deep Pull is kept with its own "Record check" request (scope depth deep), run and run_item: the run_item's payload holds each item, its value, its page, the reviewer's edits as GHUS's own and who verified it; outcome "Not saved", and the record is not changed. Review shows each organization's latest verified items (`directory_review._deep_facts`). For Nouhaila to decide: a place for the Deep items on the record (columns or one jsonb), then the kept runs can be copied there |
