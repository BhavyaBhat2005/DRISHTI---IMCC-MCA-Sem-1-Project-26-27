from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
from typing import List, Optional
import uuid

import bcrypt
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.ai_assistant import build_restricted_answer, rank_relevant_items
from app.auth import create_access_token, decode_access_token, get_current_payload, require_role
from app.compliance_engine import (
    fetch_framework_catalog,
    normalize_framework_keys,
    run_db_compliance_audit,
)
from app.database import get_connection
from app.email_service import send_otp_email, send_profile_update_email, send_report_email, send_welcome_email
from app.pdf_extractor import (
    DocumentExtractionError,
    MAX_FILE_SIZE_BYTES,
    chunk_pages,
    extract_pages_from_pdf,
    extract_pages_from_txt,
    validate_file,
)
from app.payments import (
    ensure_credit_available,
    grant_signup_credits,
    router as payments_router,
    spend_credit,
    start_expiry_reminder_loop,
)
from app.report_pdf import generate_assessment_pdf_bytes
from app.schemas import (
    AIQuestionRequest,
    AdminClauseCreate,
    AdminClauseUpdate,
    AdminLoginRequest,
    AdminRegDocUpdate,
    AdminUserStatusUpdate,
    ConsultationCreateRequest,
    ConsultationResponseUpdate,
    FindingReviewUpdate,
    ForgotPasswordRequest,
    LegalAdvisorProfileUpdate,
    LegalLoginRequest,
    LoginRequest,
    ProfileUpdateRequest,
    ResetPasswordRequest,
    SignupRequest,
    SupportTicketRequest,
    SupportTicketStatusUpdate,
    UrlAssessmentRequest,
    UserLoginRequest,
    VerifyOTPRequest,
)
from app.url_extractor import extract_policy_from_url

PROJECT_ROOT = Path(__file__).resolve().parents[2]
USER_UPLOADS_DIR = PROJECT_ROOT / "uploads" / "user_policies"
REPORTS_DIR = PROJECT_ROOT / "uploads" / "reports"
REGULATORY_PDF_DIR = PROJECT_ROOT / "database" / "source_pdfs"

for _d in (USER_UPLOADS_DIR, REPORTS_DIR, REGULATORY_PDF_DIR):
    _d.mkdir(parents=True, exist_ok=True)

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


app = FastAPI()
app.include_router(payments_router)

logger = logging.getLogger(__name__)


def _ensure_admin_account() -> None:
    """Seed/refresh the admin account from ADMIN_EMAIL + ADMIN_PASSWORD in .env.
    Runs at startup so the admin panel always has a working login."""
    admin_email = (os.getenv("ADMIN_EMAIL") or "").strip()
    admin_password = os.getenv("ADMIN_PASSWORD") or ""
    if not admin_email or not admin_password:
        return
    try:
        hashed = bcrypt.hashpw(admin_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        with get_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO users (full_name, email, password_hash, role, is_active)
                    VALUES (%s, %s, %s, 'admin', TRUE)
                    ON CONFLICT (email) DO UPDATE
                        SET role = 'admin',
                            password_hash = EXCLUDED.password_hash,
                            is_active = TRUE,
                            updated_at = NOW()
                    RETURNING user_id
                    """,
                    ("DRISHTI Admin", admin_email, hashed),
                )
                logger.info("Admin account ensured for %s (user_id=%s)", admin_email, cursor.fetchone()[0])
    except Exception as exc:
        logger.warning("Could not ensure admin account: %s", exc)


@app.on_event("startup")
def _startup_seed_admin() -> None:
    _ensure_admin_account()
    start_expiry_reminder_loop()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:5501",
        "http://localhost:5501",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# Home API
@app.get("/")
def home():
    return {
        "message": "DRISHTI API is running"
    }


# Signup API (always creates a standard 'user' account)
@app.post("/auth/signup")
def signup(data: SignupRequest):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            # Check if email already exists
            cursor.execute(
                "SELECT user_id FROM users WHERE email = %s",
                (data.email,),
            )
            existing_user = cursor.fetchone()

            if existing_user:
                raise HTTPException(
                    status_code=400,
                    detail="Email already registered",
                )

            # Hash the password
            hashed_password = bcrypt.hashpw(
                data.password.encode("utf-8"),
                bcrypt.gensalt(),
            )

            # Insert user into database with role forced to 'user'
            query = """
                INSERT INTO users
                    (full_name, organisation, industry, email, password_hash, role)
                VALUES (%s, %s, %s, %s, %s, 'user')
                RETURNING user_id
            """
            values = (
                data.full_name,
                data.organisation,
                data.industry,
                data.email,
                hashed_password.decode("utf-8"),
            )
            cursor.execute(query, values)
            new_user = cursor.fetchone()

            # Every new user starts with free credits (reports + AI usage)
            grant_signup_credits(cursor, int(new_user["user_id"]))

    # Welcome email is best-effort and non-blocking: never fail or slow down signup
    import threading
    threading.Thread(
        target=send_welcome_email,
        args=(data.full_name, data.email),
        daemon=True,
    ).start()

    return {
        "message": "Account created successfully",
        "user_id": new_user["user_id"],
    }


# User Login API
@app.post("/auth/login")
def login(data: UserLoginRequest):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT user_id, full_name, email, phone, organisation, industry, password_hash, role, is_active
                FROM users
                WHERE email = %s AND role = %s
                """,
                (data.email, "user"),
            )
            user = cursor.fetchone()

    if not user or not user["is_active"]:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    password_check = bcrypt.checkpw(
        data.password.encode("utf-8"),
        user["password_hash"].encode("utf-8"),
    )

    if not password_check:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    access_token = create_access_token({
        "sub": str(user["user_id"]),
        "role": user["role"],
    })

    return {
        "message": "Login successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": user["user_id"],
        "full_name": user["full_name"],
        "email": user["email"],
        "phone": user.get("phone") or "",
        "organisation": user.get("organisation") or "",
        "industry": user.get("industry") or "",
        "role": user["role"],
    }


# Admin Login API
@app.post("/auth/admin/login")
def admin_login(data: AdminLoginRequest):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT user_id, full_name, email, password_hash, role, is_active
                FROM users
                WHERE email = %s AND role = %s
                """,
                (data.email, "admin"),
            )
            admin = cursor.fetchone()

    if not admin or not admin["is_active"]:
        raise HTTPException(
            status_code=401,
            detail="Invalid admin credentials",
        )

    password_check = bcrypt.checkpw(
        data.password.encode("utf-8"),
        admin["password_hash"].encode("utf-8"),
    )

    if not password_check:
        raise HTTPException(
            status_code=401,
            detail="Invalid admin credentials",
        )

    access_token = create_access_token({
        "sub": str(admin["user_id"]),
        "role": admin["role"],
    })

    return {
        "message": "Admin login successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": admin["user_id"],
        "full_name": admin["full_name"],
        "email": admin["email"],
        "role": admin["role"],
    }


# Legal Advisor Login API
@app.post("/auth/legal/login")
def legal_login(data: LegalLoginRequest):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT
                    u.user_id,
                    u.full_name,
                    u.email,
                    u.password_hash,
                    u.role,
                    u.is_active,
                    p.bar_id
                FROM users u
                LEFT JOIN legal_advisor_profiles p
                    ON p.user_id = u.user_id
                WHERE u.email = %s AND u.role = %s
                """,
                (data.email, "legal_advisor"),
            )
            advisor = cursor.fetchone()

    if not advisor or not advisor["is_active"]:
        raise HTTPException(
            status_code=401,
            detail="Invalid legal advisor credentials",
        )

    password_check = bcrypt.checkpw(
        data.password.encode("utf-8"),
        advisor["password_hash"].encode("utf-8"),
    )

    if not password_check:
        raise HTTPException(
            status_code=401,
            detail="Invalid legal advisor credentials",
        )

    if data.bar_id:
        stored_bar_id = (advisor["bar_id"] or "").strip().lower()
        if not stored_bar_id or data.bar_id.strip().lower() != stored_bar_id:
            raise HTTPException(
                status_code=401,
                detail="Invalid bar registration ID",
            )

    access_token = create_access_token({
        "sub": str(advisor["user_id"]),
        "role": advisor["role"],
    })

    return {
        "message": "Legal advisor login successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": advisor["user_id"],
        "full_name": advisor["full_name"],
        "email": advisor["email"],
        "role": advisor["role"],
    }


# Protected API
@app.get("/auth/profile")
def get_profile(payload: dict = Depends(get_current_payload)):
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT user_id, full_name, email, phone, role, organisation, industry, notification_prefs, created_at
                FROM users
                WHERE user_id = %s
                """,
                (user_id,),
            )
            user = cursor.fetchone()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "message": "Access granted",
        "user_id": str(user["user_id"]),
        "full_name": user["full_name"],
        "email": user["email"],
        "phone": user.get("phone") or "",
        "organisation": user.get("organisation") or "",
        "industry": user.get("industry") or "",
        "notification_prefs": user.get("notification_prefs") or {},
        "role": user["role"],
        "created_at": user["created_at"].isoformat() if user.get("created_at") else None,
    }


@app.put("/profile")
def update_profile(
    data: ProfileUpdateRequest,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    new_values = {
        "full_name": data.full_name.strip(),
        "organisation": (data.organisation or "").strip(),
        "industry": (data.industry or "").strip(),
        "phone": (data.phone or "").strip() or None,
    }
    labels = {
        "full_name": "Full name",
        "organisation": "Organisation",
        "industry": "Industry",
        "phone": "Phone number",
    }
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT full_name, email, organisation, industry, phone, notification_prefs
                FROM users
                WHERE user_id = %s
                """,
                (user_id,),
            )
            before = cursor.fetchone()
            prefs = (
                data.notification_prefs
                if data.notification_prefs is not None
                else (before.get("notification_prefs") if before else {}) or {}
            )
            cursor.execute(
                """
                UPDATE users
                SET full_name = %s,
                    organisation = %s,
                    industry = %s,
                    phone = %s,
                    notification_prefs = %s,
                    updated_at = NOW()
                WHERE user_id = %s
                RETURNING user_id, full_name, email, phone, organisation, industry, role, notification_prefs
                """,
                (
                    new_values["full_name"],
                    new_values["organisation"],
                    new_values["industry"],
                    new_values["phone"],
                    Jsonb(prefs),
                    user_id,
                ),
            )
            updated = cursor.fetchone()
    if not updated:
        raise HTTPException(status_code=404, detail="User not found")

    # Email the user a summary of what changed (never breaks the request)
    if before:
        changes = {}
        for field, label in labels.items():
            old_v = before.get(field) or ""
            new_v = new_values[field] or ""
            if str(old_v).strip() != str(new_v).strip():
                changes[label] = (old_v, new_v)
        old_prefs = before.get("notification_prefs") or {}
        pref_labels = {
            "notify_assessment_completed": "Assessment completed emails",
            "notify_manual_review": "Manual review reminders",
            "notify_consultations": "Consultation updates",
            "notify_announcements": "Product announcements",
        }
        for pref_key, pref_label in pref_labels.items():
            old_on = bool(old_prefs.get(pref_key))
            new_on = bool(prefs.get(pref_key))
            if old_on != new_on:
                changes[pref_label] = ("On" if old_on else "Off", "On" if new_on else "Off")
        if changes:
            send_profile_update_email(
                updated.get("email") or "",
                updated.get("full_name") or "",
                changes,
            )

    return {"message": "Profile updated successfully", "user": updated, "changes": list(changes.keys()) if before else []}


