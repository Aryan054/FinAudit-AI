from datetime import date
from decimal import Decimal

from app.agents.compliance import run_compliance_agent
from app.db.models import Document, LineItem, Vendor
from app.schemas.extraction import (
    ExtractedDocument,
    LineItemSchema,
    TaxBreakdown,
    VendorDetails,
)


def _sample_extracted(
    invoice_number: str = "INV-100",
    vendor_name: str = "Acme Cloud Ltd",
    subtotal: str = "10000.00",
    cgst: str = "900.00",
    sgst: str = "900.00",
    total_tax: str = "1800.00",
    total_amount: str = "11800.00",
    unit_price: str = "10000.00",
    confidence: float = 0.95,
) -> ExtractedDocument:
    return ExtractedDocument(
        document_type="invoice",
        invoice_number=invoice_number,
        invoice_date=date(2026, 8, 10),
        due_date=date(2026, 9, 10),
        payment_status="unpaid",
        currency="INR",
        vendor=VendorDetails(name=vendor_name, gstin="29AABCA1234F1Z5"),
        line_items=[
            LineItemSchema(
                description="Cloud Hosting",
                quantity=Decimal("1"),
                unit_price=Decimal(unit_price),
                tax_rate=Decimal("18.00"),
                tax_amount=Decimal(total_tax),
                line_total=Decimal(subtotal),
            )
        ],
        tax_breakdown=TaxBreakdown(
            cgst=Decimal(cgst),
            sgst=Decimal(sgst),
            igst=Decimal("0.00"),
            other_tax=Decimal("0.00"),
            total_tax=Decimal(total_tax),
        ),
        subtotal=Decimal(subtotal),
        total_amount=Decimal(total_amount),
        notes="Standard B2B cloud invoice",
        confidence_score=confidence,
    )


def test_compliance_passes_valid_invoice(test_db):
    db = test_db()
    extracted = _sample_extracted()
    report = run_compliance_agent(db, "doc-1", extracted)
    assert report.passed is True
    assert report.requires_human_review is False
    assert report.math_verified is True
    assert report.duplicate_detected is False
    assert report.price_spike_detected is False
    assert report.findings == []
    db.close()


def test_compliance_flags_math_and_tax_discrepancy(test_db):
    db = test_db()
    extracted = _sample_extracted(total_amount="15000.00")
    report = run_compliance_agent(db, "doc-2", extracted)
    assert report.passed is False
    assert report.requires_human_review is True
    assert report.math_verified is False
    assert report.tax_discrepancy == Decimal("3200.00")
    assert any(f.rule_code == "MATH_TOTAL_MISMATCH" for f in report.findings)
    db.close()


def test_compliance_flags_duplicate_invoice_and_price_spike(test_db):
    from app.db.models import Company

    db = test_db()
    company = Company(id="comp-1", name="Test Corp")
    db.add(company)
    db.flush()

    vendor = Vendor(company_id=company.id, name="Acme Cloud Ltd", normalized_name="acme cloud ltd")
    db.add(vendor)
    db.flush()

    prev_doc = Document(
        id="doc-prev",
        company_id=company.id,
        vendor_id=vendor.id,
        filename="prev.pdf",
        invoice_number="INV-100",
        subtotal=Decimal("10000.00"),
        total_tax=Decimal("1800.00"),
        total_amount=Decimal("11800.00"),
        status="approved",
    )
    db.add(prev_doc)
    db.flush()
    db.add(
        LineItem(
            document_id=prev_doc.id,
            description="Cloud Hosting",
            quantity=Decimal("1"),
            unit_price=Decimal("10000.00"),
            line_total=Decimal("10000.00"),
        )
    )
    db.commit()

    # Duplicate invoice number + huge price spike
    extracted = _sample_extracted(
        invoice_number="INV-100",
        subtotal="30000.00",
        cgst="2700.00",
        sgst="2700.00",
        total_tax="5400.00",
        total_amount="35400.00",
        unit_price="30000.00",
    )
    report = run_compliance_agent(db, "doc-new", extracted)
    assert report.duplicate_detected is True
    assert report.price_spike_detected is True
    assert report.requires_human_review is True
    codes = {f.rule_code for f in report.findings}
    assert "DUPLICATE_INVOICE_NUMBER" in codes
    assert "VENDOR_PRICE_SPIKE" in codes
    assert "LINE_ITEM_PRICE_SPIKE" in codes
    db.close()


