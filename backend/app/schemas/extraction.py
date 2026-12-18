from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class VendorDetails(BaseModel):
    name: str = Field(..., description="Legal or trading name of the vendor or issuer")
    gstin: str | None = Field(None, description="15-character Indian GSTIN if present")
    tax_id: str | None = Field(None, description="PAN, VAT, EIN, or other tax identifier")
    email: str | None = Field(None, description="Vendor contact email")
    address: str | None = Field(None, description="Vendor billing address")


class LineItemSchema(BaseModel):
    description: str = Field(..., description="Item or service description")
    hsn_sac_code: str | None = Field(None, description="HSN or SAC tax classification code")
    quantity: Decimal = Field(Decimal("1"), ge=0)
    unit_price: Decimal = Field(Decimal("0.00"), ge=0)
    tax_rate: Decimal = Field(Decimal("0.00"), ge=0, description="Tax percentage e.g. 18.0")
    tax_amount: Decimal = Field(Decimal("0.00"), ge=0)
    line_total: Decimal = Field(Decimal("0.00"), ge=0, description="Quantity * unit_price (pre-tax or inclusive as stated)")


class TaxBreakdown(BaseModel):
    cgst: Decimal = Field(Decimal("0.00"), ge=0)
    sgst: Decimal = Field(Decimal("0.00"), ge=0)
    igst: Decimal = Field(Decimal("0.00"), ge=0)
    other_tax: Decimal = Field(Decimal("0.00"), ge=0)
    total_tax: Decimal = Field(Decimal("0.00"), ge=0)
    cgst_rate: Decimal | None = Field(None, ge=0, description="Declared CGST percentage rate if stated, e.g. 9.0")
    sgst_rate: Decimal | None = Field(None, ge=0, description="Declared SGST percentage rate if stated, e.g. 9.0")
    igst_rate: Decimal | None = Field(None, ge=0, description="Declared IGST percentage rate if stated, e.g. 18.0")


class ExtractedDocument(BaseModel):
    document_type: Literal["invoice", "bank_statement", "tax_pdf"] = Field(
        "invoice", description="Classification of the financial document"
    )
    invoice_number: str | None = Field(None, description="Unique invoice, statement, or filing reference number")
    invoice_date: date | None = Field(None, description="Issue date in YYYY-MM-DD")
    due_date: date | None = Field(None, description="Payment due date in YYYY-MM-DD")
    payment_status: Literal["paid", "unpaid", "overdue", "partial"] = Field(
        "unpaid", description="Payment state inferred from document"
    )
    currency: str = Field("INR", description="3-letter ISO currency code such as INR, USD, EUR")
    vendor: VendorDetails
    line_items: list[LineItemSchema] = Field(default_factory=list)
    tax_breakdown: TaxBreakdown = Field(default_factory=TaxBreakdown)
    subtotal: Decimal = Field(Decimal("0.00"), ge=0)
    total_amount: Decimal = Field(Decimal("0.00"), ge=0)
    opening_balance: Decimal | None = Field(
        None, description="Opening balance if document_type is bank_statement"
    )
    total_credits: Decimal | None = Field(
        None, description="Total credits/deposits if document_type is bank_statement"
    )
    total_debits: Decimal | None = Field(
        None, description="Total debits/withdrawals if document_type is bank_statement"
    )
    closing_balance: Decimal | None = Field(
        None, description="Declared closing balance if document_type is bank_statement"
    )
    notes: str | None = Field(
        None,
        description="Unstructured notes, payment terms, remarks, or audit observations extracted from document",
    )
    confidence_score: float = Field(
        0.9,
        ge=0.0,
        le=1.0,
        description="Model confidence in extraction accuracy from 0.0 to 1.0",
    )

