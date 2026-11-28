-- Read-only checks after migration 830; every row must say ok = true.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'the 3 strategic tables are gone' AS check_name,
           array_position(ARRAY[to_regclass('public.strategic_document'), to_regclass('public.strategic_entity'), to_regclass('public.actor_strategic_connection_check')], NULL) IS NOT NULL
           AND to_regclass('public.strategic_document') IS NULL AND to_regclass('public.strategic_entity') IS NULL
           AND to_regclass('public.actor_strategic_connection_check') IS NULL AS ok, NULL::text AS detail
    UNION ALL
    SELECT 2, 'the UM6P/OCP link type is gone; 10 link types left',
           NOT EXISTS (SELECT 1 FROM public.entity_edge_type_definition WHERE relationship_type = 'connected_to_um6p_ocp')
           AND (SELECT count(*) FROM public.entity_edge_type_definition) = 10,
           (SELECT count(*)::text FROM public.entity_edge_type_definition)
    UNION ALL
    SELECT 3, 'the link validator no longer reads strategic_entity',
           (SELECT prosrc FROM pg_proc WHERE oid = 'public.ghus_validate_entity_edge()'::regprocedure) !~ 'strategic_entity', NULL
    UNION ALL
    SELECT 4, 'links accept organization, person and event only',
           pg_get_constraintdef((SELECT oid FROM pg_constraint WHERE conname = 'entity_edge_object_type_check')) !~ 'strategic', NULL
    UNION ALL
    SELECT 5, 'the Directory still reads (actor_read)',
           (SELECT count(*) FROM public.actor_read) > 0, (SELECT count(*)::text FROM public.actor_read)
    UNION ALL
    SELECT 6, 'the ledger has the 830 row with this checksum',
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '830' AND source_sha256 = 'd011f086da89895455dd37943920c0526aa8d9178b40c00fc34c7faec535e205'), NULL
) checks ORDER BY n;

ROLLBACK;
