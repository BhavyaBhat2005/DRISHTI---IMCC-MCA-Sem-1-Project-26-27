-- Store assessment files (generated PDF reports + uploaded source policies)
-- directly in Neon instead of the filesystem, so they survive redeploys.

ALTER TABLE assessments
    ADD COLUMN IF NOT EXISTS pdf_data bytea,
    ADD COLUMN IF NOT EXISTS source_file_data bytea;
