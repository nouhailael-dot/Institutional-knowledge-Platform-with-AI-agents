-- Rollback of migration 850: the 5.00 ceiling again. Refuses while a request states more.

BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.actor_update_subscription WHERE max_usd_per_run > 5) THEN
        RAISE EXCEPTION 'rollback 850: a request states more than 5.00 per run; lower it first';
    END IF;
END $$;

ALTER TABLE public.actor_update_subscription DROP CONSTRAINT ck_actor_update_subscription_max_usd;
ALTER TABLE public.actor_update_subscription ADD CONSTRAINT ck_actor_update_subscription_max_usd
    CHECK (max_usd_per_run IS NULL OR (max_usd_per_run > 0 AND max_usd_per_run <= 5));

COMMIT;
