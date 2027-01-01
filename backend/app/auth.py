from datetime import datetime, timedelta, timezone
import os
from dotenv import load_dotenv
from fastapi import Depends, Header, HTTPException
from jose import JWTError, jwt

load_dotenv()

SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))


def _require_secret_key() -> str:
    if not SECRET_KEY:
        raise HTTPException(
            status_code=500,
            detail="SECRET_KEY is not configured in backend/.env",
        )
    return SECRET_KEY


# Function to decode and verify JWT token
def decode_access_token(token: str):
    if not SECRET_KEY:
        return None
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        if payload.get("sub") is None:
            return None

        return payload

    except JWTError:
        return None


# Function to verify JWT token and return user_id
def verify_access_token(token: str):
    payload = decode_access_token(token)
    if payload is None:
        return None

    return payload.get("sub")


# Reusable authentication dependency returning the full JWT payload
def get_current_payload(authorization: str = Header(None)):
    if authorization is None:
        raise HTTPException(
            status_code=401,
            detail="Token is missing"
        )

    if authorization.startswith("Bearer "):
        token = authorization[7:].strip()
    else:
        token = authorization.strip()

    payload = decode_access_token(token)

    if payload is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    return payload


# Reusable authentication dependency returning user_id
def get_current_user(payload: dict = Depends(get_current_payload)):
    return payload.get("sub")


# Reusable role-based authorization dependency factory
def require_role(*allowed_roles: str):
    def role_checker(payload: dict = Depends(get_current_payload)):
        role = payload.get("role")
        if role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions for this action"
            )
        return payload

    return role_checker


# Function to generate JWT token
def create_access_token(data: dict):
    secret = _require_secret_key()
    to_encode = data.copy()

    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode.update({
        "exp": expire
    })

    token = jwt.encode(
        to_encode,
        secret,
        algorithm=ALGORITHM
    )

    return token
