<p align="center">
  <img src="frontend/assets/drishti_logo.png" alt="DRISHTI Logo" width="180" />
</p>

# DRISHTI — Regulatory Compliance & Assessment Platform

**IMCC MCA Semester 1 Project (2026–2027)**

DRISHTI is a full-stack regulatory compliance assessment and management platform designed to help organizations evaluate their policies, documents, and web properties against Indian regulatory frameworks (such as the DPDP Act 2023, DPDP Rules 2025, Information Technology Act 2000, IT Rules, and CERT-In Directions).

---

## Key Features

- **Compliance Assessments**: Upload policy PDFs or submit URLs for automated extraction (`pymupdf`, `beautifulsoup4`, `selenium`) and rule-based compliance evaluation.
- **AI Compliance Assistant**: Local LLM-powered suggestions and guidance via Ollama (`OLLAMA_MODEL`, default `llama3.2`).
- **Role-Based Portals**:
  - **User Dashboard**: Run new assessments, view assessment history, download PDF reports, and access AI suggestions.
  - **Legal Consultation & Dashboard**: Legal experts review assessments, manage consultations, and generate legal reports.
  - **Admin Dashboard**: Manage regulatory frameworks, rules, users, and system settings.
- **Payments & Subscriptions**: Credit and subscription management integrated with Razorpay.
- **Email Notifications**: Automated SMTP email notifications for assessments, reports, and account workflows.

---

## Tech Stack

- **Backend**: Python, FastAPI, Uvicorn, Pydantic
- **Database**: PostgreSQL / Neon (`psycopg[binary]`)
- **Authentication**: JWT (`python-jose[cryptography]`), `bcrypt`
- **Document & Web Extraction**: PyMuPDF (`pymupdf`), `requests`, `beautifulsoup4`, `selenium`
- **AI Integration**: Ollama (`llama3.2`)
- **Payments**: Razorpay
- **Frontend**: HTML5, CSS3, Vanilla JavaScript

---

## Project Structure

```text
drishti_imcc/
├── backend/
│   ├── app/
│   │   ├── ai_assistant.py       # Ollama AI integration for compliance suggestions
│   │   ├── auth.py               # JWT authentication & password hashing
│   │   ├── compliance_engine.py  # Core regulatory compliance evaluation logic
│   │   ├── database.py           # PostgreSQL connection & pool management
│   │   ├── email_service.py      # SMTP email notifications
│   │   ├── main.py               # FastAPI application & API routes
│   │   ├── payments.py           # Razorpay orders, subscriptions & webhooks
│   │   ├── pdf_extractor.py      # PDF parsing & text extraction
│   │   ├── report_pdf.py         # Assessment PDF report generation
│   │   ├── schemas.py            # Pydantic request/response models
│   │   └── url_extractor.py      # Web scraping & JS-rendered URL extraction
│   ├── sql/
│   │   └── schema.sql            # Core PostgreSQL database schema
│   ├── .env.example              # Environment variable template
│   └── requirements.txt          # Python dependencies
├── database/
│   ├── metadata/
│   │   └── frameworks.json       # Regulatory framework metadata
│   ├── scripts/
│   │   └── ingest_regulatory_documents.py  # Regulatory PDF ingestion script
│   ├── source_pdfs/              # Reference regulatory acts, rules & directions
│   └── sql/                      # Incremental SQL migration scripts
├── frontend/
│   ├── assets/                   # Images and branding assets
│   ├── css/                      # Page and component stylesheets
│   ├── js/                       # Frontend API & UI logic
│   └── *.html                    # User, Legal, and Admin portal pages
├── .gitignore
└── README.md
```

---

## Getting Started

### 1. Clone the Repository

```bash
git clone https://github.com/BhavyaBhat2005/DRISHTI---IMCC-MCA-Sem-1-Project-26-27.git
cd DRISHTI---IMCC-MCA-Sem-1-Project-26-27
```

### 2. Set Up Python Virtual Environment

```bash
cd backend
python -m venv venv
```

Activate the virtual environment:

- **Windows (PowerShell)**:
  ```powershell
  .\venv\Scripts\Activate.ps1
  ```
- **macOS / Linux**:
  ```bash
  source venv/bin/activate
  ```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Copy `backend/.env.example` to `backend/.env` and fill in your database, JWT, email, Razorpay, and Ollama credentials:

```bash
cp .env.example .env
```

### 5. Initialize the Database

Run `backend/sql/schema.sql` against your PostgreSQL (or Neon) database, followed by any required migration scripts in `database/sql/`.

### 6. Run the Backend Server

From the `backend/` directory:

```bash
uvicorn app.main:app --reload
```

The API will be available at `http://127.0.0.1:8000` (interactive docs at `http://127.0.0.1:8000/docs`).

### 7. Open the Frontend

Serve the `frontend/` directory using a static file server (e.g., VS Code Live Server or `python -m http.server 5500` inside `frontend/`) and open `index.html` in your browser.
