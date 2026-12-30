// The GHUS Review screen.
//
// Claude proposes; GHUS decides. Every control here records a human decision as
// a new fact; nothing is overwritten and nothing is deleted. The screen is
// organised as the Architecture V2 Light Pull defines it: Identity &
// Classification, Location & Parent, Sector/Topic & Hub, Light Pull Facts,
// Possible Duplicates, and a collapsed Audit & Details that holds the IDs and
// raw data. Raw UUIDs and debug strings never appear in the main view.
//
// Vocabularies come from taxonomy.js; UI text comes from labels.js. Nothing in
// this file invents a label or a value, and a missing value always says WHICH
// kind of missing it is — Not Found, Not Yet Collected, Not Provided, Pending
// Classification, Not Available, Not Applicable — because those six are not
// interchangeable.

import {
  CATEGORY_LIGHT_ROWS, COMMON_LIGHT_ROWS, MISSING, NON_US_REGION, NOT_APPLICABLE,
  NO_PARENT_TOOLTIP, RETIRED_CATCH_ALL, THEMATIC_SECTORS,
  categoryLabel, categoryOptions, countryOptions, isParentLink, isValidPair,
  linkTypeLabel, normalizeCountry, regionForState, sectorLabel, sectorOptions, setSectors,
  showsRankings, showsTrl, stateCode, stateOptions, typeLabel, typeOptions,
} from "./taxonomy.js?v=20261130a";
import {
  BADGES, BUTTONS, CADENCES, FACTS, FIELDS, QUEUE, SECTIONS, SENTENCES,
  TRIGGERS,
} from "./labels.js?v=20261214a";
import {isoFromUs, usDate, usDateTime} from "./dates.js?v=20261110b";
import {askConfirm} from "./dialog.js?v=20261123a";

export const REVIEW_STATUS_LABELS = {
  pending_review: BADGES.pending,
  parked: BADGES.parked,
  approved: BADGES.verified,
  rejected_by_reviewer: BADGES.rejected,
};
// The counts row (3 Nov 2026 mockup): one card each - icon, number, word and what it
// holds. Parked apart from Pending; Verified and Rejected list the last 30 days.
export const REVIEW_COUNT_STATUSES = ["pending_review", "approved", "parked", "rejected_by_reviewer"];
export const REVIEW_COUNT_CAPTIONS = {
  pending_review: "All pending records for you",
  approved: "Your verified records (last 30 days)",
  parked: "All records you've parked",
  rejected_by_reviewer: "Your rejected records (last 30 days)",
};
// The two Review views (5 Nov 2026 design): record decisions, and hub recommendations.
const REVIEW_TAB_ICONS = {
  queue: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 13 9 5 9-5"/></svg>`,
  hubs: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="5" r="2.5"/><circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="18" r="2.5"/><path d="M10.8 7.2 6.2 15.8M13.2 7.2l4.6 8.6M7.5 18h9"/></svg>`,
};
// Pending Review carries the directory's sign for it (Nouhaila's amber dot); the others
// keep the mockup's check, pause and cross, all in the same circle.
const REVIEW_COUNT_ICONS = {
  pending_review: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4" fill="currentColor" stroke="none"/></svg>`,
  approved: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8.5 12.5 2.5 2.5 4.5-5"/></svg>`,
  parked: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M10 9v6M14 9v6"/></svg>`,
  rejected_by_reviewer: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m9 9 6 6M15 9l-6 6"/></svg>`,
};
// A discovered record is stored "parked" until someone decides; that is the
// agent's default, not a decision, so it reads Pending (see waitingLabel).
export const RECORD_STATUS_LABELS = {
  imported: BADGES.imported,
  verified: BADGES.verified,
  rejected: BADGES.rejected,
};
export const DUPLICATE_LABELS = {
  new: BADGES.newRecord,
  already_exists: BADGES.alreadyExists,
  possible_duplicate: BADGES.possibleDuplicate,
  not_checked: BADGES.notChecked,
};
// Every review_kind the sources emit, with a distinct label each. Two kinds
// never share a label: a reviewer filtering the queue has to be able to tell
// them apart, and "Verified" would read as a decision that has already been
// made rather than one that is waiting.
export const REVIEW_REASON_LABELS = {
  verify_actor: BADGES.awaitingVerification,
  verify_person: BADGES.awaitingPersonVerification,
  verify_event: BADGES.awaitingEventVerification,
  category_doubt: "Category Unsure",
  geocode_failed: BADGES.geocodeFailed,
  hub_needs_review: BADGES.hubNeedsReview,
  hub_assignment: "Hub to Confirm",
  hub_radius_overlap: BADGES.hubRadiusOverlap,
  hub_member_outside_radius: BADGES.hubMemberOutsideRadius,
  hub_center_drift: BADGES.hubCenterDrift,
  hub_proposal: BADGES.hubProposal,
  same_topic_overlap: "Overlaps Another Hub",
  possible_duplicate: BADGES.possibleDuplicate,
  fact_conflict: "Different Value Found",
  actor_update: "Update to Check",
  pending_update: "Change to a GHUS Value",
  // The remaining kinds the review_item CHECK constraint allows. Without these
  // a real queue row would show a raw lower-case code.
  identity: BADGES.identityReview,
  affiliation_change: BADGES.affiliationChange,
  classification: "Category to Confirm",
  geocode: "Location to Confirm",
  new_hub: BADGES.newHubProposal,
  pending_human_update: BADGES.pendingHumanUpdate,
  // Why an item waits for a person, as the review store derives it from what
  // its source recorded (src/review/store.py derive_review_reason). These
  // replace the sources' internal codes - rubric_band, fuzzy_match,
  // relationship_review - which read as nothing to a reviewer.
  borderline_score: "Borderline Score",
  data_feed: "Supplied by GHUS (Data Feed)",
  third_party_page: "Read From Another Site",
  website_unverified: "Website Not Confirmed",
  page_not_organisation: "A Page, Not an Organization",
  focus_unconfirmed: "Sub-topic Not Confirmed",
  thin_evidence: "Too Little Evidence",
  weak_description: "Description Too Thin",
  low_priority: "Low Engagement Priority",
  new_person: "New Person to Confirm",
  new_record: "New Record to Confirm",
  location_unplaced: "Location Not on the Map",
  relationship_check: "Link to Confirm",
  map_agent: "Proposed by Explore and Map",
};

/** One sentence per reason: what the agent could not settle, and so asks you. */
export const REVIEW_REASON_HINTS = {
  borderline_score: "Compass scored it between reject and accept, so a person decides.",
  data_feed: "GHUS supplied it through the Data Feed; a person decides whether it is added.",
  third_party_page: "It was read from a page about the organization on someone else's site, not its own.",
  website_unverified: "The page states no website of its own, so who published it is unconfirmed.",
  page_not_organisation: "The description reads like a web page or portal, not an organization.",
  focus_unconfirmed: "Its own pages do not use the sub-topic words the request asked for.",
  thin_evidence: "Too few of the scoring criteria are evidenced on its page to accept it unseen.",
  weak_description: "The description is missing, too short, or a slogan.",
  low_priority: "Relevant, but its engagement priority is below what accepting it unseen needs.",
  new_person: "People are never added without a person's decision.",
  new_record: "A new record found by discovery, waiting for a decision.",
  possible_duplicate: "It may already be in the Directory; confirm it is new, or the same one.",
  location_unplaced: "Its address could not be placed on the map; give the city and state.",
  relationship_check: "A link between two organizations needs confirming before it is shown.",
  map_agent: "Found by an Explore and Map search, waiting for a decision.",
  verify_actor: "In the Directory but not yet verified for this topic; Deep Pull needs this.",
  category_doubt: "Compass was unsure which organization type fits; choose one.",
  hub_assignment: "The hub this organization was placed in needs confirming.",
  same_topic_overlap: "It sits in two hubs on the same topic; keep the right one.",
  classification: "Its category or type needs a person to confirm.",
  geocode: "Its location was placed, but needs confirming.",
  fact_conflict: "An update found a different value from weaker or older evidence; the map keeps its value until you choose.",
  actor_update: "What an organization update wrote, with its sources. Already in the Directory; say it looks right or flag it.",
  pending_update: "An update found a different value for one GHUS set; GHUS values change only by your decision.",
};

export function reviewReasonHint(value) {
  return REVIEW_REASON_HINTS[value] || "";
}

/**
 * A run in the run filter: what it was, and how many of its items still wait.
 * The trigger is added only when one was recorded - "Manual" is the fallback
 * for an unrecorded trigger, and printed on every run it told a reader nothing
 * (and was wrong for the map's own checks).
 */
export function runOptionLabel(group = {}) {
  const trigger = group.trigger && group.trigger !== "manual" ? group.trigger_label : null;
  const waiting = Number(group.pending_count || 0);
  return [group.label, trigger].filter(Boolean).join(" · ") + (waiting ? ` (${waiting})` : "");
}

/**
 * The reason filter's options: only reasons actually waiting, most first.
 * It used to list every reason that could ever exist (34, from "Hub Center
 * Drift" to "Same Topic Overlap"), most of them never present. A chosen
 * reason stays listed even if nothing matches it any more.
 */
export function reasonOptions(counts = {}, chosen = "all") {
  const rows = Object.entries(counts || {}).filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1] || reviewReasonLabel(a[0]).localeCompare(reviewReasonLabel(b[0])));
  if (chosen && chosen !== "all" && !rows.some(([kind]) => kind === chosen)) rows.push([chosen, 0]);
  return rows;
}
export const RECORD_KIND_LABELS = {actor: BADGES.actor, event: BADGES.event, person: BADGES.person};

export const REJECTION_REASONS = [
  "Not relevant to GHUS sectors",
  "Not an organization / event / person page",
  "Duplicate of an existing record",
  "Outside target geography",
  "Past event with no useful participants",
  "Insufficient evidence on the page",
  "Other",
];

export function reviewStatusLabel(value) {
  return REVIEW_STATUS_LABELS[value] || String(value || "").replaceAll("_", " ");
}

/**
 * Whether a person parked this record: Park in Review (decision "defer"), or
 * Park on its Build the Map card. Anything else still waiting is Pending.
 */
export function isParkedByReviewer(candidate) {
  return candidate?.status === "pending_review"
    && (candidate.decision_kind === "defer" || candidate.agent_metadata?._review === "parked");
}

/** The status word of a record still waiting: Parked when a person parked it, else Pending. */
export function waitingLabel(candidate) {
  return isParkedByReviewer(candidate) ? BADGES.parked : BADGES.pending;
}

export function reviewReasonLabel(value) {
  if (!value) return "";
  return REVIEW_REASON_LABELS[value] || String(value).replaceAll("_", " ");
}

// actor_topic.match_strength and actor_fact.confidence are controlled values
// stored lower case. They are vocabulary, not source data, so they display as
// labels; an unrecognised value is shown as stored rather than guessed at.
export const MATCH_STRENGTH_LABELS = {strong: BADGES.strong, moderate: BADGES.moderate, weak: BADGES.weak};
export const CONFIDENCE_LABELS = {high: BADGES.high, medium: BADGES.medium, low: BADGES.low};

export function matchStrengthLabel(value) {
  const key = String(value || "").toLocaleLowerCase();
  return MATCH_STRENGTH_LABELS[key] || value || MISSING.notFound;
}

export function confidenceLabel(value) {
  const key = String(value || "").toLocaleLowerCase();
  return CONFIDENCE_LABELS[key] || value || null;
}

// Candidate IDs and run UUIDs belong in Audit & Details, never in a queue row
// or a header. This strips them from a run description without touching the
// stored value.
const DISCOVERY_UUID =
  /(?:discovery:|v2-review:)?[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}/gi;

export function reviewRunLabel(source = {}) {
  const raw = String(source.run_label || source.description || source.source_description || "").trim();
  const cleaned = raw
    .replace(DISCOVERY_UUID, "")
    .replace(/\s*·\s*(?=·|$)/g, "")
    .replace(/[\s·:—-]+$/g, "")
    .trim();
  if (cleaned && !/^discovery$/i.test(cleaned)) return cleaned;
  const entity = String(source.entity_type || "").trim().toLocaleLowerCase();
  return entity
    ? `${entity.charAt(0).toLocaleUpperCase() + entity.slice(1)} discovery`
    : "Discovery Run";
}

export function runChip(candidate = {}) {
  const parts = [reviewRunLabel(candidate)];
  const trigger = TRIGGERS[candidate.run_trigger];
  if (trigger) parts.push(trigger);
  if (candidate.run_group_key === "pre_redesign_backlog") parts.push(QUEUE.preRedesignBacklog);
  return parts.join(" · ");
}

export function filterReviewCandidates(candidates, filters = {}) {
  const needle = String(filters.search || "").trim().toLocaleLowerCase();
  return (candidates || []).filter(candidate => {
    if (filters.status === "parked") {
      if (!isParkedByReviewer(candidate)) return false;
    } else if (filters.status === "pending_review") {
      if (candidate.status !== "pending_review" || isParkedByReviewer(candidate)) return false;
    } else if (filters.status && filters.status !== "all" && candidate.status !== filters.status) return false;
    if (filters.entity_type && filters.entity_type !== "all" && candidate.entity_type !== filters.entity_type) return false;
    if (filters.source_run_id && candidate.source_run_id !== filters.source_run_id) return false;
    if (filters.run_group && filters.run_group !== "all" && candidate.run_group_key !== filters.run_group) return false;
    if (filters.review_reason && filters.review_reason !== "all" && candidate.review_reason !== filters.review_reason) return false;
    if (filters.actor_category && filters.actor_category !== "all"
        && String(candidate.reviewed_payload?.actor_category || "") !== filters.actor_category) return false;
    // Search by Keyword: name, topic (the run's name), organization, location, any field.
    return !needle || JSON.stringify([
      candidate.display_name,
      candidate.reviewed_payload?.website,
      candidate.reviewed_payload,
      candidate.run_label,
      candidate.source_description,
    ]).toLocaleLowerCase().includes(needle);
  });
}

/** Queue groups in render order: the backlog first, then one group per run. */
// ------------------------------------------------------------- runs (left panel)
// Review is organised Run Type -> named run -> records -> one record's review.

/** The Request Type dropdown: where results come from (GHUS, 2026-11-01). */
export const RUN_TYPE_OPTIONS = [
  {value: "all", label: "All Requests"},
  {value: "new_requests", label: "Find New Records"},
  {value: "actor_updates", label: "Update Existing Records"},
  {value: "data_feed", label: "Imports"},
];

// A run's own type stays specific; the dropdown groups the three kinds of New Request.
const NEW_REQUEST_TYPES = ["discovery_actors", "discovery_events", "discovery_people"];

/** The dropdown value for a run type, for links that open one run. */
export function runTypeFilter(type) {
  return NEW_REQUEST_TYPES.includes(type) ? "new_requests" : type || "all";
}

const RUN_TYPE_NAMES = {
  discovery_actors: "Find New Records · Organizations", discovery_events: "Find New Records · Events",
  discovery_people: "Find New Records · People", actor_updates: "Update Existing Records", map_checks: "Map Checks",
  data_feed: "Imports",
};

export function runTypeName(type) {
  return RUN_TYPE_NAMES[type] || "Run";
}

/**
 * The named runs for the left panel: of the chosen type, with at least one
 * record in the current queue (status, category and search already applied),
 * newest first. Each carries how many of its records are shown.
 */
export function runsForType(groups = [], candidates = [], runType = "all") {
  const shown = new Map();
  for (const candidate of candidates) {
    shown.set(candidate.run_group_key, (shown.get(candidate.run_group_key) || 0) + 1);
  }
  return groups
    .filter(group => runType === "all" || group.run_type === runType
      || (runType === "new_requests" && NEW_REQUEST_TYPES.includes(group.run_type)))
    .filter(group => shown.get(group.key))
    .map(group => ({...group, shown_count: shown.get(group.key)}));
}

/** "Oct 19, 2026 · 6 pending" - the run's real date and what waits in it. */
export function runMeta(group, status = "pending_review") {
  const word = {pending_review: "pending", approved: "verified", rejected_by_reviewer: "rejected"}[status]
    || "shown";
  return [group.run_date, `${group.shown_count ?? group.pending_count ?? 0} ${word}`]
    .filter(Boolean).join(" · ");
}

/** Records of one run, in queue order. */
export function recordsOfRun(candidates = [], runKey) {
  return runKey ? candidates.filter(candidate => candidate.run_group_key === runKey) : [];
}

/**
 * Who made the record: "Imported" (GHUS supplied it - a Data Feed spreadsheet
 * or form) or "AI-Mapped" (the discovery agent found it). Null for checks the
 * map raised about records already on it.
 */
export function originLabel(candidate) {
  const meta = candidate?.agent_metadata || {};
  // A map's saved cards: "Proposed by Explore and Map" says it already.
  if (meta.data_feed?.method === "map") return null;
  if (meta.data_feed) return "Imported";
  if (["search_candidate", "event_review_queue", "person_review_queue"].includes(meta.source_table)) {
    return "AI-Mapped";
  }
  return null;
}

/**
 * The Deep Pull a reviewer may start once they verified an actor for a sector:
 * that actor and exactly that sector, or null. The backend checks the same
 * gate again before it reads and before it writes.
 */
export function deepPullTarget(candidate) {
  const meta = candidate?.agent_metadata || {};
  if (candidate?.status !== "approved" || meta.source_table !== "review_item"
    || meta.review_kind !== "verify_actor" || !meta.entity_id || !meta.topic_code) return null;
  return {key: `${meta.entity_id}:${meta.topic_code}`, actor_id: meta.entity_id,
    topic: meta.topic_code, name: candidate.display_name || candidate.payload?.name || "This organization"};
}

/**
 * "Run a Deep Pull" at the end of an organization's profile (GHUS, 7 Dec 2026):
 * offered for any organization already in the Directory - its profile, an update
 * or a check on it, or a new one once verified. Returns {key, actor_id, topic,
 * name}, {blocked, name} for an organization not in the Directory yet, or null
 * for a record that is not an organization. Whether GHUS verified it for the
 * sector is the backend's to check, before it reads and again before it writes;
 * a refusal says why.
 */
export function deepPullOffer(candidate) {
  if (candidate?.entity_type !== "actor") return null;
  const meta = candidate.agent_metadata || {};
  const name = candidate.display_name || candidate.payload?.name || "This organization";
  const known = ["review_item", "actor_update"].includes(meta.source_table) && meta.entity_id;
  const actorId = known ? meta.entity_id : candidate.canonical_entity_id;
  if (!actorId) {
    return {name, blocked: "A Deep Pull runs on organizations in the Directory that GHUS "
      + "verified for a sector. Verify this one first; the Deep Pull is offered here afterwards."};
  }
  const topic = meta.topic_code || (meta.sector_codes || [])[0] || null;
  return {key: `${actorId}:${topic || ""}`, actor_id: String(actorId), topic, name};
}

/** The question asked before a Deep Pull runs: what it reads, searches and costs. */
export function deepConfirmText(name, plan = {}) {
  const fields = plan.fields || [];
  const items = fields.map(fieldLabel).join(", ");
  const left = Math.max(0, Number(plan.schema_size || 0) - fields.length);
  return [`Run a Deep Pull for ${name} in ${plan.topic?.name || "this sector"}?`, "",
    `The agent reads its own website for ${fields.length} selected Deep `
      + `${fields.length === 1 ? "item" : "items"}: ${items}. For each item its pages do not state, `
      + `it then searches the web, using only pages that name ${name} in full.`,
    ...(left ? [`The other ${left} Deep ${left === 1 ? "item waits" : "items wait"} for the next Deep Pull.`] : []),
    ...(deepCostLine(plan.cost) ? [deepCostLine(plan.cost)] : []), "",
    "Every value is quoted from the page it came from. Nothing is written yet: what it finds "
      + "is shown here, item by item, and you verify, edit or reject it as one record."].join("\n");
}

/** A Deep value as the text a reviewer edits: one line per item of a list. */
export function deepEditText(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (Array.isArray(value) && value.every(item => typeof item === "string")) return value.join("\n");
  return formatFactValue(value);
}

/** What a Deep Pull found for one box: its new value, or the value already recorded. */
function deepFoundValue(finding = {}) {
  if (finding.proposed?.value != null) return finding.proposed.value;
  if (finding.outcome === "unchanged" && finding.previous?.value != null) return finding.previous.value;
  return null;
}

/**
 * The boxes a reviewer changed, ready to send: {box: text, a list (when the box
 * held a list), or null when they emptied a box that had a value}. Unchanged
 * boxes are left out, so they are written as found, with their sources.
 */
export function deepEdits(check, texts = {}) {
  const edits = {};
  for (const finding of check?.findings || []) {
    const key = finding.field;
    if (!(key in texts)) continue;
    const original = deepFoundValue(finding);
    const text = String(texts[key] ?? "").trim();
    if (text === deepEditText(original).trim()) continue;
    if (!text) { if (original !== null) edits[key] = null; continue; }
    edits[key] = Array.isArray(original)
      ? text.split("\n").map(line => line.trim()).filter(Boolean) : text;
  }
  return edits;
}

/**
 * A Deep Pull waiting for a decision, laid out like the Light Pull boxes
 * (GHUS, 7 Dec 2026): one box per item, its value and the page it came from.
 */
export function deepCheckRows(check, texts = {}) {
  return (check?.findings || []).map(finding => {
    const value = deepFoundValue(finding);
    const edited = finding.field in texts && String(texts[finding.field] ?? "").trim()
      !== deepEditText(value).trim();
    const note = finding.outcome === "unchanged" && value != null
      ? "Already in the Directory; its pages did not state it again."
      : ["conflict", "proposed", "protected"].includes(finding.outcome) && finding.previous?.value != null
        ? `In the Directory now: ${formatFactValue(finding.previous.value)}`
        : "";
    return {key: finding.field, label: fieldLabel(finding.field), value,
      text: finding.field in texts ? texts[finding.field] : deepEditText(value),
      source: finding.proposed?.source_url || null, note, edited, missing: value === null};
  });
}

/** "About $0.04; never more than $0.15." Only from real past reads. */
export function deepCostLine(cost) {
  if (!cost) return "";
  const cap = Number(cost.cap_usd);
  const ceiling = Number.isFinite(cap) && cost.cap_usd != null ? `never more than $${cap.toFixed(2)}` : "";
  if (cost.typical_usd == null) {
    return ceiling ? `No past reads to estimate from; ${ceiling}.` : "";
  }
  return `About $${Number(cost.typical_usd).toFixed(2)}${ceiling ? `; ${ceiling}` : ""}.`;
}

/** What a finished Deep Pull did, in one sentence. */
export function deepResultLine(checked = {}, applied = null) {
  const results = applied?.results || [];
  const written = results.filter(r => r.written);
  const found = written.filter(r => r.actual !== "not_found").length;
  const missing = written.filter(r => r.actual === "not_found").length;
  const failed = results.length - written.length;
  const edited = written.filter(r => r.actual === "edited").length;
  // On the new database a verified Deep Pull is kept with its run (no field for it yet).
  const where = applied?.kept ? "kept with its run" : "written to the Directory";
  const parts = [`Deep Pull verified: ${found} ${found === 1 ? "item" : "items"} ${where}`];
  if (edited) parts.push(`${edited} as you edited ${edited === 1 ? "it" : "them"}`);
  if (missing) parts.push(`${missing} not stated (recorded as Not Found)`);
  if (applied?.review_items) parts.push(`${applied.review_items} waiting in Review Results`);
  if (failed) parts.push(`${failed} could not be written`);
  if (!applied) parts.splice(0, 1, "Deep Pull verified: no page it read or found states the selected items, so nothing was written");
  return `${parts.join(", ")}. Cost $${Number(checked.cost_usd || 0).toFixed(2)}.`;
}

/** A record row's second line: what it is and why it waits. */
/**
 * What every record of a run has in common - its kind and where it came from,
 * e.g. "Event · Proposed by Explore and Map" - said once in the run's header,
 * not under each name (GHUS, 11 Nov 2026). Returns the shared words and each
 * record's own remaining note.
 */
