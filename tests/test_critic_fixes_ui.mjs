// Fixes from the 28 Nov 2026 platform review (29 Nov 2026).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {test} from 'node:test';

import {formatFactValue, ownValue} from '../frontend/review.js';
import {SECTIONS, FIELDS} from '../frontend/labels.js';

const review = fs.readFileSync(new URL('../frontend/review.js', import.meta.url), 'utf8');
const page = fs.readFileSync(new URL('../frontend/index.html', import.meta.url), 'utf8').replace(/\r\n/g, '\n');

test('a box never repeats its own name in front of its value', () => {
  assert.equal(formatFactValue(ownValue({member_types: ['mining companies']}, 'Member Types')), 'Mining Companies');
  assert.equal(ownValue('Member Types: mining companies', 'Member Types'), 'mining companies');
  // Several parts keep their names.
  assert.deepEqual(ownValue({member_types: ['a'], count: 3}, 'Member Types'), {member_types: ['a'], count: 3});
  assert.match(review, /formatFactValue\(ownValue\(row\.value, row\.label\)\)/);
});

test('Review speaks plainly: no Light Pull headings, coordinates or multi-location', () => {
  assert.equal(SECTIONS.facts, 'Facts Found');
  assert.equal(FIELDS.commonLightPull, 'Common Fields');
  assert.doesNotMatch(review, /FIELDS\.coordinates|FIELDS\.multiLocation/);
  assert.doesNotMatch(review, /no parent is assumed/);
});

test('a parked record does not say who verified it', () => {
  assert.match(page, /\["Verified by",verified\?t\.reviewed_by:null\]/);
  assert.match(page, /<\$\{RecordTrail\} kind=\$\{kind\} id=\$\{r\.id\} verified=\$\{statusOf\(r\)==="Verified"\}\/>/);
});

test('map cards: titles, Not Found, no agent notes, one date wording', () => {
  const start = page.indexOf('const titleWords=');
  const end = page.indexOf('// An edition\'s dates', start);
  const SMALL_WORDS = new Set(['a', 'an', 'and', 'as', 'at', 'by', 'for', 'in', 'of', 'on', 'or', 'the', 'to', 'with']);
  const capFirst = v => v.charAt(0).toUpperCase() + v.slice(1);
  const {titleWords, withoutAgentNotes} = new Function('SMALL_WORDS', 'capFirst',
    page.slice(start, end) + '; return {titleWords, withoutAgentNotes};')(SMALL_WORDS, capFirst);
  assert.equal(titleWords('Expo/conference'), 'Expo/Conference');
  assert.equal(titleWords('Conference & international trade expo'), 'Conference & International Trade Expo');
  assert.equal(titleWords('not found'), 'Not Found');
  assert.equal(titleWords('eMerge Americas'), 'eMerge Americas');
  assert.equal(withoutAgentNotes('Luanda, Angola (per source context, September 2026 article)'), 'Luanda, Angola');
  assert.equal(withoutAgentNotes('A summit for founders. Speaker details are truncated in the supplied text.'),
    'A summit for founders.');
  assert.match(page, /\/Exact Date Not Found\/\.test\(dates\)&&\/unconfirmed\/i\.test\(e\.date_status\)/);
  assert.doesNotMatch(page, /\|\|"Not found"\]/);
  assert.doesNotMatch(page, /"Not in a hub"/);
});

