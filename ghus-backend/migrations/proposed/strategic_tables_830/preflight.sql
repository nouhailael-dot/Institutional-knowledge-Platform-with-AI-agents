-- Read-only preflight for migration 830 (remove the three strategic tables). Run in the
-- Supabase SQL editor BEFORE applying it; every row must say ok = true. Changes nothing.

BEGIN READ ONLY;

SELECT check_name, ok, detail FROM (
    SELECT 1 AS n, 'migration 820 applied, 830 not' AS check_name,
           EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '820')
           AND NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '830') AS ok,
           NULL::text AS detail
    UNION ALL
    SELECT 2, 'the 3 tables exist and are empty', array_position(ARRAY[to_regclass('public.strategic_document'), to_regclass('public.strategic_entity'), to_regclass('public.actor_strategic_connection_check')], NULL) IS NULL
           AND NOT EXISTS (SELECT 1 FROM public.strategic_document) AND NOT EXISTS (SELECT 1 FROM public.strategic_entity)
           AND NOT EXISTS (SELECT 1 FROM public.actor_strategic_connection_check), NULL
    UNION ALL
    SELECT 3, 'no link uses the UM6P/OCP type or a strategic entity',
           NOT EXISTS (SELECT 1 FROM public.entity_edge WHERE relationship_type = 'connected_to_um6p_ocp'
                        OR subject_type = 'strategic_entity' OR object_type = 'strategic_entity'),
           (SELECT count(*)::text FROM public.entity_edge) || ' links in all'
    UNION ALL
    SELECT 4, 'no other table points to them',
           NOT EXISTS (SELECT 1 FROM pg_constraint WHERE contype = 'f' AND confrelid = ANY (ARRAY[to_regclass('public.strategic_document'), to_regclass('public.strategic_entity'), to_regclass('public.actor_strategic_connection_check')]) AND NOT conrelid = ANY (ARRAY[to_regclass('public.strategic_document'), to_regclass('public.strategic_entity'), to_regclass('public.actor_strategic_connection_check')])), NULL
    UNION ALL
    SELECT 5, 'no view reads them',
           NOT EXISTS (SELECT 1 FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid JOIN pg_class v ON v.oid = r.ev_class
                        WHERE d.refobjid = ANY (ARRAY[to_regclass('public.strategic_document'), to_regclass('public.strategic_entity'), to_regclass('public.actor_strategic_connection_check')]) AND NOT v.oid = ANY (ARRAY[to_regclass('public.strategic_document'), to_regclass('public.strategic_entity'), to_regclass('public.actor_strategic_connection_check')])), NULL
) checks ORDER BY n;

ROLLBACK;
