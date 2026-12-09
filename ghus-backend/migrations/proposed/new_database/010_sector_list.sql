-- New database, migration 010: the sector list as Zahra's document defines it
-- ("Compass: sectors and mapping the same organization twice", 6 Dec 2026, Part 2.1 and
-- Part 4 Block 10) and as the meeting of 8 Dec 2026 decided.
--   1. Each sector keeps, besides its name and definition (description): Examples
--      included, Belongs elsewhere, Status (Approved or Suggested), Created from (UM6P
--      Priority Sectors or Added through Compass) and whether it is a UM6P priority
--      sector. The date it was added is created_at (stored, not shown).
--   2. The names the document uses: Energy Transition becomes Energy, Healthcare becomes
--      Health, Artificial Intelligence becomes AI & Data.
--   3. A name changes once and every record follows (Part 2.9, "Link, don't copy"):
--      organization.primary_sector already follows (ON UPDATE CASCADE); a trigger now
--      renames the lists too (organization.other_sectors, event.sectors, person.sectors,
--      hub.primary_sectors, hub.secondary_sectors). The renames in point 2 go through it.
--   4. The lists hold only sectors on the list, never typed text (Part 2.2): every name in
--      them must be a sector, and Other Sectors only Approved ones (Part 2.4: only the
--      Primary Sector may be a suggested sector). A sector still used by a record cannot
--      be removed.
--   5. The 7 UM6P Priority Sectors get Block 10's definitions.
--   6. Chemistry and Finance & Investment join as approved, non-priority sectors (meeting
--      of 8 Dec 2026), Created from "Added through Compass". Finance & Investment takes the
--      one-line definition of the document's own example (Block 9). Chemistry's definition,
--      and its line with Specialty Chemicals, are not written yet (Zahra): left empty,
--      never guessed (rule 7).
--   7. Sustainability stays on the list, not a priority sector, until its records are
--      reassessed (meeting of 8 Dec 2026). Created from is left empty: it came from the
--      first mapping, neither of the two origins the document names.
-- Every list a rename changes is written to change_log as 'Migration 010 (sector list)'.
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/010_sector_list.sql.
BEGIN;
SET LOCAL directory.agent = 'Migration 010 (sector list)';

-- Fails closed: the list must be the one 005 loaded, untouched since.
DO $$
DECLARE
    expected constant jsonb := '{"AGRI": "Agriculture", "WATER": "Water",
        "ENERGY": "Energy Transition", "HEALTH": "Healthcare", "AI": "Artificial Intelligence",
        "MINING": "Mining", "CHEM": "Specialty Chemicals", "SUSTAIN": "Sustainability"}';
    found jsonb;
BEGIN
    SELECT jsonb_object_agg(code, name) INTO found FROM directory.sector;
    IF found IS DISTINCT FROM expected THEN
        RAISE EXCEPTION '010: the sector list is not the one 005 loaded: %', found;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'directory' AND table_name = 'sector'
                  AND column_name IN ('examples_included', 'belongs_elsewhere', 'status',
                                      'created_from', 'is_priority')) THEN
        RAISE EXCEPTION '010: directory.sector already has a column 010 adds';
    END IF;
END $$;

-- 1. What each sector holds.
ALTER TABLE directory.sector
    ADD COLUMN examples_included text,
    ADD COLUMN belongs_elsewhere text,
    ADD COLUMN status text NOT NULL DEFAULT 'Approved'
        CHECK (status IN ('Approved', 'Suggested')),
    ADD COLUMN created_from text
        CHECK (created_from IN ('UM6P Priority Sectors', 'Added through Compass')),
    ADD COLUMN is_priority boolean NOT NULL DEFAULT false;
