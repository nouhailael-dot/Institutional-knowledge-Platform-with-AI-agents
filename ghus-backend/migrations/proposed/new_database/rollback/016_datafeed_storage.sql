-- Rollback of 016. Refuses (and changes nothing) while the bucket holds a file: an
-- import's original would be lost. Empty it from the Supabase dashboard first.
BEGIN;
DO $$
BEGIN
    IF to_regclass('storage.objects') IS NOT NULL
       AND EXISTS (SELECT 1 FROM storage.objects WHERE bucket_id = 'datafeed-originals') THEN
        RAISE EXCEPTION 'Rollback 016: the bucket datafeed-originals still holds files';
    END IF;
END $$;
DELETE FROM storage.buckets WHERE id = 'datafeed-originals';
COMMIT;
