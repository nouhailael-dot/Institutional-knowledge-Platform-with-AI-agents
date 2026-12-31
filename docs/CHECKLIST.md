# Checklist

Errors and conflicts found while working: in the database, the code, the documents or
between them. Each line has the date it was found. Tick a line only once it is fixed
and checked. New points are added at the end of their section.

Owners: **N** Nouhaila (Explore and Map, platform), **I** Ismail (Data Feed, web
agent, backend), **G** a GHUS decision.

**Status on 14 Dec 2026.** 34 done, 151 open. Since 11 Dec:

- **Done:** migrations 011 to 016 on the new database (sector list, parent links, review
  kinds, origin labels, GHUS Notes for people and events, Data Feed storage); the sector on
  map cards (shown before Verify, Edit sector afterwards, new sectors added to the list;
  committed 14 Dec); 014 to 016's rollback file names (Ismail); the Mehdi hosting email (sent).
- **In progress:**
  - Ask's index: text refreshed 14 Dec (Ismail), embeddings still to rebuild
  - the origin labels on the page
  - the Data Feed storage key on the server
- **14 Dec, applied 31 Dec:** Washington DC (migration 017, Ismail), decided without Nouhaila;
  who applies migrations to the new project is still to agree.
- **Still open from 11 Dec:** the writer tests' leftover sectors in the test database.
---

## Database

- [ ] **1 Dec 2026** - The Directory doesn't read the new event columns (venue, city,
      state_code, country, event_format, registration_url, organizer, added by 740);
      it still reads `event.location` (`src/browse.py`). N
- [ ] **1 Dec 2026** - The same value is stored twice, once in a column and once as a
      fact (`event_fact`, `person_fact`), with nothing keeping the two the same. N + I
- [ ] **1 Dec 2026** - The person-organization link (`actor_person`) is empty: no
      writer fills it. N + I
- [ ] **1 Dec 2026** - A person's sector has no column. N
- [ ] **1 Dec 2026** - The Map saves a person's email as a fact, not in `person.email`. N
- [ ] **2 Dec 2026** - Country is "USA" in the data and the code, but the decision is
      now "United States" (tracker A11): `src/datafeed/reference.py`, about 20 code
      files, 17 test files, and the rows (actor 899, search_doc 683, hub 27, event 3). N + I
- [ ] **2 Dec 2026** - `person.country_code` is empty and no data field fills it: keep
      or delete? (`tel_num` is kept for the Phone data field.) G
- [ ] **2 Dec 2026** - Event data fields with no column: Registration deadline,
      Audience, Speakers, Agenda, Participating organizations, and the organizer's
      status (Postponed, Cancelled, Unannounced). N
- [x] **2 Dec 2026** - The free event/people Sector won't group in the Directory's
      sector filter until it is matched to the sector table. G
      *Done 11 Dec: migration 011, event and person sectors take listed sectors only.*

## Explore and Map agent vs the data-fields document (events)

- [ ] **2 Dec 2026** - Sector: the Map takes one sector from the database's list; the
      document asks for a free one or two. Decide together with the organizations'
      Primary Sector. G
      *In progress 14 Dec: a map card now shows its sector before Verify, and the person keeps it, picks another or adds a new one with its definition (built 11 Dec, not committed). Other Sectors on the card not built.*
- [ ] **2 Dec 2026** - Description: the Map asks for 2 to 4 sentences, the document 4
      to 6. N
- [ ] **2 Dec 2026** - Dates: the document says MM/DD/YYYY; the Map, its date code
      (`event_dates.py`) and the save step use YYYY-MM-DD. Suggested: the agent keeps
      YYYY-MM-DD, and the screen and downloads show American dates. N + G
- [ ] **2 Dec 2026** - End date of a one-day event: empty in the Map, the start date
      again in the document. N
- [ ] **2 Dec 2026** - Event status: the Map has Upcoming / Past / Date unconfirmed;
      the document has Scheduled, Postponed, Cancelled, Unannounced, Completed. The web
      agent only accepts scheduled, postponed, cancelled
      (`ghus-backend/agents/discovery/page_facts.py:102`). N + I
- [ ] **2 Dec 2026** - Format words: the Map says In-person / Virtual, the document In
      person / Online. N
- [x] **2 Dec 2026** - Event type: free text in the Map (e.g. "demo day"); a type off
      the list is dropped without a word when saved (`save.py`, `event_type`). N
      *Seen again 14 Dec (paid test): "field workshop" saved with no event type.*
      *Fixed 14 Dec on the new database: the research is given the nine listed types; a longer type
      naming one of them is saved as it ("field workshop" -> Workshop); one naming none, or two, is
      left empty and the save note says so ('Event type "demo day" is not on the list...').*
- [ ] **2 Dec 2026** - Place: the Map asks for one "Location" text and the code splits
      it; it never asks for the country. The document has Venue, City, State, Country. N
- [ ] **2 Dec 2026** - Editions: the Map makes one record per edition ("give each its
      own record") and keeps only the last edition of a recurring event; the document
      keeps one record with Other editions (Past / Upcoming). N
- [ ] **2 Dec 2026** - Registration link and Access are not asked by the Map, though
      their columns exist (`registration_url`, `access_type`). N
- [ ] **2 Dec 2026** - Sponsors, Participating organizations, Speakers, Agenda: on
      GHUS request only (Architecture V2), but the Map has no way to take that request. N
- [ ] **2 Dec 2026** - Frequency loses detail when saved: Every two years, Twice a
      year, Quarterly, Monthly and Irregular all become "Recurring" (`save.py:32`). N
- [ ] **2 Dec 2026** - Attendance: the Map's field is still called
      `expected_attendance` and allows past figures without saying Expected or Actual. N
- [ ] **2 Dec 2026** - UM6P/OCP: the Map's definition still includes "UM6P United
      States" (`entity_schemas.py:5`), removed from the document on 2 Dec; and it only
      records found / not_found, not Architecture V2's three states. N
- [ ] **2 Dec 2026** - Why it matched for people: in the agent list, not in the Map. N

## Architecture V2 vs our decisions

- [ ] **1 Dec 2026** - People: Architecture V2 links a person to their department; we
      keep only Organization (the unit goes in Title). G
- [ ] **1 Dec 2026** - Architecture V2 asks for a confidence level on every fact; the
      25 Nov decision removed scores. G
- [ ] **2 Dec 2026** - UM6P/OCP three states (Found / Not found so far / Not yet
      checked) and "check only the pages already read" are only in the general
      instructions, not in any field or code. N

## Organizations spreadsheet (Compass Organization Field Structure, 2 Dec 2026)

- [ ] **2 Dec 2026** - Topic is missing, though Primary Sector refers to it. Technical
      Focus already describes it: rename Technical Focus to Topic. G
- [ ] **2 Dec 2026** - Hub is missing (Architecture V2 5.1). G
- [ ] **2 Dec 2026** - Spinout Of is missing (Architecture V2 section 6). G
- [ ] **2 Dec 2026** - Status and the verification record (Verified By, Date, Notes)
      are not listed; set by the platform. G
- [ ] **2 Dec 2026** - Startup: TRL is back, though TRL was removed on 24 Nov and its
      column deleted (770). G
- [x] **2 Dec 2026** - Primary Sector reuses the sector list; events and people use a
      free sector. One rule for all three. G
      *Done 11 Dec: migration 011, all three take sectors from the list.*
- [ ] **2 Dec 2026** - Networks with several sites: Architecture V2 makes each site its
      own linked record; the spreadsheet puts them in Other Locations. G
- [ ] **2 Dec 2026** - Startup: Founding Location says "leave it empty, not not_found",
      against rule 7 (missing evidence is Not found). G
- [ ] **2 Dec 2026** - UM6P/OCP Connection allows only found or Not Found, not the three
      states. G
- [ ] **2 Dec 2026** - Only the light pull is covered: none of the deep-pull items
      (partners, linked organizations, education programs, facilities, events
      organized, key outputs). Suggested: 6 shared fields and a Light / Deep column. G
- [ ] **2 Dec 2026** - "Name in DB" doesn't match the database: the table is `actor`
      (83 columns) and 50 of the 73 names don't exist (e.g. `other_names` is
      `alt_names`, `state` is `state_code`, `match_reason` is `why_matched`). N + I

## Ecosystem mapping data (meeting of 2 Dec 2026)

- [ ] **2 Dec 2026** - Organization count doesn't match: 472 in the latest mapping,
      469 in the email. G
- [ ] **2 Dec 2026** - The `origin` column shows all three sources (Data Feed,
      Explore and Map, original spreadsheets) as "imported phase 1". G
- [ ] **2 Dec 2026** - The import filled one mapping's empty columns from the other's
      (Fatima Zahra / David): no overlap check in the import code. I
- [ ] **2 Dec 2026** - Companies and an agency labelled as aggregates (John Deere,
      Nutrien, Orsted, US Department of Energy) by the early AI enrichment. G
- [ ] **2 Dec 2026** - Northwestern Chemistry and Chemical and Biological Engineering
      wrongly merged as one. I
- [ ] **2 Dec 2026** - One organization in two sectors (e.g. UMC Space) has no agreed
      representation; links to the Primary Sector rule above. G

