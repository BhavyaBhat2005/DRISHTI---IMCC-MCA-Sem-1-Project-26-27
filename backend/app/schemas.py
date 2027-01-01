from typing import Optional
import re
from pydantic import BaseModel, EmailStr, Field, field_validator


def _smart_title(value: str) -> str:
    """Title-case all-lower/all-upper words while preserving mixed-case names
    (e.g. 'layla majnu' -> 'Layla Majnu', 'McDonald' stays 'McDonald')."""
    words = []
    for w in (value or "").split():
        if w.islower() or w.isupper():
            words.append(w.capitalize())
        else:
            words.append(w)
    return " ".join(words)


# Signup
class SignupRequest(BaseModel):
    full_name: str
    organisation: str
    industry: str
    email: EmailStr
    password: str = Field(min_length=8, max_length=12)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value):
        return _smart_title(value.strip()) if isinstance(value, str) else value

    @field_validator("organisation")
    @classmethod
    def normalize_organisation(cls, value):
        # Organisation names are stored exactly as entered — casing is meaningful
        # (e.g. "iPhone", "eBay", "mcdonalds" may be stylised intentionally).
        return value.strip() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def validate_gmail(cls, value):
        if not str(value).lower().endswith("@gmail.com"):
            raise ValueError("Please use a valid @gmail.com email address")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):

        if not re.search(r"[A-Z]", value):
            raise ValueError("Password must contain an uppercase letter")

        if not re.search(r"[a-z]", value):
            raise ValueError("Password must contain a lowercase letter")

        if not re.search(r"[0-9]", value):
            raise ValueError("Password must contain a number")

        if not re.search(r"[^A-Za-z0-9]", value):
            raise ValueError("Password must contain a special character")

        return value


# Login
class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=12)


class UserLoginRequest(LoginRequest):
    @field_validator("email")
    @classmethod
    def validate_gmail(cls, value):
        if not str(value).lower().endswith("@gmail.com"):
            raise ValueError("Please use a valid @gmail.com email address")
        return value


class AdminLoginRequest(LoginRequest):
    otp_code: Optional[str] = None


class LegalLoginRequest(LoginRequest):
    bar_id: Optional[str] = None


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class VerifyOTPRequest(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6)


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    new_password: str = Field(min_length=8, max_length=12)
    confirm_password: str = Field(min_length=8, max_length=12)

    @field_validator("new_password")
    @classmethod
    def validate_password(cls, value):
        if not re.search(r"[A-Z]", value):
            raise ValueError("Password must contain an uppercase letter")

        if not re.search(r"[a-z]", value):
            raise ValueError("Password must contain a lowercase letter")

        if not re.search(r"[0-9]", value):
            raise ValueError("Password must contain a number")

        if not re.search(r"[^A-Za-z0-9]", value):
            raise ValueError("Password must contain a special character")

        return value

    @field_validator("confirm_password")
    @classmethod
    def passwords_must_match(cls, value, info):
        if info.data.get("new_password") != value:
            raise ValueError("Passwords do not match")

        return value


class ProfileUpdateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    organisation: Optional[str] = Field(default="", max_length=150)
    industry: Optional[str] = Field(default="", max_length=100)
    phone: Optional[str] = Field(default=None, max_length=20)
    notification_prefs: Optional[dict] = None

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value):
        """Accept Indian mobile numbers in common formats and store as +91XXXXXXXXXX."""
        if value is None:
            return value
        digits = re.sub(r"\D", "", str(value))
        if not digits:
            return None
        # Strip country code / trunk prefix
        if digits.startswith("91") and len(digits) == 12:
            digits = digits[2:]
        elif digits.startswith("0") and len(digits) == 11:
            digits = digits[1:]
        if len(digits) != 10 or not re.match(r"^[6-9]\d{9}$", digits):
            raise ValueError("Enter a valid 10-digit Indian mobile number (starting with 6-9)")
        return "+91" + digits

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value):
        return _smart_title(value.strip()) if isinstance(value, str) else value

    @field_validator("organisation")
    @classmethod
    def normalize_organisation(cls, value):
        # Keep organisation casing as entered by the user.
        if value is None:
            return value
        return value.strip() if isinstance(value, str) else value


