from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
import threading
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
from app.email_service import (
    send_consultation_advisor_email,
    send_consultation_requested_email,
    send_consultation_reschedule_email,
    send_consultation_update_email,
    send_otp_email,
    send_profile_update_email,
    send_report_email,
    send_support_reply_email,
    send_welcome_email,
)
from app.pdf_extractor import (
    DocumentExtractionError,
    MAX_FILE_SIZE_BYTES,
    chunk_pages,
    extract_pages_from_pdf,
    extract_pages_from_txt,
    validate_file,
)
from app.payments import (
    _create_razorpay_order,
    _razorpay_keys,
    _razorpay_refund,
    active_subscription,
    consultation_price_inr,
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
    AdvisorRescheduleRequest,
    AdvisorSlotsBulkCreate,
    AdvisorSlotsBulkDelete,
    ConsultationCreateRequest,
    ConsultationRescheduleRequest,
    ConsultationResponseUpdate,
    RescheduleRespondRequest,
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
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _wants_email(prefs, key: str) -> bool:
    """Return True unless the user explicitly disabled this notification pref."""
    if not isinstance(prefs, dict):
        return True
    val = prefs.get(key)
    return True if val is None else bool(val)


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
            "notify_consultations": "Consultation updates",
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
                "SELECT full_name, email, organisation, industry, notification_prefs FROM users WHERE user_id = %s",
                (user_id,),
            )
            user_info = cursor.fetchone() or {
                "full_name": "",
                "email": "",
                "organisation": "",
                "industry": "",
                "notification_prefs": {},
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

            # Send PDF via Gmail SMTP if enabled in user prefs & configured in backend/.env
            if _wants_email(user_info.get("notification_prefs"), "notify_assessment_completed"):
                email_sent, email_status = send_report_email(
                    receiver_email=user_info.get("email") or "",
                    user_name=user_info.get("full_name") or "",
                    assessment_name=assessment_name,
                    coverage_percent=summary["coverage_percent"],
                    overall_status=summary["overall_status"],
                    pdf_bytes=pdf_bytes,
                    pdf_filename=pdf_filename,
                )
            else:
                email_sent, email_status = False, "opted_out"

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


@app.delete("/assessments/{assessment_id}")
def delete_my_assessment(
    assessment_id: int,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    role = payload.get("role")
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if role == "admin":
                cursor.execute("SELECT id, name FROM assessments WHERE id = %s", (assessment_id,))
            else:
                cursor.execute(
                    "SELECT id, name FROM assessments WHERE id = %s AND user_id = %s",
                    (assessment_id, user_id),
                )
            assessment = cursor.fetchone()
            if not assessment:
                raise HTTPException(status_code=404, detail="Assessment not found")

            for table in ("findings", "assessment_chunks", "assessment_frameworks"):
                cursor.execute(f"DELETE FROM {table} WHERE assessment_id = %s", (assessment_id,))
            cursor.execute("UPDATE consultations SET assessment_id = NULL WHERE assessment_id = %s", (assessment_id,))
            cursor.execute("DELETE FROM assessments WHERE id = %s", (assessment_id,))

    return {"message": f"Assessment '{assessment['name']}' deleted."}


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
    REGULATORY_PDF_DIR.mkdir(parents=True, exist_ok=True)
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
                       p.bar_id, p.specialization, p.experience_years, p.consultation_fee, p.is_verified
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
                "experience_years": r.get("experience_years"),
                "consultation_fee": float(r["consultation_fee"]) if r["consultation_fee"] is not None else consultation_price_inr(r.get("experience_years")),
                "is_verified": bool(r["is_verified"]),
            }
            for r in rows
        ]
    }


# ---------------------------------------------------------------------------
# Consultation slots, refunds & rescheduling helpers
# ---------------------------------------------------------------------------

SLOT_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
RESCHEDULE_FREE_WINDOW_HOURS = 48
SLOT_HOLD_TTL_MINUTES = 30


def _release_expired_holds(cursor, ttl_minutes: int = SLOT_HOLD_TTL_MINUTES) -> int:
    """Lazily cancel abandoned awaiting_payment consultations and release their held slots."""
    cursor.execute(
        """
        UPDATE consultations
        SET status = 'cancelled',
            cancelled_at = NOW(),
            cancelled_reason = 'Payment expired'
        WHERE status = 'awaiting_payment'
          AND created_at < NOW() - make_interval(mins => %s)
        RETURNING id
        """,
        (ttl_minutes,),
    )
    expired_ids = [r["id"] for r in cursor.fetchall()] if cursor.description else []
    if expired_ids:
        cursor.execute(
            """
            UPDATE advisor_slots
            SET status = 'available', consultation_id = NULL
            WHERE consultation_id = ANY(%s) AND status = 'held'
            """,
            (expired_ids,),
        )
    return len(expired_ids)


def _slot_time_label(hhmm: str) -> str:
    """'14:00' -> '2:00 PM'"""
    try:
        h, m = hhmm.split(":")
        h = int(h)
        suffix = "AM" if h < 12 else "PM"
        h12 = h % 12 or 12
        return f"{h12}:{m} {suffix}"
    except Exception:
        return hhmm or ""


def _slot_start_dt(slot_date, start_time: str, tz_name: str):
    """Combine a slot's date + 'HH:MM' in the given timezone -> aware datetime."""
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:
        tz = timezone.utc
    try:
        h, m = (start_time or "00:00").split(":")
        naive = datetime.combine(slot_date, datetime.min.time()).replace(
            hour=int(h), minute=int(m)
        )
        return naive.replace(tzinfo=tz).astimezone(timezone.utc)
    except Exception:
        return None


def _fetch_slot_for_update(cursor, slot_id: int):
    cursor.execute(
        """
        SELECT id, advisor_id, slot_date, start_time, end_time, status
        FROM advisor_slots WHERE id = %s FOR UPDATE
        """,
        (slot_id,),
    )
    return cursor.fetchone()


def _hold_slot(cursor, slot_id: int, consultation_id: int, status: str = "held") -> bool:
    """Atomically claim an available slot for a consultation."""
    cursor.execute(
        """
        UPDATE advisor_slots
        SET status = %s, consultation_id = %s
        WHERE id = %s AND status = 'available'
        """,
        (status, consultation_id, slot_id),
    )
    return cursor.rowcount == 1


def _release_consultation_slot(cursor, consultation_id: int) -> None:
    cursor.execute(
        """
        UPDATE advisor_slots
        SET status = 'available', consultation_id = NULL
        WHERE consultation_id = %s AND status IN ('held', 'booked')
        """,
        (consultation_id,),
    )


def _restore_plan_slot(cursor, user_id: int) -> bool:
    """Give back a consumed free-consult allowance slot."""
    cursor.execute(
        """
        UPDATE subscriptions
        SET consultations_used = GREATEST(consultations_used - 1, 0)
        WHERE id = (
            SELECT id FROM subscriptions
            WHERE user_id = %s AND status = 'active' AND expires_at > NOW()
            ORDER BY expires_at DESC LIMIT 1
        )
        """,
        (user_id,),
    )
    return cursor.rowcount > 0


def _user_cancel_refund_amount(consult: dict) -> float:
    """Refund policy for client-initiated cancellations:
      - awaiting_payment / requested (not yet scheduled): full paid amount
      - scheduled: full if advisor rescheduled more than once, else 50% when
        cancelling >= 48h before the meeting, else nothing.
    """
    paid = float(consult.get("paid_amount") or 0)
    if paid <= 0:
        return 0.0
    status = consult.get("status")
    if status == "awaiting_payment":
        return 0.0  # payment never completed — nothing to refund
    if status == "requested":
        return paid
    if status == "scheduled":
        if int(consult.get("advisor_reschedule_count") or 0) > 1:
            return paid
        sched = consult.get("scheduled_at")
        if sched:
            if sched.tzinfo is None:
                sched = sched.replace(tzinfo=timezone.utc)
            hours_left = (sched - datetime.now(timezone.utc)).total_seconds() / 3600
            if hours_left >= RESCHEDULE_FREE_WINDOW_HOURS:
                return round(paid * 0.5, 2)
        return 0.0
    return 0.0


