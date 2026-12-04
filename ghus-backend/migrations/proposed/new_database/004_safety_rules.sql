-- New database, migration 004: safety rules (triggers). They hold whatever code writes
-- to the tables: the platform, a script, or an edit in the Supabase dashboard.
--
--   1. updated_at stays current (record, app_user, request); a change to an
--      organization, event, person or hub row also updates its record.
--   2. Every change to a record's data is written to change_log, field by field.
--      Who made it comes from two settings the writer sets for its transaction:
--          SET LOCAL directory.user_id = '<app_user id>';   -- a person
--          SET LOCAL directory.agent   = 'Updating agent';  -- an agent or script
--      plus, when known, directory.run_id and directory.source_id. A change with
--      neither is still logged, as "Direct database edit (<database user>)".
--      New rows are not logged (record.created_at and created_by say who made them).
--   3. A record can be removed for good only once it is deleted and its purge_after
--      date has passed. Restoring a record clears purge_after.
--   4. change_log, decision and audit can be added to, never changed or removed.
--   5. A record's name is the name of its organization, event, person or hub row:
--      changing that row's name changes the record's; the record's name cannot be
--      changed on its own.
--   6. A record's history outlives it (decided 4 Dec 2026): change_log, decision and
--      run_item keep the id of a record removed for good, so who changed, deleted and
--      saved what stays known (as deleted_record does in the old database). The
--      decision "Delete" holds the copy of the record taken at deletion; the removal
--      itself is written to audit by the code that removes it.
--
-- Rollback: rollback/004_safety_rules.sql.

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. updated_at
-- ---------------------------------------------------------------------------
CREATE FUNCTION directory.touch_updated_at() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    NEW.updated_at := now();
    RETURN NEW;
END $$;

CREATE TRIGGER app_user_touch BEFORE UPDATE ON directory.app_user
    FOR EACH ROW EXECUTE FUNCTION directory.touch_updated_at();
CREATE TRIGGER request_touch BEFORE UPDATE ON directory.request
    FOR EACH ROW EXECUTE FUNCTION directory.touch_updated_at();

-- The record's own checks before an update: updated_at, restore, name (rule 5).
CREATE FUNCTION directory.record_before_update() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    type_name text;
BEGIN
    NEW.updated_at := now();
    IF OLD.deleted_at IS NOT NULL AND NEW.deleted_at IS NULL THEN
        NEW.purge_after := NULL;                       -- restored: nothing to purge
    END IF;
    IF NEW.name IS DISTINCT FROM OLD.name THEN
        EXECUTE format('SELECT name FROM directory.%I WHERE record_id = $1', NEW.record_type)
            INTO type_name USING NEW.record_id;
        IF type_name IS NOT NULL AND type_name IS DISTINCT FROM NEW.name THEN
            RAISE EXCEPTION 'The name of record % is changed on its % row, not on record', NEW.record_id, NEW.record_type;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER record_before_update BEFORE UPDATE ON directory.record
    FOR EACH ROW EXECUTE FUNCTION directory.record_before_update();

-- After a change to an organization, event, person or hub row: its record gets the
-- same name and a new updated_at.
CREATE FUNCTION directory.sync_record() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    UPDATE directory.record
       SET name = NEW.name
     WHERE record_id = NEW.record_id
       AND (TG_OP = 'UPDATE' OR name IS DISTINCT FROM NEW.name);
    RETURN NULL;
END $$;

-- ---------------------------------------------------------------------------
-- 2. change_log
-- ---------------------------------------------------------------------------
CREATE FUNCTION directory.log_changes() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    old_row jsonb := to_jsonb(OLD);
    new_row jsonb := to_jsonb(NEW);
    skip text[] := TG_ARGV::text[];
    field text;
    by_user uuid := nullif(current_setting('directory.user_id', true), '')::uuid;
    by_agent text := nullif(current_setting('directory.agent', true), '');
    in_run uuid := nullif(current_setting('directory.run_id', true), '')::uuid;
    from_source uuid := nullif(current_setting('directory.source_id', true), '')::uuid;
BEGIN
    IF by_user IS NOT NULL THEN
        by_agent := NULL;                              -- a person's action, even through an agent
    ELSIF by_agent IS NULL THEN
        by_agent := 'Direct database edit (' || session_user || ')';
    END IF;
    FOR field IN SELECT jsonb_object_keys(new_row) LOOP
        CONTINUE WHEN field = ANY (skip);
        CONTINUE WHEN old_row -> field IS NOT DISTINCT FROM new_row -> field;
        INSERT INTO directory.change_log
            (record_id, field_name, old_value, new_value,
             changed_by_user_id, changed_by_agent, run_id, source_id)
        VALUES
            (NEW.record_id, field, old_row -> field, new_row -> field,
             by_user, by_agent, in_run, from_source);
    END LOOP;
    RETURN NULL;
