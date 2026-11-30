-- Read-only checks after migration 840; every row must say ok = true.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'person.orcid is gone' AS check_name,
           NOT EXISTS (SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'public' AND table_name = 'person' AND column_name = 'orcid') AS ok,
           NULL::text AS detail
    UNION ALL
    SELECT 2, 'people still read (the Directory''s People tab)',
           (SELECT count(*) FROM public.person) >= 0, (SELECT count(*)::text FROM public.person) || ' people'
    UNION ALL
    SELECT 3, 'the ledger has the 840 row with this checksum',
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '840' AND source_sha256 = '873a88959b94002153421ca481ebe6793f5321a869ca7894e28c3b993fb44e5b'), NULL
) checks ORDER BY n;

ROLLBACK;
