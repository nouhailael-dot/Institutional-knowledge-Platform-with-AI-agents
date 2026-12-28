-- Ledger row for 870. Run right after the migration succeeds. The checksum is the
-- SHA-256 of the committed migration file (LF line endings).

BEGIN;

INSERT INTO public.architecture_v2_migration_ledger (migration_id, source_path, source_sha256)
VALUES ('870', 'migrations/proposed/deferred/870_actor_several_primary_sectors.sql', '2c7152cdbc35ef26e0738a8b3911648ad83cf77a1e35e6e5b6b235efcb686d16')
ON CONFLICT (migration_id) DO NOTHING;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.architecture_v2_migration_ledger
                    WHERE migration_id = '870' AND source_sha256 = '2c7152cdbc35ef26e0738a8b3911648ad83cf77a1e35e6e5b6b235efcb686d16') THEN
        RAISE EXCEPTION 'ledger: the 870 row with this checksum is missing';
    END IF;
END $$;

COMMIT;
