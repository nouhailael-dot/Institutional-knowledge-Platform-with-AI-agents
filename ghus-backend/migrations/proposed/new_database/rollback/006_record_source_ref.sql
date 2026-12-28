-- Rollback of 006: removes record.source_ref.
BEGIN;
ALTER TABLE directory.record DROP COLUMN source_ref;
COMMIT;