export function sharedRecordNotes(records = []) {
  const parts = records.map(candidate => ({
    id: candidate.candidate_id,
    note: recordRowNote(candidate),
    movable: [RECORD_KIND_LABELS[candidate?.entity_type], originLabel(candidate),
      originReason(candidate)].filter(Boolean),
  }));
  const common = parts.length
    ? parts[0].movable.filter(word => parts.every(row => row.movable.includes(word)
      && row.note.split(" · ").includes(word)))
    : [];
  return {common, own: ownNotes(parts, common)};
}

/** The header's words after the run type, without repeating the kind it names. */
// The kind a run type already names in the plural (29 Nov 2026: "People · Person").
const KIND_IN_PLURAL = {Organization: "organizations", Event: "events", Person: "people"};

export function runHeader(runType, records = []) {
  const named = runTypeName(runType);
  const says = named.toLowerCase();
  const extra = sharedRecordNotes(records).common
    .filter(word => !says.includes(word.toLowerCase())
      && !(KIND_IN_PLURAL[word] && says.includes(KIND_IN_PLURAL[word]))
      // A Find New Records run is what the agents found: "AI-Mapped" says it again.
      && !(String(runType).startsWith("discovery_") && word === "AI-Mapped"));
  return [named, ...extra].join(" · ");
}

function ownNotes(parts, common) {
  return Object.fromEntries(parts.map(row => [row.id,
    row.note.split(" · ").filter(word => !common.includes(word)).join(" · ")]));
}

export function recordRowNote(candidate) {
  const meta = candidate?.agent_metadata || {};
  if (meta.review_kind === "actor_profile") {
    const runs = (meta.update_runs || []).length;
    const changes = (meta.changes || []).length;
    return [`${runs} update${runs === 1 ? "" : "s"}`,
      changes ? `${changes} change${changes === 1 ? "" : "s"} to review` : "nothing to decide"].join(" · ");
  }
  if (meta.source_table === "actor_update") return "Update result · check what it wrote";
  const kind = RECORD_KIND_LABELS[candidate?.entity_type] || candidate?.entity_type || "";
  const origin = originLabel(candidate);
  return [kind, origin, originReason(candidate)].filter(Boolean).join(" · ");
}

// GHUS, 27 Nov 2026: why the agent left a record for a person ("Borderline Score",
// "Too Little Evidence" ...) is not shown. Only where it came from still reads, as
// plain words: proposed by Explore and Map, or supplied through the Data Feed.
const ORIGIN_REASONS = new Set(["map_agent", "data_feed"]);
function originReason(candidate) {
  const reason = candidate?.review_reason;
  return ORIGIN_REASONS.has(reason) ? reviewReasonLabel(reason) : "";
}

export function groupQueue(candidates, groups = []) {
  const byKey = new Map();
  for (const group of groups) byKey.set(group.key, {...group, candidates: []});
  const loose = [];
  for (const candidate of candidates || []) {
    const bucket = byKey.get(candidate.run_group_key);
    if (bucket) bucket.candidates.push(candidate);
    else loose.push(candidate);
  }
  const ordered = [...byKey.values()].filter(group => group.candidates.length);
  if (loose.length) {
    ordered.push({
      key: "unrecorded", label: SENTENCES.noRunRecorded, is_backlog: false,
      trigger_label: null, candidates: loose,
    });
  }
  return ordered;
}

// The category note is no longer typed (4 Nov 2026); Not Applicable still carries
// the one line the classification contract requires, written for the reviewer.
export const NOT_APPLICABLE_NOTE = "No type in its category's list fits.";

export function editableReviewPayload(candidate, draft) {
  const payload = Object.fromEntries((candidate?.editable_fields || [])
    .filter(field => Object.prototype.hasOwnProperty.call(draft || {}, field))
    .map(field => [field, draft[field]]));
  if (String(payload.category_type ?? "") === NOT_APPLICABLE
      && !String(payload.category_note ?? draft?.category_note ?? "").trim()
      && (candidate?.editable_fields || []).includes("category_note")) {
    payload.category_note = NOT_APPLICABLE_NOTE;
  }
  return payload;
}

// Review items about one box's value: the decision is between two values.
export const FACT_REVIEW_KINDS = ["fact_conflict", "pending_update"];

export function isFactReview(candidate) {
  return twoWayKind(candidate) === "fact";
}

/**
 * Review items decided by one of two answers - no rejection reason, no record
 * created: a fact conflict, a proposed link between two actors, or a hub an
 * unassigned actor now fits. null for everything else.
 */
export function twoWayKind(candidate) {
  const meta = candidate?.agent_metadata || {};
  if (meta.source_table === "actor_update") return "update";
  if (meta.source_table !== "review_item") return null;
  if (FACT_REVIEW_KINDS.includes(meta.review_kind)) return "fact";
  if (meta.review_kind === "relationship_review") return "relationship";
  if (meta.review_kind === "hub_assignment" && meta.pipeline?.proposal === "membership") return "hub";
  return null;
}

const TWO_WAY_ANSWERS = {
  fact: ["Use New Value", "Keep Current Value"],
  relationship: ["Confirm the Link", "Not a Link"],
  hub: ["Add to the Hub", "Keep It Out"],
  update: ["Looks Right", "Flag It (Nothing Changes)"],
};

const LINK_WORDS = {
  collaborates_with: "works with", funded_by: "is funded by", unit_of: "is a unit of",
  member_of: "is a member of", operated_by: "is operated by", portfolio_of: "is backed by",
  spinout_of: "is a spin-out of",
};

/** What a link or hub proposal asks, in one sentence, with its evidence. */
export function twoWaySummary(candidate) {
  const meta = candidate?.agent_metadata || {};
  const pipeline = meta.pipeline || {};
  const name = candidate?.display_name || candidate?.reviewed_payload?.name || "This organization";
  if (twoWayKind(candidate) === "relationship") {
    const other = meta.candidate_name || "another organization in the Directory";
    const words = LINK_WORDS[pipeline.proposed_relationship_type] || "is linked to";
    // The stored direction: subject -> object. The item's actor is the subject
    // unless the proposal says otherwise.
    const subjectIsThis = !pipeline.subject_actor_id || pipeline.subject_actor_id === meta.entity_id;
    return {
      question: subjectIsThis ? `${name} ${words} ${other}?` : `${other} ${words} ${name}?`,
      source_url: pipeline.source_url || null,
      detail: pipeline.source_url ? "Read on this page by an organization update."
        : "No source page is recorded for this link, so it can only be refused or left.",
    };
  }
  if (twoWayKind(candidate) === "hub") {
    const evidence = pipeline.deterministic_evidence || {};
    const hub = meta.proposed_hub_name || "a hub";
    return {
      question: `Add ${name} to ${hub}?`,
      source_url: null,
      detail: [evidence.sector_code && `Same sector (${evidence.sector_code})`,
        evidence.distance_miles != null && `${evidence.distance_miles} miles from the centre, `
          + `inside its ${evidence.radius_miles}-mile radius`,
        "it is in no hub of that sector yet"].filter(Boolean).join("; ") + ".",
    };
  }
  return null;
}

// ------------------------------------------------------------ actor updates
// One profile per actor: what its updates found is shown in its own boxes, and
// only the changes that need a person are listed below them.

// ------------------------------------------------- discovered people and events
// The agent's quality checks and the facts it read from the page, each with
// its quote (backend agents/discovery/quality_gates.py and page_facts.py).

const COMPLETENESS_WORDS = {
  complete: "Complete", incomplete: "Incomplete", insufficient: "Not enough to keep",
};
const OUTCOME_WORDS = {
  qualified: "Qualified for Review", needs_research: "Needs More Research", excluded: "Excluded",
};
const TIMING_WORDS = {
  upcoming: "Upcoming", past: "Past", date_unconfirmed: "Date unconfirmed", cancelled: "Cancelled",
};
const CHECK_WORDS = {
  identity: "Identity", source: "Official source", affiliation: "Current affiliation",
  relevance: "GHUS relevance", completeness: "Completeness", freshness: "Date",
  location: "Place or format", profile: "Bio or LinkedIn",
};

/**
 * A list, whatever arrived: staged records stored before 2026-10-24 carried
 * Python's text of a tuple ("('a', 'b')"), and joining that crashed the page.
 */
/** Agent text in the platform's spelling: British "organisation" reads "organization". */
export function usSpelling(text) {
  return typeof text === "string"
    ? text.replace(/\b([Oo])rganis(ation|ations|e|es|ed|ing|er|ers)\b/g, "$1rganiz$2") : text;
}

