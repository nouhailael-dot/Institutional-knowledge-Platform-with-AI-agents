-- Read-only checks after migration 850; every row must say ok = true.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'the ceiling is 30.00' AS check_name,
           EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'public.actor_update_subscription'::regclass
                    AND conname = 'ck_actor_update_subscription_max_usd'
                    AND pg_get_constraintdef(oid) LIKE '%<= (30)::numeric%') AS ok, NULL::text AS detail
    UNION ALL
    SELECT 2, 'the ledger has the 850 row with this checksum',
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '850' AND source_sha256 = '136490dff8cf86c2aeeabb697ef3db59d2cc46d41a4664f98beea69981b2c424'), NULL
) checks ORDER BY n;

ROLLBACK;
