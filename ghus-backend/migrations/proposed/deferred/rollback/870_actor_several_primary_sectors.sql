-- Rollback of migration 870: one primary sector per organization again.
--
-- An organization with several primary sectors keeps the one it had before any duplicate
-- was merged into it; the others become other sectors - no link is removed. A merge
-- writes its primary link (a new row, or an other sector made primary) in its own
-- transaction, so the kept link is the primary row written longest ago (age(xmin)), then
-- the oldest created_at. After a dump and restore every row has the same xmin and the
-- oldest created_at decides. The append-only guard is paused for that one update in this
-- transaction, then given back exactly as it was before 870.

BEGIN;
SET LOCAL lock_timeout = '15s';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '870') THEN
        RAISE EXCEPTION '870 rollback: migration 870 is not applied';
    END IF;
END $$;

ALTER TABLE public.actor_sector DISABLE TRIGGER actor_sector_append_only;
UPDATE public.actor_sector x SET is_primary = false
 WHERE x.is_primary AND EXISTS (
       SELECT 1 FROM public.actor_sector y
        WHERE y.actor_id = x.actor_id AND y.is_primary
          AND (-age(y.xmin)::bigint, y.created_at, y.sector_id::text)
            < (-age(x.xmin)::bigint, x.created_at, x.sector_id::text));
ALTER TABLE public.actor_sector ENABLE TRIGGER actor_sector_append_only;

-- The guard as it was: 870's block taken out of its live text.
DO $guard$
DECLARE
    def text := pg_get_functiondef('public.ghus_guard_sector_link_append_only'::regproc);
    block constant text := $block$-- 870 (8 Dec 2026): merging duplicates may make an organization's existing other
    -- sector primary. Nothing else about a sector link ever changes.
    IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'actor_sector'
       AND NEW.is_primary AND NOT COALESCE(OLD.is_primary, false)
       AND (to_jsonb(NEW) - 'is_primary') = (to_jsonb(OLD) - 'is_primary') THEN
        RETURN NEW;
    END IF;
    $block$;
BEGIN
    IF position(block IN def) = 0 THEN
        RAISE EXCEPTION '870 rollback: the guard does not hold 870''s block; nothing was changed';
    END IF;
    EXECUTE replace(def, block, '');
END $guard$;

DROP INDEX IF EXISTS public.ix_actor_sector_primary;
CREATE UNIQUE INDEX ux_actor_sector_primary ON public.actor_sector (actor_id) WHERE is_primary;
COMMENT ON COLUMN public.actor_sector.is_primary IS NULL;

DO $template$
DECLARE
    def text := pg_get_viewdef('public.actor_template'::regclass);
    new_column constant text := 'string_agg((s.name)::text, ''; ''::text ORDER BY os.created_at, (s.name)::text) '
                                || 'FILTER (WHERE os.is_primary) AS primary_sector';
    old_column constant text := 'max((s.name)::text) FILTER (WHERE os.is_primary) AS primary_sector';
BEGIN
    IF position(new_column IN def) = 0 THEN
        RAISE EXCEPTION '870 rollback: actor_template''s primary_sector is not the one 870 wrote; nothing was changed';
    END IF;
    EXECUTE 'CREATE OR REPLACE VIEW public.actor_template WITH (security_invoker = true) AS '
            || replace(def, new_column, old_column);
END $template$;

DELETE FROM public.architecture_v2_migration_ledger WHERE migration_id = '870';

COMMIT;
