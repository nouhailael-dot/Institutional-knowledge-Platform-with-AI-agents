-- Migration 012 (parent links): the scenarios of the local rehearsal. Run inside a
-- transaction that is rolled back (tests/test_new_database_parent_links.py); local copies only.
SET LOCAL directory.agent = 'Rehearsal 012';
CREATE TEMP TABLE ids (tag text PRIMARY KEY, id uuid DEFAULT gen_random_uuid());
INSERT INTO ids (tag) VALUES ('P'),('P2'),('U1'),('U2'),('U3'),('U4'),('U5'),('U6'),('U7');
CREATE FUNCTION pg_temp.org(t text, n text, parent text DEFAULT NULL, op text DEFAULT NULL) RETURNS void LANGUAGE sql AS $$
  INSERT INTO directory.record (record_id, record_type, name, status, origin) SELECT id, 'organization', n, 'Imported', 'Imported' FROM ids WHERE tag = t;
  INSERT INTO directory.organization (record_id, name, parent_organization, operated_by, country) SELECT id, n, parent, op, 'United States' FROM ids WHERE tag = t;
$$;
CREATE FUNCTION pg_temp.links(t text) RETURNS text LANGUAGE sql AS $$
  SELECT coalesce(string_agg(x.type || ' -> ' || r.name || coalesce(' [' || x.set_from_field || ']', ' [by hand]'), '; ' ORDER BY x.type, r.name), '(none)')
    FROM directory.relationship x JOIN directory.record r ON r.record_id = x.to_record_id
   WHERE x.from_record_id = (SELECT id FROM ids WHERE tag = t) $$;
