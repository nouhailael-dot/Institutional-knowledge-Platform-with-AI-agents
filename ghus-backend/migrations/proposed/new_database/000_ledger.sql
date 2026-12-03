-- New database, migration 000: the migration ledger (AGENTS.md rule 2).
-- Every migration applied to the new database gets one row here.
-- Rollback: rollback/000_ledger.sql.
BEGIN;
CREATE SCHEMA IF NOT EXISTS directory;
COMMENT ON SCHEMA directory IS 'COMPASS new database (design: docs/DATABASE_NEW_DESIGN.md).';
CREATE TABLE directory.migration_ledger (
    migration_id text PRIMARY KEY,
    source_path text NOT NULL,
    source_sha256 text NOT NULL,
    applied_by text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE directory.migration_ledger IS 'One row per migration applied to the new database: its file, the file''s SHA-256, who applied it and when.';
COMMIT;
