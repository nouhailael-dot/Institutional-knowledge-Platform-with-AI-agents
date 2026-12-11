-- Rollback of 010. Refused while any row is Updated existing or Withdrawn: those rows
-- would have no allowed outcome. Change them first (Updated existing -> Saved,
-- Withdrawn -> Rejected with a note), then run this.
BEGIN;

ALTER TABLE directory.run_item DROP CONSTRAINT run_item_check;
ALTER TABLE directory.run_item ADD CONSTRAINT run_item_check
    CHECK ((outcome = 'Saved') = (saved_record_id IS NOT NULL));

ALTER TABLE directory.run_item DROP CONSTRAINT run_item_outcome_check;
ALTER TABLE directory.run_item ADD CONSTRAINT run_item_outcome_check
    CHECK (outcome IN ('Not saved', 'Saved', 'Waiting in Review', 'Duplicate', 'Rejected'));

COMMENT ON COLUMN directory.run_item.outcome IS NULL;

COMMIT;
