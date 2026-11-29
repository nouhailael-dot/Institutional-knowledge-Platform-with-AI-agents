// Fixes from the 28 Nov 2026 platform review (29 Nov 2026).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {test} from 'node:test';

import {formatFactValue, ownValue} from '../frontend/review.js';
import {SECTIONS, FIELDS} from '../frontend/labels.js';

const review = fs.readFileSync(new URL('../frontend/review.js', import.meta.url), 'utf8');
const page = fs.readFileSync(new URL('../frontend/index.html', import.meta.url), 'utf8');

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