@app.get("/frameworks")
def list_frameworks():
    """Return the 3-group DRISHTI regulatory catalog live from Neon PostgreSQL."""
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return fetch_framework_catalog(cursor)


@app.post("/auth/forgot-password")
def forgot_password(data: ForgotPasswordRequest):
    otp_to_send = None

    with get_connection() as connection:
        with connection.cursor() as cursor:
            # Check whether the email exists
            cursor.execute(
                "SELECT user_id, full_name FROM users WHERE email = %s",
                (data.email,),
            )
            user = cursor.fetchone()

            if user:
                # Generate a random six-digit OTP
                otp_to_send = str(secrets.randbelow(900000) + 100000)

                # Hash the OTP before storing it
                otp_hash = hashlib.sha256(otp_to_send.encode()).hexdigest()

                # Set OTP expiry to 5 minutes (UTC)
                expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)

                # Store OTP details using PostgreSQL upsert
                cursor.execute(
                    """
                    INSERT INTO password_reset
                        (email, otp_hash, expires_at, attempts, is_verified)
                    VALUES (%s, %s, %s, 0, FALSE)
                    ON CONFLICT (email) DO UPDATE SET
                        otp_hash = EXCLUDED.otp_hash,
                        expires_at = EXCLUDED.expires_at,
                        attempts = 0,
                        is_verified = FALSE
                    """,
                    (data.email, otp_hash, expires_at),
                )

    if otp_to_send:
        try:
            send_otp_email(data.email, otp_to_send, user_name=user[1] if user else "")
        except Exception:
            # Remove the unusable OTP if email sending fails
            with get_connection() as connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM password_reset WHERE email = %s",
                        (data.email,),
                    )

            raise HTTPException(
                status_code=500,
                detail="Unable to send OTP. Please try again later.",
            )

    return {
        "message": "If an account exists with this email, an OTP has been sent."
    }


@app.post("/auth/verify-otp")
def verify_otp(data: VerifyOTPRequest):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT otp_hash, expires_at, attempts, is_verified
                FROM password_reset
                WHERE email = %s
                """,
                (data.email,),
            )
            record = cursor.fetchone()

            if record is None:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid or expired OTP",
                )

            stored_hash, expires_at, attempts, is_verified = record

            if is_verified:
                raise HTTPException(
                    status_code=400,
                    detail="OTP has already been verified",
                )

            if attempts >= 5:
                raise HTTPException(
                    status_code=400,
                    detail="Maximum attempts reached. Request a new OTP.",
                )

            if datetime.now(timezone.utc) > _as_utc(expires_at):
                raise HTTPException(
                    status_code=400,
                    detail="OTP has expired. Request a new OTP.",
                )

            entered_hash = hashlib.sha256(data.otp.encode()).hexdigest()

            if entered_hash != stored_hash:
                cursor.execute(
                    """
                    UPDATE password_reset
                    SET attempts = attempts + 1
                    WHERE email = %s
                    """,
                    (data.email,),
                )
                connection.commit()

                raise HTTPException(
                    status_code=400,
                    detail="Incorrect OTP",
                )

            cursor.execute(
                """
                UPDATE password_reset
                SET is_verified = TRUE
                WHERE email = %s
                """,
                (data.email,),
            )

    return {
        "message": "OTP verified successfully"
    }


@app.post("/auth/reset-password")
def reset_password(data: ResetPasswordRequest):
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT expires_at, is_verified
                FROM password_reset
                WHERE email = %s
                """,
                (data.email,),
            )
            record = cursor.fetchone()

            if record is None:
                raise HTTPException(
                    status_code=400,
                    detail="Please verify your OTP first",
                )

            expires_at, is_verified = record

            if not is_verified:
                raise HTTPException(
                    status_code=400,
                    detail="Please verify your OTP first",
                )

            if datetime.now(timezone.utc) > _as_utc(expires_at):
                raise HTTPException(
                    status_code=400,
                    detail="OTP has expired. Request a new OTP.",
                )

            hashed_password = bcrypt.hashpw(
                data.new_password.encode("utf-8"),
                bcrypt.gensalt(),
            ).decode("utf-8")

            cursor.execute(
                """
                UPDATE users
                SET password_hash = %s,
                    updated_at = NOW()
                WHERE email = %s
                """,
                (hashed_password, data.email),
            )

            if cursor.rowcount == 0:
                raise HTTPException(
                    status_code=404,
                    detail="User not found",
                )

            cursor.execute(
                "DELETE FROM password_reset WHERE email = %s",
                (data.email,),
            )

    return {
        "message": "Password reset successfully"
    }


def _safe_filename(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(name or "document").name).strip("_") or "document"


def _format_assessment_row(row):
    created_at = row.get("created_at")
    return {
        "id": row["id"],
        "assessment_no": row.get("user_seq"),
        "name": row["name"],
        "filename": row["filename"],
        "file_type": row["file_type"],
        "source_type": row.get("source_type") or "upload",
        "source_url": row.get("source_url") or "",
        "industry": row.get("industry") or "",
        "frameworks": row.get("frameworks") or [],
        "overall_status": row["overall_status"],
        "coverage_percent": row["coverage_percent"],
        "open_checks_count": row.get("open_checks_count", 0),
        "manual_review_count": row.get("manual_review_count", 0),
        "addressed_count": row.get("addressed_count", 0),
        "partial_count": row.get("partial_count", 0),
        "not_identified_count": row.get("not_identified_count", 0),
        "total_checks": row.get("total_checks", 0),
        "email_status": row.get("email_status") or "not_configured",
        "email_sent_at": row["email_sent_at"].isoformat() if row.get("email_sent_at") else None,
        "has_source_file": bool(row.get("stored_file_path")),
        "has_pdf_report": bool(row.get("report_pdf_path")),
        "display_date": created_at.strftime("%d %b %Y") if created_at else "",
        "created_at": created_at.isoformat() if created_at else None,
    }


def _persist_and_finalize_assessment(
    user_id: int,
    assessment_name: str,
    industry: str,
    selected_frameworks: list[str],
    doc_info: dict,
    chunks: list[dict],
    source_type: str = "upload",
    source_url: Optional[str] = None,
    stored_file_path: Optional[str] = None,
    source_file_bytes: Optional[bytes] = None,
):
    # Postgres text columns reject NUL bytes — strip them from user-facing strings
    assessment_name = (assessment_name or "").replace("\x00", "")
    source_url = (source_url or "").replace("\x00", "") or None
    if doc_info and doc_info.get("filename"):
        doc_info["filename"] = doc_info["filename"].replace("\x00", "")

    with get_connection() as connection:
        audit = run_db_compliance_audit(
            connection,
            chunks=chunks,
            page_count=doc_info["page_count"],
            selected_frameworks=selected_frameworks,
        )
        summary = audit["dashboard_summary"]
        evaluated_keys = audit["evaluated_frameworks"]
        stored_fw_labels = normalize_framework_keys(selected_frameworks) or evaluated_keys

        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id FROM assessments
                WHERE user_id = %s AND lower(name) = lower(%s)
                LIMIT 1
                """,
                (user_id, assessment_name),
            )
            if cursor.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail=f"An assessment named '{assessment_name}' already exists. Please choose a different name.",
                )

            cursor.execute(
                "SELECT full_name, email, organisation, industry FROM users WHERE user_id = %s",
                (user_id,),
            )
            user_info = cursor.fetchone() or {
                "full_name": "",
                "email": "",
                "organisation": "",
                "industry": "",
            }
            # Industry is managed on the profile — fall back to it when the
            # assessment form doesn't carry one (field is locked in the UI).
            industry = (industry or "").strip() or (user_info.get("industry") or "")

            cursor.execute(
                """
                INSERT INTO assessments (
                    user_id, name, filename, file_type, source_type, source_url,
                    stored_file_path, industry, frameworks, page_count, word_count,
                    chunk_count, overall_status, coverage_percent, total_checks,
                    addressed_count, partial_count, not_identified_count,
                    manual_review_count, open_checks_count, category_coverage,
                    authority_notes, proposed_notes, email_status, source_file_data
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s::jsonb,
                    %s::jsonb, %s::jsonb, 'pending', %s
                )
                RETURNING id, created_at
                """,
                (
                    user_id,
                    assessment_name,
                    doc_info["filename"],
                    doc_info["file_type"],
                    source_type,
                    source_url,
                    stored_file_path,
                    industry.strip(),
                    stored_fw_labels,
                    doc_info["page_count"],
                    doc_info["word_count"],
                    doc_info["chunk_count"],
                    summary["overall_status"],
                    summary["coverage_percent"],
                    summary["total_checks"],
                    summary["addressed_count"],
                    summary["partial_count"],
                    summary["not_identified_count"],
                    summary["manual_review_count"],
                    summary["open_checks_count"],
                    json.dumps(audit["category_coverage"]),
                    json.dumps(audit["authority_notes"]),
                    json.dumps(audit["proposed_notes"]),
                    psycopg.Binary(source_file_bytes) if source_file_bytes else None,
                ),
            )
            saved = cursor.fetchone()
            assessment_id = saved["id"]

            # Per-user serial number (Assessment #1, #2, ... for this user only)
            cursor.execute(
                """
                SELECT COALESCE(MAX(user_seq), 0) + 1 AS seq
                FROM assessments
                WHERE user_id = %s
                """,
                (user_id,),
            )
            assessment_no = int(cursor.fetchone()["seq"])
            cursor.execute(
                "UPDATE assessments SET user_seq = %s WHERE id = %s",
                (assessment_no, assessment_id),
            )

            # Each generated report spends 1 credit
            spend_credit(cursor, user_id, "assessment", "assessment", assessment_id)

            for chunk in chunks:
                cursor.execute(
                    """
                    INSERT INTO assessment_chunks (
                        assessment_id, chunk_index, page_no, section_no,
                        primary_category, categories, content
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        assessment_id,
                        chunk["chunk_index"],
                        chunk.get("page"),
                        chunk.get("section_no"),
                        chunk.get("primary_category"),
                        chunk.get("categories") or [],
                        chunk["content"],
                    ),
                )

            for fw in audit["framework_results"]:
                cursor.execute(
                    """
                    INSERT INTO assessment_frameworks (
                        assessment_id, framework_id, framework_key, framework_name,
                        category_type, overall_status, coverage_percent, total_checks,
                        addressed_count, partial_count, not_identified_count,
                        manual_review_count, summary_note
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s
                    )
                    """,
                    (
                        assessment_id,
                        fw["framework_id"],
                        fw["framework_key"],
                        fw["framework_name"],
                        fw["category_type"],
                        fw["overall_status"],
                        fw["coverage_percent"],
                        fw["total_checks"],
                        fw["addressed_count"],
                        fw["partial_count"],
                        fw["not_identified_count"],
                        fw["manual_review_count"],
                        fw["summary_note"],
                    ),
                )

            saved_findings = []
            for finding in audit["findings"]:
                cursor.execute(
                    """
                    INSERT INTO findings (
                        user_id, assessment_id, matched_clause_id, framework_id,
                        framework_key, category, title, page_no, section_no,
                        framework_hint, status, match_method, similarity_score,
                        manual_review, evidence_text, explanation,
                        gap_description, recommendation
                    )
                    VALUES (
                        %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s
                    )
                    RETURNING id
                    """,
                    (
                        user_id,
                        assessment_id,
                        finding.get("matched_clause_id"),
                        finding.get("framework_id"),
                        finding.get("framework_key"),
                        finding["category"],
                        finding["title"],
                        finding["page"],
                        finding["section_no"],
                        finding["framework_hint"],
                        finding["status"],
                        finding["match_method"],
                        finding["similarity_score"],
                        finding["manual_review"],
                        finding["evidence_text"],
                        finding.get("explanation") or "",
                        finding["gap_description"],
                        finding["recommendation"],
                    ),
                )
                f_row = cursor.fetchone()
                finding_copy = dict(finding)
                finding_copy["id"] = f_row["id"]
                finding_copy["page_no"] = finding["page"]
                saved_findings.append(finding_copy)

            # Generate PDF report and store it on disk
            assessment_meta = {
                "id": assessment_id,
                "assessment_no": assessment_no,
                "name": assessment_name,
                "filename": doc_info["filename"],
                "source_url": source_url,
                "industry": industry.strip(),
                "display_date": saved["created_at"].strftime("%d %b %Y") if saved.get("created_at") else "",
                "overall_status": summary["overall_status"],
                "coverage_percent": summary["coverage_percent"],
                "total_checks": summary["total_checks"],
                "addressed_count": summary["addressed_count"],
                "partial_count": summary["partial_count"],
                "not_identified_count": summary["not_identified_count"],
                "manual_review_count": summary["manual_review_count"],
            }
            pdf_bytes = generate_assessment_pdf_bytes(
                assessment=assessment_meta,
                framework_results=audit["framework_results"],
                findings=saved_findings,
                authority_notes=audit["authority_notes"],
                proposed_notes=audit["proposed_notes"],
                user_info=user_info,
            )
            pdf_filename = f"DRISHTI_Report_{assessment_no}.pdf"
            # Store the report bytes in Neon (pdf_data) — no filesystem dependency.
            # report_pdf_path is kept as a display/legacy marker only.
            rel_pdf_path = f"db://assessments/{assessment_id}/{pdf_filename}"

            # Send PDF via Gmail SMTP if configured in backend/.env
            email_sent, email_status = send_report_email(
                receiver_email=user_info.get("email") or "",
                user_name=user_info.get("full_name") or "",
                assessment_name=assessment_name,
                coverage_percent=summary["coverage_percent"],
                overall_status=summary["overall_status"],
                pdf_bytes=pdf_bytes,
                pdf_filename=pdf_filename,
            )

            cursor.execute(
                """
                UPDATE assessments
                SET report_pdf_path = %s,
                    pdf_data = %s,
                    email_status = %s,
                    email_sent_at = CASE WHEN %s THEN NOW() ELSE NULL END
                WHERE id = %s
                """,
                (rel_pdf_path, psycopg.Binary(pdf_bytes), email_status, email_sent, assessment_id),
            )

    return {
        "message": "Assessment completed against live DRISHTI database",
        "assessment": {
            "id": assessment_id,
            "assessment_no": assessment_no,
            "user_id": user_id,
            "name": assessment_name,
            "industry": industry.strip(),
            "source_type": source_type,
            "source_url": source_url or "",
            "frameworks": stored_fw_labels,
            "email_status": email_status,
            "email_sent": email_sent,
            "report_pdf_url": f"/assessments/{assessment_id}/report.pdf",
            "created_at": saved["created_at"].isoformat(),
        },
        "document": doc_info,
        "dashboard_summary": summary,
        "framework_results": audit["framework_results"],
        "category_coverage": audit["category_coverage"],
        "authority_notes": audit["authority_notes"],
        "proposed_notes": audit["proposed_notes"],
        "needs_review": audit["needs_review"],
        "findings": saved_findings,
    }


