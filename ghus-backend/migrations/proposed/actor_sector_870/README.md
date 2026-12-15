# Migration 870: an organization merged from duplicates keeps every primary sector

Platform owner's decision of 8 Dec 2026. Written for the database after 860.

> "I want the sector of the same one to be added to primary sector, not to other sectors ...
> it will have both become primary, but this rule applies right now only for the duplicates
> case."

## What changes

Until now `actor_sector` allowed one primary sector per organization (the unique partial index
`ux_actor_sector_primary`, migration 520). When two records of one organization were merged,
the duplicate's sector was added as an **other** sector. From 870, the duplicate's primary
sector stays **primary**: the organization then has both.

1. `ux_actor_sector_primary` goes. A plain partial index, `ix_actor_sector_primary`, keeps
   primary-sector lookups fast.
2. `actor_sector` stays append-only (`ghus_guard_sector_link_append_only`, 520/710) with one
   exception: an organization's existing other sector may become primary, and only that
   column may change. A primary never goes back to other; nothing is deleted; `hub_sector` is
   unchanged. The guard is edited in its live text (one block inserted before its `RAISE`),
   so the rollback takes exactly that block out again.
3. `actor_template.primary_sector` lists every primary sector, the first one recorded first
   (`Artificial Intelligence; Energy Transition`). Before, it showed one of them (`max`).
   Rebuilt from its own live definition with `CREATE OR REPLACE`, so grants and options stay.

## Only a merge adds a second primary

The code (same commit) keeps one primary for every other record. A second primary is written
only when duplicates are merged:

| Where duplicates merge | What happens to sectors |
|---|---|
| A record found again for an organization already in the Directory (Review "same as existing", a Data Feed import matching a Directory record, discovery, the final check) - `promote._merge_actor_sectors` | the same sector merges; a sector it lacks is added; the duplicate's primary becomes primary too (a new link, or its existing other link made primary) |
| Two rows of one Data Feed file - `validate.merge_payload` | both rows' primaries travel as `primary_sector_codes`; a new organization is created with both as primary |
| Two cards of one map - `map_agent.dedup` | each card's first sector is kept in `_primary_sectors`; the save sends them (`map_primary_sectors`, Explore and Map only) |

The code checks for 870 itself (`promote.several_primary_sectors`: the one-primary index is
gone and no guard without 870's exception is left). **Until 870 is applied, a merge keeps
today's behaviour: the duplicate's sector is added as an other sector.** Nothing breaks
either way.

The Directory and the Ask index read `actor_template`; Review shows a record's sectors from
`actor_sector` as before.

## Rehearsal (8 Dec 2026)

On `ghus_870_rehearsal_test`, a fresh copy of `ghus_860_rehearsal_test` (860 recorded, 900
organizations, 694 primary sector links):

- preflight 5 of 5; apply; ledger; verify 6 of 6; a second apply refuses ("already applied").
- An other sector made primary: allowed. A primary made other, any other column changed, or a
  link deleted: refused ("actor_sector is append-only").
- Organization A (Artificial Intelligence primary): its other sector Energy Transition made
  primary; the template showed `Artificial Intelligence; Energy Transition`. Organization B
  (Energy Transition): a new sector added as a second primary.
- Rollback: A keeps Artificial Intelligence and B keeps Energy Transition (their primaries
  before the merge); the other ones become other sectors, no link removed. The guard, the
  template and the indexes are byte-for-byte as in 860; the column comment and the 870 ledger
  row are gone; 694 primary links.
- 870 applies again (verify 6 of 6).

The code's tests (`tests/agent/test_merge_primary_sectors.py`) apply 870's index and guard
change inside a rolled-back transaction on the Data Feed test database and check the merge
before and after it.

## Apply sequence (one script per run)

1. Tell Nouhaila (she restructures Supabase too) and confirm 870 is the next free number.
   Fresh backup with `pg_dump` to `C:\Users\Ismail\GHUS-data\backups`.
2. `preflight.sql`: every row `ok = true`.
3. `../deferred/870_actor_several_primary_sectors.sql`
4. `ledger.sql`
5. `verify.sql`: every row `ok = true`.

The migration refuses and changes nothing unless 860 is applied and 870 is not, the one-primary
index exists, the guard is the one 520/710 wrote, nothing else depends on `actor_template`,
and its `primary_sector` column is the one 790/860 wrote.

## Rollback

`../deferred/rollback/870_actor_several_primary_sectors.sql`: one primary per organization
again. An organization with several keeps the one it had before any duplicate was merged into
it (the primary row written longest ago, `age(xmin)`, then the oldest `created_at`); the others
become other sectors - no link is removed. The guard is paused for that one update inside the
rollback's transaction, then given back exactly as it was before 870; the unique index, the
template's column and the comment come back; the 870 ledger row is removed.
