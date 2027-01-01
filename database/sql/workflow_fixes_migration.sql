-- Additive migration for simplified consultations & admin support replies.
-- Safe and idempotent.

BEGIN;

-- Consultations: separate citations column + advisor-only reschedule counter
ALTER TABLE consultations
    ADD COLUMN IF NOT EXISTS citations TEXT,
    ADD COLUMN IF NOT EXISTS advisor_reschedule_count INTEGER NOT NULL DEFAULT 0;

-- Support tickets: ensure public-enquiry columns exist, allow anonymous user_id,
-- and support admin replies.
ALTER TABLE support_tickets
    ADD COLUMN IF NOT EXISTS email VARCHAR(255),
    ADD COLUMN IF NOT EXISTS organisation VARCHAR(150),
    ADD COLUMN IF NOT EXISTS enquiry_type VARCHAR(50) NOT NULL DEFAULT 'support',
    ADD COLUMN IF NOT EXISTS admin_reply TEXT,
    ADD COLUMN IF NOT EXISTS replied_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS replied_by BIGINT REFERENCES users (user_id) ON DELETE SET NULL;

ALTER TABLE support_tickets
    ALTER COLUMN user_id DROP NOT NULL;

COMMIT;
