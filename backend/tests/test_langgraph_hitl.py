from app.agents.supervisor import resume_document_hitl_graph, run_document_ingestion_graph
from app.db.models import Company, Document


def test_langgraph_auto_approves_clean_invoice(test_db):
    db = test_db()
    company = Company(id="comp-lg-1", name="LG Corp")
    db.add(company)
    db.commit()
    text = """B2B TAX INVOICE
Vendor: Clean Tech Corp
GSTIN: 29AABCC1122D1Z9
Invoice Number: INV-CLEAN-01
Invoice Date: 2026-08-05
Due Date: 2026-09-05
Status: Unpaid
Currency: INR
Item: Annual Support | Qty: 1 | Unit: 20000 | TaxRate: 18 | Total: 20000
Subtotal: 20000.00
CGST (9%): 1800.00
SGST (9%): 1800.00
Total Tax: 3600.00
Grand Total: 23600.00
Notes: Clean invoice with accurate GST math.
Confidence: 0.96
"""
    doc = Document(company_id=company.id, filename="clean.txt", content_type="text/plain", raw_text=text, status="queued")
    db.add(doc)
    db.commit()
    db.refresh(doc)

    res = run_document_ingestion_graph(db, doc)
    assert res["status"] == "approved"
    assert res["requires_human_review"] is False
    db.close()


def test_langgraph_pauses_and_resumes_hitl_on_anomaly(test_db):
    db = test_db()
    company = Company(id="comp-lg-2", name="LG Corp 2")
    db.add(company)
    db.commit()
    text = """B2B TAX INVOICE
Vendor: Disputed Logistics Ltd
GSTIN: 27AAACD1122K1Z1
Invoice Number: INV-ERR-99
Invoice Date: 2026-08-18
Due Date: 2026-09-18
Status: Overdue
Currency: INR
Item: Express Cargo | Qty: 1 | Unit: 50000 | TaxRate: 18 | Total: 50000
Subtotal: 50000.00
CGST (9%): 4500.00
SGST (9%): 4500.00
Total Tax: 9000.00
Grand Total: 62000.00
Notes: Math mismatch of ₹3000 on freight invoice.
Confidence: 0.94
"""
    doc = Document(company_id=company.id, filename="disputed.txt", content_type="text/plain", raw_text=text, status="queued")
    db.add(doc)
    db.commit()
    db.refresh(doc)

    res = run_document_ingestion_graph(db, doc)
    assert res["status"] == "needs_review"
    assert res["requires_human_review"] is True

    # Resume paused graph with human approval & corrected total
    updated_doc, resumed_via_cp = resume_document_hitl_graph(
        db=db,
        document=doc,
        decision_payload={
            "decision": "approve",
            "reviewer": "cfo@finaudit.ai",
            "review_notes": "Verified surcharge addendum; approved corrected total.",
            "corrected_total_amount": "59000.00",
        },
    )
    assert resumed_via_cp is True
    assert updated_doc.status == "approved"
    assert updated_doc.requires_human_review is False
    assert str(updated_doc.total_amount) == "59000.00"
    assert updated_doc.reviewed_by == "cfo@finaudit.ai"
    assert all(af.resolved for af in updated_doc.audit_findings)
    # Verify original AI extraction remains preserved alongside auditor override
    assert updated_doc.extracted_json["total_amount"] == "62000.00"
    db.close()


def test_langgraph_resumes_across_separate_checkpointer_instances(test_db):
    """Simulates Celery worker pausing at interrupt() and FastAPI resuming from persisted DB checkpoint."""
    from langgraph.types import Command
    from app.agents.checkpointer import SQLAlchemyCheckpointSaver
    from app.agents.supervisor import build_ingestion_graph

    db = test_db()
    company = Company(id="comp-lg-3", name="LG Corp 3")
    db.add(company)
    db.commit()
    text = """B2B TAX INVOICE
Vendor: Cross Process Vendor
GSTIN: 29AABCC9999K1Z5
Invoice Number: INV-XPROC-1
Invoice Date: 2026-08-25
Due Date: 2026-09-25
Status: Unpaid
Currency: INR
Subtotal: 10000.00
Total Tax: 1800.00
Grand Total: 15000.00
Notes: Math mismatch across separate processes.
Confidence: 0.90
"""
    doc = Document(company_id=company.id, filename="xproc.txt", content_type="text/plain", raw_text=text, status="queued")
    db.add(doc)
    db.commit()
    db.refresh(doc)

    thread_id = f"doc-{doc.id}"
    doc.langgraph_thread_id = thread_id
    db.commit()

    # Worker process graph run -> pauses at interrupt()
    res = run_document_ingestion_graph(db, doc)
    assert res["status"] == "needs_review"

    # Simulate completely separate FastAPI process with fresh StateGraph + SQLAlchemyCheckpointSaver
    fresh_graph = build_ingestion_graph(db=db)
    fresh_graph.checkpointer = SQLAlchemyCheckpointSaver()
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = fresh_graph.get_state(config)
    assert snapshot and snapshot.next  # Persisted checkpoint found in DB!

    fresh_graph.invoke(
        Command(resume={"decision": "reject", "reviewer": "sec.auditor@finaudit.ai", "review_notes": "Invalid total"}),
        config=config,
    )
    db.refresh(doc)
    assert doc.status == "rejected"
    assert doc.reviewed_by == "sec.auditor@finaudit.ai"
    db.close()

