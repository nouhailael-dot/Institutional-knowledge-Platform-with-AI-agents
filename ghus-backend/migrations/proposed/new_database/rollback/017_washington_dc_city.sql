-- Rollback of 017: DC's city is "Washington" again and the database no longer fills in
-- Washington DC; records in DC keep the state DC.
BEGIN;

SET LOCAL directory.agent = 'Rollback 017 (Washington DC)';

DO $$
BEGIN
    IF to_regprocedure('directory.washington_dc()') IS NULL THEN
        RAISE EXCEPTION 'Rollback 017: 017 is not applied';
    END IF;
END $$;

DROP TRIGGER organization_washington_dc ON directory.organization;
DROP TRIGGER event_washington_dc ON directory.event;
DROP TRIGGER person_washington_dc ON directory.person;
DROP TRIGGER hub_washington_dc ON directory.hub;
DROP FUNCTION directory.washington_dc();

UPDATE directory.us_city SET name = 'Washington' WHERE state_code = 'DC';

UPDATE directory.organization SET city = 'Washington' WHERE state = 'DC' AND city = 'Washington, DC';
UPDATE directory.event SET city = 'Washington' WHERE state = 'DC' AND city = 'Washington, DC';
UPDATE directory.person SET city = 'Washington' WHERE state = 'DC' AND city = 'Washington, DC';
UPDATE directory.hub SET city = 'Washington' WHERE state = 'DC' AND city = 'Washington, DC';

COMMENT ON TABLE directory.state IS 'US states: turns "Arizona" or "Ariz." into AZ on save (other_spellings) and gives the region for the region filter.';

COMMIT;
