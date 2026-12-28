// The Review label dictionary (Appendix F).
//
// Every string the Review screen shows comes from here. No component hard-codes
// UI text. Two rules, both tested:
//
//   1. Title Case. Principal words are capitalised, including after a hyphen or
//      a slash ("Nonprofit-Operated", "Local / Municipal"). The short function
//      words (a, and, by, for, in, of, or, the, to, with) stay lower case unless
//      they come first ("Unit of", "Public or Government Hospital"). Acronyms
//      stay upper case: UM6P, OCP, TRL, SME, FFRDC, E&I, DC, US.
//   2. Data is never re-cased. Actor names, descriptions, source titles and
//      quotes display exactly as stored. That is why SENTENCES below is kept
//      separate: it holds prose the UI owns, not data it displays.

export const SECTIONS = {
  hubProposals: "Hub Recommendations",
  reviewActions: "Review Actions",
  identity: "Identity & Classification",
  location: "Location & Parent",
  sector: "Sector, Topic & Hub",
  facts: "Facts Found",
  duplicates: "Possible Duplicates",
  audit: "Audit & Details",
};

export const BUTTONS = {
  approveHub: "Approve Hub",
  rejectHub: "Reject Hub",
  verify: "Verify",
  park: "Park",
  reject: "Reject",
  saveEdits: "Save Edits",
  leaveUnassigned: "Leave Unassigned",
  chooseHub: "Choose Hub",
  continueUpdating: "Continue Updating This Map?",
  refresh: "Refresh Now",
  cancel: "Cancel",
  confirm: "Confirm",
  addSector: "+ Add a New Sector…",
  createSector: "Create Sector",
  addingSector: "Creating…",
};

export const FIELDS = {
  hubName: "Hub Name",
  hubRadius: "Radius in Miles, Up to 200",
  hubRejectReason: "Reason to Reject",
  newSectorName: "New Sector Name",
  newSectorDescription: "What the Sector Covers, Optional",
  families: "Independent Families",
  categories: "Matched Categories",
  clusterRadius: "Core / Cluster Radius",
  hubCreated: "Hub Created",
  proposedMembers: "Proposed Members",
  name: "Name",
  otherNames: "Other Names",
  website: "Website",
  description: "Description",
  actorCategory: "Category",
  categoryType: "Category Type",
  classificationNote: "Classification Note",
  country: "Country",
  state: "State",
  region: "Region",
  city: "City",
  coordinates: "Coordinates",
  multiLocation: "Multi-Location",
  parentOrganization: "Parent Organization",
  parentLinkType: "Link Type",
  parentSource: "Source",
  otherRelationships: "Other Relationships",
  sector: "Sector",
  primarySector: "Sector",
  otherSectors: "Other Sectors",
  commonLightPull: "Common Fields",
  categoryLightPull: "Category-Specific Fields",
  whyItMatched: "Why It Matched",
  strength: "Strength",
  topic: "Topic",
  hub: "Hub",
  currentHubs: "Current Hub Assignments",
  suggestedHubs: "Suggested Hubs",
  distance: "Distance",
  suggestion: "Suggestion",
  field: "Field",
  value: "Value",
  source: "Source",
  dateRead: "Date Read",
  confidence: "Confidence",
  origin: "Origin",
  um6pOcpConnection: "UM6P/OCP Connection",
  reviewer: "Reviewer",
  notes: "Notes",
  rejectionReason: "Rejection Reason",
  recordKind: "Record Type",
  reviewState: "Review State",
  reviewReason: "Review Reason",
  sourceRun: "Source Run",
  search: "Search by Keyword",
  status: "Status",
  legacyActorType: "Legacy Organization Type",
  candidateId: "Candidate ID",
  runId: "Run ID",
  created: "Created",
  verificationHistory: "Verification History",
  editHistory: "Edit History",
  rawCandidate: "Raw Candidate Data",
  trl: "Stage or TRL",
  rankings: "Rankings",
  ghusNotes: "GHUS Notes",
  ghusEventNotes: "GHUS Event Notes",
  requestedBy: "Requested by",
  requestedVia: "Requested Via",
  lastRun: "Last Run",
  nextDue: "Next Due",
  runs: "Runs",
};

