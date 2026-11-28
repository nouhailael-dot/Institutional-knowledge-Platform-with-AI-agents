# Migration 830: remove the three strategic tables

Platform owner's decision of 27 Nov 2026. Written for the database after 820.

Status: **ready, not applied.**

| Removed | Rows (27 Nov) | What it was planned for |
|---|---|---|
| `strategic_document` | 0 | Uploaded OCP / UM6P / GHUS strategy documents. Ask Compass keeps the documents a person uploads in memory, for that conversation, and never stores them. |
| `strategic_entity` | 0 | The UM6P/OCP master list (OCP Group, UM6P units, INNOVX) for the connection check. |
| `actor_strategic_connection_check` | 0 | The results of that check (Found / Not found / Not yet checked). |

With `strategic_entity` go:

- the link type **"Connected to UM6P/OCP Entity"** (`connected_to_um6p_ocp`); no link of that
  type exists (all 75 links are organization → event);
- `strategic_entity` as a link endpoint in `entity_edge`'s two checks (organization, person
  and event remain);
- the branch of the link validator `ghus_validate_entity_edge` that looked it up: any other
  endpoint type is now refused.

An organization's own **UM6P/OCP connection** box (`actor.um6p_ocp_connection`) and the
UM6P/OCP check on Explore and Map cards are not touched.

## Code changed in the same commit

- `agents/common/relationships.py`: the UM6P/OCP link type is no longer a relationship the
  agents can write.
- The Taxonomy page (`frontend/taxonomy.js`, `src/review/taxonomy.py`): 10 link types.
- The old data models (`src/db/models.py`, `src/db/models_v2.py`): the three classes are gone.
- The deletion clean-up's `PURGE_POLICY` skips tables that do not exist; unchanged.

The code works before and after 830 (it no longer reads or writes these tables at all).

## Rehearsal (27 Nov 2026)

On `ghus_820_rehearsal_test` (today's backup with 820 applied, as on Supabase): preflight
5 of 5; apply; ledger; verify 6 of 6; a second apply refuses; a valid organization → event
link still saves through the validator and a UM6P/OCP link is refused; rollback gives a
schema identical to before (0 lines differ, the 11 link types back); 830 applies again
afterwards.

## Apply sequence (Supabase SQL editor; one script per run)

0. Deploy the commit that carries 830 (the Taxonomy page then lists 10 link types).
1. Tell Nouhaila. Fresh backup with `pg_dump` to `C:\Users\Ismail\GHUS-data\backups`.
2. `preflight.sql`: every row `ok = true`.
3. `../deferred/830_remove_strategic_tables.sql`
4. `ledger.sql`
5. `verify.sql`: every row `ok = true`.

## Rollback

1. `../deferred/rollback/830_remove_strategic_tables.sql` (the three tables, the validator as
   it was, both checks and the link type).
2. `DELETE FROM architecture_v2_migration_ledger WHERE migration_id = '830';`
3. Deploy the code from before 830.
