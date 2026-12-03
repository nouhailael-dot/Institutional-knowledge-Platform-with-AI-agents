-- New database, migration 002: the tables the platform needs around the records.
-- Design: docs/DATABASE_NEW_DESIGN.md (26 tables). Migration 001 created record,
-- organization, event, person; this one creates the other 21:
--   A. hub (the fourth record type)
--   B. reference lists: sector, category, category_type, state, us_city
--   C. accounts: role, app_user, notification, audit
--   D. requests and runs: request, run, run_item, usage
--   E. sources, links and history: source, record_source, relationship, change_log
--   F. review: review_item, decision
--   G. Ask: search_doc
-- It then links the record tables to these lists (category, state, city, sector, users).
-- Sectors and topics are lists inside the record tables (Field definitions.docx), so the
-- design's record_sector table is not needed.
-- Rollback: rollback/002_platform_tables.sql.

BEGIN;

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

-- ---------------------------------------------------------------------------
-- A. Hubs: a hub is a record (status, notes, sources, decisions come from the shared
--    tables); its members are rows in relationship (type 'member of hub').
-- ---------------------------------------------------------------------------
CREATE TABLE directory.hub (
    record_id uuid PRIMARY KEY,
    record_type text NOT NULL DEFAULT 'hub' CHECK (record_type = 'hub'),
    name text NOT NULL,
    description text,
    topics text[],
    primary_sectors text[],
    secondary_sectors text[],
    city text,
    city_id integer,
    state char(2) CHECK (state IS NULL OR state ~ '^[A-Z]{2}$'),
    country text,
    center_latitude numeric(9,6),
    center_longitude numeric(9,6),
    radius_miles numeric(6,1),
    official_websites text[],
    composition_narrative text,
    programs_and_labs_narrative text,
    talent_narrative text,
    research_infrastructure_narrative text,
    industry_integration_narrative text,
    international_engagement_narrative text,
    strategic_value_summary text,
    core_topic_strengths text,
    upstream_inputs text,
    downstream_outputs text,
    integrated_flow_description text,
    constraints_summary text,
    funding_summary text,
    cross_hub_themes text,
    FOREIGN KEY (record_id, record_type) REFERENCES directory.record (record_id, record_type)
);
COMMENT ON TABLE directory.hub IS 'One row per hub (approved or proposed; the status is in record). Members are relationship rows of type ''member of hub''. Narrative columns as in the current hub table, shown in the Directory and indexed for Ask.';
COMMENT ON COLUMN directory.hub.radius_miles IS 'How far from the centre a member may be (Architecture V2 section 2).';

