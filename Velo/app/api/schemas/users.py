from pydantic import BaseModel, EmailStr, validator
from typing import Optional, List
from ...database.models import UserRole
from datetime import datetime
import re
from fastapi import HTTPException
from ...main_tool.new_utils.exceptions import create_error_response


class PasswordValidationError(BaseModel):
    field: str
    message: str


class UserCreate(BaseModel):
    username: str
    email: EmailStr
    password: str
    confirm_password: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    role: Optional[UserRole] = UserRole.NON_SUBSCRIBED  # Default role
    provider: Optional[str] = "email"  # Default provider for email/password signup

    @validator("username")
    def validate_username(cls, v):
        if len(v) < 3 or len(v) > 30:
            raise HTTPException(
                status_code=400, detail="Username must be between 3 and 30 characters"
            )
        if not re.match(r"^[a-zA-Z0-9._]+$", v):
            raise HTTPException(
                status_code=400,
                detail="Username can only contain letters, numbers, dots, and underscores",
            )
        if v[0] in "._":
            raise HTTPException(
                status_code=400, detail="Username cannot start with a . or _"
            )
        if v[-1] in "._":
            raise HTTPException(
                status_code=400, detail="Username cannot end with a dot or underscore"
            )
        if ".." in v or "__" in v or "._" in v or "_." in v:
            raise HTTPException(
                status_code=400,
                detail="Username cannot contain consecutive dots or underscores",
            )
        return v

    @validator("confirm_password")
    def passwords_match(cls, v, values, **kwargs):
        if "password" in values and v != values["password"]:
            raise HTTPException(status_code=400, detail="Passwords do not match")
        return v

    @validator("password")
    def password_strength(cls, v):
        if len(v) < 8:
            raise HTTPException(
                status_code=400, detail="Password must be at least 8 characters"
            )
        if not any(c.isupper() for c in v):
            raise HTTPException(
                status_code=400,
                detail="Password must contain at least one uppercase letter, one lowercase letter, and one number.",
            )
        if not any(c.islower() for c in v):
            raise HTTPException(
                status_code=400,
                detail="Password must contain at least one uppercase letter, one lowercase letter, and one number.",
            )
        if not any(c.isdigit() for c in v):
            raise HTTPException(
                status_code=400,
                detail="Password must contain at least one uppercase letter, one lowercase letter, and one number.",
            )
        return v


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordReset(BaseModel):
    token: str
    new_password: str
    confirm_password: str

    @validator("confirm_password")
    def passwords_match(cls, v, values, **kwargs):
        if "new_password" in values and v != values["new_password"]:
            raise HTTPException(status_code=400, detail="Passwords do not match")
        return v

    @validator("new_password")
    def password_strength(cls, v):
        if len(v) < 8:
            raise HTTPException(
                status_code=400, detail="Password must be at least 8 characters"
            )
        if not any(c.isupper() for c in v):
            raise HTTPException(
                status_code=400, detail="Password must contain an uppercase letter"
            )
        if not any(c.islower() for c in v):
            raise HTTPException(
                status_code=400, detail="Password must contain a lowercase letter"
            )
        if not any(c.isdigit() for c in v):
            raise HTTPException(
                status_code=400, detail="Password must contain a number"
            )
        return v


class UserResponse(BaseModel):
    id: str
    username: str
    email: EmailStr
    first_name: Optional[str]
    last_name: Optional[str]
    role: UserRole
    provider: Optional[str]
    is_active: bool
    is_verified: bool
    created_at: datetime

    class Config:
        from_attributes = True


class PaginationMeta(BaseModel):
    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_previous: bool


class PaginatedUserResponse(BaseModel):
    data: List[UserResponse]
    pagination: PaginationMeta
