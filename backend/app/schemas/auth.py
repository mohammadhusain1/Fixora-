"""
Pydantic Schemas for Authentication and User Management.
Includes input validation for registration, login, and sanitized user output representations.
"""
from datetime import datetime
import re
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class UserRegisterRequest(BaseModel):
    """
    Request schema for user registration.
    Enforces strong password rules and valid email formats.
    """
    full_name: str = Field(
        ...,
        min_length=2,
        max_length=100,
        description="User's full legal or preferred display name",
        examples=["Jane Doe"]
    )
    email: EmailStr = Field(
        ...,
        description="Unique contact email address used for login",
        examples=["jane.doe@example.com"]
    )
    password: str = Field(
        ...,
        min_length=8,
        max_length=128,
        description="Strong password with letters, digits, and special characters",
        examples=["SecurePass123!"]
    )

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty or whitespace only")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_strong_password(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters long")
        if len(v) > 128:
            raise ValueError("Password must not exceed 128 characters")
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not re.search(r"[a-z]", v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not re.search(r"\d", v):
            raise ValueError("Password must contain at least one digit")
        if not re.search(r"[!@#$%^&*()_\-+=\[\]{}|;:,.<>?/~`]", v):
            raise ValueError("Password must contain at least one special character")
        return v


class UserLoginRequest(BaseModel):
    """
    Request schema for user login authentication.
    """
    email: EmailStr = Field(
        ...,
        description="Registered email address",
        examples=["jane.doe@example.com"]
    )
    password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Account password",
        examples=["SecurePass123!"]
    )


class TokenResponse(BaseModel):
    """
    Response schema returning JWT bearer token upon successful authentication.
    """
    access_token: str = Field(..., description="Signed JWT Bearer access token")
    token_type: str = Field("bearer", description="Token scheme (bearer)")


class UserResponse(BaseModel):
    """
    Response schema representing sanitized user profile data.
    Never exposes password_hash.
    """
    id: int = Field(..., description="Unique primary key user identifier")
    full_name: str = Field(..., description="Full name of the user")
    email: str = Field(..., description="Email address of the user")
    is_active: bool = Field(..., description="Account active status")
    created_at: datetime = Field(..., description="Account creation timestamp (UTC)")
    updated_at: datetime = Field(..., description="Account last updated timestamp (UTC)")

    model_config = ConfigDict(from_attributes=True)
