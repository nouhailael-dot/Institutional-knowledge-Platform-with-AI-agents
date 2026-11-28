-- Migration 830: remove the three "strategic" tables (platform owner's decision, 27 Nov 2026).
--
--   strategic_document                planned in June for uploaded OCP / UM6P / GHUS strategy
--                                     documents. Nothing ever wrote to it: Ask Compass keeps the
--                                     documents a person uploads in memory, for that conversation.
--   strategic_entity                  the planned UM6P/OCP master list (OCP Group, UM6P units,
--                                     INNOVX) for the connection check; never filled.
--   actor_strategic_connection_check  the planned results of that check; never filled.
--
-- With strategic_entity go the link type "connected_to_um6p_ocp" (no link of that type
-- exists) and "strategic_entity" as a link endpoint; the link validator
-- ghus_validate_entity_edge no longer looks it up. An organization's own "UM6P/OCP
-- connection" box (a column of actor) is not touched.
--
-- One transaction, after 820. It refuses, changing nothing, unless 820 is applied and 830 is
-- not, the three tables are still empty, no link uses the UM6P/OCP type, and nothing else (a
-- foreign key, a view or another database function) depends on them.
-- Rollback: rollback/830_remove_strategic_document.sql.

BEGIN;

DO $$
DECLARE
    removed regclass[];
    found text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '820') THEN
        RAISE EXCEPTION '830 needs 820 applied first';
    END IF;
    IF EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '830') THEN
        RAISE EXCEPTION '830 is already applied';
    END IF;
    removed := ARRAY[to_regclass('public.strategic_document'), to_regclass('public.strategic_entity'),
                     to_regclass('public.actor_strategic_connection_check')];
    IF array_position(removed, NULL) IS NOT NULL THEN
        RAISE EXCEPTION 'a table 830 removes is missing; nothing to do';
    END IF;
    IF EXISTS (SELECT 1 FROM public.strategic_document) OR EXISTS (SELECT 1 FROM public.strategic_entity)
       OR EXISTS (SELECT 1 FROM public.actor_strategic_connection_check) THEN
        RAISE EXCEPTION 'a strategic table now has rows; it is in use';
    END IF;
    IF EXISTS (SELECT 1 FROM public.entity_edge WHERE relationship_type = 'connected_to_um6p_ocp'
                OR subject_type = 'strategic_entity' OR object_type = 'strategic_entity') THEN
        RAISE EXCEPTION 'a link uses the UM6P/OCP type or a strategic entity';
    END IF;
    SELECT string_agg(DISTINCT conrelid::regclass::text, ', ') INTO found
      FROM pg_constraint WHERE contype = 'f' AND confrelid = ANY (removed) AND NOT conrelid = ANY (removed);
    IF found IS NOT NULL THEN
        RAISE EXCEPTION 'other tables point to them: %', found;
    END IF;
    SELECT string_agg(DISTINCT v.oid::regclass::text, ', ') INTO found
      FROM pg_depend d JOIN pg_rewrite r ON r.oid = d.objid JOIN pg_class v ON v.oid = r.ev_class
     WHERE d.refobjid = ANY (removed) AND NOT v.oid = ANY (removed);
    IF found IS NOT NULL THEN
        RAISE EXCEPTION 'views read them: %', found;
    END IF;
    SELECT string_agg(p.oid::regprocedure::text, ', ') INTO found
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname IN ('public', 'compass')
       AND p.prosrc ~ '\m(strategic_document|strategic_entity|actor_strategic_connection_check)\M'
       AND p.oid <> 'public.ghus_validate_entity_edge()'::regprocedure;
    IF found IS NOT NULL THEN
        RAISE EXCEPTION 'other database functions mention them: %', found;
    END IF;
END $$;

-- 1. The UM6P/OCP link type and the strategic_entity endpoint go.
DELETE FROM public.entity_edge_type_definition WHERE relationship_type = 'connected_to_um6p_ocp';
ALTER TABLE public.entity_edge DROP CONSTRAINT entity_edge_subject_type_check;
ALTER TABLE public.entity_edge ADD CONSTRAINT entity_edge_subject_type_check
    CHECK (subject_type = ANY (ARRAY['actor'::text, 'person'::text, 'event'::text]));
ALTER TABLE public.entity_edge DROP CONSTRAINT entity_edge_object_type_check;
ALTER TABLE public.entity_edge ADD CONSTRAINT entity_edge_object_type_check
    CHECK (object_type = ANY (ARRAY['actor'::text, 'person'::text, 'event'::text]));

-- 2. The link validator no longer looks in strategic_entity (any other type is refused).
CREATE OR REPLACE FUNCTION public.ghus_validate_entity_edge()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    allowed_subjects text[];
    allowed_objects text[];
    endpoint_exists boolean;
BEGIN
    SELECT subject_types,object_types INTO allowed_subjects,allowed_objects
    FROM entity_edge_type_definition
    WHERE relationship_type=NEW.relationship_type;
    IF allowed_subjects IS NULL
       OR NOT NEW.subject_type=ANY(allowed_subjects)
       OR NOT NEW.object_type=ANY(allowed_objects) THEN
        RAISE EXCEPTION 'invalid endpoint pair % -> % for %',
            NEW.subject_type,NEW.object_type,NEW.relationship_type;
    END IF;

    IF NEW.subject_type='actor' THEN
        SELECT EXISTS(SELECT 1 FROM actor WHERE actor_id=NEW.subject_id) INTO endpoint_exists;
    ELSIF NEW.subject_type='person' THEN
        SELECT EXISTS(SELECT 1 FROM person WHERE person_id=NEW.subject_id) INTO endpoint_exists;
    ELSIF NEW.subject_type='event' THEN
        SELECT EXISTS(SELECT 1 FROM event WHERE event_id=NEW.subject_id) INTO endpoint_exists;
    ELSE
        endpoint_exists := false;
    END IF;
    IF NOT endpoint_exists THEN
        RAISE EXCEPTION 'missing % subject endpoint %',NEW.subject_type,NEW.subject_id;
    END IF;

    IF NEW.object_type='actor' THEN
        SELECT EXISTS(SELECT 1 FROM actor WHERE actor_id=NEW.object_id) INTO endpoint_exists;
    ELSIF NEW.object_type='person' THEN
        SELECT EXISTS(SELECT 1 FROM person WHERE person_id=NEW.object_id) INTO endpoint_exists;
    ELSIF NEW.object_type='event' THEN
        SELECT EXISTS(SELECT 1 FROM event WHERE event_id=NEW.object_id) INTO endpoint_exists;
    ELSE
        endpoint_exists := false;
    END IF;
    IF NOT endpoint_exists THEN
        RAISE EXCEPTION 'missing % object endpoint %',NEW.object_type,NEW.object_id;
    END IF;
    RETURN NEW;
END $function$;

-- 3. The tables go.
DROP TABLE public.actor_strategic_connection_check;
DROP TABLE public.strategic_entity;
DROP TABLE public.strategic_document;

NOTIFY pgrst, 'reload schema';

COMMIT;
