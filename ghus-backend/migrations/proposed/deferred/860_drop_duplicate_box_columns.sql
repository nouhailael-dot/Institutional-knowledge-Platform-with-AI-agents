-- Migration 860: remove six duplicate box columns from actor (platform owner's decision,
-- 30 Nov 2026).
--
-- Migration 790 put one column per information box on actor, an automatic copy of the
-- current facts (ghus_actor_details_refresh). Six of those boxes repeat what has its own
-- home already:
--   official_identity    - actor.name, website, description
--   location             - actor.country, state_code, city, region_code, latitude, longitude
--   actor_category_type  - actor.actor_category, category_type, category_note
--   sector_topic         - actor_sector (and the hub's sector)
--   hub_assignment       - hub_actor
--   parent_connection    - entity_edge (the parent link)
-- The columns go; every value stays in actor_fact with its source, date and confidence
-- (the column was only a copy). The automatic copy stops writing these six keys; the
-- other 56 box columns are unchanged.
--
-- One transaction, after 840. It refuses, changing nothing, unless 840 is applied and 860
-- is not, the six columns exist, every value in them has a fact behind it, and nothing
-- (a view, an index, a constraint) depends on them.
-- Rollback: rollback/860_drop_duplicate_box_columns.sql (columns back, refilled from facts).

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

-- The automatic copy first: from now on it never names the six columns.
CREATE OR REPLACE FUNCTION public.ghus_actor_details_refresh(p_actor uuid, p_key text)
 RETURNS void
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_value jsonb;
BEGIN
    -- 790: only the fact columns moved from actor_details are written here.
    -- 860: not the six boxes that repeat other columns or tables (their facts stay).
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

ALTER TABLE public.actor
    DROP COLUMN official_identity,
    DROP COLUMN location,
    DROP COLUMN actor_category_type,
    DROP COLUMN sector_topic,
    DROP COLUMN hub_assignment,
    DROP COLUMN parent_connection;

COMMIT;
