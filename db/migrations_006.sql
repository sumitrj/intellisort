-- 006: tournaments. Two CVs meet in a match, judged by one judge per category; winners advance.
CREATE TYPE tournament_status AS ENUM ('draft', 'running', 'done', 'failed');
CREATE TYPE match_state       AS ENUM ('pending', 'live', 'done', 'failed');

CREATE TABLE tournament (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role_id               uuid NOT NULL REFERENCES role(id),
    name                  text NOT NULL,
    criteria              text NOT NULL,                 -- what should decide between the CVs, in the user's words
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
    position      int  NOT NULL,
    name          text NOT NULL,
    focus         text NOT NULL,                         -- what that judge looks for
    weight        real NOT NULL DEFAULT 1 CHECK (weight > 0),
    UNIQUE (tournament_id, position)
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
