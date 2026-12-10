-- 004: pause and reset of a reading run
ALTER TYPE batch_state ADD VALUE IF NOT EXISTS 'paused';
ALTER TYPE batch_state ADD VALUE IF NOT EXISTS 'reset';
