-- New database, migration 017: Washington DC is a city, not a state (14 Dec 2026, decided
-- by the platform owner, Ismail Sabbar). The state list is the 50 states only; no US
-- territory is in it either.
--   1. DC leaves directory.state. Its one city stays in directory.us_city as
--      "Washington, DC", the only city with no state (a check keeps it the only one).
--   2. A record written with the state DC, or with no state and the city written as
--      Washington DC / Washington, D.C. / District of Columbia, is saved with no state, the
--      city "Washington, DC" (linked to that city) and, for an organization, the region
--      Mid-Atlantic. This is done by the database, so every writer (Review, the Directory,
--      the Data Feed, maps, the agents) saves it the same way.
--   3. Records already in DC are moved the same way; each change is in change_log as
--      'Migration 017 (Washington DC as a city)'.
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/017_washington_dc_city.sql.
-- Fails closed: DC is still a state with exactly one city, and 017 is not applied yet.
BEGIN;

SET LOCAL directory.agent = 'Migration 017 (Washington DC as a city)';

DO $$
BEGIN
    IF to_regprocedure('directory.washington_dc_is_a_city()') IS NOT NULL THEN
        RAISE EXCEPTION '017: already applied';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM directory.state WHERE state_code = 'DC') THEN
        RAISE EXCEPTION '017: directory.state has no DC (003 not applied?)';
    END IF;
    IF (SELECT count(*) FROM directory.us_city WHERE state_code = 'DC') <> 1 THEN
        RAISE EXCEPTION '017: DC should have exactly one city in directory.us_city';
    END IF;
END $$;

ALTER TABLE directory.us_city ALTER COLUMN state_code DROP NOT NULL;
UPDATE directory.us_city SET state_code = NULL, name = 'Washington, DC' WHERE state_code = 'DC';
ALTER TABLE directory.us_city ADD CONSTRAINT us_city_state_check
    CHECK (state_code IS NOT NULL OR name = 'Washington, DC');

CREATE FUNCTION directory.washington_dc_is_a_city() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    written text := lower(regexp_replace(coalesce(NEW.city, ''), '[^A-Za-z]', '', 'g'));
BEGIN
    IF NEW.state = 'DC' OR (NEW.state IS NULL AND written IN
            ('washingtondc', 'washingtondistrictofcolumbia', 'districtofcolumbia')) THEN
        NEW.state := NULL;
        NEW.city := 'Washington, DC';
        NEW.city_id := (SELECT city_id FROM directory.us_city
                         WHERE state_code IS NULL AND name = 'Washington, DC');
        IF TG_TABLE_NAME = 'organization' THEN
            NEW.region := 'Mid-Atlantic';
        END IF;
    END IF;
    RETURN NEW;
END $$;
COMMENT ON FUNCTION directory.washington_dc_is_a_city() IS
    'Migration 017: Washington DC is a city with no state; the region of a DC organization is Mid-Atlantic.';

CREATE TRIGGER organization_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.organization FOR EACH ROW EXECUTE FUNCTION directory.washington_dc_is_a_city();
CREATE TRIGGER event_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.event FOR EACH ROW EXECUTE FUNCTION directory.washington_dc_is_a_city();
CREATE TRIGGER person_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.person FOR EACH ROW EXECUTE FUNCTION directory.washington_dc_is_a_city();
CREATE TRIGGER hub_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.hub FOR EACH ROW EXECUTE FUNCTION directory.washington_dc_is_a_city();

UPDATE directory.organization SET state = state WHERE state = 'DC';
UPDATE directory.event SET state = state WHERE state = 'DC';
UPDATE directory.person SET state = state WHERE state = 'DC';
UPDATE directory.hub SET state = state WHERE state = 'DC';

DELETE FROM directory.state WHERE state_code = 'DC';

DO $$
BEGIN
    IF (SELECT count(*) FROM directory.state) <> 50 THEN
        RAISE EXCEPTION '017: the state list should hold the 50 states';
    END IF;
END $$;

COMMENT ON TABLE directory.state IS 'The 50 US states (no district, no territory; Washington DC is a city, migration 017): turns "Arizona" or "Ariz." into AZ on save (other_spellings) and gives the region for the region filter.';

COMMIT;
