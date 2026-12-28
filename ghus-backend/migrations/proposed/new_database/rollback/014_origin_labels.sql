-- Rollback of 014: the origins as 001 made them. Refuses (and changes nothing) while a
-- record uses one of the two origins 014 added.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM directory.record WHERE origin IN ('Monitor and Update', 'Hub detection')) THEN
        RAISE EXCEPTION 'Rollback 014: records still have the origin Monitor and Update or Hub detection';
    END IF;
END $$;
ALTER TABLE directory.record DROP CONSTRAINT record_origin_check,
    ADD CONSTRAINT record_origin_check CHECK (origin IN ('Explore and Map', 'Data Feed',
        'Updating agent', 'Manual', 'Imported'));
COMMENT ON COLUMN directory.record.origin IS 'Where the record came from.';
COMMIT;
