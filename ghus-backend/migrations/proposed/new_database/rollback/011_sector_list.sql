-- Rollback of 011: the sector list as 005 left it. Refuses (and changes nothing) while a
-- record uses Chemistry or Finance & Investment: move those records first.
-- The renames are undone while the rename trigger still exists, so every list follows.
BEGIN;
SET LOCAL directory.agent = 'Rollback of migration 011 (sector list)';
DELETE FROM directory.sector WHERE code IN ('CHEMISTRY', 'FINANCE');
UPDATE directory.sector SET name = 'Energy Transition' WHERE code = 'ENERGY';
UPDATE directory.sector SET name = 'Healthcare' WHERE code = 'HEALTH';
UPDATE directory.sector SET name = 'Artificial Intelligence' WHERE code = 'AI';
UPDATE directory.sector SET description = NULL;
DROP TRIGGER sector_guard_in_use ON directory.sector;
DROP TRIGGER sector_rename_follow ON directory.sector;
DROP TRIGGER organization_sector_lists ON directory.organization;
DROP TRIGGER event_sector_lists ON directory.event;
DROP TRIGGER person_sector_lists ON directory.person;
DROP TRIGGER hub_sector_lists ON directory.hub;
DROP FUNCTION directory.guard_sector_in_use();
DROP FUNCTION directory.check_sector_lists();
DROP FUNCTION directory.sector_rename_follow();
COMMENT ON COLUMN directory.sector.description IS NULL;
COMMENT ON COLUMN directory.sector.created_at IS NULL;
ALTER TABLE directory.sector
    DROP COLUMN examples_included,
    DROP COLUMN belongs_elsewhere,
    DROP COLUMN status,
    DROP COLUMN created_from,
    DROP COLUMN is_priority;
COMMIT;
