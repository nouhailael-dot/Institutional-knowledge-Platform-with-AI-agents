-- New database, migration 017: Washington DC (14 Dec 2026, decided by the platform owner,
-- Ismail Sabbar). DC belongs to no state: it is the District of Columbia. A DC record keeps
-- the state "Washington DC" (the district, is_district) so its state is never blank, while
-- every list to choose a state from shows the 50 states only (no district, no territory).
--   1. DC's one city in directory.us_city is named "Washington, DC".
--   2. A record written with the state DC, or with the city written as Washington DC /
--      Washington, D.C. / District of Columbia, is saved with the state DC, the city
--      "Washington, DC" (linked to that city) and, for an organization, the region
--      Mid-Atlantic. This is done by the database, so every writer (Review, the Directory,
--      the Data Feed, maps, the agents) saves it the same way.
--   3. Records already in DC are tidied the same way; each change is in change_log as
--      'Migration 017 (Washington DC)'.
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/017_washington_dc_city.sql.
-- Fails closed: DC is in directory.state with exactly one city, and 017 is not applied yet.
BEGIN;

SET LOCAL directory.agent = 'Migration 017 (Washington DC)';

DO $$
BEGIN
    IF to_regprocedure('directory.washington_dc()') IS NOT NULL THEN
        RAISE EXCEPTION '017: already applied';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM directory.state WHERE state_code = 'DC' AND is_district) THEN
        RAISE EXCEPTION '017: directory.state has no district DC (003 not applied?)';
    END IF;
    IF (SELECT count(*) FROM directory.us_city WHERE state_code = 'DC') <> 1 THEN
        RAISE EXCEPTION '017: DC should have exactly one city in directory.us_city';
    END IF;
END $$;

UPDATE directory.us_city SET name = 'Washington, DC' WHERE state_code = 'DC';

CREATE FUNCTION directory.washington_dc() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    written text := lower(regexp_replace(coalesce(NEW.city, ''), '[^A-Za-z]', '', 'g'));
    named_dc boolean := written IN ('washingtondc', 'washingtondistrictofcolumbia', 'districtofcolumbia');
    dc_city integer := (SELECT city_id FROM directory.us_city WHERE state_code = 'DC');
BEGIN
    -- The city names DC when it is new or was just changed; an unchanged DC city does not
    -- stop a record from moving to another state.
    IF NEW.state = 'DC'
       OR (named_dc AND (NEW.state IS NULL OR TG_OP = 'INSERT' OR NEW.city IS DISTINCT FROM OLD.city)) THEN
        NEW.state := 'DC';
        NEW.city := 'Washington, DC';
        NEW.city_id := dc_city;
        IF TG_TABLE_NAME = 'organization' THEN
            NEW.region := 'Mid-Atlantic';
        END IF;
    ELSIF NEW.city_id = dc_city THEN
        NEW.city_id := NULL;                 -- moved out of Washington DC
    END IF;
    RETURN NEW;
END $$;
COMMENT ON FUNCTION directory.washington_dc() IS
    'Migration 017: a record in Washington DC has the state DC (the district) and the city "Washington, DC"; a DC organization is in the Mid-Atlantic region.';

CREATE TRIGGER organization_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.organization FOR EACH ROW EXECUTE FUNCTION directory.washington_dc();
CREATE TRIGGER event_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.event FOR EACH ROW EXECUTE FUNCTION directory.washington_dc();
CREATE TRIGGER person_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.person FOR EACH ROW EXECUTE FUNCTION directory.washington_dc();
CREATE TRIGGER hub_washington_dc BEFORE INSERT OR UPDATE OF state, city
    ON directory.hub FOR EACH ROW EXECUTE FUNCTION directory.washington_dc();

-- Only rows the trigger would change, so change_log holds real changes only.
UPDATE directory.organization SET state = 'DC'
 WHERE state = 'DC' AND (city IS DISTINCT FROM 'Washington, DC' OR region IS DISTINCT FROM 'Mid-Atlantic'
       OR city_id IS DISTINCT FROM (SELECT city_id FROM directory.us_city WHERE state_code = 'DC'));
UPDATE directory.event SET state = 'DC' WHERE state = 'DC' AND (city IS DISTINCT FROM 'Washington, DC'
       OR city_id IS DISTINCT FROM (SELECT city_id FROM directory.us_city WHERE state_code = 'DC'));
UPDATE directory.person SET state = 'DC' WHERE state = 'DC' AND (city IS DISTINCT FROM 'Washington, DC'
       OR city_id IS DISTINCT FROM (SELECT city_id FROM directory.us_city WHERE state_code = 'DC'));
UPDATE directory.hub SET state = 'DC' WHERE state = 'DC' AND (city IS DISTINCT FROM 'Washington, DC'
       OR city_id IS DISTINCT FROM (SELECT city_id FROM directory.us_city WHERE state_code = 'DC'));
UPDATE directory.organization SET state = 'DC' WHERE state IS NULL
   AND lower(regexp_replace(coalesce(city, ''), '[^A-Za-z]', '', 'g')) IN ('washingtondc', 'washingtondistrictofcolumbia', 'districtofcolumbia');
UPDATE directory.event SET state = 'DC' WHERE state IS NULL
   AND lower(regexp_replace(coalesce(city, ''), '[^A-Za-z]', '', 'g')) IN ('washingtondc', 'washingtondistrictofcolumbia', 'districtofcolumbia');
UPDATE directory.person SET state = 'DC' WHERE state IS NULL
   AND lower(regexp_replace(coalesce(city, ''), '[^A-Za-z]', '', 'g')) IN ('washingtondc', 'washingtondistrictofcolumbia', 'districtofcolumbia');
UPDATE directory.hub SET state = 'DC' WHERE state IS NULL
   AND lower(regexp_replace(coalesce(city, ''), '[^A-Za-z]', '', 'g')) IN ('washingtondc', 'washingtondistrictofcolumbia', 'districtofcolumbia');

DO $$
BEGIN
    IF (SELECT count(*) FROM directory.state WHERE NOT is_district) <> 50 THEN
        RAISE EXCEPTION '017: directory.state should hold the 50 states besides DC';
    END IF;
    IF EXISTS (SELECT 1 FROM directory.state WHERE is_district AND state_code <> 'DC') THEN
        RAISE EXCEPTION '017: DC should be the only district';
    END IF;
END $$;

COMMENT ON TABLE directory.state IS 'The 50 US states and DC (is_district: Washington DC, in no state; its city is "Washington, DC", migration 017). Lists to choose a state from show the 50 states only. Turns "Arizona" or "Ariz." into AZ on save (other_spellings) and gives the region for the region filter.';

COMMIT;
