from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.agents.supervisor import resume_document_hitl_graph
from app.api.deps import enforce_rate_limit, get_current_user, get_redis_service
from app.config import get_settings
from app.db.models import BatchJob, Document, User
from app.db.session import get_db
from app.schemas.api import (
    BatchStatusResponse,
    BatchUploadDocumentRef,
    BatchUploadResponse,
    DocumentOut,
    FindingOut,
    HumanReviewRequest,
    HumanReviewResponse,
    LineItemOut,
    VendorOut,
)
from app.services.audit_insights import compute_finding_financial_impact, get_action_required
from app.services.redis_service import RedisService
from app.services.storage import extract_text_from_bytes, sanitize_filename, save_uploaded_file
from app.workers.celery_app import celery_app
from app.workers.tasks import process_document_task

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["Documents & HITL Audit"])

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".csv", ".json", ".png", ".jpg", ".jpeg", ".webp"}
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024


def _to_document_out(doc: Document) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        batch_id=doc.batch_id,
        filename=doc.filename,
        content_type=doc.content_type,
        document_type=doc.document_type,
        invoice_number=doc.invoice_number,
        invoice_date=doc.invoice_date,
        due_date=doc.due_date,
        payment_status=doc.payment_status,
        currency=doc.currency,
        subtotal=doc.subtotal,
        cgst=doc.cgst,
        sgst=doc.sgst,
        igst=doc.igst,
        other_tax=doc.other_tax,
        total_tax=doc.total_tax,
        total_amount=doc.total_amount,
        tax_discrepancy=doc.tax_discrepancy,
        confidence_score=doc.confidence_score,
        extraction_mode=doc.extraction_mode,
        status=doc.status,
        requires_human_review=doc.requires_human_review,
        langgraph_thread_id=doc.langgraph_thread_id,
        notes=doc.notes,
        raw_text=doc.raw_text,
        compliance_summary=doc.compliance_summary,
        extracted_json=doc.extracted_json,
        human_review_notes=doc.human_review_notes,
        reviewed_by=doc.reviewed_by,
        reviewed_at=doc.reviewed_at,
        langfuse_trace_id=doc.langfuse_trace_id,
        token_usage=doc.token_usage,
        processing_latency_ms=doc.processing_latency_ms,
        created_at=doc.created_at,
        vendor=(
            VendorOut(
                id=doc.vendor.id,
                name=doc.vendor.name,
                gstin=doc.vendor.gstin,
                tax_id=doc.vendor.tax_id,
                email=doc.vendor.email,
                address=doc.vendor.address,
            )
            if doc.vendor
            else None
        ),
        line_items=[
            LineItemOut(
                id=li.id,
                description=li.description,
                hsn_sac_code=li.hsn_sac_code,
                quantity=li.quantity,
                unit_price=li.unit_price,
                tax_rate=li.tax_rate,
                tax_amount=li.tax_amount,
                line_total=li.line_total,
            )
            for li in doc.line_items
        ],
        audit_findings=[
            FindingOut(
                id=af.id,
                rule_code=af.rule_code,
                severity=af.severity,
                message=af.message,
                details=af.details,
                financial_impact=compute_finding_financial_impact(
                    af.rule_code, af.details, doc.total_amount
                ),
                action_required=get_action_required(af.rule_code, af.resolved),
                resolved=af.resolved,
                created_at=af.created_at,
            )
            for af in doc.audit_findings
        ],
    )


