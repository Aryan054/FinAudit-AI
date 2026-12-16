from __future__ import annotations

from typing import Any, Literal, TypedDict


class DocumentAuditState(TypedDict, total=False):
    document_id: str
    company_id: str
    filename: str
    content_type: str
    raw_text: str
    file_bytes_b64: str | None

    # Agent outputs
    extracted: dict[str, Any] | None
    extraction_mode: str
    compliance_report: dict[str, Any] | None

    # HITL state
    requires_human_review: bool
    human_decision: dict[str, Any] | None

    # Finalization & Observability
    status: Literal["queued", "processing", "needs_review", "approved", "rejected", "failed"]
    next_agent: str
    trace_id: str
    token_usage: int
    error: str | None

