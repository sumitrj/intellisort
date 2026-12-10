-- 003: semantic map. A cluster remembers the terms that set it apart; the map run remembers its pool.
ALTER TABLE cluster ADD COLUMN IF NOT EXISTS terms jsonb NOT NULL DEFAULT '[]';
