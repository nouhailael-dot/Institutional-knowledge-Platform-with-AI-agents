-- New database, migration 010: two more ways a run's row can end (Data Feed, 9 Dec 2026).
--
--   Updated existing   the row matched a record already in the Directory and filled its
--                      empty fields; nothing was added. Import History counts these apart
--                      from the records an import added.
--   Withdrawn          the import was taken back by the person who sent it, before any of
--                      its records reached the Directory. Not a rejection: nobody judged it.
--
-- A row Saved or Updated existing names its record (saved_record_id); no other row does.
-- Nothing is removed or renamed. Rollback: rollback/010_run_item_outcomes.sql.
BEGIN;

ALTER TABLE directory.run_item DROP CONSTRAINT run_item_outcome_check;
ALTER TABLE directory.run_item ADD CONSTRAINT run_item_outcome_check
    CHECK (outcome IN ('Not saved', 'Saved', 'Updated existing', 'Waiting in Review',
                       'Duplicate', 'Rejected', 'Withdrawn'));

ALTER TABLE directory.run_item DROP CONSTRAINT run_item_check;
ALTER TABLE directory.run_item ADD CONSTRAINT run_item_check
    CHECK ((outcome IN ('Saved', 'Updated existing')) = (saved_record_id IS NOT NULL));

COMMENT ON COLUMN directory.run_item.outcome IS 'What happened to the row: Not saved, Saved (a new record), Updated existing (a record already in the Directory filled), Waiting in Review, Duplicate, Rejected, Withdrawn (the import was taken back).';

COMMIT;
