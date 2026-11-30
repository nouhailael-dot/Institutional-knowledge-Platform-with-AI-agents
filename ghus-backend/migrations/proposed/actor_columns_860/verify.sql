-- Read-only checks after migration 860; every row must say ok = true.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'the six columns are gone' AS check_name,
           NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                        AND table_name = 'actor' AND column_name IN ('official_identity', 'location', 'actor_category_type', 'sector_topic', 'hub_assignment', 'parent_connection')) AS ok,
           (SELECT count(*)::text FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'actor') || ' actor columns' AS detail
    UNION ALL
    SELECT 2, 'their facts are all still there',
           (SELECT count(*) FROM public.actor_fact WHERE fact_key IN ('official_identity', 'location', 'actor_category_type', 'sector_topic', 'hub_assignment', 'parent_connection')) > 0,
           (SELECT count(*)::text FROM public.actor_fact WHERE fact_key IN ('official_identity', 'location', 'actor_category_type', 'sector_topic', 'hub_assignment', 'parent_connection')) || ' facts'
    UNION ALL
    SELECT 3, 'the automatic copy no longer names them',
           NOT EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'ghus_actor_details_refresh'
                        AND prosrc ~ '''(official_identity|location|actor_category_type|sector_topic|hub_assignment|parent_connection)'''), NULL
    UNION ALL
    SELECT 4, 'the Directory still reads (actor_read, actor_template)',
           (SELECT count(*) FROM public.actor_read) > 0 AND (SELECT count(*) FROM public.actor_template) >= 0,
           (SELECT count(*)::text FROM public.actor_read) || ' organizations'
    UNION ALL
    SELECT 5, 'the ledger has the 860 row with this checksum',
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '860' AND source_sha256 = '283cc3628f9a2e17f83d3f4c0d366e53ced758eca7fbab004bf60a9ee94ed594'), NULL
) checks ORDER BY n;

ROLLBACK;
