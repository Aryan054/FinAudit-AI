from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agents.supervisor import _refresh_batch_counters, run_document_ingestion_graph
from app.api.deps import get_current_user
from app.db.models import BatchJob, Document, User
from app.db.session import get_db
from app.schemas.api import BatchUploadDocumentRef, BatchUploadResponse
from app.services.storage import save_uploaded_file

router = APIRouter(prefix="/demo", tags=["Demo Fixtures"])

SAMPLE_DOCUMENTS = [
    (
        "apex_cloud_q3_invoice.txt",
        """B2B TAX INVOICE
Vendor: Apex Cloud Solutions Pvt Ltd
GSTIN: 29AABCA1234F1Z5
Invoice Number: INV-2026-Q3-001
Invoice Date: 2026-08-14
Due Date: 2026-09-14
Status: Paid
Currency: INR
Item: Kubernetes Managed Cluster | Qty: 1 | Unit: 40000 | TaxRate: 18 | Total: 40000
Subtotal: 40000.00
CGST (9%): 3600.00
SGST (9%): 3600.00
Total Tax: 7200.00
Grand Total: 47200.00
Notes: Q3 cloud infrastructure renewal, auto-debited via corporate NEFT.
Confidence: 0.96
""",
    ),
    (
        "nexus_logistics_tax_mismatch_q3.txt",
        """B2B TAX INVOICE
Vendor: Nexus Freight & Logistics Ltd
GSTIN: 27AAACN9988K1Z2
Invoice Number: INV-NX-8841
Invoice Date: 2026-09-03
Due Date: 2026-10-03
Status: Overdue
Currency: INR
Item: Cold Chain Freight Mumbai-Delhi | Qty: 2 | Unit: 35000 | TaxRate: 18 | Total: 70000
Subtotal: 70000.00
CGST (9%): 6300.00
SGST (9%): 6300.00
Total Tax: 12600.00
Grand Total: 86400.00
Notes: Overdue freight invoice; vendor charged excess surcharge and GST mismatch of ₹3800 disputed in Q3 audit.
Confidence: 0.91
""",
    ),
    (
        "zenith_hardware_overdue_invoice.txt",
        """B2B TAX INVOICE
Vendor: Zenith Enterprise Hardware
GSTIN: 07AABCZ4421M1Z8
Invoice Number: ZEN-2026-419
Invoice Date: 2026-07-22
Due Date: 2026-08-21
Status: Overdue
Currency: INR
Item: Rackmount Audit Servers | Qty: 2 | Unit: 30000 | TaxRate: 18 | Total: 60000
Subtotal: 60000.00
IGST (18%): 10800.00
Total Tax: 10800.00
Grand Total: 70800.00
Notes: Overdue capital equipment invoice over ₹50,000 awaiting treasury release after datacenter signoff.
Confidence: 0.95
""",
    ),
    (
        "apex_cloud_price_spike.txt",
        """B2B TAX INVOICE
Vendor: Apex Cloud Solutions Pvt Ltd
GSTIN: 29AABCA1234F1Z5
Invoice Number: INV-2026-Q3-099
Invoice Date: 2026-09-20
Due Date: 2026-10-20
Status: Unpaid
Currency: INR
Item: Kubernetes Managed Cluster | Qty: 1 | Unit: 95000 | TaxRate: 18 | Total: 95000
Subtotal: 95000.00
CGST (9%): 8550.00
SGST (9%): 8550.00
Total Tax: 17100.00
Grand Total: 112100.00
Notes: Emergency cluster scale-up during quarterly close; unit price spiked significantly above baseline contract.
Confidence: 0.93
""",
    ),
    (
        "hdfc_bank_statement_q3.txt",
        """CORPORATE BANK STATEMENT
Bank: HDFC Corporate Banking
Statement No: STMT-Q3-2026-99
Statement Date: 2026-09-30
Status: Paid
Currency: INR
Subtotal: 125000.00
Total Tax: 0.00
Grand Total: 125000.00
Notes: Q3 treasury reconciliation statement; includes outgoing RTGS payouts and bank processing fee memo.
Confidence: 0.89
""",
    ),
]


@router.post("/seed", response_model=BatchUploadResponse)
def seed_sample_audit_batch(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Seed realistic sample B2B invoices and bank statements for the authenticated user."""
    batch = BatchJob(
        company_id=current_user.company_id,
        created_by_user_id=current_user.id,
        total_files=len(SAMPLE_DOCUMENTS),
        status="processing",
    )
    db.add(batch)
    db.flush()

    refs: list[BatchUploadDocumentRef] = []
    for filename, text_body in SAMPLE_DOCUMENTS:
        raw_bytes = text_body.encode("utf-8")
        file_path, sha256 = save_uploaded_file(filename, raw_bytes)
        doc = Document(
            company_id=current_user.company_id,
            uploaded_by_user_id=current_user.id,
            batch_id=batch.id,
            filename=filename,
            content_type="text/plain",
            file_path=file_path,
            file_sha256=sha256,
            raw_text=text_body,
            status="queued",
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)

        try:
            run_document_ingestion_graph(db=db, document=doc, file_bytes=raw_bytes)
            db.refresh(doc)
        except Exception as exc:
            db.rollback()
            doc = db.get(Document, doc.id)
            if doc is not None:
                doc.status = "failed"
                doc.human_review_notes = f"Demo ingestion error: {exc}"
                _refresh_batch_counters(db, doc.batch_id)
                db.commit()
                db.refresh(doc)
        refs.append(
            BatchUploadDocumentRef(
                document_id=doc.id,
                filename=doc.filename,
                status=doc.status,
            )
        )

    db.refresh(batch)
    return BatchUploadResponse(
        batch_id=batch.id,
        status=batch.status,
        total_files=batch.total_files,
        documents=refs,
    )

