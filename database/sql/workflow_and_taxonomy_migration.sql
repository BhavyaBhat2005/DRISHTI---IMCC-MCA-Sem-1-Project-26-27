-- ============================================================================
-- DRISHTI - Additive Migration: 3-Group Taxonomy, Multi-Framework Assessments,
-- Policy Chunks, Stored File Paths & Email Delivery Tracking
-- Safe & idempotent: preserves all existing tables and records.
-- ============================================================================

BEGIN;

-- ============================================================================
-- 1. 3-GROUP REGULATORY TAXONOMY ON regulatory_frameworks
--    - regulatory_framework  : DPDP, IT_RULES, CERT_IN (enforceable scoring)
--    - regulatory_authority  : MEITY (guidance / institutional authority)
--    - proposed_legislation  : DIGITAL_INDIA (upcoming / reference watch-list)
-- ============================================================================

ALTER TABLE regulatory_frameworks
    ADD COLUMN IF NOT EXISTS category_type VARCHAR(40)
        NOT NULL DEFAULT 'regulatory_framework',
    ADD COLUMN IF NOT EXISTS display_order INTEGER
        NOT NULL DEFAULT 100;

UPDATE regulatory_frameworks
SET category_type = 'regulatory_framework',
    display_order = 1,
    framework_name = 'DPDP Act & Rules',
    description = 'Digital Personal Data Protection Act, 2023, Rules 2025, and supporting notifications/orders.'
WHERE framework_key = 'DPDP';

UPDATE regulatory_frameworks
SET category_type = 'regulatory_framework',
    display_order = 2,
    framework_name = 'IT Act & IT Rules',
    description = 'Information Technology Act, 2000, Intermediary Guidelines & Digital Media Ethics Code Rules, amendments and corrigenda.'
WHERE framework_key = 'IT_RULES';

UPDATE regulatory_frameworks
SET category_type = 'regulatory_framework',
    display_order = 3,
    framework_name = 'CERT-In Directions',
    description = 'CERT-In cyber security directions under Section 70B(6), extensions and FAQs.'
WHERE framework_key = 'CERT_IN';

UPDATE regulatory_frameworks
SET category_type = 'regulatory_authority',
    display_order = 4,
    framework_name = 'MeitY',
    description = 'Ministry of Electronics and Information Technology — institutional policies, guidelines and authority references.'
WHERE framework_key = 'MEITY';

UPDATE regulatory_frameworks
SET category_type = 'proposed_legislation',
    display_order = 5,
    framework_name = 'Digital India',
    description = 'Proposed legislation and Digital India programme references (informational, not scored as enforceable mandate).'
WHERE framework_key = 'DIGITAL_INDIA';

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'regulatory_frameworks_category_type_check'
    ) THEN
        ALTER TABLE regulatory_frameworks
        ADD CONSTRAINT regulatory_frameworks_category_type_check
        CHECK (category_type IN (
            'regulatory_framework',
            'regulatory_authority',
            'proposed_legislation'
        ));
    END IF;
END $$;

-- ============================================================================
-- 2. EXTEND assessments FOR SOURCE FILES, URLS, EMAIL STATUS & CONTEXT NOTES
-- ============================================================================

ALTER TABLE assessments
    ADD COLUMN IF NOT EXISTS source_type VARCHAR(20) NOT NULL DEFAULT 'upload',
    ADD COLUMN IF NOT EXISTS source_url TEXT,
    ADD COLUMN IF NOT EXISTS stored_file_path TEXT,
    ADD COLUMN IF NOT EXISTS report_pdf_path TEXT,
    ADD COLUMN IF NOT EXISTS email_status VARCHAR(60) NOT NULL DEFAULT 'not_configured',
    ADD COLUMN IF NOT EXISTS email_sent_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS authority_notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS proposed_notes JSONB NOT NULL DEFAULT '[]'::jsonb;

-- ============================================================================
-- 3. PER-FRAMEWORK ASSESSMENT RESULTS (overall + separate breakdown)
-- ============================================================================

CREATE TABLE IF NOT EXISTS assessment_frameworks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assessment_id BIGINT NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    framework_id BIGINT REFERENCES regulatory_frameworks(id) ON DELETE SET NULL,
    framework_key VARCHAR(100) NOT NULL,
    framework_name VARCHAR(255) NOT NULL,
    category_type VARCHAR(40) NOT NULL DEFAULT 'regulatory_framework',
    overall_status VARCHAR(40) NOT NULL,
    coverage_percent INTEGER NOT NULL DEFAULT 0,
    total_checks INTEGER NOT NULL DEFAULT 0,
    addressed_count INTEGER NOT NULL DEFAULT 0,
    partial_count INTEGER NOT NULL DEFAULT 0,
    not_identified_count INTEGER NOT NULL DEFAULT 0,
    manual_review_count INTEGER NOT NULL DEFAULT 0,
    summary_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (assessment_id, framework_key)
);

CREATE INDEX IF NOT EXISTS idx_assessment_frameworks_assessment
    ON assessment_frameworks(assessment_id);
CREATE INDEX IF NOT EXISTS idx_assessment_frameworks_key
    ON assessment_frameworks(framework_key);

-- ============================================================================
-- 4. PERSISTED UPLOADED POLICY / URL CHUNKS
-- ============================================================================

CREATE TABLE IF NOT EXISTS assessment_chunks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assessment_id BIGINT NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    page_no INTEGER,
    section_no VARCHAR(100),
    primary_category VARCHAR(100),
    categories TEXT[] NOT NULL DEFAULT '{}'::text[],
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_assessment_chunks_assessment
    ON assessment_chunks(assessment_id);

-- ============================================================================
-- 5. LINK findings TO regulatory_frameworks (preserving existing columns)
-- ============================================================================

ALTER TABLE findings
    ADD COLUMN IF NOT EXISTS framework_id BIGINT
        REFERENCES regulatory_frameworks(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS framework_key VARCHAR(100);

CREATE INDEX IF NOT EXISTS idx_findings_assessment_framework
    ON findings(assessment_id, framework_key);

COMMIT;
