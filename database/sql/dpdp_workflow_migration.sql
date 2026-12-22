
BEGIN;

-- =========================================================
-- 1. EXTEND EXISTING LEGAL DOCUMENT TABLE
-- =========================================================

ALTER TABLE regulation_documents
    ALTER COLUMN status SET DEFAULT 'draft';

ALTER TABLE regulation_documents
    ADD COLUMN IF NOT EXISTS processing_status VARCHAR(30)
        NOT NULL DEFAULT 'uploaded',
    ADD COLUMN IF NOT EXISTS uploaded_at TIMESTAMPTZ
        NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS approved_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN
        NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS deleted_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL;

-- =========================================================
-- 2. EXTEND EXISTING LEGAL TEXT TABLES
-- =========================================================

ALTER TABLE regulation_chunks
    ADD COLUMN IF NOT EXISTS page_start INTEGER,
    ADD COLUMN IF NOT EXISTS page_end INTEGER,
    ADD COLUMN IF NOT EXISTS extraction_status VARCHAR(30)
        NOT NULL DEFAULT 'extracted';

ALTER TABLE regulatory_requirements
    ADD COLUMN IF NOT EXISTS approval_status VARCHAR(20)
        NOT NULL DEFAULT 'pending',
    ADD COLUMN IF NOT EXISTS approved_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS approved_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS is_deleted BOOLEAN
        NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS deleted_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS valid_from DATE,
    ADD COLUMN IF NOT EXISTS valid_to DATE,
    ADD COLUMN IF NOT EXISTS extraction_status VARCHAR(30)
        NOT NULL DEFAULT 'extracted';

-- =========================================================
-- 3. WORKFLOW 2: REGULATORY SOURCE DOCUMENTS
-- Notifications, corrigenda, orders, Board documents, etc.
-- =========================================================

CREATE TABLE IF NOT EXISTS regulatory_source_documents (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    document_name VARCHAR(255) NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    document_type VARCHAR(50) NOT NULL,

    file_path TEXT NOT NULL,
    file_sha256 VARCHAR(64) UNIQUE,

    publication_date DATE,
    effective_date DATE,
    source_url TEXT,

    extracted_text TEXT,

    processing_status VARCHAR(30)
        NOT NULL DEFAULT 'uploaded',

    uploaded_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    approved_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    approved_at TIMESTAMPTZ,

    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_at TIMESTAMPTZ,

    deleted_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =========================================================
-- 4. WORKFLOW 2: REGULATORY EVENTS / TIMELINE
-- =========================================================

CREATE TABLE IF NOT EXISTS regulatory_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    source_document_id BIGINT
        REFERENCES regulatory_source_documents(id)
        ON DELETE RESTRICT,

    related_regulation_document_id BIGINT
        REFERENCES regulation_documents(id)
        ON DELETE RESTRICT,

    event_type VARCHAR(50) NOT NULL,
    title VARCHAR(500) NOT NULL,
    description TEXT,

    notification_number VARCHAR(255),

    publication_date DATE,
    effective_date DATE,

    processing_status VARCHAR(30)
        NOT NULL DEFAULT 'extracted',

    status VARCHAR(30)
        NOT NULL DEFAULT 'draft',

    approved_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    approved_at TIMESTAMPTZ,

    is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
    deleted_at TIMESTAMPTZ,

    deleted_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =========================================================
-- 5. CONNECT EVENTS TO AFFECTED LEGAL PROVISIONS
-- =========================================================

CREATE TABLE IF NOT EXISTS regulatory_event_impacts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    event_id BIGINT NOT NULL
        REFERENCES regulatory_events(id)
        ON DELETE RESTRICT,

    requirement_id BIGINT NOT NULL
        REFERENCES regulatory_requirements(id)
        ON DELETE RESTRICT,

    impact_type VARCHAR(30) NOT NULL,

    replacement_text TEXT,
    impact_notes TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE(event_id, requirement_id, impact_type)
);

-- =========================================================
-- 6. PRESERVE LEGAL REQUIREMENT VERSIONS
-- =========================================================

CREATE TABLE IF NOT EXISTS regulatory_requirement_versions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    requirement_id BIGINT NOT NULL
        REFERENCES regulatory_requirements(id)
        ON DELETE RESTRICT,

    version_number INTEGER NOT NULL,

    clause_text TEXT NOT NULL,
    category VARCHAR(255),

    source_event_id BIGINT
        REFERENCES regulatory_events(id)
        ON DELETE RESTRICT,

    valid_from DATE,
    valid_to DATE,

    approval_status VARCHAR(20)
        NOT NULL DEFAULT 'pending',

    is_current BOOLEAN NOT NULL DEFAULT FALSE,

    created_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    approved_by BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    approved_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE(requirement_id, version_number)
);

-- =========================================================
-- 7. ADMIN AUDIT LOG
-- =========================================================

CREATE TABLE IF NOT EXISTS regulatory_admin_audit_log (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    actor_id BIGINT
        REFERENCES users(user_id) ON DELETE SET NULL,

    action VARCHAR(50) NOT NULL,
    entity_type VARCHAR(50) NOT NULL,
    entity_id BIGINT,

    reason TEXT,
    details JSONB NOT NULL DEFAULT '{}'::JSONB,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- =========================================================
-- 8. INDEXES
-- =========================================================

CREATE INDEX IF NOT EXISTS idx_reg_documents_active
    ON regulation_documents(status, is_deleted);

CREATE INDEX IF NOT EXISTS idx_reg_requirements_document
    ON regulatory_requirements(reg_id);

CREATE INDEX IF NOT EXISTS idx_reg_requirements_approval
    ON regulatory_requirements(approval_status, is_deleted);

CREATE INDEX IF NOT EXISTS idx_reg_source_type
    ON regulatory_source_documents(document_type);

CREATE INDEX IF NOT EXISTS idx_reg_source_processing
    ON regulatory_source_documents(processing_status);

CREATE INDEX IF NOT EXISTS idx_reg_events_effective_date
    ON regulatory_events(effective_date);

CREATE INDEX IF NOT EXISTS idx_reg_events_status
    ON regulatory_events(status, is_deleted);

CREATE INDEX IF NOT EXISTS idx_reg_impacts_requirement
    ON regulatory_event_impacts(requirement_id);

CREATE INDEX IF NOT EXISTS idx_reg_versions_requirement
    ON regulatory_requirement_versions(requirement_id);

CREATE INDEX IF NOT EXISTS idx_reg_versions_validity
    ON regulatory_requirement_versions(valid_from, valid_to);

CREATE INDEX IF NOT EXISTS idx_reg_audit_entity
    ON regulatory_admin_audit_log(entity_type, entity_id);

CREATE INDEX IF NOT EXISTS idx_reg_audit_actor
    ON regulatory_admin_audit_log(actor_id);

COMMIT;
