from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from typing import List, Optional

import bcrypt
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row

from app.auth import create_access_token, get_current_payload
from app.database import get_connection
from app.email_service import send_otp_email
from app.pdf_extractor import (
    DocumentExtractionError,
    MAX_FILE_SIZE_BYTES,
    extract_document,
)
from app.schemas import (
    AdminLoginRequest,
    ForgotPasswordRequest,
    LegalLoginRequest,
    LoginRequest,
    ResetPasswordRequest,
    SignupRequest,
    VerifyOTPRequest,
)


app = FastAPI()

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

    return {
        "message": "Account created successfully",
        "user_id": new_user["user_id"],
    }


# User Login API
@app.post("/auth/login")
def login(data: LoginRequest):
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT user_id, full_name, email, password_hash, role, is_active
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
    return {
        "message": "Access granted",
        "user_id": payload.get("sub"),
        "role": payload.get("role"),
    }


@app.post("/auth/forgot-password")
def forgot_password(data: ForgotPasswordRequest):
    otp_to_send = None

    with get_connection() as connection:
        with connection.cursor() as cursor:
            # Check whether the email exists
            cursor.execute(
                "SELECT user_id FROM users WHERE email = %s",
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
            send_otp_email(data.email, otp_to_send)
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


def _format_assessment_row(row):
    created_at = row.get("created_at")
    return {
        "id": row["id"],
        "name": row["name"],
        "filename": row["filename"],
        "file_type": row["file_type"],
        "industry": row.get("industry") or "",
        "frameworks": row.get("frameworks") or [],
        "overall_status": row["overall_status"],
        "coverage_percent": row["coverage_percent"],
        "open_checks_count": row.get("open_checks_count", 0),
        "manual_review_count": row.get("manual_review_count", 0),
        "addressed_count": row.get("addressed_count", 0),
        "total_checks": row.get("total_checks", 0),
        "display_date": created_at.strftime("%d %b %Y") if created_at else "",
        "created_at": created_at.isoformat() if created_at else None,
    }


@app.post("/assessments/upload")
async def upload_assessment_document(
    file: UploadFile = File(...),
    name: str = Form("Untitled Assessment"),
    industry: str = Form("Technology & SaaS"),
    frameworks: List[str] = Form(default=[]),
    payload: dict = Depends(get_current_payload),
):
    file_bytes = await file.read(MAX_FILE_SIZE_BYTES + 1)
    await file.close()

    try:
        extracted = extract_document(file.filename or "", file_bytes)
    except DocumentExtractionError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))

    selected_frameworks = []
    for item in frameworks:
        for part in item.split(","):
            value = part.strip()
            if value and value not in selected_frameworks:
                selected_frameworks.append(value)

    summary = extracted["dashboard_summary"]
    if not selected_frameworks:
        selected_frameworks = summary["frameworks_detected"]

    user_id = int(payload.get("sub"))
    assessment_name = name.strip() or extracted["filename"]

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO assessments (
                    user_id, name, filename, file_type, industry, frameworks,
                    page_count, word_count, chunk_count, overall_status,
                    coverage_percent, total_checks, addressed_count,
                    partial_count, not_identified_count, manual_review_count,
                    open_checks_count, category_coverage
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s::jsonb
                )
                RETURNING id, created_at
                """,
                (
                    user_id,
                    assessment_name,
                    extracted["filename"],
                    extracted["file_type"],
                    industry.strip(),
                    selected_frameworks,
                    extracted["page_count"],
                    extracted["word_count"],
                    extracted["chunk_count"],
                    summary["overall_status"],
                    summary["coverage_percent"],
                    summary["total_checks"],
                    summary["addressed_count"],
                    summary["partial_count"],
                    summary["not_identified_count"],
                    summary["manual_review_count"],
                    summary["open_checks_count"],
                    json.dumps(extracted["category_coverage"]),
                ),
            )
            saved = cursor.fetchone()
            assessment_id = saved["id"]

            for finding in extracted["findings"]:
                cursor.execute(
                    """
                    INSERT INTO findings (
                        user_id, assessment_id, category, title, page_no,
                        section_no, framework_hint, status, match_method,
                        similarity_score, manual_review, evidence_text,
                        gap_description, recommendation
                    )
                    VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s, %s,
                        %s, %s
                    )
                    """,
                    (
                        user_id,
                        assessment_id,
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
                        finding["gap_description"],
                        finding["recommendation"],
                    ),
                )

    return {
        "message": "Document extracted and saved successfully",
        "assessment": {
            "id": assessment_id,
            "user_id": user_id,
            "name": assessment_name,
            "industry": industry.strip(),
            "frameworks": selected_frameworks,
            "created_at": saved["created_at"].isoformat(),
        },
        "document": {
            "filename": extracted["filename"],
            "file_type": extracted["file_type"],
            "size_bytes": extracted["size_bytes"],
            "page_count": extracted["page_count"],
            "word_count": extracted["word_count"],
            "char_count": extracted["char_count"],
            "chunk_count": extracted["chunk_count"],
            "preview": extracted["preview"],
        },
        "dashboard_summary": summary,
        "category_coverage": extracted["category_coverage"],
        "needs_review": extracted["needs_review"],
        "findings": extracted["findings"],
        "chunks": extracted["chunks"],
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
                       overall_status, coverage_percent, open_checks_count,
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
    payload: dict = Depends(get_current_payload),
):
    user_id = int(payload.get("sub"))
    framework_filter = framework.strip() if framework else ""
    if framework_filter.lower() == "all":
        framework_filter = ""

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if framework_filter:
                cursor.execute(
                    """
                    SELECT id, name, filename, file_type, industry, frameworks,
                           overall_status, coverage_percent, total_checks,
                           addressed_count, partial_count, not_identified_count,
                           manual_review_count, open_checks_count,
                           category_coverage, created_at
                    FROM assessments
                    WHERE user_id = %s
                      AND %s = ANY(frameworks)
                    ORDER BY created_at DESC
                    """,
                    (user_id, framework_filter),
                )
            else:
                cursor.execute(
                    """
                    SELECT id, name, filename, file_type, industry, frameworks,
                           overall_status, coverage_percent, total_checks,
                           addressed_count, partial_count, not_identified_count,
                           manual_review_count, open_checks_count,
                           category_coverage, created_at
                    FROM assessments
                    WHERE user_id = %s
                    ORDER BY created_at DESC
                    """,
                    (user_id,),
                )
            rows = cursor.fetchall()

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

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, name, filename, file_type, industry, frameworks,
                       page_count, word_count, chunk_count, overall_status,
                       coverage_percent, total_checks, addressed_count,
                       partial_count, not_identified_count, manual_review_count,
                       open_checks_count, category_coverage, created_at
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
                SELECT id, category, title, page_no, section_no, framework_hint,
                       status, match_method, similarity_score, manual_review,
                       evidence_text, gap_description, recommendation
                FROM findings
                WHERE assessment_id = %s AND user_id = %s
                ORDER BY id
                """,
                (assessment_id, user_id),
            )
            findings = cursor.fetchall()

    return {
        "assessment": _format_assessment_row(row),
        "category_coverage": row.get("category_coverage") or [],
        "findings": findings,
    }
