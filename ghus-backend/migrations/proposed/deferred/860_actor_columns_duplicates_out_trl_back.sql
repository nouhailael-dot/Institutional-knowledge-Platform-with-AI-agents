-- Migration 860: actor's box columns (platform owner's decisions, 30 Nov 2026).
--
-- 1. Six duplicate box columns go. Migration 790 put one column per information box on
--    actor, an automatic copy of the current facts (ghus_actor_details_refresh). Six of
--    those boxes repeat what has its own home already:
--      official_identity    - actor.name, website, description
--      location             - actor.country, state_code, city, region_code, latitude, longitude
--      actor_category_type  - actor.actor_category, category_type, category_note
--      sector_topic         - actor_sector (and the hub's sector)
--      hub_assignment       - hub_actor
--      parent_connection    - entity_edge (the parent link)
--    Every value stays in actor_fact with its source, date and confidence (the column was
--    only a copy); the automatic copy stops writing these six keys.
-- 2. The startup's "Stage or TRL" comes back (Architecture V2 section 5.2: "stage or TRL,
--    only if published"; a startup never gets an assumed TRL - not found otherwise). It
--    was taken out on 24 Nov 2026 (750/770). actor.published_stage_or_trl (jsonb) is added, the
--    automatic copy writes it again, it is filled from the facts already read, and
--    actor_template shows it after the founding year.
--
-- One transaction, after 840. It refuses, changing nothing, unless 840 is applied and 860
-- is not, the six columns exist, every value in them has a fact behind it, nothing (a view,
-- an index, a constraint) depends on them, and published_stage_or_trl is not on actor yet.
-- Rollback: rollback/860_actor_columns_duplicates_out_trl_back.sql.

BEGIN;
SET LOCAL lock_timeout = '15s';

DO $$
DECLARE
    missing bigint;
    dependents bigint;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '840') THEN
        RAISE EXCEPTION '860: migration 840 is not applied';
    END IF;
    IF EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '860') THEN
        RAISE EXCEPTION '860: already applied';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                    AND table_name = 'actor' AND column_name = 'official_identity') THEN
        RAISE EXCEPTION '860: actor.official_identity does not exist';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                    AND table_name = 'actor' AND column_name = 'location') THEN
        RAISE EXCEPTION '860: actor.location does not exist';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                    AND table_name = 'actor' AND column_name = 'actor_category_type') THEN
        RAISE EXCEPTION '860: actor.actor_category_type does not exist';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                    AND table_name = 'actor' AND column_name = 'sector_topic') THEN
        RAISE EXCEPTION '860: actor.sector_topic does not exist';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                    AND table_name = 'actor' AND column_name = 'hub_assignment') THEN
        RAISE EXCEPTION '860: actor.hub_assignment does not exist';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                    AND table_name = 'actor' AND column_name = 'parent_connection') THEN
        RAISE EXCEPTION '860: actor.parent_connection does not exist';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public'
                AND table_name = 'actor' AND column_name = 'published_stage_or_trl') THEN
        RAISE EXCEPTION '860: actor.published_stage_or_trl already exists';
    END IF;
    SELECT count(*) INTO missing FROM public.actor a
     WHERE a.official_identity IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM public.actor_fact f WHERE f.actor_id = a.actor_id AND f.fact_key = 'official_identity');
    IF missing > 0 THEN
        RAISE EXCEPTION '860: % actor(s) hold a official_identity value with no fact behind it; nothing was changed', missing;
    END IF;
    SELECT count(*) INTO missing FROM public.actor a
     WHERE a.location IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM public.actor_fact f WHERE f.actor_id = a.actor_id AND f.fact_key = 'location');
    IF missing > 0 THEN
        RAISE EXCEPTION '860: % actor(s) hold a location value with no fact behind it; nothing was changed', missing;
    END IF;
    SELECT count(*) INTO missing FROM public.actor a
     WHERE a.actor_category_type IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM public.actor_fact f WHERE f.actor_id = a.actor_id AND f.fact_key = 'actor_category_type');
    IF missing > 0 THEN
        RAISE EXCEPTION '860: % actor(s) hold a actor_category_type value with no fact behind it; nothing was changed', missing;
    END IF;
    SELECT count(*) INTO missing FROM public.actor a
     WHERE a.sector_topic IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM public.actor_fact f WHERE f.actor_id = a.actor_id AND f.fact_key = 'sector_topic');
    IF missing > 0 THEN
        RAISE EXCEPTION '860: % actor(s) hold a sector_topic value with no fact behind it; nothing was changed', missing;
    END IF;
    SELECT count(*) INTO missing FROM public.actor a
     WHERE a.hub_assignment IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM public.actor_fact f WHERE f.actor_id = a.actor_id AND f.fact_key = 'hub_assignment');
    IF missing > 0 THEN
        RAISE EXCEPTION '860: % actor(s) hold a hub_assignment value with no fact behind it; nothing was changed', missing;
    END IF;
    SELECT count(*) INTO missing FROM public.actor a
     WHERE a.parent_connection IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM public.actor_fact f WHERE f.actor_id = a.actor_id AND f.fact_key = 'parent_connection');
    IF missing > 0 THEN
        RAISE EXCEPTION '860: % actor(s) hold a parent_connection value with no fact behind it; nothing was changed', missing;
    END IF;
    SELECT count(*) INTO dependents
      FROM pg_depend d
      JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
     WHERE d.refobjid = 'public.actor'::regclass AND a.attname IN ('official_identity', 'location', 'actor_category_type', 'sector_topic', 'hub_assignment', 'parent_connection')
       AND d.deptype <> 'i';
    IF dependents > 0 THEN
        RAISE EXCEPTION '860: % object(s) depend on these columns; nothing was changed', dependents;
    END IF;