## Code and tools

- [ ] **2 Dec 2026** - With `ghus-backend` first on the Python path,
      `ghus-backend/src/db` hides the platform's `src.db` (`get_readonly_connection`
      can't be imported). Scripts must put the platform first. N
- [ ] **2 Dec 2026** - Explore and Map runs (cards, costs, budget approvals) and Review's
      decisions live in SQLite files on the server's disk (`runs.sqlite3`,
      `review.sqlite3`, `/var/data` on Render), and the Data Feed's original files too,
      not in the shared database: no backup with it, and a local server sees different
      maps. N + I
- [ ] **2 Dec 2026** - Directory "Attended" (meeting of 20 Oct) has no column and no
      code yet. N
- [ ] **2 Dec 2026** - The state-to-region list exists twice: the `region_state` table
      and `STATE_TO_REGION` in `ghus-backend/agents/common/geography.py`. I
- [ ] **2 Dec 2026** - Saving a unit (a university's center found for one topic) needs its
      parent: the Data Feed refuses the whole record when the parent isn't in the Directory
      (`src/datafeed/service.py:218`, tracker A10), so the unit-per-topic rule of
      Architecture V2 section 3 can't work yet. N + I
- [ ] **2 Dec 2026** - A city's coordinates are copied onto `actor.latitude/longitude`
      when it is matched, and a failed match is saved as a `location_geocode` fact; events
      and people get no city matching at all. N + I

## New database design vs the current platform (checked 2 Dec 2026)

- [ ] **2 Dec 2026** - The database's safety rules are triggers on the old tables
      (append-only history, no hard delete except through `purge_door_open`, GHUS notes
      written only by people, only a person sets Verified or Rejected, no parent loops,
      allowed link types). The design has none yet: each must be rebuilt on the new
      tables or Architecture V2's rules are no longer enforced. N + I
- [ ] **2 Dec 2026** - `architecture_v2_migration_ledger` is not in the design, but
      AGENTS.md rule 2 requires every migration to be recorded in it. Keep it. N
- [ ] **2 Dec 2026** - Hubs: the 48 hubs all have their narratives (composition,
      strategic value, programs and labs, talent, ...; about 20 columns) shown in the
      Directory and indexed for Ask. The design's `hub` has only a description. G
- [ ] **2 Dec 2026** - `partnership_profile` (28 organizations: why valuable for UM6P,
      Africa mandate, budget, entry points, ...) is read by the Directory and Ask
      (`browse.py:189`, `assemble.py:71`), but the design leaves it out. Keep, move into
      columns, or archive? G
- [ ] **2 Dec 2026** - Sources: the web agent records a source per value (`trust_tier`,
      per-field provenance), the Map a source per card. The design's `record_source` keeps
      only per-record sources and no `trust_tier`, which hub detection and the enrichment
      writer use to choose between sources. Suggested: `record_source` with an optional
      field name, and `source.trust_tier`. N + I
- [ ] **2 Dec 2026** - The web agent keeps the pages it fetched (`raw_document`, 15 files)
      and the domains it has seen (`discovered_domain`, 5 files) between its steps; the
      design drops both. They need a home (a page store in Supabase Storage, and
      `run.state` or a small table). I
- [ ] **2 Dec 2026** - The web agent ranks and routes results with scores (`fit_score`,
      `score_band`, about 23 files). The 25 Nov decision removes scores from what people
      see; the agent still needs them internally (in `run_item.payload`). I
- [ ] **2 Dec 2026** - `sector` in the design has only a name, but the code uses its
      `code` (Data Feed, staging, the Map) and `is_thematic` (8 thematic sectors, 6
      files). Keep both columns. N
- [ ] **2 Dec 2026** - Accounts: `app_user` must keep the link to Supabase Auth
      (`auth.users`, which holds the passwords) and `sessions_valid_after` (signing out
      everywhere); notifications keep `dedupe_key`, usage keeps `cost_basis` and
      `trigger`. N
- [ ] **2 Dec 2026** - Rule 1: only `promote.py` and `decisions.py` may write records. Every
      new table a save touches (record, change_log, record_source, relationship, decision)
      must be written by those two only, and their "permitted writes" tests rewritten. I
- [ ] **2 Dec 2026** - Rule 5: `aggregate` must stay out of the categories and of every
      list given to the agents when the data is moved (aggregates are set aside today). N + I
- [ ] **2 Dec 2026** - Every reader and writer of the current tables changes: at least 63
      code files query them directly, plus 48 test files, plus the legacy Streamlit `app.py`, which would stop
      working. N + I

## Connections between the platform and the database (checked 2 Dec 2026)

- [ ] **2 Dec 2026** - Every connection uses the `postgres` superuser: Render's one
      `DATABASE_URL` and all five local settings (`DATABASE_URL`,
      `DISCOVERY_REQUESTS_DATABASE_URL`, `REVIEW_ADMISSION_DATABASE_URL`,
      `DATAFEED_DATABASE_URL`, `COPY_DATABASE_URL`). The "least-privilege writer role" in
      `.env.example` is not used, and the `rag_readonly` role can read no table. Ask's
      AI-written SQL is held back only by the session being read-only. I
- [ ] **2 Dec 2026** - Ask's router gives the AI a written description of the tables
      (`src/router.py`, `SCHEMA`: actor_read, hub, hub_actor, event, partnership_profile,
      the status and region codes, "USA vs United States"). It must be rewritten for the new
      tables, or every structured question fails. N
- [ ] **2 Dec 2026** - The backend reaches the database through SQLAlchemy models (62
      tables described in `ghus-backend/src/db/models.py` and `models_v2.py`); they must be
      rewritten for the new tables. I
- [ ] **2 Dec 2026** - Neither connection sets a schema: the code uses bare table names
      (`public`) and `compass.` names for accounts (about 89 places). Putting the new
      tables in a new schema means setting it in `src/db.py` and
      `ghus-backend/src/db/session.py`, and changing the `compass.` names. N + I
- [ ] **2 Dec 2026** - Logins: Supabase Auth's `auth.users` (5 accounts) is linked to
      `compass.user_profile` by user id. The ids must be copied as they are, or nobody can
      sign in after the switch. N
- [ ] **2 Dec 2026** - Supabase turns row security on for every new table (`ensure_rls`),
      and the public schema is open to Supabase's web API (2 tables have read policies for
      signed-in users). Fine while the platform connects as `postgres`; decide whether the
      new schema is exposed to that API at all. N + I
- [ ] **2 Dec 2026** - Moving the Data Feed's files to Supabase Storage needs a Storage key
      on Render, which today has only `DATABASE_URL`, the AI keys and the data folder. N
      *In progress: the code reads `DATAFEED_STORAGE_URL` / `_KEY` (Ismail, 11 Dec); the key is not yet on the server.*
- [ ] **2 Dec 2026** - To rebuild on the new tables: the `vector` extension and Ask's
      embedding index, and today's 161 indexes and 709 foreign-key, check and unique
      constraints (only those the new tables need). N + I

## Approved field definitions (Field definitions.xlsx, in the code since 2 Dec 2026)

Ismail's commit `0e168e9` brought GHUS's "Field definitions.xlsx" into
`ghus-backend/agents/collection/definitions/field_definitions.json` (157 fields:
organizations 75 light + 37 deep, events 27, people 18). Found while starting the build:

- [ ] **3 Dec 2026** - Startup: TRL is in the approved definitions, though TRL was removed
      on 24 Nov and its column deleted (770). G
- [ ] **3 Dec 2026** - Organizations have both Topics and Technical Focus, which describe
      the same thing ("narrower than its sector"). G
- [ ] **3 Dec 2026** - No Hub and no Spinout Of field for organizations (Architecture V2
      5.1 and section 6). G
- [ ] **3 Dec 2026** - Events and people have no Why it matched and no Sources in the
      approved definitions; organizations have both (`match_reason`, `match_strength`,
      `source_urls`). The agent list (`docs/COMPASS_DATA_FIELDS_FOR_AGENT.md`) has them for
      all three. G
- [ ] **3 Dec 2026** - The deep pull is 37 fields per category (e.g. `spinouts`,
      `recurring_events`, `key_reports`), not the 6 shared fields suggested on 2 Dec: the new
      design's columns must follow the approved list. N
- [ ] **3 Dec 2026** - Dates in the approved definitions are MM/DD/YYYY; the Map and the
      database use YYYY-MM-DD (see "Explore and Map vs the document"). N + I

## Reference lists for the new database (checked 3 Dec 2026; 003 applied the same day, sectors left for later)

- [x] **3 Dec 2026** - Sector names differ between the field definitions and the live
      `sector` table: the organization definition says "Healthcare" is Health, while the
      event and people definitions use "Healthcare" and the live table says "Healthcare";
      the definitions say "Energy", the live table says "Energy Transition". One spelling
      must be chosen before the new `sector` list is filled. N
      *Done 11 Dec: migration 011 names them Energy, Health and AI & Data (meeting of 8 Dec).*
- [ ] **3 Dec 2026** - "Artificial Intelligence" and "Sustainability" are live sectors,
      but the definitions say a sector is a field, not a subject; they may be topics. The
      examples "Finance" and "Education" are not on the live list. N
      *In progress: 011 added Finance & Investment and Chemistry; Sustainability stays, not a priority, until its records are reassessed; Education is not on the list.*
