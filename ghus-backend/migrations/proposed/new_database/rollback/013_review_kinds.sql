-- Rollback of 013: review_item's constraints as 002 made them (run_item's outcomes
-- belong to 010 and stay). Refuses (and changes nothing) while
-- a row uses what 013 added: decide or withdraw those first.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM directory.review_item WHERE kind = 'Proposal' OR status = 'Parked') THEN
        RAISE EXCEPTION 'Rollback 013: rows still use a Proposal or Parked';
    END IF;
END $$;
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_proposal_check;
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_kind_check,
    ADD CONSTRAINT review_item_kind_check CHECK (kind IN ('New record', 'New value',
        'Possible duplicate', 'Category doubt', 'Hub proposal'));
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_status_check,
    ADD CONSTRAINT review_item_status_check CHECK (status IN ('Waiting', 'Approved', 'Rejected', 'Withdrawn'));
COMMIT;
