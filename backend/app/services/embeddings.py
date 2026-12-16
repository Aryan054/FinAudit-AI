from __future__ import annotations

import hashlib
import logging
import math
import re
from typing import Sequence

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, DocumentNoteEmbedding, Vendor
from app.db.session import has_pgvector

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 768


def _deterministic_hash_embedding(text: str, dim: int = EMBEDDING_DIM) -> list[float]:
    """
    Deterministic normalized bag-of-trigrams/words projection into 768 dims.
    Used when GEMINI_API_KEY is absent (offline dev & unit tests) so cosine similarity still works meaningfully.
    """
    vec = np.zeros(dim, dtype=np.float32)
    tokens = re.findall(r"[a-z0-9₹]+", text.lower())
    if not tokens:
        vec[0] = 1.0
        return vec.tolist()

    features: list[str] = list(tokens)
    for tok in tokens:
        if len(tok) >= 3:
            for i in range(len(tok) - 2):
                features.append(tok[i : i + 3])

    for feat in features:
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        idx = int.from_bytes(digest[:4], "big") % dim
        sign = 1.0 if (digest[4] % 2 == 0) else -1.0
        vec[idx] += sign

    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


def generate_embedding(text: str) -> list[float]:
    """Generate a 768-dim embedding via Gemini text-embedding-004 or offline fallback."""
    settings = get_settings()
    clean_text = (text or "").strip()
    if not clean_text:
        return _deterministic_hash_embedding("empty")

    if settings.has_gemini_key:
        try:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
            resp = client.models.embed_content(
                model=settings.gemini_embedding_model,
                contents=clean_text,
            )
            if resp.embeddings and resp.embeddings[0].values:
                values = list(resp.embeddings[0].values)
                if len(values) == EMBEDDING_DIM:
                    return values
                # Pad or truncate safely if model returns different dim
                arr = np.zeros(EMBEDDING_DIM, dtype=np.float32)
                copy_len = min(len(values), EMBEDDING_DIM)
                arr[:copy_len] = values[:copy_len]
                norm = float(np.linalg.norm(arr))
                return (arr / norm).tolist() if norm > 0 else arr.tolist()
        except Exception as exc:
            logger.warning("Gemini embedding failed (%s); falling back to local hash embedding.", exc)

    return _deterministic_hash_embedding(clean_text)


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(dot / (na * nb))


def upsert_document_note_embedding(db: Session, document: Document) -> None:
    """Index unstructured notes + line item descriptions for pgvector semantic retrieval."""
    parts: list[str] = []
    if document.notes:
        parts.append(document.notes)
    if document.line_items:
        item_desc = "; ".join(li.description for li in document.line_items if li.description)
        if item_desc:
            parts.append(f"Line items: {item_desc}")
    if document.human_review_notes:
        parts.append(f"Reviewer notes: {document.human_review_notes}")

    chunk_text = " | ".join(parts).strip()
    if not chunk_text:
        return

    # Remove old embeddings for this doc
    existing = db.scalars(
        select(DocumentNoteEmbedding).where(DocumentNoteEmbedding.document_id == document.id)
    ).all()
    for row in existing:
        db.delete(row)

    embedding_vec = generate_embedding(chunk_text)
    db.add(
        DocumentNoteEmbedding(
            company_id=document.company_id,
            document_id=document.id,
            chunk_text=chunk_text,
            embedding=embedding_vec,
        )
    )


def search_document_notes(
    db: Session, query_text: str, company_id: str, top_k: int = 5
) -> list[dict]:
    """
    Company-scoped semantic search over unstructured invoice notes using pgvector
    cosine_distance on Postgres and Python cosine similarity fallback otherwise.
    """
    query_vec = generate_embedding(query_text)
    dialect = db.bind.dialect.name if db.bind else "sqlite"

    if dialect == "postgresql" and has_pgvector():
        distance_col = DocumentNoteEmbedding.embedding.cosine_distance(query_vec).label("distance")
        stmt = (
            select(
                DocumentNoteEmbedding.document_id,
                DocumentNoteEmbedding.chunk_text,
                Document.invoice_number,
                Vendor.name.label("vendor_name"),
                distance_col,
            )
            .join(Document, Document.id == DocumentNoteEmbedding.document_id)
            .outerjoin(Vendor, Vendor.id == Document.vendor_id)
            .where(DocumentNoteEmbedding.company_id == company_id)
            .order_by(distance_col.asc())
            .limit(top_k)
        )
        rows = db.execute(stmt).all()
        return [
            {
                "document_id": r.document_id,
                "invoice_number": r.invoice_number,
                "vendor_name": r.vendor_name,
                "chunk_text": r.chunk_text,
                "similarity": round(max(0.0, 1.0 - float(r.distance)), 4),
            }
            for r in rows
        ]

    # Python cosine similarity fallback (SQLite tests or Postgres without pgvector)
    stmt = (
        select(
            DocumentNoteEmbedding.document_id,
            DocumentNoteEmbedding.chunk_text,
            DocumentNoteEmbedding.embedding,
            Document.invoice_number,
            Vendor.name.label("vendor_name"),
        )
        .join(Document, Document.id == DocumentNoteEmbedding.document_id)
        .outerjoin(Vendor, Vendor.id == Document.vendor_id)
        .where(DocumentNoteEmbedding.company_id == company_id)
    )
    rows = db.execute(stmt).all()
    scored = []
    for r in rows:
        sim = _cosine_similarity(query_vec, r.embedding)
        scored.append(
            {
                "document_id": r.document_id,
                "invoice_number": r.invoice_number,
                "vendor_name": r.vendor_name,
                "chunk_text": r.chunk_text,
                "similarity": round(sim, 4),
            }
        )
    scored.sort(key=lambda item: item["similarity"], reverse=True)
    return scored[:top_k]

