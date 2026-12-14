-- Rollback of 017: DC is a state again, with its city "Washington", and every record in
-- "Washington, DC" goes back to the state DC.
BEGIN;

SET LOCAL directory.agent = 'Rollback 017 (Washington DC as a city)';

DO $$
BEGIN
    IF to_regprocedure('directory.washington_dc_is_a_city()') IS NULL THEN
        RAISE EXCEPTION 'Rollback 017: 017 is not applied';
    END IF;
END $$;

INSERT INTO directory.state (state_code, name, region, other_spellings, is_district) VALUES
  ('DC', 'Washington DC', 'Mid-Atlantic', ARRAY['d c', 'dc', 'district columbia', 'district of columbia', 'washington d c', 'washington dc', 'washington district of columbia']::text[], true);

DROP TRIGGER organization_washington_dc ON directory.organization;
DROP TRIGGER event_washington_dc ON directory.event;
DROP TRIGGER person_washington_dc ON directory.person;
DROP TRIGGER hub_washington_dc ON directory.hub;
DROP FUNCTION directory.washington_dc_is_a_city();

ALTER TABLE directory.us_city DROP CONSTRAINT us_city_state_check;
UPDATE directory.us_city SET state_code = 'DC', name = 'Washington'
 WHERE state_code IS NULL AND name = 'Washington, DC';
ALTER TABLE directory.us_city ALTER COLUMN state_code SET NOT NULL;

UPDATE directory.organization SET state = 'DC', city = 'Washington' WHERE state IS NULL AND city = 'Washington, DC';
UPDATE directory.event SET state = 'DC', city = 'Washington' WHERE state IS NULL AND city = 'Washington, DC';
UPDATE directory.person SET state = 'DC', city = 'Washington' WHERE state IS NULL AND city = 'Washington, DC';
UPDATE directory.hub SET state = 'DC', city = 'Washington' WHERE state IS NULL AND city = 'Washington, DC';

COMMENT ON TABLE directory.state IS 'US states: turns "Arizona" or "Ariz." into AZ on save (other_spellings) and gives the region for the region filter.';

COMMIT;
