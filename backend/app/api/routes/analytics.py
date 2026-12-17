from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_user
from app.config import get_settings
from app.db.models import Document, ObservabilityMetric, User, Vendor
from app.db.session import get_db
from app.schemas.api import (
    DashboardOverviewResponse,
    ObservabilitySummaryResponse,
    VendorAnalyticsItem,
)
from app.services.observability import is_langfuse_configured

router = APIRouter(prefix="/analytics", tags=["Analytics & Observability"])

DUPLICATE_RULE_CODES = {"DUPLICATE_INVOICE_NUMBER", "DUPLICATE_FILE_HASH"}


def _is_unresolved_duplicate(doc: Document) -> bool:
    if doc.status == "rejected":
        return True
    return any(
        not af.resolved and af.rule_code in DUPLICATE_RULE_CODES
        for af in (doc.audit_findings or [])
    )


@router.get("/overview", response_model=DashboardOverviewResponse)
def get_dashboard_overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cid = current_user.company_id
    total_docs = db.scalar(select(func.count(Document.id)).where(Document.company_id == cid)) or 0
    pending_review = (
        db.scalar(
            select(func.count(Document.id)).where(
                Document.company_id == cid, Document.status == "needs_review"
            )
        )
        or 0
    )
    approved_docs = (
        db.scalar(
            select(func.count(Document.id)).where(
                Document.company_id == cid, Document.status == "approved"
            )
        )
        or 0
    )
    rejected_docs = (
        db.scalar(
            select(func.count(Document.id)).where(
                Document.company_id == cid, Document.status == "rejected"
            )
        )
        or 0
    )
    all_active_docs = db.scalars(
        select(Document)
        .options(joinedload(Document.vendor), joinedload(Document.audit_findings))
        .where(Document.company_id == cid, Document.status != "rejected")
    ).unique().all()
    non_dup_docs = [d for d in all_active_docs if not _is_unresolved_duplicate(d)]

    total_val = sum((d.total_amount or Decimal("0.00") for d in non_dup_docs), Decimal("0.00"))
    total_disc = db.scalar(
        select(func.coalesce(func.sum(Document.tax_discrepancy), 0)).where(
            Document.company_id == cid
        )
    ) or Decimal("0.00")
    avg_conf = (
        db.scalar(
            select(func.coalesce(func.avg(Document.confidence_score), 0.0)).where(
                Document.company_id == cid,
                Document.status.notin_(["queued", "processing", "failed"]),
            )
        )
        or 0.0
    )

    today = date.today()
    overdue_docs = [
        d
        for d in non_dup_docs
        if d.payment_status == "overdue"
        or (d.payment_status == "unpaid" and d.due_date is not None and d.due_date < today)
    ]
    overdue_count = len(overdue_docs)
    overdue_value = sum((d.total_amount or Decimal("0.00") for d in overdue_docs), Decimal("0.00"))

    vendor_agg: dict[str, dict] = {}
    for d in non_dup_docs:
        if not d.vendor:
            continue
        vname = d.vendor.name
        entry = vendor_agg.setdefault(
            vname,
            {"vendor": vname, "documents": 0, "total_amount": 0.0, "tax_discrepancy": 0.0},
        )
        entry["documents"] += 1
        entry["total_amount"] += float(d.total_amount or 0)
        entry["tax_discrepancy"] += float(d.tax_discrepancy or 0)

    vendor_breakdown = sorted(
        vendor_agg.values(), key=lambda x: x["total_amount"], reverse=True
    )[:10]

    status_rows = db.execute(
        select(Document.status.label("status"), func.count(Document.id).label("count"))
        .where(Document.company_id == cid)
        .group_by(Document.status)
    ).all()

    monthly_map: dict[str, dict] = defaultdict(
        lambda: {"total_amount": 0.0, "total_tax": 0.0, "count": 0}
    )
    for d in non_dup_docs:
        ref_date = d.invoice_date or (d.created_at.date() if d.created_at else today)
        month_key = ref_date.strftime("%Y-%m")
        monthly_map[month_key]["total_amount"] += float(d.total_amount or 0)
        monthly_map[month_key]["total_tax"] += float(d.total_tax or 0)
        monthly_map[month_key]["count"] += 1

    monthly_spending = [
        {
            "month": m,
            "total_amount": round(vals["total_amount"], 2),
            "total_tax": round(vals["total_tax"], 2),
            "count": vals["count"],
        }
        for m, vals in sorted(monthly_map.items())
    ]

    return DashboardOverviewResponse(
        total_documents=total_docs,
        pending_review=pending_review,
        approved_documents=approved_docs,
        rejected_documents=rejected_docs,
        overdue_count=overdue_count,
        overdue_value=Decimal(str(overdue_value)),
        total_audited_value=Decimal(str(total_val)),
        total_tax_discrepancy=Decimal(str(total_disc)),
        avg_confidence=round(float(avg_conf), 3),
        vendor_breakdown=vendor_breakdown,
        monthly_spending=monthly_spending,
        status_breakdown=[{"status": r.status, "count": r.count} for r in status_rows],
    )


