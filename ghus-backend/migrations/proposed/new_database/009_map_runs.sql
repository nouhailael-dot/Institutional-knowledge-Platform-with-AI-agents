-- New database, migration 009: Explore and Map's maps in request / run / run_item
-- (decided 8 Dec 2026, option A: the whole map store moves here from the local SQLite
-- file, which Render empties on every deploy).
--
--   request   one per map: what was asked (title, owner, budget); scope keeps the
--             description as typed and the map type.
--   run       the map itself (people searches are runs linked to their map):
--             map_status   the map's own 12 states; status stays the plain 5
--             stage, attempt, cancelled, budget_usd, updated_at   as the map store kept them
--             parent_run_id, people_key, request_key   a people search and its map
--             state        result, conversation, plan, uploaded text (jsonb)
--   run_cache work saved during a map, so stopped research resumes without paying twice
--   usage     each paid call, with the money held before it runs (reserved_usd) and
--             whether it was settled (status), so a map never spends past its budget
--             and an operation is never paid twice (operation_key)
--   run_item  card_key: which card a row is, so the cards are kept in step with the map
--
-- Nothing is removed or renamed. Rollback: rollback/009_map_runs.sql.
BEGIN;

ALTER TABLE directory.run
    ADD COLUMN map_status text CHECK (map_status IN ('draft', 'awaiting_reply', 'ready',
        'planning', 'running', 'verifying', 'done', 'cancelled', 'budget_stopped', 'error',
        'interrupted', 'cost_unknown')),
    ADD COLUMN stage text,
    ADD COLUMN attempt integer NOT NULL DEFAULT 0,
    ADD COLUMN cancelled boolean NOT NULL DEFAULT false,
    ADD COLUMN budget_usd numeric(10,6) CHECK (budget_usd IS NULL OR budget_usd > 0),
    ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now(),
    ADD COLUMN parent_run_id uuid REFERENCES directory.run (run_id),
    ADD COLUMN people_key text,
    ADD COLUMN request_key text;
CREATE UNIQUE INDEX run_people_request_idx ON directory.run (parent_run_id, request_key)
    WHERE parent_run_id IS NOT NULL;
COMMENT ON COLUMN directory.run.map_status IS 'Explore and Map: the map''s own state (draft, planning, running, done, budget_stopped...). status keeps the plain five.';
COMMENT ON COLUMN directory.run.budget_usd IS 'Explore and Map: the most the map may spend ($2, or $3 once approved).';
COMMENT ON COLUMN directory.run.parent_run_id IS 'A people search: the map it was started from.';

CREATE TABLE directory.run_cache (
    run_id uuid NOT NULL REFERENCES directory.run (run_id),
    key text NOT NULL,
    value jsonb NOT NULL,
    PRIMARY KEY (run_id, key)
);
COMMENT ON TABLE directory.run_cache IS 'Work saved during a run (the workflow, finished steps), so stopped research resumes without paying again.';

ALTER TABLE directory.usage
    ADD COLUMN status text CHECK (status IN ('pending', 'complete', 'unknown')),
    ADD COLUMN reserved_usd numeric(10,6) CHECK (reserved_usd IS NULL OR reserved_usd > 0),
    ADD COLUMN stage text,
    ADD COLUMN model text,
    ADD COLUMN pricing jsonb,
    ADD COLUMN response jsonb,
    ADD COLUMN error text,
    ADD COLUMN operation_key text,
    ADD COLUMN finished_at timestamptz;
CREATE UNIQUE INDEX usage_operation_idx ON directory.usage (run_id, operation_key)
    WHERE operation_key IS NOT NULL;
COMMENT ON COLUMN directory.usage.reserved_usd IS 'Money held before a paid call runs; the call''s cost replaces it once settled.';
COMMENT ON COLUMN directory.usage.status IS 'pending (held, not answered yet), complete (cost known), unknown (cut off before its cost was recorded).';

ALTER TABLE directory.run_item ADD COLUMN card_key text;
CREATE UNIQUE INDEX run_item_card_idx ON directory.run_item (run_id, card_key) WHERE card_key IS NOT NULL;
COMMENT ON COLUMN directory.run_item.card_key IS 'Which card of the map this row is (type, name, website), to keep the rows in step with the map.';

COMMIT;