@app.post("/assessments/upload")
async def upload_assessment_document(
    file: UploadFile = File(...),
    name: str = Form("Untitled Assessment"),
    industry: str = Form(""),
    frameworks: List[str] = Form(default=[]),
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    ensure_credit_available(user_id)

    file_bytes = await file.read(MAX_FILE_SIZE_BYTES + 1)
    await file.close()

    try:
        ext = validate_file(file.filename or "", file_bytes)
        pages = extract_pages_from_pdf(file_bytes) if ext == ".pdf" else extract_pages_from_txt(file_bytes)
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    full_text = "\n\n".join(p["text"] for p in pages)
    chunks = chunk_pages(pages)

    # Source file bytes are stored in Neon (source_file_data); the path string
    # is kept only as a marker for has_source_file / display purposes.
    safe_name = _safe_filename(file.filename or f"policy{ext}")
    stored_name = f"{user_id}_{uuid.uuid4().hex[:8]}_{safe_name}"
    rel_stored_path = f"db://user_policies/{stored_name}"

    doc_info = {
        "filename": Path(file.filename or safe_name).name,
        "file_type": ext.lstrip("."),
        "size_bytes": len(file_bytes),
        "page_count": len(pages),
        "word_count": len(full_text.split()),
        "char_count": len(full_text),
        "chunk_count": len(chunks),
        "preview": full_text[:1000],
    }

    return _persist_and_finalize_assessment(
        user_id=user_id,
        assessment_name=name.strip() or doc_info["filename"],
        industry=industry,
        selected_frameworks=frameworks,
        doc_info=doc_info,
        chunks=chunks,
        source_type="upload",
        source_url=None,
        stored_file_path=rel_stored_path,
        source_file_bytes=file_bytes,
    )


@app.post("/assessments/url")
def assess_policy_url(
    data: UrlAssessmentRequest,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    ensure_credit_available(user_id)

    try:
        extracted = extract_policy_from_url(data.source_url)
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    doc_info = {
        "filename": extracted["filename"],
        "file_type": "url",
        "source_url": extracted["source_url"],
        "fetcher_used": extracted["fetcher_used"],
        "size_bytes": extracted["size_bytes"],
        "page_count": extracted["page_count"],
        "word_count": extracted["word_count"],
        "char_count": extracted["char_count"],
        "chunk_count": extracted["chunk_count"],
        "preview": extracted["preview"],
    }

    return _persist_and_finalize_assessment(
        user_id=user_id,
        assessment_name=(data.name or "").strip() or extracted["page_title"] or extracted["source_url"],
        industry=data.industry or "",
        selected_frameworks=data.frameworks,
        doc_info=doc_info,
        chunks=extracted["chunks"],
        source_type="url",
        source_url=extracted["source_url"],
        stored_file_path=None,
    )


@app.get("/assessments")
def list_assessments(
    q: Optional[str] = None,
    status: Optional[str] = None,
    framework: Optional[str] = None,
    date_range: Optional[str] = None,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    clauses = ["user_id = %s"]
    params: list = [user_id]

    if q and q.strip():
        like_q = f"%{q.strip()}%"
        clauses.append("(name ILIKE %s OR filename ILIKE %s OR COALESCE(source_url,'') ILIKE %s)")
        params.extend([like_q, like_q, like_q])

    if status and status.strip().lower() != "all":
        clauses.append("overall_status = %s")
        params.append(status.strip())

    if framework and framework.strip().lower() != "all":
        fw_keys = normalize_framework_keys([framework])
        if fw_keys:
            clauses.append("%s = ANY(frameworks)")
            params.append(fw_keys[0])

    if date_range == "30d":
        clauses.append("created_at >= NOW() - INTERVAL '30 days'")
    elif date_range == "90d":
        clauses.append("created_at >= NOW() - INTERVAL '90 days'")
    elif date_range == "1y":
        clauses.append("created_at >= NOW() - INTERVAL '365 days'")

    where_sql = " AND ".join(clauses)
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                f"""
                SELECT id, name, filename, file_type, source_type, source_url,
                       stored_file_path, report_pdf_path, email_status, email_sent_at,
                       industry, frameworks, overall_status, coverage_percent,
                       total_checks, addressed_count, partial_count,
                       not_identified_count, manual_review_count,
                       open_checks_count, user_seq, created_at
                FROM assessments
                WHERE {where_sql}
                ORDER BY created_at DESC
                """,
                tuple(params),
            )
            rows = cursor.fetchall()

    return {
        "total": len(rows),
        "assessments": [_format_assessment_row(r) for r in rows],
    }


@app.get("/home/summary")
def get_home_summary(payload: dict = Depends(get_current_payload)):
    user_id = int(payload.get("sub"))

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT full_name, organisation
                FROM users
                WHERE user_id = %s
                """,
                (user_id,),
            )
            user = cursor.fetchone() or {"full_name": "", "organisation": ""}

            cursor.execute(
                """
                SELECT COUNT(*) AS total_assessments,
                       COALESCE(SUM(open_checks_count), 0) AS open_checks_count,
                       MAX(created_at) AS last_assessment_at
                FROM assessments
                WHERE user_id = %s
                """,
                (user_id,),
            )
            stats = cursor.fetchone()

            cursor.execute(
                """
                SELECT id, name, filename, file_type, industry, frameworks,
                       overall_status, coverage_percent, open_checks_count, user_seq,
                       manual_review_count, addressed_count, total_checks, created_at
                FROM assessments
                WHERE user_id = %s
                ORDER BY created_at DESC
                LIMIT 5
                """,
                (user_id,),
            )
            recent_rows = cursor.fetchall()

            cursor.execute(
                """
                SELECT f.id, f.assessment_id, f.title, f.category,
                       f.framework_hint, f.status, f.page_no, f.section_no,
                       a.name AS assessment_name
                FROM findings f
                JOIN assessments a ON a.id = f.assessment_id
                WHERE f.user_id = %s
                  AND (f.manual_review = TRUE OR f.status = 'Not Identified')
                ORDER BY f.manual_review DESC, f.created_at DESC
                LIMIT 5
                """,
                (user_id,),
            )
            review_rows = cursor.fetchall()

    last_at = stats["last_assessment_at"]
    return {
        "user": {
            "full_name": user["full_name"],
            "organisation": user["organisation"] or "DRISHTI Workspace",
        },
        "total_assessments": int(stats["total_assessments"]),
        "open_checks_count": int(stats["open_checks_count"]),
        "last_assessment_date": last_at.strftime("%d %b %Y") if last_at else None,
        "needs_review": [
            {
                "id": row["id"],
                "assessment_id": row["assessment_id"],
                "assessment_name": row["assessment_name"],
                "title": row["title"] or row["category"] or "Review finding",
                "category": row["category"],
                "framework_hint": row["framework_hint"] or "",
                "status": row["status"],
                "page": row["page_no"],
                "section_no": row["section_no"],
            }
            for row in review_rows
        ],
        "recent_assessments": [_format_assessment_row(r) for r in recent_rows],
    }


@app.get("/dashboard/summary")
def get_dashboard_summary(
    framework: Optional[str] = None,
    date_range: Optional[str] = None,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    framework_filter = framework.strip() if framework else ""
    if framework_filter.lower() == "all":
        framework_filter = ""

    cutoff = None
    if date_range == "30d":
        cutoff = datetime.now(timezone.utc) - timedelta(days=30)
    elif date_range == "90d":
        cutoff = datetime.now(timezone.utc) - timedelta(days=90)
    elif date_range == "1y":
        cutoff = datetime.now(timezone.utc) - timedelta(days=365)

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if framework_filter:
                fw_keys = normalize_framework_keys([framework_filter])
                target_fw = fw_keys[0] if fw_keys else framework_filter
                cursor.execute(
                    """
                    SELECT id, name, filename, file_type, source_type, source_url,
                           stored_file_path, report_pdf_path, email_status, email_sent_at,
                           industry, frameworks, overall_status, coverage_percent,
                           total_checks, addressed_count, partial_count,
                           not_identified_count, manual_review_count,
                           open_checks_count, category_coverage, user_seq, created_at
                    FROM assessments
                    WHERE user_id = %s
                      AND (%s = ANY(frameworks) OR %s = ANY(frameworks))
                    ORDER BY created_at DESC
                    """,
                    (user_id, target_fw, framework_filter),
                )
            else:
                cursor.execute(
                    """
                    SELECT id, name, filename, file_type, source_type, source_url,
                           stored_file_path, report_pdf_path, email_status, email_sent_at,
                           industry, frameworks, overall_status, coverage_percent,
                           total_checks, addressed_count, partial_count,
                           not_identified_count, manual_review_count,
                           open_checks_count, category_coverage, user_seq, created_at
                    FROM assessments
                    WHERE user_id = %s
                    ORDER BY created_at DESC
                    """,
                    (user_id,),
                )
            rows = cursor.fetchall()

    if cutoff is not None:
        rows = [
            r for r in rows
            if r.get("created_at") and _as_utc(r["created_at"]) >= cutoff
        ]

    total_assessments = len(rows)
    if total_assessments:
        average_coverage = round(sum(r["coverage_percent"] for r in rows) / total_assessments)
    else:
        average_coverage = 0

    pending_manual_review = sum(r["manual_review_count"] for r in rows)
    manual_review_assessments = sum(1 for r in rows if r["manual_review_count"] > 0)
    addressed_findings = sum(r["addressed_count"] for r in rows)
    total_checks = sum(r["total_checks"] for r in rows)

    category_totals = {}
    for row in rows:
        items = row.get("category_coverage") or []
        if isinstance(items, str):
            items = json.loads(items)
        for item in items:
            cat = item.get("category")
            if not cat:
                continue
            if cat not in category_totals:
                category_totals[cat] = []
            category_totals[cat].append(item.get("coverage_percent", 0))

    category_coverage = [
        {
            "category": cat,
            "coverage_percent": round(sum(vals) / len(vals)),
        }
        for cat, vals in category_totals.items()
    ]

    coverage_over_time = [
        {
            "label": r["created_at"].strftime("%d %b"),
            "name": r["name"],
            "coverage_percent": r["coverage_percent"],
        }
        for r in reversed(rows[:6])
    ]

    available_frameworks = []
    for row in rows:
        for fw in row.get("frameworks") or []:
            if fw not in available_frameworks:
                available_frameworks.append(fw)

    return {
        "total_assessments": total_assessments,
        "average_coverage": average_coverage,
        "pending_manual_review": pending_manual_review,
        "manual_review_assessments": manual_review_assessments,
        "addressed_findings": addressed_findings,
        "total_checks": total_checks,
        "available_frameworks": available_frameworks,
        "category_coverage": category_coverage,
        "coverage_over_time": coverage_over_time,
        "recent_assessments": [_format_assessment_row(r) for r in rows[:5]],
    }


@app.get("/assessments/{assessment_id}")
def get_assessment_detail(
    assessment_id: int,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    role = payload.get("role")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if role == "admin":
                cursor.execute(
                    """
                    SELECT id, user_id, name, filename, file_type, source_type, source_url,
                           stored_file_path, report_pdf_path, email_status, email_sent_at,
                           industry, frameworks, page_count, word_count, chunk_count,
                           overall_status, coverage_percent, total_checks, addressed_count,
                           partial_count, not_identified_count, manual_review_count,
                           open_checks_count, category_coverage, user_seq, authority_notes,
                           proposed_notes, created_at
                    FROM assessments
                    WHERE id = %s
                    """,
                    (assessment_id,),
                )
            else:
                cursor.execute(
                    """
                    SELECT id, user_id, name, filename, file_type, source_type, source_url,
                           stored_file_path, report_pdf_path, email_status, email_sent_at,
                           industry, frameworks, page_count, word_count, chunk_count,
                           overall_status, coverage_percent, total_checks, addressed_count,
                           partial_count, not_identified_count, manual_review_count,
                           open_checks_count, category_coverage, user_seq, authority_notes,
                           proposed_notes, created_at
                    FROM assessments
                    WHERE id = %s AND user_id = %s
                    """,
                    (assessment_id, user_id),
                )
            row = cursor.fetchone()

            if not row:
                raise HTTPException(status_code=404, detail="Assessment not found")

            cursor.execute(
                """
                SELECT framework_id, framework_key, framework_name, category_type,
                       overall_status, coverage_percent, total_checks, addressed_count,
                       partial_count, not_identified_count, manual_review_count, summary_note
                FROM assessment_frameworks
                WHERE assessment_id = %s
                ORDER BY id
                """,
                (assessment_id,),
            )
            framework_results = cursor.fetchall()

            cursor.execute(
                """
                SELECT id, framework_id, framework_key, matched_clause_id, category, title,
                       page_no, section_no, framework_hint, status, match_method,
                       similarity_score, manual_review, evidence_text, explanation,
                       gap_description, recommendation
                FROM findings
                WHERE assessment_id = %s
                ORDER BY framework_key NULLS LAST, id
                """,
                (assessment_id,),
            )
            findings = cursor.fetchall()

            cursor.execute(
                "SELECT full_name, email, organisation FROM users WHERE user_id = %s",
                (row["user_id"],),
            )
            owner = cursor.fetchone() or {}

    return {
        "assessment": _format_assessment_row(row),
        "owner": owner,
        "framework_results": framework_results,
        "category_coverage": row.get("category_coverage") or [],
        "authority_notes": row.get("authority_notes") or [],
        "proposed_notes": row.get("proposed_notes") or [],
        "findings": findings,
    }


@app.get("/assessments/{assessment_id}/report.pdf")
def download_assessment_pdf(
    assessment_id: int,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    role = payload.get("role")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if role == "admin":
                cursor.execute("SELECT * FROM assessments WHERE id = %s", (assessment_id,))
            elif role == "legal_advisor":
                cursor.execute(
                    """
                    SELECT a.*
                    FROM assessments a
                    JOIN consultations c ON c.assessment_id = a.id
                    WHERE a.id = %s AND (c.advisor_id = %s OR c.advisor_id IS NULL)
                    LIMIT 1
                    """,
                    (assessment_id, user_id),
                )
            else:
                cursor.execute(
                    "SELECT * FROM assessments WHERE id = %s AND user_id = %s",
                    (assessment_id, user_id),
                )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Assessment not found")

            pdf_bytes = row.get("pdf_data")
            if not pdf_bytes:
                pdf_rel = row.get("report_pdf_path")
                pdf_abs = (PROJECT_ROOT / pdf_rel) if pdf_rel and not str(pdf_rel).startswith("db://") else None
                if pdf_abs and pdf_abs.is_file():
                    pdf_bytes = pdf_abs.read_bytes()
            if not pdf_bytes:
                cursor.execute(
                    "SELECT * FROM assessment_frameworks WHERE assessment_id = %s ORDER BY id",
                    (assessment_id,),
                )
                fw_rows = cursor.fetchall()
                cursor.execute(
                    "SELECT * FROM findings WHERE assessment_id = %s ORDER BY framework_key NULLS LAST, id",
                    (assessment_id,),
                )
                findings = cursor.fetchall()
                cursor.execute(
                    "SELECT full_name, organisation FROM users WHERE user_id = %s",
                    (row["user_id"],),
                )
                owner = cursor.fetchone() or {}
                pdf_bytes = generate_assessment_pdf_bytes(
                    assessment=_format_assessment_row(row),
                    framework_results=fw_rows,
                    findings=findings,
                    authority_notes=row.get("authority_notes") or [],
                    proposed_notes=row.get("proposed_notes") or [],
                    user_info=owner,
                )

    report_seq = row.get("user_seq") or assessment_id
    filename = f"DRISHTI_Report_{report_seq}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/assessments/{assessment_id}/source-file")
def download_assessment_source_file(
    assessment_id: int,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    role = payload.get("role")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if role == "admin":
                cursor.execute(
                    "SELECT filename, file_type, stored_file_path, source_file_data FROM assessments WHERE id = %s",
                    (assessment_id,),
                )
            else:
                cursor.execute(
                    "SELECT filename, file_type, stored_file_path, source_file_data FROM assessments WHERE id = %s AND user_id = %s",
                    (assessment_id, user_id),
                )
            row = cursor.fetchone()

    if not row or (not row.get("stored_file_path") and not row.get("source_file_data")):
        raise HTTPException(status_code=404, detail="Source file not available for this assessment")

    if row.get("source_file_data"):
        media_type = {
            "pdf": "application/pdf",
            "txt": "text/plain",
        }.get((row.get("file_type") or "").lower(), "application/octet-stream")
        return Response(
            content=bytes(row["source_file_data"]),
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{row["filename"]}"'},
        )

    abs_path = (PROJECT_ROOT / row["stored_file_path"]).resolve()
    if not abs_path.is_file() or PROJECT_ROOT not in abs_path.parents:
        raise HTTPException(status_code=404, detail="Stored file not found")

    return FileResponse(path=str(abs_path), filename=row["filename"])


@app.patch("/findings/{finding_id}")
def update_finding_review(
    finding_id: int,
    data: FindingReviewUpdate,
    payload: dict = Depends(get_current_payload),
):
    allowed_statuses = {
        "Addressed",
        "Partially Addressed",
        "Not Identified",
        "Requires Manual Review",
        "Not Applicable",
    }
    if data.status not in allowed_statuses:
        raise HTTPException(status_code=400, detail="Invalid finding status")

    # Finding statuses are generated by the compliance engine and locked for users.
    # Only admins may adjust them during manual review.
    role = payload.get("role")
    if role != "admin":
        raise HTTPException(
            status_code=403,
            detail="Finding statuses are generated automatically and cannot be edited.",
        )

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE findings
                SET status = %s,
                    manual_review = COALESCE(%s, manual_review),
                    explanation = COALESCE(%s, explanation),
                    recommendation = COALESCE(%s, recommendation)
                WHERE id = %s
                RETURNING id, assessment_id, status, manual_review
                """,
                (
                    data.status,
                    data.manual_review,
                    data.explanation,
                    data.recommendation,
                    finding_id,
                ),
            )
            updated = cursor.fetchone()
            if not updated:
                raise HTTPException(status_code=404, detail="Finding not found")

            aid = updated["assessment_id"]
            if aid:
                cursor.execute(
                    """
                    SELECT status, manual_review
                    FROM findings
                    WHERE assessment_id = %s
                    """,
                    (aid,),
                )
                all_f = cursor.fetchall()
                total = len(all_f)
                addr = sum(1 for x in all_f if x["status"] == "Addressed")
                part = sum(1 for x in all_f if x["status"] == "Partially Addressed")
                not_id = sum(1 for x in all_f if x["status"] == "Not Identified")
                man = sum(1 for x in all_f if x["status"] == "Requires Manual Review")
                open_cnt = sum(1 for x in all_f if x["manual_review"] or x["status"] == "Not Identified")
                pct = round(((addr + 0.5 * part) / total) * 100) if total else 0
                new_overall = (
                    "Requires Manual Review" if man > 0 and pct < 85
                    else "Addressed" if pct >= 80
                    else "Partially Addressed" if pct >= 35
                    else "Not Identified"
                )
                cursor.execute(
                    """
                    UPDATE assessments
                    SET overall_status = %s,
                        coverage_percent = %s,
                        addressed_count = %s,
                        partial_count = %s,
                        not_identified_count = %s,
                        manual_review_count = %s,
                        open_checks_count = %s
                    WHERE id = %s
                    """,
                    (new_overall, pct, addr, part, not_id, man, open_cnt, aid),
                )

    return {"message": "Finding updated", "finding": updated}


# ============================================================================
# ADMIN WORKFLOW ENDPOINTS (RBAC: admin only, live Neon DB)
# ============================================================================

@app.get("/admin/overview")
def admin_overview(payload: dict = Depends(require_role("admin"))):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute("SELECT COUNT(*) AS c FROM users WHERE role = 'user' AND is_active = TRUE")
            active_users = cursor.fetchone()["c"]
            cursor.execute("SELECT COUNT(*) AS c FROM assessments")
            total_assessments = cursor.fetchone()["c"]
            cursor.execute(
                "SELECT COUNT(*) AS c FROM regulation_documents WHERE is_deleted = FALSE AND status = 'active'"
            )
            active_reg_docs = cursor.fetchone()["c"]
            cursor.execute(
                "SELECT COUNT(*) AS c FROM regulatory_requirements WHERE is_deleted = FALSE AND approval_status = 'approved'"
            )
            active_clauses = cursor.fetchone()["c"]
            cursor.execute(
                "SELECT COUNT(*) AS c FROM regulatory_source_documents WHERE is_deleted = FALSE"
            )
            source_docs = cursor.fetchone()["c"]
            cursor.execute("SELECT COALESCE(SUM(manual_review_count), 0) AS c FROM assessments")
            pending_reviews = cursor.fetchone()["c"]
            cursor.execute(
                """
                SELECT l.id, l.action, l.entity_type, l.entity_id, l.reason, l.details, l.created_at,
                       u.full_name AS actor_name
                FROM regulatory_admin_audit_log l
                LEFT JOIN users u ON u.user_id = l.actor_id
                ORDER BY l.created_at DESC
                LIMIT 20
                """
            )
            events = cursor.fetchall()

    return {
        "active_users": int(active_users),
        "total_assessments": int(total_assessments),
        "active_reg_docs": int(active_reg_docs),
        "active_clauses": int(active_clauses),
        "source_docs": int(source_docs),
        "pending_reviews": int(pending_reviews),
        "recent_events": [
            {
                **ev,
                "created_at": ev["created_at"].isoformat() if ev.get("created_at") else None,
            }
            for ev in events
        ],
    }


@app.get("/admin/users")
def admin_list_users(payload: dict = Depends(require_role("admin"))):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT
                    u.user_id, u.full_name, u.email, u.organisation, u.industry,
                    u.role, u.is_active, u.phone, u.created_at,
                    COUNT(a.id) AS assessment_count
                FROM users u
                LEFT JOIN assessments a ON a.user_id = u.user_id
                GROUP BY u.user_id
                ORDER BY u.created_at DESC
                """
            )
            rows = cursor.fetchall()

    return {
        "users": [
            {
                **r,
                "assessment_count": int(r["assessment_count"] or 0),
                "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
            }
            for r in rows
        ]
    }


@app.get("/admin/assessments")
def admin_list_assessments(payload: dict = Depends(require_role("admin"))):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT
                    a.id, a.name, a.filename, a.file_type, a.source_type, a.source_url,
                    a.stored_file_path, a.report_pdf_path, a.email_status, a.email_sent_at,
                    a.industry, a.frameworks, a.overall_status, a.coverage_percent,
                    a.total_checks, a.addressed_count, a.partial_count,
                    a.not_identified_count, a.manual_review_count,
                    a.open_checks_count, a.user_seq, a.created_at,
                    u.full_name AS user_name, u.email AS user_email, u.organisation
                FROM assessments a
                JOIN users u ON u.user_id = a.user_id
                ORDER BY a.created_at DESC
                """
            )
            rows = cursor.fetchall()

    return {
        "assessments": [
            {
                **_format_assessment_row(r),
                "user_name": r["user_name"],
                "user_email": r["user_email"],
                "organisation": r.get("organisation") or "",
            }
            for r in rows
        ]
    }