export function asList(value) {
  if (Array.isArray(value)) return value;
  if (typeof value !== "string" || !value.trim()) return [];
  const text = value.trim();
  if (/^[([]/.test(text)) {
    const items = [...text.matchAll(/'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"/g)]
      .map(m => (m[1] ?? m[2]).replace(/\\(.)/g, "$1"));
    if (items.length) return items;
    if (/^[([]\s*,?\s*[)\]]$/.test(text)) return [];   // an empty tuple or list
  }
  return [text];
}

/** The quality checks of a discovered person or event, or null for anything else. */
export function qualityOf(candidate) {
  const quality = candidate?.agent_metadata?.quality;
  if (!quality || typeof quality !== "object") return null;
  return {
    completeness: quality.completeness || null,
    label: COMPLETENESS_WORDS[quality.completeness] || "Not checked",
    decision: quality.decision || null,
    outcome: OUTCOME_WORDS[quality.outcome] || null,
    whyMatched: usSpelling(quality.why_matched) || null,
    timing: TIMING_WORDS[quality.freshness] || null,
    reasons: asList(quality.reasons).map(usSpelling),
    checks: asList(quality.checks).filter(check => check && typeof check === "object").map(check => ({
      name: CHECK_WORDS[check.name] || check.name,
      state: check.passed === true ? "ok" : check.passed === false ? "missing" : "unknown",
      detail: usSpelling(check.detail) || "",
    })),
    missing: asList(quality.missing_mandatory),
    priorityMissing: asList(quality.missing_priority),
    conflicts: asList(quality.conflicts),
  };
}

// The bio (or the agent's summary) is the person's description, shown at the
// top of the card - not repeated here.
const PERSON_FACT_BOXES = [
  ["linkedin_url", "LinkedIn profile"],
  ["department", "Department or unit"], ["expertise", "Expertise"],
  ["relevant_work", "Relevant projects or work"],
  ["work_location", "Work location"], ["other_affiliations", "Other affiliations"],
  ["um6p_ocp_connection", "UM6P / OCP connection"],
];
const EVENT_FACT_BOXES = [
  ["organizer", "Organizer"], ["format", "Format"], ["event_status", "Status"],
  ["registration_url", "Registration"], ["registration_deadline", "Registration deadline"],
  ["themes", "Themes or agenda"], ["speakers", "Confirmed speakers"],
  ["participating_organizations", "Participating organizations"],
  ["standing_claims", "Stated scale or standing"],
  ["um6p_ocp_involvement", "UM6P / OCP involvement"],
];
const FACT_VALUE_WORDS = {in_person: "In person", online: "Online", hybrid: "Hybrid",
  scheduled: "Scheduled", postponed: "Postponed", cancelled: "Cancelled"};

/** One box per fact the agent reads for this kind of record: value, quote and source. */
export function pageFactBoxes(candidate) {
  const facts = candidate?.agent_metadata?.page_facts || {};
  const evidence = facts.evidence || {};
  const read = candidate?.agent_metadata?.quality || facts.evidence;
  const boxes = candidate?.entity_type === "event" ? EVENT_FACT_BOXES : PERSON_FACT_BOXES;
  return boxes.map(([key, label]) => {
    const value = facts[key];
    const has = value !== null && value !== undefined && value !== "" && !(Array.isArray(value) && !value.length);
    const proof = evidence[key] || {};
    return {
      key, label,
      value: has ? (Array.isArray(value) ? value.join(", ") : FACT_VALUE_WORDS[value] || String(value)) : null,
      link: has && /^https?:\/\//.test(String(value)) ? String(value) : null,
      // A bio is its own quote; it is not shown twice.
      quote: proof.quote && proof.quote !== value ? proof.quote : null,
      source: proof.source_url || null,
      dateRead: proof.date_read ? shortDate(proof.date_read) : null,
      // The agent read the page for it: absent means Not Found; never read, Not Yet Collected.
      state: has ? null : read ? MISSING.notFound : MISSING.notYetChecked,
      dropped: (facts.dropped || []).includes(key),
    };
  });
}

/**
 * What a person does: the bio copied from their page, else the agent's own
 * summary of the page, kept sentence by sentence only where the page supports
 * it (backend page_facts.grounded_sentences). Null when the page gave neither.
 */
export function personDescription(candidate) {
  const facts = candidate?.agent_metadata?.page_facts || {};
  const evidence = facts.evidence || {};
  for (const [key, kind] of [["bio", "Biography from its page"], ["description", "Summary of its page"]]) {
    const text = String(facts[key] ?? "").trim();
    if (text) return {text, kind, source: evidence[key]?.source_url || null};
  }
  const mapBio = String(candidate?.original_payload?.bio ?? "").trim();
  return mapBio ? {text: mapBio, kind: "Biography from Explore and Map", source: null} : null;
}

/** The event Discovery sends to open an actor's update profile here. */
export const OPEN_IN_REVIEW = "ghus:open-review";

export function isUpdateProfile(candidate) {
  return candidate?.agent_metadata?.review_kind === "actor_profile";
}

function shortDate(value) {
  if (value === null || value === undefined || value === "") return "";
  return usDate(value);
}

function clip(text, length = 90) {
  const value = String(text ?? "");
  return value.length > length ? `${value.slice(0, length - 1)}…` : value;
}

/**
 * Two readings of one box, fact by fact: "Employees: 500 → 600", "Customers:
 * added (2000)". Only for values in parts; plain text has no parts to compare.
 */
export function partChanges(previous, current) {
  const isParts = value => value && typeof value === "object" && !Array.isArray(value);
  if (!isParts(previous) || !isParts(current)) return [];
  const show = value => (Array.isArray(value) ? value.join(", ") : String(value));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const out = [];
  for (const key of new Set([...Object.keys(current), ...Object.keys(previous)])) {
    if (key === CARRIED_OVER || FACT_DATE_KEYS.has(key)) continue;
    const before = previous[key], after = current[key];
    const had = before !== null && before !== undefined && before !== "";
    const has = after !== null && after !== undefined && after !== "";
    if (had && has && !same(before, after)) {
      out.push({part: key, kind: "changed", text: `${fieldLabel(key)}: ${show(before)} → ${show(after)}`});
    } else if (!had && has) {
      out.push({part: key, kind: "added", text: `${fieldLabel(key)}: added (${show(after)})`});
    }
  }
  return out;
}

const UPDATE_WORDS = {
  new: "New", changed: "Updated", additional: "More detail", confirmed: "Confirmed",
  no_change: "No change",
  not_found: "Not Found on Its Pages", conflict: "Change to review", proposed: "Change to review",
  protected: "GHUS value kept", not_yet_collected: "Not read",
};

/**
 * What the latest update found for one box: "Updated · Oct 19, 2026 ·
 * Employees: 500 → 600", or "was: …" for a value written as plain text.
 */
export function updateNote(update, value) {
  if (!update) return "";
  const changes = ["changed", "additional"].includes(update.outcome)
    ? partChanges(update.previous_value, value) : [];
  const outcome = update.outcome === "changed" && changes.length
    && changes.every(change => change.kind === "added") ? "additional" : update.outcome;
  const parts = [UPDATE_WORDS[outcome] || outcome, shortDate(update.date)];
  if (changes.length) {
    parts.push(...changes.map(change => change.text));
  } else if (update.outcome === "changed" && update.previous_value !== null
      && update.previous_value !== undefined) {
    parts.push(`was: ${clip(formatFactValue(update.previous_value), 70)}`);
  }
  return parts.filter(Boolean).join(" · ");
}

const CHANGE_CHOICES = {
  fact: [
    {value: "keep_current", label: "Keep Current Value", done: "the current value stays.",
      consequence: "The value in the Directory stays current. The new reading is kept in the history, marked not used."},
    {value: "use_new", label: "Use New Value", primary: true, done: "the new value is now current.",
      consequence: "The new value becomes current through the GHUS fact writer. The previous value stays in the history."},
  ],
  keepBoth: {value: "keep_both", label: "Keep Both Locations", done: "both locations are kept.",
    consequence: "The current location stays primary; the new one is added as an additional location, with its source."},
  relationship: [
    {value: "refuse", label: "Not a Link", done: "no link is recorded.", consequence: "No link is recorded."},
    {value: "confirm", label: "Confirm the Link", primary: true, done: "the link is recorded.",
      consequence: "The link is recorded with its source page."},
  ],
  hub: [
    {value: "refuse", label: "Keep It Out", done: "it stays out of the hub.", consequence: "No membership is added."},
    {value: "confirm", label: "Add to the Hub", primary: true, done: "it is added to the hub.",
      consequence: "The hub membership is added. Nothing is ever removed from a hub here."},
  ],
  category_type: [
    {value: "refuse", label: "Not This Type", done: "the type stays Pending Classification.",
      consequence: "Nothing changes; the type stays Pending Classification."},
    {value: "confirm", label: "Use This Type", primary: true, done: "the Category Type is set.",
      consequence: "The Category Type is set. The category itself does not change."},
  ],
};

const CHOICE_WORDS = {
  keep_current: "Kept the current value", use_new: "Used the new value", keep_both: "Kept both",
  confirm: "Confirmed", refuse: "Refused",
};

function side(fact) {
  if (!fact) return null;
  return {
    value: formatFactValue(fact.value),
    source: present(fact.source_url),
    date: shortDate(fact.date_read),
    confidence: confidenceLabel(present(fact.confidence)),
    // "record": the directory's own column (a description), not a sourced fact.
    setBy: fact.set_by === "ghus_human" ? "GHUS" : fact.set_by === "record" ? "Directory" : "Agent",
  };
}

/** The changes waiting on a profile, each with its two values and its choices. */
export function changeRows(candidate) {
  const meta = candidate?.agent_metadata || {};
  const name = candidate?.display_name || candidate?.reviewed_payload?.name || "This organization";
  return (meta.changes || []).map(change => {
    const base = {id: change.review_item_id, kind: change.kind, topic: change.topic_name || null,
      reason: change.reason || ""};
    if (change.kind === "fact") {
      const difference = partChanges(change.current?.value, change.proposed?.value)
        .map(item => item.text).join(" · ");
      return {...base, field: change.field_key, label: factRowLabel(candidate, String(change.field_key || "")),
        previous: side(change.current), proposed: side(change.proposed), difference,
        choices: [...CHANGE_CHOICES.fact, ...(change.can_keep_both ? [CHANGE_CHOICES.keepBoth] : [])]};
    }
    if (change.kind === "relationship") {
      const other = change.candidate_name || "another organization in the Directory";
      const words = LINK_WORDS[change.relationship_type] || "is linked to";
      const subjectIsThis = !change.subject_actor_id || change.subject_actor_id === meta.entity_id;
      return {...base, label: "Proposed link",
        question: subjectIsThis ? `${name} ${words} ${other}?` : `${other} ${words} ${name}?`,
        source: present(change.source_url),
        reason: change.source_url ? "Named on its own pages by an organization update."
          : "No source page is recorded for this link, so it can only be refused or left.",
        choices: CHANGE_CHOICES.relationship};
    }
    if (change.kind === "category_type") {
      const notApplicable = change.category_type === "not_applicable";
      return {...base, label: "Proposed Category Type",
        question: notApplicable
          ? `None of the ${change.category_label} types fits ${name}. Mark it Not Applicable?`
          : `Is ${name} ${/^[aeiou]/i.test(change.type_label || "") ? "an" : "a"} ${change.type_label}? (${change.category_label})`,
        source: present(change.source_url),
        reason: [change.main_job && `From its own pages: ${change.main_job}`, change.note]
          .filter(Boolean).join(" "),
        choices: CHANGE_CHOICES.category_type};
    }
    const evidence = change.evidence || {};
    return {...base, label: "Proposed hub", question: `Add ${name} to ${change.hub_name || "a hub"}?`,
      source: null,
      reason: [evidence.sector_code && `Same sector (${evidence.sector_code})`,
        evidence.distance_miles != null && `${evidence.distance_miles} miles from the centre`]
        .filter(Boolean).join("; "),
      choices: CHANGE_CHOICES.hub};
  });
}

/**
 * Other items waiting in Review for the same actor on the map - a location
 * check, a hub, its verification - each with its own decision. Listed on the
 * actor's card so one actor reads as one profile, without merging decisions
 * that need their own form.
 */
export function relatedItems(candidates = [], selected) {
  const actorId = selected?.agent_metadata?.entity_id;
  if (!actorId) return [];
  return candidates
    .filter(item => item.candidate_id !== selected.candidate_id
      && item.agent_metadata?.entity_id === actorId)
    .map(item => ({
      id: item.candidate_id,
      label: isUpdateProfile(item) ? "Organization updates" : recordRowNote(item),
      run: item.run_label || "",
    }));
}

/** The changes already decided on this actor, newest first. */
export function decidedChangeRows(candidate) {
  return (candidate?.agent_metadata?.decided_changes || []).map(row => ({
    id: row.review_item_id,
    label: row.field_key ? factRowLabel(candidate, row.field_key) : "Proposal",
    choice: CHOICE_WORDS[row.choice] || row.choice,
    by: row.reviewer, date: shortDate(row.decided_at),
  }));
}

const RUN_STATUS_WORDS = {succeeded: "Completed", attention: "Completed with limits", failed: "Failed"};

function countsLine(counts = {}) {
  const words = [["new", "new"], ["changed", "updated"], ["additional", "more detail"],
    ["confirmed", "confirmed"],
    ["conflict", "to review"], ["protected", "GHUS kept"], ["not_found", "Not Found"]];
  return words.filter(([key]) => counts[key]).map(([key, word]) => `${counts[key]} ${word}`).join(" · ")
    || "nothing new";
}

/** The actor's update runs, newest first: date, name, status and what each found. */
export function updateRunRows(candidate) {
  const meta = candidate?.agent_metadata || {};
  const runs = meta.update_runs || (meta.run_id ? [{
    run_id: meta.run_id, date: candidate.created_at, title: String(candidate.source_description || "")
      .replace(/^(?:Actor|Organization) update:\s*/, ""), status: meta.run_status, pages_read: meta.pages_read || [],
    counts: Object.fromEntries(Object.entries((meta.written || []).reduce((acc, fact) => {
      const key = fact.lifecycle_state === "conflict_flagged" ? "conflict"
        : fact.lifecycle_state === "pending_update" ? "protected"
        : fact.collection_state !== "found" ? "not_found"
        : fact.previous_value != null ? "changed" : "new";
      acc[key] = (acc[key] || 0) + 1;
      return acc;
    }, meta.corroborated ? {confirmed: meta.corroborated} : {}))),
  }] : []);
  return runs.map(run => ({
    id: run.run_id, date: shortDate(run.date), title: run.title || "Untitled request",
    status: RUN_STATUS_WORDS[run.status] || run.status || "",
    summary: countsLine(run.counts), sector: run.topic_name || null,
    pages: (run.pages_read || []).filter(Boolean),
  }));
}

function updateHistoryBlock(html, candidate) {
  const runs = updateRunRows(candidate);
  if (!runs.length) return null;
  return html`<section class="review-section">
    <h3>Update history</h3>
    <p class="review-hint">Every update of this organization, newest first. What they found is
      in its boxes above; earlier values stay in Fact History.</p>
    <ul class="review-update-runs">
      ${runs.map(run => html`<li key=${run.id}>
        <div><strong>${run.title}</strong><span>${[run.date, run.status, run.sector].filter(Boolean).join(" · ")}</span></div>
        <small>${run.summary}${run.pages.length > 0 && html` · pages read:
          ${run.pages.map((url, index) => html`${index ? ", " : " "}<a href=${url} target="_blank"
            rel="noreferrer">${pageLabel(url)}</a>`)}`}</small>
      </li>`)}
    </ul>
  </section>`;
}

function changesBlock(html, candidate, {onDecide, disabled, reviewer, setReviewer}) {
  const rows = changeRows(candidate);
  const decided = decidedChangeRows(candidate);
  if (!rows.length && !decided.length) return null;
  const pending = candidate?.status === "pending_review";
  return html`<section class="review-section review-changes">
    <h3>Changes to Review ${rows.length > 0 && html`<span class="review-chip">${rows.length}</span>`}</h3>
    ${!rows.length && html`<p class="review-hint">Every change has been decided.</p>`}
    ${rows.map(row => html`<div class="review-change" key=${row.id}>
      <div class="review-change-head"><strong>${row.label}</strong>
        ${row.topic && html`<span class="review-chip">${row.topic}</span>`}</div>
      ${row.kind === "fact" ? html`<div class="review-change-values">
          ${[["Current value", row.previous], ["Newly collected", row.proposed]].map(([title, value]) => html`
            <div key=${title}><span class="review-change-label">${title}</span>
              <p>${value ? value.value : MISSING.notFound}</p>
              ${value && html`<small>${value.source
                ? html`<a href=${value.source} target="_blank" rel="noreferrer">Source</a>` : MISSING.notFound}
                ${value.date && ` · read ${shortDate(value.date)}`}${value.confidence && ` · ${value.confidence}`}
                · set by ${value.setBy}</small>`}
            </div>`)}
        </div>`
        : html`<p>${row.question}${row.source && html` <a href=${row.source} target="_blank"
            rel="noreferrer">Open the page</a>`}</p>`}
      ${row.difference && html`<p class="review-change-difference">${row.difference}</p>`}
      ${row.reason && html`<p class="review-hint">${row.reason}</p>`}
      ${pending && html`<div class="review-change-actions">
        ${row.choices.map(choice => html`<button key=${choice.value}
          class=${"btn " + (choice.primary ? "" : "ghost")} disabled=${disabled || !reviewer.trim()}
          onClick=${() => onDecide(row, choice)}>${choice.label}</button>`)}
      </div>`}
    </div>`)}
    ${decided.length > 0 && html`<details class="review-subsection"><summary>${decided.length} decided</summary>
      <ul class="review-evidence">${decided.map(row => html`<li key=${row.id}>
        <strong>${row.label}</strong> <span>${row.choice}</span> <span>${row.by} · ${row.date}</span>
      </li>`)}</ul></details>`}
  </section>`;
}

function twoWayBlock(html, candidate) {
  const summary = twoWaySummary(candidate);
  if (!summary) return null;
  return html`<section class="review-section">
    <h3>${summary.question}</h3>
    <p>${summary.detail}${summary.source_url && html` <a href=${summary.source_url}
      target="_blank" rel="noreferrer">Open the page</a>`}</p>
    <p class="review-hint">${reviewReasonHint(candidate?.agent_metadata?.review_kind)}</p>
  </section>`;
}

/** The two values a fact review decides between, as rows for a table. */
export function factChangeRows(candidate) {
  const change = candidate?.agent_metadata?.fact_change || {};
  const side = (fact, label) => fact ? {
    label,
    value: formatFactValue(fact.value),
    source_url: fact.source_url || null,
    date_read: fact.date_read ? shortDate(fact.date_read) : "—",
    confidence: fact.confidence || "—",
    set_by: fact.set_by === "ghus_human" ? "GHUS" : fact.set_by === "record" ? "The record" : "Agent",
    quote: fact.quote || null,
  } : null;
  // Complete and Update (7 Dec 2026): an event or a person it could not settle.
  const completion = Boolean(candidate?.agent_metadata?.complete_and_update);
  return {
    field: change.field_key || "",
    rows: [side(change.current, "In the Directory now"),
      side(change.proposed, completion ? "Found by Complete and Update" : "Found by the update")]
      .filter(Boolean),
    note: change.note || null,
  };
}

function factChangeBlock(html, candidate) {
  const {field, rows, note} = factChangeRows(candidate);
  const quoted = rows.filter(row => row.quote);
  return html`<section class="review-section">
    <h3>${reviewFieldLabel(field) || "Value"}: which one is right?</h3>
    <table><thead><tr><th></th><th>Value</th><th>Source</th><th>Read</th>
      <th>Confidence</th><th>Set by</th></tr></thead>
    <tbody>${rows.map(row => html`<tr key=${row.label}>
      <th scope="row">${row.label}</th><td>${row.value}</td>
      <td>${row.source_url ? html`<a href=${row.source_url} target="_blank" rel="noreferrer">open</a>` : "—"}</td>
      <td>${row.date_read}</td><td>${row.confidence}</td><td>${row.set_by}</td>
    </tr>`)}</tbody></table>
    ${quoted.map(row => html`<p key=${`q-${row.label}`} class="review-hint">${row.label}, quoted from the page: “${row.quote}”</p>`)}
    ${note && html`<p class="review-hint">${note}</p>`}
    <p class="review-hint">${reviewReasonHint(candidate?.agent_metadata?.review_kind)}</p>
  </section>`;
}

export function canKeepBothLocations(candidate) {
  const meta = candidate?.agent_metadata || {};
  return isFactReview(candidate)
    && (meta.fact_change?.field_key || meta.pipeline?.field_key) === "location";
}

export function decisionOptions(entityType, candidate = null) {
  const twoWay = twoWayKind(candidate);
  if (twoWay) {
    const [yes, no] = TWO_WAY_ANSWERS[twoWay];
    return [
      {value: "new", label: yes},
      {value: "reject", label: no},
      ...(canKeepBothLocations(candidate) ? [{value: "keep_both", label: "Keep Both Locations"}] : []),
      {value: "defer", label: BUTTONS.park},
    ];
  }
  const noun = {actor: "organization", event: "event", person: "person"}[entityType] || "record";
  return [
    {value: "same_existing", label: "Same record"},
    {value: "new", label: `New ${noun}`},
    {value: "reject", label: BUTTONS.reject},
    {value: "defer", label: BUTTONS.park},
  ];
}

export function validateReviewDraft(candidate, draft) {
  const errors = {};
  const payload = editableReviewPayload(candidate, draft);
  // Only what the card lets a person edit can be missing: a link, hub or new-value card
  // on the new database edits nothing, so its record's name is never "required" (10 Dec 2026).
  ["name", ...(candidate?.entity_type === "person" ? ["affiliation", "role"] : [])]
    .filter(field => (candidate?.editable_fields || []).includes(field))
    .forEach(field => {
      if (!String(payload[field] ?? "").trim()) errors[field] = "Required.";
    });
  Object.entries(candidate?.field_constraints || {}).forEach(([field, rules]) => {
    if (rules?.max_length && String(payload[field] ?? "").length > rules.max_length) {
      errors[field] = `Maximum ${rules.max_length} characters.`;
    }
  });
  DATE_FIELDS.forEach(field => {
    const value = String(payload[field] ?? "").trim();
    if (value && !isoFromUs(value)) errors[field] = "Use MM/DD/YYYY.";
  });
  // An event closes on or after the day it starts.
  const start = isoFromUs(String(payload.next_date ?? "").trim()) || String(payload.next_date ?? "");
  const end = isoFromUs(String(payload.end_date ?? "").trim()) || String(payload.end_date ?? "");
  if (!errors.end_date && /^\d{4}-\d{2}-\d{2}$/.test(start) && /^\d{4}-\d{2}-\d{2}$/.test(end)
      && end < start) {
    errors.end_date = "The end date is before the start date.";
  }
  if (candidate?.entity_type === "actor") {
    const category = String(payload.actor_category ?? "").trim();
    const type = String(payload.category_type ?? "").trim();
    // A type always belongs to exactly one category. An incompatible pair can
    // never be saved, in the browser or on the server.
    if (type && !category) errors.actor_category = "Choose the Category first.";
    if (type && category && !isValidPair(category, type)) {
      errors.category_type = "This type belongs to a different Category.";
    }
  }
  return errors;
}
/** Legacy location/link decisions use their own form; new link proposals keep
 * the evidence and relationship type supplied by the actor-update workflow. */
export function reviewItemKind(candidate) {
  const meta = candidate?.agent_metadata;
  if (meta?.source_table !== "review_item") return null;
  if (["geocode", "geocode_failed"].includes(meta.review_kind)) return "location";
  return meta.review_kind === "relationship_review" && !meta.pipeline?.proposed_relationship_type
    ? "relationship" : null;
}

export function canSubmitReviewItem({candidate, kind, reviewer, city, state,
  keepUnlocated, notes, approve, sourceUrl, busy, admissionConfigured}) {
  if (!candidate || candidate.status !== "pending_review" || busy || !admissionConfigured
      || !String(reviewer || "").trim()) return false;
  if (kind === "location") return keepUnlocated ? Boolean(String(notes || "").trim())
    : Boolean(String(city || "").trim() && String(state || "").trim());
  if (kind === "relationship") return approve
    ? /^https?:\/\/\S+/i.test(String(sourceUrl || "").trim()) : true;
  return false;
}

export function pendingCategoryReviews(candidates) {
  return (candidates || []).filter(candidate => candidate?.status === "pending_review"
    && candidate?.agent_metadata?.review_kind === "category_doubt"
    && !candidate?.agent_metadata?.pipeline?.is_true_aggregate
    && String(candidate?.reviewed_payload?.actor_category || "").trim());
}

export function canConfirmCategories({selectedIds, reviewer, busy, admissionConfigured}) {
  return Boolean((selectedIds || []).length && String(reviewer || "").trim()
    && !busy && admissionConfigured);
}

export function canSubmitReview({
  candidate, reviewer, rejectionReason, rejectionOther, decision, decisionKind, targetId,
  busy, admissionConfigured, draftErrors = {},
}) {
  const kind = decisionKind || decision;
  if (!candidate || candidate.status !== "pending_review" || busy || !admissionConfigured
      || !String(reviewer || "").trim() || Object.keys(draftErrors).length) return false;
  if (kind === "keep_both") return canKeepBothLocations(candidate);
  // A profile is marked reviewed once its changes are decided.
  if (isUpdateProfile(candidate) && kind === "new" && (candidate.agent_metadata?.changes || []).length) {
    return false;
  }
  if (twoWayKind(candidate)) return ["new", "reject", "defer"].includes(kind);
  if (kind === "same_existing" && !String(targetId || "").trim()) return false;
  // 12 Nov 2026: rejecting asks "are you sure?" and nothing else; no reason needed.
  return ["same_existing", "new", "reject", "defer"].includes(kind);
}

/**
 * Where a verified record went (24 Nov 2026): merged into the record chosen as the
 * same, or added as a new one. Null for a decision that stores nothing.
 */
export function placedLine({decisionKind, targetId, selected = {}, name = ""} = {}) {
  if (decisionKind === "same_existing") {
    const match = (selected.top_matches || []).find(m => String(m.entity_id) === String(targetId));
    return `Merged into the existing record “${match?.name || "chosen"}” in the Ecosystem Directory, `
      + "which it updated.";
  }
  if (decisionKind === "new" || decisionKind === "keep_both") {
    return `Added to the Ecosystem Directory as “${name || selected.display_name || "this record"}”.`;
  }
  return null;
}

/** A possible duplicate that waits in Pending Deletion (24 Nov 2026): who deleted it,
 * when, until when, and how to bring it back. It cannot be merged into until then. */
export function pendingDeletionNote(match = {}) {
  const gone = match.pending_deletion || {};
  const us = iso => {
    const [y, m, d] = String(iso || "").slice(0, 10).split("-");
    return y && m && d ? `${m}/${d}/${y}` : "";
  };
  const who = gone.deleted_by || "Someone";
  return `${who} deleted this record on ${us(gone.deleted_at)}; it waits in Pending Deletion until `
    + `${us(gone.purge_after)}. ${who} can restore it from Pending Deletion (on the Dashboard) to merge `
    + "this candidate into it; until then, add the candidate as new or defer it.";
}

export function diffFields(candidatePayload, match) {
  const held = match?.payload || match || {};
  const keys = [...new Set([...Object.keys(candidatePayload || {}), ...Object.keys(held)])].sort();
  return keys
    .filter(key => JSON.stringify(candidatePayload?.[key] ?? null) !== JSON.stringify(held[key] ?? null))
    .map(key => ({field: key, candidate: candidatePayload?.[key] ?? null, existing: held[key] ?? null}));
}

/** Every edit the reviewer has made, before and after, for the confirm dialog. */
export function pendingEdits(candidate, draft) {
  const original = candidate?.reviewed_payload || {};
  return (candidate?.editable_fields || [])
    .filter(field => Object.prototype.hasOwnProperty.call(draft || {}, field))
    .map(field => ({field, before: original[field] ?? null, after: draft[field] ?? null}))
    .filter(edit => JSON.stringify(edit.before ?? "") !== JSON.stringify(edit.after ?? ""));
}

const REVIEW_FIELD_LABELS = {
  name: FIELDS.name, actor_category: FIELDS.actorCategory, category_type: FIELDS.categoryType,
  category_note: FIELDS.classificationNote, actor_type: FIELDS.legacyActorType,
  actor_type_raw: "Original Type Evidence", location_city: FIELDS.city, state: FIELDS.state,
  region: FIELDS.region, country: FIELDS.country, website: FIELDS.website,
  description: FIELDS.description, estimated_trl: FIELDS.trl,
  affiliation: "Organization", role: "Title", public_profile_url: "Public Profile",
  research_area: "Relevant Expertise", event_type: "Event Type", next_date: "Date",
  recurring_pattern: "Frequency", sponsoring_orgs: "Organizer",
  thematic_focus: "Sector and Topic", expected_attendance: "Scale Claim",
  access_type: "Access Type", location: "Location",
};

export function reviewFieldLabel(field) {
  return REVIEW_FIELD_LABELS[field]
    || field.replaceAll("_", " ").replace(/\b\w/g, letter => letter.toUpperCase());
}

// Fields the reviewer never edits by hand in the main view: the region is
// derived from the state (D8), and the legacy actor_type lives in Audit only.
export const DERIVED_FIELDS = new Set(["region"]);
export const AUDIT_ONLY_FIELDS = new Set(["actor_type", "actor_type_raw"]);

export function lightPullFacts(candidate) {
  const meta = candidate?.agent_metadata || {};
  if (meta.source_table === "actor_update" && !meta.facts && Array.isArray(meta.written)) {
    // An update result recorded before profiles: what it wrote fills its boxes,
    // each marked with what the update did. Nothing else is inferred.
    return meta.written.map(fact => {
      // A conflict or a change to a GHUS value was not applied: the map kept
      // its value, and this reading is a proposal, never shown as saved.
      const proposal = ["conflict_flagged", "pending_update"].includes(fact.lifecycle_state);
      return {
      fact_key: fact.fact_key, fact_type: "light_pull", layer: 1,
      collection_state: fact.collection_state, value: proposal ? null : fact.value ?? null,
      pending_value: proposal ? fact.value ?? null : null,
      confidence: fact.confidence, source_url: fact.source_url, date_read: fact.date_read
        ? new Date(fact.date_read * 1000).toISOString() : null,
      update: {
        outcome: fact.lifecycle_state === "conflict_flagged" ? "conflict"
          : fact.lifecycle_state === "pending_update" ? "protected"
          : fact.collection_state !== "found" ? "not_found"
          : fact.previous_value != null ? "changed" : "new",
        date: candidate.created_at, previous_value: fact.previous_value ?? null,
      },
    };
    });
  }
  return (meta.facts || [])
    .filter(fact => fact?.fact_type === "light_pull" && Number(fact?.layer) === 1);
}

export function deepPullFacts(candidate) {
  return (candidate?.agent_metadata?.facts || [])
    .filter(fact => fact?.fact_type === "deep_pull" && Number(fact?.layer) === 2);
}

// A fact whose whole meaning is one sentence. Showing the sentence is the point;
// showing {"reason": "..."} around it is noise a reviewer has to read past.
const FACT_PRIMARY_KEYS = [
  "reason", "description", "summary", "text", "value", "name", "statement",
];
// Primary keys that hold an explanation, kept in sentence case (27 Nov 2026).
const SENTENCE_KEYS = new Set(["reason", "description", "summary", "statement", "text"]);

// Dates a fact carries about ITSELF - when it was read, when it was recorded -
// are provenance, and a reviewer reads a box for what it says, not when it was
// fetched. They stay on the stored fact and in Audit & Details; they are not
// printed in front of the value.
const FACT_DATE_KEYS = new Set([
  "date", "date_read", "dateRead", "retrieved_at", "recorded_at", "collected_at",
  "as_of", "timestamp", "fetched_at", "observed_at", "updated_at", "created_at",
]);

// Which parts of a value an earlier reading supplied (backend fact_parts).
const CARRIED_OVER = "carried_over";

/**
 * Short values read as titles in the boxes (GHUS, 27 Nov 2026): "national trade
 * organization" reads "National Trade Organization". Only a short phrase (at most
 * eight words, no sentence) changes; sentences, links and emails keep their case,
 * and a word that already has a capital (UM6P, iPhone, NASA) is left as written.
 */
const MINOR_WORDS = new Set(["a", "an", "and", "as", "at", "by", "for", "from", "in", "into", "of",
  "on", "or", "per", "the", "to", "via", "vs", "with"]);
export function titleCase(text) {
  const value = String(text ?? "");
  const trimmed = value.trim();
  if (!trimmed || /https?:\/\/|www\.|@|\n/i.test(trimmed)) return value;
  const words = trimmed.split(/\s+/);
  // A list written as one text ("corporate members, developers, ..."): each item is a title.
  const items = trimmed.split(/\s*,\s*/);
  if (words.length > 8 && items.length > 1 && !/[.!?;:]/.test(trimmed)
      && items.every(item => item && item.split(/\s+/).length <= 5)) {
    return items.map(item => titleCase(item)).join(", ");
  }
  if (words.length > 8 || /[.!?;:]\s+\S/.test(trimmed) || /[.!?]$/.test(trimmed)) return value;
  return words.map((word, index) => word.split("-").map((piece, i) => {
    // Already has a capital, starts with a number or symbol, or is a code (not_yet_checked).
    if (!/^[a-z]/.test(piece) || /[A-Z_]/.test(piece)) return piece;
    if (index > 0 && i === 0 && MINOR_WORDS.has(piece)) return piece;
    return piece.charAt(0).toUpperCase() + piece.slice(1);
  }).join("-")).join(" ");
}

/** A list of short items, each a title: "corporate members, developers" -> "Corporate Members, Developers". */
function titleList(items) {
  return items.map(item => titleCase(item)).join(", ");
}

/** Turn one key of a fact object into "Label: value", or null if it says nothing. */
function factEntry(key, value) {
  if (value === null || value === undefined) return null;
  if (FACT_DATE_KEYS.has(key) || key === CARRIED_OVER) return null;
  if (Array.isArray(value)) {
    const items = value.map(item => (typeof item === "string" ? item : null)).filter(Boolean);
    if (!items.length) return null;
    return `${fieldLabel(key)}: ${titleList(items)}`;
  }
  if (typeof value === "object") return null;          // nested objects stay out of a one-liner
  const text = String(value).trim();
  if (!text) return null;
  return `${fieldLabel(key)}: ${titleCase(text)}`;
}

/** A fact key as a readable label, reusing the screen's own label rules. */
function fieldLabel(key) {
  return reviewFieldLabel(String(key || ""));
}

/**
 * A recorded fact, readable.
 *
 * Light Pull stores structured values, and dumping them as raw JSON made the
 * boxes unreadable: a reviewer saw `{ "reason": "Found by open-web discovery
 * ..." }` instead of the sentence. So: a single meaningful sentence is shown as
 * itself, a small object becomes "Label: value" lines, and JSON remains only as
 * the last resort for something genuinely structured.
 */
export function formatFactValue(value) {
  if (value === null || value === undefined) return "No value recorded";
  // A value that is a date (an event's next date) reads MM/DD/YYYY; a short phrase
  // reads as a title; a sentence as written.
  if (typeof value === "string") return titleCase(usDate(value));
  if (typeof value !== "object") return String(value);
  // A list box (funding, recent activity, projects - 4 Nov 2026): one line per entry.
  if (Array.isArray(value.entries)) return formatEntries(value.entries);
  if (Array.isArray(value)) {
    if (value.some(item => item && typeof item === "object")) return formatEntries(value);
    const items = value.map(item => (typeof item === "string" ? item.trim() : "")).filter(Boolean);
    return items.length ? titleList(items) : "No value recorded";
  }
  for (const key of FACT_PRIMARY_KEYS) {
    const primary = value[key];
    // An explanation (why it matched, a summary) stays a sentence; a name or value is a title.
    if (typeof primary === "string" && primary.trim()) {
      return SENTENCE_KEYS.has(key) ? primary.trim() : titleCase(primary.trim());
    }
  }
  const entries = Object.entries(value);
  const lines = entries.map(([key, item]) => factEntry(key, item)).filter(Boolean);
  if (lines.length) return lines.join("\n");
  // Everything there was to say was a date. Dumping the JSON would put the
  // timestamp back on screen by the back door.
  if (entries.length && entries.every(([key]) => FACT_DATE_KEYS.has(key))) {
    return "No value recorded";
  }
  try { return JSON.stringify(value, null, 2); } catch { return String(value); }
}

// A funding entry's status, set by the agent from the grant's own dates (6 Nov 2026).
export const FUNDING_STATUS_WORDS = {
  active: "Active", recent_award: "Awarded recently (end not stated)",
  recently_completed: "Recently completed", historical: "Historical",
  undated: "Date not stated",
};

/** "• 03/14/2026 — Opened a pilot · • Amount: $2M · Funder: NSF": each entry on its line. */
export function formatEntries(entries) {
  const lines = (entries || []).map(entry => {
    if (!entry) return "";
    if (typeof entry !== "object") return String(entry).trim();
    const {status, ...rest} = entry;
    const tag = FUNDING_STATUS_WORDS[status] ? `[${FUNDING_STATUS_WORDS[status]}] ` : "";
    if (rest.date && rest.description) return `${tag}${usDate(rest.date)} — ${rest.description}`;
    // A named entry (an initiative, a program): "Name (kind): description" (15 Dec 2026).
    if (rest.name && rest.description) {
      return `${tag}${rest.name}${rest.kind ? ` (${rest.kind})` : ""}: ${rest.description}`;
    }
    const line = formatFactValue(rest).split("\n").join(" · ");
    return line && line !== "No value recorded" ? tag + line : "";
  }).filter(line => line && line !== "No value recorded");
  return lines.length ? lines.map(line => `• ${line}`).join("\n") : "No value recorded";
}

function hostOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch { return ""; }
}

/**
 * The pages a record was found and read on, for "Supporting Sources": title and
 * date only when the source recorded them (never composed); the publisher is
 * the page's own site.
 */
export function supportingSources(candidate) {
  return (candidate?.evidence || []).filter(item => item && item.url).map(item => ({
    url: item.url,
    title: item.title || null,
    publisher: item.publisher || hostOf(item.url),
    date: item.published_at || item.date || null,
    supports: item.supports || "",
  }));
}

/** How COMPASS came to this record: its run, and the search that found it. */
export function identifiedThrough(candidate) {
  const query = candidate?.agent_metadata?.query;
  return [runChip(candidate), query && `Search: “${query}”`].filter(Boolean).join(" · ");
}

function otherHost(source, website) {
  const host = hostOf(source);
  return host && hostOf(website) && host !== hostOf(website) ? host : null;
}

function present(value) {
  return value === null || value === undefined || String(value).trim() === ""
    ? null : String(value).trim();
}

/**
 * The Light Pull rows for this record's category (Appendix D), resolved against
 * the recorded facts.
 *
 * A row with no fact says which kind of missing it is. "Not Found" means the
 * layer ran and found nothing; "Not Yet Collected" means it has not run. The two
 * are never merged, because merging them turns "we have not looked" into
 * "there is nothing there".
 */
export function lightFactRows(candidate) {
  const category = String(candidate?.reviewed_payload?.actor_category || "");
  const facts = new Map();
  for (const fact of lightPullFacts(candidate)) {
    if (fact?.fact_key) facts.set(String(fact.fact_key), fact);
  }
  // An actor's boxes are its recorded facts: a box with no fact was never
  // read (a read that found nothing records Not Found), so it is Not Yet
  // Collected - not Not Found because some other box was read.
  const recordFacts = candidate?.agent_metadata?.source_table === "actor_update";
  // A Data Feed record's boxes are what GHUS supplied: until a Light Pull
  // reads its pages, an empty box was never looked for.
  // So is a held card on the new database (11 Dec 2026), its boxes from its own columns.
  const supplied = Boolean(candidate?.agent_metadata?.data_feed || candidate?.agent_metadata?.from_columns)
    && !candidate?.agent_metadata?.light_pull_read?.read_at;
  const layerRan = facts.size > 0 && !recordFacts && !supplied;
  const pendingByField = new Map((candidate?.agent_metadata?.changes || [])
    .filter(change => change.kind === "fact" && change.field_key)
    .map(change => [String(change.field_key), change]));
  const specific = CATEGORY_LIGHT_ROWS[category] || [];
  return [...COMMON_LIGHT_ROWS, ...specific]
    // D14: TRL is a Startup row only, rankings a University row only. Neither
    // is ever shown — let alone inferred — for any other category.
    .filter(([key]) => key !== "published_stage_or_trl" || showsTrl(category))
    .filter(([key]) => key !== "rankings" || showsRankings(category))
    .map(([key, label]) => {
      const fact = facts.get(key);
      if (!fact) {
        const state = layerRan ? MISSING.notFound : MISSING.notYetChecked;
        // The source, date, confidence and origin columns carry the SAME kind
        // of missing as the row. Saying "Not Found" for a source the layer
        // never went looking for would claim a search that did not happen.
        return {
          key, label, value: null, state, metaState: state,
          source: null, dateRead: null, confidence: null, origin: null,
          update: null, pending: pendingByField.get(key) || null, recordValue: null,
        };
      }
      // The ledger's own vocabulary, from the actor_fact CHECK constraint:
      // 'found', 'not_found', 'not_yet_collected'. A state other than 'found'
      // carries a NULL value by that same constraint, so the row must report
      // which kind of missing it is rather than printing an empty value.
      const missing = String(fact.collection_state || "").toLocaleLowerCase();
      const state = missing === "not_found" ? MISSING.notFound
        : ["not_yet_collected", "not_checked", "not_yet_checked"].includes(missing)
          ? MISSING.notYetChecked
        : null;
      return {
        key, label,
        value: state ? null : fact.value ?? null,
        state,
        // A fact that exists was read from somewhere, so an absent column here
        // genuinely means the layer looked and found nothing to record.
        metaState: state === MISSING.notYetChecked ? MISSING.notYetChecked : MISSING.notFound,
        source: present(fact.source_url),
        // A source that is not its own website (its parent's site, a government
        // or another credible site, read when its own refused): named.
        sourceHost: otherHost(fact.source_url, candidate?.reviewed_payload?.website),
        dateRead: present(fact.date_read),
        confidence: confidenceLabel(present(fact.confidence)),
        origin: present(fact.source_origin),
        // The organisation's own pages the Light Pull read for this box. A
        // "Not Found" with pages listed means those pages were read and none
        // of them states it - never that nobody looked.
        pagesRead: Array.isArray(fact.pages_read) ? fact.pages_read.filter(Boolean) : [],
        // What the latest actor update found for this box, and a change to it
        // still waiting for a decision (shown as proposed, never as saved).
        update: fact.update || null,
        pending: pendingByField.get(key)
          || (fact.pending_value != null ? {proposed: {value: fact.pending_value}} : null),
        kept: fact.pending_value != null,
        recordValue: fact.record_value ?? null,
        fromSector: present(fact.from_sector),
        // From the earlier GHUS profile: a value no read has replaced, or the
        // record beside a box its own pages did not state.
        fromRecord: present(fact.from_record),
        carriedOver: Array.isArray(fact.value?.[CARRIED_OVER]) ? fact.value[CARRIED_OVER] : [],
      };
    });
}

/** The missing state, said plainly ("Not Found"); the pages checked are listed under it. */
export function missingWithPages(row) {
  return row?.state || null;
}

// Common Light Pull keys that are already shown as an editable control in the
// Identity, Location or Sector boxes. Repeating them as a read-only box would
// say the same thing twice, with one copy stale.
const LIGHT_ROWS_SHOWN_AS_CONTROLS = new Set([
  "official_identity", "actor_category_type", "website", "description",
  "location", "parent_connection", "sector_topic", "hub_assignment",
]);

/**
 * The Light Pull information boxes for a record, in two groups.
 *
 * `common` are the Section 5.1 fields every actor has; `specific` are the
 * Section 5.2 fields for this actor's category. Changing the category changes
 * only the second group, and nothing the reviewer has typed is touched.
 */
// Shown elsewhere on an organization's card: why it matched (the bar at the
// bottom), its connections and category boxes (the profile), funding (under Funding).
const SHOWN_ELSEWHERE = new Set(["why_matched", "international_connection", "um6p_ocp_connection",
  "funding_signal"]);

// The boxes a record is not useful without, by category - the same list the
// agent follows up on (ghus-backend light_pull_reader.ESSENTIAL_BOXES).
export const ESSENTIAL_FIELDS = {
  common: ["location", "why_matched"],
  university_academic: ["topic_unit_and_work", "relevant_centers_programs"],
  research_center: ["parent_and_center_type", "topic_research_focus", "active_recent_projects"],
  national_laboratory: ["sponsoring_agency", "topic_program_area"],
  applied_facility: ["facility_type_operator", "testing_demonstration_scope"],
  hospital_clinical: ["clinical_research_focus", "hospital_type_scale"],
  company: ["ownership_and_size", "topic_business_segment_product"],
  startup: ["technology_and_problem", "founding_year_location"],
  innovation_platform: ["platform_type_operator", "platform_offerings"],
  investor: ["investor_type_headquarters", "sector_stage_focus"],
  government: ["jurisdiction_parent_agency", "topic_mandate_program"],
  foundation_nonprofit: ["mission_sector_focus", "relevant_program"],
  association_network: ["association_type", "member_types"],
};

/**
 * How many of the category's essential fields have a value read from a source
 * (6 Nov 2026). It says what is there, not that it is right: completeness is
 * not verification.
 */
export function essentialCompleteness(candidate, category) {
  const resolved = String(category ?? candidate?.reviewed_payload?.actor_category ?? "");
  const keys = [...ESSENTIAL_FIELDS.common, ...(ESSENTIAL_FIELDS[resolved] || [])];
  const rows = new Map(lightFactRows({
    ...candidate,
    reviewed_payload: {...(candidate?.reviewed_payload || {}), actor_category: resolved},
  }).map(row => [row.key, row]));
  // A box with its own place on the card (Why It Matched) is read from its fact.
  const facts = new Map(lightPullFacts(candidate).filter(fact => fact?.fact_key)
    .map(fact => [String(fact.fact_key), fact]));
  const supported = [];
  const missing = [];
  for (const key of keys) {
    const row = rows.get(key);
    const fact = facts.get(key);
    const value = row ? row.value : fact?.value;
    const found = row
      ? !row.state && value !== null && value !== undefined && value !== ""
      : fact?.collection_state === "found" && value !== null && value !== undefined;
    (found ? supported : missing).push(row ? row.label : reviewFieldLabel(key));
  }
  return {supported, missing, total: supported.length + missing.length};
}

export function lightPullBoxes(candidate, category) {
  const resolved = String(
    category ?? candidate?.reviewed_payload?.actor_category ?? "",
  );
  const rows = lightFactRows({
    ...candidate,
    reviewed_payload: {...(candidate?.reviewed_payload || {}), actor_category: resolved},
  });
  const specificKeys = new Set((CATEGORY_LIGHT_ROWS[resolved] || []).map(([key]) => key));
  return {
    common: splitBoxes(rows.filter(row => !specificKeys.has(row.key)
      && !LIGHT_ROWS_SHOWN_AS_CONTROLS.has(row.key))),
    specific: splitBoxes(rows.filter(row => specificKeys.has(row.key))),
  };
}

/**
 * Boxes that held two facts, shown as two boxes (GHUS, 27 Nov 2026): each gets
 * its own label and only its own parts (agents/common/fact_parts.py).
 */
// The sectors these boxes also held are left out: Primary Sector and Other Sectors
// already show them (GHUS, 27 Nov 2026).
export const SPLIT_BOXES = {
  sector_geographic_scope: [["Geographic Scope", ["places"]]],
  sector_stage_focus: [["Stage Focus", ["stages"]]],
  investor_type_headquarters: [["Investor Type", ["investor_type"]], ["Headquarters", ["headquarters"]]],
  jurisdiction_parent_agency: [["Jurisdiction", ["jurisdiction"]], ["Parent Agency", ["parent_agency"]]],
  platform_type_operator: [["Platform Type", ["platform_type"]], ["Operator", ["operator"]]],
  facility_type_operator: [["Facility Type", ["facility_type"]], ["Operator", ["operator"]]],
  parent_and_center_type: [["Parent Organization", ["parent_organization"]], ["Center Type", ["center_type"]]],
  founding_year_location: [["Founding Year", ["founded_year"]], ["Founding Location", ["founded_in"]]],
  hospital_type_scale: [["Hospital Type", ["hospital_type"]], ["Scale", ["beds", "sites", "patients"]]],
  ownership_and_size: [["Ownership", ["ownership", "parent_organization"]],
    ["Size", ["employees", "employees_year", "customers", "customers_year", "sites", "sites_year",
      "revenue", "revenue_year"]]],
};

const emptyPart = value => value === null || value === undefined || value === ""
  || (Array.isArray(value) && !value.length);

// Boxes that only repeat what another box shows (the sectors): not shown.
export const REPEATED_BOXES = new Set(["sector_focus"]);

/** One row per fact: a combined box becomes one row for each of its parts. */
export function splitBoxes(rows) {
  return rows.filter(row => !REPEATED_BOXES.has(row.key)).flatMap(row => {
    const parts = SPLIT_BOXES[row.key];
    if (!parts) return [row];
    const value = row.value && typeof row.value === "object" && !Array.isArray(row.value) ? row.value : null;
    // A value kept as plain text has no parts to split: it stays one box.
    if (!row.state && !value) return [row];
    return parts.map(([label, keys], index) => {
      const own = value ? keys.filter(k => !emptyPart(value[k])) : [];
      const part = {...row, key: `${row.key}.${index}`, label};
      if (row.state) return part;                      // not found: both parts say so
      if (!own.length) return {...part, value: null, state: MISSING.notFound};
      // One part: its value alone ("Mining"); several: "Beds: 120 · Sites: 3".
      return {...part, value: own.length === 1 ? value[own[0]]
        : Object.fromEntries(own.map(k => [k, value[k]]))};
    });
  });
}

export function factHistoryRows(candidate) {
  return (candidate?.agent_metadata?.fact_history || [])
    .filter(fact => fact && fact.fact_key)
    .map(fact => ({
      key: String(fact.fact_key),
      label: factRowLabel(candidate, String(fact.fact_key)),
      value: fact.value ?? null,
      confidence: confidenceLabel(present(fact.confidence)),
      dateRead: present(fact.date_read),
      isCurrent: Boolean(fact.is_current),
      lifecycle: present(fact.lifecycle_state),
    }));
}

function factRowLabel(candidate, key) {
  const category = String(candidate?.reviewed_payload?.actor_category || "");
  const found = [...COMMON_LIGHT_ROWS, ...(CATEGORY_LIGHT_ROWS[category] || [])]
    .find(([rowKey]) => rowKey === key);
  return found ? found[1] : reviewFieldLabel(key);
}

/**
 * Parent organization (decisions D10 and D11).
 *
 * Only Unit of and Operated by are parenthood. Having no parent is a complete,
 * normal state, so an absent parent reads "Not Available" with an explanation —
 * never as a warning or a gap to fill.
 */
export function parentDisplay(candidate) {
  const edges = candidate?.agent_metadata?.relationships || [];
  const parent = edges.find(edge =>
    edge?.direction === "outgoing" && isParentLink(edge.relationship_type));
  if (!parent) {
    return {hasParent: false, missing: MISSING.notAvailable, tooltip: NO_PARENT_TOOLTIP};
  }
  return {
    hasParent: true,
    name: present(parent.counterpart_name) || present(parent.counterpart_id) || MISSING.notProvided,
    linkType: linkTypeLabel(parent.relationship_type),
    source: present(parent.source_url),
  };
}

/** Everything that is not parenthood, read-only in this release (D11). */
export function otherRelationships(candidate) {
  return (candidate?.agent_metadata?.relationships || [])
    .filter(edge => edge && !isParentLink(edge.relationship_type))
    .map(edge => ({
      label: linkTypeLabel(edge.relationship_type),
      direction: edge.direction === "outgoing" ? "to" : "from",
      counterpart: present(edge.counterpart_name) || present(edge.counterpart_id) || MISSING.notProvided,
      counterpartType: present(edge.counterpart_type),
      source: present(edge.source_url),
    }));
}

/**
 * The header's classification and location, with the right missingness for each
 * absent value.
 *
 * The region is always derived from the state (D8). A missing location is "Not
 * Provided" and never "Not Applicable", because an absent city is unknown, not
 * deliberately inapplicable (D9). A legacy NULL type is "Pending
 * Classification" and is never treated as Not Applicable (D4).
 */
export function actorReviewSummary(payload = {}, originalPayload = payload) {
  const category = present(payload.actor_category);
  const type = present(payload.category_type);
  const legacyType = present(originalPayload?.actor_type);
  return {
    actor_category: category,
    actor_category_label: category ? categoryLabel(category) || category : null,
    category_type: type,
    category_type_label: type ? typeLabel(category, type) || type : MISSING.pending,
    category_type_retired: type === RETIRED_CATCH_ALL,
    category_note: present(payload.category_note),
    city: present(payload.location_city) || present(payload.city) || MISSING.notProvided,
    state: present(payload.state) || MISSING.notProvided,
    region: regionForState(payload.state, payload.country),
    country: present(payload.country) || MISSING.notProvided,
    pending_classification: !type,
    legacy_actor_type: legacyType,
  };
}

/** Header badges: record kind, review state and every review reason. */
export function headerBadges(candidate) {
  if (!candidate) return [];
  const badges = [{tone: "kind", label: RECORD_KIND_LABELS[candidate.entity_type] || candidate.entity_type}];
  const recordStatus = RECORD_STATUS_LABELS[String(candidate.record_status || "").toLocaleLowerCase()];
  badges.push(candidate.status === "pending_review" && !recordStatus
    ? {tone: isParkedByReviewer(candidate) ? "parked" : "pending_review", label: waitingLabel(candidate)}
    : {tone: candidate.status, label: recordStatus || reviewStatusLabel(candidate.status)});
  // The review reason ("Borderline Score" ...) is not shown (GHUS, 27 Nov 2026).
  if (candidate.duplicate_state === "possible_duplicate") {
    badges.push({tone: "duplicate", label: BADGES.possibleDuplicate});
  }
  return badges;
}

/**
 * The 965 migrated actors (decision D7). They are Verified, through an honest
 * bootstrap event, with no reviewer and no review date — because none exist.
 * The screen says so rather than inventing either.
 */
export function isMigratedBaseline(candidate) {
  const run = `${candidate?.source_run_id || ""} ${candidate?.source_description || ""}`;
  return /existing_canonical_migration/i.test(run) || candidate?.run_trigger === "migration";
}

/**
 * The options the hub dropdown offers, in the order a reviewer wants them:
 * what the actor already belongs to, then what the rule suggests, then the rest
 * of the live hubs. Each is labelled with which it is, so choosing a suggestion
 * is a deliberate act rather than an accident of ordering.
 *
 * This only ever lists hubs that already exist. A new hub is never created from
 * here; detection proposes one and GHUS decides.
 */
export function hubDropdownOptions(candidate) {
  const metadata = candidate?.agent_metadata || {};
  const seen = new Set();
  const options = [];
  const add = (hub, suffix) => {
    const id = String(hub?.hub_id || "");
    if (!id || seen.has(id)) return;
    seen.add(id);
    const miles = hub.distance_miles != null ? ` · ${hub.distance_miles} mi` : "";
    options.push({hub_id: id, label: `${hub.name || id}${miles}${suffix}`});
  };
  for (const hub of metadata.hub_memberships || []) add(hub, ` · ${BADGES.currentlyAssigned}`);
  for (const hub of metadata.hub_suggestions || []) add(hub, ` · ${BADGES.suggested}`);
  for (const hub of metadata.hubs || []) add(hub, "");
  return options;
}

function decisionKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `review-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function errorMessage(body, status) {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map(item => item.msg).join(" ");
  if (detail?.message) return detail.message;
  return `The request failed (${status}).`;
}

const NEW_SECTOR = "__new_sector__";

async function request(url, options = {}) {
  const response = await fetch(url, options);
  let body = {};
  try { body = await response.json(); } catch {}
  if (!response.ok) throw new Error(errorMessage(body, response.status));
  return body;
}

/**
 * One Light Pull information box.
 *
 * A box is always rendered, even with nothing in it, because the absence of a
 * field is itself the answer and hiding it would make the record look complete.
 * Which KIND of absence it is -- Not Found, Not Yet Collected, Not Applicable --
 * is shown as stated, never substituted.
 */
function pageLabel(url) {
  try {
    const path = new URL(url).pathname.replace(/\/+$/, "");
    return path ? path.split("/").pop().replace(/[-_]+/g, " ") : "Home";
  } catch {
    return "Page";
  }
}

/**
 * A box's value without the box's own name in front of it (29 Nov 2026): a value
 * stored as {member_types: [...]} or "Member Types: ..." read "Member Types:
 * Member Types: ..." under the Member Types label.
 */
export function ownValue(value, label) {
  const name = String(label || "").trim().toLowerCase();
  if (!name || value === null || value === undefined) return value;
  if (typeof value === "string") {
    const text = value.trim();
    return text.toLowerCase().startsWith(name + ":") ? text.slice(name.length + 1).trim() : value;
  }
  if (typeof value !== "object" || Array.isArray(value)) return value;
  const shown = Object.entries(value).filter(([key, item]) => !FACT_DATE_KEYS.has(key)
    && key !== CARRIED_OVER && item !== null && item !== undefined && item !== "");
  return shown.length === 1 && fieldLabel(shown[0][0]).trim().toLowerCase() === name
    ? shown[0][1] : value;
}

/**
 * One Light Pull fact as a row: its name in the label column, the value - and
 * its source - in the value column. What an update found is in Fact History;
 * a value waiting for a decision is shown with it.
 */
function lightLine(html, row) {
  row = {...row, value: ownValue(row.value, row.label)};
  return html`<div class="review-line read" key=${row.key}><b>${row.label}</b>
    <span class="review-value">
      ${row.state ? html`<span class="review-missing">${missingWithPages(row)}</span>`
        : row.kept ? html`<span class="review-missing">The value in the Directory was kept (see Fact History)</span>`
        : formatFactValue(row.value)}
      ${row.update && row.update.outcome === "new" && !row.state && html`<small class="review-added">${
        `Added by the update of ${shortDate(row.update.date)}${row.update.run_title ? ` (${row.update.run_title})` : ""}.`}</small>`}
      ${row.fromSector && html`<small>From its ${row.fromSector} facts.</small>`}
      ${row.fromRecord && html`<small>From the ${row.fromRecord} (not re-read from its pages).</small>`}
      ${row.recordValue != null && html`<small>On the earlier GHUS profile: ${formatFactValue(row.recordValue)}</small>`}
      ${row.carriedOver?.length > 0 && html`<small>Kept from an earlier reading:
        ${row.carriedOver.map(fieldLabel).join(", ")}.</small>`}
      ${row.pending && html`<div class="review-proposed">
        <span>Proposed — Not Yet Decided</span>
        <p>${formatFactValue(row.pending.proposed?.value)}</p>
        <small>Decide under Changes to Review.</small>
      </div>`}
    </span>
  </div>`;
}

/**
 * A group of Light Pull facts as lines: each fact found, then the ones not
 * found named together on one line ("Not Found: Funding, Employees."), with
 * the pages that were checked for them.
 */
function lightLines(html, rows) {
  const shown = rows.filter(row => !row.state || row.pending);
  const missing = rows.filter(row => !shown.includes(row));
  const states = [...new Set(missing.map(row => row.state))];
  const pages = [...new Set(missing.flatMap(row => row.pagesRead || []))];
  return html`<div class="review-fact-lines">
    ${shown.map(row => lightLine(html, row))}
    ${states.map(state => html`<p class="review-hint review-not-found" key=${state}><b>${state}:</b>${" "}
      ${missing.filter(row => row.state === state).map(row => row.label).join(", ")}.</p>`)}
    ${pages.length > 0 && html`<p class="review-hint">Pages checked:
      ${pages.map((url, index) => html`${index ? " · " : " "}<a key=${url} href=${url}
        target="_blank" rel="noreferrer">${pageLabel(url)}</a>`)}</p>`}
  </div>`;
}

function formatSync(lastSync) {
  const row = (lastSync || []).find(item => item.source === "postgresql");
  return row?.last_success_at
    ? usDateTime(row.last_success_at)
    : "";
}

function formatDate(seconds) {
  return seconds ? usDate(seconds) : SENTENCES.noRunRecorded;
}

/**
 * A calendar date, in the reader's locale.
 *
 * Distinct from formatDate, which takes epoch seconds. A subscription's period
 * is a date with no time of day, and parsing "2026-08-30" through the Date
 * constructor would read it as UTC midnight and can show the previous day west
 * of Greenwich. Splitting the parts avoids inventing a time that was never
 * recorded.
 */
function formatDay(value) {
  return usDate(String(value || ""));
}

/** Where a proposed hub sits, in words. */
export function hubProposalPlace(proposal = {}) {
  const place = [proposal.primary_city, proposal.state, proposal.country]
    .map(value => String(value || "").trim()).filter(Boolean).join(", ");
  const key = proposal.dimension_key
    ? `${proposal.dimension || "sector"} ${proposal.dimension_key}` : "";
  return [place || MISSING.notProvided, key].filter(Boolean).join(" · ");
}

/**
 * What the person is deciding on a proposed hub (11 Dec 2026): its name, its radius,
 * the proposed members to add (all ticked at first; untick any that do not belong) and,
 * to reject it, why.
 */
export function hubDraft(proposal = {}) {
  return {
    name: String(proposal.name || ""),
    radius: proposal.radius_miles == null ? "" : String(proposal.radius_miles),
    members: (proposal.members || []).map(member => String(member.actor_id)),
    reason: "",
  };
}

/** Why the button cannot be pressed yet, in words; "" when it can. */
export function hubDecisionProblem(draft = {}, approve = true) {
  if (!approve) return String(draft.reason || "").trim() ? "" : "Say why this hub is not approved.";
  if (!String(draft.name || "").trim()) return "A hub needs a name.";
  const radius = Number(String(draft.radius ?? "").trim());
  if (String(draft.radius ?? "").trim() === "" || !Number.isFinite(radius) || radius <= 0 || radius > 200) {
    return "The radius is more than 0 and at most 200 miles.";
  }
  return "";
}

/** What the server is sent for one hub decision. */
export function hubDecisionBody(draft = {}, approve = true) {
  if (!approve) return {approve: false, confirmed: true, reason: String(draft.reason || "").trim()};
  return {approve: true, confirmed: true, name: String(draft.name || "").trim(),
    radius_miles: Number(String(draft.radius).trim()), members: [...(draft.members || [])]};
}

/**
 * A threshold as "12 of 10 required", so a reader sees the margin.
 *
 * The count alone does not say whether it passed, and the requirement alone
 * does not say by how much.
 */
export function thresholdLabel(count, required) {
  if (count === null || count === undefined) return MISSING.notYetChecked;
  if (required === null || required === undefined) return String(count);
  return `${count} of ${required} required`;
}

/**
 * The recorded explanation of why this record was found.
 *
 * Discovery stores it as a Light Pull fact; only some paths also put it on
 * agent_metadata. Nothing here reconstructs an explanation - if neither holds
 * one, the box says Not Yet Collected rather than inventing search intent.
 */
export function whyMatchedFact(candidate) {
  const fact = (candidate?.agent_metadata?.facts || [])
    .find(item => item?.fact_key === "why_matched" && item?.collection_state === "found");
  const value = fact?.value;
  if (!value || typeof value !== "object") return null;
  return {
    reason: value.reason || null,
    strength: value.strength ?? fact.confidence ?? null,
    date_read: value.date_read || fact.date_read || null,
    source_url: value.source_url || fact.source_url || null,
  };
}

const LONG_FIELDS = /description|activities|approach|summary|constraints|focus|research|category_note|thematic/;

// Fields holding a calendar day: shown and typed as MM/DD/YYYY, kept as ISO.
const DATE_FIELDS = new Set(["next_date", "end_date"]);

function textField(html, candidate, field, value, onChange, disabled, error) {
  if (DATE_FIELDS.has(field)) {
    return html`<label class=${"review-field " + (error ? "invalid" : "")}>
    <span>${reviewFieldLabel(field)}</span>
    <input type="text" inputMode="numeric" placeholder="MM/DD/YYYY" maxLength="10"
      value=${usDate(value ?? "")} disabled=${disabled}
      onInput=${event => onChange(field, isoFromUs(event.target.value) || event.target.value)}/>
    ${error && html`<small class="field-error">${error}</small>`}
  </label>`;
  }
  const long = LONG_FIELDS.test(field);
  const type = field === "estimated_trl" ? "number" : /url|website|profile/.test(field) ? "url" : "text";
  const limit = candidate?.field_constraints?.[field]?.max_length;
  return html`<label class=${"review-field " + (error ? "invalid" : "")}>
    <span>${reviewFieldLabel(field)}</span>
    ${long
      ? html`<textarea rows="3" value=${value ?? ""} maxlength=${limit} disabled=${disabled}
          onInput=${event => onChange(field, event.target.value)}></textarea>`
      : html`<input type=${type} min=${type === "number" ? 1 : undefined}
          max=${type === "number" ? 9 : undefined} maxlength=${limit} value=${value ?? ""}
          disabled=${disabled} onInput=${event => onChange(field, event.target.value)}/>`}
    ${error && html`<small class="field-error">${error}</small>`}
  </label>`;
}

/**
 * A record's draft with Build the Map's display labels as the codes Review's
 * dropdowns hold: "National Laboratory" -> national_laboratory,
 * "Government-Direct" -> government_direct, "Colorado" -> CO, and its first
 * sector ("Energy; Government research") as the primary sector when none is
 * set. Only exact catalog labels are converted; anything else is left as it is.
 */
export function normalizeMapDraft(payload = {}, original = {}) {
  const draft = {...payload};
  const byLabel = (options, value) => {
    const text = String(value ?? "").trim().toLocaleLowerCase();
    return options.find(o => o.value === value || String(o.label).toLocaleLowerCase() === text)?.value;
  };
  if (draft.actor_category) {
    draft.actor_category = byLabel(categoryOptions(), draft.actor_category) || draft.actor_category;
    if (draft.category_type) {
      draft.category_type = byLabel(typeOptions(draft.actor_category), draft.category_type)
        || draft.category_type;
    }
  }
  if (draft.state && !stateOptions().some(o => o.value === draft.state)) {
    draft.state = stateCode(draft.state) || draft.state;
  }
  if (!draft.primary_sector && original?.sector) {
    // The map names sectors in plain words ("Energy"); the database may name the
    // same sector differently ("Energy Transition"), so its code counts too.
    const first = String(original.sector).split(/[;,]/).map(s => s.trim()).find(Boolean) || "";
    const options = sectorOptions();
    const code = options.find(o => o.value.toLocaleLowerCase() === first.toLocaleLowerCase())?.value
      || byLabel(options, first);
    if (code) draft.primary_sector = code;
  }
  return draft;
}

/**
 * An event's and a person's card rows: named and ordered as a Build the Map
 * result shows them (index.html MFIELDS), with Review's capitalisation. Each is
 * [field, label, page facts that can stand for it]. A field Review may edit is
 * always shown, to be filled in; any other only when it has a value - the
 * record's own, else Build the Map's, else what the agent read from its page.
 */
const CARD_FIELDS = {
  event: [["event_type", "Event Type"], ["next_date", "Start Date"], ["end_date", "End Date"],
    ["date_status", "Status", ["event_status"]],
    ["event_format", "Format", ["format"]], ["location", "Location"], ["organizer", "Organizer", ["organizer"]],
    ["recurring_pattern", "Frequency"], ["previous_edition", "Previous Edition"],
    ["expected_attendance", "Scale"], ["audience", "Audience"], ["sector", "Sector"],
    ["thematic_focus", "Topic"], ["match_explanation", "Why It Matched"],
    ["_um6p_ocp", "UM6P/OCP Connection", ["um6p_ocp_involvement"]], ["sponsoring_orgs", "Sponsors"],
    ["access_type", "Access"]],
  person: [["role", "Title"], ["affiliation", "Organization"],
    ["organization_location", "Location", ["work_location"]],
    ["affiliation_note", "Affiliation", ["department", "other_affiliations"]],
    ["research_area", "Expertise", ["expertise"]], ["work_evidence", "Relevant Work", ["relevant_work"]],
    ["_um6p_ocp", "UM6P/OCP Connection", ["um6p_ocp_connection"]]],
};
/**
 * The field a card row is edited as (12 Nov 2026: "all boxes here should be
 * editable"). A row shown under the map's own name is saved under the field
 * the backend keeps; Status and Why It Matched stay read-only (worked out, not
 * entered).
 */
export const EDIT_AS = {
  event: {_um6p_ocp: "um6p_ocp_involvement"},
  person: {organization_location: "work_location", affiliation_note: "department",
    work_evidence: "relevant_work", _um6p_ocp: "um6p_ocp_connection"},
};
function editField(candidate, field) {
  return EDIT_AS[candidate?.entity_type]?.[field] || field;
}

/**
 * The value each editable card box starts with when the record has none of its
 * own: what the card already shows (the map's or the page's reading). Kept apart
 * so an untouched box is not sent as a reviewer's edit.
 */
export function profilePrefill(candidate, draft = {}) {
  const editable = new Set(candidate?.editable_fields || []);
  const filled = {};
  for (const [field, , factKeys] of CARD_FIELDS[candidate?.entity_type] || []) {
    const target = editField(candidate, field);
    if (!editable.has(target) || DATE_FIELDS.has(target)) continue;
    const current = draft[target];
    if (current !== undefined && current !== null && String(current).trim() !== "") continue;
    const value = profileValue(candidate, draft, field, factKeys);
    if (value !== null && value !== undefined && String(value).trim() !== "") filled[target] = String(value);
  }
  return filled;
}

// 12 Nov 2026 (GHUS): every data value starts with a capital letter -
// "Conference", not "conference". Text values only; codes and links never.
const CAPITALIZE = {
  event: ["event_type", "event_format", "recurring_pattern", "access_type", "audience", "sector",
    "expected_attendance", "thematic_focus", "date_status"],
  person: ["role", "research_area", "department"],
};
export function capitalizeData(entityType, payload = {}) {
  const out = {...payload};
  for (const field of CAPITALIZE[entityType] || []) {
    const value = out[field];
    if (typeof value === "string" && /^[a-z]/.test(value) && !/^https?:/.test(value)) {
      out[field] = value.charAt(0).toUpperCase() + value.slice(1);
    }
  }
  return out;
}

/** The reviewer's edits: a box still holding its starting value is not one. */
export function changedOnly(payload, prefill = {}) {
  return Object.fromEntries(Object.entries(payload || {})
    .filter(([field, value]) => !(field in prefill) || prefill[field] !== value));
}

// A person has no website of their own: these two take its place, under Name.
export const PERSON_LINK_FIELDS = [["public_profile_url", "Public Profile"],
  ["linkedin_url", "LinkedIn", ["linkedin_url"]]];

/** The rows a record's card already shows, so they are not listed again. */
function cardRows(entityType) {
  return [...(CARD_FIELDS[entityType] || []), ...(entityType === "person" ? PERSON_LINK_FIELDS : [])];
}

/** A person's own page for the card's first line: the public profile, else LinkedIn. */
export function personLink(candidate, draft) {
  return PERSON_LINK_FIELDS.map(([field, , facts]) => profileValue(candidate, draft, field, facts))
    .find(value => /^https?:\/\//.test(String(value || ""))) || null;
}
const CARD_DATE_FIELDS = new Set(["next_date", "end_date", "previous_edition"]);
const CARD_CAPITALIZED = new Set(["event_type", "date_status", "event_format", "recurring_pattern", "sector"]);

/**
 * The value a card row shows when Review does not edit it: the record's own,
 * else Build the Map's (its UM6P/OCP state as Build the Map words it), else the
 * fact the discovery agent read from the page, else - for Why It Matched - the
 * agent's own reason. Null when none has one; nothing is composed.
 */
export function profileValue(candidate, draft, field, factKeys = []) {
  const original = candidate?.original_payload || {};
  const has = value => value !== null && value !== undefined && value !== ""
    && !(Array.isArray(value) && !value.length);
  if (field === "_um6p_ocp" && original.um6p_ocp_status) {
    return original.um6p_ocp_status === "found"
      ? `Found — ${original.um6p_ocp_detail || "details not recorded"}` : null;
  }
  for (const value of [draft?.[field], original[field]]) {
    if (has(value)) {
      const text = Array.isArray(value) ? value.filter(Boolean).join(", ") : value;
      if (CARD_DATE_FIELDS.has(field)) return usDate(text);
      return CARD_CAPITALIZED.has(field) && typeof text === "string"
        ? text.charAt(0).toUpperCase() + text.slice(1) : formatCardValue(text);
    }
  }
  const facts = Object.fromEntries(pageFactBoxes(candidate).map(box => [box.key, box]));
  for (const key of factKeys) {
    if (facts[key] && !facts[key].state) return facts[key].value;
  }
  if (field === "match_explanation") return qualityOf(candidate)?.whyMatched || null;
  if (field === "sector") {
    return (candidate?.agent_metadata?.sector_codes || []).map(sectorLabel).join(", ") || null;
  }
  return null;
}

/** The Category filter is for organizations: shown once Organizations (or Organization Updates) is chosen. */
export function showsCategoryFilter(filters = {}) {
  return filters.entity_type === "actor" || filters.run_type === "actor_updates";
}

/** One row of an event's or person's card (CARD_FIELDS); `always` shows Not Found when empty. */
function profileRow(html, candidate, draft, [field, label, factKeys], {edit, disabled, errors, always = false}) {
  const target = editField(candidate, field);
  if ((candidate?.editable_fields || []).includes(target)) {
    return cardField(html, candidate, target, draft[target], edit, disabled, errors[target], label);
  }
  const value = profileValue(candidate, draft, field, factKeys);
  if (!value) return always ? cardLine(html, label, "") : null;
  return /^https?:\/\//.test(String(value))
    ? cardLine(html, label, html`<a href=${value} target="_blank" rel="noreferrer">${value}</a>`)
    : cardLine(html, label, value);
}

/**
 * One "Label: value" line of a record card - the value editable in place when
 * Review may change it, read-only otherwise. A calendar day reads MM/DD/YYYY.
 */
export function cardField(html, candidate, field, value, onChange, disabled, error, label) {
  const name = label || reviewFieldLabel(field);
  if (!(candidate?.editable_fields || []).includes(field)) {
    // The website opens from its own box (GHUS, 27 Nov 2026).
    if (field === "website" && /^https?:\/\//i.test(String(value || ""))) {
      return cardLine(html, name, html`<a href=${value} target="_blank" rel="noreferrer">${value}</a>`);
    }
    // A record's own name, text and contact details keep exactly what was written.
    if (AS_WRITTEN_FIELDS.has(field)) return cardLine(html, name, formatCardValue(value, {asWritten: true}));
    return cardLine(html, name, DATE_FIELDS.has(field) ? usDate(value ?? "") : formatCardValue(value));
  }
  const long = LONG_FIELDS.test(field);
  const isDate = DATE_FIELDS.has(field);
  const limit = candidate?.field_constraints?.[field]?.max_length;
  const set = event => onChange(field, isDate
    ? (isoFromUs(event.target.value) || event.target.value) : event.target.value);
  return html`<label key=${field} class=${"review-line" + (long ? " long" : "") + (error ? " invalid" : "")}>
    <b>${name}</b>
    <span class="review-value">
      ${long
        ? html`<textarea class="review-inline" rows=${textRows(value)} value=${value ?? ""} maxlength=${limit}
            disabled=${disabled} placeholder=${MISSING.notFound} onInput=${set}></textarea>`
        : html`<input class="review-inline" value=${isDate ? usDate(value ?? "") : value ?? ""}
            maxlength=${limit} disabled=${disabled} inputMode=${isDate ? "numeric" : undefined}
            placeholder=${isDate ? "MM/DD/YYYY" : MISSING.notFound} onInput=${set}/>`}
      ${error && html`<small class="field-error">${error}</small>`}
    </span>
  </label>`;
}

/**
 * Rows for a text box that shows all of its text: about 80 characters a line,
 * never fewer than two. Browsers that size a box to its content
 * (field-sizing, review.css) grow it as the reviewer types.
 */
export function textRows(value) {
  const text = String(value ?? "");
  const lines = text.split("\n").reduce((sum, line) => sum + Math.max(1, Math.ceil(line.length / 80)), 0);
  return Math.min(24, Math.max(2, lines));
}

/** A read-only label / value row; an empty value says Not Found, never blank. */
// The match badge is the overall fit (relevance): strong, moderate or weak.
export const MATCH_STRENGTH_CLASSES = {strong: "verified", moderate: "pending_review", weak: "parked"};

/** Why GHUS should care, as the scoring evidenced it (4 Nov 2026): the request fit,
 *  the value for GHUS, what a person should check, and the two scores. */
export function ghusFitRows(fit) {
  if (!fit || typeof fit !== "object") return [];
  const list = value => (Array.isArray(value) ? value : []).map(usSpelling).filter(Boolean);
  // The relevance and engagement scores are not shown (GHUS, 27 Nov 2026).
  return [
    ["Fits the Request", list(fit.fits)],
    ["Value for GHUS", list(fit.value)],
    ["To Check", list(fit.concerns)],
  ];
}

function ghusFitLines(html, fit, source) {
  // A row the page gave nothing for is left out, not shown as Not Found.
  const rows = ghusFitRows(fit).filter(([, items]) => items.length);
  return rows.map(([label, items], index) => cardLine(html, label,
    html`<ul class="review-fit-list">${items.map((item, i) => html`<li key=${i}>${item}</li>`)}</ul>`,
    index === 0 ? source : null));
}

export function cardLine(html, label, value, extra = null) {
  return html`<div class="review-line read" key=${label}><b>${label}</b>
    <span class="review-value">${value || html`<span class="review-missing">${MISSING.notFound}</span>`}${
      extra || ""}</span></div>`;
}

// Fields shown exactly as written, never re-cased (27 Nov 2026).
const AS_WRITTEN_FIELDS = new Set(["name", "full_name", "description", "ghus_notes", "website",
  "email", "linkedin_url", "profile_url", "alt_names", "alternate_names", "title"]);

function formatCardValue(value, {asWritten = false} = {}) {
  if (value === null || value === undefined || value === "") return "";
  if (asWritten) return Array.isArray(value) ? value.filter(Boolean).join(", ") : String(value);
  return Array.isArray(value) ? titleList(value.filter(Boolean).map(String)) : formatFactValue(value);
}

// No "Source" under each box (GHUS, 27 Nov 2026): the pages read are listed once,
// under Sources at the end of the record.
function sourceLink(_html, _url) {
  return null;
}

/**
 * Who decides, until sign-in attaches it to the user: the name typed earlier in
 * this browser for Review, else the one typed for the Data Feed. Empty when
 * neither is known - only then does Review ask for it.
 */
const NOTES_DRAFT = "ghus.review.notesDraft:";
/** GHUS Notes typed in Review are kept in this browser until the decision is made. */
export function notesDraft(candidateId) {
  try { return window.localStorage.getItem(NOTES_DRAFT + candidateId); } catch { return null; }
}
export function keepNotesDraft(candidateId, text) {
  try {
    if (text) window.localStorage.setItem(NOTES_DRAFT + candidateId, text);
    else window.localStorage.removeItem(NOTES_DRAFT + candidateId);
  } catch { /* a private window keeps nothing */ }
}

/** What Verify does with this record: add it, or merge it into a duplicate. */
export function verifyKind(decisionKind) {
  return ["same_existing", "keep_both"].includes(decisionKind) ? decisionKind : "new";
}

/** Why Save Edits and Verify are unavailable, in words: "Start Date: Use MM/DD/YYYY." */
export function blockedReason(draftErrors = {}) {
  return Object.entries(draftErrors)
    .map(([field, message]) => `${reviewFieldLabel(field)}: ${message}`).join(" · ");
}

export function storedReviewer() {
  return SIGNED_IN_USER;
}
// The server records who decided (src.identity.current_user); this mirrors its
// words until sign-in. Nobody types a reviewer name (3 Nov 2026).
export const SIGNED_IN_USER = "Not recorded (no sign-in yet)";

export function createReviewPage({html, useEffect, useRef, useState}) {
  return function Review() {
    const [filters, setFilters] = useState({
      status: "pending_review", run_type: "all", entity_type: "all",
      actor_category: "all", search: "",
    });
    // The named run open in the centre panel, and where the list was scrolled.
    const [runKey, setRunKey] = useState(null);
    const listScroll = useRef(0);
    const [data, setData] = useState({
      candidates: [], counts: {}, source_maps: [], run_groups: [], sync_warnings: [],
      // Unknown until the server answers: "decisions are off" is never shown while loading.
      last_sync: [], admission_configured: null,
    });
    const [selectedId, setSelectedId] = useState(null);
    const [selected, setSelected] = useState(null);
    const [draft, setDraft] = useState({});
    // Attached to the account: the server records who decided. Nothing to type.
    const reviewer = storedReviewer();
    const setReviewer = () => {};
    const [notes, setNotes] = useState("");
    // GHUS analyst notes, kept on the actor or event when it is verified.
    const [analystNotes, setAnalystNotes] = useState("");
    const [decisionKindState, setDecisionKind] = useState("new");
    const decisionKind = decisionKindState;
    const [targetId, setTargetId] = useState("");
    const [rejectionReason, setRejectionReason] = useState("");
    const [rejectionOther, setRejectionOther] = useState("");
    const [hubIds, setHubIds] = useState([]);
    const [proposeHub, setProposeHub] = useState(false);
    const [proposedHub, setProposedHub] = useState({name: "", rationale: ""});
    const [factView, setFactView] = useState("current");
    const [view, setView] = useState("queue");
    const [hubDemo, setHubDemo] = useState({proposals: [], configured: false, loaded: false});
    const [hubDrafts, setHubDrafts] = useState({});
    // Sectors come from the database, so one added here appears at once.
    const [sectorState, setSectorState] = useState({canCreate: false, version: 0});
    const [newSector, setNewSector] = useState(null);
    const [categoryIds, setCategoryIds] = useState([]);
    const [itemCity, setItemCity] = useState("");
    const [itemState, setItemState] = useState("");
    const [keepUnlocated, setKeepUnlocated] = useState(false);
    const [sourceUrl, setSourceUrl] = useState("");
    const [busy, setBusy] = useState(false);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");
    const [feedback, setFeedback] = useState("");
    // The Directory record a Verify stored or updated, for "Open in the Directory".
    const [placed, setPlaced] = useState(null);
    // A message belongs to the record it was about: opening another clears it
    // (10 Nov 2026: a failed decision's error stayed on the next record).
    useEffect(() => { setError(""); setFeedback(""); }, [selected?.candidate_id]);
    // The Deep Pull at the end of an organization's profile: its plan (free),
    // the question, then its run. Each record has its own.
    const [deep, setDeep] = useState(null);
    useEffect(() => { setDeep(null); }, [selected?.candidate_id]);
    const keys = useRef(new Map());
    const prefilled = useRef({});
    // A record reads like the Directory; Edit opens its boxes (GHUS, 11 Nov 2026).
    const [editing, setEditing] = useState(false);
    useEffect(() => { setEditing(false); }, [selected?.candidate_id]);
    const prefilledFacts = useRef({});

    const loaded = useRef(null);
    // While the server reads the database in the background (5 Nov 2026), the
    // list on screen stays and is quietly read again until the read is done.
    const syncPoll = useRef(null);
    useEffect(() => () => clearTimeout(syncPoll.current), []);
    async function load(signal, force = false, quiet = false) {
      clearTimeout(syncPoll.current);
      if (!quiet) setLoading(true);
      setError("");
      const params = new URLSearchParams();
      Object.entries(filters).forEach(([key, value]) => {
        // The run type narrows the runs panel; it is not a server filter.
        if (key !== "run_type" && value && value !== "all") params.set(key, value);
      });
      if (force) params.set("refresh", "true");
      try {
        const body = await request(`/api/review/candidates?${params}`, {signal});
        setData(body);
        if (body.syncing) {
          syncPoll.current = setTimeout(() => load(undefined, false, true), 4000);
        }
        setCategoryIds(ids => ids.filter(id => pendingCategoryReviews(body.candidates)
          .some(row => row.candidate_id === id)));
        loaded.current = body;
        // A record stays open after a decision; nothing opens by itself.
        setSelectedId(current =>
          body.candidates.some(item => item.candidate_id === current) ? current : null);
      } catch (exception) {
        if (exception.name !== "AbortError" && !quiet) setError(exception.message);
      } finally {
        if (!signal?.aborted && !quiet) setLoading(false);
      }
    }

    useEffect(() => {
      const controller = new AbortController();
      load(controller.signal);
      return () => controller.abort();
    }, [filters.status, filters.entity_type, filters.actor_category, filters.search]);

    // Discovery -> Run now: show that actor's update profile, freshly read from the map.
    useEffect(() => {
      async function onOpen(event) {
        // Discovery / Dashboard -> Show Results: that run, every record shown.
        const wanted = event.detail?.run_key;
        if (wanted) {
          setView("queue");
          setFilters(current => ({...current, run_type: runTypeFilter(event.detail.run_type),
            status: "all"}));
          setSelectedId(null);
          loaded.current = null;
          await load(undefined, true);
          setRunKey(wanted);
          return;
        }
        const actorId = event.detail?.actor_id;
        setView("queue");
        setFilters(current => ({...current, run_type: "actor_updates"}));
        setSelectedId(null);
        setRunKey(null);
        loaded.current = null;
        await load(undefined, true);
        const profile = (loaded.current?.candidates || []).find(item => isUpdateProfile(item)
          && item.agent_metadata?.entity_id === actorId);
        if (profile) { setRunKey(profile.run_group_key); openRecord(profile.candidate_id); }
      }
      window.addEventListener(OPEN_IN_REVIEW, onOpen);
      return () => window.removeEventListener(OPEN_IN_REVIEW, onOpen);
    }, []);

    useEffect(() => {
      if (!selectedId) { setSelected(null); setDraft({}); return; }
      let active = true;
      request(`/api/review/candidates/${selectedId}`).then(candidate => {
        if (!active) return;
        const base = capitalizeData(candidate.entity_type,
          normalizeMapDraft(candidate.reviewed_payload, candidate.original_payload));
        // A capitalised value is sent as the record's value, not listed as an edit.
        const prefill = {...capitalizeData(candidate.entity_type, candidate.reviewed_payload || {}),
          ...profilePrefill(candidate, base)};
        for (const [field, value] of Object.entries(prefill)) {
          if ((candidate.reviewed_payload || {})[field] === value) delete prefill[field];
        }
        prefilled.current = prefill;
        // Capitalised values are sent (the record keeps them); untouched page readings are not.
        prefilledFacts.current = profilePrefill(candidate, base);
        // The starting values are the record's, not edits: the confirmation
        // lists only what the reviewer changed.
        setSelected({...candidate, reviewed_payload: {...candidate.reviewed_payload, ...prefill}});
        setDraft({...base, ...prefill});
        setItemCity(candidate.reviewed_payload?.location_city || "");
        setItemState(candidate.reviewed_payload?.state_code || candidate.reviewed_payload?.state || "");
        setKeepUnlocated(false);
        setSourceUrl("");
        // Two values for one box: keeping the map's value is the safe default.
        // Keeping the map as it is is the safe default; a proposal waits.
        // Verify adds the record as new unless the platform found that it
        // already exists; then it merges into that record (changeable below).
        // Never pre-chosen when that record waits in Pending Deletion (24 Nov 2026).
        const sure = !twoWayKind(candidate) && candidate.duplicate_state === "already_exists"
          && (candidate.top_matches || [])[0]?.entity_id
          && !(candidate.top_matches || [])[0]?.pending_deletion;
        setDecisionKind(sure ? "same_existing" : "new");
        setTargetId(sure ? String(candidate.top_matches[0].entity_id) : "");
        setRejectionReason("");
        setRejectionOther("");
        setHubIds([]);
        setProposeHub(false);
        setFactView("current");
        setAnalystNotes(notesDraft(candidate.candidate_id) ?? (candidate.agent_metadata?.ghus_notes || ""));
      }).catch(exception => { if (active) setError(exception.message); });
      return () => { active = false; };
    }, [selectedId]);


    useEffect(() => {
      if (view !== "hubs" || hubDemo.loaded) return;
      let active = true;
      request("/api/review/hub-proposals")
        .then(body => { if (active) setHubDemo({...body, loaded: true}); })
        .catch(exception => { if (active) setError(exception.message); });
      return () => { active = false; };
    }, [view, hubDemo.loaded]);

    async function loadSectors() {
      try {
        const body = await request("/api/review/sectors");
        setSectors(body.sectors || []);
        setSectorState(current => ({canCreate: !!body.can_create, version: current.version + 1}));
      } catch (exception) { setError(exception.message); }
    }
    useEffect(() => { loadSectors(); }, []);

    function startNewSector(suggestion) {
      setNewSector({name: suggestion || "", description: "", busy: false, error: ""});
    }

    async function createSector() {
      if (!newSector) return;
      if (!reviewer.trim()) {
        setNewSector({...newSector, error: SENTENCES.sectorNeedsReviewer});
        return;
      }
      setNewSector({...newSector, busy: true, error: ""});
      try {
        const created = await request("/api/review/sectors", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({name: newSector.name.trim(),
                                description: newSector.description.trim() || null,
                                reviewer: reviewer.trim()}),
        });
        await loadSectors();
        edit("primary_sector", created.code);
        setNewSector(null);
        setFeedback(created.created ? SENTENCES.sectorCreated(created.name)
                                    : SENTENCES.sectorExisted(created.name));
      } catch (exception) {
        setNewSector(current => current && {...current, busy: false, error: exception.message});
      }
    }

    function setFilter(key, value) {
      setFilters(current => ({...current, [key]: value,
        // Category is an organization's: it is cleared when another record type is chosen.
        ...(key === "entity_type" && value !== "actor" ? {actor_category: "all"} : {})}));
      if (key === "run_type") { setSelectedId(null); setRunKey(null); }
    }

    function openRecord(candidateId) {
      const list = document.querySelector(".review-main");
      listScroll.current = list ? window.scrollY : 0;
      setSelectedId(candidateId);
      window.scrollTo({top: 0});
    }

    function backToRecords() {
      setSelectedId(null);
      // Restore where the list was, once it has rendered again.
      requestAnimationFrame(() => window.scrollTo({top: listScroll.current}));
    }

    function edit(field, value) {
      setDraft(current => ({...current, [field]: value}));
    }

    /**
     * Changing the Actor Category clears an incompatible Category Type, and
     * asks first. A type belongs to exactly one category, so carrying it over
     * would record something untrue.
     */
    async function editCategory(value) {
      const currentType = String(draft.category_type ?? "").trim();
      if (currentType && !isValidPair(value, currentType)) {
        if (!(await askConfirm(SENTENCES.categoryChangeWarning, {ok: "Change category"}))) return;
        setDraft(current => ({...current, actor_category: value, category_type: ""}));
        return;
      }
      setDraft(current => ({...current, actor_category: value}));
    }

    /** The state drives the region, so they move together and stay consistent. */
    function editState(value) {
      setDraft(current => ({
        ...current, state: value, region: regionForState(value, current.country),
      }));
    }

    /** Country moves the region too: a non-US record has no US region. */
    function editCountry(value) {
      setDraft(current => ({
        ...current, country: value, region: regionForState(current.state, value),
      }));
    }

    async function save() {
      if (!selected || busy) return;
      setBusy(true); setError(""); setFeedback("");
      try {
        const saved = await request(`/api/review/candidates/${selected.candidate_id}`, {
          method: "PATCH",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({fields: changedOnly(editableReviewPayload(selected, draft), prefilled.current)}),
        });
        setSelected(saved);
        setData(current => ({...current, candidates: current.candidates.map(row =>
          row.candidate_id === saved.candidate_id ? saved : row)}));
        setDraft({...saved.reviewed_payload});
        setFeedback("Edits saved as a new reviewer-sourced fact. The previous value is kept in History.");
      } catch (exception) {
        setError(exception.message);
      } finally {
        setBusy(false);
      }
    }

    function confirmText(kind) {
      if (kind === "reject" && !twoWayKind(selected)) {
        return `Reject "${selected.display_name}"?\n\nIt leaves Review Results. Nothing is deleted.`;
      }
      if (kind === "defer") {
        return `Park "${selected.display_name}"?\n\nIt stays in Review Results under Parked, to decide later.`;
      }
      const edits = pendingEdits(selected, draft);
      const lines = [`${selected.display_name} — ${decisionOptions(selected.entity_type, selected)
        .find(option => option.value === kind)?.label}`];
      if (edits.length) {
        lines.push("", "Pending edits:");
        for (const item of edits) {
          lines.push(`  ${reviewFieldLabel(item.field)}: ${item.before ?? "—"} → ${item.after ?? "—"}`);
        }
      }
      if (kind === "keep_both") lines.push("", "Keep the current location and add the proposed place as an additional sourced location.");
      if (isFactReview(selected)) {
        if (kind !== "defer") lines.push("", "Both values stay in the history; nothing is deleted.");
      } else if (twoWayKind(selected) === "update") {
        if (kind !== "defer") lines.push("", "Recorded in Review Results only; the map is not changed.");
      } else if (twoWayKind(selected)) {
        if (kind !== "defer") lines.push("", twoWaySummary(selected).question);
      } else if (kind === "new" || kind === "same_existing") {
        lines.push("", SENTENCES.verifyConsequences);
      }
      return lines.join("\n");
    }

    async function decide(chosen) {
      const decisionKind = chosen || verifyKind(decisionKindState);
      // Rejecting or parking never waits on an unfinished edit.
      const draftErrors = ["reject", "defer"].includes(decisionKind)
        ? {} : validateReviewDraft(selected, draft);
      if (!canSubmitReview({
        candidate: selected, reviewer, rejectionReason, rejectionOther, decisionKind, targetId,
        busy, admissionConfigured: data.admission_configured, draftErrors,
      })) return;
      if (!(await askConfirm(confirmText(decisionKind), {ok: "Confirm"}))) return;
      const mapKey = `${selected.candidate_id}:${decisionKind}`;
      if (!keys.current.has(mapKey)) keys.current.set(mapKey, decisionKey());
      setBusy(true); setError(""); setFeedback(""); setPlaced(null);
      try {
        const body = {
          decision_kind: decisionKind === "keep_both" ? "new" : decisionKind,
          keep_both: decisionKind === "keep_both",
          reviewer: reviewer.trim(),
          idempotency_key: keys.current.get(mapKey),
          confirmed: true,
          notes: notes.trim() || null,
          edited_payload: ["reject", "defer"].includes(decisionKind)
            ? null : changedOnly(editableReviewPayload(selected, draft), prefilledFacts.current),
          target_id: targetId.trim() || null,
          // The existing records shown on this card: one the reviewer has not seen stops
          // the save instead of making a second record (30 Dec 2026).
          matches_seen: (selected.top_matches || []).map(m => String(m.entity_id || "")).filter(Boolean),
          hub_ids: hubIds,
          proposed_hub: proposeHub && proposedHub.name.trim()
            ? {name: proposedHub.name.trim(), rationale: proposedHub.rationale.trim() || null}
            : null,
          rejection_reason: null,
          rejection_reason_other: null,
          // Saved on the record only when it is verified: organizations, events and people.
          ghus_notes: ["new", "same_existing"].includes(decisionKind)
            && ["actor", "event", "person"].includes(selected.entity_type) && analystNotes.trim()
            ? analystNotes.trim() : null,
        };
        const updated = await request(
          `/api/review/candidates/${selected.candidate_id}/decision`,
          {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)},
        );
        setSelected(updated);
        keepNotesDraft(selected.candidate_id, "");
        // Where it went (24 Nov 2026), and a way to open it.
        const where = placedLine({decisionKind, targetId, selected,
          name: (draft && (draft.name || draft.full_name)) || selected.display_name});
        setFeedback(where ? `${where} The decision is kept in history permanently.`
          : "Decision recorded. It is kept in history permanently.");
        const entityId = updated?.canonical_entity_id || (decisionKind === "same_existing" ? targetId : null);
        setPlaced(where && entityId && ["actor", "event", "person"].includes(selected.entity_type)
          ? {kind: selected.entity_type, id: String(entityId)} : null);
        keys.current.delete(mapKey);
        await load(undefined, true);
      } catch (exception) {
        setError(exception.message);
        if (/already in the Ecosystem Directory/.test(exception.message)) {
          // Added since this card was opened: show it here, keeping what was typed.
          const fresh = await request(`/api/review/candidates/${selected.candidate_id}`).catch(() => null);
          if (fresh) {
            setSelected(current => current && current.candidate_id === fresh.candidate_id
              ? {...current, top_matches: fresh.top_matches, duplicate_state: fresh.duplicate_state} : current);
          }
        }
      } finally {
        setBusy(false);
      }
    }

    function hubDraftOf(proposal) {
      return hubDrafts[proposal.proposed_hub_id] || hubDraft(proposal);
    }

    function setHubDraft(proposal, change) {
      setHubDrafts(current => ({...current,
        [proposal.proposed_hub_id]: {...(current[proposal.proposed_hub_id] || hubDraft(proposal)), ...change}}));
    }

    function toggleHubMember(proposal, actorId) {
      const draft = hubDraftOf(proposal);
      const members = draft.members.includes(actorId)
        ? draft.members.filter(id => id !== actorId) : [...draft.members, actorId];
      setHubDraft(proposal, {members});
    }

    async function decideHub(proposal, approve) {
      const draft = hubDraftOf(proposal);
      const problem = hubDecisionProblem(draft, approve);
      if (problem || busy) { if (problem) setError(problem); return; }
      const question = approve
        ? `Approve ${draft.name.trim()} and add ${draft.members.length} of ${proposal.members.length} proposed members?`
        : `Reject ${proposal.name}? It stays on record as rejected, and this group is not proposed again.`;
      if (!(await askConfirm(question, {ok: approve ? "Approve Hub" : "Reject Hub"}))) return;
      setBusy(true); setError(""); setFeedback("");
      try {
        const result = await request(`/api/review/hub-proposals/${proposal.proposed_hub_id}/decision`, {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify(hubDecisionBody(draft, approve)),
        });
        setFeedback(approve
          ? `${draft.name.trim()} approved, with ${result.members_added ?? draft.members.length} members.`
          : `${proposal.name} rejected.`);
        setHubDrafts(current => { const next = {...current}; delete next[proposal.proposed_hub_id]; return next; });
        setHubDemo(current => ({...current, loaded: false}));
      } catch (exception) { setError(exception.message); }
      finally { setBusy(false); }
    }

    async function confirmCategories() {
      const rows = pendingCategoryReviews(data.candidates)
        .filter(row => categoryIds.includes(row.candidate_id));
      if (!canConfirmCategories({selectedIds: rows.map(row => row.candidate_id), reviewer,
        busy, admissionConfigured: data.admission_configured})) return;
      if (!(await askConfirm(`Confirm the shown category for ${rows.length} organizations?`, {ok: "Confirm"}))) return;
      const keyName = `categories:${rows.map(row => row.candidate_id).sort().join(",")}`;
      if (!keys.current.has(keyName)) keys.current.set(keyName, decisionKey());
      setBusy(true); setError(""); setFeedback("");
      try {
        const result = await request("/api/review/category-decisions", {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({candidate_ids: rows.map(row => row.candidate_id),
            reviewer: reviewer.trim(), notes: notes.trim() || null, confirmed: true,
            idempotency_key: keys.current.get(keyName)}),
        });
        keys.current.delete(keyName);
        setCategoryIds([]);
        setFeedback(`${result.outcome?.resolved ?? rows.length} categories committed to GHUS.`);
        await load(undefined, true);
      } catch (exception) { setError(exception.message); }
      finally { setBusy(false); }
    }

    async function decideReviewItem(approve) {
      const kind = reviewItemKind(selected);
      if (!canSubmitReviewItem({candidate: selected, kind, reviewer, city: itemCity,
        state: itemState, keepUnlocated, notes, approve, sourceUrl, busy,
        admissionConfigured: data.admission_configured})) return;
      const label = kind === "location"
        ? (keepUnlocated ? "keep unlocated" : `locate at ${itemCity}, ${itemState}`)
        : (approve ? "approve this relationship" : "reject this relationship");
      if (!(await askConfirm(`Confirm: ${label} for ${selected.display_name}?`, {ok: "Confirm"}))) return;
      const keyName = `${selected.candidate_id}:item:${label}`;
      if (!keys.current.has(keyName)) keys.current.set(keyName, decisionKey());
      setBusy(true); setError(""); setFeedback("");
      try {
        const decided = await request(
          `/api/review/candidates/${selected.candidate_id}/review-item-decision`, {
            method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({decision_kind: kind === "location"
              ? "resolve_location" : "resolve_relationship", reviewer: reviewer.trim(),
              notes: notes.trim() || null, confirmed: true,
              idempotency_key: keys.current.get(keyName), city: itemCity.trim() || null,
              state: itemState.trim() || null, keep_unlocated: keepUnlocated,
              approve: Boolean(approve), source_url: sourceUrl.trim() || null}),
          });
        keys.current.delete(keyName);
        setSelected(decided);
        setFeedback("Decision committed to GHUS.");
        await load(undefined, true);
      } catch (exception) { setError(exception.message); }
      finally { setBusy(false); }
    }

    const categoryRows = pendingCategoryReviews(data.candidates);
    const deepOffer = deepPullOffer(selected);
    // Just verified for a sector: said at the Deep Pull, which may now run.
    const justVerified = deepPullTarget(selected);
    // This record's Deep Pull, if one was started here.
    const deepHere = deepOffer?.key && deep?.key === deepOffer.key ? deep : null;

    async function runDeepPull() {
      const offer = deepOffer;
      if (!offer?.actor_id || ["planning", "running"].includes(deep?.state)) return;
      const key = offer.key;
      const post = body => ({method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body)});
      setDeep({key, state: "planning"});
      let plan;
      try {
        // Free: what it would read and cost, and whether the gate lets it run.
        plan = await request(`/api/discovery/actors/${offer.actor_id}/plan`,
          post({scope: "general", depth: "deep", topic: offer.topic}));
      } catch (exception) {
        setDeep({key, state: "failed", error: exception.message});
        return;
      }
      if (plan.ok === false || !plan.can_check) {
        setDeep({key, state: "refused", plan,
          error: plan.refusal || plan.error || "Nothing is selected for a Deep Pull."});
        return;
      }
      if (!(await askConfirm(deepConfirmText(offer.name, plan), {ok: "Run Deep Pull"}))) {
        setDeep(null);
        return;
      }
      setDeep({key, state: "running", plan});
      try {
        const checked = await request(`/api/discovery/actors/${offer.actor_id}/check`,
          post({scope: "general", depth: "deep", topic: plan.topic?.code || offer.topic}));
        if (checked.ok === false) throw new Error(checked.error || "The Deep Pull could not read its pages.");
        if (!checked.deep_check) throw new Error(checked.note || "The Deep Pull read nothing to review.");
        // Nothing is written: it waits here for Verify, Edit or Reject (7 Dec 2026).
        setDeep({key, state: "review", check: checked.deep_check, texts: {}, editing: false});
      } catch (exception) {
        setDeep(d => ({...(d || {}), key, state: "failed", error: exception.message}));
      }
    }

    // A Deep Pull read earlier and still waiting for a decision comes back here.
    useEffect(() => {
      if (!deepOffer?.actor_id) return undefined;
      let live = true;
      request(`/api/discovery/actors/${deepOffer.actor_id}/deep-pull`)
        .then(answer => {
          if (live && answer?.check) {
            setDeep(d => (d?.key === deepOffer.key && d.state !== "done" ? d
              : {key: deepOffer.key, state: "review", check: answer.check, texts: {}, editing: false}));
          }
        })
        .catch(() => {});      // nothing waiting is the usual case; the button still works
      return () => { live = false; };
    }, [selected?.candidate_id, deepOffer?.key]);

    function editDeepBox(field, text) {
      setDeep(d => ({...d, texts: {...(d.texts || {}), [field]: text}}));
    }

    async function verifyDeepPull() {
      if (!deepHere?.check || busy || !reviewer.trim()) return;
      const check = deepHere.check;
      const edits = deepEdits(check, deepHere.texts);
      const found = deepCheckRows(check, deepHere.texts).filter(row => row.text.trim()).length;
      const changed = Object.keys(edits).length;
      if (!(await askConfirm([`Verify the Deep Pull for ${deepOffer.name}?`, "",
        `${found} ${found === 1 ? "item is" : "items are"} `
          + (check.kept ? "kept" : "written to the Directory")
          + ` with ${found === 1 ? "its source" : "their sources"}`
          + (changed ? `; the ${changed} you edited as GHUS's own values.` : "."),
        // On the new database: kept with its run, as there is no field for it yet.
        check.kept || ("Items no page states are recorded as Not Found. A value GHUS set "
          + "earlier is not written over; the difference waits in Review Results.")].join("\n"),
      {ok: "Verify"}))) return;
      setDeep(d => ({...d, state: "writing", editing: false}));
      try {
        const applied = await request(`/api/discovery/actor-checks/${check.check_id}/apply`, {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({reviewer: reviewer.trim(), edits: changed ? edits : null})});
        if (applied && applied.ok === false && !(applied.results || []).length) {
          throw new Error(applied.error || "The Deep Pull was not written.");
        }
        setDeep(d => ({...d, state: "done", line: deepResultLine(check, applied)}));
        await load(undefined, true);
      } catch (exception) {
        setDeep(d => ({...d, state: "review", error: exception.message}));
      }
    }

    async function rejectDeepPull() {
      if (!deepHere?.check || busy || !reviewer.trim()) return;
      if (!(await askConfirm([`Reject the Deep Pull for ${deepOffer.name}?`, "",
        "Nothing it found is written to the Directory. You can run a new Deep Pull later."]
        .join("\n"), {ok: "Reject"}))) return;
      setDeep(d => ({...d, state: "rejecting", editing: false}));
      try {
        const answer = await request(`/api/discovery/actor-checks/${deepHere.check.check_id}/reject`, {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({reviewer: reviewer.trim()})});
        if (answer?.ok === false) throw new Error(answer.error || "The Deep Pull was not rejected.");
        setDeep(d => ({...d, state: "rejected",
          line: "Deep Pull rejected: nothing of it was written."}));
      } catch (exception) {
        setDeep(d => ({...d, state: "review", error: exception.message}));
      }
    }

    async function decideChange(row, choice) {
      if (!selected || busy || !reviewer.trim()) return;
      const text = [`${selected.display_name} — ${row.label}: ${choice.label}`, "", choice.consequence,
        "", "Nothing is deleted; every value stays in the history."].join("\n");
      if (!(await askConfirm(text, {ok: "Confirm"}))) return;
      const mapKey = `${selected.candidate_id}:${row.id}:${choice.value}`;
      if (!keys.current.has(mapKey)) keys.current.set(mapKey, decisionKey());
      setBusy(true); setError(""); setFeedback("");
      try {
        const updated = await request(
          `/api/review/candidates/${selected.candidate_id}/changes/${row.id}`,
          {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({
            choice: choice.value, reviewer: reviewer.trim(), confirmed: true,
            idempotency_key: keys.current.get(mapKey), notes: notes.trim() || null,
          })},
        );
        setSelected(updated);
        keys.current.delete(mapKey);
        setFeedback(`${row.label}: ${choice.done}`);
        await load(undefined, true);
      } catch (exception) {
        setError(exception.message);
      } finally {
        setBusy(false);
      }
    }

    const counts = data.counts || {};
    const pending = selected?.status === "pending_review";
    const draftErrors = selected ? validateReviewDraft(selected, draft) : {};
    const matches = selected?.top_matches || [];
    const hubs = selected?.agent_metadata?.hubs || [];
    // Three different things, kept apart: what the actor already belongs to,
    // what the deterministic rule would propose, and every hub a reviewer could
    // choose by hand. A suggestion is never shown as a membership.
    const memberships = selected?.agent_metadata?.hub_memberships || [];
    const suggestions = selected?.agent_metadata?.hub_suggestions || [];
    const hubOptions = selected ? hubDropdownOptions(selected) : [];
    const runs = runsForType(data.run_groups, data.candidates, filters.run_type);
    // The open run: the one chosen, or the newest of this type.
    const activeRun = runs.find(run => run.key === runKey) || runs[0] || null;
    const records = recordsOfRun(data.candidates, activeRun?.key);
    const isActor = selected?.entity_type === "actor";
    // Light Pull populates the information boxes. The category-specific group
    // follows the category currently chosen in the dropdown, so it updates as
    // soon as the reviewer changes it -- without touching anything they typed.
    const lightBoxes = selected && isActor
      ? lightPullBoxes(selected, draft.actor_category)
      : {common: [], specific: []};
    const completeness = selected && isActor
      ? essentialCompleteness(selected, draft.actor_category) : null;
    const summary = isActor
      ? actorReviewSummary(draft, selected?.original_payload || selected?.reviewed_payload)
      : null;
    const parent = isActor ? parentDisplay(selected) : null;
    const relationships = isActor ? otherRelationships(selected) : [];
    const factRows = isActor ? lightFactRows(selected) : [];
    const historyRows = isActor ? factHistoryRows(selected) : [];
    const deepFacts = deepPullFacts(selected);
    const writerDown = data.admission_configured === false;
    // The record card (Build the Map's form): its number in the run, why it
    // matched, its other names and connections, and the pages it came from.
    const position = selected ? records.findIndex(item => item.candidate_id === selected.candidate_id) + 1 : 0;
    // A Build the Map result carries its own profile; Review shows it where the
    // map database has nothing of its own for the record yet.
    const mapProfile = selected?.original_payload || {};
    const fromMap = mapProfile.profile_version === 2 || Boolean(selected?.agent_metadata?._why);
    const why = isActor ? (selected?.agent_metadata?.why_matched || whyMatchedFact(selected)
      || (fromMap && (mapProfile.match_explanation || mapProfile.match_strength)
        ? {reason: mapProfile.match_explanation, strength: mapProfile.match_strength} : null)) : null;
    const otherNames = isActor ? [].concat(draft.alt_names || draft.alternate_names
      || selected?.agent_metadata?.alt_names || mapProfile.other_names || []).filter(Boolean) : [];
    const lightConnections = lightBoxes.common.filter(row =>
      ["international_connection", "um6p_ocp_connection"].includes(row.key));
    // Explore and Map's names for the two connection boxes.
    const CONNECTION_LABELS = {international_connection: "International / Africa / Morocco Connection",
      um6p_ocp_connection: "UM6P/OCP Connection"};
    const connections = fromMap && lightConnections.every(row => row.state)
      ? [{key: "map-connections", label: CONNECTION_LABELS.international_connection,
        value: mapProfile.international_connections}]
      : lightConnections.map(row => ({...row, label: CONNECTION_LABELS[row.key] || row.label}));
    const mapRelationships = fromMap ? (mapProfile.actor_relationships || []).filter(r => r && r.organization_name) : [];
    const mapDetails = fromMap ? (mapProfile.category_details || []).filter(d => d && d.label) : [];
    const mapSector = fromMap ? mapProfile.sector : "";
    const sources = (selected?.evidence || []).filter(item => item && item.url);
    const cardView = selected && (editing ? selected : {...selected, editable_fields: []});
    const editableHere = (cardView?.editable_fields || []).filter(field =>
      !DERIVED_FIELDS.has(field) && !AUDIT_ONLY_FIELDS.has(field)
      && !["actor_category", "category_type", "category_note", "name", "website", "description",
           "location_city", "state", "country", "primary_sector", "primary_technical_focus",
           "funding_summary", "current_activities"].includes(field)
      // Already on the record card.
      && !cardRows(selected?.entity_type).some(([cardField]) => cardField === field));

    return html`<section class="review-page" aria-labelledby="review-title">
      <h1 class="hero-h" id="review-title">${SENTENCES.pageTitle}</h1>
      <p class="lead">${SENTENCES.pageLead}</p>

      <div class="review-counts" aria-label="Review Results counts">
        ${REVIEW_COUNT_STATUSES.map(status => html`
          <button key=${status} class=${"review-count " + status + (filters.status === status ? " active" : "")}
            aria-pressed=${filters.status === status}
            onClick=${() => { setView("queue"); setFilter("status", status); }}>
            <span class="review-count-icon" dangerouslySetInnerHTML=${{__html: REVIEW_COUNT_ICONS[status]}}></span>
            <span class="review-count-text"><strong>${counts[status] || 0}</strong>
              <b>${reviewStatusLabel(status)}</b><small>${REVIEW_COUNT_CAPTIONS[status]}</small></span>
          </button>`)}
      </div>
      <div class="review-sync">
        ${/* Read straight from the database since the new one: no copy to date (29 Dec 2026). */ ""}
        ${formatSync(data.last_sync) && html`<span class="review-updated">Last updated ${formatSync(data.last_sync)}</span>`}
      </div>
      ${writerDown && html`<div class="review-notice" role="alert">
        <strong>${SENTENCES.failClosed}</strong> ${SENTENCES.writerUnavailable}
      </div>`}
      ${data.syncing && html`<p class="review-syncing muted" role="status">
        Refreshing from the database… new results appear here by themselves.</p>`}
      ${(data.sync_warnings || []).map((warning, index) => html`
        <div key=${index} class="review-message error" role="alert">
          <strong>Source sync warning:</strong> ${warning}
        </div>`)}
      <div class="review-tabs" role="tablist" aria-label="Review views">
        <button role="tab" aria-selected=${view === "queue"}
          class=${"review-tab " + (view === "queue" ? "active" : "")}
          onClick=${() => setView("queue")}>
          <span class="review-tab-icon" dangerouslySetInnerHTML=${{__html: REVIEW_TAB_ICONS.queue}}></span>
          <span class="review-tab-text"><b>${SECTIONS.reviewActions}</b>
            <small>${SENTENCES.reviewActionsSub}</small></span></button>
        <button role="tab" aria-selected=${view === "hubs"}
          class=${"review-tab " + (view === "hubs" ? "active" : "")}
          onClick=${() => setView("hubs")}>
          <span class="review-tab-icon" dangerouslySetInnerHTML=${{__html: REVIEW_TAB_ICONS.hubs}}></span>
          <span class="review-tab-text"><b>${SECTIONS.hubProposals}</b>
            <small>${SENTENCES.hubProposalsSub}</small></span></button>
      </div>

      ${view === "hubs" && html`<section class="review-updates" aria-label=${SECTIONS.hubProposals}>
        ${error && html`<div class="review-message error" role="alert">${error}</div>`}
        ${feedback && html`<div class="review-message success" role="status">${feedback}</div>`}
        ${!hubDemo.loaded && html`<p class="muted">${SENTENCES.queueLoading}</p>`}
        ${hubDemo.loaded && !hubDemo.configured && html`
          <p class="muted">${SENTENCES.hubProposalsUnavailable}</p>`}
        ${hubDemo.loaded && hubDemo.configured && !hubDemo.proposals.length && html`
          <p class="muted">${SENTENCES.hubProposalsNone}</p>`}
        ${hubDemo.proposals.map(proposal => html`
          <div class="review-match" key=${proposal.proposed_hub_id}>
            <div class="review-detail-head">
              <div><strong>${proposal.name}</strong>
                <p class="review-subhead">${hubProposalPlace(proposal)}</p></div>
              <span class=${"review-status " + (proposal.created_hub ? "verified"
                : proposal.decidable ? "pending_review" : "parked")}>
                ${proposal.created_hub ? SENTENCES.hubApproved
                  : proposal.decidable ? BADGES.pending : BADGES.parked}</span>
            </div>
            <p>${proposal.rationale}</p>
            <dl class="review-facts">
              <div><dt>${FIELDS.families}</dt>
                <dd>${thresholdLabel(proposal.family_count, proposal.families_required)}</dd></div>
              <div><dt>${FIELDS.categories}</dt>
                <dd>${thresholdLabel(proposal.category_count, proposal.categories_required)}</dd></div>
              <div><dt>${FIELDS.clusterRadius}</dt>
                <dd>${proposal.core_radius_miles ?? "?"} / ${proposal.radius_miles ?? "?"} mi</dd></div>
              <div><dt>${FIELDS.hubCreated}</dt>
                <dd>${proposal.created_hub ? SENTENCES.hubApproved : SENTENCES.noHubCreated}</dd></div>
            </dl>
            <h4>${FIELDS.proposedMembers} (${proposal.members.length})</h4>
            <ul class="review-evidence">
              ${proposal.members.map((member, index) => html`<li key=${index}>
                ${proposal.decidable ? html`<label class="review-hub-member">
                  <input type="checkbox" aria-label=${"Add " + member.name}
                    checked=${hubDraftOf(proposal).members.includes(String(member.actor_id))}
                    disabled=${busy} onChange=${() => toggleHubMember(proposal, String(member.actor_id))} />
                  <strong>${member.name}</strong></label>` : html`<strong>${member.name}</strong>`}
                <span>${categoryLabel(member.actor_category)}${member.category_type
                  ? " · " + typeLabel(member.actor_category, member.category_type) : ""}${
                  member.distance_miles != null ? ` · ${member.distance_miles} mi from the centre` : ""}${
                  proposal.created_hub ? (member.joined ? " · Member" : " · Not added") : ""}</span>
              </li>`)}
            </ul>
            ${proposal.decidable && html`<div class="review-hub-decision">
              <p class="muted">${SENTENCES.hubDecisionHelp}</p>
              <label><span>${FIELDS.hubName}</span>
                <input type="text" maxlength="200" value=${hubDraftOf(proposal).name} disabled=${busy}
                  onInput=${e => setHubDraft(proposal, {name: e.target.value})} /></label>
              <label><span>${FIELDS.hubRadius}</span>
                <input type="number" min="1" max="200" step="1" value=${hubDraftOf(proposal).radius} disabled=${busy}
                  onInput=${e => setHubDraft(proposal, {radius: e.target.value})} /></label>
              <label><span>${FIELDS.hubRejectReason}</span>
                <input type="text" maxlength="500" value=${hubDraftOf(proposal).reason} disabled=${busy}
                  onInput=${e => setHubDraft(proposal, {reason: e.target.value})} /></label>
              <div class="review-actions">
                <button class="review-act" disabled=${busy || !!hubDecisionProblem(hubDraftOf(proposal), false)}
                  title=${hubDecisionProblem(hubDraftOf(proposal), false)}
                  onClick=${() => decideHub(proposal, false)}>${BUTTONS.rejectHub}</button>
                <button class="review-act primary" disabled=${busy || !!hubDecisionProblem(hubDraftOf(proposal), true)}
                  title=${hubDecisionProblem(hubDraftOf(proposal), true)}
                  onClick=${() => decideHub(proposal, true)}>${BUTTONS.approveHub}</button>
              </div>
            </div>`}
          </div>`)}
      </section>`}



      ${view === "queue" && html`<div class="review-filters" aria-label="Review filters">
        <label><span>Request Type</span>
          <select value=${filters.run_type} onChange=${e => setFilter("run_type", e.target.value)}>
            ${RUN_TYPE_OPTIONS.map(option => html`
              <option key=${option.value} value=${option.value}>${option.label}</option>`)}
          </select></label>
        ${filters.run_type !== "actor_updates" && html`<label><span>${FIELDS.recordKind}</span>
          <select value=${filters.entity_type} onChange=${e => setFilter("entity_type", e.target.value)}>
            <option value="all">${QUEUE.allTypes}</option>
            <option value="actor">Organizations</option>
            <option value="event">Events</option>
            <option value="person">People</option>
          </select></label>`}
        ${showsCategoryFilter(filters) && html`<label><span>${FIELDS.actorCategory}</span>
          <select value=${filters.actor_category} onChange=${e => setFilter("actor_category", e.target.value)}>
            <option value="all">${QUEUE.allCategories}</option>
            ${categoryOptions().map(option => html`
              <option key=${option.value} value=${option.value}>${option.label}</option>`)}
          </select></label>`}
        <label class="review-search"><span>${FIELDS.search}</span>
          <input type="search" value=${filters.search}
            onInput=${e => setFilter("search", e.target.value)}
            placeholder="Search by name, topic, organization, location, etc."/></label>
      </div>`}
      ${view !== "hubs" && error && html`<div class="review-message error" role="alert">${error}</div>`}
      ${view !== "hubs" && feedback && html`<div class="review-message success" role="status">${feedback}
        ${placed && html` <button class="link" type="button" onClick=${() => window.dispatchEvent(
          new CustomEvent("ghus:navigate", {detail: {tab: "browse", record: placed}}))}>Open in the Directory</button>`}</div>`}

      ${view === "queue" && categoryRows.length>0&&html`<section class="review-section review-category-bulk" aria-labelledby="category-bulk-title"><h3 id="category-bulk-title">Category reviews</h3><p class="muted">Each row shows the proposed organization category. Confirm only the ones you agree with; open a row below to change its category first. Collections of organizations are not listed here: they need a separate GHUS decision.</p><label><input type="checkbox" checked=${categoryIds.length===categoryRows.length} onChange=${e=>setCategoryIds(e.target.checked?categoryRows.map(row=>row.candidate_id):[])}/> Select all (${categoryRows.length})</label><ul class="review-category-list">${categoryRows.map(row=>html`<li key=${row.candidate_id}><label><input type="checkbox" checked=${categoryIds.includes(row.candidate_id)} onChange=${e=>setCategoryIds(current=>e.target.checked?[...current,row.candidate_id]:current.filter(id=>id!==row.candidate_id))}/> <strong>${row.display_name}</strong> → ${row.reviewed_payload.actor_category}${row.agent_metadata?.pipeline?.proposal_confidence?html` <small>(${row.agent_metadata.pipeline.proposal_confidence} confidence)</small>`:""}</label></li>`)}</ul><button class="btn" disabled=${!canConfirmCategories({selectedIds:categoryIds,reviewer,busy,admissionConfigured:data.admission_configured})} onClick=${confirmCategories}>${busy?"Committing…":`Confirm ${categoryIds.length} categor${categoryIds.length===1?"y":"ies"}`}</button></section>`}

      ${view === "queue" && html`<div class="review-workspace">
        <!-- NAMED RUNS (left panel) -->
        <nav class="review-runs" aria-label="Runs">
          <div class="review-queue-head">
            <strong>${RUN_TYPE_OPTIONS.find(o => o.value === filters.run_type)?.label || "Runs"}</strong>
            <span>${runs.length} ${runs.length === 1 ? "run" : "runs"}</span>
          </div>
          ${loading && html`<div class="review-empty" role="status">${SENTENCES.queueLoading}</div>`}
          ${!loading && !runs.length && html`<div class="review-empty">No runs with records here.</div>`}
          ${runs.map(run => html`
            <button key=${run.key} class=${"review-run " + (activeRun?.key === run.key ? "active" : "")}
              aria-pressed=${activeRun?.key === run.key}
              onClick=${() => { setRunKey(run.key); setSelectedId(null); }}>
              <strong>${run.run_name || run.label}</strong>
              ${["all", "new_requests"].includes(filters.run_type) && html`<span class="review-run-type">${runTypeName(run.run_type)}</span>`}
              <small>${runMeta(run, filters.status)}</small>
            </button>`)}
        </nav>

        <div class="review-main">
        ${!selectedId && html`<section class="review-records" aria-label="Records">
          ${!activeRun && !loading && html`<div class="review-empty">${SENTENCES.queueEmpty}</div>`}
          ${activeRun && html`
            <header class="review-records-head">
              <div>
                <span class="review-run-type">${runHeader(activeRun.run_type, records)}</span>
                <h2>${activeRun.run_name || activeRun.label}</h2>
                <p class="review-subhead">${runMeta(activeRun, filters.status)}</p>
              </div>
            </header>
            <ul class="review-record-list">
              ${records.map(candidate => html`<li key=${candidate.candidate_id}>
                <button class="review-record" onClick=${() => openRecord(candidate.candidate_id)}>
                  <span class="review-row-main">
                    <strong>${candidate.display_name}</strong>
                    ${(() => { const own = sharedRecordNotes(records).own[candidate.candidate_id];
                      return own && html`<small>${own}</small>`; })()}
                  </span>
                  <span class=${"review-status " + (isParkedByReviewer(candidate) ? "parked" : candidate.status)}>${
                    // Anything still waiting for a decision reads Pending Review (5 Nov 2026).
                    candidate.status !== "pending_review" ? reviewStatusLabel(candidate.status)
                      : waitingLabel(candidate)}</span>
                </button></li>`)}
            </ul>`}
        </section>`}

        ${selectedId && html`<button class="review-act review-back" onClick=${backToRecords}>
          ← Back to Records</button>`}
        ${selectedId && html`<article class="review-detail" aria-live="polite">
          ${!selected && html`<div class="review-empty" role="status">${SENTENCES.queueLoading}</div>`}
          ${selected && html`
          <!-- RECORD CARD: the same form as a Build the Map result -->
          <div class=${"mcard review-card" + (pending ? " pick" : "")}>
            <div class="mh">
              ${position > 0 && html`<span class="rank">${position}</span>`}
              <span class="mn">${draft.name || selected.display_name}</span>
              ${headerBadges(selected).map((badge, index) => html`
                <span key=${index} class=${"review-status " + badge.tone}
                  title=${badge.hint || ""}>${badge.label}</span>`)}
            </div>
            ${/* 14 Dec 2026: a card whose record was parked into the Directory is edited there,
                 so it offers no Edit here (the server refuses it). */ ""}
            ${pending && twoWayKind(selected) !== "update" && !selected.agent_metadata?.parked_record
              && html`<div class="review-edit-bar">
              <button class=${"review-act" + (editing ? " chosen" : "")} disabled=${busy}
                onClick=${() => setEditing(!editing)}>${editing ? "Done Editing" : "Edit"}</button></div>`}
            ${pending && selected.agent_metadata?.parked_record && html`<p class="review-hint" role="status">
              ${SENTENCES.parkedInDirectory}</p>`}
            ${isMigratedBaseline(selected) && html`<div class="review-notice" role="status">
              <strong>${BADGES.migratedBaseline}.</strong> ${SENTENCES.migratedBaseline}
            </div>`}
            ${selected.admission_error && html`<div class="review-message error">
              <strong>Last admission failed:</strong> ${selected.admission_error}
            </div>`}
            ${selected.entity_type === "person" ? (() => {
              const about = personDescription(selected);
              return html`<div class="review-desc read" aria-label="What this person does">
                ${about ? about.text : html`<span class="review-missing">${MISSING.notFound}</span>`}
                ${about && html`<small>${about.kind}${about.source && html` · <a href=${about.source}
                  target="_blank" rel="noreferrer">Source</a>`}</small>`}</div>`;
            })() : !editing ? html`<div class="review-desc read">${present(draft.description)
                ? draft.description : html`<span class="review-missing">${MISSING.notFound}</span>`}</div>`
              : html`<textarea class=${"review-desc" + (draftErrors.description ? " invalid" : "")}
              rows=${Math.max(3, textRows(draft.description))}
              aria-label=${reviewFieldLabel("description")} placeholder="Description"
              value=${draft.description ?? ""} disabled=${!editing || !pending || busy}
              onInput=${e => edit("description", e.target.value)}></textarea>`}
            ${draftErrors.description && html`<small class="field-error">${draftErrors.description}</small>`}
            ${cardField(html, cardView, "name", draft.name, edit, !pending || busy, draftErrors.name, "Name")}
            ${selected.entity_type === "person"
              ? PERSON_LINK_FIELDS.map(row => profileRow(html, cardView, draft, row,
                {edit, disabled: !pending || busy, errors: draftErrors, always: true}))
              : cardField(html, cardView, "website", draft.website, edit, !pending || busy, draftErrors.website, "Website")}

            ${isActor ? html`
            <details class="mpeople review-profile" open>
              <summary>Organization profile</summary>
              ${cardLine(html, "Other Names", otherNames.join(", "))}
              <label class="review-line"><b>${FIELDS.primarySector}</b>
                <span class="review-value review-value-row">
                <select class="review-inline" value=${draft.primary_sector ?? ""} disabled=${!editing || !pending || busy}
                  data-sectors=${sectorState.version}
                  onChange=${e => e.target.value === NEW_SECTOR
                    ? startNewSector(selected.agent_metadata?.unmatched_sector_suggestion)
                    : edit("primary_sector", e.target.value)}>
                  <option value="">${MISSING.notApplicable}</option>
                  ${sectorOptions(selected.agent_metadata?.sector_codes || []).map(option => html`
                    <option key=${option.value} value=${option.value}>${option.label}</option>`)}
                  ${sectorState.canCreate && pending && html`
                    <option value=${NEW_SECTOR}>${BUTTONS.addSector}</option>`}
                </select>
                ${mapSector && html`<small>From Explore and Map: ${mapSector}</small>`}</span></label>
              ${!(selected.agent_metadata?.sector_codes || []).length
                && selected.agent_metadata?.unmatched_sector_suggestion && html`
                <p class="review-notice">${SENTENCES.noSectorMatched(
                  selected.agent_metadata.unmatched_sector_suggestion)}</p>`}
              ${newSector && html`<div class="review-new-sector">
                <label class="review-field"><span>${FIELDS.newSectorName}</span>
                  <input value=${newSector.name} maxLength="80"
                    onInput=${e => setNewSector({...newSector, name: e.target.value})}/></label>
                <label class="review-field"><span>${FIELDS.newSectorDescription}</span>
                  <textarea rows="2" maxLength="500" value=${newSector.description}
                    onInput=${e => setNewSector({...newSector, description: e.target.value})}></textarea></label>
                ${newSector.error && html`<p class="field-error">${newSector.error}</p>`}
                <div class="review-new-sector-actions">
                  <button class="btn" disabled=${newSector.busy || newSector.name.trim().length < 2}
                    onClick=${createSector}>${newSector.busy ? BUTTONS.addingSector : BUTTONS.createSector}</button>
                  <button class="btn ghost" disabled=${newSector.busy}
                    onClick=${() => setNewSector(null)}>${BUTTONS.cancel}</button>
                </div>
              </div>`}
              ${(selected.agent_metadata?.sector_codes || []).length > 0 && cardLine(html, FIELDS.otherSectors,
                (selected.agent_metadata.sector_codes || []).map(sectorLabel).join(" · "))}
              ${connections.map(row => cardLine(html, row.label,
                row.state ? missingWithPages(row) : formatCardValue(row.value), sourceLink(html, row.source)))}
              <div class="review-line read"><b>Organization Relationships</b>
                <span class="review-value">
                  ${!parent.hasParent && !relationships.length && !mapRelationships.length
                    ? html`<span class="review-missing" title=${parent.tooltip}>${MISSING.notFound}</span>` : ""}
                  ${mapRelationships.map((r, index) => html`<span key=${"m" + index} class="review-value-item">
                    ${r.relationship}: ${r.organization_name}${sourceLink(html, r.source_url)}</span>`)}
                  ${parent.hasParent && html`<span class="review-value-item">
                    ${parent.linkType}: ${parent.name}${sourceLink(html, parent.source)}</span>`}
                  ${relationships.map((edge, index) => html`<span key=${"r" + index} class="review-value-item">
                    ${edge.label} ${edge.direction} ${edge.counterpart}${edge.counterpartType
                      ? ` (${edge.counterpartType})` : ""}${edge.source
                      ? sourceLink(html, edge.source) : html`<small>${MISSING.notFound}</small>`}</span>`)}
                </span></div>
              <p class="review-group-title">Category-specific information${categoryLabel(draft.actor_category)
                ? ` · ${categoryLabel(draft.actor_category)}` : ""}</p>
              ${!lightBoxes.specific.length && !mapDetails.length
                && html`<p class="review-hint">${SENTENCES.chooseCategoryForBoxes}</p>`}
              ${mapDetails.map((d, index) => cardLine(html, d.label, formatCardValue(d.value)))}
              ${(mapDetails.length ? [] : lightBoxes.specific).map(row => cardLine(html, row.label,
                row.state ? "" : formatFactValue(ownValue(row.value, row.label)), sourceLink(html, row.source)))}
            </details>

            <div class="review-facts-row">
              <label class=${"review-stack" + (draftErrors.actor_category ? " invalid" : "")}>
                <span>${FIELDS.actorCategory}</span>
                <select class="review-inline" value=${draft.actor_category ?? ""} disabled=${!editing || !pending || busy}
                  onChange=${e => editCategory(e.target.value)}>
                  <option value="">Choose a category</option>
                  ${categoryOptions().map(option => html`
                    <option key=${option.value} value=${option.value}>${option.label}</option>`)}
                </select>
                ${draftErrors.actor_category && html`<small class="field-error">${draftErrors.actor_category}</small>`}
              </label>
              <label class=${"review-stack" + (draftErrors.category_type ? " invalid" : "")}>
                <span>${FIELDS.categoryType}</span>
                <select class="review-inline" value=${draft.category_type ?? ""}
                  disabled=${!editing || !pending || busy || !draft.actor_category}
                  onChange=${e => edit("category_type", e.target.value)}>
                  <option value="">${summary?.pending_classification ? MISSING.pending : "Choose a type"}</option>
                  ${typeOptions(draft.actor_category).map(option => html`
                    <option key=${option.value} value=${option.value} title=${option.meaning}>${option.label}</option>`)}
                </select>
                ${draftErrors.category_type && html`<small class="field-error">${draftErrors.category_type}</small>`}
                ${summary?.pending_classification && html`<small class="review-hint">${SENTENCES.pendingClassification}</small>`}
                ${summary?.category_type_retired && html`
                  <small class="review-hint">${typeLabel(draft.actor_category, RETIRED_CATCH_ALL)}</small>`}
              </label>
              <label class="review-stack"><span>${FIELDS.country}</span>
                <select class="review-inline" value=${normalizeCountry(draft.country) || ""} disabled=${!editing || !pending || busy}
                  onChange=${e => editCountry(e.target.value)}>
                  <option value="">${MISSING.notProvided}</option>
                  ${countryOptions().map(option => html`
                    <option key=${option.value} value=${option.value}>${option.label}</option>`)}
                  ${draft.country && !countryOptions().some(o => o.value === normalizeCountry(draft.country))
                    && html`<option value=${draft.country}>${draft.country}</option>`}
                </select></label>
              <label class=${"review-stack" + (draftErrors.location_city ? " invalid" : "")}><span>City</span>
                <input class="review-inline" value=${draft.location_city ?? ""} placeholder=${MISSING.notFound}
                  disabled=${!editing || !pending || busy || !(selected.editable_fields || []).includes("location_city")}
                  onInput=${e => edit("location_city", e.target.value)}/>
                ${draftErrors.location_city && html`<small class="field-error">${draftErrors.location_city}</small>`}
              </label>
              <label class="review-stack"><span>${FIELDS.state}</span>
                <select class="review-inline" value=${draft.state ?? ""} disabled=${!editing || !pending || busy}
                  onChange=${e => editState(e.target.value)}>
                  <option value="">${MISSING.notProvided}</option>
                  ${stateOptions().map(option => html`
                    <option key=${option.value} value=${option.value}>${option.label}</option>`)}
                </select></label>
              <label class="review-stack"><span>${FIELDS.region}</span>
                <input class="review-inline" value=${summary.region} readonly disabled aria-readonly="true"/></label>
            </div>
            ${twoWayKind(selected) === "update" && (() => {
              const row = factRows.find(item => item.key === "location");
              return row && (row.value || row.update || row.pending)
                && lightLine(html, {...row, label: "Location read from its pages"});
            })()}
            ${cardField(html, cardView, "primary_technical_focus", draft.primary_technical_focus, edit,
              !pending || busy, draftErrors.primary_technical_focus, "Technical Focus")}
            ${(() => {
              // One Funding box (15 Dec 2026: a second "Funding found on its pages" line repeated it). Funding the Light Pull found shows in the Funding box itself when the
              // record has none of its own (4 Nov 2026: the box said Not Found while
              // the funding sat on a separate line below it).
              const read = lightBoxes.common.find(row => row.key === "funding_signal" && !row.state && row.value);
              const found = read ? formatFactValue(read.value) : "";
              const own = draft.funding_summary;
              return html`${cardField(html, cardView, "funding_summary",
                own === undefined || own === null || own === "" ? found : own, edit,
                !pending || busy, draftErrors.funding_summary, "Funding")}`;
            })()}
            ${cardField(html, cardView, "current_activities", draft.current_activities, edit,
              !pending || busy, draftErrors.current_activities, "Current Activities")}

            <div class="review-hubs">
              ${cardLine(html, FIELDS.currentHubs, memberships.map(hub => `${hub.name || hub.hub_id}${
                hub.distance_miles != null ? ` (${hub.distance_miles} mi)` : ""}${hub.outside_radius
                ? ` — ${BADGES.hubMemberOutsideRadius}` : ""}`).join(" · "))}
              ${cardLine(html, FIELDS.suggestedHubs, suggestions.map(hub => `${hub.name || hub.hub_id}${
                hub.distance_miles != null ? ` (${hub.distance_miles} mi)` : ""}${hub.reason
                ? ` — ${hub.reason}` : ""}`).join(" · ") || MISSING.notYetChecked)}
              ${(selected?.agent_metadata?.new_sectors || []).length ? cardLine(html, "Suggested new sectors",
                html`${selected.agent_metadata.new_sectors.map(s => html`<span key=${s.name}><b>${s.name}</b>: ${
                  s.definition} </span>`)}<small class="review-hint">Not on GHUS's sector list yet. Approving
                  this record adds them to the list, with these definitions.</small>`) : null}
              <label class="review-line"><b>${BUTTONS.chooseHub}</b>
                <span class="review-value">
                <select class="review-inline" value=${hubIds[0] ?? ""} disabled=${!pending || busy}
                  onChange=${e => setHubIds(e.target.value ? [e.target.value] : [])}>
                  <option value="">${SENTENCES.noHubOption}</option>
                  ${hubOptions.map(option => html`
                    <option key=${option.hub_id} value=${option.hub_id}>${option.label}</option>`)}
                </select></span></label>
            </div>
            ` : html`
            <details class="mpeople review-profile" open>
              <summary>${selected.entity_type === "event" ? "Event profile" : "Person profile"}</summary>
              ${(CARD_FIELDS[selected.entity_type] || []).map(row => profileRow(html, cardView, draft, row,
                {edit, disabled: !pending || busy, errors: draftErrors}))}
            </details>`}

            ${!isActor && sources.length > 0 && html`<details class="msrc">
              <summary>${sources.length} web source${sources.length > 1 ? "s" : ""}</summary>
              ${sources.map((item, index) => html`<div key=${index} class="review-source">
                <a href=${item.url} target="_blank" rel="noreferrer">${item.url}</a>
                ${item.supports && html`<span class="dash"> — ${item.supports}</span>`}</div>`)}
            </details>`}

            ${isActor && html`<details class="mpeople review-collected" open>
              <summary>${SECTIONS.facts}</summary>
            ${twoWayKind(selected) === "update" && html`<p class="review-hint">${[
              selected.agent_metadata?.topic_name && `Sector: ${selected.agent_metadata.topic_name}.`,
              "Each value below is in the Directory; earlier readings are in Fact History.",
              (selected.agent_metadata?.changes || []).some(change => change.kind === "fact")
                && "A value marked Proposed has a change waiting below."].filter(Boolean).join(" ")}</p>`}
            <p class="review-group-title">${FIELDS.commonLightPull}</p>
            ${lightLines(html, lightBoxes.common.filter(row => !SHOWN_ELSEWHERE.has(row.key)))}

            <details class="review-subsection">
              <summary>${FACTS.history}</summary>
              ${!historyRows.length && html`<p class="muted">${SENTENCES.noFacts}</p>`}
              <div class="review-match"><table>
                <thead><tr>
                  <th>${FIELDS.field}</th><th>${FIELDS.value}</th><th>${FIELDS.dateRead}</th>
                  <th>${FIELDS.confidence}</th><th>${FACTS.current}</th>
                </tr></thead>
                <tbody>${historyRows.map((row, index) => html`<tr key=${row.key + index}>
                  <th scope="row">${row.label}</th>
                  <td>${formatFactValue(row.value)}</td>
                  <td>${row.dateRead ? shortDate(row.dateRead) : MISSING.notFound}</td>
                  <td>${row.confidence || MISSING.notFound}</td>
                  <td>${row.isCurrent ? FACTS.current : row.lifecycle || "Superseded"}</td>
                </tr>`)}</tbody></table></div>
            </details>
            ${deepFacts.length > 0 && html`<p class="review-group-title">Deep Pull</p>
              <div class="review-fact-lines">${deepFacts.map((fact, index) => html`<div
                class="review-line read" key=${index}><b>${factRowLabel(selected, String(fact.fact_key))}</b>
                <span class="review-value">${fact.collection_state === "found" || fact.value != null
                  ? formatFactValue(fact.value) : html`<span class="review-missing">Not Found</span>`}
                  ${fact.source_url && html`<small>Source: <a href=${fact.source_url} target="_blank"
                    rel="noreferrer">${pageLabel(fact.source_url)}</a></small>`}</span>
              </div>`)}</div>`}
            </details>`}

            <div class="review-card-foot">
              <label class="review-analyst-notes">
                <b>GHUS Notes</b>
                <textarea rows="3" maxlength="5000" value=${analystNotes} disabled=${!pending || busy}
                  placeholder=${selected.entity_type === "event"
                    ? "Who attended, what was worth it, whether to go next year. Link to the back-to-office report (OneDrive)."
                    : selected.entity_type === "person"
                      ? "How GHUS knows them: where you met, past conversations, who introduced them. Links to notes (OneDrive)."
                      : "Context only GHUS has: meetings, contacts, past collaboration. Links to reports (OneDrive)."}
                  onInput=${e => { setAnalystNotes(e.target.value);
                    keepNotesDraft(selected.candidate_id, e.target.value); }}></textarea>
                <small class="muted">Kept on the record when you verify it, as written by GHUS; Compass never writes here.</small>
              </label>
            </div>
            ${!isActor && selected.agent_metadata?._why && html`<div class="why">${selected.agent_metadata._why}</div>`}
            ${isActor && (() => {
              const found = supportingSources(selected);
              const strength = String(why?.strength || "").toLowerCase();
              return html`<details class="review-why">
                <summary>
                  <span class="review-why-title"><span aria-hidden="true">✦</span> Why COMPASS Identified This Organization</span>
                  <span class="review-why-meta">
                    ${why?.strength && html`<span class=${"review-status " + (MATCH_STRENGTH_CLASSES[strength] || "pending_review")}>${matchStrengthLabel(why.strength)} match</span>`}
                    <span class="muted">${found.length} supporting source${found.length === 1 ? "" : "s"}</span>
                  </span>
                </summary>
                <div class="review-why-body">
                  ${cardLine(html, "Identified Through", identifiedThrough(selected))}
                  ${why?.ghus_fit ? ghusFitLines(html, why.ghus_fit, sourceLink(html, why?.source_url))
                    : cardLine(html, FIELDS.whyItMatched, why?.reason || selected.agent_metadata?._why || "",
                      sourceLink(html, why?.source_url))}
                  <details class="review-why-sources">
                    <summary>Supporting Sources (${found.length})</summary>
                    ${found.length ? html`<ul>${found.map((s, index) => html`<li key=${index}>
                      <a class="compass-link" href=${s.url} target="_blank" rel="noreferrer">${s.title || s.publisher || s.url}</a>
                      <span class="muted">${[s.title && s.publisher, s.date && shortDate(s.date)].filter(Boolean).join(" · ")}</span>
                      ${s.supports && html`<p>${s.supports}</p>`}
                    </li>`)}</ul>` : html`<p class="muted">No source page was recorded for this record.</p>`}
                  </details>
                </div>
              </details>`;
            })()}
          </div>

          ${isFactReview(selected) && factChangeBlock(html, selected)}
          ${(() => {
            const others = relatedItems(data.candidates, selected);
            return others.length > 0 && html`<section class="review-section">
              <h3>Also waiting for this organization</h3>
              <ul class="review-evidence">${others.map(item => html`<li key=${item.id}>
                <strong>${item.label}</strong> <span>${item.run}</span>
                <button class="link" onClick=${() => openRecord(item.id)}>Open</button>
              </li>`)}</ul>
            </section>`;
          })()}
          ${twoWayKind(selected) === "update" && changesBlock(html, selected, {
            onDecide: decideChange, disabled: busy || writerDown, reviewer, setReviewer})}
          ${twoWayKind(selected) === "update" && updateHistoryBlock(html, selected)}
          ${!reviewItemKind(selected) && ["relationship", "hub"].includes(twoWayKind(selected)) && twoWayBlock(html, selected)}

          <!-- 5 POSSIBLE DUPLICATES -->
          ${matches.length > 0 && html`<section class="review-section">
            <h3><span class="review-step">5</span>${SECTIONS.duplicates}</h3>
            <p class="review-hint">${decisionKind === "same_existing"
              ? "Verify will merge it into the record marked below."
              : "Verify will add it as a new record. If it is one of these, mark it the same."}</p>
            ${matches.map((match, index) => html`<div class="review-match" key=${index}>
              <div class="review-match-head"><strong>${match.name || match.entity_id}</strong>
                ${match.pending_deletion && html`<span class="review-pill warn">Waiting for deletion</span>`}
                ${match.entity_id && pending && !twoWayKind(selected) && !match.pending_deletion && (
                  decisionKind === "same_existing" && targetId === String(match.entity_id)
                    ? html`<button class="review-act chosen" disabled=${busy}
                        onClick=${() => { setDecisionKind("new"); setTargetId(""); }}>Same record ✓ (undo)</button>`
                    : html`<button class="review-act" disabled=${busy}
                        onClick=${() => { setDecisionKind("same_existing"); setTargetId(String(match.entity_id)); }}>Same record</button>`)}</div>
              ${match.pending_deletion && html`<p class="review-hint warn">${pendingDeletionNote(match)}</p>`}
              <table><thead><tr>
                <th>${FIELDS.field}</th><th>This Candidate</th><th>Existing Record</th>
              </tr></thead>
              <tbody>${diffFields(draft, match).map(row => html`<tr key=${row.field}>
                <th scope="row">${reviewFieldLabel(row.field)}</th>
                <td>${formatFactValue(row.candidate)}</td>
                <td>${formatFactValue(row.existing)}</td>
              </tr>`)}</tbody></table>
            </div>`)}
          </section>`}

          <!-- 6 AUDIT & DETAILS -->
          <details class="review-section review-audit">
            <summary><span class="review-step">6</span>${SECTIONS.audit}</summary>
            <dl class="review-facts">
              <div><dt>${FIELDS.candidateId}</dt><dd>${selected.candidate_id}</dd></div>
              <div><dt>${FIELDS.runId}</dt><dd>${selected.source_run_id}</dd></div>
              <div><dt>${FIELDS.created}</dt><dd>${formatDate(selected.created_at)}</dd></div>

            </dl>
            ${editableHere.length > 0 && html`<div class="review-field-grid">
              ${editableHere.map(field =>
                textField(html, cardView, field, draft[field], edit, !pending || busy, draftErrors[field]))}
            </div>`}
            <details><summary>${FIELDS.rawCandidate}</summary>
              <pre>${JSON.stringify(selected.agent_metadata, null, 2)}</pre></details>
            <details><summary>${FIELDS.verificationHistory}</summary>
              <pre>${JSON.stringify(selected.agent_metadata?.verification_history
                || selected.agent_metadata?._verification || null, null, 2)}</pre></details>
          </details>

          <!-- DEEP PULL (GHUS, 7 Dec 2026): last on an organization's profile -->
          ${deepOffer && html`<section class="review-section review-deep" aria-labelledby="deep-pull-title">
            <div class="review-deep-head">
              <h3 id="deep-pull-title">Deep Pull</h3>
              ${deepOffer.blocked ? html`<p class="muted">${deepOffer.blocked}</p>`
                : !deepHere?.check && html`<p>${justVerified ? "Verified for this sector: a Deep Pull may now run. " : ""}Selected,
                  sector-specific detail on what ${deepOffer.name} does: the agent reads its own
                  website for the Deep items of its category, then searches the web for each item
                  its pages do not state. Nothing is written until you verify it here.</p>`}
              ${deepHere?.state === "planning" && html`<p role="status">Checking what a Deep Pull would read…</p>`}
              ${deepHere?.state === "running" && html`<p role="status">Reading its pages and searching the web
                for ${deepHere.plan?.fields?.length || ""} Deep items — a minute or two.</p>`}
              ${deepHere?.error && html`<p class="review-deep-error" role="alert">${deepHere.error}</p>`}
              ${["done", "rejected"].includes(deepHere?.state) && html`<p role="status">${deepHere.line}</p>`}
            </div>
            ${!deepOffer.blocked && !(deepHere?.check && ["review", "writing", "rejecting"].includes(deepHere.state))
              && html`<button type="button" class="btn"
              disabled=${busy || ["planning", "running"].includes(deepHere?.state)}
              onClick=${runDeepPull}>${deepHere?.state === "planning" ? "Checking…"
                : deepHere?.state === "running" ? "Running Deep Pull…"
                : ["done", "rejected"].includes(deepHere?.state) ? "Run another Deep Pull" : "Run a Deep Pull"}</button>`}
            ${deepHere?.check && ["review", "writing", "rejecting"].includes(deepHere.state) && (() => {
              const rows = deepCheckRows(deepHere.check, deepHere.texts);
              const editing = deepHere.editing && deepHere.state === "review";
              const shown = editing ? rows : rows.filter(row => !row.missing || row.edited);
              const missing = editing ? [] : rows.filter(row => row.missing && !row.edited);
              const pages = deepHere.check.pages_read || [];
              const working = deepHere.state !== "review";
              return html`<div class="review-deep-record">
                <p class="review-hint">${`${deepHere.check.topic?.name || "This sector"} · read `
                  + `${shortDate(deepHere.check.created_at)} · cost $${Number(deepHere.check.cost_usd || 0).toFixed(2)}`
                  + ` · waiting for your decision until ${shortDate(deepHere.check.decide_by)}`}</p>
                <div class="review-fact-lines">
                  ${shown.map(row => html`<div class="review-line read" key=${row.key}><b>${row.label}</b>
                    <span class="review-value">
                      ${editing ? html`<textarea rows=${Math.min(6, Math.max(2, row.text.split("\n").length))}
                          aria-label=${row.label} value=${row.text} placeholder="Not Found — type a value to add it"
                          onInput=${e => editDeepBox(row.key, e.target.value)}></textarea>`
                        : row.edited ? (row.text.trim() || html`<span class="review-missing">Left out</span>`)
                        : formatFactValue(row.value)}
                      ${row.edited && html`<small class="review-added">Edited by you: written as GHUS's own value.</small>`}
                      ${row.note && html`<small>${row.note}</small>`}
                      ${row.source && html`<small>Source: <a href=${row.source} target="_blank"
                        rel="noreferrer">${pageLabel(row.source)}</a></small>`}
                    </span>
                  </div>`)}
                  ${missing.length > 0 && html`<p class="review-hint review-not-found"><b>Not Found:</b>${" "}
                    ${missing.map(row => row.label).join(", ")}.</p>`}
                  ${pages.length > 0 && html`<p class="review-hint">Pages checked:
                    ${pages.map((url, index) => html`${index ? " · " : " "}<a key=${url} href=${url}
                      target="_blank" rel="noreferrer">${pageLabel(url)}</a>`)}</p>`}
                </div>
                <div class="review-deep-actions">
                  <button type="button" class="review-act" disabled=${busy || working}
                    onClick=${() => setDeep(d => ({...d, editing: !d.editing}))}>${editing ? "Done Editing" : "Edit"}</button>
                  <button type="button" class="review-act" disabled=${busy || working || !reviewer.trim()}
                    onClick=${rejectDeepPull}>${deepHere.state === "rejecting" ? "Rejecting…" : "Reject"}</button>
                  <button type="button" class="review-act primary" disabled=${busy || working || !reviewer.trim()}
                    onClick=${verifyDeepPull}>${deepHere.state === "writing" ? "Verifying…" : "Verify"}</button>
                </div>
              </div>`;
            })()}
          </section>`}

        ${reviewItemKind(selected)==="location"&&html`<section class="review-section review-decision"><h3>Location review</h3><p class="muted">The location could not be resolved${selected.agent_metadata?.pipeline?.reason?` (${String(selected.agent_metadata.pipeline.reason).replaceAll("_"," ")})`:""}. Enter the organization's US city and state; it is looked up in the Census gazetteer, nothing is guessed. If the organization is outside the US or has no single location, keep it unlocated and say why in the notes.</p><div class="review-field-grid"><label class="review-field"><span>City</span><input value=${itemCity} disabled=${!pending||busy||keepUnlocated} onInput=${e=>setItemCity(e.target.value)}/></label><label class="review-field"><span>State</span><input value=${itemState} disabled=${!pending||busy||keepUnlocated} onInput=${e=>setItemState(e.target.value)} placeholder="Texas or TX"/></label></div><label><input type="checkbox" checked=${keepUnlocated} disabled=${!pending||busy} onChange=${e=>setKeepUnlocated(e.target.checked)}/> Keep unlocated (reason required in notes)</label><label class="review-field"><span>Notes</span><textarea value=${notes} disabled=${!pending||busy} onInput=${e=>setNotes(e.target.value)}></textarea></label><button class="btn" disabled=${!canSubmitReviewItem({candidate:selected,kind:"location",reviewer,city:itemCity,state:itemState,keepUnlocated,notes,busy,admissionConfigured:data.admission_configured})} onClick=${()=>decideReviewItem(true)}>${busy?"Committing…":keepUnlocated?"Keep unlocated":"Locate organization"}</button></section>`}
        ${reviewItemKind(selected)==="relationship"&&html`<section class="review-section review-decision"><h3>Legacy relationship</h3><p><strong>${selected.display_name}</strong> → ${String(selected.agent_metadata?.pipeline?.legacy_relationship_type||"").replaceAll("_"," ")} → <strong>${selected.agent_metadata?.related_actor_name||selected.agent_metadata?.pipeline?.object_actor_id}</strong></p><p class="muted">This parent/child link came from the old database without a source. Verify only with the URL of a page that shows it; it then becomes a sourced "unit of" relationship. Reject if it is wrong.</p><label class="review-field"><span>Source URL</span><input type="url" value=${sourceUrl} disabled=${!pending||busy} onInput=${e=>setSourceUrl(e.target.value)} placeholder="https://"/></label><label class="review-field"><span>Notes</span><textarea value=${notes} disabled=${!pending||busy} onInput=${e=>setNotes(e.target.value)}></textarea></label><div class="review-actions"><button class="btn" disabled=${!canSubmitReviewItem({candidate:selected,kind:"relationship",reviewer,approve:true,sourceUrl,busy,admissionConfigured:data.admission_configured})} onClick=${()=>decideReviewItem(true)}>Verify with Source</button> <button class="btn danger" disabled=${!canSubmitReviewItem({candidate:selected,kind:"relationship",reviewer,approve:false,busy,admissionConfigured:data.admission_configured})} onClick=${()=>decideReviewItem(false)}>Reject</button></div></section>`}
          <!-- DECISION + STICKY FOOTER -->
          ${!reviewItemKind(selected) && html`
          ${(writerDown || canKeepBothLocations(selected)
              || (isUpdateProfile(selected) && (selected.agent_metadata?.changes || []).length > 0)) && html`
          <section class="review-section review-decision">
            ${writerDown && html`<p class="review-hint">${SENTENCES.writerUnavailable}</p>`}
            ${isUpdateProfile(selected) && (selected.agent_metadata?.changes || []).length > 0 && html`
              <p class="review-hint">Decide the ${selected.agent_metadata.changes.length} change(s) above
                first; then mark this profile as reviewed.</p>`}
            ${canKeepBothLocations(selected) && html`<label class="review-check">
              <input type="checkbox" checked=${decisionKind === "keep_both"} disabled=${!pending || busy}
                onChange=${e => setDecisionKind(e.target.checked ? "keep_both" : "new")}/>
              Keep Both Locations (the current one and the proposed one)</label>`}
          </section>`}

          <footer class="review-footer">
            ${selected.agent_metadata?.review_kind === "actor_profile" ? html`<p class="review-hint" role="status">${
              (selected.agent_metadata?.changes || []).length
                ? "Empty boxes were filled directly. Answer each proposed change above (Use New Value or Keep Current Value); this card closes when every change is answered."
                : "The update filled its empty boxes directly; nothing to decide."}</p>` : html`
            ${pending && blockedReason(draftErrors) && html`<p class="review-blocked" role="status">
              To save or verify, fix: ${blockedReason(draftErrors)}</p>`}
            ${/* 12 Nov 2026: Save Edits, Reject, Park, then Verify in orange; each asks once. */ ""}
            ${editing && twoWayKind(selected) !== "update" && html`<button class="review-act"
              disabled=${!pending || busy || Object.keys(draftErrors).length > 0}
              onClick=${save}>${BUTTONS.saveEdits}</button>`}
            <button class="review-act"
              disabled=${!pending || busy || writerDown || !canSubmitReview({candidate: selected, reviewer,
                decisionKind: "reject", busy, admissionConfigured: data.admission_configured})}
              onClick=${() => decide("reject")}>${twoWayKind(selected)
                ? TWO_WAY_ANSWERS[twoWayKind(selected)][1] : BUTTONS.reject}</button>
            ${/* A card already parked offers no Park (14 Dec 2026: it answered "already parked"). */ ""}
            ${!isParkedByReviewer(selected) && html`<button class="review-act"
              disabled=${!pending || busy || writerDown || !canSubmitReview({candidate: selected, reviewer,
                decisionKind: "defer", busy, admissionConfigured: data.admission_configured})}
              onClick=${() => decide("defer")}>${BUTTONS.park}</button>`}
            <button class="review-act primary" onClick=${() => decide()} disabled=${!canSubmitReview({
              candidate: selected, reviewer, decisionKind: verifyKind(decisionKind),
              targetId, busy, admissionConfigured: data.admission_configured, draftErrors,
            })}>${twoWayKind(selected) ? TWO_WAY_ANSWERS[twoWayKind(selected)][0] : BUTTONS.verify}</button>`}
          </footer>`}`}
        </article>`}
        </div>
      </div>`}
    </section>`;
  };
}
