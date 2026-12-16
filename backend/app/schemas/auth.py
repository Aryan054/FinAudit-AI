from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class AuthStatusResponse(BaseModel):
    registered: bool


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    company_id: str | None = None
    company_name: str | None = None
    is_active: bool
    created_at: datetime | None = None


class RegisterRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    company_name: str | None = Field(default=None, max_length=255)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