END $$;

-- On record: status, owner, deletion, merge... (the name is logged on the type row).
CREATE TRIGGER record_log AFTER UPDATE ON directory.record
    FOR EACH ROW EXECUTE FUNCTION directory.log_changes('updated_at', 'name');

-- ---------------------------------------------------------------------------
-- 3. Removing a record for good
-- ---------------------------------------------------------------------------
CREATE FUNCTION directory.guard_purge() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    r directory.record;
BEGIN
    SELECT * INTO r FROM directory.record WHERE record_id = OLD.record_id;
    IF r.record_id IS NOT NULL
       AND (r.deleted_at IS NULL OR r.purge_after IS NULL OR r.purge_after > now()) THEN
        RAISE EXCEPTION 'Record % can be removed for good only after it is deleted and its purge_after date has passed (deleted: %, purge after: %)',
            OLD.record_id, r.deleted_at, r.purge_after;
    END IF;
    RETURN OLD;
END $$;

CREATE FUNCTION directory.refuse_truncate() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    RAISE EXCEPTION 'directory.% cannot be emptied with TRUNCATE', TG_TABLE_NAME;
END $$;

CREATE TRIGGER record_guard_purge BEFORE DELETE ON directory.record
    FOR EACH ROW EXECUTE FUNCTION directory.guard_purge();
CREATE TRIGGER record_no_truncate BEFORE TRUNCATE ON directory.record
    FOR EACH STATEMENT EXECUTE FUNCTION directory.refuse_truncate();

-- The same three rules (name and updated_at, change_log, purge) on each record type.
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['organization', 'event', 'person', 'hub'] LOOP
        EXECUTE format('CREATE TRIGGER %1$s_sync_record AFTER INSERT OR UPDATE ON directory.%1$I
            FOR EACH ROW EXECUTE FUNCTION directory.sync_record()', t);
        EXECUTE format('CREATE TRIGGER %1$s_log AFTER UPDATE ON directory.%1$I
            FOR EACH ROW EXECUTE FUNCTION directory.log_changes(''record_id'', ''record_type'')', t);
        EXECUTE format('CREATE TRIGGER %1$s_guard_purge BEFORE DELETE ON directory.%1$I
            FOR EACH ROW EXECUTE FUNCTION directory.guard_purge()', t);
        EXECUTE format('CREATE TRIGGER %1$s_no_truncate BEFORE TRUNCATE ON directory.%1$I
            FOR EACH STATEMENT EXECUTE FUNCTION directory.refuse_truncate()', t);
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- 4. History is added to, never changed
-- ---------------------------------------------------------------------------
CREATE FUNCTION directory.refuse_history_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    RAISE EXCEPTION 'directory.% is history: rows can be added, not changed or removed', TG_TABLE_NAME;
END $$;

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['change_log', 'decision', 'audit'] LOOP
        EXECUTE format('CREATE TRIGGER %1$s_append_only BEFORE UPDATE OR DELETE ON directory.%1$I
            FOR EACH ROW EXECUTE FUNCTION directory.refuse_history_change()', t);
        EXECUTE format('CREATE TRIGGER %1$s_no_truncate BEFORE TRUNCATE ON directory.%1$I
            FOR EACH STATEMENT EXECUTE FUNCTION directory.refuse_history_change()', t);
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------
-- 6. History outlives the record: these three keep the id without the link.
-- ---------------------------------------------------------------------------
ALTER TABLE directory.change_log DROP CONSTRAINT change_log_record_id_fkey;
ALTER TABLE directory.decision DROP CONSTRAINT decision_record_id_fkey;
ALTER TABLE directory.run_item DROP CONSTRAINT run_item_saved_record_id_fkey;
COMMENT ON COLUMN directory.change_log.record_id IS 'The record changed. Kept after the record is removed for good (no link to record, 004).';
COMMENT ON COLUMN directory.decision.record_id IS 'The record decided on. Kept after the record is removed for good (no link to record, 004).';
COMMENT ON COLUMN directory.run_item.saved_record_id IS 'The record this result was saved as. Kept after the record is removed for good (no link to record, 004).';

COMMENT ON FUNCTION directory.log_changes() IS 'Writes one change_log row per changed field. Who: SET LOCAL directory.user_id (a person) or directory.agent (an agent or script); also directory.run_id and directory.source_id when known.';

COMMIT;
