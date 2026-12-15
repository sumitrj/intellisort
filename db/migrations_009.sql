-- 009: hosted competitions. The host sets who may enter (selection), how many candidates meet in each match group
-- (match size), how many advance, and the match criteria (the tournament's own criteria versions).
ALTER TABLE tournament DROP CONSTRAINT tournament_kind_check;
ALTER TABLE tournament ADD CONSTRAINT tournament_kind_check CHECK (kind IN ('knockout', 'compare', 'competition'));
ALTER TABLE tournament ADD COLUMN selection jsonb NOT NULL DEFAULT '{}';   -- the host's entry rules, kept as written
ALTER TABLE tournament ADD COLUMN match_size int NOT NULL DEFAULT 2 CHECK (match_size BETWEEN 2 AND 6);
ALTER TABLE tournament ADD COLUMN advance int NOT NULL DEFAULT 1 CHECK (advance >= 1);

ALTER TABLE tournament_match ADD COLUMN heat int NOT NULL DEFAULT 0;      -- which match group of its stage (round)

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
