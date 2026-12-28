from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

DISCREPANCY_RULES = {
    "MATH_TOTAL_MISMATCH",
    "TAX_BREAKDOWN_MISMATCH",
    "LINE_ITEM_MATH_MISMATCH",
    "LINE_ITEMS_SUBTOTAL_MISMATCH",
    "GST_RATE_CALCULATION_MISMATCH",
    "BANK_STATEMENT_BALANCE_MISMATCH",
}

ACTION_REQUIRED_BY_RULE: dict[str, str] = {
    "MATH_TOTAL_MISMATCH": "Recalculate invoice subtotal and taxes, then enter corrected total in Review Queue.",
    "TAX_BREAKDOWN_MISMATCH": "Reconcile CGST, SGST, and IGST components against declared total tax before approval.",
    "LINE_ITEM_MATH_MISMATCH": "Verify line-item quantity x unit price calculations against the source PDF.",
    "LINE_ITEMS_SUBTOTAL_MISMATCH": "Check missing or misread line items so line totals match the invoice subtotal.",
    "GST_RATE_CALCULATION_MISMATCH": "Verify GST rate math against subtotal and hold payment until vendor issues a corrected tax invoice.",
    "BANK_STATEMENT_BALANCE_MISMATCH": "Reconcile opening balance + credits - debits against closing balance with bank statement.",
    "DUPLICATE_INVOICE_NUMBER": "Verify against existing invoice record and reject duplicate to prevent double payment.",
    "DUPLICATE_FILE_HASH": "Confirm whether file was re-uploaded and reject duplicate copy before payout.",
    "VENDOR_PRICE_SPIKE": "Validate total spend increase against approved purchase order or vendor rate contract.",
    "LINE_ITEM_PRICE_SPIKE": "Confirm unit price jump with procurement before approving payment.",
    "LOW_EXTRACTION_CONFIDENCE": "Inspect original PDF visually and manually confirm extracted financial fields.",
    "MISSING_CRITICAL_FIELDS": "Enter missing invoice number or total amount from the source document.",
    "MISSING_VENDOR_GSTIN": "Obtain and verify valid vendor GSTIN before claiming Input Tax Credit or releasing payment.",
    "INVALID_VENDOR_GSTIN_FORMAT": "Confirm 15-character GSTIN format with vendor to avoid GST filing rejection.",
}

SEVERITY_ACTION_SUMMARY: dict[str, str] = {
    "critical": "Hold payment immediately and resolve duplicate or critical compliance blockers.",
    "high": "Audit tax/balance discrepancies, GSTIN gaps, or price spikes before approval.",
    "medium": "Inspect source PDF and verify line-item math or low-confidence fields.",
    "low": "Log observation and confirm routine compliance details.",
}


def to_decimal(value: Any, default: Decimal = Decimal("0.00")) -> Decimal:
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default


def get_action_required(rule_code: str, resolved: bool = False) -> str:
    if resolved:
        return "Resolved by auditor — no further action required."
    return ACTION_REQUIRED_BY_RULE.get(
        rule_code,
        "Review finding details against original document and approve or reject in Review Queue.",
    )


def compute_finding_financial_impact(
    rule_code: str,
    details: dict[str, Any] | None,
    document_total: Decimal | float | int | None,
) -> Decimal:
    doc_total = abs(to_decimal(document_total))
    info = details or {}

    if rule_code in DISCREPANCY_RULES:
        discrepancy = abs(to_decimal(info.get("discrepancy")))
        if discrepancy > Decimal("0.00"):
            return discrepancy.quantize(Decimal("0.01"))
        return doc_total.quantize(Decimal("0.01"))

    if rule_code == "VENDOR_PRICE_SPIKE":
        current_total = to_decimal(info.get("current_total"), doc_total)
        historical_avg = to_decimal(info.get("historical_avg_total"))
        if current_total > historical_avg > Decimal("0.00"):
            return (current_total - historical_avg).quantize(Decimal("0.01"))
        return doc_total.quantize(Decimal("0.01"))

    if rule_code == "LINE_ITEM_PRICE_SPIKE":
        unit_price = to_decimal(info.get("unit_price"))
        historical_avg = to_decimal(info.get("historical_avg_unit_price"))
        qty = to_decimal(info.get("quantity"), Decimal("1"))
        if unit_price > historical_avg > Decimal("0.00"):
            return ((unit_price - historical_avg) * max(qty, Decimal("1"))).quantize(Decimal("0.01"))
        return doc_total.quantize(Decimal("0.01"))

    return doc_total.quantize(Decimal("0.01"))
