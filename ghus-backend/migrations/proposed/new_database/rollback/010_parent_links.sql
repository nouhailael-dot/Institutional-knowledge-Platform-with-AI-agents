-- Rollback of migration 010 (parent links): removes the links the rule made (a link a
-- person or an agent made stays), then the rule itself. Their change_log rows stay:
-- history is never changed.
BEGIN;
SET LOCAL directory.agent = 'Rollback 010 (parent links)';

DROP TRIGGER organization_parent_links ON directory.organization;
DROP TRIGGER record_parent_links ON directory.record;
DROP VIEW directory.parent_link_check;

DELETE FROM directory.relationship WHERE set_from_field IS NOT NULL;
ALTER TABLE directory.relationship DROP COLUMN set_from_field;

DROP FUNCTION directory.organization_parent_links();
DROP FUNCTION directory.record_parent_links();
DROP FUNCTION directory.relink_units_of(uuid, text[]);
DROP FUNCTION directory.link_from_fields(uuid);
DROP FUNCTION directory.organization_keys(text, text[]);
DROP FUNCTION directory.organizations_named(text);
DROP INDEX directory.organization_name_key_idx;
DROP FUNCTION directory.strip_acronym(text);
DROP FUNCTION directory.name_key(text);
COMMIT;
