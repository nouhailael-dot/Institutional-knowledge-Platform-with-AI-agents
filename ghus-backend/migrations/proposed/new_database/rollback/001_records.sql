-- Undoes new database migration 001: removes the record tables of the new schema.
-- Touches nothing outside the "directory" schema.
BEGIN;
DROP TABLE IF EXISTS directory.person;
DROP TABLE IF EXISTS directory.event;
DROP TABLE IF EXISTS directory.organization;
DROP TABLE IF EXISTS directory.record;
COMMIT;
