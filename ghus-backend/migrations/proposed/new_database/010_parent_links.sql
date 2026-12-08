-- New database, migration 010: Parent Organization and Operated By become links by
-- themselves, so a parent's page shows its units (Linked Ecosystem Intelligence) as soon
-- as the organizations are loaded (sectors document Part 2.9, meeting of 8 Dec 2026).
--   1. When an organization's Parent Organization (or Operated By) names exactly one
--      live organization, the database links them: 'unit of' (or 'operated by') from the
--      unit to the parent, in directory.relationship. The link remembers the field it
--      came from (relationship.set_from_field), so the rule only ever changes its own
--      links; a link a person made stays as it is.
--   2. A name matches, case and spacing aside (and a dash or apostrophe written either
--      way, or a leading "The"): an organization's Name, then one of its Other Names,
--      then the same with an acronym in brackets left out ("University of Illinois
--      Urbana-Champaign (UIUC)"). Only live organizations count: not deleted, not
--      merged into another, not Rejected. Nothing else is tried: no partial names, no
--      guessing (rule 7).
--   3. Loading order does not matter. A unit loaded before its parent is linked when the
--      parent arrives; a parent renamed, merged, rejected or deleted has its units
--      rechecked; a changed Parent Organization moves the link.
--   4. A name that matches no organization, or several (the same organization mapped
--      twice), is not linked. directory.parent_link_check lists every such value with the
--      reason, for review. When the duplicate is merged, its units link by themselves.
-- Every link the rule adds or removes is written to change_log on the unit, as
-- 'Parent link rule'.
-- Applied after a fresh backup, then recorded in directory.migration_ledger.
-- Rollback: rollback/010_parent_links.sql.
BEGIN;
SET LOCAL directory.agent = 'Migration 010 (parent links)';

-- Fails closed: the tables are the ones 001 and 002 made, and 010 is not applied yet.
DO $$
BEGIN
    IF (SELECT count(*) FROM information_schema.columns
         WHERE table_schema = 'directory' AND table_name = 'organization'
           AND column_name IN ('parent_organization', 'operated_by', 'other_names')) <> 3 THEN
        RAISE EXCEPTION '010: directory.organization has no parent_organization, operated_by or other_names';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
                    WHERE conrelid = 'directory.relationship'::regclass AND contype = 'c'
                      AND pg_get_constraintdef(oid) LIKE '%''unit of''%'
                      AND pg_get_constraintdef(oid) LIKE '%''operated by''%') THEN
        RAISE EXCEPTION '010: directory.relationship does not accept unit of / operated by';
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'directory' AND table_name = 'relationship'
                  AND column_name = 'set_from_field')
       OR to_regprocedure('directory.link_from_fields(uuid)') IS NOT NULL THEN
        RAISE EXCEPTION '010: already applied';
    END IF;
END $$;

-- 1. Which links the rule made.
ALTER TABLE directory.relationship
    ADD COLUMN set_from_field text CHECK (set_from_field IN ('parent_organization', 'operated_by'));
COMMENT ON COLUMN directory.relationship.set_from_field IS
    'The organization field this link was made from by the parent link rule (migration 010): parent_organization for unit of, operated_by for operated by. Empty for a link a person or an agent made; the rule never changes those.';

