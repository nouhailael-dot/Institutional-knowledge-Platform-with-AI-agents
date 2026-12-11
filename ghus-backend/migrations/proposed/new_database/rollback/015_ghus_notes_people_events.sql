-- Rollback of 015. Refuses (and changes nothing) while a person or an event has GHUS
-- Notes: copy them elsewhere first, they would be lost.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM directory.person WHERE ghus_notes IS NOT NULL)
       OR EXISTS (SELECT 1 FROM directory.event WHERE ghus_notes IS NOT NULL) THEN
        RAISE EXCEPTION 'Rollback 015: people or events still have GHUS Notes';
    END IF;
END $$;
ALTER TABLE directory.person DROP COLUMN ghus_notes;
ALTER TABLE directory.event DROP COLUMN ghus_notes;
COMMIT;
