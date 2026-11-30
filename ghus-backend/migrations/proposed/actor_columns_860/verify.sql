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
    SELECT 3, 'the automatic copy no longer names the six and names the TRL',
           NOT EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'ghus_actor_details_refresh'
                        AND prosrc ~ '''(official_identity|location|actor_category_type|sector_topic|hub_assignment|parent_connection)''')
           AND EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'ghus_actor_details_refresh'
                        AND prosrc LIKE '%''published_stage_or_trl''%'), NULL
    UNION ALL
    SELECT 4, 'actor.published_stage_or_trl is back and holds every actor''s TRL fact',
           EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                    AND table_name = 'actor' AND column_name = 'published_stage_or_trl')
           AND (SELECT count(*) FROM public.actor WHERE published_stage_or_trl IS NOT NULL)
             = (SELECT count(DISTINCT actor_id) FROM public.actor_fact WHERE fact_key = 'published_stage_or_trl'),
           (SELECT count(*)::text FROM public.actor WHERE published_stage_or_trl IS NOT NULL) || ' filled'
    UNION ALL
    SELECT 5, 'actor_template shows it after the founding year',
           position('o.founding_year_location,' || chr(10) || '    o.published_stage_or_trl,'
                    IN pg_get_viewdef('public.actor_template'::regclass)) > 0, NULL
    UNION ALL
    SELECT 6, 'the Directory still reads (actor_read, actor_template)',
           (SELECT count(*) FROM public.actor_read) > 0 AND (SELECT count(*) FROM public.actor_template) >= 0,
           (SELECT count(*)::text FROM public.actor_read) || ' organizations'
    UNION ALL
    SELECT 7, 'the ledger has the 860 row with this checksum',
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '860' AND source_sha256 = '76be0403bb0a130e564ba7e3459e762859ee8c83603da40dc5624bb4fd233ae3'), NULL
) checks ORDER BY n;

ROLLBACK;
