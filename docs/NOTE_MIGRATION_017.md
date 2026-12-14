# Migration 017 - Washington DC (note for Nouhaila, 14 Dec 2026)

**Status:** written and pushed to `new-database`, **not applied** to the new project.
Nothing happens to the new project until we agree who applies it. It needs a fresh backup
first, and gets a row in `directory.migration_ledger` like 000-016.

Files:
- `ghus-backend/migrations/proposed/new_database/017_washington_dc_city.sql`
- `ghus-backend/migrations/proposed/new_database/rollback/017_washington_dc_city.sql`

## The decision

Washington DC belongs to no state. It is the federal district. A DC record keeps a state
value so it is never blank:

- state = `DC` (the district, its `is_district` row in `directory.state`)
- city = `Washington, DC`
- region = Mid-Atlantic (organizations)

Every state picker and state filter on the pages shows only the 50 states. DC is filled
in automatically from the city.

(The first version, commit `5c63272`, made DC a city with no state. Commit `6aad8d8`
replaced it with this one. Only this version exists in the file.)

## What 017 does to the database

1. **Checks before changing anything.** It stops with an error, changing nothing, if
   017 has already run (`directory.washington_dc()` exists), if there is no district
   `DC`, or if DC does not have exactly one city.
2. **Renames DC's city** in `directory.us_city` from `Washington` to `Washington, DC`
   (its state stays `DC`).
3. **Adds the function `directory.washington_dc()`** and a `BEFORE INSERT OR UPDATE OF
   state, city` trigger on `organization`, `event`, `person` and `hub`. On every save:
   - If the state is `DC`, or the city is written as "Washington DC", "Washington, D.C."
     or "District of Columbia" (with no state, or on a new record, or when the city
     changes), the record gets state `DC`, city `Washington, DC` and DC's city link.
     Organizations also get region Mid-Atlantic.
   - If a record leaves DC, its DC city link is cleared.
   - A record that changes only its state (e.g. to `TX`) keeps that state. To move a
     record properly, change both city and state.

   Because this is in the database, it works the same for every path that saves a
   record: Review, the Directory, Data Feed, maps and the agents.
4. **Tidies existing records.** It updates only rows that would change: records with
   state `DC` whose city, city link or region does not match, and records with no state
   whose city names DC. On today's data this is one record, **BARDA**: city `Washington`
   becomes `Washington, DC`, and it keeps state DC and region Mid-Atlantic. Each change
   is written to `change_log` (agent label set by the migration).
5. **Final checks.** It confirms 50 non-district states and that DC is the only district.

Not changed: Seattle, a city called "Washington" in Washington State, and every other
record. Puerto Rico and other non-states are still refused.

## Rollback

`rollback/017_washington_dc_city.sql` drops the triggers and the function, renames the
city back to `Washington`, and sets records with state `DC` and city `Washington, DC`
back to city `Washington`.

## How it was tested (14 Dec 2026, all local, nothing on the new project)

- A throwaway database built from 000-016: the tidy-up, new saves in every spelling,
  Seattle/Virginia untouched, moving a record out of DC, Puerto Rico refused, a second
  run refused, rollback, then re-apply.
- A local copy of all the new project's rows: 017 applied with
  `scripts/new_database/apply_migrations.py` (backup step included). BARDA changed as
  above, one `change_log` row, ledger row 017.
- On that copy, every agent (recorded answers, nothing paid) and every page feature.
- Suites: backend 1,345 passed; platform 1,011 passed; page tests 245 passed. The same
  2 fail as before 017 (Dashboard spending, map page).

## Code that goes with it (already pushed)

These work whether or not 017 is applied:
- `writer/save.py`: a state written in full ("California", "az", "Washington, D.C.") is
  saved as its code; one that is not a US state is refused with a clear message.
- `agents/collection/directory_request_runner.py`: found organizations carry the state
  code. Before, approving a card with "California" in Review failed with a 500.
- `src/review/taxonomy.py`: the Data Feed takes "District of Columbia" and the other DC
  spellings.
