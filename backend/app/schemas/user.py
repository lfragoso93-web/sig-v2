from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, field_validator

from app.models.user import UserRole
from app.schemas.password_policy import validate_strong_password

CURRENT_TERMS_VERSION = "2026-12"
CURRENT_RESPONSIBILITY_VERSION = "2026-12"


class UserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str
    accepted_terms: bool = False
    accepted_responsibility: bool = False
    terms_version: Optional[str] = None
    responsibility_version: Optional[str] = None

    @field_validator("password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return validate_strong_password(v)


class LegalAcceptanceRequest(BaseModel):
    accepted_terms: bool
    accepted_responsibility: bool
    terms_version: str = CURRENT_TERMS_VERSION
    responsibility_version: str = CURRENT_RESPONSIBILITY_VERSION


class TourStatusUpdate(BaseModel):
    completed: bool = True


class UserUpdate(BaseModel):
    name: Optional[str] = None
    avatar_url: Optional[str] = None
    onboarding_completed: Optional[bool] = None
    tour_completed: Optional[bool] = None


class UserPasswordUpdate(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return validate_strong_password(v)


class UserAdminUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None


class UserRoleUpdate(BaseModel):
    role: UserRole


class AdminResetPasswordRequest(BaseModel):
    new_password: str

    @field_validator("new_password")
    @classmethod
    def password_strength(cls, v: str) -> str:
        return validate_strong_password(v)


class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    role: UserRole
    is_active: bool
    avatar_url: Optional[str] = None
    onboarding_completed: bool = False
    tour_completed: bool = False
    terms_accepted_at: Optional[datetime] = None
    terms_version: Optional[str] = None
    responsibility_accepted_at: Optional[datetime] = None
    responsibility_version: Optional[str] = None
    requires_legal_acceptance: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class UserListResponse(BaseModel):
    id: int
    name: str
    email: str
    role: UserRole
    is_active: bool
    avatar_url: Optional[str] = None
    onboarding_completed: bool = False
    tour_completed: bool = False
    terms_accepted_at: Optional[datetime] = None
    terms_version: Optional[str] = None
    responsibility_accepted_at: Optional[datetime] = None
    responsibility_version: Optional[str] = None
    requires_legal_acceptance: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