COMMENT ON COLUMN directory.sector.description IS 'The sector''s definition, one sentence (sectors document, Part 2.1).';
COMMENT ON COLUMN directory.sector.examples_included IS 'Examples of what belongs in the sector. Not a complete list.';
COMMENT ON COLUMN directory.sector.belongs_elsewhere IS 'Things that look close but belong to another sector, with that sector.';
COMMENT ON COLUMN directory.sector.status IS 'Approved: on the list, in dropdowns and filters. Suggested: proposed by Compass for a Primary Sector, shown as "Suggested sector" until a person approves or replaces it.';
COMMENT ON COLUMN directory.sector.created_from IS 'UM6P Priority Sectors (the starting 7) or Added through Compass (any sector added later). Empty for Sustainability, which came from the first mapping.';
COMMENT ON COLUMN directory.sector.is_priority IS 'One of the 7 UM6P Priority Sectors (meeting of 8 Dec 2026).';
COMMENT ON COLUMN directory.sector.created_at IS 'Date the sector was added (stored, not shown): the Sectors page''s "Added this month" filter.';

-- 3. A rename reaches every list.
CREATE FUNCTION directory.sector_rename_follow() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.name IS DISTINCT FROM OLD.name THEN
        UPDATE directory.organization
           SET other_sectors = array_replace(other_sectors, OLD.name, NEW.name)
         WHERE OLD.name = ANY (other_sectors);
        UPDATE directory.event SET sectors = array_replace(sectors, OLD.name, NEW.name)
         WHERE OLD.name = ANY (sectors);
        UPDATE directory.person SET sectors = array_replace(sectors, OLD.name, NEW.name)
         WHERE OLD.name = ANY (sectors);
        UPDATE directory.hub
           SET primary_sectors = array_replace(primary_sectors, OLD.name, NEW.name)
         WHERE OLD.name = ANY (primary_sectors);
        UPDATE directory.hub
           SET secondary_sectors = array_replace(secondary_sectors, OLD.name, NEW.name)
         WHERE OLD.name = ANY (secondary_sectors);
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER sector_rename_follow AFTER UPDATE OF name ON directory.sector
    FOR EACH ROW EXECUTE FUNCTION directory.sector_rename_follow();

-- 4. Lists hold sectors on the list only; a sector in use stays.
CREATE FUNCTION directory.check_sector_lists() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    unknown text;
    -- The record's name, whatever its table calls it (person: full_name).
    label text := coalesce(to_jsonb(NEW) ->> 'name', to_jsonb(NEW) ->> 'full_name',
                           NEW.record_id::text);
BEGIN
    IF TG_TABLE_NAME = 'organization' THEN
        SELECT string_agg(DISTINCT s, ', ') INTO unknown
          FROM unnest(NEW.other_sectors) s
         WHERE NOT EXISTS (SELECT 1 FROM directory.sector x
                            WHERE x.name = s AND x.status = 'Approved');
        IF unknown IS NOT NULL THEN
            RAISE EXCEPTION 'Other Sectors of % takes approved sectors on the list only, not: %',
                label, unknown;
        END IF;
    ELSIF TG_TABLE_NAME IN ('event', 'person') THEN
        SELECT string_agg(DISTINCT s, ', ') INTO unknown
          FROM unnest(NEW.sectors) s
         WHERE NOT EXISTS (SELECT 1 FROM directory.sector x WHERE x.name = s);
        IF unknown IS NOT NULL THEN
            RAISE EXCEPTION 'The sectors of % must be on the sector list, not: %', label, unknown;
        END IF;
    ELSIF TG_TABLE_NAME = 'hub' THEN
        SELECT string_agg(DISTINCT s, ', ') INTO unknown
          FROM unnest(coalesce(NEW.primary_sectors, '{}') || coalesce(NEW.secondary_sectors, '{}')) s
         WHERE NOT EXISTS (SELECT 1 FROM directory.sector x WHERE x.name = s);
        IF unknown IS NOT NULL THEN
            RAISE EXCEPTION 'The sectors of hub % must be on the sector list, not: %', label, unknown;
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER organization_sector_lists BEFORE INSERT OR UPDATE OF other_sectors
    ON directory.organization FOR EACH ROW EXECUTE FUNCTION directory.check_sector_lists();
CREATE TRIGGER event_sector_lists BEFORE INSERT OR UPDATE OF sectors
    ON directory.event FOR EACH ROW EXECUTE FUNCTION directory.check_sector_lists();
