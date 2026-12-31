-- New database, migration 020: what removing a deleted record for good needs (31 Dec 2026).
--
-- GHUS policy (17 Nov 2026): a deleted record is hidden at once, restorable for 30 days, then
-- removed for good by a scheduled job; the minimum history is kept and a person's personal
-- data is not. The job is writer/purge.py. Two rules stood in its way:
--
--   1. A Review card about a record is linked to it, and a decided card cannot be removed (its
--      decision is history). As 004 did for change_log, decision and run_item, the card keeps
--      the record's id without the link.
--   2. History can never be changed, so the copy taken when a person was deleted would have
--      kept their name, email and phone for ever. For a person already removed for good, and
--      only then, the values of their history may be blanked: who did what and when stays.
--      Nothing else about a row can change, and no row can be removed.
--
-- No record is touched. Rollback: rollback/020_remove_deleted_records.sql.
BEGIN;

DO $$
BEGIN
    IF to_regprocedure('directory.person_being_erased(uuid)') IS NOT NULL THEN
        RAISE EXCEPTION '020: already applied';
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 1. A Review card outlives the record it was about
-- ---------------------------------------------------------------------------
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_record_id_fkey;
ALTER TABLE directory.review_item DROP CONSTRAINT review_item_other_record_id_fkey;
COMMENT ON COLUMN directory.review_item.record_id IS 'The record the card is about. Kept after the record is removed for good (no link to record, 020).';
COMMENT ON COLUMN directory.review_item.other_record_id IS 'The other record of a possible duplicate or a proposal. Kept after that record is removed for good (no link to record, 020).';

-- ---------------------------------------------------------------------------
-- 2. The one change history allows
-- ---------------------------------------------------------------------------
CREATE FUNCTION directory.person_being_erased(the_record uuid) RETURNS boolean
LANGUAGE sql STABLE SET search_path = '' AS $$
    SELECT the_record IS NOT NULL
       -- the job names the person for its own transaction (SET LOCAL directory.erasing_person)
       AND the_record::text = nullif(pg_catalog.current_setting('directory.erasing_person', true), '')
       -- their record is gone already, which guard_purge (004) allows only after the 30 days
       AND NOT EXISTS (SELECT 1 FROM directory.record r WHERE r.record_id = the_record)
       -- and it was a person: an organization's history is never blanked
       AND EXISTS (SELECT 1 FROM directory.decision d
                    WHERE d.record_id = the_record AND d.action = 'Delete'
                      AND 'person' IN (d.snapshot->'record'->>'record_type', d.snapshot->>'record_type'))
$$;
COMMENT ON FUNCTION directory.person_being_erased(uuid) IS 'True only while the scheduled job removes this person for good (020): then the values of their history may be blanked.';

CREATE OR REPLACE FUNCTION directory.refuse_history_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    before jsonb;
    after jsonb;
    personal text[];
BEGIN
    IF TG_OP = 'UPDATE' AND TG_LEVEL = 'ROW' AND TG_TABLE_NAME IN ('change_log', 'decision') THEN
        IF directory.person_being_erased(OLD.record_id) THEN
            before := to_jsonb(OLD);
            after := to_jsonb(NEW);
            personal := CASE TG_TABLE_NAME WHEN 'change_log' THEN ARRAY['old_value', 'new_value', 'source_id']
                                           ELSE ARRAY['snapshot', 'reason', 'notes'] END;
            IF after - personal = before - personal
               AND after->>'old_value' IS NULL AND after->>'new_value' IS NULL AND after->>'source_id' IS NULL
               AND after->>'reason' IS NULL AND after->>'notes' IS NULL
               AND (after->>'snapshot' IS NULL
                    OR after->'snapshot' = '{"erased": true, "record_type": "person"}'::jsonb) THEN
                RETURN NEW;
            END IF;
        END IF;
    END IF;
    RAISE EXCEPTION 'directory.% is history: rows can be added, not changed or removed', TG_TABLE_NAME;
END $$;
COMMENT ON FUNCTION directory.refuse_history_change() IS 'History is added to, never changed (004). One exception (020): the personal values in the history of a person removed for good are blanked by the job that removes them.';

COMMIT;
