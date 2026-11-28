-- Ledger row for 830. Run right after the migration succeeds. The checksum is the
-- SHA-256 of the committed migration file (LF line endings).

BEGIN;

INSERT INTO public.architecture_v2_migration_ledger (migration_id, source_path, source_sha256)
VALUES ('830', 'migrations/proposed/deferred/830_remove_strategic_tables.sql', 'd011f086da89895455dd37943920c0526aa8d9178b40c00fc34c7faec535e205')
ON CONFLICT (migration_id) DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '830' AND source_sha256 = 'd011f086da89895455dd37943920c0526aa8d9178b40c00fc34c7faec535e205') THEN
        RAISE EXCEPTION 'ledger: the 830 row with this checksum is missing';
    END IF;
END $$;

COMMIT;
