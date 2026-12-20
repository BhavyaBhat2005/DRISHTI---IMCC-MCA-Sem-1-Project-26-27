from datetime import datetime, timedelta, timezone
import hashlib
import secrets

import bcrypt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from psycopg.rows import dict_row

from app.auth import create_access_token, get_current_payload
from app.database import get_connection
from app.email_service import send_otp_email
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
