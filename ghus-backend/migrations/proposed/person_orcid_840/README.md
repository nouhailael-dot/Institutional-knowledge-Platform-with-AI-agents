# Migration 840: remove person.orcid

Platform owner's decision of 29 Nov 2026. Written for the database after 820 (830 is applied
on Supabase too; 840 does not depend on it).

Status: **ready, not applied.**

| Removed | Values (29 Nov) | Why |
|---|---|---|
| `person.orcid` (varchar(30)) | 0 of 7 people | Not shown on the platform any more, not in the Data Feed's People template, and no agent writes it. |

Nothing depends on the column (no view, index, constraint or trigger; checked on Supabase).

## Code changed in the same commit

- The Directory's People tab (`src/browse.py`) no longer reads it; the person page and Edit no
  longer show it.
- The approved writers: `agents/discovery/promote.py` no longer writes it,
  `agents/enrichment/decisions.py` no longer accepts it as a Directory edit.
- Enrichment (`agents/enrichment/specs.py`) and the old data models (`src/db/models.py`,
  `src/db/models_v2.py`) no longer name it.
- The Data Feed template ignores an ORCID column in a file made from an older template.

The code works before and after 840 (it no longer reads or writes the column at all).

## Rehearsal (29 Nov 2026)

On `ghus_840_rehearsal_test` (a copy of `ghus_820_rehearsal_test`, 830 applied): with an
ORCID filled in, 840 refuses and changes nothing; preflight 4 of 4; apply; ledger; verify 3 of
3; a second apply refuses; the Directory's People list reads (7 people); rollback gives the
column back with the same type (only its position in the table differs); 840 applies again.

## Apply sequence (Supabase SQL editor; one script per run)

0. Deploy the commit that carries 840 (the People tab must not read the column any more).
1. Tell Nouhaila. Fresh backup with `pg_dump` to `C:\Users\Ismail\GHUS-data\backups`.
2. `preflight.sql`: every row `ok = true`.
3. `../deferred/840_drop_person_orcid.sql`
4. `ledger.sql`
5. `verify.sql`: every row `ok = true`.

## Rollback

1. `../deferred/rollback/840_drop_person_orcid.sql` (the column back, empty).
2. `DELETE FROM architecture_v2_migration_ledger WHERE migration_id = '840';`
