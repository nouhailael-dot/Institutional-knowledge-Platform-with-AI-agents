# COMPASS - New database design (draft, updated 2 Dec 2026)

A database built from scratch, inspired by the current one. The data fields agreed for
organizations, people and events are the main columns; every other table exists because a
button or a flow of the platform needs it.

**From 65 tables to 26.** Today: 54 tables in `public`, 11 in `compass`, plus two SQLite
files on the server (`runs.sqlite3` for Explore and Map, `review.sqlite3` for Review) and
the Data Feed's original files on the server's disk. In the new design everything is in
the one database, files included (Supabase Storage).

---

## 1. The rules that keep it simple

1. **One table per record type** (`organization`, `person`, `event`, `hub`): one column per
   data field. No `_details` tables, no stand-in views, no fact tables holding the same value
   a second time.
2. **One `record` table shared by all four.** What every record has (status, owner, origin,
   GHUS notes, dates, deletion, merge) is in `record`, and everything that works the same for
   every record (sources, sectors, links, decisions, history, review, Ask) points to it: one
   table each instead of one per record type.
3. **Lists are JSON inside the row; only what is filtered or linked gets its own table.**
   Current Activities, Funding Signal, Other Editions, Speakers... are shown as they are, so
   they live in a JSON column. Sectors and links between records are filtered and joined, so
   they have their own tables.
4. **Every value has its source; nothing is overwritten.** `record_source` says which pages
   back the record and what each supports; `change_log` keeps every old value; a new value an
   agent finds for a Verified record waits in `review_item`.
5. **History is added to, never edited.** Every Verify, Park, Reject, Edit, Delete, Restore,
   Merge and hub approval is one row in `decision`.

## 2. Rules for some data fields

- **City.** Stored the same way for organizations, people and events, in four columns:
  `city` (the list's spelling when the city is on our list, otherwise as the source writes
  it), `state_code` (two letters, from `state`, whatever spelling the source used),
  `country` (full English name, e.g. "United States") and `city_id` (a link to `us_city`,
  filled only when the city is found there; empty outside the US or when the city is not on
  the list or is ambiguous). Coordinates are not copied onto the record: they are reached
  through `city_id`. An empty `city_id` replaces today's `location_geocode` fact, and Review
  can list those records for a fix. Filters read the record's own `state_code` and
  `city_id`; the region filter joins `state`.
- **Topic.** A list of short phrases (`topic text[]`), not one text and not a table. Each
  phrase is a tag on the card and is searchable (Ask, Directory search). A later search that
  finds the record for another topic adds its phrase; it does not replace the others.
- **Topic-specific entries.** Each entry in Current Activities, Recent Activity, Funding
  Signal and the other topic-specific lists carries the topic it was found for, so the record
  page can show "on water" and "on energy" apart.
- **One record per unit (Architecture V2 section 3).** When a university, company or
  national lab is found for two topics, the unit that does the work (a center, department,
  division, program area) is saved as its own record, linked to the parent by `relationship`
  (unit of). The parent record keeps only what is true of the whole organization; its page
  lists every unit beneath it. The whole organization keeps topic-tagged entries only when no
  unit is named.
- **Found by two maps.** One record, not two: the duplicate check (website domain, then name
  and other names) turns the second save into an addition; a close match goes to Review; two
  records created anyway are merged by a person (`merged_into`, a `decision` row). Each map
  keeps its own card in `run_item`, with its own Why it matched.
- **Why it matched and match strength** belong to the search, so they are on the card
  (`run_item`), not on the record.
- **Category and category type** are tables (decided 2 Dec 2026): the agent's prompt, the
  dropdowns, the Data Feed checks and Review read the options from them. The other fixed lists
  (event types, frequency, format, access, event status) stay in the code and the prompts.
- **Event dates** are stored as dates, with `start_date_precision` (day, month or year), so
  "06/2027" or "2027" is stored without inventing a day.

---

## 3. The 26 tables

### A. Records (5)

1. **`record`** - one row for every organization, person, event and hub: record_id,
   record_type, name (for lists and search), status (Imported, Pending review, Parked,
   Verified, Rejected; for a hub: Proposed, Approved, Rejected), origin (Explore and Map, Data
   Feed, Updating agent, Manual, Imported), owner_user_id, ghus_notes, created_at, created_by,
   updated_at, deleted_at, deleted_by, purge_after, merged_into.
