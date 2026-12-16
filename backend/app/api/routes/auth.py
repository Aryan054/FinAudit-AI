from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas.auth import (
    AuthStatusResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services.auth_service import (
    authenticate_user,
    is_user_registered,
    refresh_access_session,
    register_user,
    revoke_refresh_session,
    to_user_out,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.get("/status", response_model=AuthStatusResponse)
def auth_status(db: Session = Depends(get_db)):
    """Check whether the single user account has already been registered."""
    return AuthStatusResponse(registered=is_user_registered(db))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    """Register a new FinAudit AI user and isolated company workspace with Argon2 password hashing."""
    return register_user(
        db=db,
        name=payload.name,
        email=payload.email,
        password=payload.password,
        company_name=payload.company_name,
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Verify email + Argon2 password hash and issue JWT access & refresh tokens."""
    return authenticate_user(db=db, email=payload.email, password=payload.password)


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(payload: RefreshRequest, db: Session = Depends(get_db)):
    """Validate and rotate an active refresh token to issue a new access token."""
    return refresh_access_session(db=db, refresh_token=payload.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(payload: LogoutRequest, db: Session = Depends(get_db)):
    """Invalidate the refresh session in PostgreSQL so it cannot be reused."""
    revoke_refresh_session(db=db, refresh_token=payload.refresh_token)
    return None


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user profile."""
    return to_user_out(current_user)
