from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


class BatchUploadDocumentRef(BaseModel):
    document_id: str
    filename: str
    status: str
    celery_task_id: str | None = None


class BatchUploadResponse(BaseModel):
    batch_id: str
    idempotency_key: str | None = None
    idempotent_replay: bool = False
    status: str
    total_files: int
    documents: list[BatchUploadDocumentRef]


class BatchStatusResponse(BaseModel):
    batch_id: str
    status: str
    total_files: int
    completed_files: int
    flagged_files: int
    failed_files: int
    documents: list[BatchUploadDocumentRef]


class FindingOut(BaseModel):
    id: str
    rule_code: str
    severity: str
    message: str
    details: dict[str, Any] | None = None
    financial_impact: Decimal = Decimal("0.00")
    action_required: str | None = None
    resolved: bool
    created_at: datetime | None = None


class LineItemOut(BaseModel):
    id: str
    description: str
    hsn_sac_code: str | None = None
    quantity: Decimal
    unit_price: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    line_total: Decimal


class VendorOut(BaseModel):
    id: str
    name: str
    gstin: str | None = None
    tax_id: str | None = None
    email: str | None = None
    address: str | None = None


class DocumentOut(BaseModel):
    id: str
    batch_id: str | None = None
    filename: str
    content_type: str = "application/pdf"
    document_type: str
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    payment_status: str
    currency: str
    subtotal: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    other_tax: Decimal
    total_tax: Decimal
    total_amount: Decimal
    tax_discrepancy: Decimal
    confidence_score: float
    extraction_mode: str
    status: str
    requires_human_review: bool
    langgraph_thread_id: str | None = None
    notes: str | None = None
    raw_text: str | None = None
    compliance_summary: dict[str, Any] | None = None
    extracted_json: dict[str, Any] | None = None
    human_review_notes: str | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    langfuse_trace_id: str | None = None
    token_usage: int = 0
    processing_latency_ms: int = 0
    created_at: datetime | None = None
    vendor: VendorOut | None = None
    line_items: list[LineItemOut] = Field(default_factory=list)
    audit_findings: list[FindingOut] = Field(default_factory=list)


class HumanReviewRequest(BaseModel):
    decision: Literal["approve", "reject"]
    reviewer: str = Field("auditor@finaudit.ai", min_length=1, max_length=128)
    review_notes: str | None = None
    # Optional manual corrections when approving an imperfect extraction
    corrected_invoice_number: str | None = None
    corrected_subtotal: Decimal | None = None
    corrected_total_tax: Decimal | None = None
    corrected_total_amount: Decimal | None = None
    corrected_payment_status: Literal["paid", "unpaid", "overdue", "partial"] | None = None


class HumanReviewResponse(BaseModel):
    document_id: str
    status: str
    decision: str
    reviewed_by: str
    reviewed_at: datetime
    langgraph_resumed: bool


class QARequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=1000)
    top_k_notes: int = Field(5, ge=1, le=20)


class ChartSpec(BaseModel):
    type: Literal["bar", "line", "pie", "kpi", "table"] = "bar"
    title: str
    x_key: str | None = None
    y_key: str | None = None
    data: list[dict[str, Any]] = Field(default_factory=list)


class SemanticMatch(BaseModel):
    document_id: str
    invoice_number: str | None = None
    vendor_name: str | None = None
    chunk_text: str
    similarity: float


class QAResponse(BaseModel):
    question: str
    answer: str
    sql_query: str | None = None
    sql_rows: list[dict[str, Any]] = Field(default_factory=list)
    semantic_matches: list[SemanticMatch] = Field(default_factory=list)
    chart: ChartSpec | None = None
    trace_id: str | None = None
    latency_ms: int = 0
    token_usage: int = 0


class RiskSeveritySummary(BaseModel):
    severity: str
    count: int
    unresolved_count: int
    financial_impact: Decimal = Decimal("0.00")
    action_required: str


class AuditFindingDetailOut(BaseModel):
    id: str
    document_id: str
    filename: str
    document_type: str
    document_status: str
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    document_amount: Decimal = Decimal("0.00")
    vendor_id: str | None = None
    vendor_name: str | None = None
    vendor_gstin: str | None = None
    rule_code: str
    severity: str
    message: str
    details: dict[str, Any] | None = None
    financial_impact: Decimal = Decimal("0.00")
    action_required: str
    resolved: bool
    created_at: datetime | None = None


class DashboardOverviewResponse(BaseModel):
    total_documents: int
    pending_review: int
    approved_documents: int
    rejected_documents: int
    overdue_count: int = 0
    overdue_value: Decimal = Decimal("0.00")
    total_audited_value: Decimal
    total_tax_discrepancy: Decimal
    avg_confidence: float
    total_findings_count: int = 0
    unresolved_findings_count: int = 0
    total_exposure_value: Decimal = Decimal("0.00")
    findings_by_severity: list[RiskSeveritySummary] = Field(default_factory=list)
    top_risk_actions: list[dict[str, Any]] = Field(default_factory=list)
    vendor_breakdown: list[dict[str, Any]] = Field(default_factory=list)
    monthly_spending: list[dict[str, Any]] = Field(default_factory=list)
    status_breakdown: list[dict[str, Any]] = Field(default_factory=list)


class VendorAnalyticsItem(BaseModel):
    vendor_id: str
    vendor_name: str
    gstin: str | None = None
    invoice_count: int
    duplicate_count: int = 0
    total_spend: Decimal
    overdue_count: int
    overdue_value: Decimal
    total_tax_discrepancy: Decimal
    audit_findings_count: int
    risk_exposure_value: Decimal = Decimal("0.00")
    highest_severity: str | None = None
    recommended_action: str | None = None
    recent_invoices: list[dict[str, Any]] = Field(default_factory=list)


class ObservabilitySummaryResponse(BaseModel):
    langfuse_enabled: bool
    langfuse_configured: bool
    langfuse_host: str
    total_traces: int
    total_tokens: int
    avg_latency_ms: float
    failed_steps: int = 0
    recent_metrics: list[dict[str, Any]] = Field(default_factory=list)


class WorkspaceSettingsResponse(BaseModel):
    company_id: str
    company_name: str
    user_email: str
    user_name: str
    user_role: str
    environment: str
    gemini_model: str
    gemini_configured: bool
    confidence_threshold: float
    math_tolerance: float
    price_spike_multiplier: float
    rate_limit_requests: int
    rate_limit_window_seconds: int
    langfuse_enabled: bool
    langfuse_configured: bool
    langfuse_host: str
    users_count: int = 1