2. **`organization`** - the organization data fields (Compass Organization Field Structure,
   2 Dec), one column each:
   - Identity: name, other_names (list), website, website_domain (duplicate check),
     description
   - Classification: category, category_type, classification_note, topic (list),
     technical_approach
   - Place: city, city_id, state_code, country, is_multi_location, other_locations (JSON)
   - Activity and money: current_activities, recent_activity, funding_signal (JSON, entries
     tagged with their topic), funding_summary
   - International: international_connections (JSON), um6p_ocp_status (Found / Not found so
     far / Not yet checked), um6p_ocp_detail (JSON)
   - As found, before the link is made: parent_organization_name, operated_by_name
   - Category fields: one column per field of the spreadsheet (academic_units_programs,
     institution_control, ... named_members), empty for other categories. About 45 columns.
3. **`person`** - full_name, title, organization_name (as found), city, city_id, state_code,
   country, last_confirmed_year, topic (list), bio, relevant_work (JSON),
   public_profile_url, linkedin_url, um6p_ocp_status, um6p_ocp_detail (JSON),
   teaching_experience (JSON), international_activity (JSON), email, phone.
4. **`event`** - name, event_type, description, topic (list), start_date,
   start_date_precision, end_date, event_status, frequency, event_format, venue, city,
   city_id, state_code, country, website, registration_url, registration_deadline, access
   (list), attendance (JSON: Expected / Actual, edition, who said it), audience,
   organizer_name (as found), um6p_ocp_status, um6p_ocp_detail (JSON), other_editions (JSON),
   sponsors (list), participating_organizations (list), speakers (JSON), agenda (JSON),
   ghus_attended, ghus_attendees, ghus_presented, ghus_recommend.
5. **`hub`** - name, city, city_id, state_code, topic, description, radius. Proposed and
   approved hubs share the table (their status is in `record`); members are rows in
   `relationship` (member of hub).

Sectors (Primary Sector, Other Sectors, Sector) are rows in `record_sector`. Parent,
Operated By, Spinout Of, a person's organization, an event's organizer and sponsors are rows
in `relationship` when the other record exists.

### B. Reference lists (5)

6. **`sector`** - sector_id, name, active. One list for every record type; a new name is
   added when none fits.
7. **`category`** - the 12 organization categories with their definitions.
8. **`category_type`** - the types of each category (Department, Accelerator, ...) with their
   definitions.
9. **`state`** - state_code, name, region, other spellings. Turns "Arizona" into AZ on save
   and gives the region (replaces `region_state`, `region_definition`, `us_state_alias`).
10. **`us_city`** - the US cities with their coordinates: one spelling per city for the city
    filter, and distances for hubs.

### C. Links (2)

11. **`record_sector`** - record_id, sector_id, is_primary. Organization, person, event and
    hub sectors in one table (today `actor_sector`, `event_sector`, `hub_sector`, none for
    people).
12. **`relationship`** - from_record_id, type, to_record_id, role, is_current,
    last_confirmed_year, source_id. Types (Architecture V2 section 6): unit of, operated by,
    spinout of, member of, portfolio of, funded by, collaborates with; affiliated with
    (person); organizes, sponsors, participates in, speaks at (event); member of hub (with the
    distance). Replaces `entity_edge`, `actor_person`, `event.host_actor_id`, `hub_actor`.

### D. Sources and history (3)

13. **`source`** - source_id, url, title, kind (web page, uploaded document, already in the
    directory), read_at, file_path (an uploaded file in Supabase Storage), run_id.