- [x] **3 Dec 2026** - The live `actor_category_type_definition` has 106 types, of which
      37 are old inactive ones (e.g. "Testbed", "Health system"); only the 69 active ones,
      which match the field definitions, went into the new `category_type` (migration 003). N
- [ ] **3 Dec 2026** - The state list has 50 states + DC only: an organization in Puerto
      Rico or another territory cannot get a state or region. N
- [x] **3 Dec 2026** - Migration 002 made a city name unique per state, but the Census list
      has 84 pairs of different places with the same name in one state (two "Mount Olive" in
      Alabama). Migration 003 drops that rule; the Census ID stays unique. N
- [ ] **3 Dec 2026** - Because of those 84 pairs, a city name and state alone cannot always
      pick one place: the save must choose (e.g. the one with the larger population, or ask
      the reviewer) when `city_id` is set. N

## City and state in the new database (checked 3 Dec 2026)

- [ ] **3 Dec 2026** - State other spellings are only the full name and the code
      ("arizona", "az"), plus 7 for DC: abbreviations such as "Ariz.", "Calif.", "Mass.",
      "N.Y." are not recognized. (I said on 3 Dec that "Ariz." works: it does not.) N
- [ ] **3 Dec 2026** - Some city names are the Census names, not the names people use:
      "Urban Honolulu", "Nashville-Davidson", "Louisville/Jefferson County metro
      government", "Lexington-Fayette", "Athens-Clarke County", "Augusta-Richmond County",
      "Boise City", "San Buenaventura (Ventura)", "El Paso de Robles (Paso Robles)". They
      would show this way in the City filter. N
- [ ] **3 Dec 2026** - The live matching key (`normalized_name`) drops "City" and "Village",
      so 251 pairs share a key ("Hot Springs" and "Hot Springs Village", "Lake City" and
      "Lake Village"): matching on the key alone can pick the wrong place. Match the exact
      name first. N
- [ ] **3 Dec 2026** - 76 of the 867 live organizations with a city and state have a city
      that is not on the Census list: "New York City" (33, Census says "New York"),
      "Urbana-Champaign" (14, two cities), "Washington D.C.", "St Louis", "Pittsburg" (typo),
      several cities in one field ("Tampa / Mulberry", "Houston / Galveston / ..."), a long
      sentence in Idaho, and sites that are not Census places (Research Triangle Park,
      University Park, Upton, Abbott Park, Thacker Pass, Bingham Canyon, Clayton Valley).
      Some New England towns are missing too (Norwell, Natick): they are Census "county
      subdivisions", not "places". N
- [ ] **3 Dec 2026** - In the new design an organization gets its map position only from
      `city_id` (no latitude/longitude column): every organization whose city is not on the
      list falls off the map (826 live organizations have coordinates today). N
- [ ] **3 Dec 2026** - Live data errors to fix during the copy: "Fishers, NY" (Fishers is in
      Indiana), "Boston, TX", "Atlanta. GA" as a city. N
- [ ] **3 Dec 2026** - Live `actor.country` is "USA" for 899 organizations; the new tables
      refuse "USA", so the copy must write "United States". N
- [ ] **3 Dec 2026** - Nothing stops a `city_id` from another state (city Phoenix, AZ on a
      record whose state is MA), and nothing stops a state on a record whose country is not
      the United States. N
- [ ] **3 Dec 2026** - `organization.region` is a free-text column filled by hand or code,
      though the definition says it is set automatically from the State; it can drift from
      the state. Events and people have no region column at all (live `event` has one). N

## Safety rules, migration 004 (tested 3 Dec 2026)

- [x] **3 Dec 2026** - A record can never be removed for good: deleting it is itself a change,
      so it always has change_log rows, and change_log (like decision) points to the record
      and can never be removed. The purge rule and the "history is never changed" rule
      conflict. To decide: keep the history of a removed record (drop the link from
      change_log and decision to record, keep the id) or remove it with the record. N
      Decided 4 Dec: keep the history (004 updated, tested).

## Connection test of the new database (4 Dec 2026, docs/NEW_DATABASE_CONNECTION_TEST_2026-12-04.md)

- [ ] **4 Dec 2026** - `src/db.py` does not set `sslmode`: the connection is encrypted today,
      but would fall back to unencrypted if SSL failed. `sslmode=require` forbids that. N
- [ ] **4 Dec 2026** - Review Results shows built-in category and sector lists from the code
      when the database cannot be read (`_fallback_sectors` in `backend/app.py`,
      `src/review/taxonomy.py`, with "Energy" and "Chemistry"), so a broken database looks
      like a working page. Several other requests answer with an empty list instead of an
      error. I
- [ ] **4 Dec 2026** - The platform reads its database from eight settings, not four
      (`DATABASE_URL`, `DATAFEED_`, `REVIEW_ADMISSION_`, `DISCOVERY_REQUESTS_`, `BROWSE_`,
      `GHUS_ACCOUNTS_`, `REVIEW_SOURCE_` or the file in `REVIEW_SOURCE_POSTGRES_ENV_FILE`,
      `COPY_DATABASE_URL`): on switch day all must change together. N + I
- [ ] **4 Dec 2026** - The code that names database tables is at least 138 files (67 tables),
      not 63; about 50 backend files also use SQLAlchemy models. The earlier count was low. N
- [ ] **4 Dec 2026** - No index on `us_city.normalized_name` alone: a city lookup without a
      state takes 175 ms. N

## Page by page (4 Dec 2026, docs/NEW_DATABASE_PAGE_BY_PAGE.md)

- [x] **4 Dec 2026** - `partnership_profile` ("why valuable for UM6P", ~28 records) has no
      place in the new design, but Ask and the Directory both read it (the "has profile"
      filter). Decided 4 Dec: dropped (original-mapping data, no agent fills it); Ask and the
      Directory stop using it. N
- [x] **4 Dec 2026** - Sectors are now blocking: the Directory filter and Explore and Map's
      sector choice read the sector list, which is empty in the new database. Decided 4 Dec:
      today's 8 names as they are (migration 005). N
- [ ] **4 Dec 2026** - The new `search_doc` has only `record_id` (no type, no name): Ask must
      join `record`. People are not in today's Ask index at all. N
- [ ] **4 Dec 2026** - Saving a map today passes through five stages and eight old tables
      (Data Feed preview, staging, admission, promote); the new design needs one writer for
      it and for the Directory buttons, which AGENTS.md rule 1 does not allow yet (only
      `promote.py` and `decisions.py` may write). N + I

## Decisions for the page-by-page work (4 Dec 2026)

- [x] **4 Dec 2026** - Code changes for the new database go on a branch (`new-database`);
      `main` and the live platform stay as they are until switch day. N
- [x] **4 Dec 2026** - Pages are tested with a sample copied read-only from the live
      database; it is test data only and is emptied before the real load (the 2 Dec decision
      was to start clean from the two spreadsheets). N
- [x] **4 Dec 2026** - The 356 original-mapping events (`imported_phase1`, 7 June - 18 Sept)
      are to be deleted: they are not copied. 8 Explore and Map events remain. N
- [x] **4 Dec 2026** - Sectors: today's 8 active names as they are (Agriculture, Water, Energy
      Transition, Healthcare, Artificial Intelligence, Mining, Specialty Chemicals,
      Sustainability); the two inactive ones (African Diaspora, Cross-Thematic) are not
      copied. The Health/Healthcare and Energy/Energy Transition wording in the field
      definitions is still to align. N
- [ ] **4 Dec 2026** - The new `record.origin` list says "Imported", but on 2 Dec the team
      renamed the three sources: Data Feed, Explore and Map, **Original Mapping**. The list
      should say "Original Mapping" (a small migration, before the real load). N
      *In progress: migration 014 (Ismail, 11 Dec) added Monitor and Update, Hub detection, Updating agent and Manual, and kept "Imported" for the original mapping. The name the page shows is still to change (next item).*
- [ ] **4 Dec 2026** - The 48 hubs are all from the original mapping and none is marked
      approved in the live database (`approved_at` empty); the sample copies them as
      "Approved" so the Directory shows them. To confirm for the real load. N
- [ ] **4 Dec 2026** - On the live database, the 8-second limit on the SQL that Ask's AI
      writes (`src/db.py` `get_readonly_connection`) is not applied: the Supabase pooler
      drops it and the limit is 2 minutes. Fixed on the `new-database` branch (set on the
      session after connecting); `main` still has it. N

## Ask COMPASS on the new database (4 Dec 2026, branch new-database)

- [ ] **4 Dec 2026** - The SQL that Ask's AI writes runs on a read-only connection that can
      read every table, including people's email and phone and the accounts tables. The
      instructions now say never to select email or phone, but nothing enforces it. A
      database role that sees only the record tables would. N
- [ ] **4 Dec 2026** - Ask's answers give people pronouns ("His LinkedIn profile...") that no
      record states. The answer instructions (`src/generate.py`) should use the person's name
      or "they". N