-- ---------------------------------------------------------------------------
-- B. Reference lists
-- ---------------------------------------------------------------------------
CREATE TABLE directory.sector (
    sector_id serial PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL UNIQUE,
    description text,
    is_thematic boolean NOT NULL DEFAULT false,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE directory.sector IS 'The broad sectors (Water, Energy...): the sector filter''s options. A new name is added when none fits.';

CREATE TABLE directory.category (
    name text PRIMARY KEY,
    code text NOT NULL UNIQUE,
    definition text,
    sort_order smallint NOT NULL DEFAULT 0,
    active boolean NOT NULL DEFAULT true
);
COMMENT ON TABLE directory.category IS 'The 12 organization categories with their definitions: read by the agent''s prompt, the dropdowns, the Data Feed checks and Review.';

CREATE TABLE directory.category_type (
    category text NOT NULL REFERENCES directory.category (name) ON UPDATE CASCADE,
    name text NOT NULL,
    code text NOT NULL,
    definition text,
    is_other boolean NOT NULL DEFAULT false,
    sort_order smallint NOT NULL DEFAULT 0,
    active boolean NOT NULL DEFAULT true,
    PRIMARY KEY (category, name),
    UNIQUE (category, code)
);
COMMENT ON TABLE directory.category_type IS 'The types within each category (Department, Accelerator...), with their definitions.';

CREATE TABLE directory.state (
    state_code char(2) PRIMARY KEY CHECK (state_code ~ '^[A-Z]{2}$'),
    name text NOT NULL UNIQUE,
    region text NOT NULL CHECK (region IN ('Northeast', 'Mid-Atlantic', 'Southeast',
        'Midwest / Great Lakes', 'South Central / Texas Gulf', 'Mountain West / Rocky Mountain',
        'West Coast / Pacific')),
    other_spellings text[] NOT NULL DEFAULT '{}',
    is_district boolean NOT NULL DEFAULT false
);
COMMENT ON TABLE directory.state IS 'US states: turns "Arizona" or "Ariz." into AZ on save (other_spellings) and gives the region for the region filter.';

CREATE TABLE directory.us_city (
    city_id serial PRIMARY KEY,
    state_code char(2) NOT NULL REFERENCES directory.state (state_code),
    name text NOT NULL,
    census_name text,
    normalized_name text NOT NULL,
    latitude numeric(9,6) NOT NULL,
    longitude numeric(9,6) NOT NULL,
    census_geoid text UNIQUE,
    source_url text,
    UNIQUE (state_code, census_name)
);
CREATE INDEX us_city_lookup_idx ON directory.us_city (state_code, normalized_name);
COMMENT ON TABLE directory.us_city IS 'US cities with coordinates: one spelling per city for the city filter (name, without the census word), and distances for hubs.';

-- ---------------------------------------------------------------------------
-- C. Accounts (passwords and sessions stay in Supabase Auth, auth.users)
-- ---------------------------------------------------------------------------
CREATE TABLE directory.role (
    code text PRIMARY KEY,
    label text NOT NULL,
    description text,
    permissions text[] NOT NULL DEFAULT '{}'
);
COMMENT ON TABLE directory.role IS 'Roles (admin, editor, viewer...) and what each may do.';

CREATE TABLE directory.app_user (
    user_id uuid PRIMARY KEY REFERENCES auth.users (id),
    email text NOT NULL UNIQUE,
    full_name text,
    role text NOT NULL REFERENCES directory.role (code),
    status text NOT NULL DEFAULT 'Invited' CHECK (status IN ('Invited', 'Active', 'Deactivated', 'Revoked')),
    invited_by uuid REFERENCES directory.app_user (user_id),
    invitation_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz,
    sessions_valid_after timestamptz,
    deactivated_at timestamptz,
    deactivated_by uuid REFERENCES directory.app_user (user_id),
    preferences jsonb NOT NULL DEFAULT '{}'
);
COMMENT ON TABLE directory.app_user IS 'Team members, with the same id as their Supabase Auth account. An invitation is a user with status Invited.';
COMMENT ON COLUMN directory.app_user.sessions_valid_after IS 'Signing out everywhere: sessions started before this time are refused.';

CREATE TABLE directory.notification (
    notification_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL REFERENCES directory.app_user (user_id),
    kind text NOT NULL,
    title text NOT NULL,
    body text,
    link text,
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    dedupe_key text,
    email_requested boolean NOT NULL DEFAULT false,
    emailed_at timestamptz,
    UNIQUE (user_id, dedupe_key)
);
CREATE INDEX notification_unread_idx ON directory.notification (user_id) WHERE read_at IS NULL;
COMMENT ON TABLE directory.notification IS 'Messages shown to a user ("your map has finished") and whether they were read.';

CREATE TABLE directory.audit (
    audit_id bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    user_id uuid REFERENCES directory.app_user (user_id),
    user_label text,
    action text NOT NULL,
    detail jsonb,
    client_addr inet
);
CREATE INDEX audit_time_idx ON directory.audit (occurred_at);
COMMENT ON TABLE directory.audit IS 'Logins and admin actions (invitations, role changes). Actions on records are in decision and change_log.';

-- ---------------------------------------------------------------------------
-- D. Requests and runs
-- ---------------------------------------------------------------------------
CREATE TABLE directory.request (
    request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('Explore and Map', 'Update request', 'Data Feed import', 'Record check')),
    title text NOT NULL,
    owner_user_id uuid REFERENCES directory.app_user (user_id),
    scope jsonb NOT NULL DEFAULT '{}',
    cadence text,
    next_due_at timestamptz,
    end_date date,
    budget_usd numeric(10,2) CHECK (budget_usd IS NULL OR budget_usd >= 0),
    status text NOT NULL DEFAULT 'Active' CHECK (status IN ('Draft', 'Active', 'Paused', 'Ended')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX request_owner_idx ON directory.request (owner_user_id, kind);
CREATE INDEX request_due_idx ON directory.request (next_due_at) WHERE status = 'Active';
COMMENT ON TABLE directory.request IS 'What someone asked for: a map, an update request, a Data Feed import, a record check, with its scope (record types, sectors, topic, place, period), schedule, end date and budget.';

CREATE TABLE directory.run (
    run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id uuid NOT NULL REFERENCES directory.request (request_id),
    status text NOT NULL DEFAULT 'Running' CHECK (status IN ('Running', 'Waiting for budget', 'Stopped', 'Finished', 'Failed')),
    trigger text NOT NULL DEFAULT 'Manual' CHECK (trigger IN ('Manual', 'Scheduled')),
    started_by uuid REFERENCES directory.app_user (user_id),
    started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    cost_usd numeric(10,4) NOT NULL DEFAULT 0,
    budget_approved_usd numeric(10,2),
    counts jsonb NOT NULL DEFAULT '{}',
    state jsonb NOT NULL DEFAULT '{}',
    error text,
    CHECK (finished_at IS NULL OR finished_at >= started_at)
);
CREATE INDEX run_request_idx ON directory.run (request_id, started_at);
COMMENT ON TABLE directory.run IS 'One execution of a request: status, cost, approved budget, counts, and state (so a stopped map can resume).';

CREATE TABLE directory.run_item (
    run_item_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id uuid NOT NULL REFERENCES directory.run (run_id),
    record_type text NOT NULL CHECK (record_type IN ('organization', 'event', 'person', 'hub')),
    payload jsonb NOT NULL,
    why_matched text,
    match_strength text CHECK (match_strength IN ('Strong', 'Moderate')),
    scores jsonb,
    selected boolean NOT NULL DEFAULT true,
    outcome text NOT NULL DEFAULT 'Not saved' CHECK (outcome IN ('Not saved', 'Saved', 'Waiting in Review', 'Duplicate', 'Rejected')),
    outcome_note text,
    saved_record_id uuid REFERENCES directory.record (record_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((outcome = 'Saved') = (saved_record_id IS NOT NULL))
);
CREATE INDEX run_item_run_idx ON directory.run_item (run_id);
CREATE INDEX run_item_record_idx ON directory.run_item (saved_record_id);
COMMENT ON TABLE directory.run_item IS 'One thing a run found (a map card, an import row, a search result): Why it matched for that search, and what happened to it. Found By on the record page.';
COMMENT ON COLUMN directory.run_item.scores IS 'The web agent''s internal ranking scores; never shown to people (25 Nov decision).';

CREATE TABLE directory.usage (
    usage_id bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    user_id uuid REFERENCES directory.app_user (user_id),
    run_id uuid REFERENCES directory.run (run_id),
    kind text NOT NULL,
    trigger text,
    reference text,
    input_tokens integer,
    output_tokens integer,
    cost_usd numeric(10,6) NOT NULL DEFAULT 0,
    cost_basis text,
    detail jsonb
);
CREATE INDEX usage_time_idx ON directory.usage (occurred_at);
CREATE INDEX usage_user_idx ON directory.usage (user_id, occurred_at);
CREATE INDEX usage_run_idx ON directory.usage (run_id);
COMMENT ON TABLE directory.usage IS 'Every AI or search call: who, for which run, tokens and cost. Feeds the spending pages.';

-- ---------------------------------------------------------------------------
-- E. Sources, links and history
-- ---------------------------------------------------------------------------
CREATE TABLE directory.source (
    source_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    url text,
    title text,
    kind text NOT NULL CHECK (kind IN ('Web page', 'Uploaded document', 'Directory', 'GHUS')),
    trust_tier text,
    read_at timestamptz,
    file_path text,
    content_sha256 text,
    run_id uuid REFERENCES directory.run (run_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (url IS NOT NULL OR file_path IS NOT NULL OR kind = 'GHUS')
);
CREATE INDEX source_url_idx ON directory.source (url);
COMMENT ON TABLE directory.source IS 'Every page read or document uploaded: link, title, kind, trust tier (used to choose between sources), date read, the file in Storage when uploaded.';

CREATE TABLE directory.record_source (
    record_source_id bigserial PRIMARY KEY,
    record_id uuid NOT NULL REFERENCES directory.record (record_id),
    source_id uuid NOT NULL REFERENCES directory.source (source_id),
    field_name text,
    supports text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX record_source_unique_idx ON directory.record_source (record_id, source_id, coalesce(field_name, ''));
CREATE INDEX record_source_record_idx ON directory.record_source (record_id);
COMMENT ON TABLE directory.record_source IS 'Which sources back which record, and what each supports. field_name is set when the agent gave a source for one data field (the web agent), empty when it gave sources for the whole card (the Map).';

CREATE TABLE directory.relationship (
    relationship_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    from_record_id uuid NOT NULL REFERENCES directory.record (record_id),
    type text NOT NULL CHECK (type IN ('unit of', 'operated by', 'spinout of', 'member of',
        'portfolio of', 'funded by', 'collaborates with', 'affiliated with', 'organizes',
        'sponsors', 'participates in', 'speaks at', 'member of hub')),
    to_record_id uuid NOT NULL REFERENCES directory.record (record_id),
    role text,
    is_current boolean NOT NULL DEFAULT true,
    last_confirmed_year smallint,
    distance_miles numeric(7,1),
    source_id uuid REFERENCES directory.source (source_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid REFERENCES directory.app_user (user_id),
    CHECK (from_record_id <> to_record_id),
    UNIQUE (from_record_id, type, to_record_id)
);
CREATE INDEX relationship_to_idx ON directory.relationship (to_record_id, type);
COMMENT ON TABLE directory.relationship IS 'Every link between two records, with its type (Architecture V2 section 6) and source: units, parents, spinouts, members, a person''s organization, an event''s organizers and sponsors, hub members.';
COMMENT ON COLUMN directory.relationship.distance_miles IS 'For member of hub: the distance from the hub''s centre.';

CREATE TABLE directory.change_log (
    change_id bigserial PRIMARY KEY,
    record_id uuid NOT NULL REFERENCES directory.record (record_id),
    field_name text NOT NULL,
    old_value jsonb,
    new_value jsonb,
    changed_by_user_id uuid REFERENCES directory.app_user (user_id),
    changed_by_agent text,
    source_id uuid REFERENCES directory.source (source_id),
    run_id uuid REFERENCES directory.run (run_id),
    changed_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((changed_by_user_id IS NULL) <> (changed_by_agent IS NULL))
);
CREATE INDEX change_log_record_idx ON directory.change_log (record_id, changed_at);
COMMENT ON TABLE directory.change_log IS 'Every change to a record''s data: field, old and new value, who (a person or an agent), source, when. The record''s trail.';

-- ---------------------------------------------------------------------------
-- F. Review and decisions
-- ---------------------------------------------------------------------------
CREATE TABLE directory.review_item (
    review_item_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    kind text NOT NULL CHECK (kind IN ('New record', 'New value', 'Possible duplicate', 'Category doubt', 'Hub proposal')),
    record_id uuid REFERENCES directory.record (record_id),
    other_record_id uuid REFERENCES directory.record (record_id),
    run_id uuid REFERENCES directory.run (run_id),
    run_item_id uuid REFERENCES directory.run_item (run_item_id),
    field_name text,
    current_value jsonb,
    proposed_value jsonb,
    source_id uuid REFERENCES directory.source (source_id),
    payload jsonb,
    status text NOT NULL DEFAULT 'Waiting' CHECK (status IN ('Waiting', 'Approved', 'Rejected', 'Withdrawn')),
    owner_user_id uuid REFERENCES directory.app_user (user_id),
    created_at timestamptz NOT NULL DEFAULT now(),
    decided_at timestamptz,
    CHECK (kind <> 'New value' OR (record_id IS NOT NULL AND field_name IS NOT NULL)),
    CHECK (kind <> 'Possible duplicate' OR other_record_id IS NOT NULL)
);
CREATE INDEX review_item_waiting_idx ON directory.review_item (owner_user_id, kind) WHERE status = 'Waiting';
CREATE INDEX review_item_record_idx ON directory.review_item (record_id);
COMMENT ON TABLE directory.review_item IS 'Everything waiting for a person: a new record, a new value for an existing record, a possible duplicate, a doubtful category, a proposed hub.';

CREATE TABLE directory.decision (
    decision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    record_id uuid REFERENCES directory.record (record_id),
    review_item_id uuid REFERENCES directory.review_item (review_item_id),
    action text NOT NULL CHECK (action IN ('Verify', 'Park', 'Reject', 'Edit', 'Delete', 'Restore',
        'Merge', 'Remove from directory', 'Approve change', 'Reject change', 'Approve hub', 'Reject hub')),
    by_user_id uuid NOT NULL REFERENCES directory.app_user (user_id),
    decided_at timestamptz NOT NULL DEFAULT now(),
    reason text,
    notes text,
    snapshot jsonb,
    CHECK (record_id IS NOT NULL OR review_item_id IS NOT NULL),
    CHECK (action NOT IN ('Delete', 'Merge') OR snapshot IS NOT NULL)
);
CREATE INDEX decision_record_idx ON directory.decision (record_id, decided_at);
CREATE INDEX decision_user_idx ON directory.decision (by_user_id, decided_at);
COMMENT ON TABLE directory.decision IS 'Every Verify, Park, Reject, Edit, Delete, Restore, Merge and hub approval, with who, when and why; a copy of the record (snapshot) for Delete and Merge so they can be undone.';

-- ---------------------------------------------------------------------------
-- G. Ask
-- ---------------------------------------------------------------------------
CREATE TABLE directory.search_doc (
    record_id uuid PRIMARY KEY REFERENCES directory.record (record_id),
    doc_text text NOT NULL,
    embedding extensions.vector(1024),
    doc_tsv tsvector,
    content_sha256 text,
    indexed_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX search_doc_tsv_idx ON directory.search_doc USING gin (doc_tsv);
CREATE INDEX search_doc_embedding_idx ON directory.search_doc USING hnsw (embedding extensions.vector_cosine_ops);
COMMENT ON TABLE directory.search_doc IS 'Each record''s text, embedding (1024 numbers, as today) and keyword index, so Ask finds records by meaning and by word. Re-indexed when record.updated_at is newer than indexed_at.';

-- ---------------------------------------------------------------------------
-- Links from the record tables to the lists above
-- ---------------------------------------------------------------------------
ALTER TABLE directory.record
    ADD FOREIGN KEY (owner_user_id) REFERENCES directory.app_user (user_id),
    ADD FOREIGN KEY (created_by) REFERENCES directory.app_user (user_id),
    ADD FOREIGN KEY (deleted_by) REFERENCES directory.app_user (user_id);

ALTER TABLE directory.organization
    ADD FOREIGN KEY (category) REFERENCES directory.category (name) ON UPDATE CASCADE,
    ADD FOREIGN KEY (category, category_type) REFERENCES directory.category_type (category, name) ON UPDATE CASCADE,
    ADD FOREIGN KEY (primary_sector) REFERENCES directory.sector (name) ON UPDATE CASCADE,
    ADD FOREIGN KEY (state) REFERENCES directory.state (state_code),
    ADD FOREIGN KEY (city_id) REFERENCES directory.us_city (city_id);
ALTER TABLE directory.event
    ADD FOREIGN KEY (state) REFERENCES directory.state (state_code),
    ADD FOREIGN KEY (city_id) REFERENCES directory.us_city (city_id);
ALTER TABLE directory.person
    ADD FOREIGN KEY (state) REFERENCES directory.state (state_code),
    ADD FOREIGN KEY (city_id) REFERENCES directory.us_city (city_id);
ALTER TABLE directory.hub
    ADD FOREIGN KEY (state) REFERENCES directory.state (state_code),
    ADD FOREIGN KEY (city_id) REFERENCES directory.us_city (city_id);

CREATE INDEX organization_city_idx ON directory.organization (city_id);
CREATE INDEX event_city_idx ON directory.event (city_id);
CREATE INDEX person_city_idx ON directory.person (city_id);

COMMIT;
