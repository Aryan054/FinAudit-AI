from __future__ import annotations

import base64
import logging
import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.checkpointer import SQLAlchemyCheckpointSaver
from app.agents.compliance import run_compliance_agent
from app.agents.extractor import run_extractor_agent
from app.agents.state import DocumentAuditState
from app.db.models import AuditFinding, BatchJob, Document, LineItem, Vendor
from app.schemas.audit import ComplianceReport
from app.schemas.extraction import ExtractedDocument
from app.services.embeddings import upsert_document_note_embedding
from app.services.observability import TraceContext, start_trace

logger = logging.getLogger(__name__)

# Durable SQLAlchemy/PostgreSQL checkpointer for cross-process LangGraph HITL pause/resume
_checkpointer = SQLAlchemyCheckpointSaver()


def _canonical_vendor_name(name: str) -> str:
    cleaned = re.sub(r"[.,]+", " ", name.strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _upsert_vendor(db: Session, company_id: str, extracted: ExtractedDocument) -> Vendor:
    norm = _canonical_vendor_name(extracted.vendor.name)
    gstin_clean = (extracted.vendor.gstin or "").strip().upper() or None
    vendor = None
    if gstin_clean:
        vendor = db.scalar(
            select(Vendor).where(Vendor.company_id == company_id, Vendor.gstin == gstin_clean)
        )
    if vendor is None:
        vendor = db.scalar(
            select(Vendor).where(Vendor.company_id == company_id, Vendor.normalized_name == norm)
        )
    if vendor is None:
        try:
            with db.begin_nested():
                vendor = Vendor(
                    company_id=company_id,
                    name=extracted.vendor.name.strip(),
                    normalized_name=norm,
                    gstin=gstin_clean,
                    tax_id=extracted.vendor.tax_id,
                    email=extracted.vendor.email,
                    address=extracted.vendor.address,
                )
                db.add(vendor)
                db.flush()
        except IntegrityError:
            vendor = db.scalar(
                select(Vendor).where(Vendor.company_id == company_id, Vendor.normalized_name == norm)
            )
            if vendor is None:
                raise
    else:
        if gstin_clean and not vendor.gstin:
            vendor.gstin = gstin_clean
        if extracted.vendor.email and not vendor.email:
            vendor.email = extracted.vendor.email
    return vendor


def _persist_extracted_and_findings(
    db: Session,
    doc: Document,
    extracted: ExtractedDocument,
    report: ComplianceReport,
    extraction_mode: str,
    trace_ctx: TraceContext | None,
) -> None:
    vendor = _upsert_vendor(db, doc.company_id, extracted)
    doc.vendor_id = vendor.id
    doc.document_type = extracted.document_type
    doc.invoice_number = extracted.invoice_number
    doc.invoice_date = extracted.invoice_date
    doc.due_date = extracted.due_date
    doc.payment_status = extracted.payment_status
    doc.currency = extracted.currency
    doc.subtotal = extracted.subtotal
    doc.cgst = extracted.tax_breakdown.cgst
    doc.sgst = extracted.tax_breakdown.sgst
    doc.igst = extracted.tax_breakdown.igst
    doc.other_tax = extracted.tax_breakdown.other_tax
    doc.total_tax = extracted.tax_breakdown.total_tax
    doc.total_amount = extracted.total_amount
    doc.tax_discrepancy = report.tax_discrepancy
    doc.confidence_score = extracted.confidence_score
    doc.extraction_mode = extraction_mode
    doc.notes = extracted.notes
    doc.extracted_json = extracted.model_dump(mode="json")
    doc.compliance_summary = report.model_dump(mode="json")
    doc.requires_human_review = report.requires_human_review

    if trace_ctx is not None:
        doc.langfuse_trace_id = trace_ctx.trace_id
        doc.token_usage = trace_ctx.total_tokens
        doc.processing_latency_ms = trace_ctx.elapsed_ms

    # Replace line items & findings idempotently
    for existing_li in list(doc.line_items):
        db.delete(existing_li)
    for existing_af in list(doc.audit_findings):
        db.delete(existing_af)
    db.flush()

    for li in extracted.line_items:
        db.add(
            LineItem(
                document_id=doc.id,
                description=li.description,
                hsn_sac_code=li.hsn_sac_code,
                quantity=li.quantity,
                unit_price=li.unit_price,
                tax_rate=li.tax_rate,
                tax_amount=li.tax_amount,
                line_total=li.line_total,
            )
        )

    for f in report.findings:
        db.add(
            AuditFinding(
                document_id=doc.id,
                rule_code=f.rule_code,
                severity=f.severity,
                message=f.message,
                details=f.details,
                resolved=False,
            )
        )

    db.flush()
    upsert_document_note_embedding(db, doc)


def _refresh_batch_counters(db: Session, batch_id: str | None) -> None:
    if not batch_id:
        return
    batch = db.get(BatchJob, batch_id)
    if not batch:
        return
    docs = db.scalars(select(Document).where(Document.batch_id == batch_id)).all()
    batch.total_files = len(docs)
    batch.completed_files = sum(1 for d in docs if d.status in {"approved", "rejected"})
    batch.flagged_files = sum(1 for d in docs if d.status == "needs_review")
    batch.failed_files = sum(1 for d in docs if d.status == "failed")
    if all(d.status in {"approved", "rejected", "failed"} for d in docs):
        batch.status = "completed"
    elif any(d.status == "needs_review" for d in docs):
        batch.status = "awaiting_human_review"
    else:
        batch.status = "processing"


def build_ingestion_graph(db: Session, trace_ctx: TraceContext | None = None):
    """
    Build the LangGraph supervisor workflow:
    supervisor -> extractor -> compliance -> (human_review [interrupt] | finalize) -> END
    """

    def supervisor_node(state: DocumentAuditState) -> dict[str, Any]:
        if state.get("error"):
            return {"next_agent": "finalize", "status": "failed"}
        if state.get("extracted") is None:
            return {"next_agent": "extractor", "status": "processing"}
        if state.get("compliance_report") is None:
            return {"next_agent": "compliance", "status": "processing"}
        if state.get("requires_human_review") and state.get("human_decision") is None:
            return {"next_agent": "human_review", "status": "needs_review"}
        return {"next_agent": "finalize"}

    def route_from_supervisor(state: DocumentAuditState) -> str:
        return state.get("next_agent", "finalize")

    def extractor_node(state: DocumentAuditState) -> dict[str, Any]:
        file_bytes = (
            base64.b64decode(state["file_bytes_b64"])
            if state.get("file_bytes_b64")
            else None
        )
        extracted, meta = run_extractor_agent(
            filename=state["filename"],
            content_type=state.get("content_type", "application/pdf"),
            raw_text=state.get("raw_text", ""),
            file_bytes=file_bytes,
        )
        if trace_ctx is not None:
            trace_ctx.record_step(
                db=db,
                agent_step="extractor_agent",
                model_name=meta["model_name"],
                prompt_tokens=meta["prompt_tokens"],
                completion_tokens=meta["completion_tokens"],
                latency_ms=meta["latency_ms"],
                input_payload={"filename": state["filename"]},
                output_payload=extracted.model_dump(mode="json"),
            )
        return {
            "extracted": extracted.model_dump(mode="json"),
            "extraction_mode": meta["extraction_mode"],
            "token_usage": (state.get("token_usage") or 0) + meta["total_tokens"],
        }

    def compliance_node(state: DocumentAuditState) -> dict[str, Any]:
        extracted = ExtractedDocument.model_validate(state["extracted"])
        report = run_compliance_agent(
            db=db,
            document_id=state["document_id"],
            extracted=extracted,
            company_id=state.get("company_id"),
            raw_text=state.get("raw_text"),
        )
        doc = db.get(Document, state["document_id"])
        if doc is not None:
            _persist_extracted_and_findings(
                db=db,
                doc=doc,
                extracted=extracted,
                report=report,
                extraction_mode=state.get("extraction_mode", "gemini"),
                trace_ctx=trace_ctx,
            )
            if report.requires_human_review:
                doc.status = "needs_review"
            _refresh_batch_counters(db, doc.batch_id)
            db.commit()

        if trace_ctx is not None:
            trace_ctx.record_step(
                db=db,
                agent_step="compliance_agent",
                model_name="deterministic-audit-rules",
                latency_ms=5,
                output_payload=report.model_dump(mode="json"),
            )
        return {
            "compliance_report": report.model_dump(mode="json"),
            "requires_human_review": report.requires_human_review,
        }

    def human_review_node(state: DocumentAuditState) -> dict[str, Any]:
        # Pause LangGraph execution cleanly until a human submits approve/reject in the UI
        decision_payload = interrupt(
            {
                "document_id": state["document_id"],
                "reason": state.get("compliance_report", {}).get("summary", "Requires human review"),
                "findings": state.get("compliance_report", {}).get("findings", []),
            }
        )
        return {
            "human_decision": decision_payload,
        }

    def finalize_node(state: DocumentAuditState) -> dict[str, Any]:
        doc = db.get(Document, state["document_id"])
        if doc is None:
            return {"status": "failed"}

        if state.get("error"):
            doc.status = "failed"
            _refresh_batch_counters(db, doc.batch_id)
            db.commit()
            return {"status": "failed"}

        decision = state.get("human_decision")
        if decision:
            action = decision.get("decision", "approve")
            doc.reviewed_by = decision.get("reviewer", "auditor@finaudit.ai")
            doc.human_review_notes = decision.get("review_notes")
            doc.reviewed_at = datetime.now(timezone.utc)

            if decision.get("corrected_invoice_number"):
                doc.invoice_number = decision["corrected_invoice_number"]
            if decision.get("corrected_subtotal") is not None:
                doc.subtotal = Decimal(str(decision["corrected_subtotal"]))
            if decision.get("corrected_total_tax") is not None:
                doc.total_tax = Decimal(str(decision["corrected_total_tax"]))
            if decision.get("corrected_total_amount") is not None:
                doc.total_amount = Decimal(str(decision["corrected_total_amount"]))
            if decision.get("corrected_payment_status"):
                doc.payment_status = decision["corrected_payment_status"]

            if action == "approve":
                doc.status = "approved"
                doc.requires_human_review = False
                for af in doc.audit_findings:
                    af.resolved = True
            else:
                doc.status = "rejected"
                doc.requires_human_review = False
            upsert_document_note_embedding(db, doc)
        else:
            doc.status = "approved"
            doc.requires_human_review = False

        _refresh_batch_counters(db, doc.batch_id)
        db.commit()
        return {"status": doc.status}

    builder = StateGraph(DocumentAuditState)
    builder.add_node("supervisor", supervisor_node)
    builder.add_node("extractor", extractor_node)
    builder.add_node("compliance", compliance_node)
    builder.add_node("human_review", human_review_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {
            "extractor": "extractor",
            "compliance": "compliance",
            "human_review": "human_review",
            "finalize": "finalize",
        },
    )
    builder.add_edge("extractor", "supervisor")
    builder.add_edge("compliance", "supervisor")
    builder.add_edge("human_review", "supervisor")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=_checkpointer)


