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

---

# Part 2 (4 Dec 2026): Monitor and Update, Review Results, and the whole picture

Traced the same way: the page's requests (`frontend/discovery.js`, `frontend/review.js`), the
routes (`backend/app.py`), the backend commands they run, and every table read or written.
No code changed. Ask, the Directory's lists and Explore and Map's reading side are already on
the new database (branch `new-database`).

## 4. Monitor and Update

What the page does: a person creates a **request** (find new organizations or events on a
topic, sector and place; or update chosen organizations), with a schedule (one time, weekly,
monthly...), an end date and a budget. Each run searches the web, reads pages, and sends what
it finds to Review Results. A person can also **check one organization** now and press "Write
to the map".

How it works today: the page never touches the database itself. Every request goes through
the **discovery bridge** (`src/discovery/bridge.py`), which runs Ismail's backend commands:
`agents.collection.discovery_requests` (new-record requests), `agents.collection.actor_updates`
(update requests and one-organization checks) and `agents.collection.subscription_runner` (a
run). Behind them: about 9,800 lines in `agents/collection` and the search agents in
`agents/discovery`.

| What | Old tables (or files) | New database |
|---|---|---|
| A request and its schedule, budget, end date | `actor_update_subscription`, `collection_request` | `request` (kind, scope, cadence, next due, end date, budget) |
| Each run, its cost and counts | `actor_update_subscription_run`, `collection_run`, `scrape_run` | `run` |
| Each result found by a search | `search_candidate` (14k rows) | `run_item` |
| Pages read during a check | files on the server's disk (`agents/runs/actor-updates`) and `raw_document` | `run.state` / `run_item.payload`; pages re-read when needed (`source.content_sha256` notices a change) |
| A one-organization check, then "Write to the map" | the check's file, then `decisions.append_actor_fact` (old fact tables) | `run` + `run_item`, then **the writer** |
| What a run found for a person to decide | `staged_record`, `event_review_queue`, `person_review_queue`, `review_item` | `review_item` |
| The sector and topic lists for the form | `sector` (and `topic` before 820) | `sector` (works already) |
| The organization search on the form | `actor`, `actor_sector`, `hub_actor`... (`postgres_source.search_actors`) | `organization` + `record` + `relationship` (a read, like the Directory's) |
| Who asked, cost per person | `compass.record_owner`, `compass.usage_event` | `request.owner_user_id`, `usage` |

What it needs:
1. **The agents write to the new tables**: `request`, `run`, `run_item` and `review_item`
   instead of the old working tables. This is the big part: it is in the backend's agents,
   not in the platform.
2. **"Write to the map"** after a check goes through **the writer**: an empty field is filled,
   a different value becomes a proposed change in Review Results (as today: never overwrite).
3. The page's lists (requests, runs, the organization search) read `request`, `run` and
   `organization` - like the Directory's lists, small.
4. The bridge stays or goes: if the agents keep running as separate backend commands (they
   take minutes and use memory), the bridge stays; only what they write changes.

## 5. Review Results

What the page does: everything waiting for a person, by run: new organizations, events and
people found by requests, maps or imports; changes proposed to existing organizations; links
between organizations; hub memberships and proposed hubs; doubtful categories; locations that
could not be placed. A person approves, edits and approves, rejects, parks, or says "same as
an existing record".

How it works today, in three parts:
- **Reading**: `src/review/postgres_source.py` (2,581 lines) reads **24 old tables** and builds
  the cards.
- **Its own store**: a copy of the cards and of the decisions is kept in a **SQLite file on
  the server's disk** (`src/review/store.py`, 2,234 lines; tables `review_candidate`,
  `review_decision`, `review_rejection`, `review_admission_attempt`, `review_change_decision`,
  `review_sync_state`).
- **Deciding**: every decision goes through the **admission bridge** to the backend's
  `agents/review/admission.py`, which hands new records to `promote.py` and changes to
  `decisions.py`.

