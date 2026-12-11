-- New database, migration 014: two more origins for a record (11 Dec 2026, decided by the
-- platform owner, Ismail Sabbar).
--   'Monitor and Update'  a record a Monitor and Update request found (Find New Records),
--                         added after a person approved it in Review.
--   'Hub detection'       a hub the hub detection proposed from the organizations' places.
-- Until now both were written as 'Updating agent'. 'Updating agent' stays allowed for
-- rows already written that way; nothing is relabelled.
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/013_origin_labels.sql.
BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'record_origin_check'
                   AND conrelid = 'directory.record'::regclass) THEN
        RAISE EXCEPTION '014: directory.record has no record_origin_check (001 not applied?)';
    END IF;
    IF pg_get_constraintdef((SELECT oid FROM pg_constraint WHERE conname = 'record_origin_check'
                              AND conrelid = 'directory.record'::regclass)) LIKE '%Hub detection%' THEN
        RAISE EXCEPTION '014: already applied';
    END IF;
END $$;

ALTER TABLE directory.record DROP CONSTRAINT record_origin_check,
    ADD CONSTRAINT record_origin_check CHECK (origin IN ('Explore and Map', 'Data Feed',
        'Monitor and Update', 'Hub detection', 'Updating agent', 'Manual', 'Imported'));
COMMENT ON COLUMN directory.record.origin IS 'Where the record came from: Explore and Map, Data Feed, Monitor and Update (a request found it), Hub detection (a proposed hub), Updating agent (written before 014), Manual, Imported (the original mapping).';

COMMIT;
