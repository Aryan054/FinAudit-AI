from __future__ import annotations

import logging
from pathlib import Path

from app.agents.supervisor import _refresh_batch_counters, run_document_ingestion_graph
from app.db.models import Document
from app.db.session import SessionLocal
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="finaudit.process_document", bind=True, max_retries=2)
def process_document_task(self, document_id: str, company_id: str | None = None) -> dict:
    """
    Async Celery task to run the LangGraph extraction & compliance pipeline on a document.
    Verifies tenant company_id authorization before processing.
    """
    db = SessionLocal()
    try:
        doc = db.get(Document, document_id)
        if doc is None:
            return {"document_id": document_id, "status": "not_found"}

        if company_id is not None and doc.company_id != company_id:
            logger.warning(
                "Unauthorized Celery task rejected: doc %s belongs to %s, task requested %s",
                document_id,
                doc.company_id,
                company_id,
            )
            return {"document_id": document_id, "status": "unauthorized"}

        file_bytes: bytes | None = None
        if doc.file_path and Path(doc.file_path).exists():
            file_bytes = Path(doc.file_path).read_bytes()

        result = run_document_ingestion_graph(db=db, document=doc, file_bytes=file_bytes)
        return {
            "document_id": result["document_id"],
            "company_id": doc.company_id,
            "status": result["status"],
            "requires_human_review": result["requires_human_review"],
            "trace_id": result["trace_id"],
        }
    except Exception as exc:
        logger.exception("Failed processing document %s: %s", document_id, exc)
        db.rollback()
        doc = db.get(Document, document_id)
        if doc is not None:
            doc.status = "failed"
            doc.human_review_notes = f"Processing error: {exc}"
            _refresh_batch_counters(db, doc.batch_id)
            db.commit()
        return {"document_id": document_id, "status": "failed", "error": str(exc)}
    finally:
        db.close()