- [ ] **4 Dec 2026** - The Directory's lists open their own connection (`src/browse.py`
      `_readonly`, `BROWSE_DATABASE_URL`), so they do not get `DATABASE_SCHEMA`: fix with the
      Directory page. N
- [x] **4 Dec 2026** - Ask's cost per signed-in user is recorded through the accounts tables,
      not yet on the new database; Ask answers, the cost is not recorded until accounts move. N
      *Done: every AI call of a question is a row of `usage` with who asked (8 and 30 Dec).*
- [ ] **4 Dec 2026** - Two platform tests already fail on `main` (checked on a clean copy):
      `test_review_runs.py::test_every_actor_review_kind_the_database_allows_reaches_the_screen`,
      and `test_discovery_bridge.py::test_plan_and_check_never_set_the_write_switch_and_only_apply_does`
      (passes alone, fails in the full run: another test leaves something behind). I

## Ecosystem Directory on the new database (4 Dec 2026, branch new-database)

- [x] **4 Dec 2026** - People and events have no GHUS Notes column in the new tables (only
      organizations have `ghus_notes`; events have the four GHUS event-note fields). The
      Directory's notes box for a person or an event shows empty and cannot be saved. N
      *Done 11 Dec: migration 015 (Ismail); the Directory's GHUS Notes box saves for organizations, events and people.*
- [ ] **4 Dec 2026** - The Directory buttons record who decided (`decision.by_user_id`, required):
      they cannot work on the new database until people have accounts there (`app_user`,
      linked to the new project's Supabase Auth). N
- [ ] **4 Dec 2026** - The card's "Sources" and "Verified on ... by ..." are empty for the
      sample: the copy brings no sources (`record_source`) and no decisions. The real load
      should bring the sources. N
- [ ] **4 Dec 2026** - The page still shows two origin labels ("AI mapped", "Imported"): Data
      Feed records show as "Imported". The 2 Dec names (Data Feed, Explore and Map, Original
      Mapping) are a page change still to make. N
      *Still open 14 Dec: the database has the labels since 014; `frontend/index.html` and `src/browse.py` still show "AI mapped" / "Imported".*
- [ ] **4 Dec 2026** - Ismail pushed 2 Data Feed commits to GitHub `main` on 3 Dec
      (`1cf9171`, `3d10b60`) that are not in this computer's `main` or the `new-database`
      branch. No file overlaps with the branch; pull them before the next merge of `main`
      into the branch. N
- [ ] **4 Dec 2026** - The backend's own tests (run with `ghus-backend/.venv`) have 3 failures
      that were already there before the new-database work: the generated-migration checks
      for 800, the organization package and 484. I

## Current tables with no place in the new design (checked 4 Dec 2026)

All 74 current tables and views were compared with the 26 new tables. Five jobs have no place
or only part of one:

- [x] **4 Dec 2026** - `deleted_record` keeps a line after a record is removed for good (name,
      copy, reason, who, purge report). The new design loses it on purge: same decision as
      migration 004's history-on-purge conflict. N
- [x] **4 Dec 2026** - `record_owner.source_ref` remembers which map or import brought each
      record. The new design gets it from `run_item` only once maps move from SQLite into
      request/run/run_item; until then a `source_ref` column on `record` would keep it. N
      Decided 4 Dec: `record.source_ref` (migration 006, tested). Deleted records: history kept (004).
- [ ] **4 Dec 2026** - `hub_assignment_evidence` (148 rows): why an organization was or was
      not put in a hub (topic, distance, radius, outcome). `relationship` keeps only the
      distance of kept members. Decide when hub detection is rebuilt. N
- [ ] **4 Dec 2026** - `discovered_domain` (678 rows): the agents' memory of websites already
      read or blocked. Decide when the Updating agent is rewritten. N
- [ ] **4 Dec 2026** - `invitation` history (accepted, revoked, by whom): `app_user` keeps only
      the current status; record the events in `audit`. N
- [ ] **4 Dec 2026** - Explore and Map's maps and the Review Results list are SQLite files on
      Render's disk, not in Postgres; the new design gives them `request`/`run`/`run_item` and
      `review_item`. N
- [ ] **4 Dec 2026** - The platform connects to the new database as `postgres`, which can switch
      the safety rules (004) off with `session_replication_role`: the rules protect against
      mistakes in code, not against someone bypassing them on purpose. A platform login
      without that right would close it. N

## Explore and Map on the new database (4 Dec 2026, branch new-database)

- [ ] **4 Dec 2026** - Explore and Map's save check also asks the backend to check the cards
      (`service._backend_check`, through the bridge); the backend still reads the old tables,
      so on the new database that check is skipped with a note. It moves into the new writer. N
- [ ] **4 Dec 2026** - Map event cards keep their start date as `next_date`, while the agent's
      data fields and the new tables say `start_date` (save.py maps one to the other). N

## Monitor and Update, Review Results (traced 4 Dec 2026, docs/NEW_DATABASE_PAGE_BY_PAGE.md part 2)

- [x] **4 Dec 2026** - The new `review_item` kinds (New record, New value, Possible duplicate,
      Category doubt, Hub proposal) miss four of Review Results' card kinds: a link between
      organizations, hub membership, a location that could not be placed, "please verify". N
      *Done 11 Dec: migration 013 (Ismail) adds the Proposal kind: a link, a hub membership, a location or "please verify".*
- [ ] **4 Dec 2026** - Monitor and Update's one-organization checks keep their pages and
      results as files on the server's disk (`agents/runs/actor-updates`), like the maps and
      Review's SQLite store: a third place outside the database. N
- [ ] **4 Dec 2026** - About 30,000 lines of backend agent code (`agents/collection`,
      `agents/discovery`) write the old working tables (`search_candidate`, `staged_record`,
      `collection_run`...); moving Monitor and Update and Review Results means changing what
      they write. N + I

## Data Feed and Dashboard (traced 4 Dec 2026, docs/NEW_DATABASE_PAGE_BY_PAGE.md part 3)

- [ ] **4 Dec 2026** - Data Feed keeps every original file, the "organizations not in the
      directory" list and the Complete and Update logs on the server's disk (`.datafeed/`);
      Render empties it on redeploy, so Import History's file download can already be lost. N
      *In progress: migration 016 (bucket `datafeed-originals`) and `src/datafeed/originals.py` (Ismail, 11 Dec) also keep the file in Storage, once `DATAFEED_STORAGE_*` is set on the server.*
- [ ] **4 Dec 2026** - New database: `run_item.outcome` has no way to tell "added as new" from
      "matched an existing record" (both `Saved`), nor `Withdrawn`; Import History needs both. N
- [ ] **4 Dec 2026** - Dashboard's Directory activity and spending match people by a typed name
      (`reviewer`, `decided_by`, `initiated_by`), not by account; spending misses Ask, the
      Directory's AI calls and maps run on another computer (SQLite map store). N

## "Compass: sectors and mapping the same organization twice" (Zahra, 6 Dec 2026) vs the new database (checked 7 Dec 2026)

- [x] **7 Dec 2026** - Sector names conflict: the document's 7 UM6P Priority Sectors (Agriculture,
      Water, Energy, AI & Data, Mining, Specialty Chemicals, Health) vs migration 005's 8
      (Energy Transition, Healthcare, Artificial Intelligence, and Sustainability, which the
      document does not have). N
      *Done 11 Dec: migration 011, the 7 priority sectors plus Chemistry and Finance & Investment; Sustainability stays, not a priority, until reassessed.*
- [x] **7 Dec 2026** - The document says records point to sectors by link, never by typed name;
      the new database stores `primary_sector` / `other_sectors` as text (decision of 3 Dec). N
      *Done 11 Dec: migration 011, Primary Sector is held by a foreign key; the sector lists accept listed sectors only and follow a renamed sector.*
- [ ] **7 Dec 2026** - `organization.other_sectors` says "up to two more"; the document says no
      fixed limit. The `primary_sector` comment says to write a new name freely; the document
      says Suggested, approved by a person. N
      *In progress: 011 adds the Suggested status, and the map card now lets a person approve, change or add the sector before it is saved (11 Dec, not committed). The column comments are still to check.*
- [x] **7 Dec 2026** - `sector` has no Definition / Examples included / Belongs elsewhere /
      Status (Approved, Suggested) / Created from. N
      *Done 11 Dec: migration 011.*
- [ ] **7 Dec 2026** - Sector boxes: the document puts every field whose answer depends on the
      mapped sector in a per-sector box that maps add to; the new database keeps them as single
      columns on `organization` (Match Reason, Current Activities, Technical Focus, the
      category fields "on the requested topic"...), which a second map would overwrite. The
      field definitions are not yet tagged Organization info / Sector box. N
- [ ] **7 Dec 2026** - Investment focus / Grant focus (free text, incl. areas not on the list)
      vs `investment_sector_focus text[]`; foundations have no Grant focus column. N
- [ ] **7 Dec 2026** - Topics: the document keeps topics per sector box and per map; the new
      database has one `topics` list per record. N

## Meeting 7 Dec 2026 (sectors, duplicates, parent pages) vs the new database (checked 8 Dec 2026)

- [ ] **8 Dec 2026** - `organization.primary_sector` comment says "decide from what the
      organization does, not from the search that found it"; the meeting set it from the first
      map's sector, by the code. `other_sectors` says "up to two"; the meeting says no limit,
      list sectors only. N