14. **`record_source`** - record_id, source_id, supports (what the page backs, e.g. "website
    + location", "funding"). Matches what the agents give: sources for the whole card, each
    with what it supports. Replaces `actor_fact`, `event_fact`, `person_fact`,
    `fact_corroboration`, `fact_resolution`, `actor_fact_current_pointer` and their views. A
    source per field would need the Map to give one first.
15. **`change_log`** - record_id, field_name, old_value, new_value, changed_by (a person or
    an agent), source_id, changed_at. The record's trail; replaces `person_change_log` and the
    "supersedes" chains.

### E. Review and decisions (2)

16. **`review_item`** - everything waiting for a person: a new record, a new value for an
    existing record (field, old value, new value, source), a possible duplicate, a doubtful
    category, a proposed hub. kind, record_id, run_id, payload (JSON), status, owner_user_id,
    created_at. Replaces `review_item`, `event_review_queue`, `person_review_queue`,
    `field_proposal`, `review_admission_decision`, `staged_record` and the Review SQLite file.
17. **`decision`** - record_id, review_item_id, action (Verify, Park, Reject, Edit, Delete,
    Restore, Merge, Approve change, Reject change, Approve hub), by, at, reason, notes,
    snapshot (JSON, for Delete and Merge so they can be undone). Replaces
    `record_verification`, `actor_verification_event`, `review_item_decision`,
    `actor_merge_log`, `proposed_hub_decision`, `compass.deleted_record`.

### F. Requests and runs (3)

18. **`request`** - what someone asked for: an Explore and Map search, an update request, a
    Data Feed import, a record check. kind, title, owner_user_id, scope (JSON: record types,
    sectors, topic, place, period), cadence, next_due_at, end_date, budget_usd, status.
    Replaces `collection_request`, `actor_update_subscription` and the Map's `runs`.
19. **`run`** - one execution of a request: started, finished, status, cost_usd, budget
    approved, counts, state (JSON, so a stopped map can resume). Replaces `collection_run`,
    `scrape_run`, `actor_update_subscription_run`, `hub_detection_run` and the Map's
    `budget_approvals`, `work_cache`, `people_tasks`.
20. **`run_item`** - one thing a run found: a map card, an import row, a search result.
    run_id, record_type, payload (JSON), why_matched, match_strength, selected, outcome
    (saved, not saved, duplicate, rejected), saved_record_id. Replaces `search_candidate`, the
    Map's cards, the Data Feed previews.

### G. Ask (1)

21. **`search_doc`** - record_id, text, embedding, keyword index, indexed_at. A record is
    re-indexed when `record.updated_at` is newer than indexed_at (replaces `index_dirty`).

### H. Accounts (5)

22. **`app_user`** - email, full_name, role, status (Invited, Active, Deactivated, Revoked),
    invited_by, invitation_expires_at, last_login_at, preferences. Replaces `user_profile`
    and `invitation`.
23. **`role`** - code, label, permissions (list). Replaces `role`, `permission`,
    `role_permission`.
24. **`notification`** - user, kind, title, body, link, read_at, emailed_at.
25. **`usage`** - one AI or search call: user, run_id, kind, tokens, cost. Replaces
    `usage_event` and the Map's `calls`.
26. **`audit`** - logins and admin actions (invitations, role changes). Record actions are in
    `decision` and `change_log`.

**Total: 5 + 5 + 2 + 3 + 2 + 3 + 1 + 5 = 26 tables.**

---

## 4. The diagram

Key columns only; the full columns are in section 3.

```mermaid
erDiagram
  record ||--o| organization : "is an"
  record ||--o| person : "is a"
  record ||--o| event : "is an"
  record ||--o| hub : "is a"
  app_user ||--o{ record : "owns"
  category ||--o{ category_type : "has"
  category ||--o{ organization : "classifies"
  category_type ||--o{ organization : "classifies"
  state ||--o{ us_city : "contains"
  state ||--o{ organization : "in"
  us_city ||--o{ organization : "in"
  us_city ||--o{ person : "in"
  us_city ||--o{ event : "held in"
  us_city ||--o{ hub : "centred on"
  record ||--o{ record_sector : "filed under"
  sector ||--o{ record_sector : "groups"
  record ||--o{ relationship : "from"
  record ||--o{ relationship : "to"
  source ||--o{ relationship : "proves"
  record ||--o{ record_source : "backed by"
  source ||--o{ record_source : "backs"
  record ||--o{ change_log : "history"
  record ||--o{ review_item : "waits in"
  review_item ||--o{ decision : "settled by"
  record ||--o{ decision : "decided on"
  app_user ||--o{ decision : "decides"
  app_user ||--o{ request : "asks"
  request ||--o{ run : "runs"
  run ||--o{ run_item : "finds"
  run_item }o--o| record : "saved as"
  run ||--o{ review_item : "sends"
  run ||--o{ source : "reads"
  run ||--o{ usage : "costs"
  app_user ||--o{ usage : "spends"
  record ||--o| search_doc : "indexed for Ask"
  role ||--o{ app_user : "gives rights"
  app_user ||--o{ app_user : "invites"
  app_user ||--o{ notification : "receives"
  app_user ||--o{ audit : "logs"
```

(`person`, `event` and `hub` also link to `state` through `state_code`, like
`organization`; left out of the drawing to keep it readable.)

---

## 5. Every button, and where it writes

| Page | Button or flow | Writes to |
|---|---|---|
| Explore and Map | Start a map, chat, plan, budget extension, stop, resume, reopen | `request`, `run`, `usage` |
| | Cards found | `run_item` (with Why it matched) |
| | Upload a document | `source` (file in Storage) |
| | Save | `record` + `organization` / `person` / `event`, `record_source`, `record_sector`, `relationship` (the parent too), `run_item.outcome`; a match to an existing record becomes an addition or a `review_item` |
| | Download | reads `run_item` |
| Directory | Browse and filters (status, category, sector, state, city, region, hub) | reads `record`, the record tables, `record_sector`, `state`, `relationship` |
| | Verify, Park, Reject, Remove, Restore | `record.status` + `decision` |
| | Edit | the record's columns + `change_log` + `decision` |
| | Notes, Attended | `record.ghus_notes`, `event.ghus_*` |
| | Delete (one or several), Restore from Deleted | `record.deleted_at` + `decision` (snapshot); the purge job after `purge_after` |
| | Record page | the record, `record_source` + `source`, `relationship` (units beneath it), `change_log`, `decision`, `run_item` (Found by) |
| Review | Approve, Reject, accept or refuse a change, category decision, merge | `review_item.status`, `decision`, the record + `change_log` |
| | Proposed hubs | `record` + `hub` (status), `relationship` (members), `decision` |
| | Sectors | `sector` |
| Monitor / Updates | New update request, end date, pause, run now | `request`, `run` |
| | Results | `run_item`, `review_item` |
| Data Feed | Template, validate, preview, estimate, confirm, withdraw, history | `request` (kind import), `run`, `run_item`, `source` (the file); saving as for Explore and Map |
| Ask | Question, handoff | reads `search_doc` + the records; `usage` |
| Dashboard | Start, spending, directory activity | reads `usage`, `decision`, `record` |
| Account and Admin | Login, invitations, roles, users, profile, preferences, notifications, usage, audit, my records, record trail, review history | `app_user`, `role`, `notification`, `usage`, `audit`, `record.owner_user_id`, `change_log`, `decision` |

---

## 6. Where today's facts go

`actor_fact` (13,193 rows) is not kept as a table; each kind of information moves to a
column:

- Phase 1 import (12,429): funding_summary, description, current_activities,
  primary_technical_focus (becomes topic) and technical_approach go to the matching
  `organization` columns. The seven summaries (identity, profile, technical, lifecycle,
  lifecycle role, key constraints, technology and IP; about 6,650 rows) and estimated_trl
  (67) have no data field any more: archive only (tracker A17).
- Found by the agents and the Map (744): each goes to its `organization` column (common or
  category field), to `record_sector`, or to `relationship` (parents, members, hubs), and
  why_matched / match_strength / mapped_topic to `run_item`.
- Every source goes to `record_source` + `source`; every older version to `change_log`.

## 7. Left out on purpose

- **Fact tables** (`actor_fact`, `event_fact`, `person_fact`) and their side tables and views.
  The trade-off: a new data field now needs a new column (a migration), where the fact table
  took anything into `other_facts`.
- **Scores and confidence** (25 Nov decision): no `confidence`, `fit_score`, `rubric`,
  `score_breakdown`, `rerank_*`.
- **TRL** (24 Nov decision), `partnership_profile`, `strategic_*`, the 18 empty pipeline
  tables, the stand-in views, `migration_snapshot`.
- **Raw pages** (`raw_document`, 1,296): a page is re-read when needed. Keep a cache only if
  re-reading costs too much.

## 8. To decide before building

1. **Category fields**: one column each (about 45, mostly empty) as in this draft, or one JSON
   column.
2. **Sector rule** for all record types (the open Primary Sector point).
3. **Imported status**: still needed once the Phase 1 data is reviewed?
4. **Funding across records**: if GHUS often asks "every organization funded by X", the
   Funding Signal entries deserve their own table instead of JSON.
5. **Moving the data**: which current rows come over (982 organizations, 361 events, people,
   sources, decisions), with "USA" to "United States" on the way.
6. **The code**: every writer and reader changes (Map, Data Feed, web agent, Review,
   Directory, Ask). The Map must save the unit with its parent, which the Data Feed refuses
   today (checklist). Build it as a separate database first, with Ismail, and switch over once
   the platform passes its tests on it (AGENTS.md: numbered migrations, a backup, the ledger).