def test_compliance_flags_low_confidence(test_db):
    db = test_db()
    extracted = _sample_extracted(confidence=0.60)
    report = run_compliance_agent(db, "doc-low", extracted)
    assert report.requires_human_review is True
    assert any(f.rule_code == "LOW_EXTRACTION_CONFIDENCE" for f in report.findings)
    db.close()


def test_compliance_flags_incorrect_gst_rate_calculation_even_when_totals_add_up(test_db):
    db = test_db()
    # DSI-2026-1042: Correct 9% CGST + 9% SGST on 30,000 -> 5,400 GST, 35,400 Total -> Approved
    clean_extracted = _sample_extracted(
        invoice_number="DSI-2026-1042",
        subtotal="30000.00",
        cgst="2700.00",
        sgst="2700.00",
        total_tax="5400.00",
        total_amount="35400.00",
        unit_price="30000.00",
    )
    clean_raw = "Subtotal / Taxable Value: 30,000.00\nCGST @ 9%: 2,700.00\nSGST @ 9%: 2,700.00\nInvoice Total: 35,400.00"
    clean_report = run_compliance_agent(db, "doc-clean-dsi", clean_extracted, raw_text=clean_raw)
    assert clean_report.passed is True
    assert clean_report.requires_human_review is False

    # DSI-2026-1043: Incorrect 9% CGST (2,400) + 9% SGST (2,400) on 30,000 -> 4,800 GST, 34,800 Total -> Needs Review
    faulty_extracted = _sample_extracted(
        invoice_number="DSI-2026-1043",
        subtotal="30000.00",
        cgst="2400.00",
        sgst="2400.00",
        total_tax="4800.00",
        total_amount="34800.00",
        unit_price="30000.00",
    )
    faulty_raw = "Subtotal / Taxable Value: 30,000.00\nCGST @ 9%: 2,400.00\nSGST @ 9%: 2,400.00\nInvoice Total: 34,800.00"
    faulty_report = run_compliance_agent(db, "doc-faulty-dsi", faulty_extracted, raw_text=faulty_raw)
    assert faulty_report.passed is False
    assert faulty_report.requires_human_review is True
    assert faulty_report.math_verified is False
    assert faulty_report.tax_discrepancy == Decimal("600.00")
    assert any(f.rule_code == "GST_RATE_CALCULATION_MISMATCH" for f in faulty_report.findings)
    db.close()


def test_compliance_flags_missing_vendor_gstin_on_invoice_and_ignores_buyer_gstin(test_db):
    from app.agents.extractor import _fallback_extract_document

    db = test_db()
    extracted = _sample_extracted(invoice_number="INV-NO-GSTIN-01")
    extracted.vendor.gstin = None

    report = run_compliance_agent(db, "doc-no-gstin", extracted)
    assert report.passed is False
    assert report.requires_human_review is True
    assert any(f.rule_code == "MISSING_VENDOR_GSTIN" for f in report.findings)

    # Non-invoice documents (e.g. bank statements) should not require a vendor GSTIN
    bank_stmt = _sample_extracted(invoice_number="STMT-01")
    bank_stmt.document_type = "bank_statement"
    bank_stmt.vendor.gstin = None
    stmt_report = run_compliance_agent(db, "doc-bank-stmt", bank_stmt)
    assert stmt_report.passed is True
    assert stmt_report.requires_human_review is False

    # Fallback extractor must not copy the buyer's GSTIN under Bill To when vendor GSTIN is missing
    raw_invoice = (
        "DEMO SUPPLIES INDIA PRIVATE LIMITED\n"
        "Invoice Number: INV-NO-GSTIN-02\n"
        "Bill To\n"
        "Sample Buyer Technologies Private Limited\n"
        "GSTIN: 27AAECS5678F1Z2\n"
        "Subtotal: 10000.00\n"
        "Total Tax: 1800.00\n"
        "Invoice Total: 11800.00\n"
    )
    parsed = _fallback_extract_document("missing_gstin.pdf", raw_invoice)
    assert parsed.vendor.gstin is None
    db.close()


