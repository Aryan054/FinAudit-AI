from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, LineItem, Vendor
from app.schemas.audit import ComplianceReport, FindingItem
from app.schemas.extraction import ExtractedDocument


def run_compliance_agent(
    db: Session,
    document_id: str,
    extracted: ExtractedDocument,
    company_id: str | None = None,
) -> ComplianceReport:
    """
    Compliance & Anomaly Agent:
    1. Cross-checks extracted math (line items -> subtotal, tax breakdown -> total_tax, subtotal + tax == total).
    2. Flags duplicate invoice numbers in PostgreSQL.
    3. Detects unusual pricing spikes compared to historical vendor line items / totals.
    4. Flags low extraction confidence or missing critical fields for Human-in-the-Loop review.
    """
    settings = get_settings()
    tolerance = Decimal(str(settings.math_tolerance))
    findings: list[FindingItem] = []

    math_verified = True
    duplicate_detected = False
    price_spike_detected = False

    # 1a. Subtotal + Total Tax == Total Amount
    expected_total = extracted.subtotal + extracted.tax_breakdown.total_tax
    total_diff = abs(extracted.total_amount - expected_total)
    if total_diff > tolerance:
        math_verified = False
        findings.append(
            FindingItem(
                rule_code="MATH_TOTAL_MISMATCH",
                severity="high",
                message=(
                    f"Subtotal ({extracted.subtotal}) + Tax ({extracted.tax_breakdown.total_tax}) = "
                    f"{expected_total}, which differs from stated Total ({extracted.total_amount}) by {total_diff}."
                ),
                details={
                    "subtotal": str(extracted.subtotal),
                    "total_tax": str(extracted.tax_breakdown.total_tax),
                    "expected_total": str(expected_total),
                    "stated_total": str(extracted.total_amount),
                    "discrepancy": str(total_diff),
                },
            )
        )

    # 1b. CGST + SGST + IGST + Other Tax == Total Tax
    tax_parts_sum = (
        extracted.tax_breakdown.cgst
        + extracted.tax_breakdown.sgst
        + extracted.tax_breakdown.igst
        + extracted.tax_breakdown.other_tax
    )
    tax_component_diff = abs(extracted.tax_breakdown.total_tax - tax_parts_sum)
    if tax_parts_sum > Decimal("0.00") and tax_component_diff > tolerance:
        math_verified = False
        findings.append(
            FindingItem(
                rule_code="TAX_BREAKDOWN_MISMATCH",
                severity="high",
                message=(
                    f"Sum of tax components ({tax_parts_sum}) differs from stated total_tax "
                    f"({extracted.tax_breakdown.total_tax}) by {tax_component_diff}."
                ),
                details={
                    "cgst": str(extracted.tax_breakdown.cgst),
                    "sgst": str(extracted.tax_breakdown.sgst),
                    "igst": str(extracted.tax_breakdown.igst),
                    "other_tax": str(extracted.tax_breakdown.other_tax),
                    "stated_total_tax": str(extracted.tax_breakdown.total_tax),
                    "discrepancy": str(tax_component_diff),
                },
            )
        )

    # 1c. Line items sum == Subtotal
    if extracted.line_items:
        items_sum = sum((item.line_total for item in extracted.line_items), Decimal("0.00"))
        subtotal_diff = abs(extracted.subtotal - items_sum)
        if extracted.subtotal > Decimal("0.00") and subtotal_diff > tolerance:
            math_verified = False
            findings.append(
                FindingItem(
                    rule_code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                    severity="medium",
                    message=(
                        f"Sum of line items ({items_sum}) differs from stated subtotal "
                        f"({extracted.subtotal}) by {subtotal_diff}."
                    ),
                    details={
                        "line_items_sum": str(items_sum),
                        "stated_subtotal": str(extracted.subtotal),
                        "discrepancy": str(subtotal_diff),
                    },
                )
            )

    tax_discrepancy = max(total_diff, tax_component_diff)

    # 2. Duplicate invoice number detection in PostgreSQL (scoped by company_id)
    if extracted.invoice_number:
        dup_filters = [
            Document.id != document_id,
            func.lower(Document.invoice_number) == extracted.invoice_number.strip().lower(),
            Document.status != "rejected",
        ]
        if company_id:
            dup_filters.append(Document.company_id == company_id)
        dup_stmt = (
            select(Document.id, Document.invoice_number, Vendor.name)
            .outerjoin(Vendor, Vendor.id == Document.vendor_id)
            .where(*dup_filters)
        )
        duplicates = db.execute(dup_stmt).all()
        if duplicates:
            duplicate_detected = True
            findings.append(
                FindingItem(
                    rule_code="DUPLICATE_INVOICE_NUMBER",
                    severity="critical",
                    message=(
                        f"Duplicate invoice number '{extracted.invoice_number}' already exists "
                        f"in database (document {duplicates[0].id})."
                    ),
                    details={
                        "invoice_number": extracted.invoice_number,
                        "existing_document_ids": [d.id for d in duplicates],
                    },
                )
            )

    # 3. Unusual pricing spike detection against historical vendor records (scoped by company_id)
    normalized_vendor = extracted.vendor.name.strip().lower()
    vendor_stmt = select(Vendor).where(Vendor.normalized_name == normalized_vendor)
    if company_id:
        vendor_stmt = vendor_stmt.where(Vendor.company_id == company_id)
    existing_vendor = db.scalar(vendor_stmt)
    if existing_vendor:
        hist_avg_total = db.scalar(
            select(func.avg(Document.total_amount)).where(
                Document.vendor_id == existing_vendor.id,
                Document.id != document_id,
                Document.status.in_(["approved", "needs_review"]),
                Document.total_amount > 0,
            )
        )
        if hist_avg_total is not None:
            hist_avg_dec = Decimal(str(hist_avg_total))
            multiplier = Decimal(str(settings.price_spike_multiplier))
            if hist_avg_dec > Decimal("0.00") and extracted.total_amount > hist_avg_dec * multiplier:
                price_spike_detected = True
                ratio = (extracted.total_amount / hist_avg_dec).quantize(Decimal("0.01"))
                findings.append(
                    FindingItem(
                        rule_code="VENDOR_PRICE_SPIKE",
                        severity="high",
                        message=(
                            f"Invoice total ({extracted.total_amount}) is {ratio}x higher than "
                            f"historical average ({hist_avg_dec.quantize(Decimal('0.01'))}) for vendor '{existing_vendor.name}'."
                        ),
                        details={
                            "vendor_id": existing_vendor.id,
                            "historical_avg_total": str(hist_avg_dec.quantize(Decimal("0.01"))),
                            "current_total": str(extracted.total_amount),
                            "spike_multiplier": str(ratio),
                        },
                    )
                )

        # Also check per-line-item unit price spikes for matching descriptions
        for item in extracted.line_items:
            hist_item_avg = db.scalar(
                select(func.avg(LineItem.unit_price))
                .join(Document, Document.id == LineItem.document_id)
                .where(
                    Document.vendor_id == existing_vendor.id,
                    Document.id != document_id,
                    func.lower(LineItem.description) == item.description.strip().lower(),
                    LineItem.unit_price > 0,
                )
            )
            if hist_item_avg is not None:
                hist_item_dec = Decimal(str(hist_item_avg))
                if hist_item_dec > Decimal("0.00") and item.unit_price > hist_item_dec * Decimal(
                    str(settings.price_spike_multiplier)
                ):
                    price_spike_detected = True
                    findings.append(
                        FindingItem(
                            rule_code="LINE_ITEM_PRICE_SPIKE",
                            severity="high",
                            message=(
                                f"Line item '{item.description}' unit price ({item.unit_price}) spiked above "
                                f"historical average ({hist_item_dec.quantize(Decimal('0.01'))})."
                            ),
                            details={
                                "description": item.description,
                                "unit_price": str(item.unit_price),
                                "historical_avg_unit_price": str(hist_item_dec.quantize(Decimal("0.01"))),
                            },
                        )
                    )

    # 4. Confidence & missing critical fields check
    if extracted.confidence_score < settings.confidence_threshold:
        findings.append(
            FindingItem(
                rule_code="LOW_EXTRACTION_CONFIDENCE",
                severity="medium",
                message=(
                    f"Extraction confidence ({extracted.confidence_score:.2f}) is below threshold "
                    f"({settings.confidence_threshold:.2f})."
                ),
                details={
                    "confidence_score": extracted.confidence_score,
                    "threshold": settings.confidence_threshold,
                },
            )
        )

    if not extracted.invoice_number or extracted.total_amount <= Decimal("0.00"):
        findings.append(
            FindingItem(
                rule_code="MISSING_CRITICAL_FIELDS",
                severity="medium",
                message="Missing invoice number or zero/missing total amount.",
                details={
                    "has_invoice_number": bool(extracted.invoice_number),
                    "total_amount": str(extracted.total_amount),
                },
            )
        )

    requires_human_review = len(findings) > 0
    passed = not requires_human_review

    if passed:
        summary = "All math, duplicate, price-spike, and confidence checks passed."
    else:
        codes = ", ".join(f.rule_code for f in findings)
        summary = f"Flagged for HITL review ({len(findings)} finding(s): {codes})."

    return ComplianceReport(
        passed=passed,
        requires_human_review=requires_human_review,
        math_verified=math_verified,
        duplicate_detected=duplicate_detected,
        price_spike_detected=price_spike_detected,
        tax_discrepancy=tax_discrepancy,
        findings=findings,
        summary=summary,
    )

