
BEGIN;

CREATE TABLE IF NOT EXISTS regulatory_frameworks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    framework_key VARCHAR(100) NOT NULL UNIQUE,
    framework_name VARCHAR(255) NOT NULL,
    description TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO regulatory_frameworks
    (framework_key, framework_name, description)
VALUES
    ('DPDP', 'Digital Personal Data Protection',
     'Digital personal data protection legislation and associated instruments.'),
    ('IT_RULES', 'Information Technology Rules',
     'Applicable Information Technology Rules and amendments.'),
    ('CERT_IN', 'CERT-In Directions',
     'Applicable CERT-In cybersecurity directions and requirements.'),
    ('MEITY', 'MeitY Requirements',
     'Applicable MeitY notifications, guidelines and regulatory requirements.'),
    ('DIGITAL_INDIA', 'Digital India Requirements',
     'Applicable Digital India policies, guidelines and requirements.')
ON CONFLICT (framework_key) DO NOTHING;

ALTER TABLE regulation_documents
    ADD COLUMN IF NOT EXISTS framework_id BIGINT;

ALTER TABLE regulatory_source_documents
    ADD COLUMN IF NOT EXISTS framework_id BIGINT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_regulation_documents_framework'
    ) THEN
        ALTER TABLE regulation_documents
        ADD CONSTRAINT fk_regulation_documents_framework
        FOREIGN KEY (framework_id)
        REFERENCES regulatory_frameworks(id);
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'fk_regulatory_source_documents_framework'
    ) THEN
        ALTER TABLE regulatory_source_documents
        ADD CONSTRAINT fk_regulatory_source_documents_framework
        FOREIGN KEY (framework_id)
        REFERENCES regulatory_frameworks(id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_regulation_documents_framework
    ON regulation_documents(framework_id);

CREATE INDEX IF NOT EXISTS idx_regulatory_source_documents_framework
    ON regulatory_source_documents(framework_id);

COMMIT;
