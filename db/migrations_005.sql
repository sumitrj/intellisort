-- 005: every read run is an upload operation: timestamped (created_at) and owned by a user
ALTER TABLE source_batch ADD COLUMN IF NOT EXISTS created_by uuid REFERENCES app_user(id);

-- Backfill from the audit log, which recorded the acting user of every earlier batch creation.
UPDATE source_batch b SET created_by = a.user_id
FROM audit_event a
WHERE a.entity = 'source_batch' AND a.action = 'create' AND a.entity_id = b.id
  AND b.created_by IS NULL AND a.user_id IS NOT NULL;
