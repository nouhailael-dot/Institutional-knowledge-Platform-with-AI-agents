# Migration 860: remove six duplicate box columns from actor

Platform owner's decision of 30 Nov 2026. Written for the database after 840.

Migration 790 put one column per information box on `actor`, an automatic copy of the
current facts. Six of those boxes repeat what already has its own home; their columns go.

| Removed column | Repeats | Values (30 Nov) |
|---|---|---|
| `official_identity` | `actor.name`, `website`, `description` | 17 |
| `location` | `actor.country`, `state_code`, `city`, `region_code`, `latitude`, `longitude` | 35 |
| `actor_category_type` | `actor.actor_category`, `category_type`, `category_note` | 17 |
| `sector_topic` | `actor_sector` (and the hub's sector) | 17 |
| `hub_assignment` | `hub_actor` | 17 |
| `parent_connection` | `entity_edge` (the parent link) | 17 |

Nothing is lost: every value is also a fact in `actor_fact` with its source, date and
confidence (checked on Supabase: 136 values, 136 current facts), and the migration refuses
if any value has no fact behind it. The facts stay, so Review's boxes ("Location read from its
pages", ...) still show them. The automatic copy (`ghus_actor_details_refresh`) stops writing
these six keys; the other 56 box columns are unchanged. Nothing depends on the columns (no
view, index or constraint), and no code reads them: the code reads the facts, under the same
names. `actor` goes from 88 columns to 82.

## Rehearsal (30 Nov 2026)

On `ghus_860_rehearsal_test` (a copy of `ghus_840_rehearsal_test`, 840 recorded): with a value
that has no fact, 860 refuses and changes nothing; preflight 5 of 5; apply; ledger; verify 5
of 5 (744 organizations still read); a second apply refuses; the automatic copy runs for the
six keys without error and still writes the others; rollback gives the six columns back with
exactly the same values (checksum of every value before and after); 860 applies again.

## Apply sequence (one script per run)

1. Tell Nouhaila. Fresh backup with `pg_dump` to `C:\Users\Ismail\GHUS-data\backups`.
2. `preflight.sql`: every row `ok = true`.
3. `../deferred/860_drop_duplicate_box_columns.sql`
4. `ledger.sql`
5. `verify.sql`: every row `ok = true`.

## Rollback

`../deferred/rollback/860_drop_duplicate_box_columns.sql`: the six columns back, the automatic
copy writing them again, their values refilled from the facts, and the 860 ledger row removed.