@router.post(
    "/batch-upload",
    response_model=BatchUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_rate_limit)],
)
async def batch_upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    redis_svc: RedisService = Depends(get_redis_service),
):
    """
    Upload multiple B2B invoices, bank statements, or tax PDFs asynchronously via Celery.
    Requires authenticated user JWT.
    """
    if not files:
        raise HTTPException(status_code=400, detail="At least one file must be uploaded.")

    clean_idem_key = idempotency_key.strip()[:128] if idempotency_key and idempotency_key.strip() else None
    scoped_idem_key = f"{current_user.company_id}:{clean_idem_key}" if clean_idem_key else None

    if scoped_idem_key:
        cached = redis_svc.get_idempotency_record(scoped_idem_key)
        if cached:
            if cached.get("state") == "completed" and isinstance(cached.get("response"), dict):
                try:
                    payload = dict(cached["response"])
                    payload["idempotent_replay"] = True
                    return BatchUploadResponse(**payload)
                except Exception:
                    pass
            elif cached.get("state") == "in_progress":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A batch upload with this Idempotency-Key is currently in progress.",
                )

        existing_batch = db.scalar(
            select(BatchJob).where(
                BatchJob.company_id == current_user.company_id,
                BatchJob.idempotency_key == clean_idem_key,
            )
        )
        if existing_batch:
            docs = db.scalars(
                select(Document).where(
                    Document.batch_id == existing_batch.id,
                    Document.company_id == current_user.company_id,
                )
            ).all()
            return BatchUploadResponse(
                batch_id=existing_batch.id,
                idempotency_key=clean_idem_key,
                idempotent_replay=True,
                status=existing_batch.status,
                total_files=existing_batch.total_files,
                documents=[
                    BatchUploadDocumentRef(
                        document_id=d.id,
                        filename=d.filename,
                        status=d.status,
                        celery_task_id=d.celery_task_id,
                    )
                    for d in docs
                ],
            )

        acquired = redis_svc.acquire_idempotency_lock(scoped_idem_key)
        if not acquired:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Duplicate concurrent request detected for Idempotency-Key.",
            )

    try:
        batch = BatchJob(
            company_id=current_user.company_id,
            created_by_user_id=current_user.id,
            idempotency_key=clean_idem_key,
            total_files=len(files),
            status="queued",
        )
        db.add(batch)
        db.flush()

        created_docs: list[Document] = []
        for upload in files:
            content = await upload.read()
            filename = sanitize_filename(upload.filename or "document.pdf")
            ext = Path(filename).suffix.lower()
            if ext and ext not in ALLOWED_EXTENSIONS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unsupported file type '{ext}' for '{filename}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
                )
            if not content:
                raise HTTPException(status_code=400, detail=f"Uploaded file '{filename}' is empty.")
            if len(content) > MAX_FILE_SIZE_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"Uploaded file '{filename}' exceeds 25 MB limit.",
                )
            content_type = (upload.content_type or "application/pdf").replace("\x00", "")[:128]
            file_path, sha256 = save_uploaded_file(filename, content)
            raw_text = extract_text_from_bytes(filename, content_type, content)

            doc = Document(
                company_id=current_user.company_id,
                uploaded_by_user_id=current_user.id,
                batch_id=batch.id,
                filename=filename,
                content_type=content_type,
                file_path=file_path,
                file_sha256=sha256,
                raw_text=raw_text,
                status="queued",
            )
            db.add(doc)
            created_docs.append(doc)

        db.commit()

        settings = get_settings()
        use_celery = settings.celery_task_always_eager
        if not use_celery and celery_app.conf.broker_url not in {"memory://", ""}:
            try:
                if type(redis_svc.client).__name__ != "FakeRedis":
                    use_celery = bool(celery_app.control.ping(timeout=0.35))
            except Exception:
                use_celery = False

        doc_refs: list[BatchUploadDocumentRef] = []
        for doc in created_docs:
            dispatched = False
            if use_celery:
                try:
                    async_res = process_document_task.delay(doc.id, current_user.company_id)
                    doc.celery_task_id = str(async_res.id) if async_res else None
                    db.commit()
                    dispatched = True
                except Exception as exc:
                    logger.warning(
                        "Celery dispatch failed for document %s (%s); falling back to FastAPI BackgroundTasks.",
                        doc.id,
                        exc,
                    )
                    db.rollback()
            if not dispatched:
                doc.celery_task_id = "background-fallback"
                db.commit()
                background_tasks.add_task(process_document_task, doc.id, current_user.company_id)
            db.refresh(doc)
            doc_refs.append(
                BatchUploadDocumentRef(
                    document_id=doc.id,
                    filename=doc.filename,
                    status=doc.status,
                    celery_task_id=doc.celery_task_id,
                )
            )

        db.refresh(batch)
        response_payload = BatchUploadResponse(
            batch_id=batch.id,
            idempotency_key=clean_idem_key,
            idempotent_replay=False,
            status=batch.status,
            total_files=batch.total_files,
            documents=doc_refs,
        )
        if scoped_idem_key:
            redis_svc.store_idempotency_response(
                scoped_idem_key, response_payload.model_dump(mode="json")
            )

        return response_payload
    except HTTPException:
        db.rollback()
        if scoped_idem_key:
            redis_svc.release_idempotency_lock(scoped_idem_key)
        raise
    except Exception as exc:
        logger.exception("Unexpected error during batch document upload: %s", exc)
        db.rollback()
        if scoped_idem_key:
            redis_svc.release_idempotency_lock(scoped_idem_key)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Document upload failed: {type(exc).__name__}: {exc}",
        ) from exc


