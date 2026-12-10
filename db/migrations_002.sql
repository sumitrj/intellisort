-- 002: duplicate detection (applied to the live DB; also folded into schema.sql for fresh installs)
ALTER TYPE app_status ADD VALUE IF NOT EXISTS 'duplicate';
CREATE TYPE duplicate_status AS ENUM ('open', 'merged', 'separate');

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