def _advisor_cancel_refund_amount(consult: dict) -> float:
    """Advisor/admin cancellations always refund the full paid amount."""
    return float(consult.get("paid_amount") or 0)


def _apply_consultation_cancel(
    cursor,
    consult: dict,
    refund_amount: float,
    reason: str,
) -> dict:
    """Mark a consultation cancelled, refund money, release the slot and
    restore a consumed plan slot for free consults. Returns outcome flags."""
    cursor.execute(
        """
        UPDATE consultations
        SET status = 'cancelled', cancelled_at = NOW(),
            cancelled_reason = %s, refund_amount = %s
        WHERE id = %s
        RETURNING id, status
        """,
        (reason, refund_amount if refund_amount > 0 else None, consult["id"]),
    )

    refund_issued = False
    payment_id = consult.get("payment_id")
    if payment_id and refund_amount > 0:
        cursor.execute(
            "SELECT razorpay_payment_id, status FROM payments WHERE id = %s",
            (payment_id,),
        )
        pay = cursor.fetchone() or {}
        if pay.get("status") == "paid" and pay.get("razorpay_payment_id"):
            amount_paise = int(round(refund_amount * 100))
            if _razorpay_refund(pay["razorpay_payment_id"], amount_paise):
                cursor.execute(
                    "UPDATE payments SET status = 'refunded' WHERE id = %s",
                    (payment_id,),
                )
                refund_issued = True

    _release_consultation_slot(cursor, consult["id"])

    slot_restored = False
    fee_amount = float(consult.get("fee_amount") or 0)
    if payment_id is None and fee_amount > 0:
        slot_restored = _restore_plan_slot(cursor, consult["user_id"])

    return {"refund_issued": refund_issued, "slot_restored": slot_restored}


def _consultation_email_context(cursor, consultation_id: int) -> dict:
    cursor.execute(
        """
        SELECT u.email, u.full_name, u.notification_prefs, a.name AS assessment_name
        FROM consultations c
        JOIN users u ON u.user_id = c.user_id
        LEFT JOIN assessments a ON a.id = c.assessment_id
        WHERE c.id = %s
        """,
        (consultation_id,),
    )
    return cursor.fetchone() or {}


def _apply_reschedule(
    cursor,
    consult: dict,
    new_slot: Optional[dict],
    new_dt,
    new_time_slot: str,
    new_tz: str,
    by_advisor: bool = False,
) -> None:
    """Move a scheduled consultation to a new slot/time. Releases the old
    advisor slot and occupies the new one."""
    cursor.execute(
        """
        UPDATE advisor_slots
        SET status = 'available', consultation_id = NULL
        WHERE consultation_id = %s AND status IN ('held', 'booked')
        """,
        (consult["id"],),
    )
    new_slot_id = new_slot["id"] if new_slot else None
    if new_slot_id:
        cursor.execute(
            "UPDATE advisor_slots SET status = 'booked', consultation_id = %s WHERE id = %s",
            (consult["id"], new_slot_id),
        )
    count_col = "advisor_reschedule_count" if by_advisor else "reschedule_count"
    cursor.execute(
        f"""
        UPDATE consultations
        SET scheduled_at = COALESCE(%s, scheduled_at),
            time_slot = COALESCE(%s, time_slot),
            timezone = COALESCE(%s, timezone),
            slot_id = COALESCE(%s, slot_id),
            {count_col} = {count_col} + 1,
            pending_slot_id = NULL, pending_scheduled_at = NULL,
            pending_time_slot = NULL, pending_timezone = NULL,
            reschedule_requested_by = NULL,
            responded_at = COALESCE(responded_at, NOW())
        WHERE id = %s
        """,
        (new_dt, new_time_slot or None, new_tz or None, new_slot_id, consult["id"]),
    )


