from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str, readonly: bool = False):
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(
        url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _conn_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if readonly:
                cursor.execute("PRAGMA query_only=ON")
            cursor.close()
    return engine


settings = get_settings()
engine = _make_engine(settings.database_url, readonly=False)
readonly_engine = _make_engine(settings.effective_readonly_database_url, readonly=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
ReadOnlySessionLocal = sessionmaker(
    bind=readonly_engine, autoflush=False, autocommit=False, expire_on_commit=False
)


_pgvector_available: bool | None = None


def has_pgvector() -> bool:
    """Check whether the pgvector extension is available on the connected PostgreSQL server."""
    global _pgvector_available
    if _pgvector_available is not None:
        return _pgvector_available

    if engine.dialect.name != "postgresql":
        _pgvector_available = False
        return False

    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
            ).fetchone()
            _pgvector_available = row is not None
    except Exception:
        _pgvector_available = False
    return _pgvector_available


def init_db() -> None:
    """Initialize database extensions (pgvector on Postgres when installed) and create tables."""
    from app.db import models  # noqa: F401

    if engine.dialect.name == "postgresql" and has_pgvector():
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)

    # Upgrade any pre-auth dev tables on PostgreSQL safely by adding & backfilling company_id
    # and replacing legacy global unique indexes with tenant-scoped composite unique indexes.
    if engine.dialect.name == "postgresql":
        insp = inspect(engine)
        existing_tables = set(insp.get_table_names())
        if "companies" in existing_tables and "documents" in existing_tables:
            doc_cols = {c["name"] for c in insp.get_columns("documents")}
            if "company_id" not in doc_cols:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO companies (id, name) VALUES ('default-company', 'Default Audit Corp') ON CONFLICT (id) DO NOTHING"
                        )
                    )
                    for tbl in ("vendors", "batch_jobs", "documents", "document_note_embeddings", "observability_metrics"):
                        if tbl in existing_tables:
                            conn.execute(
                                text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS company_id VARCHAR(36) REFERENCES companies(id) ON DELETE CASCADE")
                            )
                            if tbl != "observability_metrics":
                                conn.execute(
                                    text(f"UPDATE {tbl} SET company_id = 'default-company' WHERE company_id IS NULL")
                                )
                                conn.execute(
                                    text(f"ALTER TABLE {tbl} ALTER COLUMN company_id SET NOT NULL")
                                )
                    conn.execute(
                        text("ALTER TABLE batch_jobs ADD COLUMN IF NOT EXISTS created_by_user_id VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL")
                    )
                    conn.execute(
                        text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS uploaded_by_user_id VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL")
                    )

        with engine.begin() as conn:
            if "vendors" in existing_tables:
                conn.execute(text("ALTER TABLE vendors DROP CONSTRAINT IF EXISTS vendors_normalized_name_key"))
                idx_rows = conn.execute(
                    text(
                        "SELECT indexdef FROM pg_indexes "
                        "WHERE schemaname = current_schema() AND tablename = 'vendors' AND indexname = 'ix_vendors_normalized_name'"
                    )
                ).fetchall()
                if idx_rows and "UNIQUE INDEX" in idx_rows[0][0].upper():
                    conn.execute(text("DROP INDEX IF EXISTS ix_vendors_normalized_name"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_vendors_normalized_name ON vendors (normalized_name)"))
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_vendor_company_name "
                        "ON vendors (company_id, normalized_name)"
                    )
                )

            if "batch_jobs" in existing_tables:
                conn.execute(text("ALTER TABLE batch_jobs DROP CONSTRAINT IF EXISTS batch_jobs_idempotency_key_key"))
                idx_rows = conn.execute(
                    text(
                        "SELECT indexdef FROM pg_indexes "
                        "WHERE schemaname = current_schema() AND tablename = 'batch_jobs' AND indexname = 'ix_batch_jobs_idempotency_key'"
                    )
                ).fetchall()
                if idx_rows and "UNIQUE INDEX" in idx_rows[0][0].upper():
                    conn.execute(text("DROP INDEX IF EXISTS ix_batch_jobs_idempotency_key"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_batch_jobs_idempotency_key ON batch_jobs (idempotency_key)"))
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_batch_company_idempotency "
                        "ON batch_jobs (company_id, idempotency_key)"
                    )
                )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def get_readonly_db_session() -> Generator[Session, None, None]:
    """Yield a strictly read-only database session with statement timeout on PostgreSQL."""
    db = ReadOnlySessionLocal()
    try:
        if db.bind and db.bind.dialect.name == "postgresql":
            db.execute(text("SET TRANSACTION READ ONLY"))
            db.execute(text("SET LOCAL statement_timeout = '5000ms'"))
        yield db
        db.rollback()
    finally:
        db.close()

