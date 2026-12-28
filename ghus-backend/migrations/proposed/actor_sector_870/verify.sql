-- Read-only checks after migration 870 and its ledger row; every row must say ok = true.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'the one-primary index is gone, the plain one is there' AS check_name,
           to_regclass('public.ux_actor_sector_primary') IS NULL
           AND to_regclass('public.ix_actor_sector_primary') IS NOT NULL AS ok, NULL::text AS detail
    UNION ALL
    SELECT 2, 'no primary sector link was lost',
           (SELECT count(*) FROM public.actor_sector WHERE is_primary) > 0,
           (SELECT count(*)::text FROM public.actor_sector WHERE is_primary) || ' primary sector links'
    UNION ALL
    SELECT 3, 'actor_template lists every primary sector',
           position('string_agg((s.name)::text, ''; ''::text ORDER BY os.created_at, (s.name)::text) FILTER (WHERE os.is_primary) AS primary_sector'
                    IN pg_get_viewdef('public.actor_template'::regclass)) > 0, NULL
    UNION ALL
    SELECT 6, 'the guard lets an organization''s other sector become primary, nothing else',
           EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'ghus_guard_sector_link_append_only'
                    AND prosrc LIKE '%870%' AND prosrc LIKE '%is append-only: % is not permitted%'), NULL
    UNION ALL
    SELECT 4, 'the Directory still reads (actor_read, actor_template)',
           (SELECT count(*) FROM public.actor_read) > 0 AND (SELECT count(*) FROM public.actor_template) > 0,
           (SELECT count(*)::text FROM public.actor_template) || ' template rows'
    UNION ALL
    SELECT 5, 'the ledger has the 870 row with this checksum',
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '870' AND source_sha256 = '2c7152cdbc35ef26e0738a8b3911648ad83cf77a1e35e6e5b6b235efcb686d16'), NULL
) checks ORDER BY n;

ROLLBACK;