CREATE TRIGGER person_sector_lists BEFORE INSERT OR UPDATE OF sectors
    ON directory.person FOR EACH ROW EXECUTE FUNCTION directory.check_sector_lists();
CREATE TRIGGER hub_sector_lists BEFORE INSERT OR UPDATE OF primary_sectors, secondary_sectors
    ON directory.hub FOR EACH ROW EXECUTE FUNCTION directory.check_sector_lists();

-- A sector that a list still uses cannot be removed (primary_sector is held by its key);
-- nor can an approved sector go back to Suggested while an Other Sectors list holds it.
CREATE FUNCTION directory.guard_sector_in_use() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NOT (OLD.status = 'Approved' AND NEW.status <> 'Approved') THEN
        RETURN NEW;
    END IF;
    IF EXISTS (SELECT 1 FROM directory.organization WHERE OLD.name = ANY (other_sectors))
       OR (TG_OP = 'DELETE' AND (
              EXISTS (SELECT 1 FROM directory.event WHERE OLD.name = ANY (sectors))
           OR EXISTS (SELECT 1 FROM directory.person WHERE OLD.name = ANY (sectors))
           OR EXISTS (SELECT 1 FROM directory.hub
                       WHERE OLD.name = ANY (coalesce(primary_sectors, '{}')
                                             || coalesce(secondary_sectors, '{}'))))) THEN
        RAISE EXCEPTION 'Sector % is still used by records: move them to another sector first',
            OLD.name;
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER sector_guard_in_use BEFORE DELETE OR UPDATE OF status ON directory.sector
    FOR EACH ROW EXECUTE FUNCTION directory.guard_sector_in_use();

-- 2. The document's names (the lists follow through the trigger above).
UPDATE directory.sector SET name = 'Energy' WHERE code = 'ENERGY';
UPDATE directory.sector SET name = 'Health' WHERE code = 'HEALTH';
UPDATE directory.sector SET name = 'AI & Data' WHERE code = 'AI';

-- 5. The 7 UM6P Priority Sectors (Block 10).
UPDATE directory.sector SET is_priority = true, created_from = 'UM6P Priority Sectors',
    description = 'Growing crops and raising animals, and the products, technologies, services and knowledge that support farming.',
    examples_included = 'fertilizer use and crop nutrition; soil health and soil science; agtech and precision farming; crop science, seeds and plant breeding; biostimulants and biologicals; irrigation and on-farm water use; food security and smallholder farming; extension and farmer services; regenerative and climate-smart farming; livestock and animal health; aquaculture; forestry and agroforestry.',
    belongs_elsewhere = 'manufacturing fertilizers and phosphate chemistry (Specialty Chemicals); extracting phosphate rock (Mining); water supply and treatment beyond the farm (Water); food processing and food products.'
 WHERE code = 'AGRI';
UPDATE directory.sector SET is_priority = true, created_from = 'UM6P Priority Sectors',
    description = 'Supplying, treating, reusing and managing water, and the technologies and institutions that do it.',
    examples_included = 'desalination; wastewater treatment and water reuse; industrial and mining water management; groundwater and hydrology; water utilities and distribution; water quality and monitoring; stormwater and flood management; water policy and water rights.',
    belongs_elsewhere = 'irrigation and on-farm water use (Agriculture); hydropower (Energy).'
 WHERE code = 'WATER';
UPDATE directory.sector SET is_priority = true, created_from = 'UM6P Priority Sectors',
    description = 'Producing, storing, moving and using energy, and decarbonizing how it is produced and used.',
    examples_included = 'solar; wind; green hydrogen and green ammonia production; batteries and energy storage; grids and power utilities; industrial decarbonization; energy efficiency; oil and gas; nuclear; bioenergy and biofuels; geothermal.',
    belongs_elsewhere = 'battery materials chemistry (Specialty Chemicals); mining minerals for batteries (Mining); ammonia used as a fertilizer input (Specialty Chemicals).'
 WHERE code = 'ENERGY';