| Card kind | Old tables | New database |
|---|---|---|
| New organization from a request | `search_candidate` + `collection_run` | `run_item` + `review_item` (New record) |
| New event or person (request, import) | `event_review_queue`, `person_review_queue`, `staged_record` | `review_item` (New record) |
| A Data Feed import's records | `scrape_run` + `staged_record` | `request` (Data Feed import) + `run` + `run_item` + `review_item` |
| Proposed change to a field ("pending update", "conflict") | `review_item` + `actor_fact` + `actor_fact_current_pointer` + `fact_corroboration` | `review_item` (New value: field, current, proposed, source) |
| Possible duplicate / "same as existing" | `review_admission_decision` | `review_item` (Possible duplicate) |
| Doubtful category or type | `review_item` (category_doubt) | `review_item` (Category doubt) |
| Proposed hub | `proposed_hub`, `proposed_hub_member` | a hub record with status Proposed + `review_item` (Hub proposal) |
| **A link between organizations** (unit of, spinout of...) | `review_item` (relationship_review) | **no kind for it yet** |
| **Hub membership** of an existing organization | `review_item` (hub_assignment) | **no kind for it yet** |
| **A location that could not be placed** | `review_item` (geocode_failed, resolve_location) | **no kind for it yet** |
| **"Please verify this organization"** (from an agent) | `review_item` (verify_actor) | **no kind for it yet** |
| Every decision (approve, reject, park, same as, edit) | SQLite store + `review_admission_decision` + `review_item_decision` + `actor_verification_event` | `review_item.status` + `decision` |
| Create a sector from Review | admission `create_sector` | the `sector` list (a small admin step) |

What it needs:
1. **One reader for the cards**: `review_item` + `run_item` + the record they are about. Much
   simpler than today's 24 tables.
2. **The SQLite store goes**: the cards and decisions live in `review_item` and `decision`, in
   the database, not on the server's disk (fixes the "Review lost after a redeploy" risk in the
   checklist).
3. **Four more review kinds** (a small migration): New link, Hub membership, Location,
   Verification - or one generic "Proposal" kind with a field saying what it proposes.
4. **Every decision goes through the writer**: Approve (new record or change), Same as existing
   (update or merge), Reject, Park; the writer records the `decision` and closes the `review_item`.

## 6. The whole picture

| Page | Reads | Writes records | Its own other tables | Status on the branch |
|---|---|---|---|---|
| Ask COMPASS | `search_doc`, records | - | `usage` (cost) | **Done** |
| Ecosystem Directory | records, `relationship`, `decision` | Edit, Verify, Park, Remove, Restore, Delete | - | Lists **done**; buttons wait for the writer |
| Explore and Map | `sector`, matching | Save | maps (SQLite file, later `request`/`run`/`run_item`) | Reading **done**; Save waits for the writer |
| Monitor and Update | `request`, `run`, `organization` | "Write to the map" after a check | `request`, `run`, `run_item`, `review_item` (by the agents) | To do: agents write the new tables |
| Review Results | `review_item`, `run_item`, records | every decision | `review_item` status | To do: reader + decisions through the writer; SQLite store goes |
| Data Feed | `sector`, matching | an import's records (directly, or after Review) | `request`, `run`, `run_item`, `review_item` | Not traced yet; shares the matching (done) and the writer |
| Dashboard | `run`, `usage`, records | - | - | Not traced yet (reads only) |
| Accounts | `app_user`, `role`... | - | accounts, `notification`, `audit`, `usage` | To move with the accounts |

**One writer, three kinds of callers:**

```
People (pages)                     Agents (backend)                   Jobs
  Directory buttons                  Monitor and Update runs             Purge (30 days)
  Review Results decisions           Explore and Map research
  Explore and Map Save               Data Feed imports
  Data Feed confirm
        \                                  |                            /
         \  "save / change / decide"       |  find -> run_item           /
          \                                |  ask a person -> review_item
           v                               v                          v
                         THE WRITER (records, links, decisions)
                                           |
                record + organization/event/person + relationship + record_source
                       + decision  (change_log and the rules: migration 004)
```

- **Agents never write records directly**: what they find becomes `run_item`s; anything that
  needs a person becomes a `review_item`; only an allowed automatic action (filling an empty
  field, adding a new organization a request is set to add) goes to the writer, labelled as
  the agent.