@app.get("/admin/regulatory-documents")
def admin_list_regulatory_documents(
    framework_key: Optional[str] = None,
    payload: dict = Depends(require_role("admin")),
):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            catalog = fetch_framework_catalog(cursor)

            params_reg: list = []
            where_reg = "rd.is_deleted = FALSE"
            if framework_key and framework_key.lower() != "all":
                where_reg += " AND rf.framework_key = %s"
                params_reg.append(framework_key.upper())

            cursor.execute(
                f"""
                SELECT
                    rd.id, rd.name, rd.version_label, rd.status, rd.effective_date,
                    rd.uploaded_at, rf.framework_key, rf.framework_name, rf.category_type,
                    COUNT(rr.id) FILTER (WHERE rr.is_deleted = FALSE) AS clause_count
                FROM regulation_documents rd
                LEFT JOIN regulatory_frameworks rf ON rf.id = rd.framework_id
                LEFT JOIN regulatory_requirements rr ON rr.reg_id = rd.id
                WHERE {where_reg}
                GROUP BY rd.id, rf.framework_key, rf.framework_name, rf.category_type, rf.display_order
                ORDER BY rf.display_order NULLS LAST, rd.id DESC
                """,
                tuple(params_reg),
            )
            normative_docs = cursor.fetchall()

            params_src: list = []
            where_src = "rsd.is_deleted = FALSE"
            if framework_key and framework_key.lower() != "all":
                where_src += " AND rf.framework_key = %s"
                params_src.append(framework_key.upper())

            cursor.execute(
                f"""
                SELECT
                    rsd.id, rsd.document_name AS name, rsd.original_filename,
                    rsd.document_type, rsd.file_path, rsd.uploaded_at,
                    rf.framework_key, rf.framework_name, rf.category_type
                FROM regulatory_source_documents rsd
                LEFT JOIN regulatory_frameworks rf ON rf.id = rsd.framework_id
                WHERE {where_src}
                ORDER BY rf.display_order NULLS LAST, rsd.id DESC
                """,
                tuple(params_src),
            )
            source_docs = cursor.fetchall()

    return {
        "catalog": catalog,
        "regulation_documents": [
            {
                **d,
                "kind": "regulation",
                "clause_count": int(d["clause_count"] or 0),
                "effective_date": str(d["effective_date"]) if d.get("effective_date") else None,
                "uploaded_at": d["uploaded_at"].isoformat() if d.get("uploaded_at") else None,
            }
            for d in normative_docs
        ],
        "source_documents": [
            {
                **d,
                "kind": "source",
                "uploaded_at": d["uploaded_at"].isoformat() if d.get("uploaded_at") else None,
            }
            for d in source_docs
        ],
    }


