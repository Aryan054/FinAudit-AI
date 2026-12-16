from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Company, RefreshSession, User
from app.schemas.auth import TokenResponse, UserOut

DEFAULT_WORKSPACE_ID = "default-company"
_ph = PasswordHasher()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def hash_refresh_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def ensure_default_workspace(db: Session) -> str:
    company = db.get(Company, DEFAULT_WORKSPACE_ID)
    if company is None:
        company = Company(id=DEFAULT_WORKSPACE_ID, name="FinAudit AI Workspace")
        db.add(company)
        db.flush()
    return company.id


def create_access_token(user: User) -> tuple[str, int]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=settings.access_token_expire_minutes)
    exp = now + expires_delta
    payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.name,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str) -> dict:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if payload.get("type") != "access" or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


def to_user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        company_id=user.company_id,
        company_name=user.company.name if user.company else None,
        is_active=user.is_active,
        created_at=user.created_at,
    )


def _issue_session_tokens(db: Session, user: User) -> TokenResponse:
    settings = get_settings()
    access_token, expires_in = create_access_token(user)
    raw_refresh = secrets.token_urlsafe(48)
    refresh_expires = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    db.add(
        RefreshSession(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            expires_at=refresh_expires,
            revoked=False,
        )
    )
    db.commit()
    db.refresh(user)
    return TokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        token_type="bearer",
        expires_in=expires_in,
        user=to_user_out(user),
    )


def is_user_registered(db: Session) -> bool:
    count = db.scalar(select(func.count(User.id))) or 0
    return count > 0


def register_user(
    db: Session,
    name: str,
    email: str,
    password: str,
    company_name: str | None = None,
) -> TokenResponse:
    normalized_email = email.strip().lower()
    if "@" not in normalized_email or "." not in normalized_email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Invalid email address format.")

    existing = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in instead.",
        )

    workspace_name = (company_name or "").strip() or f"{name.strip()} Workspace"
    company = Company(id=str(uuid.uuid4()), name=workspace_name)
    db.add(company)
    db.flush()

    user = User(
        company_id=company.id,
        name=name.strip(),
        email=normalized_email,
        password_hash=hash_password(password),
        role="owner",
        is_active=True,
    )
    db.add(user)
    db.flush()
    return _issue_session_tokens(db, user)


def register_single_user(
    db: Session,
    name: str,
    email: str,
    password: str,
    company_name: str | None = None,
) -> TokenResponse:
    return register_user(
        db=db,
        name=name,
        email=email,
        password=password,
        company_name=company_name,
    )


def authenticate_user(db: Session, email: str, password: str) -> TokenResponse:
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(func.lower(User.email) == normalized_email))

    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This user account is deactivated.",
        )
    return _issue_session_tokens(db, user)


def refresh_access_session(db: Session, refresh_token: str) -> TokenResponse:
    token_hash = hash_refresh_token(refresh_token)
    session_row = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == token_hash))
    if session_row is None or session_row.revoked:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked refresh token.",
        )

    now = datetime.now(timezone.utc)
    expires_at = session_row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        session_row.revoked = True
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired. Please log in again.",
        )

    user = db.get(User, session_row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or unavailable.",
        )

    session_row.revoked = True
    return _issue_session_tokens(db, user)


def revoke_refresh_session(db: Session, refresh_token: str) -> None:
    token_hash = hash_refresh_token(refresh_token)
    session_row = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == token_hash))
    if session_row is not None and not session_row.revoked:
        session_row.revoked = True
        db.commit()
