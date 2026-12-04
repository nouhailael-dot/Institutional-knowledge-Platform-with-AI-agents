-- New database, migration 006: which map, import or Review item brought each record
-- (decided 4 Dec 2026), as record_owner.source_ref does in the old database. Written
-- "kind:id": map:<map id>, datafeed:<import id>, review:<Review item id>. Empty for a
-- record entered by hand or copied in. Once maps move into request/run/run_item, the
-- same answer also comes from run_item.saved_record_id.
-- Rollback: rollback/006_record_source_ref.sql.
BEGIN;
ALTER TABLE directory.record ADD COLUMN source_ref text
    CHECK (source_ref IS NULL OR source_ref ~ '^[a-z_]+:.+');
CREATE INDEX record_source_ref_idx ON directory.record (source_ref) WHERE source_ref IS NOT NULL;
COMMENT ON COLUMN directory.record.source_ref IS 'What brought the record in, as kind:id - map:<map id>, datafeed:<import id>, review:<Review item id>. Empty for records entered by hand or copied in.';
COMMIT;
