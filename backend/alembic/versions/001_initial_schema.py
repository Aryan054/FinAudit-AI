"""Initial FinAudit AI schema with pgvector extension."""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

revision = "001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    pgvector_ready = False
    if bind.dialect.name == "postgresql":
        has_vec = bind.execute(
            sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'")
        ).fetchone()
        if has_vec:
            op.execute("CREATE EXTENSION IF NOT EXISTS vector")
            pgvector_ready = True

    op.create_table(
        "vendors",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("normalized_name", sa.String(255), nullable=False, unique=True),
        sa.Column("gstin", sa.String(32), nullable=True),
        sa.Column("tax_id", sa.String(64), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "batch_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True, unique=True),
        sa.Column("total_files", sa.Integer(), default=0),
        sa.Column("completed_files", sa.Integer(), default=0),
        sa.Column("flagged_files", sa.Integer(), default=0),
        sa.Column("failed_files", sa.Integer(), default=0),
        sa.Column("status", sa.String(32), default="queued"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("batch_id", sa.String(36), sa.ForeignKey("batch_jobs.id", ondelete="SET NULL")),
        sa.Column("vendor_id", sa.String(36), sa.ForeignKey("vendors.id", ondelete="SET NULL")),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(128), default="application/pdf"),
        sa.Column("file_path", sa.String(512), nullable=True),
        sa.Column("file_sha256", sa.String(64), nullable=True),
        sa.Column("document_type", sa.String(32), default="invoice"),
        sa.Column("invoice_number", sa.String(128), nullable=True),
        sa.Column("invoice_date", sa.Date(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("payment_status", sa.String(32), default="unpaid"),
        sa.Column("currency", sa.String(12), default="INR"),
        sa.Column("subtotal", sa.Numeric(14, 2), default=0),
        sa.Column("cgst", sa.Numeric(14, 2), default=0),
        sa.Column("sgst", sa.Numeric(14, 2), default=0),
        sa.Column("igst", sa.Numeric(14, 2), default=0),
        sa.Column("other_tax", sa.Numeric(14, 2), default=0),
        sa.Column("total_tax", sa.Numeric(14, 2), default=0),
        sa.Column("total_amount", sa.Numeric(14, 2), default=0),
        sa.Column("tax_discrepancy", sa.Numeric(14, 2), default=0),
        sa.Column("confidence_score", sa.Float(), default=0.0),
        sa.Column("extraction_mode", sa.String(32), default="gemini"),
        sa.Column("status", sa.String(32), default="queued"),
        sa.Column("requires_human_review", sa.Boolean(), default=False),
        sa.Column("langgraph_thread_id", sa.String(128), nullable=True),
        sa.Column("celery_task_id", sa.String(128), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=True),
        sa.Column("extracted_json", sa.JSON(), nullable=True),
        sa.Column("compliance_summary", sa.JSON(), nullable=True),
        sa.Column("human_review_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_by", sa.String(128), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("langfuse_trace_id", sa.String(128), nullable=True),
        sa.Column("token_usage", sa.Integer(), default=0),
        sa.Column("processing_latency_ms", sa.Integer(), default=0),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "line_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("hsn_sac_code", sa.String(32), nullable=True),
        sa.Column("quantity", sa.Numeric(12, 3), default=1),
        sa.Column("unit_price", sa.Numeric(14, 2), default=0),
        sa.Column("tax_rate", sa.Numeric(6, 2), default=0),
        sa.Column("tax_amount", sa.Numeric(14, 2), default=0),
        sa.Column("line_total", sa.Numeric(14, 2), default=0),
    )
    op.create_table(
        "audit_findings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("resolved", sa.Boolean(), default=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "document_note_embeddings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(768) if pgvector_ready else sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_table(
        "observability_metrics",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("trace_id", sa.String(128), nullable=False),
        sa.Column("workflow", sa.String(64), nullable=False),
        sa.Column("agent_step", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(64), default="gemini-3.5-flash-lite"),
        sa.Column("prompt_tokens", sa.Integer(), default=0),
        sa.Column("completion_tokens", sa.Integer(), default=0),
        sa.Column("total_tokens", sa.Integer(), default=0),
        sa.Column("latency_ms", sa.Integer(), default=0),
        sa.Column("status", sa.String(32), default="success"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("observability_metrics")
    op.drop_table("document_note_embeddings")
    op.drop_table("audit_findings")
    op.drop_table("line_items")
    op.drop_table("documents")
    op.drop_table("batch_jobs")
    op.drop_table("vendors")