@app.post("/consultations")
def create_consultation(
    data: ConsultationCreateRequest,
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    if not data.slot_id:
        raise HTTPException(status_code=400, detail="Please select an available advisor time slot to book a consultation.")

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            _release_expired_holds(cursor)
            slot_row = _fetch_slot_for_update(cursor, data.slot_id)
            if not slot_row:
                raise HTTPException(status_code=404, detail="Selected time slot not found")
            if data.advisor_id and int(slot_row["advisor_id"]) != int(data.advisor_id):
                raise HTTPException(status_code=400, detail="This slot does not belong to the selected advisor.")
            if slot_row["status"] != "available":
                raise HTTPException(
                    status_code=409,
                    detail="This slot was just booked. Please pick another time.",
                )

            data.advisor_id = int(slot_row["advisor_id"])
            tz_name = data.timezone or "Asia/Kolkata"
            scheduled_at = _slot_start_dt(slot_row["slot_date"], slot_row["start_time"], tz_name)
            if not scheduled_at:
                raise HTTPException(status_code=400, detail="Could not read the selected slot time.")
            data.time_slot = _slot_time_label(slot_row["start_time"])
            data.preferred_date = slot_row["slot_date"].isoformat()

            cursor.execute(
                """
                SELECT p.experience_years, p.is_verified, u.full_name, u.email
                FROM legal_advisor_profiles p
                JOIN users u ON u.user_id = p.user_id
                WHERE p.user_id = %s
                """,
                (data.advisor_id,),
            )
            adv = cursor.fetchone()
            if not adv:
                raise HTTPException(status_code=404, detail="Selected legal advisor not found")
            if not adv["is_verified"]:
                raise HTTPException(status_code=400, detail="This advisor is not yet verified and cannot take consultations.")
            fee_amount = consultation_price_inr(adv.get("experience_years"))
            advisor_name = adv["full_name"] or ""
            advisor_email = adv["email"] or ""

            # Hybrid model: lock active subscription row before consuming free allowance
            cursor.execute(
                """
                SELECT * FROM subscriptions
                WHERE user_id = %s AND status = 'active' AND expires_at > NOW()
                ORDER BY expires_at DESC
                LIMIT 1
                FOR UPDATE
                """,
                (user_id,),
            )
            sub = cursor.fetchone()
            allowance = int(sub.get("consultations_allowance") or 0) if sub else 0
            used = int(sub.get("consultations_used") or 0) if sub else 0
            fee = float(fee_amount)
            has_sub_free = bool(sub and used < allowance)

            is_first_free = False
            if not has_sub_free:
                cursor.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM consultations
                    WHERE user_id = %s AND status <> 'cancelled'
                    """,
                    (user_id,),
                )
                prior_cnt = int((cursor.fetchone() or {}).get("cnt") or 0)
                is_first_free = prior_cnt == 0

            is_free = has_sub_free or is_first_free

            if has_sub_free and fee > 0:
                cursor.execute(
                    "UPDATE subscriptions SET consultations_used = consultations_used + 1 WHERE id = %s",
                    (sub["id"],),
                )

            cursor.execute(
                """
                SELECT full_name, email, notification_prefs FROM users WHERE user_id = %s
                """,
                (user_id,),
            )
            client = cursor.fetchone() or {}

            assessment_name = "General query"
            if data.assessment_id:
                cursor.execute(
                    "SELECT name FROM assessments WHERE id = %s AND user_id = %s",
                    (data.assessment_id, user_id),
                )
                a_row = cursor.fetchone()
                if a_row:
                    assessment_name = a_row["name"]

            if is_free:
                cursor.execute(
                    """
                    INSERT INTO consultations
                        (user_id, advisor_id, assessment_id, findings_id, query,
                         scheduled_at, timezone, time_slot, fee_amount, paid_amount,
                         slot_id, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 0, %s, 'requested')
                    RETURNING id, status, fee_amount, paid_amount, created_at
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
                        data.slot_id,
                    ),
                )
                row = cursor.fetchone()
                if data.slot_id and not _hold_slot(cursor, data.slot_id, row["id"], "held"):
                    raise HTTPException(status_code=409, detail="This slot was just booked. Please pick another time.")
            else:
                # Paid consultation: park the request as 'awaiting_payment' and
                # open a Razorpay order. The consultation only becomes 'requested'
                # after /payments/verify (or the webhook) confirms payment.
                cursor.execute(
                    """
                    INSERT INTO payments (user_id, amount, status, kind, assessment_id)
                    VALUES (%s, %s, 'pending', 'consultation', %s)
                    RETURNING id
                    """,
                    (user_id, fee, data.assessment_id),
                )
                payment_row = cursor.fetchone()

                receipt = f"drishti_consult_{user_id}_{int(datetime.now(timezone.utc).timestamp())}"
                order = _create_razorpay_order(
                    int(round(fee * 100)),
                    receipt,
                    {
                        "user_id": str(user_id),
                        "product": "legal_consultation",
                        "payment_id": str(payment_row["id"]),
                    },
                )
                cursor.execute(
                    "UPDATE payments SET razorpay_order_id = %s WHERE id = %s",
                    (order["id"], payment_row["id"]),
                )

                cursor.execute(
                    """
                    INSERT INTO consultations
                        (user_id, advisor_id, assessment_id, findings_id, query,
                         scheduled_at, timezone, time_slot, fee_amount, paid_amount,
                         payment_id, slot_id, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'awaiting_payment')
                    RETURNING id, status, fee_amount, paid_amount, created_at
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
                        fee,
                        payment_row["id"],
                        data.slot_id,
                    ),
                )
                row = cursor.fetchone()
                if data.slot_id and not _hold_slot(cursor, data.slot_id, row["id"], "held"):
                    raise HTTPException(status_code=409, detail="This slot was just booked. Please pick another time.")
                key_id, _ = _razorpay_keys()
                return {
                    "message": "Payment required to confirm this consultation.",
                    "payment_required": True,
                    "consultation_id": row["id"],
                    "status": row["status"],
                    "order_id": order["id"],
                    "key_id": key_id,
                    "amount": order["amount"],
                    "currency": order["currency"],
                    "fee_amount": fee,
                }

    # Notification emails in background threads — never block the request.
    def _notify():
        try:
            if _wants_email(client.get("notification_prefs"), "notify_consultations"):
                send_consultation_requested_email(
                    client.get("email") or "",
                    client.get("full_name") or "",
                    assessment_name,
                    advisor_name,
                    scheduled_at=data.preferred_date or "",
                    time_slot=data.time_slot or "",
                )
            send_consultation_advisor_email(
                advisor_email,
                advisor_name,
                client.get("full_name") or "A DRISHTI client",
                assessment_name,
                data.query.strip(),
            )
        except Exception as exc:
            logger.warning("Consultation notification emails failed: %s", exc)

    threading.Thread(target=_notify, daemon=True).start()

    return {
        "message": "Consultation requested successfully",
        "consultation_id": row["id"],
        "status": row["status"],
        "fee_amount": float(row["fee_amount"]) if row["fee_amount"] is not None else None,
        "paid_amount": float(row["paid_amount"]) if row.get("paid_amount") is not None else 0.0,
        "created_at": row["created_at"].isoformat(),
    }


@app.get("/consultations")
def list_my_consultations(payload: dict = Depends(get_current_payload)):
    user_id = int(payload.get("sub"))

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            _release_expired_holds(cursor)
            cursor.execute(
                """
                SELECT c.id, c.advisor_id, c.assessment_id, c.query, c.scheduled_at,
                       c.timezone, c.time_slot, c.fee_amount, c.paid_amount, c.status,
                       c.advisor_response, c.citations, c.meeting_link, c.cancelled_reason,
                       c.responded_at, c.completed_at, c.cancelled_at, c.created_at,
                       c.slot_id, c.reschedule_count, c.advisor_reschedule_count, c.refund_amount,
                       c.pending_scheduled_at, c.pending_time_slot,
                       c.pending_timezone, c.reschedule_requested_by,
                       u.full_name AS advisor_name,
                       p.razorpay_order_id AS payment_order_id,
                       p.amount AS payment_amount,
                       rp.razorpay_order_id AS reschedule_order_id,
                       rp.amount AS reschedule_amount,
                       rp.status AS reschedule_payment_status,
                       a.name AS assessment_name
                FROM consultations c
                LEFT JOIN users u ON u.user_id = c.advisor_id
                LEFT JOIN payments p ON p.id = c.payment_id
                LEFT JOIN payments rp ON rp.id = c.reschedule_fee_payment_id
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
                "paid_amount": float(r["paid_amount"]) if r["paid_amount"] is not None else 0.0,
                "status": r["status"],
                "advisor_response": r["advisor_response"] or "",
                "citations": r.get("citations") or "",
                "meeting_link": r["meeting_link"] or "",
                "cancelled_reason": r["cancelled_reason"] or "",
                "payment_order_id": r["payment_order_id"] if r["status"] == "awaiting_payment" else None,
                "payment_amount": float(r["payment_amount"]) if r["payment_amount"] is not None else None,
                "slot_id": r["slot_id"],
                "reschedule_count": int(r["reschedule_count"] or 0),
                "advisor_reschedule_count": int(r.get("advisor_reschedule_count") or 0),
                "refund_amount": float(r["refund_amount"]) if r["refund_amount"] is not None else None,
                "pending_reschedule": (
                    {
                        "scheduled_at": r["pending_scheduled_at"].isoformat() if r["pending_scheduled_at"] else None,
                        "time_slot": r["pending_time_slot"] or "",
                        "timezone": r["pending_timezone"] or "Asia/Kolkata",
                        "requested_by": r["reschedule_requested_by"] or "",
                    }
                    if r["pending_scheduled_at"] or r["pending_time_slot"]
                    else None
                ),
                "reschedule_payment": (
                    {
                        "order_id": r["reschedule_order_id"],
                        "amount": float(r["reschedule_amount"]) if r["reschedule_amount"] is not None else None,
                        "status": r["reschedule_payment_status"],
                    }
                    if r["reschedule_order_id"] else None
                ),
                "responded_at": r["responded_at"].isoformat() if r["responded_at"] else None,
                "completed_at": r["completed_at"].isoformat() if r["completed_at"] else None,
                "cancelled_at": r["cancelled_at"].isoformat() if r["cancelled_at"] else None,
                "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            }
            for r in rows
        ]
    }


