-- Ledger row for 860. Run right after the migration succeeds. The checksum is the
-- SHA-256 of the committed migration file (LF line endings).

BEGIN;

INSERT INTO public.architecture_v2_migration_ledger (migration_id, source_path, source_sha256)
VALUES ('860', 'migrations/proposed/deferred/860_drop_duplicate_box_columns.sql', '283cc3628f9a2e17f83d3f4c0d366e53ced758eca7fbab004bf60a9ee94ed594')
ON CONFLICT (migration_id) DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '860' AND source_sha256 = '283cc3628f9a2e17f83d3f4c0d366e53ced758eca7fbab004bf60a9ee94ed594') THEN
        RAISE EXCEPTION 'ledger: the 860 row with this checksum is missing';
    END IF;
END $$;

COMMIT;
