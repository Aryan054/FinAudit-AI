from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_settings
from app.db.models import User


def test_single_user_argon2_jwt_refresh_and_logout(client, test_db):
    # Initially unregistered
    status_before = client.get("/api/v1/auth/status")
    assert status_before.status_code == 200
    assert status_before.json()["registered"] is False

    # Register the single user
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Alex Morgan",
            "email": "alex@finaudit.ai",
            "password": "StrongPassword123!",
        },
    )
    assert reg.status_code == 201
    body = reg.json()
    access_token = body["access_token"]
    refresh_token = body["refresh_token"]
    user_info = body["user"]

    # Auth status now reports registered=True
    assert client.get("/api/v1/auth/status").json()["registered"] is True

    # Password is stored as Argon2 hash, never plaintext
    db = test_db()
    user_row = db.query(User).filter(User.email == "alex@finaudit.ai").first()
    assert user_row is not None
    assert user_row.password_hash.startswith("$argon2")
    assert "StrongPassword123!" not in user_row.password_hash
    db.close()

    # JWT claims include user ID, email, name, type, exp
    settings = get_settings()
    claims = jwt.decode(access_token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    assert claims["sub"] == user_info["id"]
    assert claims["email"] == "alex@finaudit.ai"
    assert claims["type"] == "access"
    assert "exp" in claims

    # Duplicate email registration is rejected with 409 Conflict
    dup = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Duplicate Email",
            "email": "alex@finaudit.ai",
            "password": "AnotherPassword123!",
        },
    )
    assert dup.status_code == 409

    # Registering a second user with a new email succeeds and gets an isolated workspace
    second = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Second User",
            "email": "second@finaudit.ai",
            "password": "AnotherPassword123!",
            "company_name": "Second Audit Corp",
        },
    )
    assert second.status_code == 201
    assert second.json()["user"]["company_id"] != user_info["company_id"]
    assert second.json()["user"]["company_name"] == "Second Audit Corp"

    # Wrong password rejected
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "alex@finaudit.ai", "password": "WrongPassword!"},
        ).status_code
        == 401
    )

    # Valid login succeeds
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "alex@finaudit.ai", "password": "StrongPassword123!"},
    )
    assert login_res.status_code == 200
    assert login_res.json()["user"]["email"] == "alex@finaudit.ai"

    # Refresh token rotation works and invalidates old refresh token
    ref_res = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert ref_res.status_code == 200
    new_refresh = ref_res.json()["refresh_token"]
    assert new_refresh != refresh_token
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token}).status_code == 401

    # Logout revokes active refresh session
    assert client.post("/api/v1/auth/logout", json={"refresh_token": new_refresh}).status_code == 204
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh}).status_code == 401


def test_all_protected_endpoints_require_valid_non_expired_jwt(client):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Alex Morgan",
            "email": "alex@finaudit.ai",
            "password": "StrongPassword123!",
        },
    ).json()
    valid_headers = {"Authorization": f"Bearer {reg['access_token']}"}

    # Build an expired JWT
    settings = get_settings()
    expired_token = jwt.encode(
        {
            "sub": reg["user"]["id"],
            "email": reg["user"]["email"],
            "type": "access",
            "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    expired_headers = {"Authorization": f"Bearer {expired_token}"}
    bad_headers = {"Authorization": "Bearer not.a.valid.jwt"}

    protected_gets = [
        "/api/v1/auth/me",
        "/api/v1/documents",
        "/api/v1/analytics/overview",
        "/api/v1/analytics/vendors",
        "/api/v1/analytics/observability",
    ]
    for path in protected_gets:
        assert client.get(path).status_code == 401
        assert client.get(path, headers=expired_headers).status_code == 401
        assert client.get(path, headers=bad_headers).status_code == 401
        assert client.get(path, headers=valid_headers).status_code == 200

    # Protected POST endpoints reject missing/expired tokens
    assert client.post("/api/v1/qa/ask", json={"question": "Show spend"}).status_code == 401
    assert client.post("/api/v1/qa/ask", json={"question": "Show spend"}, headers=expired_headers).status_code == 401
    assert client.post("/api/v1/demo/seed").status_code == 401
    assert client.post("/api/v1/demo/seed", headers=valid_headers).status_code == 200

    # Single user can review flagged invoices
    flagged = client.get("/api/v1/documents?requires_review=true", headers=valid_headers).json()
    assert len(flagged) >= 1
    doc_id = flagged[0]["id"]
    assert client.post(f"/api/v1/documents/{doc_id}/review", json={"decision": "approve"}).status_code == 401
    rev = client.post(
        f"/api/v1/documents/{doc_id}/review",
        json={"decision": "approve", "review_notes": "Verified by single user"},
        headers=valid_headers,
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "approved"