-- 2. How names are compared.
CREATE FUNCTION directory.name_key(p text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = '' AS $$
    SELECT nullif(regexp_replace(
               btrim(regexp_replace(lower(translate(normalize(p, NFKC),
                   U&'\2010\2011\2012\2013\2014\2015\2212\2018\2019\201B',
                   '-------' || repeat(chr(39), 3))), '\s+', ' ', 'g')),
               '^the ', ''), '')
$$;
COMMENT ON FUNCTION directory.name_key(text) IS
    'An organization name as the parent link rule compares it: lower case, single spaces, one kind of dash and apostrophe, no leading "the".';

CREATE FUNCTION directory.strip_acronym(p text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE SET search_path = '' AS $$
    SELECT (regexp_match(btrim(p), '^(.*\S)\s*\(([A-Z][A-Z0-9&.\-]{1,11})\)$'))[1]
$$;
COMMENT ON FUNCTION directory.strip_acronym(text) IS
    'The name without a trailing acronym in brackets ("Agricultural Sustainability Institute (ASI)" gives "Agricultural Sustainability Institute"); empty when there is none.';

CREATE INDEX organization_name_key_idx ON directory.organization (directory.name_key(name));

-- The live organizations a name points to, best match first: by Name, by Other Names, by
-- Name without its bracketed acronym; then the same for the name without its acronym.
CREATE FUNCTION directory.organizations_named(p_name text) RETURNS uuid[]
LANGUAGE plpgsql STABLE SET search_path = '' AS $$
DECLARE
    k text;
    matches uuid[];
BEGIN
    FOREACH k IN ARRAY ARRAY[directory.name_key(p_name),
                             directory.name_key(directory.strip_acronym(p_name))] LOOP
        CONTINUE WHEN k IS NULL;
        SELECT array_agg(o.record_id ORDER BY o.record_id) INTO matches
          FROM directory.organization o JOIN directory.record r USING (record_id)
         WHERE r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected'
           AND directory.name_key(o.name) = k;
        IF matches IS NOT NULL THEN RETURN matches; END IF;
        SELECT array_agg(o.record_id ORDER BY o.record_id) INTO matches
          FROM directory.organization o JOIN directory.record r USING (record_id)
         WHERE r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected'
           AND EXISTS (SELECT 1 FROM unnest(o.other_names) a WHERE directory.name_key(a) = k);
        IF matches IS NOT NULL THEN RETURN matches; END IF;
        SELECT array_agg(o.record_id ORDER BY o.record_id) INTO matches
          FROM directory.organization o JOIN directory.record r USING (record_id)
         WHERE r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected'
           AND directory.name_key(directory.strip_acronym(o.name)) = k;
        IF matches IS NOT NULL THEN RETURN matches; END IF;
    END LOOP;
    RETURN '{}';
END $$;
COMMENT ON FUNCTION directory.organizations_named(text) IS
    'The live organizations (not deleted, merged or Rejected) a name points to, as the parent link rule matches it. One means a link; none or several means no link.';

-- Every key an organization can be found under (to find the units that name it).
CREATE FUNCTION directory.organization_keys(p_name text, p_other text[]) RETURNS text[]
LANGUAGE sql IMMUTABLE SET search_path = '' AS $$
    SELECT coalesce(array_agg(DISTINCT k) FILTER (WHERE k IS NOT NULL), '{}')
      FROM unnest(ARRAY[p_name] || coalesce(p_other, '{}')) n,
           LATERAL unnest(ARRAY[directory.name_key(n),
                                directory.name_key(directory.strip_acronym(n))]) k
$$;

-- 3. Making one unit's links match its two fields.
CREATE FUNCTION directory.link_from_fields(p_org uuid) RETURNS void
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    o directory.organization;
    f record;
    matches uuid[];
    target uuid;
    gone uuid;
    in_run uuid := nullif(current_setting('directory.run_id', true), '')::uuid;
BEGIN
    SELECT * INTO o FROM directory.organization WHERE record_id = p_org;
    IF o.record_id IS NULL THEN
        RETURN;
    END IF;
    FOR f IN SELECT * FROM (VALUES
                 ('parent_organization', 'unit of', 'Parent Organization link', o.parent_organization),
                 ('operated_by', 'operated by', 'Operated By link', o.operated_by)
             ) v(field, link, label, value) LOOP
        target := NULL;
        matches := CASE WHEN nullif(btrim(f.value), '') IS NULL THEN '{}'::uuid[]
                      ELSE array_remove(directory.organizations_named(f.value), p_org) END;
        IF cardinality(matches) = 1 THEN
            target := matches[1];
        ELSIF cardinality(matches) > 1 THEN
            -- Several now: a link the rule made earlier to one of them stays.
            SELECT to_record_id INTO target FROM directory.relationship
             WHERE from_record_id = p_org AND set_from_field = f.field
               AND to_record_id = ANY (matches)
             LIMIT 1;
        END IF;
        FOR gone IN DELETE FROM directory.relationship
                     WHERE from_record_id = p_org AND set_from_field = f.field
                       AND to_record_id IS DISTINCT FROM target
                    RETURNING to_record_id LOOP
            INSERT INTO directory.change_log
                (record_id, field_name, old_value, new_value, changed_by_agent, run_id)
            SELECT p_org, f.label,
                   jsonb_build_object('id', gone, 'name', (SELECT name FROM directory.record WHERE record_id = gone)),
                   NULL, 'Parent link rule', in_run;
        END LOOP;
        IF target IS NOT NULL THEN
            INSERT INTO directory.relationship (from_record_id, type, to_record_id, set_from_field)
            VALUES (p_org, f.link, target, f.field)
            ON CONFLICT (from_record_id, type, to_record_id) DO NOTHING;
            IF FOUND THEN
                INSERT INTO directory.change_log
                    (record_id, field_name, old_value, new_value, changed_by_agent, run_id)
                SELECT p_org, f.label, NULL,
                       jsonb_build_object('id', target, 'name', (SELECT name FROM directory.record WHERE record_id = target)),
                       'Parent link rule', in_run;
            END IF;
        END IF;
    END LOOP;
END $$;
COMMENT ON FUNCTION directory.link_from_fields(uuid) IS
    'Parent link rule: makes the unit''s rule-made unit of / operated by links match its Parent Organization and Operated By.';

-- Rechecks every unit that names this organization (under its keys now, or the old keys
-- passed in) or that the rule linked to it.
CREATE FUNCTION directory.relink_units_of(p_org uuid, p_old_keys text[] DEFAULT '{}')
RETURNS void
LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    keys text[];
    unit uuid;
BEGIN
    SELECT directory.organization_keys(name, other_names) || coalesce(p_old_keys, '{}')
      INTO keys FROM directory.organization WHERE record_id = p_org;
    keys := coalesce(keys, p_old_keys, '{}');
    FOR unit IN
        SELECT o.record_id FROM directory.organization o
         WHERE o.record_id <> p_org
           AND (ARRAY[directory.name_key(o.parent_organization),
                      directory.name_key(directory.strip_acronym(o.parent_organization)),
                      directory.name_key(o.operated_by),
                      directory.name_key(directory.strip_acronym(o.operated_by))] && keys)
        UNION
        SELECT from_record_id FROM directory.relationship
         WHERE to_record_id = p_org AND set_from_field IS NOT NULL
    LOOP
        PERFORM directory.link_from_fields(unit);
    END LOOP;
END $$;

CREATE FUNCTION directory.organization_parent_links() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    IF TG_OP = 'INSERT'
       OR NEW.parent_organization IS DISTINCT FROM OLD.parent_organization
       OR NEW.operated_by IS DISTINCT FROM OLD.operated_by THEN
        PERFORM directory.link_from_fields(NEW.record_id);
    END IF;
    IF TG_OP = 'INSERT' THEN
        PERFORM directory.relink_units_of(NEW.record_id);
    ELSIF NEW.name IS DISTINCT FROM OLD.name OR NEW.other_names IS DISTINCT FROM OLD.other_names THEN
        PERFORM directory.relink_units_of(NEW.record_id,
                                          directory.organization_keys(OLD.name, OLD.other_names));
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER organization_parent_links
    AFTER INSERT OR UPDATE OF name, other_names, parent_organization, operated_by
    ON directory.organization
    FOR EACH ROW EXECUTE FUNCTION directory.organization_parent_links();

-- A parent rejected, deleted, restored or merged: its units are rechecked, and so are
-- the units of the record it was merged into.
CREATE FUNCTION directory.record_parent_links() RETURNS trigger
LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    PERFORM directory.relink_units_of(NEW.record_id);
    IF NEW.merged_into IS NOT NULL THEN
        PERFORM directory.relink_units_of(NEW.merged_into);
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER record_parent_links
    AFTER UPDATE OF status, deleted_at, merged_into ON directory.record
    FOR EACH ROW
    WHEN (NEW.record_type = 'organization'
          AND (OLD.status IS DISTINCT FROM NEW.status
               OR OLD.deleted_at IS DISTINCT FROM NEW.deleted_at
               OR OLD.merged_into IS DISTINCT FROM NEW.merged_into))
    EXECUTE FUNCTION directory.record_parent_links();

-- 4. What could not be linked, for review.
CREATE VIEW directory.parent_link_check AS
SELECT o.record_id,
       o.name,
       f.label AS field,
       f.value,
       l.to_record_id AS linked_to,
       lr.name AS linked_to_name,
       CASE
           WHEN l.to_record_id IS NOT NULL AND l.set_from_field IS NULL THEN 'Linked by hand'
           WHEN l.to_record_id IS NOT NULL THEN 'Linked'
           WHEN m.found = ARRAY[o.record_id] THEN 'Names itself'
           WHEN cardinality(array_remove(m.found, o.record_id)) > 1 THEN 'Several organizations with this name'
           ELSE 'No organization with this name'
       END AS state,
       array_remove(m.found, o.record_id) AS candidates
  FROM directory.organization o
  JOIN directory.record r USING (record_id)
 CROSS JOIN LATERAL (VALUES ('Parent Organization', 'unit of', o.parent_organization),
                            ('Operated By', 'operated by', o.operated_by)) f(label, link, value)
 CROSS JOIN LATERAL (SELECT directory.organizations_named(f.value) AS found) m
  LEFT JOIN LATERAL (SELECT x.to_record_id, x.set_from_field
                       FROM directory.relationship x
                       JOIN directory.record t ON t.record_id = x.to_record_id
                      WHERE x.from_record_id = o.record_id AND x.type = f.link AND x.is_current
                        AND t.deleted_at IS NULL AND t.merged_into IS NULL AND t.status <> 'Rejected'
                      ORDER BY (x.set_from_field IS NULL), x.created_at
                      LIMIT 1) l ON true
  LEFT JOIN directory.record lr ON lr.record_id = l.to_record_id
 WHERE nullif(btrim(f.value), '') IS NOT NULL
   AND r.deleted_at IS NULL AND r.merged_into IS NULL AND r.status <> 'Rejected';
COMMENT ON VIEW directory.parent_link_check IS
    'Every Parent Organization and Operated By value of a live organization, and whether it is linked: Linked, Linked by hand, No organization with this name, Several organizations with this name (the same organization mapped twice: merge them and the unit links), Names itself.';

-- Organizations already in the database get their links now.
DO $$
BEGIN
    PERFORM directory.link_from_fields(record_id)
       FROM directory.organization
      WHERE nullif(btrim(parent_organization), '') IS NOT NULL
         OR nullif(btrim(operated_by), '') IS NOT NULL;
END $$;

-- Checks before committing.
DO $$
BEGIN
    IF directory.name_key('  The University of Wisconsin' || U&'\2013' || 'Madison ')
       IS DISTINCT FROM 'university of wisconsin-madison' THEN
        RAISE EXCEPTION '010: name_key does not compare names as intended';
    END IF;
    IF directory.strip_acronym('Agricultural Sustainability Institute (ASI)')
       IS DISTINCT FROM 'Agricultural Sustainability Institute'
       OR directory.strip_acronym('Department of Atomic Energy (Government of India)') IS NOT NULL THEN
        RAISE EXCEPTION '010: strip_acronym does not read acronyms as intended';
    END IF;
END $$;
COMMIT;
