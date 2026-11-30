-- Rollback of migration 840: person.orcid back, empty, as it was (varchar(30), nullable).

BEGIN;

ALTER TABLE public.person ADD COLUMN IF NOT EXISTS orcid character varying(30);

COMMIT;
