
from fastapi import FastAPI, HTTPException, Header, Depends
from app.database import get_connection
from app.schemas import SignupRequest
from app.schemas import LoginRequest
import bcrypt
from fastapi.middleware.cors import CORSMiddleware
from app.auth import create_access_token, verify_access_token, get_current_user
import secrets
import hashlib
from datetime import datetime, timedelta

from app.database import get_connection
from app.schemas import ForgotPasswordRequest
from app.email_service import send_otp_email
from app.schemas import ForgotPasswordRequest, VerifyOTPRequest
from pydantic import BaseModel, EmailStr, Field, field_validator
from app.schemas import ForgotPasswordRequest, VerifyOTPRequest, ResetPasswordRequest


app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5500",
        "http://localhost:5500",
        "http://127.0.0.1:5501",
        "http://localhost:5501"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

# Home API
@app.get("/")
def home():
    return {
        "message": "DRISHTI API is running"
    }


# Signup API
@app.post("/auth/signup")
def signup(data: SignupRequest):

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)

    # Check if email already exists
    cursor.execute(
        "SELECT * FROM users WHERE email = %s",
        (data.email,)
    )

    existing_user = cursor.fetchone()

    if existing_user:
        cursor.close()
        connection.close()

        raise HTTPException(
            status_code=400,
            detail="Email already registered"
        )

    # Hash the password
    # you hash the password right here
    hashed_password = bcrypt.hashpw(
        data.password.encode("utf-8"),
        bcrypt.gensalt()
    )

    # Insert user into database
    query = """
        INSERT INTO users
        (full_name, organisation, industry, email, password_hash)
        VALUES (%s, %s, %s, %s, %s)
    """

    values = (
        data.full_name,
        data.organisation,
        data.industry,
        data.email,
        hashed_password.decode("utf-8")
    )

    cursor.execute(query, values)

    connection.commit()

    cursor.close()
    connection.close()

    return {
        "message": "Account created successfully"
    }



# Login API
@app.post("/auth/login")
def login(data: LoginRequest):

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)

    # find user using email
    cursor.execute(
        "SELECT * FROM users WHERE email = %s",
        (data.email,)
    )

    user = cursor.fetchone()

    cursor.close()
    connection.close()

    # if user exists
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    # password check
    password_check = bcrypt.checkpw(
        data.password.encode("utf-8"),
        user["password_hash"].encode("utf-8")
    )

    if not password_check:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )


    # Generate JWT token
    access_token = create_access_token({
        "sub": str(user["user_id"])
    })

    return {
        "message": "Login successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": user["user_id"],
        "full_name": user["full_name"],
        "email": user["email"]
    }



@app.post("/auth/admin/login")
def admin_login(data: LoginRequest):

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)

    # Find admin using email
    cursor.execute(
        "SELECT * FROM users WHERE email = %s AND role = %s",
        (data.email, "admin")
    )

    admin = cursor.fetchone()

    cursor.close()
    connection.close()

    # Check whether admin exists
    if not admin:
        raise HTTPException(
            status_code=401,
            detail="Invalid admin credentials"
        )

    # Check password
    password_check = bcrypt.checkpw(
        data.password.encode("utf-8"),
        admin["password_hash"].encode("utf-8")
    )

    if not password_check:
        raise HTTPException(
            status_code=401,
            detail="Invalid admin credentials"
        )

    # Generate JWT token
    access_token = create_access_token({
        "sub": str(admin["user_id"])
    })

    return {
        "message": "Admin login successful",
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": admin["user_id"],
        "full_name": admin["full_name"],
        "email": admin["email"],
        "role": admin["role"]
    }



# Protected API

# Protected API
@app.get("/auth/profile")
def get_profile(user_id: str = Depends(get_current_user)):

    return {
        "message": "Access granted",
        "user_id": user_id
    }



