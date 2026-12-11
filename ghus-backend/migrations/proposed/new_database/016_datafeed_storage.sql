-- New database, migration 016: the private Storage bucket that keeps each Data Feed
-- import's original file (11 Dec 2026, decision 7, decided by the platform owner,
-- Ismail Sabbar). A hosted server's disk is emptied on every deploy, so Import History
-- could no longer offer the file; src/datafeed/originals.py puts it here, under the
-- name the import's source records (source.file_path, "datafeed/<run>__<file>").
-- Private: only the server reads and writes it, with the project's service_role key
-- (DATAFEED_STORAGE_URL / DATAFEED_STORAGE_KEY / DATAFEED_STORAGE_BUCKET). Files up to
-- 5 MB, the Data Feed's own limit (src/datafeed/parse.py MAX_BYTES).
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/015_datafeed_storage.sql.
BEGIN;

DO $$
BEGIN
    IF to_regclass('storage.buckets') IS NULL THEN
        RAISE EXCEPTION '016: this database has no Supabase Storage (storage.buckets)';
    END IF;
    IF EXISTS (SELECT 1 FROM storage.buckets WHERE id = 'datafeed-originals') THEN
        RAISE EXCEPTION '016: already applied (the bucket datafeed-originals exists)';
    END IF;
END $$;

INSERT INTO storage.buckets (id, name, public, file_size_limit)
VALUES ('datafeed-originals', 'datafeed-originals', false, 5242880);

COMMIT;
