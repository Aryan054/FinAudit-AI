from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, LineItem, Vendor
from app.schemas.audit import ComplianceReport, FindingItem
from app.schemas.extraction import ExtractedDocument


GSTIN_REGEX = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$")


def _normalize_invoice_number(inv: str) -> str:
    return re.sub(r"[^a-z0-9]", "", inv.strip().lower())


def _extract_declared_rate(raw_text: str | None, label: str) -> Decimal | None:
    if not raw_text:
        return None
    prefix = "(?<![CSI])" if label.upper() == "GST" else r"\b"
    m = re.search(rf"{prefix}{label}\s*(?:@|\(|at)?\s*(\d+(?:\.\d+)?)\s*%", raw_text, re.IGNORECASE)
    if not m:
        return None
    return Decimal(m.group(1))


def _extract_bank_amount(raw_text: str | None, label_pattern: str) -> Decimal | None:
    if not raw_text:
        return None
    m = re.search(
        rf"{label_pattern}\s*(?:[:\-]|\s)\s*[^\d\n\r\-]*(-?[\d,]+(?:\.\d+)?)",
        raw_text,
        re.IGNORECASE,
    )
    if not m:
        return None
    try:
        return Decimal(m.group(1).replace(",", ""))
    except Exception:
        return None


def run_compliance_agent(
    db: Session,
    document_id: str,
    extracted: ExtractedDocument,
    company_id: str | None = None,
    raw_text: str | None = None,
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

    total_diff = Decimal("0.00")
    tax_component_diff = Decimal("0.00")
    gst_rate_discrepancy = Decimal("0.00")
    bank_balance_discrepancy = Decimal("0.00")

    if extracted.document_type != "bank_statement":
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

        # 1c. Invoice-only line item math & subtotal reconciliation
        # (Skip for bank statements whose rows represent credits/debits rather than invoice line items.)
        if extracted.document_type == "invoice" and extracted.line_items:
            for item in extracted.line_items:
                if item.quantity > Decimal("0.00") and item.unit_price > Decimal("0.00"):
                    expected_line = (item.quantity * item.unit_price).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    line_diff = abs(item.line_total - expected_line)
                    if line_diff > tolerance:
                        math_verified = False
                        findings.append(
                            FindingItem(
                                rule_code="LINE_ITEM_MATH_MISMATCH",
                                severity="medium",
                                message=(
                                    f"Line item '{item.description}': {item.quantity} x {item.unit_price} = "
                                    f"{expected_line}, which differs from stated line total ({item.line_total}) by {line_diff}."
                                ),
                                details={
                                    "description": item.description,
                                    "quantity": str(item.quantity),
                                    "unit_price": str(item.unit_price),
                                    "expected_line_total": str(expected_line),
                                    "stated_line_total": str(item.line_total),
                                    "discrepancy": str(line_diff),
                                },
                            )
                        )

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

        # 1d. Stated GST percentage rate verification (e.g. CGST @ 9%, SGST @ 9%, IGST @ 18% vs subtotal)
        if extracted.subtotal > Decimal("0.00"):
            rate_checks = [
                (
                    "CGST",
                    _extract_declared_rate(raw_text, "CGST")
                    or extracted.tax_breakdown.cgst_rate,
                    extracted.tax_breakdown.cgst,
                ),
                (
                    "SGST",
                    _extract_declared_rate(raw_text, "SGST")
                    or extracted.tax_breakdown.sgst_rate,
                    extracted.tax_breakdown.sgst,
                ),
                (
                    "IGST",
                    _extract_declared_rate(raw_text, "IGST")
                    or extracted.tax_breakdown.igst_rate,
                    extracted.tax_breakdown.igst,
                ),
            ]
            expected_tax_from_rates = Decimal("0.00")
            any_rate_checked = False
            for tax_label, rate_pct, stated_tax_val in rate_checks:
                if rate_pct is not None and rate_pct > Decimal("0.00"):
                    any_rate_checked = True
                    expected_component = (extracted.subtotal * rate_pct / Decimal("100")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    expected_tax_from_rates += expected_component
                    comp_diff = abs(stated_tax_val - expected_component)
                    if comp_diff > tolerance:
                        math_verified = False
                        findings.append(
                            FindingItem(
                                rule_code="GST_RATE_CALCULATION_MISMATCH",
                                severity="high",
                                message=(
                                    f"{tax_label} @ {rate_pct}% on subtotal ({extracted.subtotal}) should be "
                                    f"{expected_component}, but invoice states {stated_tax_val} (discrepancy: {comp_diff})."
                                ),
                                details={
                                    "tax_component": tax_label,
                                    "rate_percent": str(rate_pct),
                                    "subtotal": str(extracted.subtotal),
                                    "expected_amount": str(expected_component),
                                    "stated_amount": str(stated_tax_val),
                                    "discrepancy": str(comp_diff),
                                },
                            )
                        )
            if any_rate_checked:
                gst_rate_discrepancy = abs(extracted.tax_breakdown.total_tax - expected_tax_from_rates)
            else:
                combined_gst_rate = _extract_declared_rate(raw_text, "GST")
                if combined_gst_rate is not None and combined_gst_rate > Decimal("0.00"):
                    expected_gst = (extracted.subtotal * combined_gst_rate / Decimal("100")).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    gst_rate_discrepancy = abs(extracted.tax_breakdown.total_tax - expected_gst)
                    if gst_rate_discrepancy > tolerance:
                        math_verified = False
                        findings.append(
                            FindingItem(
                                rule_code="GST_RATE_CALCULATION_MISMATCH",
                                severity="high",
                                message=(
                                    f"GST @ {combined_gst_rate}% on subtotal ({extracted.subtotal}) should be "
                                    f"{expected_gst}, but invoice states {extracted.tax_breakdown.total_tax} "
                                    f"(discrepancy: {gst_rate_discrepancy})."
                                ),
                                details={
                                    "tax_component": "GST",
                                    "rate_percent": str(combined_gst_rate),
                                    "subtotal": str(extracted.subtotal),
                                    "expected_amount": str(expected_gst),
                                    "stated_amount": str(extracted.tax_breakdown.total_tax),
                                    "discrepancy": str(gst_rate_discrepancy),
                                },
                            )
                        )

    # 1e. Bank statement balance reconciliation: opening_balance + total_credits - total_debits == closing_balance
    if extracted.document_type == "bank_statement":
        opening_bal = (
            extracted.opening_balance
            if extracted.opening_balance is not None
            else _extract_bank_amount(raw_text, r"Opening\s*Balance")
        )
        credits_val = (
            extracted.total_credits
            if extracted.total_credits is not None
            else _extract_bank_amount(raw_text, r"Total\s*Credits")
        )
        debits_val = (
            extracted.total_debits
            if extracted.total_debits is not None
            else _extract_bank_amount(raw_text, r"Total\s*Debits")
        )
        closing_bal = (
            extracted.closing_balance
            if extracted.closing_balance is not None
            else (
                _extract_bank_amount(raw_text, r"Declared\s*Closing\s*Balance")
                or _extract_bank_amount(raw_text, r"(?<!Expected\s)Closing\s*Balance")
            )
        )
        if (
            opening_bal is not None
            and credits_val is not None
            and debits_val is not None
            and closing_bal is not None
        ):
            expected_closing = opening_bal + credits_val - debits_val
            bank_balance_discrepancy = abs(closing_bal - expected_closing)
            if bank_balance_discrepancy > tolerance:
                math_verified = False
                findings.append(
                    FindingItem(
                        rule_code="BANK_STATEMENT_BALANCE_MISMATCH",
                        severity="high",
                        message=(
                            f"Opening ({opening_bal}) + Credits ({credits_val}) - Debits ({debits_val}) = "
                            f"{expected_closing}, which differs from declared Closing Balance ({closing_bal}) "
                            f"by {bank_balance_discrepancy}."
                        ),
                        details={
                            "opening_balance": str(opening_bal),
                            "total_credits": str(credits_val),
                            "total_debits": str(debits_val),
                            "expected_closing_balance": str(expected_closing),
                            "declared_closing_balance": str(closing_bal),
                            "discrepancy": str(bank_balance_discrepancy),
                        },
                    )
                )

    tax_discrepancy = max(total_diff, tax_component_diff, gst_rate_discrepancy, bank_balance_discrepancy)

    # 2. Duplicate invoice number & file hash detection in PostgreSQL (scoped by company_id)
    current_doc = db.get(Document, document_id)
    if extracted.invoice_number:
        norm_inv = _normalize_invoice_number(extracted.invoice_number)
        dup_filters = [
            Document.id != document_id,
            Document.invoice_number.is_not(None),
            Document.status != "rejected",
        ]
        if company_id:
            dup_filters.append(Document.company_id == company_id)
        if current_doc is not None and current_doc.created_at is not None:
            dup_filters.append(
                (Document.created_at < current_doc.created_at)
                | ((Document.created_at == current_doc.created_at) & (Document.id < document_id))
            )
        dup_stmt = (
            select(Document.id, Document.invoice_number, Vendor.name)
            .outerjoin(Vendor, Vendor.id == Document.vendor_id)
            .where(*dup_filters)
        )
        candidates = db.execute(dup_stmt).all()
        duplicates = [
            d
            for d in candidates
            if d.invoice_number and _normalize_invoice_number(d.invoice_number) == norm_inv
        ]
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

    if current_doc is not None and current_doc.file_sha256:
        hash_filters = [
            Document.id != document_id,
            Document.file_sha256 == current_doc.file_sha256,
            Document.status != "rejected",
        ]
        if company_id:
            hash_filters.append(Document.company_id == company_id)
        if current_doc.created_at is not None:
            hash_filters.append(
                (Document.created_at < current_doc.created_at)
                | ((Document.created_at == current_doc.created_at) & (Document.id < document_id))
            )
        hash_dups = db.execute(select(Document.id, Document.filename).where(*hash_filters)).all()
        if hash_dups and not duplicate_detected:
            duplicate_detected = True
            findings.append(
                FindingItem(
                    rule_code="DUPLICATE_FILE_HASH",
                    severity="critical",
                    message=(
                        f"Exact duplicate file content (SHA-256) already uploaded as "
                        f"'{hash_dups[0].filename}' (document {hash_dups[0].id})."
                    ),
                    details={
                        "file_sha256": current_doc.file_sha256,
                        "existing_document_ids": [d.id for d in hash_dups],
                    },
                )
            )

    # 3. Unusual pricing spike detection against historical vendor records (scoped by company_id)
    normalized_vendor = extracted.vendor.name.strip().lower()
    vendor_stmt = select(Vendor).where(Vendor.normalized_name == normalized_vendor)
    if company_id:
        vendor_stmt = vendor_stmt.where(Vendor.company_id == company_id)
    existing_vendor = db.scalar(vendor_stmt)
    if existing_vendor and extracted.document_type == "invoice":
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

    vendor_gstin = (extracted.vendor.gstin or "").strip()
    if extracted.document_type == "invoice" and vendor_gstin.upper() in {"", "N/A", "NA", "NONE", "NULL", "-"}:
        findings.append(
            FindingItem(
                rule_code="MISSING_VENDOR_GSTIN",
                severity="high",
                message="Vendor GSTIN is missing on invoice; manual review required before approval.",
                details={
                    "vendor_name": extracted.vendor.name,
                    "document_type": extracted.document_type,
                },
            )
        )
    elif (
        extracted.document_type == "invoice"
        and extracted.currency.upper() == "INR"
        and vendor_gstin
        and not GSTIN_REGEX.match(vendor_gstin.upper())
    ):
        findings.append(
            FindingItem(
                rule_code="INVALID_VENDOR_GSTIN_FORMAT",
                severity="medium",
                message=f"Vendor GSTIN '{vendor_gstin}' does not match standard 15-character Indian GSTIN format.",
                details={
                    "vendor_name": extracted.vendor.name,
                    "gstin": vendor_gstin,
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

