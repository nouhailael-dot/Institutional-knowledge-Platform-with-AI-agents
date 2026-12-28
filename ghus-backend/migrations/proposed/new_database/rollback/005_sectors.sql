-- Rollback of 005: empties the sector list.
BEGIN;
DELETE FROM directory.sector;
COMMIT;