test('the sign-in pages show the UM6P Global Hubs logo, top left (29 Nov 2026)', () => {
  const auth = fs.readFileSync(new URL('../frontend/auth.html', import.meta.url), 'utf8');
  // On the page's own background: dark lettering, the white-lettered version in dark mode.
  assert.match(auth, /<source srcset="\/um6p-global-hubs-logo-light\.png" media="\(prefers-color-scheme: dark\)">/);
  assert.match(auth, /<img src="\/um6p-global-hubs-logo-dark\.png" alt="UM6P Global Hubs, United States"/);
  assert.match(auth, /\.site-logo\{position:fixed;top:28px;left:32px;line-height:0\}/);
  assert.doesNotMatch(auth, /#27292d/);
  for (const name of ['dark', 'light']) {
    assert.ok(fs.existsSync(new URL(`../frontend/um6p-global-hubs-logo-${name}.png`, import.meta.url)));
  }
});

// ------------------------------------------- the live check of 29 Nov 2026
import {runReasonWords} from '../frontend/discovery.js';
import {needsAttention} from '../frontend/dashboard.js';
import {runHeader} from '../frontend/review.js';

test('why a run stopped short reads in plain words', () => {
  assert.equal(runReasonWords('open-web person fetch/rubric failures: 1 page(s)'), '1 page could not be read');
  assert.equal(runReasonWords('request cap: 3 further candidate(s) held back beyond 10; open-web actor fetch/rubric failures: 5 page(s)'),
    '3 more results were held back (the request keeps at most 10); 5 pages could not be read');
  assert.equal(runReasonWords('max_usd_per_run cap hit: agent run cost $1.0132 exceeded ceiling $1.0000'),
    'It reached its spending limit ($1.01 of $1.00)');
  assert.equal(runReasonWords('1 actor(s) could not be updated'), '1 organization could not be updated');
  const discovery = fs.readFileSync(new URL('../frontend/discovery.js', import.meta.url), 'utf8');
  assert.doesNotMatch(discovery, /orgWords\([\w[\].]*status_reason/);
  assert.doesNotMatch(discovery, /scoreLine\(r\)/);                 // no Relevance score on results
});

test('a cancelled request never needs attention', () => {
  const failed = {runs: [{status: 'failed'}]};
  assert.equal(needsAttention({...failed, status: 'active'}), true);
  assert.equal(needsAttention({...failed, status: 'cancelled'}), false);
});

test('a run header names the record type once and never says AI-Mapped', () => {
  const people = [{candidate_id: 'a', entity_type: 'person', agent_metadata: {}},
    {candidate_id: 'b', entity_type: 'person', agent_metadata: {}}];
  assert.equal(runHeader('discovery_people', people), 'Find New Records · People');
});

test('map cards: Not Found, research notes left out, the name\'s own acronym', () => {
  const start = page.indexOf('const titleWords=');
  const helpers = page.slice(start, page.indexOf('// An edition\'s dates', start));
  const badge = page.slice(page.indexOf('const BADGE_SKIP='), page.indexOf('function CardTags('));
  const SMALL_WORDS = new Set(['a', 'an', 'and', 'of', 'the', 'to']);
  globalThis.ename = e => e.name;
  const {titleWords, withoutAgentNotes, badgeText} = new Function('SMALL_WORDS', 'capFirst',
    helpers + badge + '; return {titleWords, withoutAgentNotes, badgeText};')(SMALL_WORDS, v => v);
  assert.equal(titleWords('In-person'), 'In-Person');
  assert.equal(withoutAgentNotes("A summit for founders, per the source article, with talks."), 'A summit for founders, with talks.');
  assert.equal(withoutAgentNotes("'A premier event,' per the event's Eventbrite listing. It has a dinner."), "'A premier event'. It has a dinner.");
  assert.equal(withoutAgentNotes('About 1,000 founders (per organiser)'), 'About 1,000 founders');
  assert.equal(badgeText({name: 'ANBIS - Africa Now Business & Investment Summit (US 2027)'}), 'ANBIS');
  assert.equal(badgeText({name: 'USBC National Conference'}), 'USBC');
  assert.equal(badgeText({name: 'Africa Business Club Conference (HBS)'}), 'HBS');
  assert.match(page, /const cardValue=v=>/);
  assert.doesNotMatch(page, /Verified, not saved yet/);
  assert.doesNotMatch(page, /"Save to Compass"/);
});

test('a parent\'s units sit in its sector boxes, and a unit names its parent in its info (17 Dec 2026)', () => {
  // Sectors document 2.8 and 2.9: organization info, then one box per sector holding
  // "Units in [sector] (n)" as links; the unit's page shows "Parent:" as a link back.
  assert.match(page, /function SectorBoxes\(\{boxes,onOpen\}\)/);
  assert.match(page, /`Units in \$\{b\.label\}`/);
  assert.match(page, /<div class="mhead">Linked Ecosystem Intelligence<\/div>/);
  assert.match(page, /b\.groups\.map\(g=>html`<div class="sector-box-g" key=\$\{g\.category\}>/);
  assert.match(page, /<\$\{SectorBoxes\} key="sectors"/);
  assert.match(page, /x\.type==="unit_of"\?"Parent:":"Operated by:"/);
  assert.doesNotMatch(page, /title:"Units, by sector"/);
  assert.doesNotMatch(page, /class="hint"> · operated by this organization/);
  // The boxes come before Connections on the organization page.
  assert.ok(page.indexOf('<${SectorBoxes} key="sectors"') < page.indexOf('<${Connections} key="connections" groups=${[\n          {title:"Organizations"'));
});
