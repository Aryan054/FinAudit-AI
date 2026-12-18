from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.config import get_settings
from app.schemas.extraction import (
    ExtractedDocument,
    LineItemSchema,
    TaxBreakdown,
    VendorDetails,
)

logger = logging.getLogger(__name__)

EXTRACTION_SYSTEM_PROMPT = """You are an expert financial document extraction agent for B2B audits.
Extract structured financial fields from the provided invoice, bank statement, or tax PDF into the strict JSON schema.
Rules:
1. Preserve exact numbers as printed on the document—do NOT silently fix math errors (the compliance agent checks math discrepancies).
2. Extract the VENDOR/SUPPLIER/ISSUER GSTIN into `vendor.gstin` (never copy the buyer / "Bill To" / "Billed To" GSTIN into `vendor.gstin`; leave `vendor.gstin` null if absent), plus invoice number (or statement number for bank statements), issue date (YYYY-MM-DD), due date (YYYY-MM-DD), currency (e.g. INR, USD), vendor/bank details, line items, and CGST/SGST/IGST/other tax breakdowns (including declared tax percentage rates like CGST @ 9% -> cgst_rate=9, SGST @ 9% -> sgst_rate=9, IGST @ 18% -> igst_rate=18).
3. If `document_type` is `"bank_statement"`, also extract `opening_balance`, `total_credits`, `total_debits`, and the declared `closing_balance` (do NOT replace a stated/declared closing balance with an expected balance), and set both `subtotal` and `total_amount` to the declared `closing_balance`.
4. Capture any unstructured remarks, payment terms, dispute notes, or audit annotations in `notes`.
5. Set `confidence_score` between 0.0 and 1.0 honestly: lower it (< 0.80) if text is blurry, ambiguous, missing totals, or poorly scanned.
"""


def _parse_decimal(raw: str | None, default: Decimal = Decimal("0.00")) -> Decimal:
    if not raw:
        return default
    cleaned = re.sub(r"[^\d.\-]", "", raw.replace(",", ""))
    if not cleaned:
        return default
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return default


def _parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    raw = raw.strip()
    date_match = re.search(
        r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}[-\s][A-Za-z]{3,9}[-\s]\d{4})",
        raw,
    )
    candidate = date_match.group(1) if date_match else raw
    for fmt in (
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%Y/%m/%d",
        "%d %b %Y",
        "%d %B %Y",
        "%d-%b-%Y",
        "%d-%B-%Y",
    ):
        try:
            return datetime.strptime(candidate, fmt).date()
        except ValueError:
            continue
    return None


