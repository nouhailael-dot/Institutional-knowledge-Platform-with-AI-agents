import assert from 'node:assert/strict';
import fs from 'node:fs';
import {test} from 'node:test';

import {
  ATTEST_SOURCE,
  RECORD_TYPES,
  approveLine,
  canSend,
  boxesLine,
  doneLine,
  historyMeta,
  leftOutLine,
  STATUS,
  confirmLabel,
  costLine,
  defaultImportName,
  draftName,
  EXAMPLE_IMPORT,
  FILTERS,
  filterCount,
  filterRows,
  historyLine,
  infoBoxes,
  manualRecords,
  matchLine,
  missingRequired,
  previewCandidate,
  rowNotes,
  rowSubtitle,
  rowTitle,
  stageable,
  summaryTiles,
  visibleFields,
} from '../frontend/datafeed.js';
import {lightFactRows, lightPullBoxes} from '../frontend/review.js';

const VOCAB = {
  actor_categories: [{code: 'company', label: 'Company / Corporate Organization'},
    {code: 'university_academic', label: 'University / Academic Institution'}],
  category_types: {company: [{code: 'small_mid_size', label: 'SME'}],
    university_academic: [{code: 'university_system', label: 'Main Institution'}]},
  sectors: [{code: 'WATER', label: 'Water'}, {code: 'AGRI', label: 'Agriculture'}],
  topics: [{code: 'WATER', label: 'Water', topic_id: 't1'}],
  regions: [{code: 'midwest_great_lakes', label: 'Midwest / Great Lakes', states: ['KS']}],
  event_types: [{code: 'summit', label: 'Summit'}],
  event_formats: [{code: 'hybrid', label: 'Hybrid'}],
  recurrence: [{code: 'annual', label: 'Annual'}],
  parent_links: [{code: 'unit_of', label: 'Unit of'}],
};
const FIELDS = [
  {key: 'name', header: 'Official name', required: true, categories: []},
  {key: 'actor_category', header: 'Organization Category', required: true, categories: []},
  {key: 'website', header: 'Website', required: false, categories: []},
  {key: 'ownership_and_size', header: 'Company: ownership and size', required: false,
    categories: ['company']},
  {key: 'geographic_focus', header: 'Investor or foundation: geographic focus', required: false,
    categories: ['investor', 'foundation_nonprofit']},
];
const ACTOR_ROW = {
  row_number: 2, status: 'new', errors: [], warnings: [], missing: [],
  match: {kind: 'new'}, values: {'Official name *': 'Prairie Water Lab'},
  payload: {name: 'Prairie Water Lab', actor_category: 'company', category_type: 'small_mid_size',
    city: 'Wichita', state_code: 'KS', country: 'United States', sector_codes: ['WATER', 'AGRI'],
    topic_code: 'WATER', website: 'https://pwl.example', source_url: 'https://pwl.example/about',
    light_pull_values: {funding_signal: 'USDA SBIR Phase I',
      recent_activity: {description: 'Pilot with K-State', date: '2026-05-14'},
      ownership_and_size: 'Private, 25 employees'}},
};

