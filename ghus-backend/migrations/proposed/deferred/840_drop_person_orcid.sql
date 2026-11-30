-- Migration 840: remove person.orcid (platform owner's decision, 29 Nov 2026).
--
-- No person has an ORCID (the column is empty), the Directory no longer shows it, the Data
-- Feed's People template no longer has the column, and no agent writes it.
--
-- One transaction, after 820. It refuses, changing nothing, unless 820 is applied and 840 is
-- not, the column exists and is empty everywhere, and nothing else (a view, a function, an
-- index or a constraint) depends on it.
-- Rollback: rollback/840_drop_person_orcid.sql.

BEGIN;

DO $$
DECLARE
    filled bigint;
    dependents bigint;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '820') THEN
        RAISE EXCEPTION '840: migration 820 is not applied';
    END IF;
    IF EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger WHERE migration_id = '840') THEN
        RAISE EXCEPTION '840: already applied';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'person' AND column_name = 'orcid') THEN
        RAISE EXCEPTION '840: person.orcid does not exist';
    END IF;
    SELECT count(*) INTO filled FROM public.person WHERE NULLIF(btrim(orcid), '') IS NOT NULL;
    IF filled > 0 THEN
        RAISE EXCEPTION '840: % person(s) have an ORCID; nothing was changed', filled;
    END IF;
    -- Anything that refers to the column itself: a view, an index, a constraint, a trigger.
    SELECT count(*) INTO dependents
      FROM pg_depend d
      JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
     WHERE d.refobjid = 'public.person'::regclass AND a.attname = 'orcid';
    IF dependents > 0 THEN
        RAISE EXCEPTION '840: % object(s) depend on person.orcid; nothing was changed', dependents;
    END IF;
END $$;

ALTER TABLE public.person DROP COLUMN orcid;

COMMIT;
