-- New database, migration 005: the sector list - today's 8 active sectors, names and codes
-- as they are in the live database (decided 4 Dec 2026). The two inactive ones (African
-- Diaspora, Cross-Thematic) are not copied. Renaming a sector later: organization.primary_sector
-- follows (ON UPDATE CASCADE); the lists (other_sectors, event and person sectors, hub
-- sectors) do not and need an UPDATE of their own.
-- Rollback: rollback/005_sectors.sql.
BEGIN;
INSERT INTO directory.sector (code, name, is_thematic) VALUES
  ('AGRI', 'Agriculture', true),
  ('WATER', 'Water', true),
  ('ENERGY', 'Energy Transition', true),
  ('HEALTH', 'Healthcare', true),
  ('AI', 'Artificial Intelligence', true),
  ('MINING', 'Mining', true),
  ('CHEM', 'Specialty Chemicals', true),
  ('SUSTAIN', 'Sustainability', true);
COMMIT;