test('three record types, chosen from a dropdown', () => {
  assert.deepEqual(RECORD_TYPES.map(t => t.label), ['Organizations', 'People', 'Events']);
  const source = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  assert.match(source, /<select id="df-record-type"/);
  assert.match(source, /<select id="df-method"/);
  assert.doesNotMatch(source, /df-steps/);
  // Nothing to fill until a type is chosen, then only that type's template.
  assert.match(source, /useState\(""\);/);
  assert.match(source, /Choose a record type/);
  assert.match(source, /templates\/\$\{recordType\}\.xlsx/);
  assert.doesNotMatch(source, /df-templates">\$\{RECORD_TYPES\.map/);
  assert.deepEqual(Object.keys(STATUS), ['invalid', 'new', 'existing', 'possible', 'waiting', 'deleted',
    'merged']);
});

test('summary tiles show every count the preview needs, and flag problems', () => {
  const tiles = summaryTiles({total: 8, valid: 5, needs_correction: 3, new: 2, existing_matches: 1,
    possible_duplicates: 1, already_waiting: 1, missing_optional: 4});
  assert.deepEqual(tiles.map(t => [t.label, t.value]), [
    ['Records', 8], ['Valid', 5], ['Need correction', 3], ['New', 2], ['Existing matches', 1],
    ['Possible duplicates', 1], ['Already in Review Results', 1], ['Match a deleted record', 0],
    ['Merged into another row', 0], ['Missing optional info', 4]]);
  assert.equal(tiles.find(t => t.key === 'needs_correction').tone, 'error');
  assert.equal(summaryTiles({}).find(t => t.key === 'needs_correction').tone, '');
});

test('records already waiting in Review are not counted as sent', () => {
  const counts = {valid: 5, already_waiting: 2};
  assert.equal(stageable(counts), 3);
  assert.equal(confirmLabel(counts), 'Send 3 records to Review Results');
  assert.equal(confirmLabel({valid: 1}), 'Send 1 record to Review Results');
  assert.equal(stageable({valid: 5, already_waiting: 1, deleted_matches: 2}), 2);   // 24 Nov 2026
});

test('filters split the preview by status', () => {
  const rows = [{status: 'new'}, {status: 'invalid'}, {status: 'invalid'}, {status: 'possible'}];
  assert.equal(filterRows(rows, 'all').length, 4);
  assert.equal(filterCount(rows, 'invalid'), 2);
  assert.equal(filterCount(rows, 'waiting'), 0);
});

test('the import name defaults to the file name or a dated manual entry', () => {
  assert.equal(defaultImportName({file: {name: 'Kansas_water-actors.xlsx'}}), 'Kansas water actors');
  assert.equal(defaultImportName({file: null}, new Date('2026-10-26T12:00:00Z')),
    'Manual entry 10/26/2026');
});

test('a match is described with its strength and reason; a new record says nothing', () => {
  assert.equal(matchLine({kind: 'new'}), '');
  assert.equal(matchLine({kind: 'existing', entity_id: 'a', name: 'ADM', score: 1,
    reason: 'same website (adm.com)'}), 'Same as “ADM” (100%) - same website (adm.com)');
  assert.match(matchLine({kind: 'possible', entity_id: 'a', name: 'ADM', score: 0.917}),
    /^Close to “ADM” \(92%\)/);
});

test('the manual form shows a category-specific box only for its categories', () => {
  assert.deepEqual(visibleFields(FIELDS, '').map(f => f.key), ['name', 'actor_category', 'website']);
  assert.ok(visibleFields(FIELDS, 'company').some(f => f.key === 'ownership_and_size'));
  assert.ok(visibleFields(FIELDS, 'foundation_nonprofit').some(f => f.key === 'geographic_focus'));
  assert.ok(!visibleFields(FIELDS, 'company').some(f => f.key === 'geographic_focus'));
});

test('a person is named by first and last name', () => {
  assert.equal(draftName({first_name: 'Ana', last_name: 'Ruiz'}), 'Ana Ruiz');
  assert.equal(draftName({name: 'Prairie Water Lab'}), 'Prairie Water Lab');
  assert.equal(rowTitle({values: {'First name *': 'Ana', 'Last name *': 'Ruiz'}}), 'Ana Ruiz');
});

test('the manual form shows a line under a box only when it matters', () => {
  const src = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  assert.match(src, /field\.hint && html`<small class="df-hint">/);
  assert.doesNotMatch(src, /\$\{field\.description\}/);
});

test('the history lists real imports only; the example is no longer shown (10 Nov 2026)', async () => {
  assert.equal(EXAMPLE_IMPORT.file_name, 'Kansas water organizations.xlsx');
  assert.equal(historyLine(EXAMPLE_IMPORT),
    '4 staged · 3 approved and added · 1 matched to existing · 1 failed validation');
  // A finished import: Stored in the Directory, marked Example, records from the page only.
  const {importResult} = await import('../frontend/datafeed.js');
  assert.equal(importResult(EXAMPLE_IMPORT).label, 'Stored in the Directory');
  assert.equal(EXAMPLE_IMPORT.example, true);
  assert.ok(EXAMPLE_IMPORT.records.every(r => r.name.startsWith('Example ')));
  const page = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  assert.match(page, /if \(!item\.example && !records\[item\.run_id\]\)/);   // never fetched
  assert.match(page, /const rows = shown;/);
  assert.doesNotMatch(page, /exampleRow/);
  const src = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  assert.match(src, /not real data/);
});

test('manual records send only known, filled fields, as text', () => {
  assert.deepEqual(missingRequired(FIELDS, {name: ' '}), ['Official name', 'Organization Category']);
  assert.deepEqual(manualRecords([{name: 'X', website: '', bogus: 'y', sectors: ['Water', 'AGRI']}],
    [...FIELDS, {key: 'sectors'}]), [{name: 'X', sectors: 'Water; AGRI'}]);
});

test('the preview row uses labels, never codes', () => {
  assert.equal(rowSubtitle(ACTOR_ROW, 'actor', VOCAB), 'Company / Corporate Organization · SME · Wichita, KS');
  const event = {payload: {event_type: 'summit', start_date: '2027-04-02', end_date: '2027-04-03',
    location: 'Wichita, KS'}};
  assert.equal(rowSubtitle(event, 'event', VOCAB), 'Summit · 04/02/2027 - 04/03/2027 · Wichita, KS');
  assert.equal(rowSubtitle({payload: {role: 'Professor', affiliation: 'Univ'}}, 'person', VOCAB),
    'Professor · Univ');
});

test('information boxes group a record the way Review does, with a derived region', () => {
  const boxes = infoBoxes(ACTOR_ROW, 'actor', VOCAB, [{key: 'category_type', header: 'Category Type'}]);
  // 820 (27 Nov 2026): topic became sector, so the box is named Sector.
  assert.deepEqual(boxes.map(b => b.title), ['Identity', 'Classification', 'Location',
    'Sector', 'Parent', 'Source']);
  const location = boxes.find(b => b.title === 'Location').items;
  assert.equal(location.find(i => i.label === 'region').value, 'Midwest / Great Lakes');
  assert.equal(boxes.find(b => b.title === 'Sector').items[0].value, 'Water, Agriculture');
  const pending = infoBoxes({payload: {actor_category: 'company'}}, 'actor', VOCAB, []);
  assert.equal(pending[1].items[1].value, 'Pending Classification');
  const noHost = infoBoxes({payload: {name: 'E'}}, 'event', VOCAB, []);
  assert.equal(noHost[0].items[2].value, 'No confirmed host');
});

test('supplied Light Pull values render through Review\'s own boxes', () => {
  const boxes = lightPullBoxes(previewCandidate(ACTOR_ROW), 'company');
  const funding = boxes.common.find(r => r.key === 'funding_signal');
  assert.equal(funding.value, 'USDA SBIR Phase I');
  assert.equal(funding.origin, 'uploaded_document');
  assert.equal(boxes.specific.find(r => r.key === 'ownership_and_size').value,
    'Private, 25 employees');
});

test('the AI completion states its cost before anything is spent', () => {
  assert.equal(costLine({organisations: []}),
    'Every record already has all its boxes; nothing to read.');
  assert.equal(costLine({organisations: [{}, {}, {}], estimated_usd: 0.13,
    per_organisation_usd: 0.0423, basis: 'average of 17 earlier reads'}),
  '3 organizations to read · about $0.13 ($0.042 each: average of 17 earlier reads)');
});

test('import history says what Review decided', () => {
  assert.equal(historyLine({staged: 5, already_awaiting_review: 1, rows_invalid: 2,
    counts: {pending: 2, approved_new: 1, matched_existing: 1, rejected: 1, deferred: 0}}),
  '5 staged · 2 awaiting Review · 1 approved and added · 1 matched to existing · 1 rejected · '
  + '1 already in Review Results · 2 failed validation');
});

test('the page never writes records itself and confirms explicitly', () => {
  const source = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  // Only its own /api/datafeed routes; confirming is a separate, explicit request.
  for (const call of source.matchAll(/api\(`?"?(\/api\/[^"`$]+)/g)) {
    assert.match(call[1], /^\/api\/datafeed\//);
  }
  assert.match(source, /\/confirm`, \{\s*method: "POST"/);
  assert.match(source, /accept_left_out: accept/);
  assert.match(source, /confirmed: agree/);
});

test('the page is in the navigation, between Discovery and Review', () => {
  const index = fs.readFileSync(new URL('../frontend/index.html', import.meta.url), 'utf8');
  // The COMPASS navigation (2026-10-29): [id, label], an icon per id.
  assert.match(index, /\["discovery","Monitor and Update"\],\["datafeed","Data Feed"\],\["review","Review Results"\]/);
  assert.match(index, /datafeed:svg\(/);
  assert.match(index, /import \{createDataFeedPage\} from "\.\/datafeed\.js\?v=\d+[a-z]";/);
  assert.match(index, /<link rel="stylesheet" href="\/datafeed\.css\?v=\d+[a-z]"\/>/);
  // datafeed.js imports review.js under the same version as the page, so it loads once.
  const version = index.match(/review\.js\?v=(\w+)/)[1];
  const source = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  assert.match(source, new RegExp(`review\\.js\\?v=${version}`));
});

test('sentences agree in number and keep their spaces', () => {
  assert.equal(leftOutLine(1), '1 record needs correction and will not be sent. I understand; send the others.');
  assert.equal(leftOutLine(3).slice(0, 25), '3 records need correction');
  assert.equal(doneLine({staged: 1, import_name: 'K', left_out: 1}),
    '1 record now waits in Review Results as “Data Feed import · K”. 1 needed correction and was left out.');
  assert.equal(doneLine({staged: 2, import_name: 'K', already_awaiting_review: 2, left_out: 3}),
    '2 records now wait in Review Results as “Data Feed import · K”. 2 were already waiting in Review Results and '
    + 'not sent again. 3 needed correction and were left out.');
  assert.equal(doneLine({status: 'already_imported'}),
    'This exact file was imported before; nothing was sent twice.');
  const meta = historyMeta({record_type: 'event', method: 'upload', file_name: 'ev.csv',
    uploaded_at: '2026-10-26T12:00:00Z', uploaded_by: 'Ana Ruiz'});
  assert.match(meta, /^Events · ev\.csv · 10\/2[67]\/2026, \d{1,2}:\d{2} [AP]M/);       // date and time
  assert.match(meta, /Uploaded by Ana Ruiz · Sent to Review Results$/);
  assert.match(historyMeta({record_type: 'actor', admission: 'verified'}),
    /Uploaded by Not recorded · Imported as Verified$/);
  // A card verified in Explore and Map is saved through the Data Feed (23 Nov 2026).
  assert.match(historyMeta({record_type: 'event', method: 'map', uploaded_by: 'Zahra El Alami',
    uploaded_at: '2026-11-23T19:16:00Z', admission: 'directory'}),
    /^Events · Saved from Explore and Map · .* · Verified by Zahra El Alami · Stored in the Directory$/);
  assert.equal(boxesLine({name: 'ADM', boxes: ['a']}), 'ADM: 1 empty box');
  assert.equal(approveLine('0.12'), 'I approve spending up to $0.12 on this read.');
});

test('in Review, the empty boxes of an imported record were never looked for', () => {
  const facts = [{fact_key: 'funding_signal', fact_type: 'light_pull', layer: 1,
    collection_state: 'found', value: 'USDA grant'}];
  const imported = {reviewed_payload: {actor_category: 'company'},
    agent_metadata: {facts, data_feed: {import_name: 'K'}, light_pull_read: {}}};
  const row = key => lightFactRows(imported).find(r => r.key === key);
  assert.equal(row('funding_signal').value, 'USDA grant');
  assert.equal(row('recent_activity').state, 'Not Found');
  // Once the Light Pull has read its pages, an empty box is Not Found.
  imported.agent_metadata.light_pull_read = {read_at: '2026-10-26T12:00:00Z'};
  assert.equal(row('recent_activity').state, 'Not Found');
  // A discovery candidate keeps its own rule.
  assert.equal(lightFactRows({reviewed_payload: {actor_category: 'company'},
    agent_metadata: {facts}}).find(r => r.key === 'recent_activity').state, 'Not Found');
});

test('nothing is sent before the source is confirmed; the uploader is the account, never typed', () => {
  const preview = {can_confirm: true, counts: {needs_correction: 0}};
  const base = {preview, name: 'Kansas', attestSource: true,
    admission: 'review', attestAuthorized: false, accept: false};
  assert.ok(canSend(base));
  const src = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  assert.doesNotMatch(src, /id="df-uploader"|uploaded_by: uploader/);
  assert.ok(!canSend({...base, attestSource: false}));
  assert.ok(!canSend({...base, admission: 'verified'}));              // needs the second attestation
  assert.ok(canSend({...base, admission: 'verified', attestAuthorized: true}));
  assert.ok(!canSend({...base, preview: {can_confirm: true, counts: {needs_correction: 2}}}));
  assert.match(ATTEST_SOURCE, /Compass import or a Notion CRM export/);
});

test('a Verified import says what was added and what waits in Review', () => {
  assert.equal(doneLine({admission: 'verified', verified: 2, uploaded_by: 'Ana Ruiz',
    held_for_review: [{row_number: 4, reason: 'x'}], left_out: 1}),
  "2 organizations were added to the Directory as Verified, on Ana Ruiz's attestation. "
  + '1 record waits in Review Results. 1 needed correction and was left out.');
});

test('import history stays with its uploader and links what is incomplete to Review', async () => {
  const {myImports, recordCount, completionCap} = await import('../frontend/datafeed.js');
  const items = [{run_id: 'a', uploaded_by: 'Ismail Sabbar', rows_total: 3}, {run_id: 'b', uploaded_by: 'Nouhaila'},
    {run_id: 'c', uploaded_by: null, staged: 1}];
  assert.deepEqual(myImports(items, ' ismail sabbar ').map((i) => i.run_id), ['a', 'c']);
  assert.deepEqual(myImports(items, '').map((i) => i.run_id), ['c']);
  assert.equal(recordCount(items[0]), '3 records');
  assert.equal(recordCount(items[2]), '1 record');
  assert.equal(completionCap(3), 0.5);
  assert.equal(completionCap(20), 2);
  assert.equal(completionCap(900), 5);
});


test('Import History: search, Category, and a Result that says what Review did', async () => {
  const {importResult, filterImports, DATAFEED_LEAD, IMPORT_NAME_HINT} = await import('../frontend/datafeed.js');
  assert.equal(IMPORT_NAME_HINT, 'This name will be used to identify your import in Import History.');
  assert.match(DATAFEED_LEAD, /Once successfully submitted, your entries will be available in the Ecosystem Directory\.$/);
  assert.deepEqual(importResult({counts: {pending: 3}}), {label: 'Awaiting Review', tone: 'waiting'});
  assert.equal(importResult({counts: {pending: 1, approved_new: 2}}).label, 'Partly Reviewed');
  assert.equal(importResult({counts: {approved_new: 2, rejected: 1}}).label, 'Stored in the Directory');
  assert.equal(importResult({counts: {rejected: 2}}).label, 'Reviewed');
  const items = [{import_name: 'San Francisco Diaspora Event', record_type: 'person'},
    {import_name: 'Energy Optimization Partners', record_type: 'actor'}];
  assert.deepEqual(filterImports(items, 'energy').map(i => i.record_type), ['actor']);
  assert.deepEqual(filterImports(items, '', 'person').map(i => i.import_name), ['San Francisco Diaspora Event']);
  const src = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  for (const words of ['Import Name <span class="df-req">*</span>', 'Record Type <span class="df-req">*</span>',
    'How to Add Records <span class="df-req">*</span>', 'Add Another Record', '"Submit Import"']) {
    assert.ok(src.includes(words), words);
  }
});

test('organizations not in the Directory are flagged with a way to look them up (13 Nov 2026)', async () => {
  const {missingOrganizationsLine, FIND_ORGANIZATION} = await import('../frontend/datafeed.js');
  assert.equal(missingOrganizationsLine([]), '');
  assert.match(missingOrganizationsLine(['UM6P GHUS']), /^1 organization named in these records is not in the Ecosystem Directory yet/);
  assert.match(missingOrganizationsLine(['A', 'B']), /^2 organizations .* are not/);
  assert.equal(FIND_ORGANIZATION, 'ghus:find-organization');
  const src = fs.readFileSync(new URL('../frontend/datafeed.js', import.meta.url), 'utf8');
  assert.equal((src.match(/Find it with a request/g) || []).length, 2);   // after storing, and in Import History
  const page = fs.readFileSync(new URL('../frontend/index.html', import.meta.url), 'utf8');
  assert.match(page, /addEventListener\("ghus:find-organization"/);
  assert.match(page, /cadence:"once"/);
});

test('withdrawing an import says what happens before it is done (13 Nov 2026)', async () => {
  const {withdrawLine} = await import('../frontend/datafeed.js');
  const line = withdrawLine({import_name: 'UM6P GHUS Team Information', counts: {pending: 7}});
  assert.match(line, /^Withdraw “UM6P GHUS Team Information”\? Its 7 records waiting in Review Results are taken off/);
  assert.match(line, /the same file can then be uploaded again/);
  assert.match(withdrawLine({import_name: 'X', counts: {pending: 1}}), /Its record waiting in Review Results is taken off/);
});

// 24 Nov 2026: a record matching one waiting in Pending Deletion is still matched, and flagged.
test('a match to a record waiting for deletion has its own status and filter', () => {
  assert.equal(STATUS.deleted.label, 'Matches a deleted record');
  assert.ok(FILTERS.some(f => f.id === 'deleted'));
  assert.ok(summaryTiles({deleted_matches: 1}).some(t => t.key === 'deleted_matches' && t.value === 1 && t.tone === 'warn'));
});

test('new database: an import partly waiting in Review says so, and Withdraw counts it', async () => {
  const {importResult, withdrawLine} = await import('../frontend/datafeed.js');
  const item = {import_name: 'Labs', admission: 'directory', counts: {pending: 0, in_review: 2}};
  assert.deepEqual(importResult(item), {label: 'Partly in Review', tone: 'partly'});
  assert.match(withdrawLine(item), /Its 2 records waiting in Review/);
  assert.match(withdrawLine({import_name: 'Old', counts: {pending: 1}}), /Its record waiting/);
});

// 8 Dec 2026, the one duplicate rule: a row that is the same record as an earlier row is
// merged into it and sent once; it is not a correction to make.
test('a row merged into an earlier row has its own status, filter and count', () => {
  assert.equal(STATUS.merged.label, 'Merged into another row');
  assert.ok(FILTERS.some(f => f.id === 'merged'));
  assert.ok(summaryTiles({merged: 2}).some(t => t.key === 'merged' && t.value === 2));
  // "valid" no longer counts merged rows, so what is sent is unchanged.
  assert.equal(stageable({valid: 3, merged: 2}), 3);
});

test('after storing, only rows with something to say are listed, each once', () => {
  assert.deepEqual(rowNotes({held_for_review: [{row_number: 2, reason: ''}, {row_number: 3, reason: 'It may be X.'}],
    not_stored: [{row_number: 3, reason: 'It may be X.'}, {row_number: 5, reason: 'Waiting for deletion.'}]})
    .map(row => row.row_number), [3, 5]);
  assert.deepEqual(rowNotes(), []);
});
