from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agents.qa_agent import run_financial_qa_agent
from app.api.deps import enforce_rate_limit, get_current_user
from app.db.models import User
from app.db.session import get_db
from app.schemas.api import QARequest, QAResponse

router = APIRouter(prefix="/qa", tags=["Natural Language SQL & Financial Q&A"])


@router.post(
    "/ask",
    response_model=QAResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def ask_financial_question(
    payload: QARequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Execute company-scoped hybrid pgvector semantic search + safe Read-Only Text-to-SQL.
    """
    return run_financial_qa_agent(
        db=db,
        question=payload.question,
        company_id=current_user.company_id,
        top_k_notes=payload.top_k_notes,
    )