def test_compliance_flags_invalid_gstin_format_and_duplicate_file_hash(test_db):
    from app.db.models import Company

    db = test_db()
    company = Company(id="comp-dup-1", name="Dup Corp")
    db.add(company)
    db.flush()

    existing = Document(
        id="doc-orig-hash",
        company_id=company.id,
        filename="orig.pdf",
        file_sha256="deadbeef1234",
        invoice_number="INV-ORIG-1",
        total_amount=Decimal("11800.00"),
        status="approved",
    )
    db.add(existing)
    db.commit()

    # Same SHA-256 even with a different extracted invoice number should trigger DUPLICATE_FILE_HASH
    new_doc = Document(
        id="doc-dup-hash",
        company_id=company.id,
        filename="copy.pdf",
        file_sha256="deadbeef1234",
        invoice_number="INV-OTHER-2",
        total_amount=Decimal("11800.00"),
        status="processing",
    )
    db.add(new_doc)
    db.commit()

    extracted = _sample_extracted(invoice_number="INV-OTHER-2")
    extracted.vendor.gstin = "BAD-GSTIN-123"
    report = run_compliance_agent(db, new_doc.id, extracted, company_id=company.id)
    codes = {f.rule_code for f in report.findings}
    assert "DUPLICATE_FILE_HASH" in codes
    assert "INVALID_VENDOR_GSTIN_FORMAT" in codes
    assert report.requires_human_review is True
    db.close()


def test_bank_statement_reconciliation_skips_line_items_check_and_flags_balance_mismatch(test_db):
    from app.agents.extractor import _fallback_extract_document

    db = test_db()

    clean_raw = """BANK STATEMENT
Demo National Bank | Statement DB-TEST-3001
Opening Balance ₹250,000.00
Total Credits ₹150,000.00
Total Debits ₹89,000.00
Closing Balance ₹311,000.00
01 Dec | Opening ₹250,000.00
05 Dec | Customer receipt | Credit ₹100,000.00
08 Dec | Vendor payment | Debit ₹59,000.00
10 Dec | Office rent | Debit ₹30,000.00
12 Dec | Customer receipt | Credit ₹50,000.00
"""
    clean_extracted = _fallback_extract_document("04_Clean_Bank_Statement.pdf", clean_raw)
    assert clean_extracted.document_type == "bank_statement"
    clean_report = run_compliance_agent(db, "doc-bs-clean", clean_extracted, raw_text=clean_raw)
    assert clean_report.passed is True
    assert clean_report.requires_human_review is False
    assert clean_report.findings == []
    assert clean_report.tax_discrepancy == Decimal("0.00")

    faulty_raw = """BANK STATEMENT
Demo National Bank | Statement DB-TEST-3002
Opening Balance ₹250,000.00
Total Credits ₹150,000.00
Total Debits ₹89,000.00
Declared Closing Balance ₹325,000.00
Expected Closing Balance ₹311,000.00
01 Dec | Opening ₹250,000.00
05 Dec | Customer receipt | Credit ₹100,000.00
08 Dec | Vendor payment | Debit ₹59,000.00
10 Dec | Office rent | Debit ₹30,000.00
12 Dec | Customer receipt | Credit ₹50,000.00
"""
    faulty_extracted = _fallback_extract_document("05_Bank_Statement_Balance_Error.pdf", faulty_raw)
    assert faulty_extracted.document_type == "bank_statement"
    # Even if an LLM leaves subtotal=0 on a bank statement, MATH_TOTAL_MISMATCH should not fire;
    # only BANK_STATEMENT_BALANCE_MISMATCH with 14000.00 discrepancy should be reported.
    faulty_extracted.subtotal = Decimal("0.00")
    faulty_report = run_compliance_agent(db, "doc-bs-faulty", faulty_extracted, raw_text=faulty_raw)
    assert faulty_report.passed is False
    assert faulty_report.requires_human_review is True
    assert faulty_report.math_verified is False
    assert faulty_report.tax_discrepancy == Decimal("14000.00")
    codes = [f.rule_code for f in faulty_report.findings]
    assert codes == ["BANK_STATEMENT_BALANCE_MISMATCH"]
    db.close()