@app.post("/admin/regulatory-documents/upload")
async def admin_upload_regulatory_pdf(
    file: UploadFile = File(...),
    framework_key: str = Form(...),
    document_name: str = Form(...),
    version_label: str = Form("v1.0"),
    document_type: str = Form("rules"),
    load_as_regulation: bool = Form(True),
    activate: bool = Form(True),
    effective_date: Optional[str] = Form(None),
    payload: dict = Depends(require_role("admin")),
):
    from database.scripts.ingest_regulatory_documents import ingest_single_pdf

    file_bytes = await file.read(60 * 1024 * 1024)
    await file.close()

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported for regulatory ingestion.")
    if not file_bytes.lstrip().startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF.")

    safe_name = _safe_filename(file.filename)
    dest_path = REGULATORY_PDF_DIR / safe_name
    if dest_path.exists():
        dest_path = REGULATORY_PDF_DIR / f"{uuid.uuid4().hex[:6]}_{safe_name}"
    dest_path.write_bytes(file_bytes)

    fw_key = framework_key.strip().upper()
    actor_id = int(payload.get("sub"))
    eff_date = effective_date.strip() if effective_date and effective_date.strip() else None

    try:
        with get_connection() as connection:
            result = ingest_single_pdf(
                conn=connection,
                framework_key=fw_key,
                file_path=dest_path,
                document_name=document_name.strip(),
                version_label=version_label.strip(),
                document_type=document_type.strip(),
                load_as_regulation=load_as_regulation,
                activate=activate,
                actor_id=actor_id,
                effective_date=eff_date,
            )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Ingestion failed: {exc}")

    return {
        "message": "Regulatory PDF ingested successfully. Future assessments will use this update immediately.",
        "result": result,
    }


@app.delete("/admin/regulatory-documents/{doc_id}")
def admin_delete_regulatory_document(
    doc_id: int,
    kind: str = Query("regulation", pattern="^(regulation|source)$"),
    reason: str = Query("Removed by administrator"),
    payload: dict = Depends(require_role("admin")),
):
    actor_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if kind == "regulation":
                cursor.execute(
                    """
                    UPDATE regulation_documents
                    SET is_deleted = TRUE,
                        status = 'archived',
                        deleted_at = NOW(),
                        deleted_by = %s
                    WHERE id = %s AND is_deleted = FALSE
                    RETURNING id, name
                    """,
                    (actor_id, doc_id),
                )
                deleted = cursor.fetchone()
                if not deleted:
                    raise HTTPException(status_code=404, detail="Regulation document not found")

                cursor.execute(
                    """
                    UPDATE regulatory_requirements
                    SET is_deleted = TRUE,
                        deleted_at = NOW(),
                        deleted_by = %s
                    WHERE reg_id = %s AND is_deleted = FALSE
                    """,
                    (actor_id, doc_id),
                )
                affected_clauses = cursor.rowcount
                entity_type = "regulation_document"
                details = {"name": deleted["name"], "clauses_deactivated": affected_clauses}
            else:
                cursor.execute(
                    """
                    UPDATE regulatory_source_documents
                    SET is_deleted = TRUE,
                        deleted_at = NOW(),
                        deleted_by = %s
                    WHERE id = %s AND is_deleted = FALSE
                    RETURNING id, document_name AS name
                    """,
                    (actor_id, doc_id),
                )
                deleted = cursor.fetchone()
                if not deleted:
                    raise HTTPException(status_code=404, detail="Source document not found")

                cursor.execute(
                    """
                    UPDATE regulatory_events
                    SET is_deleted = TRUE,
                        deleted_at = NOW(),
                        deleted_by = %s
                    WHERE source_document_id = %s AND is_deleted = FALSE
                    """,
                    (actor_id, doc_id),
                )
                entity_type = "regulatory_source_document"
                details = {"name": deleted["name"], "events_deactivated": cursor.rowcount}

            cursor.execute(
                """
                INSERT INTO regulatory_admin_audit_log
                    (actor_id, action, entity_type, entity_id, reason, details)
                VALUES (%s, 'PDF_DELETED', %s, %s, %s, %s::jsonb)
                """,
                (actor_id, entity_type, doc_id, reason, json.dumps(details)),
            )

    return {
        "message": f"Deleted '{deleted['name']}' from active regulatory database.",
        "deleted": details,
    }


