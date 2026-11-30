# Migration 860: actor's box columns - six duplicates out, the startup's Stage or TRL back

Platform owner's decisions of 30 Nov 2026. Written for the database after 840.

## 1. Six duplicate box columns go

Migration 790 put one column per information box on `actor`, an automatic copy of the
current facts. Six of those boxes repeat what already has its own home:

| Removed column | Repeats | Values (30 Nov) |
|---|---|---|
| `official_identity` | `actor.name`, `website`, `description` | 17 |
| `location` | `actor.country`, `state_code`, `city`, `region_code`, `latitude`, `longitude` | 35 |
| `actor_category_type` | `actor.actor_category`, `category_type`, `category_note` | 17 |
| `sector_topic` | `actor_sector` (and the hub's sector) | 17 |
| `hub_assignment` | `hub_actor` | 17 |
| `parent_connection` | `entity_edge` (the parent link) | 17 |

Nothing is lost: every value is also a fact in `actor_fact` with its source, date and
confidence (136 values, 136 current facts on Supabase), and the migration refuses if any value
has no fact behind it. Review's boxes read the facts, so they still show them. No view, index
or constraint depends on the columns, and no code reads them.

## 2. The startup's Stage or TRL comes back

Architecture V2 section 5.2 (Startup, light pull): "stage or TRL, only if published"; and "a
startup never gets an assumed TRL - if there isn't enough technical evidence, the field says
not found, not an estimate". It was taken out on 24 Nov 2026 (750/770). 860 adds
`actor.published_stage_or_trl` (jsonb), the automatic copy writes it again, it is filled from
the facts already read (2 on Supabase, both not found), and `actor_template` shows it after the
founding year (rebuilt from its own live definition; nothing depends on it).

Code in the same commit: the update agent looks for it again (published values only, never an
estimate: `field_specs.py`); Review and the Directory show the Stage or TRL row for startups
only (`taxonomy.js`, `labels.js`); Ask and the map export name TRL again. The Data Feed
template still leaves it out (it needs a page that publishes it). The old Phase 1
`estimated_trl` estimate stays gone: V2 does not allow an assumed TRL.

`actor` goes from 88 columns to 83.

## Rehearsal (30 Nov 2026)

On `ghus_860_rehearsal_test` (a copy of `ghus_840_rehearsal_test`, 840 recorded): with a value
that has no fact, 860 refuses and changes nothing; preflight 7 of 7; apply; ledger; verify 7 of
7 (744 organizations still read, the 2 TRL facts copied); a second apply refuses; rollback gives
back the six columns with exactly the same values and the template exactly as it was; 860
applies again (verify 7 of 7).

## Apply sequence (one script per run)

1. Tell Nouhaila. Fresh backup with `pg_dump` to `C:\Users\Ismail\GHUS-data\backups`.
2. `preflight.sql`: every row `ok = true`.
3. `../deferred/860_actor_columns_duplicates_out_trl_back.sql`
4. `ledger.sql`
5. `verify.sql`: every row `ok = true`.

## Rollback

`../deferred/rollback/860_actor_columns_duplicates_out_trl_back.sql`: the six columns back,
refilled from the facts; the TRL column and its template column out (its facts stay); the
automatic copy as 790 left it; the 860 ledger row removed.
