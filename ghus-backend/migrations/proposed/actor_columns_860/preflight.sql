-- Read-only preflight for migration 860 (six duplicate box columns out of actor, the startup's
-- Stage or TRL back). Run BEFORE applying it; every row must say ok = true. Changes nothing.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'migration 840 applied, 860 not' AS check_name,
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '840')
           AND NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '860') AS ok,
           NULL::text AS detail
    UNION ALL
    SELECT 2, 'the six columns exist on actor',
           (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public'
              AND table_name = 'actor' AND column_name IN ('official_identity', 'location', 'actor_category_type', 'sector_topic', 'hub_assignment', 'parent_connection')) = 6,
           (SELECT count(*)::text FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'actor') || ' actor columns'
    UNION ALL
    SELECT 3, 'every value in them has a fact behind it',
           NOT EXISTS (SELECT 1 FROM public.actor a CROSS JOIN LATERAL (VALUES
                 ('official_identity', a.official_identity), ('location', a.location),
                 ('actor_category_type', a.actor_category_type), ('sector_topic', a.sector_topic),
                 ('hub_assignment', a.hub_assignment), ('parent_connection', a.parent_connection)) v(k, val)
               WHERE v.val IS NOT NULL AND NOT EXISTS (
                 SELECT 1 FROM public.actor_fact f WHERE f.actor_id = a.actor_id AND f.fact_key = v.k)),
           NULL
    UNION ALL
    SELECT 4, 'nothing depends on the columns (view, index, constraint)',
           NOT EXISTS (SELECT 1 FROM pg_depend d
                         JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
                        WHERE d.refobjid = 'public.actor'::regclass AND a.attname IN ('official_identity', 'location', 'actor_category_type', 'sector_topic', 'hub_assignment', 'parent_connection')
                          AND d.deptype <> 'i'), NULL
    UNION ALL
    SELECT 5, 'the automatic copy exists (it is replaced)',
           EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'ghus_actor_details_refresh'), NULL
    UNION ALL
    SELECT 6, 'actor has no published_stage_or_trl yet',
           NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                        AND table_name = 'actor' AND column_name = 'published_stage_or_trl'),
           (SELECT count(*)::text FROM public.actor_fact WHERE fact_key = 'published_stage_or_trl') || ' TRL facts to copy'
    UNION ALL
    SELECT 7, 'actor_template has the founding year column and nothing depends on it',
           position('o.founding_year_location,' IN pg_get_viewdef('public.actor_template'::regclass)) > 0
           AND NOT EXISTS (SELECT 1 FROM pg_depend d JOIN pg_rewrite w ON w.oid = d.objid
                            WHERE d.refobjid = 'public.actor_template'::regclass
                              AND w.ev_class <> 'public.actor_template'::regclass), NULL
) checks ORDER BY n;

ROLLBACK;
