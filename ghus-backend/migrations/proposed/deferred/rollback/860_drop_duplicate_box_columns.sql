-- Rollback of migration 860: the six box columns back on actor (jsonb), the automatic copy
-- writing them again, and their values refilled from the facts - as 790 left them (only
-- their position in the table differs). Removes the 860 ledger row.

BEGIN;
SET LOCAL lock_timeout = '15s';

ALTER TABLE public.actor
    ADD COLUMN IF NOT EXISTS official_identity jsonb,
    ADD COLUMN IF NOT EXISTS location jsonb,
    ADD COLUMN IF NOT EXISTS actor_category_type jsonb,
    ADD COLUMN IF NOT EXISTS sector_topic jsonb,
    ADD COLUMN IF NOT EXISTS hub_assignment jsonb,
    ADD COLUMN IF NOT EXISTS parent_connection jsonb;

CREATE OR REPLACE FUNCTION public.ghus_actor_details_refresh(p_actor uuid, p_key text)
 RETURNS void
 LANGUAGE plpgsql
AS $function$
DECLARE
    v_value jsonb;
BEGIN
    -- 790: only the fact columns moved from actor_details are written here.
    IF NOT p_key = ANY (ARRAY[
            'primary_technical_focus',
            'technical_approach',
            'current_activities',
            'funding_summary',
            'location',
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
            'network_scope_locations',
            'official_identity',
            'parent_connection',
            'sector_topic',
            'hub_assignment',
            'actor_category_type']) THEN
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

-- Refill from the facts, the same way the automatic copy does.
SELECT public.ghus_actor_details_refresh(x.actor_id, x.fact_key)
  FROM (SELECT DISTINCT f.actor_id, f.fact_key FROM public.actor_fact f
         WHERE f.fact_key IN ('official_identity', 'location', 'actor_category_type', 'sector_topic', 'hub_assignment', 'parent_connection')) x;

DELETE FROM public.architecture_v2_migration_ledger WHERE migration_id = '860';

COMMIT;
