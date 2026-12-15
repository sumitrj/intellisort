-- Sieve data model. Everything definitional is versioned:
--   <entity>            stable identity (+ pointer to current version)
--   <entity>_version    immutable, append-only rows; references always target a version.

CREATE EXTENSION IF NOT EXISTS vector;

-- ───────────── enums ─────────────
CREATE TYPE user_role      AS ENUM ('recruiter', 'manager', 'admin');
CREATE TYPE rule_kind      AS ENUM ('must_have', 'weight', 'tiebreaker');
CREATE TYPE severity       AS ENUM ('info', 'warn', 'block');
CREATE TYPE stage_name     AS ENUM ('read', 'details', 'rank', 'write', 'check', 'send', 'map');
CREATE TYPE run_state      AS ENUM ('queued', 'running', 'done', 'failed', 'cancelled');
CREATE TYPE item_state     AS ENUM ('queued', 'running', 'done', 'flagged', 'failed');
CREATE TYPE result_kind    AS ENUM ('value', 'rank', 'verdict');
CREATE TYPE override_action AS ENUM ('edit', 'pin', 'exclude');
CREATE TYPE app_status     AS ENUM ('new', 'active', 'shortlisted', 'excluded', 'duplicate');
CREATE TYPE duplicate_status AS ENUM ('open', 'merged', 'separate');
CREATE TYPE check_state    AS ENUM ('pending', 'passed', 'flagged');
CREATE TYPE outbox_status  AS ENUM ('queued', 'sending', 'sent', 'failed', 'undone');
CREATE TYPE batch_state    AS ENUM ('scanning', 'ready', 'failed', 'paused', 'reset');

CREATE TYPE tournament_status AS ENUM ('draft', 'running', 'done', 'failed');
CREATE TYPE match_state       AS ENUM ('pending', 'live', 'done', 'failed');

-- ───────────── users ─────────────
CREATE TABLE app_user (
    id     uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email  text NOT NULL UNIQUE,
    name   text NOT NULL,
    role   user_role NOT NULL DEFAULT 'recruiter'
);