END $$;

-- 1. The six duplicates go; the TRL column comes back.
ALTER TABLE public.actor
    DROP COLUMN official_identity,
    DROP COLUMN location,
    DROP COLUMN actor_category_type,
    DROP COLUMN sector_topic,
    DROP COLUMN hub_assignment,
    DROP COLUMN parent_connection,
    ADD COLUMN published_stage_or_trl jsonb;

COMMENT ON COLUMN public.actor.published_stage_or_trl IS
    'Startup only: its development stage or TRL exactly as a page publishes it (Architecture V2 5.2); never estimated. Copy of the current fact.';

-- 2. The automatic copy: never the six, the TRL again.
CREATE OR REPLACE FUNCTION public.ghus_actor_details_refresh(p_actor uuid, p_key text)
 RETURNS void
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_value jsonb;
BEGIN
    -- 790: only the fact columns moved from actor_details are written here.
    -- 860: not the six boxes that repeat other columns or tables (their facts stay);
    -- the startup's Stage or TRL again (Architecture V2 5.2, only when published).
    IF NOT p_key = ANY (ARRAY[
            'primary_technical_focus',
            'technical_approach',
            'current_activities',
            'funding_summary',
            'why_matched',
            'recent_activity',
            'funding_signal',
            'international_connection',
            'um6p_ocp_connection',
            'current_initiative',
            'current_initiative_working_group',
            'current_project',
            'pilot_customer_evidence',
            'relevant_program',
            'topic_unit_and_work',
            'institution_control',
            'land_grant_designation',
            'rankings',
            'relevant_centers_programs',
            'parent_and_center_type',
            'topic_research_focus',
            'active_recent_projects',
            'main_funders',
            'sponsoring_agency',
            'formal_national_designation',
            'topic_program_area',
            'facility_type_operator',
            'testing_demonstration_scope',
            'clinical_research_focus',
            'parent_academic_link',
            'hospital_type_scale',
            'ownership_and_size',
            'topic_business_segment_product',
            'mapped_geography_operations',
            'technology_and_problem',
            'founding_year_location',
            'published_stage_or_trl',
            'funding_stage',
            'platform_type_operator',
            'sector_focus',
            'platform_offerings',
            'scale_indicator',
            'investor_type_headquarters',
            'sector_stage_focus',
            'geographic_focus',
            'published_fund_size',
            'topic_investment_thesis',
            'jurisdiction_parent_agency',
            'topic_mandate_program',
            'visible_funding_programs',
            'mission_sector_focus',
            'programs_grant_themes',
            'association_type',
            'sector_geographic_scope',
            'member_types',
            'linked_members',
            'network_scope_locations']) THEN
        RETURN;
    END IF;
    SELECT CASE WHEN f.collection_state = 'found' THEN f.fact_value
                ELSE to_jsonb(f.collection_state) END
      INTO v_value
      FROM actor_fact f
     WHERE f.actor_id = p_actor AND f.fact_key = p_key
       AND (EXISTS (SELECT 1 FROM actor_fact_current_pointer p
                     WHERE p.actor_fact_id = f.actor_fact_id)
            OR (f.topic_id IS NULL AND EXISTS (
                    SELECT 1 FROM actor_fact_current c
                     WHERE c.actor_fact_id = f.actor_fact_id
                       AND c.resolution_state = 'accepted')))
     ORDER BY (f.collection_state = 'found') DESC, f.retrieved_at DESC NULLS LAST,
              f.created_at DESC
     LIMIT 1;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    EXECUTE format('UPDATE public.actor SET %I = $1 WHERE actor_id = $2', p_key)
    USING v_value, p_actor;
END $function$;

-- 3. The TRL filled from the facts already read, the same way the copy does.
SELECT public.ghus_actor_details_refresh(x.actor_id, 'published_stage_or_trl')
  FROM (SELECT DISTINCT f.actor_id FROM public.actor_fact f WHERE f.fact_key = 'published_stage_or_trl') x;

-- 4. The template shows it after the founding year.
DO $template$
DECLARE
    def text := pg_get_viewdef('public.actor_template'::regclass);
    note text := obj_description('public.actor_template'::regclass, 'pg_class');
    dependents bigint;
BEGIN
    SELECT count(*) INTO dependents FROM pg_depend d JOIN pg_rewrite w ON w.oid = d.objid
     WHERE d.refobjid = 'public.actor_template'::regclass
       AND w.ev_class <> 'public.actor_template'::regclass;
    IF dependents > 0 THEN
        RAISE EXCEPTION '860: % view(s) depend on actor_template; nothing was changed', dependents;
    END IF;
    IF position('o.founding_year_location,' IN def) = 0 THEN
        RAISE EXCEPTION '860: actor_template has no o.founding_year_location column; nothing was changed';
    END IF;
    IF position('published_stage_or_trl' IN def) > 0 THEN
        RAISE EXCEPTION '860: actor_template already shows published_stage_or_trl';
    END IF;
    def := replace(def, 'o.founding_year_location,', 'o.founding_year_location,' || chr(10) || '    o.published_stage_or_trl,');
    DROP VIEW public.actor_template;
    EXECUTE 'CREATE VIEW public.actor_template WITH (security_invoker = true) AS ' || def;
    IF note IS NOT NULL THEN
        EXECUTE format('COMMENT ON VIEW public.actor_template IS %L', note);
    END IF;
END $template$;

COMMIT;