@app.get("/admin/audit-logs")
def admin_audit_logs(payload: dict = Depends(require_role("admin"))):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT l.id, l.action, l.entity_type, l.entity_id, l.reason, l.details, l.created_at,
                       u.full_name AS actor_name
                FROM regulatory_admin_audit_log l
                LEFT JOIN users u ON u.user_id = l.actor_id
                ORDER BY l.created_at DESC
                LIMIT 200
                """
            )
            rows = cursor.fetchall()

    return {
        "logs": [
            {
                **r,
                "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
            }
            for r in rows
        ]
    }


@app.patch("/admin/users/{user_id}/status")
def admin_update_user_status(
    user_id: int,
    data: AdminUserStatusUpdate,
    payload: dict = Depends(require_role("admin")),
):
    actor_id = int(payload.get("sub"))
    if user_id == actor_id:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own admin account")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE users
                SET is_active = %s,
                    updated_at = NOW()
                WHERE user_id = %s AND role = 'user'
                RETURNING user_id, full_name, email, is_active
                """,
                (data.is_active, user_id),
            )
            updated = cursor.fetchone()
            if not updated:
                raise HTTPException(status_code=404, detail="User not found")

            cursor.execute(
                """
                INSERT INTO regulatory_admin_audit_log
                    (actor_id, action, entity_type, entity_id, reason, details)
                VALUES (%s, %s, 'user', %s, %s, %s::jsonb)
                """,
                (
                    actor_id,
                    "USER_ACTIVATED" if data.is_active else "USER_DEACTIVATED",
                    user_id,
                    "Status changed by administrator",
                    json.dumps({"email": updated["email"], "is_active": data.is_active}),
                ),
            )

    return {
        "message": f"User '{updated['full_name']}' {'activated' if data.is_active else 'deactivated'}.",
        "user": updated,
    }


@app.delete("/admin/assessments/{assessment_id}")
def admin_delete_assessment(
    assessment_id: int,
    reason: str = Query("Deleted by administrator"),
    payload: dict = Depends(require_role("admin")),
):
    actor_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT id, name, user_id FROM assessments WHERE id = %s",
                (assessment_id,),
            )
            assessment = cursor.fetchone()
            if not assessment:
                raise HTTPException(status_code=404, detail="Assessment not found")

            for table in ("findings", "assessment_chunks", "assessment_frameworks"):
                cursor.execute(
                    f"DELETE FROM {table} WHERE assessment_id = %s",
                    (assessment_id,),
                )

            cursor.execute(
                "DELETE FROM assessments WHERE id = %s RETURNING id",
                (assessment_id,),
            )

            # Free the paid credit if this assessment had consumed one
            cursor.execute(
                "UPDATE payments SET assessment_id = NULL WHERE assessment_id = %s",
                (assessment_id,),
            )

            cursor.execute(
                """
                INSERT INTO regulatory_admin_audit_log
                    (actor_id, action, entity_type, entity_id, reason, details)
                VALUES (%s, 'ASSESSMENT_DELETED', 'assessment', %s, %s, %s::jsonb)
                """,
                (
                    actor_id,
                    assessment_id,
                    reason,
                    json.dumps({"name": assessment["name"], "user_id": assessment["user_id"]}),
                ),
            )

    return {"message": f"Assessment '{assessment['name']}' deleted."}


@app.patch("/admin/regulatory-documents/{doc_id}")
def admin_update_regulatory_document(
    doc_id: int,
    data: AdminRegDocUpdate,
    payload: dict = Depends(require_role("admin")),
):
    actor_id = int(payload.get("sub"))
    allowed_statuses = {"draft", "active", "superseded", "archived"}
    if data.status is not None and data.status not in allowed_statuses:
        raise HTTPException(status_code=400, detail="Invalid document status")

    eff_date = None
    if data.effective_date:
        try:
            eff_date = datetime.fromisoformat(data.effective_date).date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid effective_date format (use YYYY-MM-DD)")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT id, name, version_label, status, framework_id FROM regulation_documents WHERE id = %s AND is_deleted = FALSE",
                (doc_id,),
            )
            existing = cursor.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Regulation document not found")

            framework_id = existing["framework_id"]
            if data.framework_key:
                cursor.execute(
                    "SELECT id FROM regulatory_frameworks WHERE framework_key = %s",
                    (data.framework_key.strip().upper(),),
                )
                fw = cursor.fetchone()
                if not fw:
                    raise HTTPException(status_code=400, detail="Unknown regulatory framework")
                framework_id = fw["id"]

            new_name = data.name.strip() if data.name is not None else existing["name"]
            new_version = data.version_label.strip() if data.version_label is not None else existing["version_label"]
            new_status = data.status if data.status is not None else existing["status"]

            cursor.execute(
                """
                UPDATE regulation_documents
                SET name = %s,
                    version_label = %s,
                    status = %s,
                    framework_id = %s,
                    effective_date = COALESCE(%s, effective_date),
                    last_updated_by = %s,
                    last_updated_date = NOW()
                WHERE id = %s
                RETURNING id, name, version_label, status, effective_date
                """,
                (new_name, new_version, new_status, framework_id, eff_date, actor_id, doc_id),
            )
            updated = cursor.fetchone()

            cursor.execute(
                """
                INSERT INTO regulatory_admin_audit_log
                    (actor_id, action, entity_type, entity_id, reason, details)
                VALUES (%s, 'REGULATION_UPDATED', 'regulation_document', %s, %s, %s::jsonb)
                """,
                (
                    actor_id,
                    doc_id,
                    (data.reason or "Updated by administrator").strip(),
                    json.dumps({
                        "name": updated["name"],
                        "version_label": updated["version_label"],
                        "status": updated["status"],
                    }),
                ),
            )

    return {"message": f"Updated '{updated['name']}' successfully.", "document": updated}


@app.get("/admin/regulatory-documents/{doc_id}/clauses")
def admin_list_document_clauses(
    doc_id: int,
    payload: dict = Depends(require_role("admin")),
):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT rd.id, rd.name, rd.version_label, rd.status, rf.framework_key, rf.framework_name
                FROM regulation_documents rd
                LEFT JOIN regulatory_frameworks rf ON rf.id = rd.framework_id
                WHERE rd.id = %s AND rd.is_deleted = FALSE
                """,
                (doc_id,),
            )
            doc = cursor.fetchone()
            if not doc:
                raise HTTPException(status_code=404, detail="Regulation document not found")

            cursor.execute(
                """
                SELECT id, clause_no, clause, category, approval_status, created_at
                FROM regulatory_requirements
                WHERE reg_id = %s AND is_deleted = FALSE
                ORDER BY id ASC
                """,
                (doc_id,),
            )
            clauses = cursor.fetchall()

    return {"document": doc, "clauses": clauses}


@app.post("/admin/regulatory-documents/{doc_id}/clauses")
def admin_create_document_clause(
    doc_id: int,
    data: AdminClauseCreate,
    payload: dict = Depends(require_role("admin")),
):
    actor_id = int(payload.get("sub"))
    allowed_approval = {"pending", "approved", "rejected"}
    if data.approval_status not in allowed_approval:
        raise HTTPException(status_code=400, detail="Invalid approval status")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT id, name FROM regulation_documents WHERE id = %s AND is_deleted = FALSE",
                (doc_id,),
            )
            doc = cursor.fetchone()
            if not doc:
                raise HTTPException(status_code=404, detail="Regulation document not found")

            approved_by = actor_id if data.approval_status == "approved" else None
            cursor.execute(
                """
                INSERT INTO regulatory_requirements
                    (reg_id, clause_no, clause, category, approval_status, approved_by, approved_at, is_deleted)
                VALUES (%s, %s, %s, %s, %s, %s, CASE WHEN %s = 'approved' THEN NOW() ELSE NULL END, FALSE)
                RETURNING id, clause_no, clause, category, approval_status, created_at
                """,
                (
                    doc_id,
                    data.clause_no.strip(),
                    data.clause.strip(),
                    (data.category or "").strip() or None,
                    data.approval_status,
                    approved_by,
                    data.approval_status,
                ),
            )
            created = cursor.fetchone()

            cursor.execute(
                """
                INSERT INTO regulatory_admin_audit_log
                    (actor_id, action, entity_type, entity_id, reason, details)
                VALUES (%s, 'CLAUSE_ADDED', 'regulatory_requirement', %s, %s, %s::jsonb)
                """,
                (
                    actor_id,
                    created["id"],
                    f"Added clause {created['clause_no']} to {doc['name']}",
                    json.dumps({"reg_id": doc_id, "clause_no": created["clause_no"]}),
                ),
            )

    return {"message": f"Clause '{created['clause_no']}' added.", "clause": created}


@app.patch("/admin/regulatory-clauses/{clause_id}")
def admin_update_document_clause(
    clause_id: int,
    data: AdminClauseUpdate,
    payload: dict = Depends(require_role("admin")),
):
    actor_id = int(payload.get("sub"))
    allowed_approval = {"pending", "approved", "rejected"}
    if data.approval_status is not None and data.approval_status not in allowed_approval:
        raise HTTPException(status_code=400, detail="Invalid approval status")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, reg_id, clause_no, clause, category, approval_status
                FROM regulatory_requirements
                WHERE id = %s AND is_deleted = FALSE
                """,
                (clause_id,),
            )
            existing = cursor.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Clause not found")

            new_clause_no = data.clause_no.strip() if data.clause_no is not None else existing["clause_no"]
            new_clause = data.clause.strip() if data.clause is not None else existing["clause"]
            new_category = data.category.strip() if data.category is not None else existing["category"]
            new_approval = data.approval_status if data.approval_status is not None else existing["approval_status"]

            cursor.execute(
                """
                UPDATE regulatory_requirements
                SET clause_no = %s,
                    clause = %s,
                    category = %s,
                    approval_status = %s,
                    approved_by = CASE WHEN %s = 'approved' THEN %s ELSE approved_by END,
                    approved_at = CASE WHEN %s = 'approved' THEN NOW() ELSE approved_at END
                WHERE id = %s
                RETURNING id, reg_id, clause_no, clause, category, approval_status
                """,
                (
                    new_clause_no,
                    new_clause,
                    new_category or None,
                    new_approval,
                    new_approval,
                    actor_id,
                    new_approval,
                    clause_id,
                ),
            )
            updated = cursor.fetchone()

            cursor.execute(
                """
                INSERT INTO regulatory_admin_audit_log
                    (actor_id, action, entity_type, entity_id, reason, details)
                VALUES (%s, 'CLAUSE_UPDATED', 'regulatory_requirement', %s, %s, %s::jsonb)
                """,
                (
                    actor_id,
                    clause_id,
                    (data.reason or "Updated by administrator").strip(),
                    json.dumps({"clause_no": updated["clause_no"], "approval_status": updated["approval_status"]}),
                ),
            )

    return {"message": f"Clause '{updated['clause_no']}' updated.", "clause": updated}


