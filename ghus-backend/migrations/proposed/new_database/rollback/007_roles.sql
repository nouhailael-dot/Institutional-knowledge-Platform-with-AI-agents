-- Rollback of 007: removes the three roles (only possible while no account names one).
BEGIN;
DELETE FROM directory.role WHERE code IN ('admin', 'editor', 'viewer');
COMMIT;