class UrlAssessmentRequest(BaseModel):
    source_url: str
    name: Optional[str] = "Website Privacy Policy"
    industry: Optional[str] = ""
    frameworks: list[str] = Field(default_factory=list)


class FindingReviewUpdate(BaseModel):
    status: str
    manual_review: Optional[bool] = None
    explanation: Optional[str] = None
    recommendation: Optional[str] = None


class AdminUserStatusUpdate(BaseModel):
    is_active: bool


class AdminRegDocUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    version_label: Optional[str] = Field(default=None, min_length=1, max_length=100)
    status: Optional[str] = None
    framework_key: Optional[str] = None
    effective_date: Optional[str] = None
    reason: Optional[str] = "Updated by administrator"


class AdminClauseCreate(BaseModel):
    clause_no: str = Field(min_length=1, max_length=100)
    clause: str = Field(min_length=3)
    category: Optional[str] = Field(default="", max_length=100)
    approval_status: str = "approved"


class AdminClauseUpdate(BaseModel):
    clause_no: Optional[str] = Field(default=None, min_length=1, max_length=100)
    clause: Optional[str] = Field(default=None, min_length=3)
    category: Optional[str] = Field(default=None, max_length=100)
    approval_status: Optional[str] = None
    reason: Optional[str] = "Updated by administrator"


class ConsultationCreateRequest(BaseModel):
    advisor_id: Optional[int] = None
    assessment_id: Optional[int] = None
    findings_id: Optional[int] = None
    query: str = Field(min_length=5)
    preferred_date: Optional[str] = None
    timezone: str = "Asia/Kolkata"
    time_slot: Optional[str] = None
    slot_id: Optional[int] = None


class ConsultationRescheduleRequest(BaseModel):
    """User-initiated reschedule: pick a new advisor slot."""
    slot_id: Optional[int] = None
    preferred_date: Optional[str] = None
    time_slot: Optional[str] = None
    timezone: Optional[str] = "Asia/Kolkata"


class AdvisorRescheduleRequest(BaseModel):
    """Advisor-proposed new time for a scheduled consultation."""
    scheduled_at: Optional[str] = None
    time_slot: Optional[str] = None
    slot_id: Optional[int] = None


class RescheduleRespondRequest(BaseModel):
    accept: bool


class AdvisorSlotCreate(BaseModel):
    slot_date: str
    start_time: str
    end_time: str


class AdvisorSlotsBulkCreate(BaseModel):
    slots: list["AdvisorSlotCreate"]
    timezone: Optional[str] = "Asia/Kolkata"


class AdvisorSlotsBulkDelete(BaseModel):
    slot_ids: list[int]


class AIQuestionRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    assessment_id: Optional[int] = None


class ConsultationResponseUpdate(BaseModel):
    status: str
    advisor_response: Optional[str] = ""
    citations: Optional[str] = None
    scheduled_at: Optional[str] = None
    time_slot: Optional[str] = None
    meeting_link: Optional[str] = None


class LegalAdvisorProfileUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    bar_id: str = Field(min_length=1, max_length=100)
    specialization: Optional[str] = Field(default="", max_length=150)
    experience_years: Optional[int] = Field(default=0, ge=0)


class SupportTicketRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=150)
    email: EmailStr
    organisation: Optional[str] = ""
    enquiry_type: str = "support"
    subject: str = Field(min_length=1, max_length=255)
    message: str = Field(min_length=1)


class SupportTicketStatusUpdate(BaseModel):
    status: str
    admin_reply: Optional[str] = None


# class admin_login(BaseModel):
