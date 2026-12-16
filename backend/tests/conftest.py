from __future__ import annotations

import os
from pathlib import Path

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

# Configure test environment before importing app modules
os.environ["ENVIRONMENT"] = "test"
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["GEMINI_API_KEY"] = ""
os.environ["LANGFUSE_ENABLED"] = "false"

from app.db import models  # noqa: F401
from app.db import session as db_session
from app.db.session import Base, get_db
from app.main import app
from app.services.redis_service import set_redis_client


@pytest.fixture()
def test_db(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test_finaudit.db"
    db_url = f"sqlite:///{db_file}"

    rw_engine = create_engine(db_url, connect_args={"check_same_thread": False})
    ro_engine = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(ro_engine, "connect")
    def _ro_pragma(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA query_only=ON")
        cur.close()

    Base.metadata.create_all(bind=rw_engine)

    TestSessionLocal = sessionmaker(bind=rw_engine, autoflush=False, autocommit=False, expire_on_commit=False)
    TestReadOnlySessionLocal = sessionmaker(
        bind=ro_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    monkeypatch.setattr(db_session, "engine", rw_engine)
    monkeypatch.setattr(db_session, "readonly_engine", ro_engine)
    monkeypatch.setattr(db_session, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(db_session, "ReadOnlySessionLocal", TestReadOnlySessionLocal)
    import app.workers.tasks as worker_tasks

    monkeypatch.setattr(worker_tasks, "SessionLocal", TestSessionLocal)

    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    from app.config import get_settings

    get_settings.cache_clear()

    from app.workers.celery_app import celery_app

    celery_app.conf.update(
        task_always_eager=True,
        task_store_eager_result=False,
        broker_url="memory://",
        result_backend="cache+memory://",
    )

    fake_redis = fakeredis.FakeRedis(decode_responses=True)
    set_redis_client(fake_redis)

    def _override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    yield TestSessionLocal
    app.dependency_overrides.clear()
    set_redis_client(None)
    get_settings.cache_clear()
    rw_engine.dispose()
    ro_engine.dispose()


@pytest.fixture()
def client(test_db):
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def auth_headers(client):
    res = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Test Owner",
            "email": "owner@finaudit.ai",
            "password": "StrongPassword123!",
        },
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}

