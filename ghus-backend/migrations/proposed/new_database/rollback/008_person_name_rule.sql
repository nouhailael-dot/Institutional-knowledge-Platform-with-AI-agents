-- Rollback of 008: puts back 004's two functions (people can then not be added or edited).
BEGIN;

CREATE OR REPLACE FUNCTION directory.sync_record() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    UPDATE directory.record
       SET name = NEW.name
     WHERE record_id = NEW.record_id
       AND (TG_OP = 'UPDATE' OR name IS DISTINCT FROM NEW.name);
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION directory.record_before_update() RETURNS trigger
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

COMMIT;
