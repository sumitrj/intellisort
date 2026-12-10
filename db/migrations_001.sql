-- 001: intake stage support (applied to the live DB; also folded into schema.sql for fresh installs)
ALTER TABLE source_batch ADD COLUMN IF NOT EXISTS total_files int NOT NULL DEFAULT 0;
ALTER TABLE source_batch ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE stage_run ADD COLUMN IF NOT EXISTS batch_id uuid REFERENCES source_batch(id);
ALTER TABLE stage_run ALTER COLUMN started_at SET DEFAULT now();
ALTER TABLE flag ADD COLUMN IF NOT EXISTS parameter_version_id uuid REFERENCES parameter_version(id);