UPDATE directory.sector SET is_priority = true, created_from = 'UM6P Priority Sectors',
    description = 'Building and applying artificial intelligence, data and computing.',
    examples_included = 'machine learning and AI models, including generative AI; data science and analytics; high-performance computing; geospatial data and remote sensing; modeling, simulation and digital twins; robotics and automation; AI policy, ethics and governance.',
    belongs_elsewhere = 'organizations that only use standard software. An organization applying AI to one field has that field as its Primary Sector and AI & Data as an Other Sector.'
 WHERE code = 'AI';
UPDATE directory.sector SET is_priority = true, created_from = 'UM6P Priority Sectors',
    description = 'Finding, extracting and processing minerals, and managing mines and their impacts.',
    examples_included = 'phosphate mining; mineral processing and beneficiation; mining decarbonization; tailings, mine closure and land rehabilitation; mining automation; critical minerals and rare earths; metals; exploration and geology; mine safety.',
    belongs_elsewhere = 'turning phosphate rock into acids, fertilizers and other chemicals (Specialty Chemicals); oil and gas (Energy).'
 WHERE code = 'MINING';
UPDATE directory.sector SET is_priority = true, created_from = 'UM6P Priority Sectors',
    description = 'Making and developing chemicals and materials for specific uses, especially phosphate and fertilizer chemistry.',
    examples_included = 'phosphoric acid and phosphate chemistry; feed, food and technical phosphates; fertilizer manufacturing; phosphogypsum and by-product valorization; ammonia, nitrogen and sulfur chemistry; battery materials such as lithium iron phosphate; green chemistry and catalysis; advanced materials and polymers; chemical recycling.',
    belongs_elsewhere = 'how fertilizers are used on farms (Agriculture); mining phosphate rock (Mining); medicines (Health).'
 WHERE code = 'CHEM';
UPDATE directory.sector SET is_priority = true, created_from = 'UM6P Priority Sectors',
    description = 'Medical care, medical research and education, and the products and services that keep people healthy.',
    examples_included = 'hospitals and clinical care; medical education; biomedical and clinical research; public health and epidemiology; digital health; pharmaceuticals and drug development; medical devices and diagnostics; genomics and precision medicine; human nutrition.',
    belongs_elsewhere = 'animal health (Agriculture); AI or data tools not built for health (AI & Data).'
 WHERE code = 'HEALTH';

-- 6. The two approved non-priority sectors.
INSERT INTO directory.sector (code, name, description, is_thematic, status, created_from, is_priority)
VALUES
  ('CHEMISTRY', 'Chemistry', NULL, true, 'Approved', 'Added through Compass', false),
  ('FINANCE', 'Finance & Investment',
   'Banking, lending, insurance and investment services.', true, 'Approved',
   'Added through Compass', false);

-- 7. Sustainability: on the list, not a priority sector (the defaults already say so).

-- Checks before committing.
DO $$
BEGIN
    IF (SELECT count(*) FROM directory.sector WHERE is_priority) <> 7 THEN
        RAISE EXCEPTION '010: there should be 7 priority sectors';
    END IF;
    IF EXISTS (SELECT 1 FROM directory.organization
                WHERE primary_sector IN ('Energy Transition', 'Healthcare', 'Artificial Intelligence')
                   OR other_sectors && ARRAY['Energy Transition', 'Healthcare', 'Artificial Intelligence'])
       OR EXISTS (SELECT 1 FROM directory.event
                   WHERE sectors && ARRAY['Energy Transition', 'Healthcare', 'Artificial Intelligence'])
       OR EXISTS (SELECT 1 FROM directory.person
                   WHERE sectors && ARRAY['Energy Transition', 'Healthcare', 'Artificial Intelligence'])
       OR EXISTS (SELECT 1 FROM directory.hub
                   WHERE coalesce(primary_sectors, '{}') || coalesce(secondary_sectors, '{}')
                         && ARRAY['Energy Transition', 'Healthcare', 'Artificial Intelligence']) THEN
        RAISE EXCEPTION '010: an old sector name is still on a record';
    END IF;
END $$;
COMMIT;
