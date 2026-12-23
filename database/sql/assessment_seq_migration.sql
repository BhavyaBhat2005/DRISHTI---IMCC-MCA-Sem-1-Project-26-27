-- Per-user assessment serial number.
-- Each user sees their own Assessment #1, #2, ... independent of the global id.
-- Backfills existing rows ordered by creation time; stays stable on delete.

ALTER TABLE assessments ADD COLUMN IF NOT EXISTS user_seq INTEGER;

WITH ranked AS (
    SELECT id,
           ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY created_at, id) AS rn
    FROM assessments
)
UPDATE assessments a
SET user_seq = r.rn
FROM ranked r
WHERE a.id = r.id;
