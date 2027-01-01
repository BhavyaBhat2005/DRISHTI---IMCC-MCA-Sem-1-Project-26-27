-- ============================================================================
-- DRISHTI - PostgreSQL Schema (with pgvector for RAG embeddings)
-- Covers: Users & RBAC, Legal Advisor Profiles, Password Reset OTPs,
--         Regulation Documents & Amendments, Chunks & Requirements (RAG),
--         Compliance Findings, Feature Assessments, Payments, Consultations,
--         and Support Tickets.
-- ============================================================================

-- Enable pgvector extension for vector similarity search on law chunks & findings.
-- Note: pgvector must be installed in your PostgreSQL instance.
-- If it is not installed yet, comment out this line and replace VECTOR(384)
-- columns below with DOUBLE PRECISION[] or JSONB temporarily.
CREATE EXTENSION IF NOT EXISTS vector;

-- ============================================================================
-- 1. USERS & ROLE-BASED ACCESS (Single table + CHECK constraint)
-- ============================================================================
CREATE TABLE IF NOT EXISTS users (
    user_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name      VARCHAR(150) NOT NULL,
    email          VARCHAR(255) NOT NULL UNIQUE,
    phone          VARCHAR(20),
    password_hash  TEXT NOT NULL,
    role           VARCHAR(30) NOT NULL DEFAULT 'user'
                   CHECK (role IN ('user', 'legal_advisor', 'admin')),
    organisation   VARCHAR(150),
    industry       VARCHAR(100),
    notification_prefs JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_users_role ON users (role);

-- Role-specific extension table for legal advisors (matches bar_id on legal-login.html)
CREATE TABLE IF NOT EXISTS legal_advisor_profiles (
    user_id           BIGINT PRIMARY KEY REFERENCES users (user_id) ON DELETE CASCADE,
    bar_id            VARCHAR(100) NOT NULL UNIQUE,
    specialization    VARCHAR(150),
    experience_years  INTEGER CHECK (experience_years IS NULL OR experience_years >= 0),
    consultation_fee  NUMERIC(10, 2) CHECK (consultation_fee IS NULL OR consultation_fee >= 0),
    is_verified       BOOLEAN NOT NULL DEFAULT FALSE,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 2. PASSWORD RESET (OTP Flow)
-- ============================================================================
CREATE TABLE IF NOT EXISTS password_reset (
    email        VARCHAR(255) PRIMARY KEY,
    otp_hash     CHAR(64) NOT NULL,
    expires_at   TIMESTAMPTZ NOT NULL,
    attempts     INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    is_verified  BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================================
-- 3. REGULATION DOCUMENTS, CHUNKS & REQUIREMENTS (Laws & Amendments / RAG)
-- ============================================================================
CREATE TABLE IF NOT EXISTS regulation_documents (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name                VARCHAR(255) NOT NULL,
    version_label       VARCHAR(100) NOT NULL,
    status              VARCHAR(30) NOT NULL DEFAULT 'active'
                        CHECK (status IN ('draft', 'active', 'superseded', 'archived')),
    -- Self-reference to track amendments / newer versions of the same law
    parent_document_id  BIGINT REFERENCES regulation_documents (id) ON DELETE SET NULL,
    effective_date      DATE,
    source_url          TEXT,
    created_by          BIGINT REFERENCES users (user_id) ON DELETE SET NULL,
    created_date        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_updated_by     BIGINT REFERENCES users (user_id) ON DELETE SET NULL,
    last_updated_date   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (name, version_label)
);

CREATE INDEX IF NOT EXISTS idx_regulation_documents_status
    ON regulation_documents (status);
CREATE INDEX IF NOT EXISTS idx_regulation_documents_parent
    ON regulation_documents (parent_document_id);

-- ERD: REGULATION DOCUMENT (1:N) REGULATIONS CHUNK ("SPLIT INTO")
-- Adjust VECTOR(384) to match your embedding model (e.g., 384 MiniLM, 768 Gemini, 1536 OpenAI)
CREATE TABLE IF NOT EXISTS regulation_chunks (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reg_id      BIGINT NOT NULL REFERENCES regulation_documents (id) ON DELETE CASCADE,
    section_no  VARCHAR(100),
    content     TEXT NOT NULL,
    embedding   VECTOR(384),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_regulation_chunks_reg_id
    ON regulation_chunks (reg_id);

-- ERD: REGULATIONS CHUNK (1:N) REGULATORY REQUIREMENT ("SOURCE OF")
CREATE TABLE IF NOT EXISTS regulatory_requirements (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reg_id          BIGINT NOT NULL REFERENCES regulation_documents (id) ON DELETE CASCADE,
    chunk_id        BIGINT REFERENCES regulation_chunks (id) ON DELETE SET NULL,
    clause_no       VARCHAR(100),
    clause          TEXT NOT NULL,
    category        VARCHAR(100),
    concept_groups  TEXT[],
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_regulatory_requirements_reg_id
    ON regulatory_requirements (reg_id);
CREATE INDEX IF NOT EXISTS idx_regulatory_requirements_chunk_id
    ON regulatory_requirements (chunk_id);
CREATE INDEX IF NOT EXISTS idx_regulatory_requirements_category
    ON regulatory_requirements (category);

-- ============================================================================
-- 3B. ASSESSMENTS (uploaded policies / crawled URLs & summary scores)
-- ============================================================================
CREATE TABLE IF NOT EXISTS assessments (
    id                    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id               BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    user_seq              INTEGER,
    name                  VARCHAR(255) NOT NULL,
    filename              VARCHAR(255),
    file_type             VARCHAR(20),
    source_type           VARCHAR(20) NOT NULL DEFAULT 'upload',
    source_url            TEXT,
    stored_file_path      TEXT,
    report_pdf_path       TEXT,
    pdf_data              BYTEA,
    source_file_data      BYTEA,
    industry              VARCHAR(100),
    frameworks            TEXT[] NOT NULL DEFAULT '{}'::text[],
    page_count            INTEGER NOT NULL DEFAULT 0,
    word_count            INTEGER NOT NULL DEFAULT 0,
    chunk_count           INTEGER NOT NULL DEFAULT 0,
    overall_status        VARCHAR(40) NOT NULL DEFAULT 'Not Identified',
    coverage_percent      INTEGER NOT NULL DEFAULT 0,
    total_checks          INTEGER NOT NULL DEFAULT 0,
    addressed_count       INTEGER NOT NULL DEFAULT 0,
    partial_count         INTEGER NOT NULL DEFAULT 0,
    not_identified_count  INTEGER NOT NULL DEFAULT 0,
    manual_review_count   INTEGER NOT NULL DEFAULT 0,
    open_checks_count     INTEGER NOT NULL DEFAULT 0,
    category_coverage     JSONB NOT NULL DEFAULT '[]'::jsonb,
    authority_notes       JSONB NOT NULL DEFAULT '[]'::jsonb,
    proposed_notes        JSONB NOT NULL DEFAULT '[]'::jsonb,
    email_status          VARCHAR(60) NOT NULL DEFAULT 'not_configured',
    email_sent_at         TIMESTAMPTZ,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_assessments_user_id ON assessments (user_id);

-- ============================================================================
-- 4. COMPLIANCE FINDINGS
-- ============================================================================
-- ERD: USER (1:N) FINDING ("CONTAINS")
-- Note: `match_method` corresponds to the `statmatch_methodus` attribute in the ERD.
CREATE TABLE IF NOT EXISTS findings (
    id                 BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id            BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    assessment_id      BIGINT REFERENCES assessments (id) ON DELETE CASCADE,
    matched_clause_id  BIGINT REFERENCES regulatory_requirements (id) ON DELETE SET NULL,
    framework_id       BIGINT,
    framework_key      VARCHAR(100),
    category           VARCHAR(100),
    title              VARCHAR(255),
    page_no            INTEGER,
    section_no         VARCHAR(100),
    framework_hint     VARCHAR(255),
    status             VARCHAR(40) NOT NULL DEFAULT 'Requires Manual Review'
                       CHECK (status IN (
                           'Addressed',
                           'Partially Addressed',
                           'Not Identified',
                           'Requires Manual Review',
                           'Not Applicable'
                       )),
    match_method       VARCHAR(100),
    embedding          VECTOR(384),
    similarity_score   DOUBLE PRECISION,
    manual_review      BOOLEAN NOT NULL DEFAULT FALSE,
    evidence_text      TEXT,
    explanation        TEXT,
    gap_description    TEXT,
    recommendation     TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_findings_user_id ON findings (user_id);
CREATE INDEX IF NOT EXISTS idx_findings_assessment_id ON findings (assessment_id);
CREATE INDEX IF NOT EXISTS idx_findings_matched_clause_id ON findings (matched_clause_id);
CREATE INDEX IF NOT EXISTS idx_findings_status ON findings (status);

-- ============================================================================
-- 5. FEATURE ASSESSMENTS & AFFECTED REQUIREMENTS (M:N)
-- ============================================================================
-- ERD: USER (1:N) FEATURE ASSESSMENT ("ASKS")
--      FINDING (1:N) FEATURE ASSESSMENT ("PRODUCES" / "CONTEXT FOR")
CREATE TABLE IF NOT EXISTS feature_assessments (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id       BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    findings_id   BIGINT REFERENCES findings (id) ON DELETE SET NULL,
    feature_text  TEXT NOT NULL,
    risk_level    VARCHAR(30)
                  CHECK (risk_level IS NULL OR risk_level IN ('Low', 'Medium', 'High', 'Critical')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_feature_assessments_user_id
    ON feature_assessments (user_id);
CREATE INDEX IF NOT EXISTS idx_feature_assessments_findings_id
    ON feature_assessments (findings_id);

-- ERD: FEATURE ASSESSMENT (M:N) REGULATORY REQUIREMENT ("AFFECTS")
CREATE TABLE IF NOT EXISTS feature_assessment_requirements (
    feature_assessment_id  BIGINT NOT NULL REFERENCES feature_assessments (id) ON DELETE CASCADE,
    requirement_id         BIGINT NOT NULL REFERENCES regulatory_requirements (id) ON DELETE CASCADE,
    PRIMARY KEY (feature_assessment_id, requirement_id)
);

-- ============================================================================
-- 6. PAYMENTS & LEGAL CONSULTATIONS
-- ============================================================================
CREATE TABLE IF NOT EXISTS payments (
    id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id              BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    amount               NUMERIC(10, 2) CHECK (amount IS NULL OR amount >= 0),
    status               VARCHAR(30) NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'paid', 'failed', 'refunded')),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    razorpay_order_id    VARCHAR(100),
    razorpay_payment_id  VARCHAR(100),
    assessment_id        BIGINT REFERENCES assessments (id) ON DELETE SET NULL,
    kind                 VARCHAR(30) NOT NULL DEFAULT 'subscription',  -- 'subscription' | 'consultation'
    plan                 VARCHAR(30),
    payment_method       VARCHAR(50),
    payment_method_info  TEXT,
    receipt_no           VARCHAR(30),
    payer_email          VARCHAR(255),
    payer_phone          VARCHAR(20)
);

CREATE INDEX IF NOT EXISTS idx_payments_user_id ON payments (user_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_razorpay_order_id
    ON payments (razorpay_order_id) WHERE razorpay_order_id IS NOT NULL;

-- Advisor bookable slots. status: available -> held (requested) -> booked
-- (scheduled/confirmed); released back to 'available' on cancel/reschedule.
CREATE TABLE IF NOT EXISTS advisor_slots (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    advisor_id      BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    slot_date       DATE NOT NULL,
    start_time      VARCHAR(5) NOT NULL,
    end_time        VARCHAR(5) NOT NULL,
    status          VARCHAR(20) NOT NULL DEFAULT 'available'
                    CHECK (status IN ('available', 'held', 'booked')),
    consultation_id BIGINT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (advisor_id, slot_date, start_time)
);

CREATE INDEX IF NOT EXISTS idx_advisor_slots_advisor ON advisor_slots (advisor_id, slot_date);
CREATE INDEX IF NOT EXISTS idx_advisor_slots_status ON advisor_slots (status);

-- ERD: USER (1:N) CONSULTATION ("REQUESTS")
--      PAYMENT (1:N) CONSULTATION
-- Added advisor_id so legal advisors can be assigned to consultations.
CREATE TABLE IF NOT EXISTS consultations (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id           BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    advisor_id        BIGINT REFERENCES users (user_id) ON DELETE SET NULL,
    assessment_id     BIGINT REFERENCES assessments (id) ON DELETE SET NULL,
    findings_id       BIGINT REFERENCES findings (id) ON DELETE SET NULL,
    payment_id        BIGINT REFERENCES payments (id) ON DELETE SET NULL,
    query             TEXT,
    scheduled_at      TIMESTAMPTZ,
    timezone          VARCHAR(60) DEFAULT 'Asia/Kolkata',
    time_slot         VARCHAR(50),
    fee_amount        NUMERIC(10, 2) CHECK (fee_amount IS NULL OR fee_amount >= 0),
    paid_amount       NUMERIC(10, 2) CHECK (paid_amount IS NULL OR paid_amount >= 0),
    status            VARCHAR(30) NOT NULL DEFAULT 'requested'
                      CHECK (status IN ('awaiting_payment', 'requested', 'scheduled', 'completed', 'cancelled')),
    advisor_response  TEXT,
    citations         TEXT,
    meeting_link      TEXT,
    cancelled_reason  TEXT,
    slot_id           BIGINT REFERENCES advisor_slots (id) ON DELETE SET NULL,
    reschedule_count  INTEGER NOT NULL DEFAULT 0,
    advisor_reschedule_count INTEGER NOT NULL DEFAULT 0,
    refund_amount     NUMERIC(10, 2),
    pending_slot_id   BIGINT,
    pending_scheduled_at TIMESTAMPTZ,
    pending_time_slot VARCHAR(50),
    pending_timezone  VARCHAR(60),
    reschedule_requested_by VARCHAR(10),
    reschedule_fee_payment_id BIGINT REFERENCES payments (id) ON DELETE SET NULL,
    responded_at      TIMESTAMPTZ,
    completed_at      TIMESTAMPTZ,
    cancelled_at      TIMESTAMPTZ,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_consultations_user_id ON consultations (user_id);
CREATE INDEX IF NOT EXISTS idx_consultations_advisor_id ON consultations (advisor_id);
CREATE INDEX IF NOT EXISTS idx_consultations_status ON consultations (status);

-- Deferred FK (circular reference with consultations.slot_id)
ALTER TABLE advisor_slots
    ADD CONSTRAINT advisor_slots_consultation_id_fkey
    FOREIGN KEY (consultation_id) REFERENCES consultations (id) ON DELETE SET NULL;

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
    expiry_reminder_sent_at   TIMESTAMPTZ,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions (user_id);

-- ============================================================================
-- 7. SUPPORT TICKETS
-- ============================================================================
-- ERD: USER (1:N) SUPPORT TICKET ("RAISES")
CREATE TABLE IF NOT EXISTS support_tickets (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      BIGINT REFERENCES users (user_id) ON DELETE CASCADE,
    name         VARCHAR(150) NOT NULL,
    email        VARCHAR(255),
    organisation VARCHAR(150),
    enquiry_type VARCHAR(50) NOT NULL DEFAULT 'support',
    subject      VARCHAR(255) NOT NULL,
    description  TEXT,
    status       VARCHAR(30) NOT NULL DEFAULT 'open'
                 CHECK (status IN ('open', 'in_progress', 'resolved', 'closed')),
    admin_reply  TEXT,
    replied_at   TIMESTAMPTZ,
    replied_by   BIGINT REFERENCES users (user_id) ON DELETE SET NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_support_tickets_user_id ON support_tickets (user_id);
CREATE INDEX IF NOT EXISTS idx_support_tickets_status ON support_tickets (status);

-- AI assistant chat history (per user, optionally scoped to an assessment)
CREATE TABLE IF NOT EXISTS ai_chat_messages (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id       BIGINT NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    assessment_id BIGINT REFERENCES assessments (id) ON DELETE CASCADE,
    role          VARCHAR(10) NOT NULL CHECK (role IN ('user', 'assistant')),
    content       TEXT NOT NULL,
    meta          JSONB,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_ai_chat_user_assess ON ai_chat_messages (user_id, assessment_id);

-- ============================================================================
-- OPTIONAL: Seed accounts (replace password_hash with real bcrypt hashes!)
-- ============================================================================
-- INSERT INTO users (full_name, email, password_hash, role)
-- VALUES ('Platform Admin', 'admin@drishti.local', '$2b$12$REPLACE_WITH_BCRYPT_HASH', 'admin');
--
-- INSERT INTO users (full_name, email, password_hash, role)
-- VALUES ('Lead Legal Advisor', 'advisor@drishti.local', '$2b$12$REPLACE_WITH_BCRYPT_HASH', 'legal_advisor')
-- RETURNING user_id;
-- INSERT INTO legal_advisor_profiles (user_id, bar_id, specialization, is_verified)
-- VALUES (<returned_user_id>, 'MH/1234/2020', 'Data Privacy & IT Law', TRUE);