@router.get("/vendors", response_model=list[VendorAnalyticsItem])
def get_vendor_analytics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Per-vendor spend, invoice count, overdue payments, and repeat audit findings for user's company."""
    vendors = db.scalars(
        select(Vendor)
        .options(joinedload(Vendor.documents).joinedload(Document.audit_findings))
        .where(Vendor.company_id == current_user.company_id)
        .order_by(Vendor.name.asc())
    ).unique().all()

    today = date.today()
    items: list[VendorAnalyticsItem] = []
    for v in vendors:
        company_docs = [d for d in v.documents if d.company_id == current_user.company_id]
        dup_docs = [
            d
            for d in company_docs
            if d.status != "rejected" and _is_unresolved_duplicate(d)
        ]
        docs = [d for d in company_docs if not _is_unresolved_duplicate(d)]
        total_spend = sum((d.total_amount or Decimal("0.00") for d in docs), Decimal("0.00"))
        overdue_docs = [
            d
            for d in docs
            if d.payment_status == "overdue"
            or (d.payment_status == "unpaid" and d.due_date is not None and d.due_date < today)
        ]
        overdue_val = sum((d.total_amount or Decimal("0.00") for d in overdue_docs), Decimal("0.00"))
        tax_disc = sum((d.tax_discrepancy or Decimal("0.00") for d in company_docs), Decimal("0.00"))
        findings_count = sum(len(d.audit_findings) for d in company_docs)

        recent = sorted(
            company_docs,
            key=lambda d: d.invoice_date or (d.created_at.date() if d.created_at else today),
            reverse=True,
        )[:5]

        items.append(
            VendorAnalyticsItem(
                vendor_id=v.id,
                vendor_name=v.name,
                gstin=v.gstin,
                invoice_count=len(company_docs),
                duplicate_count=len(dup_docs),
                total_spend=total_spend,
                overdue_count=len(overdue_docs),
                overdue_value=overdue_val,
                total_tax_discrepancy=tax_disc,
                audit_findings_count=findings_count,
                recent_invoices=[
                    {
                        "document_id": d.id,
                        "invoice_number": d.invoice_number,
                        "invoice_date": d.invoice_date.isoformat() if d.invoice_date else None,
                        "due_date": d.due_date.isoformat() if d.due_date else None,
                        "payment_status": d.payment_status,
                        "total_amount": float(d.total_amount or 0),
                        "status": d.status,
                        "findings_count": len(d.audit_findings),
                        "is_duplicate": d.status != "rejected" and _is_unresolved_duplicate(d),
                    }
                    for d in recent
                ],
            )
        )

    items.sort(key=lambda item: item.total_spend, reverse=True)
    return items


@router.get("/observability", response_model=ObservabilitySummaryResponse)
def get_observability_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    cid = current_user.company_id
    total_traces = (
        db.scalar(
            select(func.count(func.distinct(ObservabilityMetric.trace_id))).where(
                ObservabilityMetric.company_id == cid
            )
        )
        or 0
    )
    total_tokens = (
        db.scalar(
            select(func.coalesce(func.sum(ObservabilityMetric.total_tokens), 0)).where(
                ObservabilityMetric.company_id == cid
            )
        )
        or 0
    )
    avg_latency = (
        db.scalar(
            select(func.coalesce(func.avg(ObservabilityMetric.latency_ms), 0.0)).where(
                ObservabilityMetric.company_id == cid
            )
        )
        or 0.0
    )
    failed_steps = (
        db.scalar(
            select(func.count(ObservabilityMetric.id)).where(
                ObservabilityMetric.company_id == cid,
                ObservabilityMetric.status != "success",
            )
        )
        or 0
    )

    recent = db.scalars(
        select(ObservabilityMetric)
        .where(ObservabilityMetric.company_id == cid)
        .order_by(ObservabilityMetric.created_at.desc())
        .limit(25)
    ).all()

    return ObservabilitySummaryResponse(
        langfuse_enabled=settings.langfuse_enabled,
        langfuse_configured=is_langfuse_configured(),
        langfuse_host=settings.langfuse_host,
        total_traces=total_traces,
        total_tokens=int(total_tokens),
        avg_latency_ms=round(float(avg_latency), 2),
        failed_steps=failed_steps,
        recent_metrics=[
            {
                "id": m.id,
                "trace_id": m.trace_id,
                "workflow": m.workflow,
                "agent_step": m.agent_step,
                "model_name": m.model_name,
                "total_tokens": m.total_tokens,
                "latency_ms": m.latency_ms,
                "status": m.status,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in recent
        ],
    )