- [ ] **8 Dec 2026** - `event.sectors` and `person.sectors` comments still suggest names off the
      list ("Healthcare", "Finance", "Education"). N
      *In progress: since 011 those names are refused; the comments themselves are still to update.*
- [ ] **8 Dec 2026** - `organization.topics` is "from the organization's own programs, not the
      search that found it"; the meeting's highlighted topics are what it was mapped for: two
      different things, only one column. N
- [ ] **8 Dec 2026** - `request` / `run` have no sector or topic column (only `scope` jsonb), yet
      parent pages group children by the sector of the map that found them. N
- [x] **8 Dec 2026** - Parent stored twice: `organization.parent_organization` (text) and
      `relationship` type `unit of`. The parent pages need the link; the text can disagree. N
      *Done 11 Dec: migration 012 makes the unit of link from Parent Organization by rule (`set_from_field`), so the two stay together.*
- [ ] **8 Dec 2026** - The live database's duplicate check treats a different sector as a new
      organization (promote.py sector test), so the live data and spreadsheets may hold one
      organization several times by sector: merge before the load. The new database's
      matching (website, or name + state) already ignores sector, as check 1 wants. N + I
- [ ] **8 Dec 2026** - Description: 2 Dec said "fit the mapped sector", 7 Dec says "about the
      organization only"; Ismail's enrichment prompts must follow 7 Dec. I
- [ ] **8 Dec 2026** - Pausing Render takes the live platform offline (team logins, the pilot)
      until the hosting email to Mehdi is answered. N
      *In progress: the hosting email to Mehdi was finalized 11 Dec (with Ismail's $18 Render charge); to send.*
- [ ] **8 Dec 2026** - `directory.role` is empty in the new database (002 created it, no
      migration fills it), and `app_user.role` must name a role: no account row can be added
      until admin / editor / viewer are loaded. N
- [x] **8 Dec 2026** - Review kinds: "link to this parent?" (parents added later) has no
      `review_item.kind` either; add it with the four missing kinds (open since 4 Dec). N
      *Done 11 Dec: migration 013, a Proposal of kind link.*
- [x] **8 Dec 2026** - The writer is not wired to the pages yet, and a value the database
      refuses comes back as a database error. Done 8 Dec: routes on the writer, refusals as
      sentences. N
- [ ] **8 Dec 2026** - `decision.action` has no "Restore to directory" apart from "Restore": a
      restore after a removal and after a deletion are told apart only by the decision's
      notes. N
- [x] **8 Dec 2026** - **Bug in the new project (004 applied 4 Dec)**: the name rule reads
      `name`, but `person` has `full_name`, so adding or editing any person fails. Fix drafted
      as migration 008, tested locally. Applied 8 Dec. N
- [x] **8 Dec 2026** - The Directory's buttons need a signed-in account, but signing in still
      reads the old accounts tables (`compass.user_profile`), which the new database does not
      have: on the new database nobody can use the buttons until accounts move to
      `directory.app_user`. N
      *Done 31 Dec: accounts read `directory.app_user`.*
- [x] **8 Dec 2026** - Owner notifications from the Directory buttons are off on the new
      database (they read the old accounts tables); back with the accounts move. N
      *Back 31 Dec.*
- [ ] **8 Dec 2026** - With individual accounts off, the record page offers "Delete" as Remove
      from the Directory (no 30 days, no Pending Deletion), and there is no button to restore a
      removed record: the 30-day Delete only shows once sign-in is on. N
- [ ] **8 Dec 2026** - Not on the new database yet (errors or empty when run locally on it):
      Dashboard (directory activity reads `review_admission_decision`), Monitor and Update
      (discovery requests), Review Results, Data Feed imports, Explore and Map Save. N
      *In progress: Explore and Map Save and Review Results' decisions go through the writer since 9-11 Dec; Dashboard, Monitor and Update and Data Feed imports not rechecked.*
- [x] **8 Dec 2026** - Directory buttons tested on the new database (browser + routes). Fixed:
      (1) people and events showed a GHUS Notes box they cannot save - hidden; (2) event lists
      shown with ";" but split on "," - now ";" first, sponsors only ";"; (3) Frequency offered
      "Not Found", refused by the database - saved as empty; (4) a wrong Access value got a vague
      message - now lists the allowed values; (5) Region took any text ("Somewhere") - now only
      the regions of the state list. N
- [x] **8 Dec 2026** - Park has no Directory button or route (the writer has it; Review
      Results parks today). N
      *Fixed 14 Dec: Park on a Directory page waiting for a decision (Pending Review), with an optional reason;
      route POST /api/browse/{kind}/{id}/park (permission review.decide) -> writer.directory.park. A Verified
      record offers no Park (Delete if it should not be kept); a Parked one offers Verify.*
- [x] **8 Dec 2026** - **Shown on real map data**: matching treats every address on one main
      domain as the same organization. Saving 3 UF cards from the Florida phosphate map (all on
      ifas.ufl.edu) added SWES, then merged UF/IFAS (its own parent) and Everglades REC into it
      (local test database only). Fixed 8 Dec with the new matching rules: rerun, the 5 UF cards
      gave 4 separate records and 1 possible, none merged. N
- [x] **8 Dec 2026** - Several map cards give a blog page as the website (blogs.ifas.ufl.edu,
      mosaicfloridaphosphate.com for FIPR): the 29 Nov "website must be its own" rule does not
      catch them. N
      *Fixed 14 Dec for blogs, news and press pages (blogs.ifas.ufl.edu, .../news/...): never kept as a
      website. Another organization's site sharing a word of the name (mosaicfloridaphosphate.com for FIPR,
      through "phosphate") is still accepted.*
- [x] **8 Dec 2026** - A map can hold the same organization twice under two names
      ("Everglades Research and Education Center, University of Florida" and "UF/IFAS
      Everglades Research and Education Center"): their names are under 90% similar, so both
      are saved. Catching it belongs to the map's own de-duplication (src/map_agent/dedup). N
      *Fixed 14 Dec: a unit whose own name is the same and whose parent is written once as initials and once
      in full ("..., University of Florida" / "UF/IFAS ...") is marked as a possible duplicate on both cards,
      never merged; two parents both written out stay two places.*
- [x] **8 Dec 2026** - On the new database, Review Results' background sync
      (`retire_map_copies` in src/review/store.py) still opens the SQLite map file; it fails
      (logged, caught) until Review Results moves. N *Fixed 9 Dec: no sync on the new database.*
- [ ] **8 Dec 2026** - The maps in the local SQLite file are not in the new store; only the
      Florida phosphate map was put there for the check. A copy script (dry run first) is
      needed before switch day. N
- [ ] **8 Dec 2026** - The page tests (`tests/*.mjs`, Node) cannot run on this Mac (no Node):
      the Dashboard card change is checked in the browser only. N
- [ ] **8 Dec 2026** - Spending on the new database leaves out Data Feed research, Monitor and
      Update and one-off organization updates until they write `usage` (the card says so). N
- [x] **9 Dec 2026** - Organization matching (`src/datafeed/matching.py`, `Matcher.actor`)
      reads at most 200 organizations whose name contains the card's first word, in no order.
      A common first word ("University", "Florida") can leave the record with exactly the
      same name out, so the card is held as possible or added a second time. Seen in the
      throwaway test database (107 copies of one test name): two Map Save tests now fail
      there. Fix: put the exact name first in that query, and empty the test database
      between runs. N *Fixed 9 Dec.*
- [ ] **9 Dec 2026** - On the new project, the Florida map's card "Everglades Research and
      Education Center, University of Florida IFAS" is marked Waiting in Review, but no Review
      card exists for it: it was sent to the live database's Review before the map was moved
      into the new store. It goes with the real data load. N
- [x] **9 Dec 2026** - Explore and Map's "Possible duplicate" cards on the new database are
      not linked to their run item (`hold_possible` has no run_item_id), so deciding one in
      Review does not update the map's card. N *Fixed 9 Dec.*
- [x] **9 Dec 2026** - Review's Verify confirmation still says it "collects its full profile for
      this topic, and lets it join a hub" (the old flow). On the new database Verify only saves
      the record; the sentence should say so (`frontend/review.js`, shared with the live
      platform, so a wording for both). N
      *Still open 14 Dec: the sentence is in `frontend/labels.js:297`, not `review.js`.*
      *Fixed 14 Dec: "Verifying saves this organization to the Ecosystem Directory. The decision is kept in
      history permanently." True on both platforms (`frontend/labels.js`).*
- [x] **9 Dec 2026** - Review on the new database still offers Park on a card already parked
      (it answers "already parked") and the Edit form on it (refused: edit it in the
      Directory). Hiding both for a parked card is a page change (`frontend/review.js`). N
      *Fixed 14 Dec: a parked card offers no Park; a card whose record was parked into the Directory offers no
      Edit and says to edit it in the Directory (`frontend/review.js`).*
- [x] **11 Dec 2026** - A map's possible duplicate decided "Same as" in Review Results gets the
      run_item outcome `Updated existing` (`writer/review.py`), but the map's store read only
      Saved and Rejected (`src/map_agent/pg_run_store.py`), so the map card never showed it was
      decided. Fixed 11 Dec: the store reads Updated existing as saved to that record
      (`tests/test_map_writes.py`). N
- [ ] **11 Dec 2026** - Ismail's five new backend test files (`tests/agent/test_directory_*`) need
      both `psycopg` and `sqlalchemy`; neither local environment has both, so they don't run
      on this Mac. Three `tests/db` generator tests also fail, as they did before the pull. N
- [x] **11 Dec 2026** - Two migrations numbered 010 for the new database: the new project's ledger
      records 010 = `010_run_item_outcomes.sql` (applied 9 Dec, file now only on the backup
      branch), while `new-database` has Ismail's `010_sector_list.sql`. Fixed 11 Dec: 010 back
      on the branch; Ismail's renumbered 011 (sectors), 012 (parent links), 013 (review kinds). N
- [x] **11 Dec 2026** - Ask's router (`src/router.py`) lists the old sector names; after migration
      010 (sector list) Energy / Health / AI & Data questions would find nothing. Fixed 11 Dec:
      it reads `directory.sector`. Ask's document index still needs a rebuild once 011 is applied. N
      *In progress: Ismail refreshed the index text on the new database on 14 Dec (`src.embed --text-only`,
      45 texts with the renamed sectors, 3 records added); the embeddings still need the paid rebuild.*
- [x] **11 Dec 2026** - The decision log said our 010 (run_item outcomes) was "waiting for your yes";
      the new project's ledger shows it applied on 9 Dec. N
      *Done 11 Dec: the decision log now says 010 was applied 9 Dec.*
- [x] **11 Dec 2026** - Migrations 014, 015 and 016 (Ismail, applied 11 Dec) name the wrong rollback
      file in their header: "rollback/013_origin_labels.sql", "rollback/014_ghus_notes_people_events.sql",
      "rollback/015_datafeed_storage.sql"; the files are 014, 015 and 016. Comments only. N *Fixed 14 Dec (I).*
- [ ] **11 Dec 2026** - 013 was applied twice-over in intent: Ismail applied 013-016 at 17:24 UTC,
      15 minutes after our 012, while 013 was waiting for Nouhaila's yes here. No harm (same SHA-256
      as the reviewed file), but the two of us applied to the new project without telling each other. N
