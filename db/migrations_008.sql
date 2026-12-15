-- 008: compare = rank any set of candidates from cached pairwise matches; map gets a third coordinate.
-- A played match is reusable by any later comparison with the same criteria fingerprint and the same CVs.
ALTER TABLE tournament ADD COLUMN kind text NOT NULL DEFAULT 'knockout' CHECK (kind IN ('knockout', 'compare'));
ALTER TABLE tournament_criteria_version ADD COLUMN criteria_hash text NOT NULL DEFAULT '';
ALTER TABLE tournament_match ADD COLUMN criteria_hash text NOT NULL DEFAULT '';   -- fingerprint of criteria+categories+exchanges
ALTER TABLE tournament_match ADD COLUMN a_doc_hash text NOT NULL DEFAULT '';      -- the CVs as they were when it was played
ALTER TABLE tournament_match ADD COLUMN b_doc_hash text NOT NULL DEFAULT '';
CREATE INDEX tournament_match_cache_idx ON tournament_match (criteria_hash) WHERE state = 'done';

-- Matches a comparison uses but did not play itself (preloaded from earlier tournaments).
CREATE TABLE comparison_match (
    tournament_id uuid NOT NULL REFERENCES tournament(id),
    match_id      uuid NOT NULL REFERENCES tournament_match(id),
    reused        boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tournament_id, match_id)
);

ALTER TABLE cluster ADD COLUMN z real;
ALTER TABLE cluster_member ADD COLUMN z real;