def run_document_ingestion_graph(
    db: Session,
    document: Document,
    file_bytes: bytes | None = None,
) -> dict[str, Any]:
    """Run the LangGraph supervisor pipeline for an uploaded document."""
    thread_id = document.langgraph_thread_id or f"doc-{document.id}"
    document.langgraph_thread_id = thread_id
    document.status = "processing"
    db.commit()

    with start_trace(
        "document_ingestion",
        {"document_id": document.id, "filename": document.filename, "company_id": document.company_id},
        company_id=document.company_id,
    ) as trace_ctx:
        graph = build_ingestion_graph(db=db, trace_ctx=trace_ctx)
        initial_state: DocumentAuditState = {
            "document_id": document.id,
            "company_id": document.company_id,
            "filename": document.filename,
            "content_type": document.content_type,
            "raw_text": document.raw_text or "",
            "file_bytes_b64": base64.b64encode(file_bytes).decode("ascii") if file_bytes else None,
            "trace_id": trace_ctx.trace_id,
            "token_usage": 0,
        }
        config = {"configurable": {"thread_id": thread_id}}
        result = graph.invoke(initial_state, config=config)
        db.refresh(document)
        return {
            "document_id": document.id,
            "status": document.status,
            "requires_human_review": document.requires_human_review,
            "thread_id": thread_id,
            "trace_id": trace_ctx.trace_id,
            "graph_result": result,
        }


