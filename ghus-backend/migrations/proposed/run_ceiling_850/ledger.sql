-- Ledger row for 850. Run right after the migration succeeds. The checksum is the
-- SHA-256 of the committed migration file (LF line endings).

BEGIN;

INSERT INTO public.architecture_v2_migration_ledger (migration_id, source_path, source_sha256)
VALUES ('850', 'migrations/proposed/deferred/850_raise_request_run_ceiling.sql', '136490dff8cf86c2aeeabb697ef3db59d2cc46d41a4664f98beea69981b2c424')
ON CONFLICT (migration_id) DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '850' AND source_sha256 = '136490dff8cf86c2aeeabb697ef3db59d2cc46d41a4664f98beea69981b2c424') THEN
        RAISE EXCEPTION 'ledger: the 850 row with this checksum is missing';
    END IF;
END $$;

COMMIT;
