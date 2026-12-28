from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_user
from app.config import get_settings
from app.db.models import AuditFinding, Company, Document, ObservabilityMetric, User, Vendor
from app.db.session import get_db
from app.schemas.api import (
    AuditFindingDetailOut,
    DashboardOverviewResponse,
    ObservabilitySummaryResponse,
    RiskSeveritySummary,
    VendorAnalyticsItem,
    WorkspaceSettingsResponse,
)
from app.services.audit_insights import (
    SEVERITY_ACTION_SUMMARY,
    SEVERITY_ORDER,
    compute_finding_financial_impact,
    get_action_required,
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

    all_company_docs = db.scalars(
        select(Document)
        .options(joinedload(Document.vendor), joinedload(Document.audit_findings))
        .where(Document.company_id == cid)
    ).unique().all()

    severity_buckets: dict[str, dict[str, Any]] = {
        sev: {
            "severity": sev,
            "count": 0,
            "unresolved_count": 0,
            "financial_impact": Decimal("0.00"),
            "action_required": SEVERITY_ACTION_SUMMARY[sev],
        }
        for sev in ("critical", "high", "medium", "low")
    }
    doc_exposure_map: dict[str, Decimal] = {}
    action_candidates: list[dict[str, Any]] = []
    total_findings_count = 0
    unresolved_findings_count = 0

    for d in all_company_docs:
        for af in d.audit_findings or []:
            total_findings_count += 1
            sev = af.severity if af.severity in severity_buckets else "medium"
            impact = compute_finding_financial_impact(af.rule_code, af.details, d.total_amount)
            bucket = severity_buckets[sev]
            bucket["count"] += 1
            if not af.resolved:
                unresolved_findings_count += 1
                bucket["unresolved_count"] += 1
                bucket["financial_impact"] += impact
                prev_doc_exp = doc_exposure_map.get(d.id, Decimal("0.00"))
                doc_exp = max(abs(d.total_amount or Decimal("0.00")), impact)
                if doc_exp > prev_doc_exp:
                    doc_exposure_map[d.id] = doc_exp
                action_candidates.append(
                    {
                        "finding_id": af.id,
                        "document_id": d.id,
                        "invoice_number": d.invoice_number or d.filename,
                        "vendor_name": d.vendor.name if d.vendor else "Unidentified Vendor",
                        "rule_code": af.rule_code,
                        "severity": sev,
                        "financial_impact": float(impact),
                        "action_required": get_action_required(af.rule_code, af.resolved),
                        "document_status": d.status,
                    }
                )

    total_exposure_value = sum(doc_exposure_map.values(), Decimal("0.00"))
    findings_by_severity = [
        RiskSeveritySummary(**bucket)
        for bucket in severity_buckets.values()
        if bucket["count"] > 0
    ]
    action_candidates.sort(
        key=lambda item: (SEVERITY_ORDER.get(item["severity"], 9), -item["financial_impact"])
    )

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
        total_findings_count=total_findings_count,
        unresolved_findings_count=unresolved_findings_count,
        total_exposure_value=total_exposure_value,
        findings_by_severity=findings_by_severity,
        top_risk_actions=action_candidates[:5],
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
        unresolved_findings = [
            (d, af)
            for d in company_docs
            for af in (d.audit_findings or [])
            if not af.resolved
        ]
        vendor_doc_exposure: dict[str, Decimal] = {}
        highest_sev: str | None = None
        top_action: str | None = None
        best_rank = 99
        best_impact = Decimal("-1.00")
        for d, af in unresolved_findings:
            impact = compute_finding_financial_impact(af.rule_code, af.details, d.total_amount)
            doc_exp = max(abs(d.total_amount or Decimal("0.00")), impact)
            if doc_exp > vendor_doc_exposure.get(d.id, Decimal("0.00")):
                vendor_doc_exposure[d.id] = doc_exp
            rank = SEVERITY_ORDER.get(af.severity, 9)
            if rank < best_rank or (rank == best_rank and impact > best_impact):
                best_rank = rank
                best_impact = impact
                highest_sev = af.severity
                top_action = get_action_required(af.rule_code, af.resolved)
        risk_exposure_value = sum(vendor_doc_exposure.values(), Decimal("0.00"))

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
                risk_exposure_value=risk_exposure_value,
                highest_severity=highest_sev,
                recommended_action=top_action,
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


@router.get("/findings", response_model=list[AuditFindingDetailOut])
def list_audit_findings(
    severity: str | None = None,
    resolved: bool | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """All audit findings with financial exposure, severity, and concrete action required."""
    stmt = (
        select(AuditFinding)
        .join(Document, AuditFinding.document_id == Document.id)
        .options(joinedload(AuditFinding.document).joinedload(Document.vendor))
        .where(Document.company_id == current_user.company_id)
    )
    if severity:
        stmt = stmt.where(AuditFinding.severity == severity)
    if resolved is not None:
        stmt = stmt.where(AuditFinding.resolved == resolved)

    findings = db.scalars(stmt).unique().all()

    rows: list[AuditFindingDetailOut] = []
    for af in findings:
        doc = af.document
        if not doc:
            continue
        impact = compute_finding_financial_impact(af.rule_code, af.details, doc.total_amount)
        rows.append(
            AuditFindingDetailOut(
                id=af.id,
                document_id=doc.id,
                filename=doc.filename,
                document_type=doc.document_type,
                document_status=doc.status,
                invoice_number=doc.invoice_number,
                invoice_date=doc.invoice_date,
                due_date=doc.due_date,
                document_amount=doc.total_amount or Decimal("0.00"),
                vendor_id=doc.vendor_id,
                vendor_name=doc.vendor.name if doc.vendor else None,
                vendor_gstin=doc.vendor.gstin if doc.vendor else None,
                rule_code=af.rule_code,
                severity=af.severity,
                message=af.message,
                details=af.details,
                financial_impact=impact,
                action_required=get_action_required(af.rule_code, af.resolved),
                resolved=af.resolved,
                created_at=af.created_at,
            )
        )

    rows.sort(
        key=lambda item: (
            item.resolved,
            SEVERITY_ORDER.get(item.severity, 9),
            -float(item.financial_impact),
        )
    )
    return rows


@router.get("/settings", response_model=WorkspaceSettingsResponse)
def get_workspace_settings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Company, user, compliance thresholds, and runtime configuration summary."""
    settings = get_settings()
    company = db.get(Company, current_user.company_id)
    users_count = (
        db.scalar(
            select(func.count(User.id)).where(User.company_id == current_user.company_id)
        )
        or 1
    )
    return WorkspaceSettingsResponse(
        company_id=current_user.company_id,
        company_name=company.name if company else "Workspace Company",
        user_email=current_user.email,
        user_name=current_user.name,
        user_role=current_user.role,
        environment=settings.environment,
        gemini_model=settings.gemini_model,
        gemini_configured=bool(settings.gemini_api_key.strip()),
        confidence_threshold=settings.confidence_threshold,
        math_tolerance=settings.math_tolerance,
        price_spike_multiplier=settings.price_spike_multiplier,
        rate_limit_requests=settings.rate_limit_requests,
        rate_limit_window_seconds=settings.rate_limit_window_seconds,
        langfuse_enabled=settings.langfuse_enabled,
        langfuse_configured=is_langfuse_configured(),
        langfuse_host=settings.langfuse_host,
        users_count=int(users_count),
    )