- **People's decisions always go to the writer**, labelled with their account.
- **The pages read** directly (as Ask, the Directory and the Map check already do).

**What has to be decided to finish the connection plan:**
1. The writer and AGENTS.md rule 1 (open since 4 Dec).
2. Accounts in the new project (open since 4 Dec).
3. The four missing review kinds, or one generic "Proposal" kind.
4. Whether the agents keep running as separate backend commands (the bridge stays) or inside
   the platform. My view: keep them separate; only change what they write.
5. Who rewrites the agents' writes (`agents/collection`, `agents/discovery`): about 30,000
   lines of Ismail's backend code use the old working tables. This is the biggest piece of
   work left, and the one that most needs him.

---

# Part 3 (4 Dec 2026): Data Feed and Dashboard

Traced the same way as parts 1 and 2: what each page does today, every table it reads and
writes, and where each goes in the new database. Nothing changed in the code.

## 7. Data Feed

**What it does today.** Check a file or a typed form -> a preview -> the uploader confirms ->
the records are stored in the Directory ("directory", the default since 3 Nov) or sent to
Review. Optional "Complete and Update" fills empty fields from the records' own pages,
with a cost ceiling. Import History lists past imports, their records, the original file,
and lets an import be withdrawn.

**Three parts:**
- **The page side** (`src/datafeed/`, 2,889 lines; `backend/datafeed_routes.py`): reading the
  file, the checks, the preview, the matching. Checking is read-only.
- **The bridge** (`src/datafeed/bridge.py`) runs backend commands:
  `agents.datafeed.stage_import` (stage, withdraw, Complete and Update; 1,203 lines) and
  `agents.collection.light_pull_candidates` (398 lines). They write the old tables and call
  the admission step, then `promote.py`.
- **Files on the server's disk** (`.datafeed/`): previews (24 h), every original file
  (`originals/`), the "organizations not in the directory" list per import, the Complete and
  Update logs.

**What it reads and writes today, and where it goes:**

| Today (old database or disk) | Used for | In the new database |
|---|---|---|
| `sector`, `topic` (or the sectors) | dropdowns, checks | `sector`; topics fall back to the sectors (already works: no `topic` table) |
| matching: actor, event, person, links | "already in the Directory?" | **Done** (`4ade04b`) |
| `scrape_run` (`config.datafeed`, `stats.datafeed`) | one import: name, uploader, method, file SHA, counts | `request` (kind `Data Feed import`, title = import name, owner) + `run` (counts, state) |
| `search_candidate` (organizations), `staged_record` + `event_review_queue` / `person_review_queue` | one row of the import, its status | `run_item` (one per row, `payload` = the values) |
| `review_admission_decision` | what happened to each row: new, matched, rejected, deferred | `run_item.outcome` + `saved_record_id`; the decision itself in `decision` |
| records `actor` / `event` / `person` (by `promote.py`) | storing | **the writer**: `record` (origin `Data Feed`, `source_ref = datafeed:<run>`) + its type table |
| `compass.record_owner` (`_claim_ownership`) | "My Records" | `record.owner_user_id` + `source_ref` |
| Review's SQLite store (`retire_run` on withdraw) | withdrawn rows leave Review | `review_item.status = Withdrawn` (the SQLite store goes with Review Results) |
| files on disk (originals, missing list, logs) | Import History download, notes | see the gaps below |
| Complete and Update cost | spending | `run.cost_usd` + `usage` |

**Gaps found:**
1. **Import History counts "new" and "matched an existing record" apart**; `run_item.outcome`
   has only `Saved` for both. Either a sixth outcome (`Updated existing`) or the difference
   read from whether `saved_record_id` was created by this run. I suggest the extra outcome:
   simpler to read and to count.
2. **"Withdrawn" is not a `run_item` outcome** (only `Rejected`); today a withdrawn row is a
   rejection with a fixed reason. Add `Withdrawn`, or keep that rule with `outcome_note`.
3. **The original files live on the server's disk**, which Render empties on every redeploy:
   Import History's "download the file" already loses them. Options: keep them in a Supabase
   Storage bucket of the new project, or rebuild the Excel sheet from the `run_item`s (the
   page already does this for typed records). I suggest rebuilding: nothing new to set up,
   and the values are in the database.
