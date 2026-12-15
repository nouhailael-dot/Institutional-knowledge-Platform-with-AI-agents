-- Migration 870: an organization merged from duplicates keeps every primary sector
-- (platform owner's decision, 8 Dec 2026).
--
-- "If the same sector, merge it; if not, add that sector to it ... it will have both
-- become primary, but this rule applies right now only for the duplicates case."
--
-- Until now actor_sector allowed one primary sector per organization (the unique partial
-- index ux_actor_sector_primary). When two records of one organization are merged (Review
-- "same as existing", a Data Feed import matching a Directory record, a duplicate found by
-- discovery, two copies in one file or on one map), each record's primary sector stays
-- primary. Only that merge adds a second primary: the code keeps one primary for every
-- other record.
--
-- 1. ux_actor_sector_primary goes; a plain partial index (ix_actor_sector_primary) keeps
--    primary-sector lookups fast.
-- 2. actor_sector stays append-only, with one exception: an organization's existing other
--    sector may become primary (when the duplicate merged into it had that sector as its
--    primary). Nothing else about a sector link ever changes; hub_sector is unchanged.
-- 3. actor_template's primary_sector lists every primary sector ("Water; Energy"), the
--    first one recorded first; before, it showed one of them. Rebuilt from its own live
--    definition with CREATE OR REPLACE, so its grants and options stay.
--
-- One transaction, after 860. It refuses, changing nothing, unless 860 is applied and 870
-- is not, the one-primary index exists, the append-only guard is the one 520/710 wrote,
-- nothing else depends on actor_template, and the template's primary_sector column is the
-- one 790/860 wrote.
-- Rollback: rollback/870_actor_several_primary_sectors.sql.

BEGIN;
SET LOCAL lock_timeout = '15s';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '860') THEN
        RAISE EXCEPTION '870: migration 860 is not applied';
    END IF;
    IF EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '870') THEN
        RAISE EXCEPTION '870: already applied';
    END IF;
    IF to_regclass('public.ux_actor_sector_primary') IS NULL THEN
        RAISE EXCEPTION '870: the one-primary index ux_actor_sector_primary is not there; nothing was changed';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'ghus_guard_sector_link_append_only'
                    AND prosrc LIKE '%purge_door_open()%' AND prosrc LIKE '%is append-only: % is not permitted%'
                    AND prosrc NOT LIKE '%870%') THEN
        RAISE EXCEPTION '870: the sector append-only guard is not the one 520/710 wrote; nothing was changed';
    END IF;
END $$;

DROP INDEX public.ux_actor_sector_primary;
CREATE INDEX ix_actor_sector_primary ON public.actor_sector (actor_id) WHERE is_primary;
-- The guard is edited in its live text (one block inserted before its RAISE), so the
-- rollback can take exactly that block out again.
DO $guard$
DECLARE
    def text := pg_get_functiondef('public.ghus_guard_sector_link_append_only'::regproc);
    anchor constant text := 'RAISE EXCEPTION ''% is append-only: % is not permitted''';
    block constant text := $block$-- 870 (8 Dec 2026): merging duplicates may make an organization's existing other
    -- sector primary. Nothing else about a sector link ever changes.
    IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'actor_sector'
       AND NEW.is_primary AND NOT COALESCE(OLD.is_primary, false)
       AND (to_jsonb(NEW) - 'is_primary') = (to_jsonb(OLD) - 'is_primary') THEN
        RETURN NEW;
    END IF;
    $block$;
BEGIN
    IF position(anchor IN def) = 0 OR position('-- 870' IN def) > 0 THEN
        RAISE EXCEPTION '870: the sector append-only guard is not the one 520/710 wrote; nothing was changed';
    END IF;
    EXECUTE replace(def, anchor, block || anchor);
END $guard$;

COMMENT ON COLUMN public.actor_sector.is_primary IS
    'A primary sector. One per organization, except one merged from duplicates found under '
    'different sectors: each record''s primary stays primary (GHUS, 8 Dec 2026, migration 870).';

DO $template$
DECLARE
    def text := pg_get_viewdef('public.actor_template'::regclass);
    old_column constant text := 'max((s.name)::text) FILTER (WHERE os.is_primary) AS primary_sector';
    new_column constant text := 'string_agg((s.name)::text, ''; ''::text ORDER BY os.created_at, (s.name)::text) '
                                || 'FILTER (WHERE os.is_primary) AS primary_sector';
    dependents bigint;
BEGIN
    SELECT count(*) INTO dependents FROM pg_depend d JOIN pg_rewrite w ON w.oid = d.objid
     WHERE d.refobjid = 'public.actor_template'::regclass
       AND w.ev_class <> 'public.actor_template'::regclass;
    IF dependents > 0 THEN
        RAISE EXCEPTION '870: % view(s) depend on actor_template; nothing was changed', dependents;
    END IF;
    IF position(old_column IN def) = 0 THEN
        RAISE EXCEPTION '870: actor_template''s primary_sector is not the one-primary column; nothing was changed';
    END IF;
    EXECUTE 'CREATE OR REPLACE VIEW public.actor_template WITH (security_invoker = true) AS '
            || replace(def, old_column, new_column);
END $template$;

COMMIT;
