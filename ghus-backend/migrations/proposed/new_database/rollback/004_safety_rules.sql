-- Rollback of 004: removes the safety rules (the tables and their data stay).
BEGIN;
DROP TRIGGER IF EXISTS app_user_touch ON directory.app_user;
DROP TRIGGER IF EXISTS request_touch ON directory.request;
DROP TRIGGER IF EXISTS record_before_update ON directory.record;
DROP TRIGGER IF EXISTS record_log ON directory.record;
DROP TRIGGER IF EXISTS record_guard_purge ON directory.record;
DROP TRIGGER IF EXISTS record_no_truncate ON directory.record;
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['organization', 'event', 'person', 'hub'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS %1$s_sync_record ON directory.%1$I', t);
        EXECUTE format('DROP TRIGGER IF EXISTS %1$s_log ON directory.%1$I', t);
        EXECUTE format('DROP TRIGGER IF EXISTS %1$s_guard_purge ON directory.%1$I', t);
        EXECUTE format('DROP TRIGGER IF EXISTS %1$s_no_truncate ON directory.%1$I', t);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['change_log', 'decision', 'audit'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS %1$s_append_only ON directory.%1$I', t);
        EXECUTE format('DROP TRIGGER IF EXISTS %1$s_no_truncate ON directory.%1$I', t);
    END LOOP;
END $$;
DROP FUNCTION IF EXISTS directory.touch_updated_at();
DROP FUNCTION IF EXISTS directory.record_before_update();
DROP FUNCTION IF EXISTS directory.sync_record();
DROP FUNCTION IF EXISTS directory.log_changes();
DROP FUNCTION IF EXISTS directory.guard_purge();
DROP FUNCTION IF EXISTS directory.refuse_truncate();
DROP FUNCTION IF EXISTS directory.refuse_history_change();
-- The links back (NOT VALID: history of records already removed is kept as it is).
ALTER TABLE directory.change_log ADD CONSTRAINT change_log_record_id_fkey
    FOREIGN KEY (record_id) REFERENCES directory.record (record_id) NOT VALID;
ALTER TABLE directory.decision ADD CONSTRAINT decision_record_id_fkey
    FOREIGN KEY (record_id) REFERENCES directory.record (record_id) NOT VALID;
ALTER TABLE directory.run_item ADD CONSTRAINT run_item_saved_record_id_fkey
    FOREIGN KEY (saved_record_id) REFERENCES directory.record (record_id) NOT VALID;
COMMIT;