export const BADGES = {
  actor: "Organization",
  event: "Event",
  person: "Person",
  imported: "Imported",
  parked: "Parked",
  pending: "Pending Review",  // as the directory says it (Nouhaila, 3 Nov 2026)
  verified: "Verified",
  rejected: "Rejected",
  migratedBaseline: "Verified · Migrated Baseline",
  possibleDuplicate: "Possible Duplicate",
  categoryDoubt: "Category Doubt",
  geocodeFailed: "Geocode Failed",
  awaitingVerification: "Awaiting Verification",
  awaitingPersonVerification: "Awaiting Person Verification",
  awaitingEventVerification: "Awaiting Event Verification",
  hubNeedsReview: "Hub Needs Review",
  hubAssignment: "Hub Assignment",
  sameTopicOverlap: "Same Topic Overlap",
  hubRadiusOverlap: "Hub Radius Overlap",
  hubMemberOutsideRadius: "Hub Member Outside Radius",
  hubCenterDrift: "Hub Center Drift",
  hubProposal: "Hub Proposal",
  factConflict: "Fact Conflict",
  pendingUpdate: "Pending Update",
  identityReview: "Identity Review",
  affiliationChange: "Affiliation Change",
  classificationReview: "Classification Review",
  geocodeReview: "Geocode Review",
  newHubProposal: "New Hub Proposal",
  pendingHumanUpdate: "Pending Human Update",
  alreadyExists: "Already Exists",
  newRecord: "New Record",
  notChecked: "Database Match Not Checked",
  testData: "Test Data",
  readOnly: "Read Only",
  active: "Active",
  paused: "Paused",
  expired: "Expired",
  cancelled: "Cancelled",
  dryRun: "Dry Run",
  live: "Live",
  currentlyAssigned: "Currently Assigned",
  suggested: "Suggested",
  hubDimension: "Decides Hub",
  secondary: "Secondary",
  high: "High",
  medium: "Medium",
  low: "Low",
  strong: "Strong",
  moderate: "Moderate",
  weak: "Weak",
};

export const QUEUE = {
  title: "Queue",
  preRedesignBacklog: "Pre-Redesign Backlog",
  shown: "Shown",
  allRuns: "All Runs",
  allTypes: "All Types",
  allCategories: "All Categories",
  allSectors: "All Sectors",
  allRegions: "All Regions",
  allReasons: "All Reasons",
  all: "All",
};

export const FACTS = {
  current: "Current",
  history: "History",
  found: "Found",
  notFoundInSources: "Not Found in Sources Read So Far",
  toggleHistory: "Show History",
  toggleCurrent: "Show Current",
};

export const TRIGGERS = {
  manual: "Manual",
  subscription: "Subscription",
  scheduled_event: "Scheduled Event",
  migration: "Migration",
};

// How a subscription was asked for. The database stores a code; a reviewer
// reads words. Raw codes never reach the screen.
export const REQUESTED_VIA = {
  map_verification: "Map Verification",
  review_updates: "Review Updates",
};

export const CADENCES = {
  once: "Once",
  weekly: "Weekly",
  monthly: "Monthly",
  quarterly: "Quarterly",
};

