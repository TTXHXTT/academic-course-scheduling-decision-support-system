# Import Pydantic validation primitives and the UserRole enum for authentication and RBAC user schemas (NFR-01).
from pydantic import BaseModel, EmailStr, field_validator
from typing import Optional
from datetime import datetime
from app.models.user import UserRole


# Validate login credentials supporting staff email addresses as well as CSUSB student emails or 9-digit student IDs.
class UserLogin(BaseModel):
    email: str  # Accepts student_email, regular email, or 9-digit studentID
    password: str


# Validate user account creation payloads, ensuring valid email format, RBAC role assignment, and baseline password length.
class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: str
    role: UserRole = UserRole.program_coordinator
    student_id: Optional[str] = None

    # Enforce a minimum password length at schema validation time to reject trivially weak passwords (NFR-01).
    @field_validator("password")
    @classmethod
    def password_strength(cls, v):
        if len(v) < 6:
            raise ValueError("Password must be at least 6 characters")
        return v


# Serialize safe user profile attributes for API responses while deliberately omitting hashed_password.
class UserResponse(BaseModel):
    id: int
    email: str
    student_id: Optional[str] = None
    full_name: str
    role: UserRole
    is_active: bool
    created_at: datetime

    # Enable direct Pydantic serialization from SQLAlchemy User ORM instances.
    model_config = {"from_attributes": True}


# Return a signed JWT bearer token alongside the authenticated user's profile upon successful login.
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# Represent decoded JWT identity and role claims used internally by authentication dependencies.
class TokenData(BaseModel):
    user_id: Optional[int] = None
    email: Optional[str] = None
    role: Optional[str] = None