@app.post("/auth/forgot-password")
def forgot_password(data: ForgotPasswordRequest):

    connection = get_connection()
    cursor = connection.cursor()

    try:
        # Check whether the email exists
        cursor.execute(
            "SELECT user_id FROM users WHERE email = %s",
            (data.email,)
        )

        user = cursor.fetchone()

        if user:

            # Generate a random six-digit OTP
            otp = str(secrets.randbelow(900000) + 100000)

            # Hash the OTP before storing it
            otp_hash = hashlib.sha256(otp.encode()).hexdigest()

            # Set OTP expiry to 5 minutes
            expires_at = datetime.now() + timedelta(minutes=5)

            # Store OTP details in the database
            query = """
                INSERT INTO password_reset
                (email, otp_hash, expires_at, attempts, is_verified)
                VALUES (%s, %s, %s, 0, FALSE)
                ON DUPLICATE KEY UPDATE
                otp_hash = %s,
                expires_at = %s,
                attempts = 0,
                is_verified = FALSE
            """

            values = (
                data.email,
                otp_hash,
                expires_at,
                otp_hash,
                expires_at
            )

            cursor.execute(query, values)
            connection.commit()

            # Send OTP through Gmail
            try:
                send_otp_email(data.email, otp)

            except Exception:
                # Remove the unusable OTP if email sending fails
                cursor.execute(
                    "DELETE FROM password_reset WHERE email = %s",
                    (data.email,)
                )
                connection.commit()

                raise HTTPException(
                    status_code=500,
                    detail="Unable to send OTP. Please try again later."
                )

        return {
            "message": "If an account exists with this email, an OTP has been sent."
        }

    finally:
        cursor.close()
        connection.close()



@app.post("/auth/verify-otp")
def verify_otp(data: VerifyOTPRequest):

    connection = get_connection()
    cursor = connection.cursor()

    try:
        # Get OTP details from database
        cursor.execute(
            """
            SELECT otp_hash, expires_at, attempts, is_verified
            FROM password_reset
            WHERE email = %s
            """,
            (data.email,)
        )

        record = cursor.fetchone()

        # Check whether an OTP record exists
        if record is None:
            raise HTTPException(
                status_code=400,
                detail="Invalid or expired OTP"
            )

        stored_hash = record[0]
        expires_at = record[1]
        attempts = record[2]
        is_verified = record[3]

        # Check if OTP was already verified
        if is_verified:
            raise HTTPException(
                status_code=400,
                detail="OTP has already been verified"
            )

        # Check maximum attempts
        if attempts >= 5:
            raise HTTPException(
                status_code=400,
                detail="Maximum attempts reached. Request a new OTP."
            )

        # Check OTP expiry
        if datetime.now() > expires_at:
            raise HTTPException(
                status_code=400,
                detail="OTP has expired. Request a new OTP."
            )

        # Hash the OTP entered by the user
        entered_hash = hashlib.sha256(data.otp.encode()).hexdigest()

        # Compare entered OTP with stored hash
        if entered_hash != stored_hash:

            cursor.execute(
                """
                UPDATE password_reset
                SET attempts = attempts + 1
                WHERE email = %s
                """,
                (data.email,)
            )

            connection.commit()

            raise HTTPException(
                status_code=400,
                detail="Incorrect OTP"
            )

        # Mark OTP as verified
        cursor.execute(
            """
            UPDATE password_reset
            SET is_verified = TRUE
            WHERE email = %s
            """,
            (data.email,)
        )

        connection.commit()

        return {
            "message": "OTP verified successfully"
        }

    finally:
        cursor.close()
        connection.close()



@app.post("/auth/reset-password")
def reset_password(data: ResetPasswordRequest):

    connection = get_connection()
    cursor = connection.cursor()

    try:
        # Check whether the email has a verified OTP
        cursor.execute(
            """
            SELECT expires_at, is_verified
            FROM password_reset
            WHERE email = %s
            """,
            (data.email,)
        )

        record = cursor.fetchone()

        if record is None:
            raise HTTPException(
                status_code=400,
                detail="Please verify your OTP first"
            )

        expires_at = record[0]
        is_verified = record[1]

        # Check OTP verification
        if not is_verified:
            raise HTTPException(
                status_code=400,
                detail="Please verify your OTP first"
            )

        # Check OTP expiry again
        if datetime.now() > expires_at:
            raise HTTPException(
                status_code=400,
                detail="OTP has expired. Request a new OTP."
            )

        # Hash the new password using bcrypt
        hashed_password = bcrypt.hashpw(
            data.new_password.encode("utf-8"),
            bcrypt.gensalt()
        ).decode("utf-8")

        # Update password in users table
        cursor.execute(
            """
            UPDATE users
            SET password_hash = %s
            WHERE email = %s
            """,
            (hashed_password, data.email)
        )

        if cursor.rowcount == 0:
            raise HTTPException(
                status_code=404,
                detail="User not found"
            )

        # Delete OTP record so it cannot be reused
        cursor.execute(
            "DELETE FROM password_reset WHERE email = %s",
            (data.email,)
        )

        connection.commit()

        return {
            "message": "Password reset successfully"
        }

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
        connection.close()

