-- Rollback of 012: the constraints as 002 made them. Refuses (and changes nothing) while
-- a row uses what 012 added: decide or withdraw those first.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM directory.review_item WHERE kind = 'Proposal' OR status = 'Parked')
       OR EXISTS (SELECT 1 FROM directory.run_item WHERE outcome IN ('Updated existing', 'Withdrawn')) THEN
        RAISE EXCEPTION 'Rollback 012: rows still use a Proposal, Parked, Updated existing or Withdrawn';
    END IF;
END $$;
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_proposal_check;
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_kind_check,
    ADD CONSTRAINT review_item_kind_check CHECK (kind IN ('New record', 'New value',
        'Possible duplicate', 'Category doubt', 'Hub proposal'));
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_status_check,
    ADD CONSTRAINT review_item_status_check CHECK (status IN ('Waiting', 'Approved', 'Rejected', 'Withdrawn'));
ALTER TABLE directory.run_item DROP CONSTRAINT run_item_outcome_check,
    ADD CONSTRAINT run_item_outcome_check CHECK (outcome IN ('Not saved', 'Saved',
        'Waiting in Review', 'Duplicate', 'Rejected'));
ALTER TABLE directory.run_item DROP CONSTRAINT run_item_check,
    ADD CONSTRAINT run_item_check CHECK ((outcome = 'Saved') = (saved_record_id IS NOT NULL));
COMMIT;
