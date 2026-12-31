-- Rollback of 020: history can never be changed again, and a Review card is linked to its
-- record again (cards about records already removed for good stay as they are: NOT VALID).
-- What was blanked for a removed person cannot come back.
BEGIN;

DO $$
BEGIN
    IF to_regprocedure('directory.person_being_erased(uuid)') IS NULL THEN
        RAISE EXCEPTION 'Rollback 020: 020 is not applied';
    END IF;
END $$;

CREATE OR REPLACE FUNCTION directory.refuse_history_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    RAISE EXCEPTION 'directory.% is history: rows can be added, not changed or removed', TG_TABLE_NAME;
END $$;
COMMENT ON FUNCTION directory.refuse_history_change() IS NULL;
DROP FUNCTION directory.person_being_erased(uuid);

ALTER TABLE directory.review_item ADD CONSTRAINT review_item_record_id_fkey
    FOREIGN KEY (record_id) REFERENCES directory.record (record_id) NOT VALID;
ALTER TABLE directory.review_item ADD CONSTRAINT review_item_other_record_id_fkey
    FOREIGN KEY (other_record_id) REFERENCES directory.record (record_id) NOT VALID;
COMMENT ON COLUMN directory.review_item.record_id IS NULL;
COMMENT ON COLUMN directory.review_item.other_record_id IS NULL;

COMMIT;