-- ───────────── DEFINE: role & JD ─────────────
CREATE TABLE role (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    title           text NOT NULL,
    owner_id        uuid NOT NULL REFERENCES app_user(id),
    current_lens_id uuid,                       -- FK added after lens_version exists
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE jd_version (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id    uuid NOT NULL REFERENCES role(id),
    version    int  NOT NULL,
    body       text NOT NULL,
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (role_id, version)
);

-- ───────────── DEFINE: registry (parameters, rules, prompts, review rules) ─────────────
CREATE TABLE parameter (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    key             text NOT NULL UNIQUE,
    current_version int
);
CREATE TABLE parameter_version (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    parameter_id    uuid NOT NULL REFERENCES parameter(id),
    version         int  NOT NULL,
    name            text NOT NULL,
    description     text NOT NULL,
    examples        jsonb NOT NULL DEFAULT '[]',
    type            text NOT NULL,
    extraction_hint text,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (parameter_id, version)
);

CREATE TABLE priority_rule (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    current_version int
);
CREATE TABLE priority_rule_version (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    rule_id    uuid NOT NULL REFERENCES priority_rule(id),
    version    int  NOT NULL,
    kind       rule_kind NOT NULL,
    condition  jsonb NOT NULL,
    effect     jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (rule_id, version)
);

CREATE TABLE message_prompt (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    current_version int
);
CREATE TABLE message_prompt_version (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    prompt_id  uuid NOT NULL REFERENCES message_prompt(id),
    version    int  NOT NULL,
    template   text NOT NULL,
    examples   jsonb NOT NULL DEFAULT '[]',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (prompt_id, version)
);

CREATE TABLE review_rule (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    current_version int
);
CREATE TABLE review_rule_version (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    review_rule_id uuid NOT NULL REFERENCES review_rule(id),
    version        int  NOT NULL,
    check_text     text NOT NULL,
    severity       severity NOT NULL DEFAULT 'block',
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (review_rule_id, version)
);

-- ───────────── DEFINE: the frozen lens ─────────────
CREATE TABLE lens_version (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id             uuid NOT NULL REFERENCES role(id),
    version             int  NOT NULL,
    jd_version_id       uuid NOT NULL REFERENCES jd_version(id),
    prompt_version_id   uuid NOT NULL REFERENCES message_prompt_version(id),
    max_params_per_call int  NOT NULL DEFAULT 8 CHECK (max_params_per_call > 0),
    frozen_at           timestamptz NOT NULL DEFAULT now(),
    UNIQUE (role_id, version)
);
ALTER TABLE role
    ADD CONSTRAINT role_current_lens_fk FOREIGN KEY (current_lens_id) REFERENCES lens_version(id);

CREATE TABLE lens_parameter (
    lens_version_id      uuid NOT NULL REFERENCES lens_version(id),
    parameter_version_id uuid NOT NULL REFERENCES parameter_version(id),
    group_no             int  NOT NULL DEFAULT 0,
    PRIMARY KEY (lens_version_id, parameter_version_id)
);
CREATE TABLE lens_rule (
    lens_version_id uuid NOT NULL REFERENCES lens_version(id),
    rule_version_id uuid NOT NULL REFERENCES priority_rule_version(id),
    position        int  NOT NULL,
    PRIMARY KEY (lens_version_id, rule_version_id)
);
CREATE TABLE lens_review_rule (
    lens_version_id        uuid NOT NULL REFERENCES lens_version(id),
    review_rule_version_id uuid NOT NULL REFERENCES review_rule_version(id),
    PRIMARY KEY (lens_version_id, review_rule_version_id)
);

-- Working copy of a lens while the recruiter edits it; frozen into lens_version on demand.
CREATE TABLE lens_draft (
    role_id               uuid PRIMARY KEY REFERENCES role(id),
    jd_version_id         uuid REFERENCES jd_version(id),
    parameter_version_ids uuid[] NOT NULL DEFAULT '{}',
    rules                 jsonb  NOT NULL DEFAULT '[]',   -- [{kind, condition, effect}]
    prompt_template       text,
    prompt_examples       jsonb  NOT NULL DEFAULT '[]',
    review_rules          jsonb  NOT NULL DEFAULT '[]',   -- [{check_text, severity}]
    updated_at            timestamptz NOT NULL DEFAULT now()
);

-- ───────────── DATA: sources, candidates, documents ─────────────
CREATE TABLE source_batch (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id     uuid NOT NULL REFERENCES role(id),
    folder_link text NOT NULL,
    scanned_at  timestamptz,
    total_files int NOT NULL DEFAULT 0,
    created_at  timestamptz NOT NULL DEFAULT now(),
    created_by  uuid REFERENCES app_user(id),            -- an upload operation: who, and when (created_at)
    state       batch_state NOT NULL DEFAULT 'scanning'
);

CREATE TABLE candidate (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    current_version  int,
    last_activity_at timestamptz NOT NULL DEFAULT now()   -- 12-month retention sweep
);
CREATE TABLE candidate_version (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES candidate(id),
    version      int  NOT NULL,
    name         text,
    email        text,
    phone        text,
    merged_into  uuid REFERENCES candidate(id),           -- undoable merge = a new version
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (candidate_id, version)
);
CREATE INDEX candidate_version_email_idx ON candidate_version (lower(email));

CREATE TABLE document (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id    uuid NOT NULL REFERENCES candidate(id),
    current_version int
);
CREATE TABLE document_version (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES document(id),
    batch_id    uuid NOT NULL REFERENCES source_batch(id),
    version     int  NOT NULL,
    filepath    text NOT NULL,
    file_hash   text NOT NULL,
    markdown    text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (document_id, version)
);
CREATE INDEX document_version_hash_idx ON document_version (file_hash);

-- Local bge-m3 embedding of the candidate profile (semantic map input)
CREATE TABLE document_embedding (
    document_version_id uuid PRIMARY KEY REFERENCES document_version(id),
    embedding           vector(1024) NOT NULL
);

CREATE TABLE application (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id uuid NOT NULL REFERENCES candidate(id),
    role_id      uuid NOT NULL REFERENCES role(id),
    status       app_status NOT NULL DEFAULT 'new',
    UNIQUE (candidate_id, role_id)
);

-- A suspected same-person pair inside one role's pool. Decisions are kept: 'separate' survives re-scans,
-- 'merged' is undoable (applications and the candidate_version.merged_into link are restored).
CREATE TABLE duplicate_pair (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id      uuid NOT NULL REFERENCES role(id),
    candidate_a  uuid NOT NULL REFERENCES candidate(id),
    candidate_b  uuid NOT NULL REFERENCES candidate(id),
    confidence   text NOT NULL,                        -- likely | possible
    reasons      jsonb NOT NULL,
    status       duplicate_status NOT NULL DEFAULT 'open',
    winner_id    uuid REFERENCES candidate(id),
    detail       jsonb NOT NULL DEFAULT '{}',          -- prior application statuses, for undo
    decided_by   uuid REFERENCES app_user(id),
    decided_at   timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    CHECK (candidate_a < candidate_b),
    UNIQUE (role_id, candidate_a, candidate_b)
);

-- ───────────── EXECUTE: stage engine ─────────────
CREATE TABLE stage_run (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    lens_version_id uuid NOT NULL REFERENCES lens_version(id),
    batch_id        uuid REFERENCES source_batch(id),
    stage           stage_name NOT NULL,
    state           run_state NOT NULL DEFAULT 'queued',
    started_at      timestamptz DEFAULT now()
);

CREATE TABLE run_item (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    stage_run_id   uuid NOT NULL REFERENCES stage_run(id),
    application_id uuid REFERENCES application(id),       -- NULL for pool-level (map) items
    inputs_hash    text NOT NULL,
    state          item_state NOT NULL DEFAULT 'queued',
    attempts       int  NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX run_item_once_idx ON run_item (stage_run_id, application_id)
    WHERE application_id IS NOT NULL;
CREATE INDEX run_item_queue_idx ON run_item (state) WHERE state = 'queued';  -- SKIP LOCKED queue

CREATE TABLE result (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_item_id          uuid NOT NULL REFERENCES run_item(id),
    parameter_version_id uuid REFERENCES parameter_version(id),
    document_version_id  uuid REFERENCES document_version(id),
    kind                 result_kind NOT NULL,
    value                jsonb NOT NULL,
    evidence_quote       text,
    inputs_hash          text NOT NULL,
    stale                boolean NOT NULL DEFAULT false,
    -- a value must cite its parameter and its source text
    CHECK (kind <> 'value' OR (parameter_version_id IS NOT NULL AND document_version_id IS NOT NULL))
);
CREATE INDEX result_run_item_idx ON result (run_item_id);

CREATE TABLE flag (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    run_item_id uuid NOT NULL REFERENCES run_item(id),
    reason      text NOT NULL,
    parameter_version_id uuid REFERENCES parameter_version(id),   -- the detail the flag is about
    resolved_by uuid REFERENCES app_user(id)
);

CREATE TABLE override (
    id        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    result_id uuid NOT NULL REFERENCES result(id),
    by_user   uuid NOT NULL REFERENCES app_user(id),
    action    override_action NOT NULL,
    value     jsonb,
    at        timestamptz NOT NULL DEFAULT now()
);

-- ───────────── EXECUTE: email & send ─────────────
CREATE TABLE email_version (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    application_id uuid NOT NULL REFERENCES application(id),
    run_item_id    uuid REFERENCES run_item(id),
    version        int  NOT NULL,
    subject        text NOT NULL,
    body           text NOT NULL,
    check_state    check_state NOT NULL DEFAULT 'pending',
    approved_by    uuid REFERENCES app_user(id),
    UNIQUE (application_id, version)
);

CREATE TABLE outbox (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email_version_id uuid NOT NULL REFERENCES email_version(id),
    application_id   uuid NOT NULL UNIQUE REFERENCES application(id),   -- sent at most once
    graph_msg_id     text,
    status           outbox_status NOT NULL DEFAULT 'queued',
    sent_at          timestamptz
);

-- ───────────── EXECUTE: semantic map ─────────────
CREATE TABLE cluster (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    stage_run_id uuid NOT NULL REFERENCES stage_run(id),
    label        text,
    description  text,
    terms        jsonb NOT NULL DEFAULT '[]',          -- what sets the group apart
    x            real,
    y            real,
    z            real
);
CREATE TABLE cluster_member (
    cluster_id     uuid NOT NULL REFERENCES cluster(id),
    application_id uuid NOT NULL REFERENCES application(id),
    x              real,
    y              real,
    z              real,
    fit_tier       text,
    PRIMARY KEY (cluster_id, application_id)
);

-- ───────────── tournaments ─────────────
CREATE TABLE tournament (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id               uuid NOT NULL REFERENCES role(id),
    name                  text NOT NULL,
    criteria              text NOT NULL,                 -- what should decide between the CVs, in the user's words
    criteria_version      int  NOT NULL DEFAULT 1,       -- current version; history in tournament_criteria_version
    kind                  text NOT NULL DEFAULT 'knockout' CHECK (kind IN ('knockout', 'compare', 'competition')),
    selection             jsonb NOT NULL DEFAULT '{}',           -- competition: the host's entry rules, as written
    match_size            int  NOT NULL DEFAULT 2 CHECK (match_size BETWEEN 2 AND 6),   -- candidates per match group
    advance               int  NOT NULL DEFAULT 1 CHECK (advance >= 1),                 -- how many go through from each group
    exchanges             int  NOT NULL DEFAULT 1 CHECK (exchanges BETWEEN 1 AND 3),
    status                tournament_status NOT NULL DEFAULT 'draft',
    winner_application_id uuid REFERENCES application(id),
    created_by            uuid REFERENCES app_user(id),
    created_at            timestamptz NOT NULL DEFAULT now(),
    finished_at           timestamptz
);

-- The categorical victory scores: each category has its own judge.
CREATE TABLE tournament_category (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tournament_id uuid NOT NULL REFERENCES tournament(id),
    version       int  NOT NULL DEFAULT 1,                -- the criteria version this category belongs to
    position      int  NOT NULL,
    name          text NOT NULL,
    focus         text NOT NULL,                         -- what that judge looks for
    weight        real NOT NULL DEFAULT 1 CHECK (weight > 0),
    UNIQUE (tournament_id, version, position)
);

CREATE TABLE tournament_entrant (
    tournament_id  uuid NOT NULL REFERENCES tournament(id),
    application_id uuid NOT NULL REFERENCES application(id),
    seed           int  NOT NULL,
    PRIMARY KEY (tournament_id, application_id)
);

CREATE TABLE tournament_match (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tournament_id         uuid NOT NULL REFERENCES tournament(id),
    round                 int  NOT NULL,
    slot                  int  NOT NULL,
    label                 text NOT NULL,
    heat                  int  NOT NULL DEFAULT 0,       -- which match group of its stage (round)
    criteria_version      int  NOT NULL DEFAULT 1,       -- judged under this version, and keeps it
    criteria_hash         text NOT NULL DEFAULT '',      -- cache key: same fingerprint + same CVs = reusable result
    a_doc_hash            text NOT NULL DEFAULT '',      -- the CVs as they were when it was played
    b_doc_hash            text NOT NULL DEFAULT '',
    a_application_id      uuid NOT NULL REFERENCES application(id),
    b_application_id      uuid NOT NULL REFERENCES application(id),
    state                 match_state NOT NULL DEFAULT 'pending',
    winner_application_id uuid REFERENCES application(id),
    a_total               real,
    b_total               real,
    summary               text,
    error                 text,
    started_at            timestamptz,
    finished_at           timestamptz,
    UNIQUE (tournament_id, round, slot)
);

-- Everything said in a match, in order. Live text streams over the wire; finished turns are kept here.
CREATE TABLE tournament_turn (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id         uuid NOT NULL REFERENCES tournament_match(id),
    seq              int  NOT NULL,
    category_id      uuid REFERENCES tournament_category(id),
    speaker          text NOT NULL CHECK (speaker IN ('commentator', 'A', 'B', 'judge')),
    text             text NOT NULL,
    quotes_total     int  NOT NULL DEFAULT 0,           -- quotes cited from the CV
    quotes_verified  int  NOT NULL DEFAULT 0,           -- of those, found word for word in the CV
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (match_id, seq)
);

CREATE TABLE tournament_score (
    match_id    uuid NOT NULL REFERENCES tournament_match(id),
    category_id uuid NOT NULL REFERENCES tournament_category(id),
    a_score     real NOT NULL,
    b_score     real NOT NULL,
    winner      text NOT NULL CHECK (winner IN ('A', 'B', 'tie')),
    PRIMARY KEY (match_id, category_id)
);

-- Append-only history of the criteria text. Every version records who made it, when, and why.
CREATE TABLE tournament_criteria_version (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tournament_id uuid NOT NULL REFERENCES tournament(id),
    version       int  NOT NULL,
    criteria      text NOT NULL,
    note          text,                                  -- why it changed (the judgement it came from, or 'created')
    criteria_hash text NOT NULL DEFAULT '',              -- fingerprint of criteria + categories + exchanges (the cache key)
    created_by    uuid REFERENCES app_user(id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tournament_id, version)
);

-- The user passes judgement on a match (overall, or on one category): who they would have picked, and why.
-- It is feedback for the criteria; `applied_in_version` says which revision took it into account.
CREATE TABLE tournament_judgement (
    id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id           uuid NOT NULL REFERENCES tournament_match(id),
    category_id        uuid REFERENCES tournament_category(id),   -- NULL = the match overall
    pick               text NOT NULL CHECK (pick IN ('A', 'B', 'tie')),
    note               text,
    user_id            uuid NOT NULL REFERENCES app_user(id),
    created_at         timestamptz NOT NULL DEFAULT now(),
    applied_in_version int
);

CREATE INDEX tournament_match_cache_idx ON tournament_match (criteria_hash) WHERE state = 'done';

-- Matches a comparison uses but did not play itself (preloaded from earlier tournaments).
CREATE TABLE comparison_match (
    tournament_id uuid NOT NULL REFERENCES tournament(id),
    match_id      uuid NOT NULL REFERENCES tournament_match(id),
    reused        boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tournament_id, match_id)
);


-- Who was in which match group, how they placed, and who went through. Rewritten when a stage is (re)computed.
CREATE TABLE competition_heat (
    tournament_id  uuid NOT NULL REFERENCES tournament(id),
    stage          int  NOT NULL,
    heat           int  NOT NULL,
    application_id uuid NOT NULL REFERENCES application(id),
    heat_rank      int  NOT NULL,
    rating         real NOT NULL,
    advanced       boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tournament_id, stage, application_id)
);

-- ───────────── audit ─────────────
CREATE TABLE audit_event (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       uuid REFERENCES app_user(id),
    action        text NOT NULL,
    entity        text NOT NULL,
    entity_id     uuid,
    ai_output_ref uuid,
    detail        jsonb NOT NULL DEFAULT '{}',
    at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_event_entity_idx ON audit_event (entity, entity_id);

-- ───────────── immutability: version rows are append-only ─────────────
CREATE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only (version rows are immutable)', TG_TABLE_NAME;
END $$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'jd_version','parameter_version','priority_rule_version','message_prompt_version',
        'review_rule_version','lens_version','lens_parameter','lens_rule','lens_review_rule',
        'candidate_version','document_version','audit_event','tournament_criteria_version']
    LOOP
        EXECUTE format(
          'CREATE TRIGGER %I BEFORE UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION forbid_mutation()',
          t || '_immutable', t);
    END LOOP;
END $$;
