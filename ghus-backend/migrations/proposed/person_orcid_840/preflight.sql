-- Read-only preflight for migration 840 (remove person.orcid). Run in the Supabase SQL
-- editor BEFORE applying it; every row must say ok = true. Changes nothing.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'migration 820 applied, 840 not' AS check_name,
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '820')
           AND NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '840') AS ok,
           NULL::text AS detail
    UNION ALL
    SELECT 2, 'person.orcid exists',
           EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'person' AND column_name = 'orcid'), NULL
    UNION ALL
    SELECT 3, 'no person has an ORCID',
           NOT EXISTS (SELECT 1 FROM public.person WHERE NULLIF(btrim(orcid), '') IS NOT NULL),
           (SELECT count(*)::text FROM public.person) || ' people'
    UNION ALL
    SELECT 4, 'nothing depends on the column (view, index, constraint, trigger)',
           NOT EXISTS (SELECT 1 FROM pg_depend d
                         JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
                        WHERE d.refobjid = 'public.person'::regclass AND a.attname = 'orcid'), NULL
) checks ORDER BY n;

ROLLBACK;