- [x] **11 Dec 2026** - `scripts/run_new_database_local.py` looked up "the one active account" even
      when COMPASS_LOCAL_TEST_USER_ID was set, so it could not run on a database with several accounts.
      Fixed 11 Dec: the lookup runs only when the setting is not given. N
- [ ] **11 Dec 2026** - The writer tests add sectors to the throwaway test database and never remove them
      (`Space Industry <tag>`, `Ocean Economy <tag>`); they pile up in its sector list until it is rebuilt.
      Test database only. N
- [x] **11 Dec 2026** - A map card whose research named no sector still gets the map request's sector as
      its suggestion (e.g. "Water" for "Map water and space organizations"): the old automatic pick.
      Now visible on the card before Verify, so the person can change it. N
      *Done 14 Dec: only the card's own sector is suggested; with none, the confirm step at Verify opens on "No sector for now".*
- [ ] **14 Dec 2026** - Washington DC was decided by Ismail alone, twice in one day (13:22 "a city with no
      state", 14:46 "keeps the state DC"), on the new database, which is Nouhaila's build. To agree together. N + I
- [x] **14 Dec 2026** - Migration 017 (Washington DC) is written and merged into `new-database` but not applied.
      The test database already has it (18 migrations); the new project does not. It needs a yes, a backup, and
      an agreement on who applies it (after the double apply of 013). N + I
      What 017 does, line by line, and how it was tested: `docs/NOTE_MIGRATION_017.md` (Ismail, 14 Dec).
      *Applied 31 Dec by Ismail, after a backup.*
- [ ] **15 Dec 2026** - Agent optimization merged into `new-database` (merge e38b56d): new agent models, the one duplicate rule on the new tables, Complete and Update for organizations. See `docs/NOTE_AGENT_MERGE_2026-12-15.md` (Ismail). N
- [ ] **14 Dec 2026** - Ismail refreshed Ask's index text on the new project on 14 Dec without telling Nouhaila
      first (search text only, no records). N + I
- [x] **14 Dec 2026** - On a map card, "No sector yet" (11 Dec) did not save the record with no sector: the server
      filled the empty sector with its own pick (`_save_picks`, `auto_sector`), so the card said "with no sector"
      while the record got one. N *Fixed 14 Dec: a sector confirmed at Verify is kept as chosen, empty included.*
- [x] **14 Dec 2026** - An organization with no Category did not appear in the Directory's list on the test
      database (found by searching for one by name; it opened directly by its id). Real saves always give a
      category, but the load or a hand-made record might not: check whether the list hides records with no
      category, and show them as "No Category Yet" if so. N
      *Checked 14 Dec: the category was not the cause, the country was. The list starts on Country = USA,
      which hid any organization with no country (or one the page cannot read). Fixed: those now stay in
      the USA list. A record with no category was always shown.*
- [ ] **14 Dec 2026** - The new database holds 16 made-up example records (names ending "(example)": 9
      organizations, 4 people, 3 events, 23 links), added 14 Dec to try the linked records. Remove them with the
      Directory's Delete before the real load; their history (decisions, change log) stays, as the safety rules
      want. Until then they show in the Directory for anyone signed in, and in Ask if its index is rebuilt. N
- [x] **14 Dec 2026** - Paid Explore and Map test (test database, 3 maps, $1.82): on the first message of a new
      map the planner showed its plan as raw text (`="submit_plan" .submit_plan({...})`) instead of asking or
      planning. The first turn is given no plan tool (questions first, 29 Oct), but the instructions still say
      "Call submit_plan exactly once", so the model wrote the call as text (`src/map_agent/planner.py`). A
      reply got it going; the events and people maps asked their questions properly. Fixed 14 Dec: the first
      turn is told it has no tools and to write plain sentences; a reply that looks like a written-out call is
      asked again once, and is never shown (a plain question about area and sub-topics stands in). N
- [x] **14 Dec 2026** - Same test: people get no sector suggestion; the research is given the sector list for
      organizations and events only (`research.py`, `not people_map`), so every person card opens on
      "No sector for now". N *Fixed 14 Dec: a people map's research names one listed sector (or Not
      found), and the card suggests it. "Find relevant people" on an organization card is unchanged.*
- [ ] **14 Dec 2026** - Same test: an organization's second sector from the research ("Agriculture; Water") is
      not saved; only the confirmed sector is (Other Sectors on the card, not built). N