def resume_document_hitl_graph(
    db: Session,
    document: Document,
    decision_payload: dict[str, Any],
) -> tuple[Document, bool]:
    """
    Resume a paused HITL LangGraph execution via Command(resume=...).
    If the checkpoint is not in this process's MemorySaver (e.g., worker/API split),
    rehydrate state cleanly into the graph and finalize.
    """
    thread_id = document.langgraph_thread_id or f"doc-{document.id}"
    config = {"configurable": {"thread_id": thread_id}}

    with start_trace(
        "document_hitl_resume",
        {"document_id": document.id, "company_id": document.company_id},
        company_id=document.company_id,
    ) as trace_ctx:
        graph = build_ingestion_graph(db=db, trace_ctx=trace_ctx)
        snapshot = graph.get_state(config)
        resumed_via_checkpoint = bool(snapshot and snapshot.next)

        if resumed_via_checkpoint:
            graph.invoke(Command(resume=decision_payload), config=config)
        else:
            # Cross-process rehydration: invoke from supervisor with existing extracted & compliance state
            rehydrated_state: DocumentAuditState = {
                "document_id": document.id,
                "company_id": document.company_id,
                "filename": document.filename,
                "content_type": document.content_type,
                "extracted": document.extracted_json,
                "compliance_report": document.compliance_summary,
                "requires_human_review": True,
                "human_decision": decision_payload,
                "trace_id": trace_ctx.trace_id,
            }
            graph.invoke(rehydrated_state, config={"configurable": {"thread_id": f"{thread_id}-rehydrate"}})

    db.refresh(document)
    return document, resumed_via_checkpoint

