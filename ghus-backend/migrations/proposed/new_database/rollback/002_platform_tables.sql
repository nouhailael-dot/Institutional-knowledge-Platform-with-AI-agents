-- Undoes new database migration 002: removes the 21 platform tables and the record
-- tables' links to them. Leaves migration 001's tables (record, organization, event,
-- person) as they were before 002.
BEGIN;
ALTER TABLE directory.organization
    DROP CONSTRAINT IF EXISTS organization_category_fkey,
    DROP CONSTRAINT IF EXISTS organization_category_category_type_fkey,
    DROP CONSTRAINT IF EXISTS organization_primary_sector_fkey,
    DROP CONSTRAINT IF EXISTS organization_state_fkey,
    DROP CONSTRAINT IF EXISTS organization_city_id_fkey;
ALTER TABLE directory.event
    DROP CONSTRAINT IF EXISTS event_state_fkey,
    DROP CONSTRAINT IF EXISTS event_city_id_fkey;
ALTER TABLE directory.person
    DROP CONSTRAINT IF EXISTS person_state_fkey,
    DROP CONSTRAINT IF EXISTS person_city_id_fkey;
ALTER TABLE directory.record
    DROP CONSTRAINT IF EXISTS record_owner_user_id_fkey,
    DROP CONSTRAINT IF EXISTS record_created_by_fkey,
    DROP CONSTRAINT IF EXISTS record_deleted_by_fkey;
DROP INDEX IF EXISTS directory.organization_city_idx;
DROP INDEX IF EXISTS directory.event_city_idx;
DROP INDEX IF EXISTS directory.person_city_idx;
DROP TABLE IF EXISTS directory.search_doc, directory.decision, directory.review_item,
    directory.change_log, directory.relationship, directory.record_source, directory.source,
    directory.usage, directory.run_item, directory.run, directory.request, directory.audit,
    directory.notification, directory.app_user, directory.role, directory.us_city,
    directory.state, directory.category_type, directory.category, directory.sector,
    directory.hub;
COMMIT;
