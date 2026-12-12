
from fastapi import FastAPI, HTTPException
from app.database import get_connection
from app.schemas import SignupRequest
from app.schemas import LoginRequest
import bcrypt
from fastapi.middleware.cors import CORSMiddleware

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


    return {
    "message": "Login successful",
    "user_id": user["user_id"],
    "full_name": user["full_name"],
    "email": user["email"]
    }
