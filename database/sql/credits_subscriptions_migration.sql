-- Credit wallet + subscriptions for the DRISHTI credit model
-- Free grant: 4 credits per user (reports / AI usage, 1 credit each)
-- Subscriptions: premium (₹5000/mo, 25 credits, 1 legal consult)
--                institution (₹10000/mo, 50 credits, 3 legal consults)

CREATE TABLE IF NOT EXISTS credit_ledger (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    delta           INTEGER NOT NULL,
    reason          VARCHAR(50) NOT NULL,
    reference_type  VARCHAR(50),
    reference_id    BIGINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_credit_ledger_user ON credit_ledger (user_id);

CREATE TABLE IF NOT EXISTS subscriptions (
    id                        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id                   BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    plan                      VARCHAR(20) NOT NULL CHECK (plan IN ('premium', 'institution')),
    razorpay_order_id         TEXT,
    razorpay_payment_id       TEXT,
    status                    VARCHAR(20) NOT NULL DEFAULT 'active'
                              CHECK (status IN ('active', 'expired', 'cancelled')),
    credits_granted           INTEGER NOT NULL,
    consultations_allowance   INTEGER NOT NULL,
    consultations_used        INTEGER NOT NULL DEFAULT 0,
    started_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at                TIMESTAMPTZ NOT NULL,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions (user_id);

-- Payments: tag each Razorpay transaction + link to subscription
ALTER TABLE payments ADD COLUMN IF NOT EXISTS kind VARCHAR(30) NOT NULL DEFAULT 'report';
ALTER TABLE payments ADD COLUMN IF NOT EXISTS plan VARCHAR(20);

-- Legal advisor experience drives consultation pricing tiers
ALTER TABLE legal_advisor_profiles ADD COLUMN IF NOT EXISTS experience_years INTEGER;