def _fallback_extract_document(filename: str, raw_text: str) -> ExtractedDocument:
    """
    Deterministic regex/heuristic parser used when GEMINI_API_KEY is not configured.
    Handles messy B2B invoices, bank statements, and tax PDFs cleanly for local evaluation and tests.
    """
    text = raw_text or ""
    lower = text.lower()

    doc_type = "invoice"
    if (
        "bank statement" in lower
        or "account statement" in lower
        or "opening balance" in lower
        or ("total credits" in lower and "total debits" in lower)
    ):
        doc_type = "bank_statement"
    elif "tax return" in lower or "gstr" in lower or "tds certificate" in lower or "form 26as" in lower:
        doc_type = "tax_pdf"

    vendor_match = re.search(
        r"(?:Vendor\s*Details|Vendor|Supplier|From|Billed\s*By)\s*[:\-]\s*(?:\r?\n\s*)?([^\n\r]+)",
        text,
        re.IGNORECASE,
    )
    if not vendor_match:
        vendor_match = re.search(r"Bank\s*[:\-]\s*(?:\r?\n\s*)?([^\n\r]+)", text, re.IGNORECASE)
    if vendor_match:
        vendor_name = vendor_match.group(1).strip()
    else:
        first_line = next(
            (
                ln.strip()
                for ln in text.splitlines()
                if ln.strip()
                and not re.match(
                    r"^(?:tax\s+invoice|invoice|bank\s+statement|account\s+statement|gstin|bill\s+to|date)\b",
                    ln.strip(),
                    re.IGNORECASE,
                )
            ),
            "",
        )
        if doc_type == "bank_statement" and "|" in first_line:
            first_line = first_line.split("|", 1)[0].strip()
        vendor_name = first_line or f"Unknown Vendor ({filename})"

    # Only search for vendor GSTIN before any buyer ("Bill To" / "Billed To" / "Ship To") section
    buyer_split = re.split(r"\b(?:Bill\s*To|Billed\s*To|Ship\s*To|Buyer)\b", text, maxsplit=1, flags=re.IGNORECASE)
    vendor_section = buyer_split[0] if buyer_split else text
    gstin_match = re.search(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z]{1}[A-Z\d]{1}Z[A-Z\d]{1})\b", vendor_section)
    inv_match = re.search(
        r"(?:Invoice\s*(?:No|Number|#)|Statement\s*No|Ref(?:erence)?\s*No)\s*[:\-]\s*([A-Za-z0-9\-_/]+)",
        text,
        re.IGNORECASE,
    )
    if not inv_match and doc_type == "bank_statement":
        inv_match = re.search(r"\bStatement\s+([A-Z0-9][A-Z0-9\-_/]+)", text, re.IGNORECASE)
    inv_date_match = re.search(r"(?:Invoice\s*Date|Date|Statement\s*Date)\s*[:\-]\s*([^\n\r]+)", text, re.IGNORECASE)
    due_date_match = re.search(r"(?:Due\s*Date|Payment\s*Due)\s*[:\-]\s*([^\n\r]+)", text, re.IGNORECASE)

    currency = "INR"
    if "usd" in lower or "$" in text:
        currency = "USD"
    elif "eur" in lower or "€" in text:
        currency = "EUR"

    subtotal_match = re.search(
        r"(?:Subtotal(?:\s*/\s*Taxable\s*Value)?|Taxable\s*Value|Net\s*Amount)\s*(?:[:\-]|\s)\s*([^\n\r]+)",
        text,
        re.IGNORECASE,
    )
    cgst_match = re.search(
        r"\bCGST(?:\s*(?:\([^)]+\)|@\s*\d+(?:\.\d+)?%))?\s*(?:[:\-]|\s)\s*([^\n\r]+)",
        text,
        re.IGNORECASE,
    )
    sgst_match = re.search(
        r"\bSGST(?:\s*(?:\([^)]+\)|@\s*\d+(?:\.\d+)?%))?\s*(?:[:\-]|\s)\s*([^\n\r]+)",
        text,
        re.IGNORECASE,
    )
    igst_match = re.search(
        r"\bIGST(?:\s*(?:\([^)]+\)|@\s*\d+(?:\.\d+)?%))?\s*(?:[:\-]|\s)\s*([^\n\r]+)",
        text,
        re.IGNORECASE,
    )
    total_tax_match = re.search(
        r"(?:Total\s*Tax|GST\s*Total|Tax\s*Amount)\s*[:\-]\s*([^\n\r]+)",
        text,
        re.IGNORECASE,
    )
    total_match = re.search(
        r"(?:Grand\s*Total|Total\s*Amount(?:\s*Due)?|Invoice\s*Total|Amount\s*Due)\s*(?:[:\-]|\s)\s*([^\n\r]+)",
        text,
        re.IGNORECASE,
    )

    cgst = _parse_decimal(cgst_match.group(1) if cgst_match else None)
    sgst = _parse_decimal(sgst_match.group(1) if sgst_match else None)
    igst = _parse_decimal(igst_match.group(1) if igst_match else None)
    cgst_rate_m = re.search(r"\bCGST\s*(?:@|\(|at)?\s*(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    sgst_rate_m = re.search(r"\bSGST\s*(?:@|\(|at)?\s*(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    igst_rate_m = re.search(r"\bIGST\s*(?:@|\(|at)?\s*(\d+(?:\.\d+)?)\s*%", text, re.IGNORECASE)
    cgst_rate = _parse_decimal(cgst_rate_m.group(1)) if cgst_rate_m else None
    sgst_rate = _parse_decimal(sgst_rate_m.group(1)) if sgst_rate_m else None
    igst_rate = _parse_decimal(igst_rate_m.group(1)) if igst_rate_m else None
    total_tax = _parse_decimal(total_tax_match.group(1) if total_tax_match else None)
    if total_tax == Decimal("0.00") and (cgst + sgst + igst) > Decimal("0.00"):
        total_tax = cgst + sgst + igst

    subtotal = _parse_decimal(subtotal_match.group(1) if subtotal_match else None)
    total_amount = _parse_decimal(total_match.group(1) if total_match else None)

    opening_balance: Decimal | None = None
    total_credits: Decimal | None = None
    total_debits: Decimal | None = None
    closing_balance: Decimal | None = None
    if doc_type == "bank_statement":
        ob_m = re.search(r"Opening\s*Balance\s*(?:[:\-]|\s)\s*([^\n\r]+)", text, re.IGNORECASE)
        tc_m = re.search(r"Total\s*Credits\s*(?:[:\-]|\s)\s*([^\n\r]+)", text, re.IGNORECASE)
        td_m = re.search(r"Total\s*Debits\s*(?:[:\-]|\s)\s*([^\n\r]+)", text, re.IGNORECASE)
        cb_m = re.search(r"Declared\s*Closing\s*Balance\s*(?:[:\-]|\s)\s*([^\n\r]+)", text, re.IGNORECASE) or re.search(
            r"(?<!Expected\s)Closing\s*Balance\s*(?:[:\-]|\s)\s*([^\n\r]+)", text, re.IGNORECASE
        )
        opening_balance = _parse_decimal(ob_m.group(1)) if ob_m else None
        total_credits = _parse_decimal(tc_m.group(1)) if tc_m else None
        total_debits = _parse_decimal(td_m.group(1)) if td_m else None
        closing_balance = _parse_decimal(cb_m.group(1)) if cb_m else None
        if closing_balance is not None and total_amount == Decimal("0.00"):
            total_amount = closing_balance
        if closing_balance is not None and subtotal == Decimal("0.00"):
            subtotal = closing_balance

    # Extract line items formatted like:
    # - "Item: Name | Qty: 2 | Unit: 5000 | TaxRate: 18 | Total: 10000"
    # - "- Name | Qty: 1 | Rate: ?40,000.00 | Total: ?40,000.00"
    # - "1. Name | Qty: 2 | Unit Price: ?15,000.00 | Amount: ?30,000.00"
    line_items: list[LineItemSchema] = []
    for m in re.finditer(
        r"^(?:(?:Item|Line)\s*[:\-]|[-•*]|\d+\.)\s*([^|\n]+?)\s*\|\s*Qty\s*[:\-]\s*([\d.]+)\s*\|\s*(?:Unit\s*Price|Unit|Price|Rate)\s*[:\-]\s*[^\d\n]*([\d,]+(?:\.\d+)?)(?:\s*\|\s*Tax\s*Rate\s*[:\-]\s*([\d.]+)%?)?(?:\s*\|\s*(?:Total|Amount)\s*[:\-]\s*[^\d\n]*([\d,]+(?:\.\d+)?))?",
        text,
        re.IGNORECASE | re.MULTILINE,
    ):
        qty = _parse_decimal(m.group(2), Decimal("1"))
        unit_p = _parse_decimal(m.group(3))
        tax_r = _parse_decimal(m.group(4))
        lt = _parse_decimal(m.group(5)) if m.group(5) else (qty * unit_p)
        tax_amt = (lt * tax_r / Decimal("100")).quantize(Decimal("0.01")) if tax_r > 0 else Decimal("0.00")
        line_items.append(
            LineItemSchema(
                description=m.group(1).strip(),
                quantity=qty,
                unit_price=unit_p,
                tax_rate=tax_r,
                tax_amount=tax_amt,
                line_total=lt,
            )
        )

    if not line_items:
        # Also match tabular PDF rows like: "Laptop docking station 84718000 10 2,000.00 20,000.00"
        for m in re.finditer(
            r"^([A-Za-z][^\n\r]*?)\s+(\d{4,8})\s+(\d+(?:\.\d+)?)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$",
            text,
            re.MULTILINE,
        ):
            qty = _parse_decimal(m.group(3), Decimal("1"))
            unit_p = _parse_decimal(m.group(4))
            lt = _parse_decimal(m.group(5))
            line_items.append(
                LineItemSchema(
                    description=m.group(1).strip(),
                    hsn_sac_code=m.group(2),
                    quantity=qty,
                    unit_price=unit_p,
                    tax_rate=Decimal("0.00"),
                    tax_amount=Decimal("0.00"),
                    line_total=lt,
                )
            )

    if not line_items and subtotal > Decimal("0.00"):
        line_items.append(
            LineItemSchema(
                description=f"{doc_type.replace('_', ' ').title()} primary charge",
                quantity=Decimal("1"),
                unit_price=subtotal,
                tax_rate=Decimal("18.00") if total_tax > 0 else Decimal("0.00"),
                tax_amount=total_tax,
                line_total=subtotal,
            )
        )

    notes_match = re.search(r"(?:Notes|Remarks|Terms|Memo)\s*[:\-]\s*(.+)", text, re.IGNORECASE | re.DOTALL)
    notes = notes_match.group(1).strip()[:1000] if notes_match else text[:400].strip()

    payment_status = "unpaid"
    if "overdue" in lower or "past due" in lower:
        payment_status = "overdue"
    elif "paid" in lower and "unpaid" not in lower:
        payment_status = "paid"

    # Estimate confidence
    conf = 0.92
    if "blurry" in lower or "illegible" in lower or "scan quality: low" in lower:
        conf = 0.62
    elif not inv_match or total_amount == Decimal("0.00"):
        conf = 0.74
    conf_match = re.search(r"Confidence\s*[:\-]\s*(0\.\d+|1\.0)", text, re.IGNORECASE)
    if conf_match:
        conf = float(conf_match.group(1))

    return ExtractedDocument(
        document_type=doc_type,
        invoice_number=inv_match.group(1).strip() if inv_match else None,
        invoice_date=_parse_date(inv_date_match.group(1) if inv_date_match else None),
        due_date=_parse_date(due_date_match.group(1) if due_date_match else None),
        payment_status=payment_status,
        currency=currency,
        vendor=VendorDetails(
            name=vendor_name,
            gstin=gstin_match.group(1) if gstin_match else None,
        ),
        line_items=line_items,
        tax_breakdown=TaxBreakdown(
            cgst=cgst,
            sgst=sgst,
            igst=igst,
            other_tax=Decimal("0.00"),
            total_tax=total_tax,
            cgst_rate=cgst_rate,
            sgst_rate=sgst_rate,
            igst_rate=igst_rate,
        ),
        subtotal=subtotal,
        total_amount=total_amount,
        opening_balance=opening_balance,
        total_credits=total_credits,
        total_debits=total_debits,
        closing_balance=closing_balance,
        notes=notes,
        confidence_score=conf,
    )


def run_extractor_agent(
    filename: str,
    content_type: str,
    raw_text: str,
    file_bytes: bytes | None = None,
) -> tuple[ExtractedDocument, dict[str, Any]]:
    """
    Extractor Agent: Uses Gemini API with Structured Outputs (Pydantic schema)
    when GEMINI_API_KEY is configured, or falls back to deterministic parser.
    Returns (ExtractedDocument, metadata_dict).
    """
    settings = get_settings()
    t0 = time.perf_counter()

    if settings.has_gemini_key:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=settings.gemini_api_key,
                http_options=types.HttpOptions(timeout=25000),
            )
            contents: list[Any] = [
                f"{EXTRACTION_SYSTEM_PROMPT}\n\nFilename: {filename}\n"
            ]
            if file_bytes and (
                content_type.startswith("image/") or content_type == "application/pdf"
            ):
                contents.append(types.Part.from_bytes(data=file_bytes, mime_type=content_type))
            if raw_text:
                contents.append(f"Extracted text:\n{raw_text[:25000]}")

            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ExtractedDocument,
                    temperature=0.1,
                ),
            )
            extracted = ExtractedDocument.model_validate_json(response.text)
            usage = getattr(response, "usage_metadata", None)
            prompt_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            cand_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return extracted, {
                "extraction_mode": "gemini",
                "model_name": settings.gemini_model,
                "prompt_tokens": prompt_tok,
                "completion_tokens": cand_tok,
                "total_tokens": prompt_tok + cand_tok,
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            logger.warning("Gemini extraction failed (%s); using deterministic fallback parser.", exc)

    extracted = _fallback_extract_document(filename=filename, raw_text=raw_text)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    return extracted, {
        "extraction_mode": "fallback",
        "model_name": "deterministic-parser",
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "latency_ms": latency_ms,
    }