// Prose the UI owns. Full sentences, so normal sentence capitalisation applies
// and the Title Case test skips this block by design.
export const SENTENCES = {
  hubApproved: "Approved",
  hubDecisionHelp: "Approving creates the hub and adds the ticked organizations as its members. Untick any that do not belong; others join later, one by one, when their record is updated.",
  completenessNotVerification: "Complete is not verified: a GHUS person still checks each value.",
  noSectorMatched: (described) => `No GHUS sector matched this organization. Its page describes its work as: ${described}. If none of the sectors fits, add a new one.`,
  sectorNeedsReviewer: "A new sector is recorded as your decision: COMPASS could not tell who you are, so try again after signing in.",
  sectorCreated: (name) => `Sector “${name}” added. It is now in every sector list.`,
  sectorExisted: (name) => `Sector “${name}” already exists and has been selected.`,
  noHubCreated: "No — a proposal only.",
  hubProposalsExplain: "Detection proposes; GHUS decides. A proposal never creates a hub — it records a cluster that met every threshold, for a person to accept or refuse.",
  hubProposalsSub: "Assign organizations to existing hubs or propose new hubs",
  reviewActionsSub: "Organizations, people, and events",
  hubProposalsNone: "No open hub proposals. Detection runs produce a proposal only when a cluster meets every threshold.",
  hubProposalsUnavailable: "Hub proposals aren't available on this computer.",
  demoLabel: "Example / test data — not GHUS-verified production data.",
  queueEmpty: "No results match these filters.",
  queueLoading: "Loading results…",
  queueSelectOne: "Select a result from the list.",
  noFacts: "No details have been recorded for this record yet.",
  pageTitle: "Review Results",
  pageLead: "Review and make a decision on COMPASS findings — new records and updates for your review.",
  failClosed:
    "Decisions are turned off on this computer: saving decisions to the Directory isn't " +
    "set up yet.",
  writerUnavailable:
    "Decisions can't be saved right now, so Verify, Park and Reject are turned off " +
    "until the Directory can be reached again.",
  schemaMismatch:
    "Decisions are turned off: the Directory doesn't match what Review Results expects.",
  noParent: "No parent organization recorded. A standalone organization is a complete record.",
  parentPickerRule:
    "Only Unit of and Operated by record parenthood, and each one needs a source. " +
    "Member of, Portfolio of, Spinout of, Funded by and Collaborates with are " +
    "relationships, not parenthood, and are shown read-only below.",
  regionDerived: "Derived from the state. Not editable.",
  membershipsKept:
    "Existing memberships are never replaced or removed here. A member that now sits " +
    "outside the radius is flagged, not dropped.",
  suggestionIsNotADecision:
    "A suggestion is the deterministic rule's proposal, not an assignment. Choose one, " +
    "choose a different hub, or leave the organization unassigned.",
  noHubOption: "Not Applicable — No Hub",
  subscriptionsExplain:
    "Organization updates are opt-in. Each subscription keeps a stated scope current for a " +
    "stated period; nothing outside one is swept. The event update schedule is separate " +
    "and unchanged.",
  subscriptionsNone:
    "No subscriptions yet. One is created when a map is verified, or from here once the " +
    "scheduler contract is built.",
  subscriptionsUnavailable:
    "Subscriptions aren't available on this computer.",
  subscriptionNoScope:
    "No scope recorded — this subscription would sweep everything and must not run.",
  hubDropdownRule:
    "Only existing hubs are listed. A new hub is never created here: detection proposes " +
    "one and GHUS decides.",
  lightPullBoxes:
    "These are the details Compass collects for this organization type. Every field " +
    "stays visible, including the empty ones, because an empty field is itself an answer.",
  chooseCategoryForBoxes:
    "Choose a Category to see the fields collected for it.",
  deepIsSeparate:
    "Full-profile details, collected only after GHUS verifies the record.",
  sectorDecidesHub:
    "Hub membership is decided on sector. An organization joins a hub because it works in that " +
    "hub's sector and sits inside its radius.",
  topicIsSecondary:
    "Topic is the specific thing this organization was found for. It is recorded on the record and " +
    "on any hub proposal, but it no longer decides hub membership.",
  categoryChangeWarning:
    "Changing the Category clears the Category Type, because a type belongs to " +
    "exactly one category. Choose a new type before saving.",
  notApplicableNeedsNote:
    "Not Applicable is a deliberate choice, never a stand-in for missing data. " +
    "Give a one-line note saying what the doubt is; this record goes to GHUS for review.",
  pendingClassification:
    "This legacy record has no category type. It is not being treated as Not Applicable.",
  noDeletion: "Record will be kept, not deleted.",
  // 14 Dec 2026: Verify only saves the record (new database); the old flow's profile and
  // hub steps are left out, so the sentence is true on both platforms.
  parkedInDirectory:
    "This record was parked into the Directory: verify or reject it here, and edit it in the Directory.",
  verifyConsequences:
    "Verifying saves this organization to the Ecosystem Directory. " +
    "The decision is kept in history permanently.",
  reviewerRequired:
    "There is no authenticated identity yet, so the reviewer name is recorded as typed. " +
    "It is never defaulted or guessed.",
  migratedBaseline:
    "Imported from the Phase 1 map as Verified. No reviewer and no review date were " +
    "recorded, because none exist.",
  duplicatesNoMerge:
    "Compare the records side by side. Nothing is merged automatically.",
  trlStartupOnly: "TRL is recorded for startups only, and only when a source publishes it.",
  rankingsUniversityOnly:
    "Rankings are recorded for universities only. A department never inherits its " +
    "university's ranking.",
  ghusNotesOnly: "Only GHUS writes this field; Compass never does.",
  eventNotesEmpty: "Empty. Only GHUS writes this field; Compass never does.",
  personDiscoveryDisabled:
    "Person discovery is disabled. Existing person candidates are shown for review only.",
  auditIntro:
    "Identifiers, raw candidate data and legacy fields. Nothing here is part of the " +
    "decision; it is here so the decision can be audited.",
  backlogGroup:
    "Everything found before the redesign cutoff, shown together. The original run is " +
    "unchanged and still visible under Audit & Details.",
  noRunRecorded: "Not recorded",
};

/** Every label the Title Case rule applies to, for the test to walk. */
export const TITLE_CASE_GROUPS = {
  SECTIONS, BUTTONS, FIELDS, BADGES, QUEUE, FACTS, TRIGGERS, CADENCES, REQUESTED_VIA,
};

export const TITLE_CASE_LOWER_WORDS = new Set([
  "a", "and", "by", "for", "in", "of", "or", "the", "to", "with",
]);

export const ACRONYMS = new Set([
  "UM6P", "OCP", "TRL", "SME", "FFRDC", "E&I", "DC", "US", "ID", "VC", "IP",
  "UM6P/OCP",
]);
