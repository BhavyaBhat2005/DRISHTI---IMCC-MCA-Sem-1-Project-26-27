# DRISHTI — Technical Documentation

This document provides technical details on the architecture, database schema, API structure, and role-based workflows of **DRISHTI**.

---

## 1. Architecture Overview

DRISHTI follows a three-tier architecture:

1. **Frontend (`frontend/`)**: Static HTML/CSS/JS pages communicating with the FastAPI backend via `frontend/js/api.js` using JWT bearer authentication.
2. **Backend (`backend/app/`)**: FastAPI application serving REST endpoints for authentication, compliance assessments, PDF/URL extraction, AI suggestions, legal consultations, admin management, and Razorpay payments.
3. **Database (`backend/sql/` & `database/`)**: PostgreSQL (Neon) storing user accounts, organizations, regulatory frameworks, assessment results, uploaded policy/report binaries, support tickets, and payment records.

---

## 2. Backend Modules (`backend/app/`)

| Module | Responsibility |
| :--- | :--- |
| `main.py` | FastAPI app initialization, CORS, startup admin bootstrap, and all API route handlers |
| `auth.py` | JWT token creation/verification (`python-jose`) and password hashing (`bcrypt`) |
| `database.py` | PostgreSQL connection management (`DATABASE_URL` or `DB_*` env vars) |
| `schemas.py` | Pydantic models for request validation and response serialization |
| `compliance_engine.py` | Evaluates extracted policy text against regulatory framework rules |
| `pdf_extractor.py` | Extracts text and metadata from uploaded PDF documents (`pymupdf`) |
| `url_extractor.py` | Scrapes policy pages (`requests`, `beautifulsoup4`, `selenium` fallback) |
| `ai_assistant.py` | Connects to local Ollama instance (`OLLAMA_URL`, `OLLAMA_MODEL`) for AI suggestions |
| `report_pdf.py` | Generates downloadable PDF compliance assessment reports |
| `payments.py` | Razorpay order creation, signature verification, subscriptions, and webhooks |
| `email_service.py` | SMTP email delivery for notifications, OTPs, and reports |

---

## 3. Database & Migrations

- **Core Schema**: `backend/sql/schema.sql`
- **Incremental Migrations**: `database/sql/`
  - `assessment_seq_migration.sql`
  - `credits_subscriptions_migration.sql`
  - `dpdp_workflow_migration.sql`
  - `file_storage_migration.sql`
  - `framework_registry_migration.sql`
  - `payment_method_migration.sql`
  - `payment_receipt_migration.sql`
  - `payments_razorpay_migration.sql`
  - `support_tickets_migration.sql`
  - `workflow_and_taxonomy_migration.sql`
  - `workflow_fixes_migration.sql`
- **Regulatory Ingestion**: `database/scripts/ingest_regulatory_documents.py` ingests source PDFs from `database/source_pdfs/` using metadata in `database/metadata/frameworks.json`.

---

## 4. Role-Based Portals (`frontend/`)

- **User Portal**: `index.html`, `home.html`, `dashboard.html`, `new-assessment.html`, `assessment-history.html`, `assessment-report.html`, `ai-suggestions.html`, `profile-settings.html`
- **Legal Portal**: `legal-login.html`, `legal-dashboard.html`, `legal-consultation.html`, `legal-report.html`
- **Admin Portal**: `admin-login.html`, `admin-dashboard.html`

---

## 5. Testing Assets

- Sample test regulation PDF: `test/test_regulation_2027.pdf`
- Test environment configuration: `backend/.env.test` (ignored by git)
