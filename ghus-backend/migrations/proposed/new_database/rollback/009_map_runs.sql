-- Rollback of 009: removes what 009 added (maps saved in these columns are lost).
BEGIN;
DROP INDEX IF EXISTS directory.run_item_card_idx;
ALTER TABLE directory.run_item DROP COLUMN card_key;
DROP INDEX IF EXISTS directory.usage_operation_idx;
ALTER TABLE directory.usage DROP COLUMN status, DROP COLUMN reserved_usd, DROP COLUMN stage,
    DROP COLUMN model, DROP COLUMN pricing, DROP COLUMN response, DROP COLUMN error,
    DROP COLUMN operation_key, DROP COLUMN finished_at;
DROP TABLE directory.run_cache;
DROP INDEX IF EXISTS directory.run_people_request_idx;
ALTER TABLE directory.run DROP COLUMN map_status, DROP COLUMN stage, DROP COLUMN attempt,
    DROP COLUMN cancelled, DROP COLUMN budget_usd, DROP COLUMN updated_at,
    DROP COLUMN parent_run_id, DROP COLUMN people_key, DROP COLUMN request_key;
COMMIT;
