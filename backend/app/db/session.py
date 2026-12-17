from collections.abc import Generator
from contextlib import contextmanager
import os
import socket
import struct
from urllib.parse import urlparse

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _skip_dns_name(buf: bytes, offset: int) -> int:
    while offset < len(buf):
        length = buf[offset]
        if length == 0:
            return offset + 1
        if (length & 0xC0) == 0xC0:
            return offset + 2
        offset += 1 + length
    return offset


def _resolve_ipv4_via_public_dns(hostname: str) -> str | None:
    """Resolve an IPv4 A record via 8.8.8.8/1.1.1.1 when OS DNS refuses A queries (e.g. IPv6-only ISP DNS)."""
    qname = b"".join(bytes([len(part)]) + part.encode("ascii") for part in hostname.strip(".").split(".") if part) + b"\x00"
    tx_id = os.urandom(2)
    packet = tx_id + b"\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00" + qname + b"\x00\x01\x00\x01"

    for dns_ip in ("8.8.8.8", "1.1.1.1"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(1.5)
        try:
            sock.sendto(packet, (dns_ip, 53))
            resp, _ = sock.recvfrom(1024)
            if len(resp) < 12 or resp[:2] != tx_id:
                continue
            ancount = struct.unpack("!H", resp[6:8])[0]
            offset = _skip_dns_name(resp, 12) + 4
            for _ in range(ancount):
                offset = _skip_dns_name(resp, offset)
                if offset + 10 > len(resp):
                    break
                rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", resp[offset : offset + 10])
                offset += 10
                if offset + rdlen > len(resp):
                    break
                if rtype == 1 and rdlen == 4:
                    return socket.inet_ntoa(resp[offset : offset + 4])
                offset += rdlen
        except OSError:
            continue
        finally:
            sock.close()
    return None


def postgres_connect_args(url: str) -> dict:
    """Build psycopg/libpq connect_args for Neon/PgBouncer pooler and DNS fallback."""
    connect_args: dict = {}
    if not url.startswith("postgresql"):
        return connect_args

    # Disable psycopg3 server-side prepared statements for PgBouncer/Neon pooler compatibility
    if "+psycopg" in url or url.startswith("postgresql://"):
        connect_args["prepare_threshold"] = None

    parsed = urlparse(url)
    hostname = parsed.hostname
    port = parsed.port or 5432
    if hostname and not os.environ.get("PGHOSTADDR"):
        try:
            socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        except OSError:
            resolved = _resolve_ipv4_via_public_dns(hostname)
            if resolved:
                connect_args["hostaddr"] = resolved
    return connect_args


def _make_engine(url: str, readonly: bool = False):
    connect_args: dict = {}
    engine_kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    elif url.startswith("postgresql"):
        connect_args = postgres_connect_args(url)
        engine_kwargs["pool_recycle"] = 300
        engine_kwargs["pool_size"] = 5
        engine_kwargs["max_overflow"] = 10

    engine = create_engine(
        url,
        connect_args=connect_args,
        **engine_kwargs,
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
            return _pgvector_available
    except Exception:
        return False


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

            if "document_note_embeddings" in existing_tables and has_pgvector():
                col_type = conn.execute(
                    text(
                        "SELECT data_type, udt_name FROM information_schema.columns "
                        "WHERE table_schema = current_schema() AND table_name = 'document_note_embeddings' AND column_name = 'embedding'"
                    )
                ).fetchone()
                if col_type and col_type[1] != "vector":
                    row_count = conn.execute(text("SELECT COUNT(*) FROM document_note_embeddings")).scalar() or 0
                    if row_count == 0:
                        conn.execute(text("ALTER TABLE document_note_embeddings DROP COLUMN embedding"))
                        conn.execute(text("ALTER TABLE document_note_embeddings ADD COLUMN embedding vector(768) NOT NULL"))
                    else:
                        conn.execute(
                            text(
                                "ALTER TABLE document_note_embeddings "
                                "ALTER COLUMN embedding TYPE vector(768) USING (embedding::text)::vector(768)"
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

