-- 007: tournament criteria are versioned, and the user's judgement of a match is feedback that revises them.
ALTER TABLE tournament ADD COLUMN criteria_version int NOT NULL DEFAULT 1;

-- Categories belong to a criteria version; a revision writes a new set instead of editing the old one.
ALTER TABLE tournament_category ADD COLUMN version int NOT NULL DEFAULT 1;
ALTER TABLE tournament_category DROP CONSTRAINT tournament_category_tournament_id_position_key;
ALTER TABLE tournament_category ADD UNIQUE (tournament_id, version, position);

-- A match is judged under the version that was current when it started, and keeps it.
ALTER TABLE tournament_match ADD COLUMN criteria_version int NOT NULL DEFAULT 1;

-- Append-only history of the criteria text. Every version records who made it, when, and why.
CREATE TABLE tournament_criteria_version (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tournament_id uuid NOT NULL REFERENCES tournament(id),
    version       int  NOT NULL,
    criteria      text NOT NULL,
    note          text,                                  -- why it changed (the judgement it came from, or 'created')
    created_by    uuid REFERENCES app_user(id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tournament_id, version)
);
CREATE TRIGGER tournament_criteria_version_immutable BEFORE UPDATE OR DELETE ON tournament_criteria_version
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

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
