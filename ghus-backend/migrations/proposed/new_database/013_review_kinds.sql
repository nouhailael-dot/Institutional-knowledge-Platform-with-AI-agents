-- New database, migration 013: what Review Results, the Data Feed and the agents still
-- need from review_item (9 Dec 2026; Nouhaila's open decisions 3 and 6, her
-- suggestions taken).
--   1. review_item.kind gains 'Proposal' (decision 3): what an agent proposes that is
--      neither a new record nor a new value - a link between two records, a hub
--      membership, a location that could not be placed, "please verify this
--      organization". What it proposes is in payload.proposal ('link', 'hub membership',
--      'location', 'verify'), with its details beside it.
--   2. review_item.status gains 'Parked': a person set the card aside without deciding
--      it (Park in Review). It stays on the page, counted apart, as today.
--   run_item.outcome's 'Updated existing' and 'Withdrawn' (decision 6) are not here:
--   migration 010 (run_item outcomes) added them, applied 9 Dec 2026.
-- Nothing is removed or renamed; every existing row stays valid. Applied after a fresh
-- backup, then recorded in directory.migration_ledger. Rollback: rollback/013_review_kinds.sql.
BEGIN;

-- Fails closed: the constraints are the ones 002 made, and 013 is not applied yet.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'review_item_kind_check'
                      AND conrelid = 'directory.review_item'::regclass)
       OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'review_item_status_check'
                      AND conrelid = 'directory.review_item'::regclass) THEN
        RAISE EXCEPTION '013: review_item does not have the constraints 002 made';
    END IF;
    IF pg_get_constraintdef((SELECT oid FROM pg_constraint WHERE conname = 'review_item_kind_check'
                              AND conrelid = 'directory.review_item'::regclass)) LIKE '%Proposal%' THEN
        RAISE EXCEPTION '013: already applied';
    END IF;
END $$;

-- 1 and 2. Review cards.
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_kind_check,
    ADD CONSTRAINT review_item_kind_check CHECK (kind IN ('New record', 'New value',
        'Possible duplicate', 'Category doubt', 'Hub proposal', 'Proposal'));
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_status_check,
    ADD CONSTRAINT review_item_status_check CHECK (status IN ('Waiting', 'Parked', 'Approved',
        'Rejected', 'Withdrawn'));
ALTER TABLE directory.review_item ADD CONSTRAINT review_item_proposal_check
    CHECK (kind <> 'Proposal' OR payload->>'proposal' IN ('link', 'hub membership', 'location', 'verify'));
COMMENT ON COLUMN directory.review_item.kind IS 'New record, New value, Possible duplicate, Category doubt, Hub proposal, or Proposal (a link, a hub membership, a location or "please verify": payload.proposal says which).';
COMMENT ON COLUMN directory.review_item.status IS 'Waiting, Parked (set aside by a person, not decided), Approved, Rejected, Withdrawn (its import was withdrawn).';

COMMIT;