@router.get("/batches/{batch_id}", response_model=BatchStatusResponse)
def get_batch_status(
    batch_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    batch = db.scalar(
        select(BatchJob).where(
            BatchJob.id == batch_id,
            BatchJob.company_id == current_user.company_id,
        )
    )
    if not batch:
        raise HTTPException(status_code=404, detail="Batch job not found.")
    docs = db.scalars(
        select(Document).where(
            Document.batch_id == batch_id,
            Document.company_id == current_user.company_id,
        )
    ).all()
    return BatchStatusResponse(
        batch_id=batch.id,
        status=batch.status,
        total_files=batch.total_files,
        completed_files=batch.completed_files,
        flagged_files=batch.flagged_files,
        failed_files=batch.failed_files,
        documents=[
            BatchUploadDocumentRef(
                document_id=d.id,
                filename=d.filename,
                status=d.status,
                celery_task_id=d.celery_task_id,
            )
            for d in docs
        ],
    )


@router.get("", response_model=list[DocumentOut])
def list_documents(
    status_filter: str | None = Query(default=None, alias="status"),
    requires_review: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Document)
        .options(
            joinedload(Document.vendor),
            joinedload(Document.line_items),
            joinedload(Document.audit_findings),
        )
        .where(Document.company_id == current_user.company_id)
        .order_by(Document.created_at.desc())
        .limit(limit)
    )
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if requires_review is not None:
        stmt = stmt.where(Document.requires_human_review == requires_review)

    docs = db.scalars(stmt).unique().all()
    return [_to_document_out(d) for d in docs]


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Document)
        .options(
            joinedload(Document.vendor),
            joinedload(Document.line_items),
            joinedload(Document.audit_findings),
        )
        .where(
            Document.id == document_id,
            Document.company_id == current_user.company_id,
        )
    )
    doc = db.scalars(stmt).unique().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return _to_document_out(doc)


@router.get("/{document_id}/file")
def get_document_file(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Serve the original uploaded document inline for side-by-side HITL inspection."""
    doc = db.scalar(
        select(Document).where(
            Document.id == document_id,
            Document.company_id == current_user.company_id,
        )
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    if doc.file_path and Path(doc.file_path).exists():
        return FileResponse(
            path=doc.file_path,
            media_type=doc.content_type or "application/octet-stream",
            headers={"Content-Disposition": f'inline; filename="{Path(doc.filename).name}"'},
        )

    if doc.raw_text is not None:
        return Response(
            content=doc.raw_text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'inline; filename="{Path(doc.filename).name}"'},
        )

    raise HTTPException(status_code=404, detail="Original uploaded file is unavailable.")


@router.post("/{document_id}/review", response_model=HumanReviewResponse)
def submit_human_review(
    document_id: str,
    payload: HumanReviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Human-in-the-Loop (HITL) endpoint: requires authenticated user JWT and
    resumes paused LangGraph execution via Command(resume=...).
    """
    stmt = (
        select(Document)
        .options(
            joinedload(Document.line_items),
            joinedload(Document.audit_findings),
        )
        .where(
            Document.id == document_id,
            Document.company_id == current_user.company_id,
        )
    )
    doc = db.scalars(stmt).unique().first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    if doc.status not in {"needs_review", "processing"}:
        raise HTTPException(
            status_code=400,
            detail=f"Document status is '{doc.status}' and does not require HITL review.",
        )

    decision_dict = payload.model_dump(mode="json")
    decision_dict["reviewer"] = current_user.email

    doc, resumed_via_checkpoint = resume_document_hitl_graph(
        db=db,
        document=doc,
        decision_payload=decision_dict,
    )
    return HumanReviewResponse(
        document_id=doc.id,
        status=doc.status,
        decision=payload.decision,
        reviewed_by=doc.reviewed_by or current_user.email,
        reviewed_at=doc.reviewed_at,
        langgraph_resumed=resumed_via_checkpoint,
    )