@app.get("/consultations/{consultation_id}")
def get_my_consultation(consultation_id: int, payload: dict = Depends(get_current_payload)):
    """Owner-facing consultation detail — powers the legal report page."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT c.*, u.full_name AS advisor_name, u.email AS advisor_email,
                       p.bar_id, p.specialization,
                       cu.organisation AS client_org, cu.full_name AS client_name,
                       a.name AS assessment_name, a.coverage_percent, a.overall_status
                FROM consultations c
                LEFT JOIN users u ON u.user_id = c.advisor_id
                LEFT JOIN legal_advisor_profiles p ON p.user_id = c.advisor_id
                LEFT JOIN users cu ON cu.user_id = c.user_id
                LEFT JOIN assessments a ON a.id = c.assessment_id
                WHERE c.id = %s AND c.user_id = %s
                """,
                (consultation_id, user_id),
            )
            r = cursor.fetchone()
    if not r:
        raise HTTPException(status_code=404, detail="Consultation not found")

    return {
        "id": r["id"],
        "status": r["status"],
        "query": r["query"] or "",
        "assessment_id": r["assessment_id"],
        "assessment_name": r["assessment_name"] or "General Compliance Query",
        "coverage_percent": r["coverage_percent"],
        "overall_status": r["overall_status"] or "",
        "advisor_name": r["advisor_name"] or "Assigned Advisor",
        "advisor_email": r["advisor_email"] or "",
        "advisor_bar_id": r["bar_id"] or "",
        "advisor_specialization": r["specialization"] or "",
        "client_name": r["client_name"] or "",
        "client_org": r["client_org"] or "",
        "scheduled_at": r["scheduled_at"].isoformat() if r["scheduled_at"] else None,
        "timezone": r["timezone"] or "Asia/Kolkata",
        "time_slot": r["time_slot"] or "",
        "meeting_link": r["meeting_link"] or "",
        "fee_amount": float(r["fee_amount"]) if r["fee_amount"] is not None else None,
        "paid_amount": float(r["paid_amount"]) if r["paid_amount"] is not None else 0.0,
        "advisor_response": r["advisor_response"] or "",
        "citations": r.get("citations") or "",
        "cancelled_reason": r["cancelled_reason"] or "",
        "slot_id": r["slot_id"],
        "reschedule_count": int(r["reschedule_count"] or 0),
        "advisor_reschedule_count": int(r.get("advisor_reschedule_count") or 0),
        "refund_amount": float(r["refund_amount"]) if r["refund_amount"] is not None else None,
        "pending_reschedule": (
            {
                "scheduled_at": r["pending_scheduled_at"].isoformat() if r["pending_scheduled_at"] else None,
                "time_slot": r["pending_time_slot"] or "",
                "timezone": r["pending_timezone"] or "Asia/Kolkata",
                "requested_by": r["reschedule_requested_by"] or "",
            }
            if r["pending_scheduled_at"] or r["pending_time_slot"]
            else None
        ),
        "created_at": r["created_at"].isoformat() if r["created_at"] else None,
        "completed_at": r["completed_at"].isoformat() if r["completed_at"] else None,
    }


def _consultation_payment_checkout(cursor, consultation_id: int, user_id: int) -> dict:
    """Return Razorpay checkout params for an awaiting_payment consultation,
    creating a fresh order if the stored one is missing."""
    cursor.execute(
        """
        SELECT c.id, c.fee_amount, c.paid_amount, c.status,
               p.id AS payment_id, p.razorpay_order_id, p.amount, p.status AS payment_status
        FROM consultations c
        JOIN payments p ON p.id = c.payment_id
        WHERE c.id = %s AND c.user_id = %s
        """,
        (consultation_id, user_id),
    )
    row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Consultation not found")
    if row["status"] != "awaiting_payment":
        raise HTTPException(status_code=400, detail="This consultation does not require payment.")
    if row["payment_status"] == "paid":
        # Payment landed but activation didn't — fulfil it now.
        from app.payments import _activate_consultation_payment, _dispatch_consultation_paid_emails, _dispatch_consultation_refund_email
        payment_row = {"id": row["payment_id"], "amount": row["amount"]}
        ctx = _activate_consultation_payment(cursor, payment_row)
        if ctx:
            if ctx.get("refunded"):
                _dispatch_consultation_refund_email(ctx)
            else:
                _dispatch_consultation_paid_emails(ctx)
        return {"already_paid": True, "consultation_id": consultation_id}

    order_id = row["razorpay_order_id"]
    amount_paise = int(round(float(row["amount"] or row["paid_amount"] or 0) * 100))
    if not order_id:
        receipt = f"drishti_consult_{user_id}_{consultation_id}_{int(datetime.now(timezone.utc).timestamp())}"
        order = _create_razorpay_order(
            amount_paise, receipt,
            {"user_id": str(user_id), "product": "legal_consultation",
             "payment_id": str(row["payment_id"]), "consultation_id": str(consultation_id)},
        )
        order_id = order["id"]
        cursor.execute(
            "UPDATE payments SET razorpay_order_id = %s WHERE id = %s",
            (order_id, row["payment_id"]),
        )

    key_id, _ = _razorpay_keys()
    return {
        "consultation_id": consultation_id,
        "order_id": order_id,
        "key_id": key_id,
        "amount": amount_paise,
        "currency": "INR",
        "fee_amount": float(row["fee_amount"]) if row["fee_amount"] is not None else None,
    }


@app.post("/consultations/{consultation_id}/resume-payment")
def resume_consultation_payment(consultation_id: int, payload: dict = Depends(get_current_payload)):
    """Re-open Razorpay checkout for a consultation whose payment is pending."""
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            _release_expired_holds(cursor)
            result = _consultation_payment_checkout(cursor, consultation_id, user_id)
    if result.get("already_paid"):
        return {"message": "Payment already received — consultation confirmed.", "already_paid": True}
    return result


@app.post("/consultations/{consultation_id}/cancel")
def cancel_my_consultation(
    consultation_id: int,
    payload: dict = Depends(get_current_payload),
):
    """User cancels their own consultation.
    Refund policy: awaiting_payment/requested -> full refund of any payment;
    scheduled -> full refund if the advisor rescheduled more than once, else
    50% when cancelling >= 48h before the meeting, otherwise no refund.
    Cancellation is always allowed before the consultation completes."""
    user_id = int(payload.get("sub"))

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, status, user_id, advisor_id, assessment_id, payment_id,
                       fee_amount, paid_amount, scheduled_at, reschedule_count,
                       advisor_reschedule_count
                FROM consultations WHERE id = %s
                """,
                (consultation_id,),
            )
            consult = cursor.fetchone()
            if not consult or int(consult["user_id"]) != user_id:
                raise HTTPException(status_code=404, detail="Consultation not found")
            if consult["status"] in ("completed", "cancelled"):
                raise HTTPException(status_code=400, detail="This consultation can no longer be cancelled.")

            refund_amount = _user_cancel_refund_amount(consult)
            outcome = _apply_consultation_cancel(
                cursor, consult, refund_amount, "Cancelled by client"
            )
            ctx = _consultation_email_context(cursor, consultation_id)

    refund_issued = outcome["refund_issued"]
    slot_restored = outcome["slot_restored"]

    def _notify():
        try:
            if not _wants_email(ctx.get("notification_prefs"), "notify_consultations"):
                return
            note = "Your consultation was cancelled."
            if refund_issued:
                note += f" ₹{refund_amount:,.2f} is being refunded to your original payment method."
            elif refund_amount > 0:
                note += " The refund could not be processed automatically — our team will action it shortly."
            elif consult["status"] == "scheduled":
                note += " As the meeting was less than 48 hours away, no refund applies."
            send_consultation_update_email(
                ctx.get("email") or "",
                ctx.get("full_name") or "",
                ctx.get("assessment_name") or "General query",
                "cancelled",
                advisor_response=note,
            )
        except Exception as exc:
            logger.warning("Consultation-cancel email failed: %s", exc)

    threading.Thread(target=_notify, daemon=True).start()

    return {
        "message": "Consultation cancelled.",
        "consultation_id": consultation_id,
        "status": "cancelled",
        "refund_amount": refund_amount,
        "refund_issued": refund_issued,
        "slot_restored": slot_restored,
    }


# ---------------------------------------------------------------------------
# Advisor availability slots
# ---------------------------------------------------------------------------

def _month_bounds(month: Optional[str], tz_name: str = "Asia/Kolkata"):
    """'YYYY-MM' -> (start_date, end_date_exclusive). Defaults to current month in tz_name."""
    try:
        tz = ZoneInfo(tz_name or "Asia/Kolkata")
    except Exception:
        tz = timezone.utc
    now_local = datetime.now(tz).date()
    try:
        start = datetime.strptime(month, "%Y-%m").date().replace(day=1) if month else now_local.replace(day=1)
    except ValueError:
        start = now_local.replace(day=1)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end


def _is_slot_in_future(slot_date, start_time: str, tz_name: str = "Asia/Kolkata") -> bool:
    """Return True if the slot's start datetime is strictly in the future (real-time)."""
    dt_utc = _slot_start_dt(slot_date, start_time, tz_name or "Asia/Kolkata")
    if not dt_utc:
        return False
    return dt_utc > datetime.now(timezone.utc)


