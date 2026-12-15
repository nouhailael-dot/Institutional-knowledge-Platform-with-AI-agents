-- Read-only preflight for migration 870 (several primary sectors after merging duplicates).
-- Run BEFORE applying it; every row must say ok = true. Changes nothing.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'migration 860 applied, 870 not' AS check_name,
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '860')
           AND NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '870') AS ok,
           NULL::text AS detail
    UNION ALL
    SELECT 2, 'the one-primary index exists', to_regclass('public.ux_actor_sector_primary') IS NOT NULL,
           (SELECT count(*)::text FROM public.actor_sector WHERE is_primary) || ' primary sector links'
    UNION ALL
    SELECT 3, 'no plain primary index yet', to_regclass('public.ix_actor_sector_primary') IS NULL, NULL
    UNION ALL
    SELECT 5, 'the sector append-only guard is the one 520/710 wrote',
           EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'ghus_guard_sector_link_append_only'
                    AND prosrc LIKE '%purge_door_open()%' AND prosrc LIKE '%is append-only: % is not permitted%'
                    AND prosrc NOT LIKE '%870%'), NULL
    UNION ALL
    SELECT 4, 'actor_template has the one-primary column and nothing depends on it',
           position('max((s.name)::text) FILTER (WHERE os.is_primary) AS primary_sector'
                    IN pg_get_viewdef('public.actor_template'::regclass)) > 0
           AND NOT EXISTS (SELECT 1 FROM pg_depend d JOIN pg_rewrite w ON w.oid = d.objid
                            WHERE d.refobjid = 'public.actor_template'::regclass
                              AND w.ev_class <> 'public.actor_template'::regclass), NULL
) checks ORDER BY n;

ROLLBACK;