4. **The "organizations not in the directory" list is a file on disk**: it fits in
   `run.counts` / `run.state`.
5. **A record added by an import has no `decision`** (`decision.action` has no "Add"):
   `record.created_by` + `origin` + `source_ref` already say who added it, from where. Fine
   as is, as long as the writer fills `created_by`.

**What changes:** the page side only its two history reads (much shorter on `request` +
`run` + `run_item`). The real work is again in the backend: `stage_import` and the Light Pull
write the new tables and send records to the writer. Same as Monitor and Update (decision 5).

## 8. Dashboard

**What it does today:** reads only, never writes, except "mark a notification read" and
"Restore" in Pending Deletion (which goes to the backend's approved writer).

| Card | Reads today | In the new database |
|---|---|---|
| Start date | `src/trial.py` (a setting) | unchanged |
| Notifications | `compass.notification` | `notification` |
| Hidden cards | `compass.user_profile.preferences` | `app_user.preferences` |
| Pending Deletion | `compass.deleted_record` + `user_profile` + `record_owner` | `record` where `deleted_at` is set (`deleted_by`, `purge_after`, `owner_user_id`) + the `Delete` `decision` (its snapshot); **Restore goes to the writer** |
| My maps | `/api/maps`: the SQLite map store on disk | `request` (kind `Explore and Map`) + `run` |
| My requests, organization updates | bridge to the backend (`collection_request`, `actor_update_subscription`) | `request` + `run` (as Monitor and Update) |
| Directory activity (added, updated, verified, parked) | `review_admission_decision` + `review_item_decision` + actor/person/event, matched by the **typed name** | added: `record.created_by`; verified/parked/edited: `decision.by_user_id`; updated: `change_log` - all by **account**, not name |
| Spending by month | `collection_run.spent_usd` + `initiated_by` (a name), and maps from the SQLite file "on this computer" | `run.cost_usd` by `started_by` and `request.kind` (maps included), or `usage` for every AI call |

**What changes:** `src/dashboard.py` (97 lines) is rewritten on `record`, `decision`,
`change_log`, `run`, `usage`; it gets simpler and stops depending on typed names. The other
cards move with the accounts (`src/accounts/`, 2,770 lines on the `compass` schema) and
with Monitor and Update / Explore and Map. Nothing here waits for the backend agents, except
that "My requests" shows what they write.

**Gap found:** today's spending misses Ask, the Directory's AI calls and part of the maps
(the maps' spending is only on the computer that ran them). With every AI call in `usage`,
the Dashboard shows the whole cost for the first time.

## 9. The whole picture, updated

| Page | Status on the branch | Waits for |
|---|---|---|
| Ask COMPASS | **Done** | - |
| Ecosystem Directory | Lists **done** | the writer (buttons), accounts |
| Explore and Map | Reading **done** | the writer (Save), maps into `request`/`run`/`run_item` |
| Monitor and Update | To do | the agents writing the new tables |
| Review Results | To do | new reader, the writer, the missing review kinds |
| Data Feed | Matching **done** | the writer, `stage_import` and Light Pull writing the new tables, two `run_item` outcomes, where the files go |
| Dashboard | To do (small) | accounts in the new project; then a short rewrite |
| Accounts | To do | accounts in the new project (`compass` -> `app_user`, `role`, `notification`, `audit`, `usage`) |

**Three places outside the database, all to end:** the maps' SQLite file, Review's SQLite
store, and the files on disk (Monitor's checks, Data Feed's originals and lists). Render
empties the disk on redeploy, so each is also a risk today.

**Decisions to finish the plan:** the five of part 2, plus three from this part:
6. `run_item` outcomes: add `Updated existing` and `Withdrawn`?
7. Data Feed's original files: rebuild from the database, or a Supabase Storage bucket?
8. Spending: from `run.cost_usd` only, or every AI call in `usage` (Ask included)?

Suggested order once decided: accounts -> the writer -> Directory buttons and Map Save ->
Data Feed and Dashboard (page side) -> Review Results -> the agents (with Ismail).
