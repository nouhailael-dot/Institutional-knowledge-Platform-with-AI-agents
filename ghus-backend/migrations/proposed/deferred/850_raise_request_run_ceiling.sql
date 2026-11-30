-- Migration 850: a request's run may spend up to 30.00 (platform owner's decision, 29 Nov 2026:
-- "a higher cost is fine; I need the information"). Was 5.00 (migration 570).
--
-- An organization update now looks for every missing box in its own site, the public
-- registers and the web, at up to 1.50 per organization; at 5.00 a 20-organization request
-- reached three or four organizations a run. The per-run ceiling stays a hard database bound,
-- only higher; each request still states its own ceiling, and runs stop at it.
--
-- One transaction, after 820. It refuses, changing nothing, unless 820 is applied and 850 is
-- not, and the constraint is the 5.00 one this replaces.
-- Rollback: rollback/850_raise_request_run_ceiling.sql (refuses while a request is above 5.00).

BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '820') THEN
        RAISE EXCEPTION '850: migration 820 is not applied';
    END IF;
    IF EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '850') THEN
        RAISE EXCEPTION '850: already applied';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'public.actor_update_subscription'::regclass
                      AND conname = 'ck_actor_update_subscription_max_usd'
                      AND pg_get_constraintdef(oid) LIKE '%<= (5)::numeric%') THEN
        RAISE EXCEPTION '850: the 5.00 ceiling constraint is not as expected; nothing was changed';
    END IF;
END $$;

ALTER TABLE public.actor_update_subscription DROP CONSTRAINT ck_actor_update_subscription_max_usd;
ALTER TABLE public.actor_update_subscription ADD CONSTRAINT ck_actor_update_subscription_max_usd
    CHECK (max_usd_per_run IS NULL OR (max_usd_per_run > 0 AND max_usd_per_run <= 30));

COMMIT;
