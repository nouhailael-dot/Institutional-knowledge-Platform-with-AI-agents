-- New database, migration 008: the name rule of 004 works for people (8 Dec 2026).
-- 004 rule 5 keeps a record's name equal to its organization, event, person or hub
-- row's name, but read the column "name", which a person row does not have (it has
-- full_name): adding or editing any person failed with "record "new" has no field
-- "name"". Both functions now read full_name for a person and name for the others.
-- Nothing else changes. Rollback: rollback/008_person_name_rule.sql (puts 004's back).
BEGIN;

CREATE OR REPLACE FUNCTION directory.sync_record() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    new_name text := to_jsonb(NEW) ->> CASE TG_TABLE_NAME WHEN 'person' THEN 'full_name' ELSE 'name' END;
BEGIN
    UPDATE directory.record
       SET name = new_name
     WHERE record_id = NEW.record_id
       AND (TG_OP = 'UPDATE' OR name IS DISTINCT FROM new_name);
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
        EXECUTE format('SELECT %I FROM directory.%I WHERE record_id = $1',
                       CASE NEW.record_type WHEN 'person' THEN 'full_name' ELSE 'name' END,
                       NEW.record_type)
            INTO type_name USING NEW.record_id;
        IF type_name IS NOT NULL AND type_name IS DISTINCT FROM NEW.name THEN
            RAISE EXCEPTION 'The name of record % is changed on its % row, not on record', NEW.record_id, NEW.record_type;
        END IF;
    END IF;
    RETURN NEW;
END $$;

COMMIT;