@app.get("/advisors/{advisor_id}/slots")
def list_advisor_bookable_slots(
    advisor_id: int,
    month: Optional[str] = None,
    tz: Optional[str] = "Asia/Kolkata",
    payload: dict = Depends(get_current_payload),
):
    """Real-time available future bookable slots for an advisor in a given month (YYYY-MM)."""
    tz_name = (tz or "Asia/Kolkata").strip() or "Asia/Kolkata"
    start, end = _month_bounds(month, tz_name)
    now_utc = datetime.now(timezone.utc)
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            _release_expired_holds(cursor)
            cursor.execute(
                """
                SELECT id, slot_date, start_time, end_time
                FROM advisor_slots
                WHERE advisor_id = %s AND status = 'available'
                  AND slot_date >= %s AND slot_date < %s
                ORDER BY slot_date, start_time
                """,
                (advisor_id, start, end),
            )
            rows = cursor.fetchall()
    slots = []
    for r in rows:
        dt_utc = _slot_start_dt(r["slot_date"], r["start_time"], tz_name)
        if not dt_utc or dt_utc <= now_utc:
            continue
        slots.append({
            "id": r["id"],
            "date": r["slot_date"].isoformat(),
            "start_time": r["start_time"],
            "end_time": r["end_time"],
            "label": _slot_time_label(r["start_time"]),
            "end_label": _slot_time_label(r["end_time"]),
            "starts_at_utc": dt_utc.isoformat(),
        })
    return {
        "timezone": tz_name,
        "server_time_utc": now_utc.isoformat(),
        "slots": slots,
    }


@app.get("/legal/advisor-slots")
def list_my_advisor_slots(
    month: Optional[str] = None,
    tz: Optional[str] = "Asia/Kolkata",
    payload: dict = Depends(require_role("legal_advisor", "admin")),
):
    """Advisor's own slots (all statuses) with real-time is_past flag."""
    advisor_id = int(payload.get("sub"))
    tz_name = (tz or "Asia/Kolkata").strip() or "Asia/Kolkata"
    start, end = _month_bounds(month, tz_name)
    now_utc = datetime.now(timezone.utc)
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            _release_expired_holds(cursor)
            cursor.execute(
                """
                SELECT id, slot_date, start_time, end_time, status, consultation_id
                FROM advisor_slots
                WHERE advisor_id = %s AND slot_date >= %s AND slot_date < %s
                ORDER BY slot_date, start_time
                """,
                (advisor_id, start, end),
            )
            rows = cursor.fetchall()
    slots = []
    for r in rows:
        dt_utc = _slot_start_dt(r["slot_date"], r["start_time"], tz_name)
        slots.append({
            "id": r["id"],
            "date": r["slot_date"].isoformat(),
            "start_time": r["start_time"],
            "end_time": r["end_time"],
            "status": r["status"],
            "consultation_id": r["consultation_id"],
            "label": _slot_time_label(r["start_time"]),
            "end_label": _slot_time_label(r["end_time"]),
            "is_past": (not dt_utc) or dt_utc <= now_utc,
        })
    return {
        "timezone": tz_name,
        "server_time_utc": now_utc.isoformat(),
        "slots": slots,
    }


@app.post("/legal/advisor-slots")
def create_advisor_slots(
    data: AdvisorSlotsBulkCreate,
    payload: dict = Depends(require_role("legal_advisor", "admin")),
):
    """Advisor publishes one or many bookable slots. Past times (real-time) and
    existing (date, start_time) pairs are skipped automatically."""
    advisor_id = int(payload.get("sub"))
    tz_name = (data.timezone or "Asia/Kolkata").strip() or "Asia/Kolkata"
    now_utc = datetime.now(timezone.utc)
    added = 0
    skipped_past = 0
    skipped_existing = 0
    skipped_invalid = 0

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            for s in data.slots[:500]:
                try:
                    slot_date = datetime.strptime(s.slot_date, "%Y-%m-%d").date()
                except ValueError:
                    skipped_invalid += 1
                    continue
                if not (SLOT_TIME_RE.match(s.start_time or "") and SLOT_TIME_RE.match(s.end_time or "")):
                    skipped_invalid += 1
                    continue
                if s.end_time <= s.start_time:
                    skipped_invalid += 1
                    continue
                dt_utc = _slot_start_dt(slot_date, s.start_time, tz_name)
                if not dt_utc or dt_utc <= now_utc:
                    skipped_past += 1
                    continue
                cursor.execute(
                    """
                    INSERT INTO advisor_slots (advisor_id, slot_date, start_time, end_time)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (advisor_id, slot_date, start_time) DO NOTHING
                    """,
                    (advisor_id, slot_date, s.start_time, s.end_time),
                )
                if cursor.rowcount:
                    added += 1
                else:
                    skipped_existing += 1

    notes = []
    if skipped_existing:
        notes.append(f"{skipped_existing} already published")
    if skipped_past:
        notes.append(f"{skipped_past} in the past")
    if skipped_invalid:
        notes.append(f"{skipped_invalid} invalid")
    suffix = f" ({', '.join(notes)} skipped)" if notes else ""
    return {
        "message": f"{added} slot(s) published{suffix}.",
        "added": added,
        "skipped": skipped_past + skipped_existing + skipped_invalid,
        "skipped_past": skipped_past,
        "skipped_existing": skipped_existing,
    }


