-- Read-only preflight for migration 850 (request run ceiling 5.00 -> 30.00). Every row
-- must say ok = true. Changes nothing.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'migration 820 applied, 850 not' AS check_name,
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '820')
           AND NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '850') AS ok,
           NULL::text AS detail
    UNION ALL
    SELECT 2, 'the ceiling constraint is the 5.00 one',
           EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'public.actor_update_subscription'::regclass
                    AND conname = 'ck_actor_update_subscription_max_usd'
                    AND pg_get_constraintdef(oid) LIKE '%<= (5)::numeric%'), NULL
    UNION ALL
    SELECT 3, 'every request is within 5.00 today',
           NOT EXISTS (SELECT 1 FROM public.actor_update_subscription WHERE max_usd_per_run > 5),
           (SELECT count(*)::text FROM public.actor_update_subscription) || ' requests'
) checks ORDER BY n;

ROLLBACK;
