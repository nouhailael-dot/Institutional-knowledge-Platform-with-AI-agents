-- New database, migration 015: GHUS Notes for people and events too (11 Dec 2026, decided
-- by the platform owner, Ismail Sabbar). Until now only an organization had GHUS Notes;
-- an event had only its four event notes (Attended, Who attended, Presented, Recommend),
-- which stay as they are.
-- Written by people only, never by an agent (the writer refuses it: writer/agent.py).
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/014_ghus_notes_people_events.sql.
BEGIN;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'directory'
               AND table_name IN ('person', 'event') AND column_name = 'ghus_notes') THEN
        RAISE EXCEPTION '015: already applied';
    END IF;
END $$;

ALTER TABLE directory.person ADD COLUMN ghus_notes text;
ALTER TABLE directory.event ADD COLUMN ghus_notes text;
COMMENT ON COLUMN directory.person.ghus_notes IS 'GHUS Notes: GHUS''s own notes on the person: meetings, contacts, introductions, decisions and links to reports. Written by people only; never filled by the AI.';
COMMENT ON COLUMN directory.event.ghus_notes IS 'GHUS Notes: GHUS''s own notes on the event, beside Attended, Who attended, Presented and Recommend: what was learned, who was met, follow-ups. Written by people only; never filled by the AI.';

COMMIT;