CREATE FUNCTION pg_temp.expect(label text, got text, want text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF got IS DISTINCT FROM want THEN RAISE EXCEPTION 'FAILED %: got %, want %', label, got, want; END IF;
  RAISE NOTICE 'ok  %: %', label, got;
END $$;
CREATE FUNCTION pg_temp.state(t text, f text) RETURNS text LANGUAGE sql AS $$
  SELECT state FROM directory.parent_link_check WHERE record_id = (SELECT id FROM ids WHERE tag = t) AND field = f $$;

-- a. A unit loaded before its parent waits.
SELECT pg_temp.org('U1', 'Test Water Lab', 'Test Parent University');
SELECT pg_temp.expect('a unit before its parent', pg_temp.links('U1'), '(none)');
SELECT pg_temp.expect('a. review list', pg_temp.state('U1', 'Parent Organization'), 'No organization with this name');
-- b. The parent arrives: the unit links.
SELECT pg_temp.org('P', 'Test Parent University');
SELECT pg_temp.expect('b parent arrives', pg_temp.links('U1'), 'unit of -> Test Parent University [parent_organization]');
SELECT pg_temp.expect('b. review list', pg_temp.state('U1', 'Parent Organization'), 'Linked');
SELECT pg_temp.expect('b. change_log', (SELECT field_name || ' ' || (new_value->>'name') || ' by ' || changed_by_agent FROM directory.change_log WHERE record_id = (SELECT id FROM ids WHERE tag='U1') AND field_name LIKE '%link'), 'Parent Organization link Test Parent University by Parent link rule');
-- c. Spelling variants that are the same name; Other Names.
SELECT pg_temp.org('U2', 'Test Soil Center', '  the test parent  university ');
SELECT pg_temp.org('U3', 'Test Field Station', 'Test Parent University (TPU)');
SELECT pg_temp.org('U4', 'Test Testbed', NULL, 'TPU');
SELECT pg_temp.expect('c leading The, case, spaces', pg_temp.links('U2'), 'unit of -> Test Parent University [parent_organization]');
SELECT pg_temp.expect('c bracketed acronym', pg_temp.links('U3'), 'unit of -> Test Parent University [parent_organization]');
SELECT pg_temp.expect('c acronym unknown yet', pg_temp.links('U4'), '(none)');
UPDATE directory.organization SET other_names = ARRAY['TPU'] WHERE record_id = (SELECT id FROM ids WHERE tag='P');
SELECT pg_temp.expect('c Other Names added: operated by links', pg_temp.links('U4'), 'operated by -> Test Parent University [operated_by]');
-- d. The same organization mapped twice: no new guess; the merge links it.
SELECT pg_temp.org('P2', 'Test Parent University');
SELECT pg_temp.expect('d existing link stays', pg_temp.links('U1'), 'unit of -> Test Parent University [parent_organization]');
SELECT pg_temp.org('U5', 'Test Clinic', 'Test Parent University');
SELECT pg_temp.expect('d new unit, two parents', pg_temp.links('U5'), '(none)');
SELECT pg_temp.expect('d. review list', pg_temp.state('U5', 'Parent Organization'), 'Several organizations with this name');
UPDATE directory.record SET merged_into = (SELECT id FROM ids WHERE tag='P') WHERE record_id = (SELECT id FROM ids WHERE tag='P2');
SELECT pg_temp.expect('d after the merge', (SELECT x.to_record_id::text FROM directory.relationship x WHERE x.from_record_id = (SELECT id FROM ids WHERE tag='U5')), (SELECT id::text FROM ids WHERE tag='P'));
-- e. Parent Organization changes: the link moves (to the local UC Davis).
UPDATE directory.organization SET parent_organization = 'UC Davis' WHERE record_id = (SELECT id FROM ids WHERE tag='U1');
SELECT pg_temp.expect('e link moves', pg_temp.links('U1'), 'unit of -> UC Davis [parent_organization]');
SELECT pg_temp.expect('e. change_log removed + added', (SELECT count(*)::text FROM directory.change_log WHERE record_id = (SELECT id FROM ids WHERE tag='U1') AND field_name = 'Parent Organization link'), '3');
-- f. Cleared: the link goes.
UPDATE directory.organization SET parent_organization = NULL WHERE record_id = (SELECT id FROM ids WHERE tag='U2');
SELECT pg_temp.expect('f cleared', pg_temp.links('U2'), '(none)');
-- g. A link a person made is never touched.
SELECT pg_temp.org('U6', 'Test Hand Lab', 'Nowhere Institute');
INSERT INTO directory.relationship (from_record_id, type, to_record_id) SELECT (SELECT id FROM ids WHERE tag='U6'), 'unit of', id FROM ids WHERE tag='P';
UPDATE directory.organization SET parent_organization = 'Still Nowhere' WHERE record_id = (SELECT id FROM ids WHERE tag='U6');
SELECT pg_temp.expect('g hand link stays', pg_temp.links('U6'), 'unit of -> Test Parent University [by hand]');
SELECT pg_temp.expect('g. review list', pg_temp.state('U6', 'Parent Organization'), 'Linked by hand');
-- h. Names itself.
SELECT pg_temp.org('U7', 'Self Named Org', 'Self Named Org');
SELECT pg_temp.expect('h names itself', pg_temp.state('U7', 'Parent Organization'), 'Names itself');
-- i. The parent is rejected: its rule-made links go; restored: they come back.
UPDATE directory.record SET status = 'Rejected' WHERE record_id = (SELECT id FROM ids WHERE tag='P');
SELECT pg_temp.expect('i parent rejected', pg_temp.links('U3'), '(none)');
SELECT pg_temp.expect('i. hand link stays', pg_temp.links('U6'), 'unit of -> Test Parent University [by hand]');
UPDATE directory.record SET status = 'Imported' WHERE record_id = (SELECT id FROM ids WHERE tag='P');
SELECT pg_temp.expect('i parent restored', pg_temp.links('U3'), 'unit of -> Test Parent University [parent_organization]');
-- j. The parent renamed: units naming the old name lose the link (they show for review).
UPDATE directory.organization SET name = 'Test Parent Univ', other_names = NULL WHERE record_id = (SELECT id FROM ids WHERE tag='P');
SELECT pg_temp.expect('j renamed parent', pg_temp.links('U3'), '(none)');
SELECT pg_temp.expect('j. operated by too', pg_temp.links('U4'), '(none)');
-- k. The sector boxes read the links: UC Davis now has Test Water Lab.
SELECT pg_temp.expect('k UC Davis units', (SELECT string_agg(u.name, ', ' ORDER BY u.name) FROM directory.relationship x JOIN directory.organization u ON u.record_id = x.from_record_id WHERE x.to_record_id = '00000000-0000-0000-0000-000000000001' AND x.type IN ('unit of','operated by') AND u.name = 'Test Water Lab'), 'Test Water Lab');