@app.post("/legal/advisor-slots/delete-bulk")
def delete_advisor_slots_bulk(
    data: AdvisorSlotsBulkDelete,
    payload: dict = Depends(require_role("legal_advisor", "admin")),
):
    """Remove multiple unbooked ('available') slots in one request."""
    advisor_id = int(payload.get("sub"))
    ids = [int(i) for i in (data.slot_ids or [])[:500]]
    if not ids:
        return {"message": "No slots selected.", "removed": 0}
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                DELETE FROM advisor_slots
                WHERE advisor_id = %s
                  AND status = 'available'
                  AND id = ANY(%s)
                """,
                (advisor_id, ids),
            )
            removed = cursor.rowcount or 0
    return {"message": f"{removed} available slot(s) removed.", "removed": removed}


@app.delete("/legal/advisor-slots/{slot_id}")
def delete_advisor_slot(slot_id: int, payload: dict = Depends(require_role("legal_advisor", "admin"))):
    """Remove an available slot. Booked/held slots cannot be deleted."""
    advisor_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT id, status FROM advisor_slots WHERE id = %s AND advisor_id = %s",
                (slot_id, advisor_id),
            )
            slot = cursor.fetchone()
            if not slot:
                raise HTTPException(status_code=404, detail="Slot not found")
            if slot["status"] != "available":
                raise HTTPException(status_code=400, detail="This slot is booked and cannot be removed.")
            cursor.execute("DELETE FROM advisor_slots WHERE id = %s", (slot_id,))
    return {"message": "Slot removed."}


# ---------------------------------------------------------------------------
# Rescheduling
# ---------------------------------------------------------------------------

def _resolve_reschedule_target(cursor, consult: dict, slot_id: Optional[int]):
    """Validate a reschedule target slot for the consultation's advisor.
    Returns (slot_row, scheduled_at_utc, time_slot_label, tz_name)."""
    if not slot_id:
        raise HTTPException(status_code=400, detail="Please choose an available slot to reschedule to.")
    slot = _fetch_slot_for_update(cursor, slot_id)
    if not slot:
        raise HTTPException(status_code=404, detail="Selected time slot not found")
    if consult.get("advisor_id") and int(slot["advisor_id"]) != int(consult["advisor_id"]):
        raise HTTPException(status_code=400, detail="This slot does not belong to the consultation's advisor.")
    if slot["status"] != "available":
        raise HTTPException(status_code=409, detail="This slot is no longer available. Please pick another.")
    tz_name = consult.get("timezone") or "Asia/Kolkata"
    new_dt = _slot_start_dt(slot["slot_date"], slot["start_time"], tz_name)
    if not new_dt:
        raise HTTPException(status_code=400, detail="Could not read the selected slot time.")
    return slot, new_dt, _slot_time_label(slot["start_time"]), tz_name


@app.post("/consultations/{consultation_id}/reschedule")
def reschedule_my_consultation(
    consultation_id: int,
    data: ConsultationRescheduleRequest,
    payload: dict = Depends(get_current_payload),
):
    """User reschedules a scheduled consultation.
    One free reschedule is allowed >= 48h before the meeting; after that,
    cancel the consultation and book a new slot."""
    user_id = int(payload.get("sub"))

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            _release_expired_holds(cursor)
            cursor.execute(
                """
                SELECT id, status, user_id, advisor_id, assessment_id, slot_id,
                       scheduled_at, timezone, time_slot, fee_amount, paid_amount,
                       reschedule_count, pending_scheduled_at
                FROM consultations WHERE id = %s
                """,
                (consultation_id,),
            )
            consult = cursor.fetchone()
            if not consult or int(consult["user_id"]) != user_id:
                raise HTTPException(status_code=404, detail="Consultation not found")
            if consult["status"] != "scheduled":
                raise HTTPException(status_code=400, detail="Only scheduled consultations can be rescheduled.")
            if consult.get("pending_scheduled_at"):
                raise HTTPException(status_code=400, detail="A reschedule is already pending. Accept or decline it first.")

            sched = consult.get("scheduled_at")
            if sched and sched.tzinfo is None:
                sched = sched.replace(tzinfo=timezone.utc)
            hours_left = ((sched - datetime.now(timezone.utc)).total_seconds() / 3600) if sched else 0
            if int(consult.get("reschedule_count") or 0) >= 1:
                raise HTTPException(
                    status_code=400,
                    detail="You have already used your 1 free reschedule. Please cancel and book a new slot instead.",
                )
            if hours_left < RESCHEDULE_FREE_WINDOW_HOURS:
                raise HTTPException(
                    status_code=400,
                    detail="Free rescheduling is only available at least 48 hours before the meeting. Please cancel and book a new slot instead.",
                )

            slot, new_dt, new_label, new_tz = _resolve_reschedule_target(cursor, consult, data.slot_id)
            _apply_reschedule(cursor, consult, slot, new_dt, new_label, new_tz, by_advisor=False)
            ctx = _consultation_email_context(cursor, consultation_id)
            cursor.execute("SELECT full_name FROM users WHERE user_id = %s", (consult.get("advisor_id") or 0,))
            adv = cursor.fetchone() or {}
            advisor_name = adv.get("full_name") or ""
            sched_str = new_dt.strftime("%d %b %Y, %H:%M UTC")

            def _notify():
                try:
                    if not _wants_email(ctx.get("notification_prefs"), "notify_consultations"):
                        return
                    send_consultation_update_email(
                        ctx.get("email") or "", ctx.get("full_name") or "",
                        ctx.get("assessment_name") or "General query", "scheduled",
                        advisor_name=advisor_name,
                        scheduled_at=sched_str, time_slot=new_label,
                        advisor_response="Your consultation was rescheduled to the new time shown above.",
                    )
                except Exception as exc:
                    logger.warning("Reschedule email failed: %s", exc)
            threading.Thread(target=_notify, daemon=True).start()

            return {
                "message": "Consultation rescheduled.",
                "consultation_id": consultation_id,
                "scheduled_at": new_dt.isoformat(),
                "time_slot": new_label,
                "free": True,
            }


@app.post("/consultations/{consultation_id}/reschedule-respond")
def respond_to_reschedule(
    consultation_id: int,
    data: RescheduleRespondRequest,
    payload: dict = Depends(get_current_payload),
):
    """User accepts or declines an advisor-proposed reschedule.
    Accepting applies the pending slot; declining cancels the consultation
    with a full refund (advisor-initiated cancellation)."""
    user_id = int(payload.get("sub"))

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, status, user_id, advisor_id, assessment_id, slot_id,
                       scheduled_at, timezone, time_slot, fee_amount, paid_amount,
                       reschedule_count, pending_slot_id, pending_scheduled_at,
                       pending_time_slot, pending_timezone, reschedule_requested_by
                FROM consultations WHERE id = %s
                """,
                (consultation_id,),
            )
            consult = cursor.fetchone()
            if not consult or int(consult["user_id"]) != user_id:
                raise HTTPException(status_code=404, detail="Consultation not found")
            if consult["status"] != "scheduled" or consult.get("reschedule_requested_by") != "advisor":
                raise HTTPException(status_code=400, detail="No advisor reschedule is pending for this consultation.")

            if data.accept:
                slot = None
                new_dt = consult.get("pending_scheduled_at")
                new_label = consult.get("pending_time_slot") or ""
                new_tz = consult.get("pending_timezone") or consult.get("timezone") or "Asia/Kolkata"
                if consult.get("pending_slot_id"):
                    slot = _fetch_slot_for_update(cursor, consult["pending_slot_id"])
                    if not slot or slot["status"] != "available":
                        raise HTTPException(status_code=409, detail="The proposed slot is no longer available. Please ask the advisor to propose another time.")
                _apply_reschedule(cursor, consult, slot, new_dt, new_label, new_tz, by_advisor=True)
                ctx = _consultation_email_context(cursor, consultation_id)
                sched_str = new_dt.strftime("%d %b %Y, %H:%M UTC") if new_dt else ""

                def _notify():
                    try:
                        if not _wants_email(ctx.get("notification_prefs"), "notify_consultations"):
                            return
                        send_consultation_update_email(
                            ctx.get("email") or "", ctx.get("full_name") or "",
                            ctx.get("assessment_name") or "General query", "scheduled",
                            scheduled_at=sched_str, time_slot=new_label,
                            advisor_response="You accepted the advisor's proposed new time — the consultation is rescheduled.",
                        )
                    except Exception as exc:
                        logger.warning("Reschedule-accept email failed: %s", exc)
                threading.Thread(target=_notify, daemon=True).start()

                return {
                    "message": "Reschedule accepted — consultation moved to the new time.",
                    "consultation_id": consultation_id,
                    "scheduled_at": new_dt.isoformat() if new_dt else None,
                    "time_slot": new_label,
                }

            # Declined -> advisor-initiated cancellation -> full refund.
            refund_amount = _advisor_cancel_refund_amount(consult)
            outcome = _apply_consultation_cancel(
                cursor, consult, refund_amount, "Reschedule declined by client"
            )
            ctx = _consultation_email_context(cursor, consultation_id)

    def _notify_decline():
        try:
            if not _wants_email(ctx.get("notification_prefs"), "notify_consultations"):
                return
            note = "You declined the advisor's proposed new time, so the consultation was cancelled."
            if outcome["refund_issued"]:
                note += f" ₹{refund_amount:,.2f} is being refunded to your original payment method."
            send_consultation_update_email(
                ctx.get("email") or "", ctx.get("full_name") or "",
                ctx.get("assessment_name") or "General query", "cancelled",
                advisor_response=note,
            )
        except Exception as exc:
            logger.warning("Reschedule-decline email failed: %s", exc)
    threading.Thread(target=_notify_decline, daemon=True).start()

    return {
        "message": "Reschedule declined — consultation cancelled with a full refund.",
        "consultation_id": consultation_id,
        "status": "cancelled",
        "refund_amount": refund_amount,
        "refund_issued": outcome["refund_issued"],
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
            _release_expired_holds(cursor)
            if role == "admin":
                where_clause = ""
                params = ()
            else:
                # Advisors see their own queue plus unassigned requests; unpaid
                # ('awaiting_payment') consults are hidden until payment clears.
                where_clause = (
                    "WHERE (c.advisor_id = %s OR c.advisor_id IS NULL) "
                    "AND c.status != 'awaiting_payment'"
                )
                params = (advisor_id,)

            cursor.execute(
                f"""
                SELECT c.id, c.user_id, c.advisor_id, c.assessment_id, c.query,
                       c.scheduled_at, c.timezone, c.time_slot, c.fee_amount,
                       c.paid_amount, c.status, c.advisor_response, c.citations, c.meeting_link,
                       c.responded_at, c.completed_at, c.created_at,
                       c.reschedule_count, c.advisor_reschedule_count, c.pending_scheduled_at,
                       c.pending_time_slot, c.reschedule_requested_by,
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
                "paid_amount": float(r["paid_amount"]) if r["paid_amount"] is not None else 0.0,
                "status": r["status"],
                "advisor_response": r["advisor_response"] or "",
                "citations": r.get("citations") or "",
                "meeting_link": r["meeting_link"] or "",
                "reschedule_count": int(r["reschedule_count"] or 0),
                "advisor_reschedule_count": int(r.get("advisor_reschedule_count") or 0),
                "pending_reschedule": (
                    {
                        "scheduled_at": r["pending_scheduled_at"].isoformat() if r["pending_scheduled_at"] else None,
                        "time_slot": r["pending_time_slot"] or "",
                        "requested_by": r["reschedule_requested_by"] or "",
                    }
                    if r["pending_scheduled_at"] or r["pending_time_slot"]
                    else None
                ),
                "responded_at": r["responded_at"].isoformat() if r["responded_at"] else None,
                "completed_at": r["completed_at"].isoformat() if r["completed_at"] else None,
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

    # Legal advisors may only move a consultation forward through the workflow;
    # admins can set any status (e.g. force-cancel).
    role = payload.get("role")
    advisor_id = int(payload.get("sub"))

    scheduled_dt = None
    refund_issued = False
    slot_restored = False

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, status, user_id, assessment_id, advisor_id,
                       scheduled_at, payment_id, fee_amount, paid_amount
                FROM consultations WHERE id = %s
                """,
                (consultation_id,),
            )
            current = cursor.fetchone()
            if not current:
                raise HTTPException(status_code=404, detail="Consultation not found")
            if current["status"] == "awaiting_payment" and role != "admin":
                raise HTTPException(
                    status_code=400,
                    detail="This consultation is awaiting client payment and cannot be actioned yet.",
                )
            if role == "legal_advisor" and current.get("advisor_id") and int(current["advisor_id"]) != advisor_id:
                raise HTTPException(status_code=403, detail="This consultation is assigned to another advisor.")

            current_status = current["status"]
            if data.status != current_status:
                allowed_transitions = {
                    "awaiting_payment": set(),
                    "requested": {"scheduled", "cancelled"},
                    "scheduled": {"completed", "cancelled"},
                    "completed": set(),
                    "cancelled": set(),
                }
                if role != "admin" and data.status not in allowed_transitions.get(current_status, set()):
                    raise HTTPException(
                        status_code=400,
                        detail=f"Cannot move a consultation from '{current_status}' to '{data.status}'.",
                    )

            effective_advisor = current.get("advisor_id") or advisor_id
            target_dt = current.get("scheduled_at")
            if data.status == "scheduled" and target_dt and effective_advisor:
                cursor.execute(
                    """
                    SELECT id FROM consultations
                    WHERE advisor_id = %s
                      AND id != %s
                      AND status = 'scheduled'
                      AND scheduled_at IS NOT NULL
                      AND ABS(EXTRACT(EPOCH FROM (scheduled_at - %s))) < 5400
                    LIMIT 1
                    """,
                    (effective_advisor, consultation_id, target_dt),
                )
                if cursor.fetchone():
                    raise HTTPException(
                        status_code=409,
                        detail="This advisor already has a scheduled consultation at that time. Pick another slot.",
                    )

            cursor.execute(
                """
                UPDATE consultations
                SET status = %s,
                    advisor_response = %s,
                    citations = COALESCE(%s, citations),
                    advisor_id = COALESCE(advisor_id, %s),
                    meeting_link = COALESCE(%s, meeting_link),
                    responded_at = COALESCE(responded_at, NOW()),
                    completed_at = CASE WHEN %s = 'completed' AND status <> 'completed'
                                        THEN NOW() ELSE completed_at END,
                    cancelled_at = CASE WHEN %s = 'cancelled' AND status <> 'cancelled'
                                        THEN NOW() ELSE cancelled_at END,
                    cancelled_reason = CASE WHEN %s = 'cancelled' AND status <> 'cancelled'
                                            THEN 'Cancelled by advisor' ELSE cancelled_reason END
                WHERE id = %s
                RETURNING id, status, advisor_response, citations, scheduled_at, time_slot, meeting_link
                """,
                (
                    data.status,
                    (data.advisor_response or "").strip(),
                    data.citations.strip() if data.citations is not None else None,
                    advisor_id,
                    data.meeting_link,
                    data.status,
                    data.status,
                    data.status,
                    consultation_id,
                ),
            )
            updated = cursor.fetchone()

            # Slot lifecycle: confirm -> 'booked'; cancel -> release + refund.
            if updated and updated["status"] == "scheduled" and current_status == "requested":
                cursor.execute(
                    "UPDATE advisor_slots SET status = 'booked' WHERE consultation_id = %s AND status = 'held'",
                    (consultation_id,),
                )

            # Advisor/admin cancellations always refund the full paid amount.
            if updated and updated["status"] == "cancelled" and current_status != "cancelled":
                outcome = _apply_consultation_cancel(
                    cursor, current, _advisor_cancel_refund_amount(current),
                    "Cancelled by advisor",
                )
                refund_issued = outcome["refund_issued"]
                slot_restored = outcome["slot_restored"]

            # Gather context for the user notification email
            cursor.execute(
                """
                SELECT u.email, u.full_name, u.notification_prefs, a.name AS assessment_name
                FROM consultations c
                JOIN users u ON u.user_id = c.user_id
                LEFT JOIN assessments a ON a.id = c.assessment_id
                WHERE c.id = %s
                """,
                (consultation_id,),
            )
            ctx = cursor.fetchone() or {}
            cursor.execute(
                "SELECT full_name FROM users WHERE user_id = %s",
                (effective_advisor,),
            )
            adv_row = cursor.fetchone() or {}

    if not updated:
        raise HTTPException(status_code=404, detail="Consultation not found")

    sched_str = ""
    if updated.get("scheduled_at"):
        sched_str = updated["scheduled_at"].strftime("%d %b %Y, %H:%M UTC")

    def _notify():
        try:
            if not _wants_email(ctx.get("notification_prefs"), "notify_consultations"):
                return
            send_consultation_update_email(
                ctx.get("email") or "",
                ctx.get("full_name") or "",
                ctx.get("assessment_name") or "General query",
                updated["status"],
                advisor_name=adv_row.get("full_name") or "",
                advisor_response=updated.get("advisor_response") or "",
                scheduled_at=sched_str,
                time_slot=updated.get("time_slot") or "",
                meeting_link=updated.get("meeting_link") or "",
            )
        except Exception as exc:
            logger.warning("Consultation-update email failed: %s", exc)

    threading.Thread(target=_notify, daemon=True).start()

    return {
        "message": f"Consultation #{consultation_id} updated ({updated['status']}).",
        "consultation": updated,
        "refund_issued": refund_issued,
        "slot_restored": slot_restored,
    }


@app.post("/legal/consultations/{consultation_id}/reschedule")
def advisor_propose_reschedule(
    consultation_id: int,
    data: AdvisorRescheduleRequest,
    payload: dict = Depends(require_role("legal_advisor", "admin")),
):
    """Advisor proposes a new time for a scheduled consultation. The change only
    applies when the client accepts it (POST /consultations/{id}/reschedule-respond).
    Each advisor-initiated reschedule counts toward the client's >1-reschedule
    full-refund cancel option."""
    role = payload.get("role")
    advisor_id = int(payload.get("sub"))

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, status, user_id, advisor_id, assessment_id, scheduled_at,
                       timezone, time_slot, slot_id, reschedule_requested_by
                FROM consultations WHERE id = %s
                """,
                (consultation_id,),
            )
            consult = cursor.fetchone()
            if not consult:
                raise HTTPException(status_code=404, detail="Consultation not found")
            if role == "legal_advisor" and consult.get("advisor_id") and int(consult["advisor_id"]) != advisor_id:
                raise HTTPException(status_code=403, detail="This consultation is assigned to another advisor.")
            if consult["status"] != "scheduled":
                raise HTTPException(status_code=400, detail="Only scheduled consultations can be rescheduled.")
            if consult.get("reschedule_requested_by"):
                raise HTTPException(status_code=400, detail="A reschedule is already pending for this consultation.")

            new_dt = None
            new_label = ""
            new_tz = consult.get("timezone") or "Asia/Kolkata"
            pending_slot_id = None

            if not data.slot_id:
                raise HTTPException(status_code=400, detail="Please choose an available published slot (slot_id) to propose a reschedule.")

            _release_expired_holds(cursor)
            slot = _fetch_slot_for_update(cursor, data.slot_id)
            if not slot:
                raise HTTPException(status_code=404, detail="Selected time slot not found")
            if consult.get("advisor_id") and int(slot["advisor_id"]) != int(consult["advisor_id"]):
                raise HTTPException(status_code=400, detail="This slot does not belong to this advisor.")
            if slot["status"] != "available":
                raise HTTPException(status_code=409, detail="This slot is no longer available.")
            pending_slot_id = slot["id"]
            new_dt = _slot_start_dt(slot["slot_date"], slot["start_time"], new_tz)
            if not new_dt:
                raise HTTPException(status_code=400, detail="Could not read the selected slot time.")
            new_label = _slot_time_label(slot["start_time"])

            cursor.execute(
                """
                UPDATE consultations
                SET pending_slot_id = %s, pending_scheduled_at = %s,
                    pending_time_slot = %s, pending_timezone = %s,
                    reschedule_requested_by = 'advisor'
                WHERE id = %s
                """,
                (pending_slot_id, new_dt, new_label or None, new_tz, consultation_id),
            )
            ctx = _consultation_email_context(cursor, consultation_id)
            cursor.execute("SELECT full_name FROM users WHERE user_id = %s", (advisor_id,))
            adv_row = cursor.fetchone() or {}

    sched_str = new_dt.strftime("%d %b %Y, %H:%M UTC") if new_dt else ""

    def _notify():
        try:
            if not _wants_email(ctx.get("notification_prefs"), "notify_consultations"):
                return
            send_consultation_reschedule_email(
                ctx.get("email") or "", ctx.get("full_name") or "",
                ctx.get("assessment_name") or "General query",
                adv_row.get("full_name") or "",
                new_schedule=sched_str, time_slot=new_label,
            )
        except Exception as exc:
            logger.warning("Advisor-reschedule email failed: %s", exc)
    threading.Thread(target=_notify, daemon=True).start()

    return {
        "message": f"Reschedule proposed for consultation #{consultation_id}. The client will be notified.",
        "consultation_id": consultation_id,
        "pending_scheduled_at": new_dt.isoformat() if new_dt else None,
        "pending_time_slot": new_label,
    }


@app.get("/legal/profile")
def get_legal_advisor_profile(payload: dict = Depends(require_role("legal_advisor", "admin"))):
    user_id = int(payload.get("sub"))
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT u.user_id, u.full_name, u.email,
                       p.bar_id, p.specialization, p.experience_years, p.consultation_fee, p.is_verified
                FROM users u
                LEFT JOIN legal_advisor_profiles p ON p.user_id = u.user_id
                WHERE u.user_id = %s
                """,
                (user_id,),
            )
            row = cursor.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Advisor profile not found")

    # Calculate fee from experience_years if not set in profile
    exp_years = row.get("experience_years")
    fee = row.get("consultation_fee")
    if fee is None and exp_years is not None:
        fee = consultation_price_inr(exp_years)
    elif fee is None:
        fee = 1599  # Default fee for 0-5 years

    return {
        "user_id": row["user_id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "bar_id": row["bar_id"] or "",
        "specialization": row["specialization"] or "Data Privacy & Technology Law",
        "experience_years": exp_years,
        "consultation_fee": float(fee) if fee is not None else 1599.0,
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
            # Auto-calculate fee based on experience years
            auto_fee = consultation_price_inr(data.experience_years)
            cursor.execute(
                """
                INSERT INTO legal_advisor_profiles (user_id, bar_id, specialization, experience_years, consultation_fee, is_verified)
                VALUES (%s, %s, %s, %s, %s, FALSE)
                ON CONFLICT (user_id) DO UPDATE SET
                    bar_id = EXCLUDED.bar_id,
                    specialization = EXCLUDED.specialization,
                    experience_years = EXCLUDED.experience_years,
                    consultation_fee = EXCLUDED.consultation_fee
                RETURNING bar_id, specialization, experience_years, consultation_fee
                """,
                (
                    user_id,
                    data.bar_id.strip(),
                    (data.specialization or "").strip(),
                    data.experience_years,
                    auto_fee,
                ),
            )
            prof = cursor.fetchone()

    return {
        "message": "Advisor profile saved to Neon PostgreSQL.",
        "full_name": data.full_name.strip(),
        "bar_id": prof["bar_id"],
        "specialization": prof["specialization"],
        "experience_years": prof["experience_years"],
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
                       subject, description, status, admin_reply, replied_at, created_at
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

    actor_id = int(payload.get("sub"))
    reply_text = data.admin_reply.strip() if data.admin_reply and data.admin_reply.strip() else None

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                ALTER TABLE support_tickets
                    ADD COLUMN IF NOT EXISTS admin_reply TEXT,
                    ADD COLUMN IF NOT EXISTS replied_at TIMESTAMPTZ,
                    ADD COLUMN IF NOT EXISTS replied_by BIGINT
                """
            )
            cursor.execute(
                """
                UPDATE support_tickets
                SET status = %s,
                    admin_reply = COALESCE(%s::TEXT, admin_reply),
                    replied_at = CASE WHEN %s::TEXT IS NOT NULL THEN NOW() ELSE replied_at END,
                    replied_by = CASE WHEN %s::TEXT IS NOT NULL THEN %s ELSE replied_by END
                WHERE id = %s
                RETURNING id, name, email, subject, status, admin_reply, replied_at
                """,
                (data.status, reply_text, reply_text, reply_text, actor_id, ticket_id),
            )
            updated = cursor.fetchone()

    if not updated:
        raise HTTPException(status_code=404, detail="Ticket not found")

    if updated.get("email"):
        email_reply = reply_text or (
            f"Your support query status has been updated to: "
            f"{updated['status'].replace('_', ' ').title()}."
        )
        threading.Thread(
            target=send_support_reply_email,
            args=(
                updated["email"],
                updated.get("name") or "",
                updated["id"],
                updated.get("subject") or "Support Query",
                updated["status"],
                email_reply,
            ),
            daemon=True,
        ).start()

    return {
        "message": f"Ticket #{ticket_id} updated to {updated['status']}" + (" and reply emailed." if reply_text and updated.get("email") else "."),
        "ticket": updated,
    }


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
                    COUNT(*) FILTER (WHERE status = 'cancelled') AS cancelled_subs,
                    COALESCE((
                        SELECT SUM(p.amount)
                        FROM payments p
                        WHERE p.status = 'refunded'
                           OR (p.kind = 'subscription' AND p.user_id IN (
                               SELECT user_id FROM subscriptions WHERE status = 'cancelled'
                           ))
                    ), 0) AS cancelled_loss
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
            "cancelled_loss": float(sub_stats["cancelled_loss"] or 0),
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