@app.delete("/admin/regulatory-clauses/{clause_id}")
def admin_delete_document_clause(
    clause_id: int,
    reason: str = Query("Removed by administrator"),
    payload: dict = Depends(require_role("admin")),
):
    actor_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE regulatory_requirements
                SET is_deleted = TRUE,
                    deleted_at = NOW(),
                    deleted_by = %s
                WHERE id = %s AND is_deleted = FALSE
                RETURNING id, reg_id, clause_no
                """,
                (actor_id, clause_id),
            )
            deleted = cursor.fetchone()
            if not deleted:
                raise HTTPException(status_code=404, detail="Clause not found")

            cursor.execute(
                """
                INSERT INTO regulatory_admin_audit_log
                    (actor_id, action, entity_type, entity_id, reason, details)
                VALUES (%s, 'CLAUSE_DELETED', 'regulatory_requirement', %s, %s, %s::jsonb)
                """,
                (
                    actor_id,
                    clause_id,
                    reason,
                    json.dumps({"reg_id": deleted["reg_id"], "clause_no": deleted["clause_no"]}),
                ),
            )

    return {"message": f"Clause '{deleted['clause_no']}' removed."}


@app.get("/legal/advisors")
def list_legal_advisors():
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT u.user_id, u.full_name, u.email,
                       p.bar_id, p.specialization, p.consultation_fee, p.is_verified
                FROM users u
                JOIN legal_advisor_profiles p ON p.user_id = u.user_id
                WHERE u.role = 'legal_advisor' AND u.is_active = TRUE
                ORDER BY u.user_id
                """
            )
            rows = cursor.fetchall()

    return {
        "advisors": [
            {
                "user_id": r["user_id"],
                "full_name": r["full_name"],
                "email": r["email"],
                "bar_id": r["bar_id"],
                "specialization": r["specialization"] or "Data privacy & regulatory compliance",
                "consultation_fee": float(r["consultation_fee"]) if r["consultation_fee"] is not None else None,
                "is_verified": bool(r["is_verified"]),
            }
            for r in rows
        ]
    }


@app.post("/consultations")
def create_consultation(
    data: ConsultationCreateRequest,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    scheduled_at = None
    if data.preferred_date:
        try:
            scheduled_at = datetime.fromisoformat(data.preferred_date).replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid preferred date")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            fee_amount = None
            if data.advisor_id:
                cursor.execute(
                    "SELECT consultation_fee FROM legal_advisor_profiles WHERE user_id = %s",
                    (data.advisor_id,),
                )
                adv = cursor.fetchone()
                if not adv:
                    raise HTTPException(status_code=404, detail="Selected legal advisor not found")
                fee_amount = adv["consultation_fee"]

            cursor.execute(
                """
                INSERT INTO consultations
                    (user_id, advisor_id, assessment_id, findings_id, query,
                     scheduled_at, timezone, time_slot, fee_amount, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'requested')
                RETURNING id, status, fee_amount, created_at
                """,
                (
                    user_id,
                    data.advisor_id,
                    data.assessment_id,
                    data.findings_id,
                    data.query.strip(),
                    scheduled_at,
                    data.timezone,
                    data.time_slot,
                    fee_amount,
                ),
            )
            row = cursor.fetchone()

    return {
        "message": "Consultation requested successfully",
        "consultation_id": row["id"],
        "status": row["status"],
        "fee_amount": float(row["fee_amount"]) if row["fee_amount"] is not None else None,
        "created_at": row["created_at"].isoformat(),
    }


@app.get("/consultations")
def list_my_consultations(payload: dict = Depends(get_current_payload)):
    user_id = int(payload.get("sub"))

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT c.id, c.advisor_id, c.assessment_id, c.query, c.scheduled_at,
                       c.timezone, c.time_slot, c.fee_amount, c.status,
                       c.advisor_response, c.created_at,
                       u.full_name AS advisor_name,
                       a.name AS assessment_name
                FROM consultations c
                LEFT JOIN users u ON u.user_id = c.advisor_id
                LEFT JOIN assessments a ON a.id = c.assessment_id
                WHERE c.user_id = %s
                ORDER BY c.created_at DESC
                """,
                (user_id,),
            )
            rows = cursor.fetchall()

    return {
        "consultations": [
            {
                "id": r["id"],
                "advisor_id": r["advisor_id"],
                "advisor_name": r["advisor_name"] or "Assigned Advisor",
                "assessment_id": r["assessment_id"],
                "assessment_name": r["assessment_name"] or "General Consultation",
                "query": r["query"] or "",
                "scheduled_at": r["scheduled_at"].isoformat() if r["scheduled_at"] else None,
                "timezone": r["timezone"] or "Asia/Kolkata",
                "time_slot": r["time_slot"] or "",
                "fee_amount": float(r["fee_amount"]) if r["fee_amount"] is not None else None,
                "status": r["status"],
                "advisor_response": r["advisor_response"] or "",
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]
    }


@app.get("/ai/history")
def ai_chat_history(
    assessment_id: Optional[int] = None,
    payload: dict = Depends(get_current_payload),
):
    """Persisted AI chat thread for the user, scoped to an assessment (or none)."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT role, content, meta, created_at
                FROM ai_chat_messages
                WHERE user_id = %s
                  AND COALESCE(assessment_id, 0) = COALESCE(%s, 0)
                ORDER BY created_at ASC
                LIMIT 100
                """,
                (user_id, assessment_id),
            )
            rows = cursor.fetchall()
    messages = []
    for r in rows:
        meta = r.get("meta") or {}
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except (ValueError, TypeError):
                meta = {}
        messages.append({
            "role": r["role"],
            "content": r["content"],
            "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
            "headline": meta.get("headline"),
            "in_scope": meta.get("in_scope", True),
            "steps": meta.get("steps") or [],
            "references": meta.get("references") or [],
        })
    return {"messages": messages}


@app.delete("/ai/history")
def clear_ai_chat_history(
    assessment_id: Optional[int] = None,
    payload: dict = Depends(get_current_payload),
):
    """Delete the persisted AI chat thread for the user (optionally per assessment)."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                DELETE FROM ai_chat_messages
                WHERE user_id = %s
                  AND COALESCE(assessment_id, 0) = COALESCE(%s, 0)
                """,
                (user_id, assessment_id),
            )
            deleted = cursor.rowcount
    return {"deleted": deleted}


@app.post("/ai/ask")
def ask_drishti_ai(
    data: AIQuestionRequest,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    ensure_credit_available(user_id, "ask the AI assistant")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if data.assessment_id:
                cursor.execute(
                    """
                    SELECT id, name, filename, coverage_percent, frameworks, page_count
                    FROM assessments
                    WHERE id = %s AND user_id = %s
                    """,
                    (data.assessment_id, user_id),
                )
            else:
                cursor.execute(
                    """
                    SELECT id, name, filename, coverage_percent, frameworks, page_count
                    FROM assessments
                    WHERE user_id = %s
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (user_id,),
                )
            assessment = cursor.fetchone()

            findings = []
            if assessment:
                cursor.execute(
                    """
                    SELECT id, category, title, page_no, section_no, framework_hint,
                           status, manual_review, evidence_text, gap_description, recommendation
                    FROM findings
                    WHERE assessment_id = %s AND user_id = %s
                    ORDER BY id
                    """,
                    (assessment["id"], user_id),
                )
                findings = cursor.fetchall()

            cursor.execute(
                """
                SELECT rr.id, rr.clause_no, rr.clause, rr.category, rf.framework_name
                FROM regulatory_requirements rr
                JOIN regulation_documents rd ON rd.id = rr.reg_id
                LEFT JOIN regulatory_frameworks rf ON rf.id = rd.framework_id
                WHERE rr.is_deleted = FALSE
                  AND rr.approval_status = 'approved'
                  AND rd.is_deleted = FALSE
                  AND rd.status = 'active'
                ORDER BY rr.id
                LIMIT 120
                """
            )
            clauses = cursor.fetchall()

            resolved_assessment_id = assessment["id"] if assessment else None
            cursor.execute(
                """
                SELECT role, content, created_at
                FROM ai_chat_messages
                WHERE user_id = %s
                  AND COALESCE(assessment_id, 0) = COALESCE(%s, 0)
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (user_id, resolved_assessment_id),
            )
            history = list(reversed(cursor.fetchall()))

    matched_findings, matched_clauses = rank_relevant_items(data.question, findings, clauses)
    result = build_restricted_answer(
        data.question, assessment, matched_findings, matched_clauses, history=history
    )

    # Persist the exchange so the thread survives reloads and feeds context.
    try:
        assistant_meta = {
            "headline": result.get("headline"),
            "in_scope": result.get("in_scope"),
            "steps": result.get("steps") or [],
            "references": result.get("references") or [],
        }
        with get_connection() as connection:
            with connection.cursor() as cursor:
                # Charge 1 credit per answered question (out-of-scope refusals are free).
                if result.get("in_scope"):
                    spend_credit(cursor, user_id, "ai_question", "ai_chat", None)
                cursor.execute(
                    """
                    INSERT INTO ai_chat_messages (user_id, assessment_id, role, content)
                    VALUES (%s, %s, 'user', %s)
                    """,
                    (user_id, resolved_assessment_id, data.question),
                )
                cursor.execute(
                    """
                    INSERT INTO ai_chat_messages (user_id, assessment_id, role, content, meta)
                    VALUES (%s, %s, 'assistant', %s, %s::jsonb)
                    """,
                    (user_id, resolved_assessment_id, result.get("answer") or "", json.dumps(assistant_meta)),
                )
    except Exception as exc:
        logger.warning("Could not persist AI chat message: %s", exc)

    return {
        "in_scope": result["in_scope"],
        "mode": result["mode"],
        "headline": result["headline"],
        "answer": result["answer"],
        "steps": result["steps"],
        "references": result["references"],
        "assessment": assessment,
        "findings": matched_findings if result["in_scope"] else [],
        "clauses": matched_clauses if result["in_scope"] else [],
    }


@app.get("/admin/ai-insights")
def admin_ai_insights(payload: dict = Depends(require_role("admin"))):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT
                    COALESCE(title, category, 'Unnamed Check') AS check_title,
                    COALESCE(category, 'General') AS category,
                    COALESCE(framework_hint, '') AS framework_hint,
                    COUNT(*) FILTER (WHERE status = 'Not Identified') AS not_identified_count,
                    COUNT(*) FILTER (WHERE status = 'Requires Manual Review' OR manual_review = TRUE) AS manual_review_count,
                    COUNT(*) AS total_hits
                FROM findings
                WHERE status IN ('Not Identified', 'Requires Manual Review') OR manual_review = TRUE
                GROUP BY check_title, category, framework_hint
                ORDER BY (COUNT(*) FILTER (WHERE status = 'Not Identified') + COUNT(*) FILTER (WHERE status = 'Requires Manual Review' OR manual_review = TRUE)) DESC, total_hits DESC
                LIMIT 10
                """
            )
            hotspots = cursor.fetchall()

            cursor.execute(
                """
                SELECT COUNT(*) AS pending_clauses
                FROM regulatory_requirements
                WHERE is_deleted = FALSE AND approval_status = 'pending'
                """
            )
            pending_row = cursor.fetchone() or {"pending_clauses": 0}

    return {
        "gap_hotspots": hotspots,
        "pending_clauses": int(pending_row["pending_clauses"]),
    }


