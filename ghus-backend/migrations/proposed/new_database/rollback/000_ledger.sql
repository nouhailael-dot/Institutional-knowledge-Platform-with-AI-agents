-- Undoes new database migration 000. Only once every later migration is rolled back.
BEGIN;
DROP TABLE IF EXISTS directory.migration_ledger;
DROP SCHEMA IF EXISTS directory;
COMMIT;