- [x] **14 Dec 2026** - Same test: a saved person is linked to their organization only on an exact name match;
      "University of Arizona Cooperative Extension, Maricopa Agricultural Center" did not link to the saved
      "University of Arizona Maricopa Agricultural Center". People also came without state or bio. N
      *Fixed 14 Dec (the link): when no name matches exactly, a record counts if every word of one name is
      in the other (two words at least for the record, three for the person's); the one sharing the most
      words is linked, and a tie leaves the name as text. State and bio: fixed 14 Dec too (city, state, country, bio, relevant work and the year last seen there are now saved).*
- [x] **14 Dec 2026** - Same test: a parent that is not in the Directory ("University of Arizona") is kept only as
      text in `parent_organization` and shown nowhere on the Directory page (Connections lists linked records
      only). Show it as text under Connections, or in the record's details. N *Fixed 14 Dec: Connections shows it under
      Organizations as "Unit of University of Arizona · not in the Directory yet" (or "Operated by"), as text that
      opens nothing and is not counted; once a parent of that kind is linked, only the link shows.*
- [ ] **14 Dec 2026** - Same test: some person profile links are third-party pages (a contractor listing site,
      another university's expert page, Wikipedia); "San Luis Valley" (a region) saved as a city; two water
      districts excluded as "no agricultural efficiency work shown" although the request named water districts. N
      *Fixed 14 Dec: a profile link must be on the person's organization's own site (a distinctive word of its
      name, or its initials, in the address; LinkedIn kept apart), and the research is told a city is never a
      region, valley, county or metro area. Still open: the water districts (the selection's judgment of the
      request; needs a look at how requirements are enforced).*
- [x] **15 Dec 2026** - Directory eval (`docs/evals/runs/2026-12-15-directory.md`, O1/O4): an organization in a
      country outside the page's list of 11 (Morocco) reads as "no country", so it is listed under Country = USA
      and cannot be chosen in the Country filter (`normalize_country`, `_CLEAN_COUNTRIES` in `src/browse.py`). The
      14 Dec rule (no country stays in the USA list) made it visible. N
      *Fixed 15 Dec: a plain country name is kept as written (accents allowed; notes, numbers and words like Unknown or Global still unknown); re-run passes.*
- [x] **15 Dec 2026** - Directory eval (R11): "Where This Record Comes From" says "Imported from the Phase 1 map"
      for any record whose origin is Manual, Data Feed or Imported (all labelled Imported), so a record saved by
      hand today claims to be from the Phase 1 map (quality rule Q4). N
      *Fixed 15 Dec: the page gets the record's own origin word (`origin_raw`) and says Added by hand in Compass, Added through Data Feed, Found by Explore and Map...; re-run passes.*
- [x] **15 Dec 2026** - Directory eval (P2/P4): people's sectors and topics are swapped on the page
      (`load_people` in `src/browse.py`: `topics` -> the page's sectors, `sectors` -> Expertise). The Sector filter
      lists topics; a person's tags show topics and Expertise shows the sector. Location shows the state, not the
      city. N
      *Fixed 15 Dec: unswapped in `load_people`; Location shows city and state; re-run passes.*
- [x] **15 Dec 2026** - Directory eval (L8): "Back to results" clears the search and the filters. N
      *Fixed 15 Dec: each Directory list keeps its search and filters while the page is open; re-run passes.*
- [x] **15 Dec 2026** - Directory eval, quality: the Edit form's Status hint ("changed in Review Results, or with
      Delete") is out of date now that Verify and Park are on the page; an event's page shows neither its sector
      nor its type; "USA" in lists but "United States" in an event's Location. N
      *Fixed 15 Dec: Status hint names Verify, Park and Delete; an event's page shows its type and sectors as tags; event places write USA; Connections shows no 0.*
- [x] **15 Dec 2026** - Explore and Map eval (`docs/evals/runs/2026-12-15-explore_map.md`, M7): a map saved before
      the 14 Dec planner fix still shows the plan as code in its conversation (`="submit_plan" .submit_plan(...)`).
      The fix stops new ones; the page should not show a stored message that looks like a call. N
      *Fixed 15 Dec: such a message is shown as the plan's own summary in words (or a plain line when it has none); the stored conversation is unchanged.*
- [x] **15 Dec 2026** - Explore and Map eval (C6, V4): a new record's save note is stored on its card
      (`run_item.outcome_note`) but not shown: "Not in the Directory yet, kept as text: …" and 'Event type "…" is not
      on the list…' never reach the person. The card shows only sector notes for a record the map added. N
      *Fixed 15 Dec: a new record's card shows its whole save note (less the new-sector sentence, which has its own line), also after a reload.*
- [x] **15 Dec 2026** - Explore and Map eval (W2): at 375 px the page scrolls sideways by 3 px (the saved maps
      dropdown in a map's header). N
      *Fixed 15 Dec: the map header's tools stay within the screen.*
- [ ] **15 Dec 2026** - Explore and Map eval, quality: "Already in the Directory" lists column names ("filled:
      category_type, match_reason, …") and has a space before its semicolon; a saved record's decision note is the
      map's whole conversation start, not its title; a region can still be saved as a city (the save does not
      check the city list); `/api/maps` is requested about 60 times in one session. N
      *Partly fixed 15 Dec: the filled fields are named in words and the stray space is gone. Still open: the decision note, the city check, the /api/maps requests.*
- [x] **15 Dec 2026** - Directory eval, second run (`docs/evals/runs/2026-12-15-directory-rerun.md`, R13): after
      following a Connections link, every later Verify, Park, Edit or Delete in that tab re-opens the linked record
      and its success message is never seen. The link sets the tab's focus record and `useFocus`
      (`frontend/index.html`) applies it again each time the list reloads. The change itself is saved. N
      *Fixed 15 Dec: each request to open a record is applied once; re-run passes.*
- [ ] **15 Dec 2026** - Explore and Map never asks the research for an organization's UM6P/OCP connection: the
      organization schema (`src/map_agent/entity_schemas.py`, `_ACTOR_ITEM`) has no `um6p_ocp_status` /
      `um6p_ocp_detail`, though events and people have them and the save reads them (`src/map_writes.py`). Every
      organization a map saves has the check empty. N
- [ ] **15 Dec 2026** - Explore and Map's organization research does not follow the agreed data fields ("Field
      definitions.docx", 3 Dec = the `directory.organization` column comments). (1) The category facts it collects
      (`category_details`: relevant centers, main funders, development stage...) are shown on the card but **never
      saved**: `src/map_writes.py` reads `institution_control`, `main_funders`, `development_stage` from keys the
      research never fills, and no other category column at all (checked: the Maricopa center's "Main Relevant
      Centers and Programs" is on its card, `academic_units_programs` is empty). (2) Not asked for: Topic, Recent
      Activity, Other Locations, Funding Signal (the summary is researched directly, and past awards are left out
      though the definition keeps them), UM6P/OCP Connection. (3) Asked differently: Rankings (QS and THE only; the
      definition has four), International Connections (Africa/Morocco only; the definition is everything outside
      the US), Description (a paragraph; the definition is 2-3 sentences), Current Activities (free text; the
      definition is structured entries); the category facts use their own keys, not the agreed columns. N
- [ ] **15 Dec 2026** - Field definitions-2.docx (Downloads) rewrites 17 organization definitions (Other Locations,
      Current Activities, Funding Signal, Technical Focus and Approach, International Connections, and 11 category
      fields): the new database's column comments still hold the 3 Dec wording. Events (27) and people (18) match
      the columns word for word. The document's "Organizations - Deep pull" section (about 35 fields) has no columns
      in the new database. N
- [ ] **15 Dec 2026** - Explore and Map's event research vs the agreed fields: not asked for Registration link,
      Registration deadline, Access, Other editions, Sponsors, Participating organizations, Speakers, Agenda (the
      research is told "Do not collect lists of speakers, sponsors, agendas or participants", `research.py`
      EVENT_GUIDANCE); Description asked in 2-4 sentences (agreed 4-6); one sector only (agreed: up to two); a
      one-day event's end date left empty (agreed: the start date again); status only Scheduled / Completed /
      Unannounced; a start date with only a month or year is dropped at save (`_day`) and `start_date_precision` is
      never set; a foreign event's country is lost (only US places are read); Attendance not marked Expected or
      Actual. **My 14 Dec instruction "a field day or field workshop is a Workshop" contradicts the agreed rule
      ("a field day or course is Training").** N
- [ ] **15 Dec 2026** - Explore and Map's people research vs the agreed fields: not asked for Teaching or applied
      experience, International / Africa activity, Phone; Email asked (when the request wants contacts) but never
      saved; Organization asked "at the most specific level (the department rather than the university)" though
      the agreed field says "the organization itself, not a team, department or role"; one sector only (agreed: up
      to two); Relevant work as one short text (agreed: up to five titled entries with years). The "Why it matched"
      of events and people (agent list, 2 Dec) has no column in the new database, so it is not saved. N

- [ ] **15 Dec 2026** - Explore and Map researches a university's Rankings (QS and THE) and shows them on the card,
      but `src/map_writes.py` never saves them: `directory.organization.rankings` stays empty. Same for the
      organization's Topic (`topics`): not asked and not saved. Found while listing the light pull. N
- [ ] **15 Dec 2026** - Monitor's Light Pull on the new database (`directory_found.light_pull`, Ismail) reads the
      old boxes, and a box that holds two agreed fields is saved to one column only (`writer/boxes.py`
      BOX_COLUMNS): `ownership_and_size` -> company_size (Public or Private lost), `founding_year_location` ->
      founding_location (Founding Year lost), `hospital_type_scale` -> hospital_scale, `sector_stage_focus` ->
      investment_sector_focus, `published_fund_size` -> fund_size, `parent_and_center_type` -> center_type,
      `facility_type_operator` -> facility_type, `jurisdiction_parent_agency` -> jurisdiction,
      `mission_sector_focus` -> foundation_mission; `published_stage_or_trl` has no column at all (TRL and
      Development Stage never filled). It never reads Current Activities, Technical Focus, Technical Approach,
      Other Locations or Topic (not in COMMON_READ_FIELDS). N
- [ ] **15 Dec 2026** - Ismail's light pull reader (`DefinitionsUpdateReader`, used by Monitor) stops before its
      follow-ups, registers and searches when "the quote given for its identity does not name the organisation",
      though the pages name it by short name or abbreviation: 3 of 7 in the comparison (Maricopa Agricultural
      Center, ABWC, CAP). It also missed MyLand's $23M round on a page it read. See
      docs/evals/runs/2026-12-15-light-pull-comparison.md. For Ismail. N
- [ ] **15 Dec 2026** - Explore and Map's card for "University of Arizona Cooperative Extension Water Irrigation
      Efficiency Program" and "Water Conservation Management Program" are programmes, not organizations; the map
      keeps them as organizations (Ismail's reader flags both). Also the map's category types contradict their
      categories (e.g. University + "Applied Facility / Testbed / Field Site"). N
- [x] **15 Dec 2026** - Monitor and Update does not work on the local new-database server
      (`scripts/run_new_database_local.py`): it clears DISCOVERY_REQUESTS_DATABASE_URL and the backend settings
      (from before Monitor moved to the new database on 9-11 Dec), so every request answers "Requests are not
      configured on this instance". Also no local Python has what the backend command needs on the new
      database: the platform's .venv lacks SQLAlchemy, ghus-backend/.venv lacks psycopg 3
      (ghus-backend/requirements.txt lists only psycopg2; the hosted server uses requirements-deploy.txt, which
      has both). N
      Fixed 15 Dec: psycopg 3.3.5 installed into ghus-backend/.venv (local only); the launcher now points
      Monitor at the new database through ghus-backend's Python. Still open: ghus-backend/requirements.txt
      does not list psycopg 3, so a fresh ghus-backend venv has the same gap (Ismail's file).
- [x] **16 Dec 2026** - Explore and Map never reads a PDF: `search_backend.fetch_page` accepts only HTML and plain
      text, so a PDF in the top 3 results falls back to its search snippet and takes one of the 3 full-page
      slots. In the 14 Dec paid maps, ADWR's 2022 Conservation Report and irrigation-districts list, and two
      University of Arizona crop-water PDFs, were read as snippets only. N
      Fixed 16 Dec: the page reader reads a PDF's text layer (pypdf; at most 8 MB, 40 pages, 60,000
      characters); a scanned, protected or broken PDF still falls back to its snippet. Checked on the
      three PDFs above.
- [x] **16 Dec 2026** - Monitor passed a PDF to its page scorer and the Light Pull as raw bytes decoded as text
      (`OpenWebEventSource.fetch` used `response.text` whatever the type). Fixed 16 Dec through the shared
      `page_reader/` (docs/SHARED_SEARCH_PLAN_2026-12-16.md); Ismail to check nothing relied on the PDF type. N
- [x] **16 Dec 2026** - Explore and Map lost every redirected page ("Page returned HTTP 301; not followed"),
      e.g. the CAP homepage's http to https. Fixed 16 Dec: same-site redirects followed, at most 3, each
      re-checked (public address, robots.txt); other sites still refused. N
- [ ] **16 Dec 2026** - Tests failing before the shared page reader, not caused by it:
      ghus-backend `tests/db/test_phase12_legacy_preservation.py::test_484_is_generated_from_the_reviewed_csv`
      (migration 484 no longer matches its CSV render on this Mac, probably line endings);
      `tests/test_discovery_bridge.py::test_plan_and_check_never_set_the_write_switch_and_only_apply_does`
      (reads GHUS_DISCOVERY_PYTHON from the local .env); `tests/test_review_runs.py::...reaches_the_screen`
      (needs Node, not installed here). N
- [ ] **16 Dec 2026** - Search review (both pages), confirmed in code:
      1. **Duplicate between Review and the map:** a Monitor "New record" card waits in Review (not in the
         Directory); the map's match (`src/datafeed/matching.Matcher`) sees only Directory records, so Verify on
         the same organization in a map adds it; then "Add as new" on the Review card (`writer/review.add_new`)
         inserts a second one without matching again. No unique rule on organization names in the new database.
      2. **Monitor downloads whole pages with no size limit** (`http_utils.RobotsAwareHttp`, httpx): a very large
         file is held in memory on a 2 GB server before anything refuses it (the map stops at 1 MB / 8 MB PDF).
      3. **Monitor presents itself as a Chrome browser** (user agent "Mozilla/5.0 … Chrome/126.0 …" plus the
         product and contact); the map says only its product and contact. One identity policy for both.
      4. **Three field lists:** the map's prompt (`actor_profile.LIGHT_GUIDANCE`, old category facts such as
         "TRL", "relevant centers"), Monitor's code list (`directory_updates.read_fields`), and the agreed file.
         See docs/SHARED_SEARCH_PLAN_2026-12-16.md step 2(a).
      5. **Two identity checks:** map `research.names_the_organization` accepts other names, acronyms or most
         words; Monitor `site_access.names_this_organisation` needs every distinct word. The same page can pass
         one and fail the other.
      6. **Two HTML readers:** map `plain_text` (24,000 characters, then a 3,500 excerpt by the query's words) vs
         Monitor `page_facts.page_text` (16,000, with structured data, footer and key links). Step 1 shared PDFs only.
      N
      16 Dec (afternoon): 4, 5 and 6 fixed (field list from the file, page_reader/naming.py, page_reader/html.py);
      see docs/SHARED_SEARCH_PLAN_2026-12-16.md "Built on 16 Dec". 1, 2 and 3 still open.
- [ ] **16 Dec 2026** - Found while building the shared field list: a map card's category facts (rankings,
      funding stage, members...) and its rankings were never saved on the new database (`src/map_writes.columns`
      had no line for them), and Monitor read five old boxes with no column (association type, investor type and
      headquarters...) and dropped what it found. Both fixed 16 Dec; still open: boxes holding two agreed fields
      in one column (hospital type/scale, company public-private/size, founding year/location, fund size/assets,
      investment sector/stage), Other Locations not read, and the map asking Funding Summary directly. N
- [x] **16 Dec 2026** - Eval of the shared search changes (docs/evals/runs/2026-12-16-shared-search.md), A2:
      a map card's old project detail (`relevant_centers_programs`, `relevant_program`, maps made before 16 Dec)
      is not saved: `src/map_writes._agreed_details` looks up `column_of(key)` without `writer.boxes.READ_AS`, so
      it finds no column. Same cause: those details now show as "beyond the facts collected for its category" on
      old cards. N
      Fixed 16 Dec: READ_AS applied before column_of; cards list any agreed-key detail as the category's own
      (new maps' agreed names would also have shown as "beyond the facts collected"). A2 re-run: pass.
- [x] **16 Dec 2026** - `34ec02a` broke every Update run: in `directory_updates.check_update` the new
      `reader.other_names = ... org.get(...)` line came before `org = load_organization(...)`, so each check
      stopped with `UnboundLocalError` (Update Existing Records and Complete and Update could not run). Missed
      because the 11 backend tests that run the check need the local test database on 55432, which was not
      running: they were skipped, not failed. N
      Fixed by Ismail in `78f2d2c` (line moved after the load). Lesson: before reporting backend tests as
      passing, count the skips and start the 55432 test database when update code changes.
- [x] **16 Dec 2026** - Explore and Map typed startups with another category's type: in the Massachusetts
      biotech map (`34432109…`), 4 of 9 organizations were Startups given "Private Company" (a Company type),
      which `_check_category_type` turned into Not Applicable. The schema offered the types as one flat list,
      not tied to the chosen category; the longer prompt of 16 Dec (agreed fields guidance) may have made it
      more likely. N
      Fixed 16 Dec: the map chooses `category_and_type` as one pair ("Startup / Emerging Technology Company —
      Independent"), split into actor_type and category_type when read; the check stays for old cards. The 4
      records already on that map keep Not Applicable: correct them on the card. Test
      `tests/test_actor_profile.py::test_category_and_type_are_one_pair`. Not yet checked on a paid map.
- [x] **16 Dec 2026** - Explore and Map: Technical Approach was collected but never shown on the card, and the
      maps of 15 and 16 Dec left it empty on all 17 organizations (the 8 Dec map had it on all 10); its
      instruction was one line, "How they approach the problem.". The UM6P/OCP Connection, an agreed field,
      was never asked of an organization (only of events and people), so it was always empty when saved. N
      Fixed 16 Dec: the card shows Technical Approach under Technical Focus and UM6P/OCP Connection after
      the international connection; Technical Approach is asked in the agreed fields file's words; the
      organization schema has the UM6P/OCP fields, checked against the supplied sources as for events; the
      export has both. Test `tests/test_actor_profile.py::test_organizations_are_asked_the_um6p_ocp_question`.
      Not yet checked on a paid map.
- [x] **16 Dec 2026** - Explore and Map returned few organizations: on the Massachusetts AI-biotech map the
      read pages named about 90 Massachusetts companies (two employer tables), the AI was given 32 (each page
      cut to 3,500 characters) and returned 9; an outside search found at least 11 more, 7 of them on pages
      the map had read (MIT Jameel Clinic, Relay Therapeutics, 1910 Genetics seen and dropped; Lila Sciences,
      Cellarity, Dyno cut off). N
      Fixed 16 Dec (parts 1 and 2 of 3): the extraction returns every organization that fits, up to 10,
      instead of "the best"; list pages (title or address: top N, directory, employers, cohort...) are read
      for their names (one small call each, up to 6 pages a map), and each new name, up to 15 a map, is
      looked up on its own website (the list's link, else one search; the page must name it) and its card
      built from that site (`src/map_agent/leads.py`). Tests `tests/test_map_list_pages.py`. Not yet run on
      a paid map. Part 3 (one search per kind of organization) not built, by decision.
- [ ] **16 Dec 2026** - Paid test of parts 1 and 2 (map `2320067b…`, same Massachusetts AI-biotech request, $0.86):
      19 candidates and 11 kept (was 9 and 9). Three problems seen. N
      1. The list-page names step took general biotech names (Vertex, Moderna, Biogen, Takeda, Sarepta, Beam...)
         from a general "Boston biotech ecosystem" guide: 15 own-site lookups, about half on companies the
         selection then dropped for "no AI focus". The names call should keep only names the page ties to the
         request's subject.
      2. Five well-known companies got "no own website found" (Vertex, Moderna, Alnylam, Bluebird Bio, Editas):
         the address check (vrtx.com) or a homepage with little readable text; not looked into yet.
      3. MIT units got a wrong website: Jameel Clinic `catalog.mit.edu`, CSAIL `officesdirectory.mit.edu`
         (the homepage of the page cited, a university-wide site). Older than these changes.
      Also: Technical Approach still filled on only 5 of 19 despite the agreed definition.
