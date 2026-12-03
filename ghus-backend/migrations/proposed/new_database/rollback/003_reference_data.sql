-- Rollback of 003: empties the four reference lists.
BEGIN;
DELETE FROM directory.us_city;
DELETE FROM directory.state;
DELETE FROM directory.category_type;
DELETE FROM directory.category;
ALTER TABLE directory.us_city ADD CONSTRAINT us_city_state_code_census_name_key UNIQUE (state_code, census_name);
COMMIT;
