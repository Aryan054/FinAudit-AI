"""Add users, companies, refresh_sessions, and company_id multi-tenancy columns."""
from alembic import op
import sqlalchemy as sa

revision = "003_auth_and_multitenancy"
down_revision = "002_langgraph_checkpoints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("company_id", sa.String(36), sa.ForeignKey("companies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(512), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, default="finance_manager"),
        sa.Column("is_active", sa.Boolean(), nullable=False, default=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "refresh_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False, default=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.execute(
        "INSERT INTO companies (id, name) VALUES ('default-company', 'Default Audit Corp') ON CONFLICT DO NOTHING"
    )
    for tbl in ("vendors", "batch_jobs", "documents", "document_note_embeddings"):
        op.add_column(tbl, sa.Column("company_id", sa.String(36), nullable=True))
        op.execute(f"UPDATE {tbl} SET company_id = 'default-company' WHERE company_id IS NULL")
        op.alter_column(tbl, "company_id", nullable=False)
        op.create_foreign_key(f"fk_{tbl}_company", tbl, "companies", ["company_id"], ["id"], ondelete="CASCADE")

    op.add_column("observability_metrics", sa.Column("company_id", sa.String(36), nullable=True))
    op.add_column("batch_jobs", sa.Column("created_by_user_id", sa.String(36), nullable=True))
    op.add_column("documents", sa.Column("uploaded_by_user_id", sa.String(36), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "uploaded_by_user_id")
    op.drop_column("batch_jobs", "created_by_user_id")
    op.drop_column("observability_metrics", "company_id")
    for tbl in ("document_note_embeddings", "documents", "batch_jobs", "vendors"):
        op.drop_constraint(f"fk_{tbl}_company", tbl, type_="foreignkey")
        op.drop_column(tbl, "company_id")
    op.drop_table("refresh_sessions")
    op.drop_table("users")
    op.drop_table("companies")