@app.get("/legal/consultations")
def list_advisor_consultations(payload: dict = Depends(require_role("legal_advisor", "admin"))):
    advisor_id = int(payload.get("sub"))
    role = payload.get("role")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            where_clause = "" if role == "admin" else "WHERE c.advisor_id = %s OR c.advisor_id IS NULL"
            params = () if role == "admin" else (advisor_id,)

            cursor.execute(
                f"""
                SELECT c.id, c.user_id, c.advisor_id, c.assessment_id, c.query,
                       c.scheduled_at, c.timezone, c.time_slot, c.fee_amount,
                       c.status, c.advisor_response, c.created_at,
                       u.full_name AS client_name, u.email AS client_email,
                       u.organisation AS workspace,
                       a.name AS assessment_name, a.coverage_percent,
                       a.frameworks, a.overall_status
                FROM consultations c
                JOIN users u ON u.user_id = c.user_id
                LEFT JOIN assessments a ON a.id = c.assessment_id
                {where_clause}
                ORDER BY c.created_at DESC
                """,
                params,
            )
            rows = cursor.fetchall()

    return {
        "consultations": [
            {
                "id": r["id"],
                "user_id": r["user_id"],
                "advisor_id": r["advisor_id"],
                "client_name": r["client_name"],
                "client_email": r["client_email"],
                "workspace": r["workspace"] or "Client Workspace",
                "assessment_id": r["assessment_id"],
                "assessment_name": r["assessment_name"] or "General Compliance Query",
                "coverage_percent": r["coverage_percent"],
                "overall_status": r["overall_status"] or "",
                "frameworks": ", ".join(r["frameworks"] or []) or "DRISHTI",
                "query": r["query"] or "",
                "scheduled_at": r["scheduled_at"].isoformat() if r["scheduled_at"] else None,
                "timezone": r["timezone"] or "Asia/Kolkata",
                "time_slot": r["time_slot"] or "",
                "fee_amount": float(r["fee_amount"]) if r["fee_amount"] is not None else None,
                "status": r["status"],
                "advisor_response": r["advisor_response"] or "",
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]
    }


@app.patch("/legal/consultations/{consultation_id}")
def update_advisor_consultation(
    consultation_id: int,
    data: ConsultationResponseUpdate,
    payload: dict = Depends(require_role("legal_advisor", "admin")),
):
    allowed = {"requested", "scheduled", "completed", "cancelled"}
    if data.status not in allowed:
        raise HTTPException(status_code=400, detail="Invalid consultation status")

    scheduled_dt = None
    if data.scheduled_at:
        try:
            scheduled_dt = datetime.fromisoformat(data.scheduled_at).replace(tzinfo=timezone.utc)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid scheduled_at date")

    advisor_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE consultations
                SET status = %s,
                    advisor_response = %s,
                    advisor_id = COALESCE(advisor_id, %s),
                    scheduled_at = COALESCE(%s, scheduled_at),
                    time_slot = COALESCE(%s, time_slot)
                WHERE id = %s
                RETURNING id, status, advisor_response, scheduled_at, time_slot
                """,
                (
                    data.status,
                    (data.advisor_response or "").strip(),
                    advisor_id,
                    scheduled_dt,
                    data.time_slot,
                    consultation_id,
                ),
            )
            updated = cursor.fetchone()

    if not updated:
        raise HTTPException(status_code=404, detail="Consultation not found")

    return {"message": f"Consultation #{consultation_id} updated ({updated['status']}).", "consultation": updated}


@app.get("/legal/profile")
def get_legal_advisor_profile(payload: dict = Depends(require_role("legal_advisor", "admin"))):
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT u.user_id, u.full_name, u.email,
                       p.bar_id, p.specialization, p.consultation_fee, p.is_verified
                FROM users u
                LEFT JOIN legal_advisor_profiles p ON p.user_id = u.user_id
                WHERE u.user_id = %s
                """,
                (user_id,),
            )
            row = cursor.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Advisor profile not found")

    return {
        "user_id": row["user_id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "bar_id": row["bar_id"] or "",
        "specialization": row["specialization"] or "Data Privacy & Technology Law",
        "consultation_fee": float(row["consultation_fee"]) if row["consultation_fee"] is not None else 2500.0,
        "is_verified": bool(row["is_verified"]),
    }


@app.put("/legal/profile")
def update_legal_advisor_profile(
    data: LegalAdvisorProfileUpdate,
    payload: dict = Depends(require_role("legal_advisor", "admin")),
):
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "UPDATE users SET full_name = %s, updated_at = NOW() WHERE user_id = %s",
                (data.full_name.strip(), user_id),
            )
            cursor.execute(
                """
                INSERT INTO legal_advisor_profiles (user_id, bar_id, specialization, consultation_fee, is_verified)
                VALUES (%s, %s, %s, %s, TRUE)
                ON CONFLICT (user_id) DO UPDATE SET
                    bar_id = EXCLUDED.bar_id,
                    specialization = EXCLUDED.specialization,
                    consultation_fee = EXCLUDED.consultation_fee
                RETURNING bar_id, specialization, consultation_fee
                """,
                (
                    user_id,
                    data.bar_id.strip(),
                    (data.specialization or "").strip(),
                    data.consultation_fee,
                ),
            )
            prof = cursor.fetchone()

    return {
        "message": "Advisor profile saved to Neon PostgreSQL.",
        "full_name": data.full_name.strip(),
        "bar_id": prof["bar_id"],
        "specialization": prof["specialization"],
        "consultation_fee": float(prof["consultation_fee"]) if prof["consultation_fee"] is not None else None,
    }


@app.get("/legal/assessments/{assessment_id}")
def get_consultation_assessment_report(
    assessment_id: int,
    payload: dict = Depends(require_role("legal_advisor", "admin")),
):
    advisor_id = int(payload.get("sub"))
    role = payload.get("role")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if role == "admin":
                cursor.execute(
                    """
                    SELECT id, name, filename, file_type, industry, frameworks,
                           page_count, overall_status, coverage_percent, total_checks,
                           addressed_count, partial_count, not_identified_count,
                           manual_review_count, created_at
                    FROM assessments
                    WHERE id = %s
                    """,
                    (assessment_id,),
                )
            else:
                cursor.execute(
                    """
                    SELECT a.id, a.name, a.filename, a.file_type, a.industry, a.frameworks,
                           a.page_count, a.overall_status, a.coverage_percent, a.total_checks,
                           a.addressed_count, a.partial_count, a.not_identified_count,
                           a.manual_review_count, a.created_at
                    FROM assessments a
                    JOIN consultations c ON c.assessment_id = a.id
                    WHERE a.id = %s AND (c.advisor_id = %s OR c.advisor_id IS NULL)
                    LIMIT 1
                    """,
                    (assessment_id, advisor_id),
                )
            assessment = cursor.fetchone()
            if not assessment:
                raise HTTPException(status_code=404, detail="Linked assessment report not found")

            cursor.execute(
                """
                SELECT id, category, title, page_no, section_no, framework_hint,
                       status, manual_review, evidence_text, gap_description, recommendation
                FROM findings
                WHERE assessment_id = %s
                ORDER BY manual_review DESC, id ASC
                """,
                (assessment_id,),
            )
            findings = cursor.fetchall()

    return {
        "assessment": assessment,
        "findings": findings,
    }


@app.post("/support-tickets")
def create_support_ticket(
    data: SupportTicketRequest,
    authorization: Optional[str] = Header(default=None),
):
    user_id = None
    if authorization and authorization.startswith("Bearer "):
        token_payload = decode_access_token(authorization[7:].strip())
        if token_payload and token_payload.get("sub"):
            user_id = int(token_payload["sub"])

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO support_tickets
                    (user_id, name, email, organisation, enquiry_type, subject, description, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'open')
                RETURNING id, status, created_at
                """,
                (
                    user_id,
                    data.full_name.strip(),
                    data.email,
                    (data.organisation or "").strip(),
                    data.enquiry_type.strip(),
                    data.subject.strip(),
                    data.message.strip(),
                ),
            )
            ticket = cursor.fetchone()

    return {
        "message": "Enquiry submitted successfully",
        "ticket_id": ticket["id"],
        "status": ticket["status"],
    }


@app.get("/admin/support-tickets")
def admin_list_support_tickets(payload: dict = Depends(require_role("admin"))):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, user_id, name, email, organisation, enquiry_type,
                       subject, description, status, created_at
                FROM support_tickets
                ORDER BY created_at DESC
                """
            )
            rows = cursor.fetchall()

    return {"tickets": rows}


@app.patch("/admin/support-tickets/{ticket_id}")
def admin_update_support_ticket(
    ticket_id: int,
    data: SupportTicketStatusUpdate,
    payload: dict = Depends(require_role("admin")),
):
    allowed = {"open", "in_progress", "resolved", "closed"}
    if data.status not in allowed:
        raise HTTPException(status_code=400, detail="Invalid ticket status")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE support_tickets
                SET status = %s
                WHERE id = %s
                RETURNING id, status
                """,
                (data.status, ticket_id),
            )
            updated = cursor.fetchone()

    if not updated:
        raise HTTPException(status_code=404, detail="Ticket not found")

    return {"message": f"Ticket #{ticket_id} updated to {updated['status']}.", "ticket": updated}


@app.get("/admin/billing")
def admin_billing_overview(payload: dict = Depends(require_role("admin"))):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT
                    COALESCE(SUM(amount) FILTER (WHERE status = 'paid'), 0) AS total_revenue,
                    COUNT(*) FILTER (WHERE status = 'paid') AS paid_count,
                    COUNT(*) AS total_payments
                FROM payments
                """
            )
            pay_stats = cursor.fetchone()

            cursor.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'active' AND expires_at > NOW()) AS active_subs,
                    COUNT(*) FILTER (WHERE status = 'cancelled') AS cancelled_subs
                FROM subscriptions
                """
            )
            sub_stats = cursor.fetchone()

            cursor.execute(
                """
                SELECT s.id, s.user_id, s.plan, s.status, s.credits_granted,
                       s.consultations_allowance, s.consultations_used,
                       s.started_at, s.expires_at,
                       u.full_name, u.email, u.organisation
                FROM subscriptions s
                JOIN users u ON u.user_id = s.user_id
                ORDER BY s.created_at DESC
                LIMIT 100
                """
            )
            subscriptions = cursor.fetchall()

            cursor.execute(
                """
                SELECT p.id, p.user_id, p.amount, p.status, p.kind, p.plan,
                       p.payment_method, p.receipt_no, p.razorpay_payment_id,
                       p.created_at, u.full_name, u.email, u.organisation
                FROM payments p
                JOIN users u ON u.user_id = p.user_id
                ORDER BY p.created_at DESC
                LIMIT 100
                """
            )
            payments = cursor.fetchall()

    return {
        "summary": {
            "total_revenue": float(pay_stats["total_revenue"] or 0),
            "paid_count": int(pay_stats["paid_count"] or 0),
            "total_payments": int(pay_stats["total_payments"] or 0),
            "active_subscriptions": int(sub_stats["active_subs"] or 0),
            "cancelled_subscriptions": int(sub_stats["cancelled_subs"] or 0),
        },
        "subscriptions": subscriptions,
        "payments": [
            {
                "id": p["id"],
                "user_id": p["user_id"],
                "full_name": p["full_name"],
                "email": p["email"],
                "organisation": p["organisation"] or "",
                "amount": float(p["amount"]) if p["amount"] is not None else 0.0,
                "status": p["status"],
                "kind": p["kind"],
                "plan": p["plan"] or "-",
                "payment_method": p["payment_method"] or "-",
                "receipt_number": p["receipt_no"] or "-",
                "razorpay_payment_id": p["razorpay_payment_id"] or "-",
                "created_at": p["created_at"].isoformat() if p["created_at"] else None,
            }
            for p in payments
        ],
    }
