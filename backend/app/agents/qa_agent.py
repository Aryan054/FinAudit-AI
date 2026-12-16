from __future__ import annotations

import logging
import time
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.session import get_readonly_db_session
from app.schemas.api import ChartSpec, QAResponse, SemanticMatch
from app.services.embeddings import search_document_notes
from app.services.observability import start_trace
from app.services.sql_safety import SQLSafetyError, scope_sql_to_company, validate_readonly_sql

logger = logging.getLogger(__name__)

SCHEMA_CONTEXT = """PostgreSQL Schema for FinAudit AI:
1. vendors (
   id VARCHAR(36) PK,
   name VARCHAR(255),
   normalized_name VARCHAR(255),
   gstin VARCHAR(32),
   tax_id VARCHAR(64),
   email VARCHAR(255),
   address TEXT,
   created_at TIMESTAMP
)
2. documents (
   id VARCHAR(36) PK,
   batch_id VARCHAR(36),
   vendor_id VARCHAR(36) FK -> vendors.id,
   filename VARCHAR(255),
   document_type VARCHAR(32) -- 'invoice', 'bank_statement', 'tax_pdf',
   invoice_number VARCHAR(128),
   invoice_date DATE,
   due_date DATE,
   payment_status VARCHAR(32) -- 'paid', 'unpaid', 'overdue', 'partial',
   currency VARCHAR(12),
   subtotal NUMERIC(14,2),
   cgst NUMERIC(14,2),
   sgst NUMERIC(14,2),
   igst NUMERIC(14,2),
   other_tax NUMERIC(14,2),
   total_tax NUMERIC(14,2),
   total_amount NUMERIC(14,2),
   tax_discrepancy NUMERIC(14,2),
   confidence_score FLOAT,
   status VARCHAR(32) -- 'queued', 'processing', 'needs_review', 'approved', 'rejected', 'failed',
   requires_human_review BOOLEAN,
   notes TEXT,
   created_at TIMESTAMP
)
3. line_items (
   id VARCHAR(36) PK,
   document_id VARCHAR(36) FK -> documents.id,
   description TEXT,
   hsn_sac_code VARCHAR(32),
   quantity NUMERIC(12,3),
   unit_price NUMERIC(14,2),
   tax_rate NUMERIC(6,2),
   tax_amount NUMERIC(14,2),
   line_total NUMERIC(14,2)
)
4. audit_findings (
   id VARCHAR(36) PK,
   document_id VARCHAR(36) FK -> documents.id,
   rule_code VARCHAR(64),
   severity VARCHAR(16) -- 'low', 'medium', 'high', 'critical',
   message TEXT,
   resolved BOOLEAN,
   created_at TIMESTAMP
)
"""


class SQLGenerationPlan(BaseModel):
    sql: str = Field(..., description="A single read-only PostgreSQL SELECT or WITH query")
    chart_type: Literal["bar", "line", "pie", "kpi", "table"] = "bar"
    chart_title: str = "Financial Audit Query Results"
    x_key: str | None = None
    y_key: str | None = None
    reasoning: str = ""


class QAAnswerSynthesis(BaseModel):
    answer: str = Field(..., description="Exact numerical and grounded explanation answering the user question")


def _fallback_sql_plan(question: str, dialect: str) -> SQLGenerationPlan:
    """Deterministic NL-to-SQL plans for common financial audit questions when Gemini key is absent."""
    q = question.lower()

    if "tax discrepancy" in q or "discrepancy" in q:
        q3_filter = (
            "AND EXTRACT(QUARTER FROM d.invoice_date) = 3"
            if dialect == "postgresql"
            else "AND CAST(strftime('%m', d.invoice_date) AS INTEGER) BETWEEN 7 AND 9"
        )
        if "q3" not in q:
            q3_filter = ""
        return SQLGenerationPlan(
            sql=f"""
                SELECT v.name AS vendor_name,
                       ROUND(SUM(d.tax_discrepancy), 2) AS total_tax_discrepancy,
                       COUNT(d.id) AS invoice_count
                FROM documents d
                JOIN vendors v ON v.id = d.vendor_id
                WHERE d.tax_discrepancy > 0 {q3_filter}
                GROUP BY v.name
                ORDER BY total_tax_discrepancy DESC
                LIMIT 20
            """.strip(),
            chart_type="bar",
            chart_title="Tax Discrepancy by Vendor",
            x_key="vendor_name",
            y_key="total_tax_discrepancy",
            reasoning="Aggregates tax_discrepancy grouped by vendor.",
        )

    if "overdue" in q or "over 50" in q or "50,000" in q or "50000" in q:
        threshold = 50000 if ("50000" in q or "50,000" in q) else 0
        return SQLGenerationPlan(
            sql=f"""
                SELECT d.invoice_number,
                       v.name AS vendor_name,
                       d.due_date,
                       d.total_amount,
                       d.currency,
                       d.payment_status,
                       d.status
                FROM documents d
                LEFT JOIN vendors v ON v.id = d.vendor_id
                WHERE (d.payment_status = 'overdue' OR (d.payment_status = 'unpaid' AND d.due_date < CURRENT_DATE))
                  AND d.total_amount > {threshold}
                ORDER BY d.total_amount DESC
                LIMIT 50
            """.strip(),
            chart_type="bar",
            chart_title="Overdue Invoices",
            x_key="invoice_number",
            y_key="total_amount",
            reasoning="Lists overdue invoices above threshold ordered by amount.",
        )

    if "duplicate" in q or "anomal" in q or "flagged" in q or "review" in q:
        return SQLGenerationPlan(
            sql="""
                SELECT af.rule_code,
                       af.severity,
                       COUNT(af.id) AS finding_count
                FROM audit_findings af
                GROUP BY af.rule_code, af.severity
                ORDER BY finding_count DESC
                LIMIT 20
            """.strip(),
            chart_type="bar",
            chart_title="Audit Findings by Rule",
            x_key="rule_code",
            y_key="finding_count",
            reasoning="Summarizes compliance findings grouped by rule_code.",
        )

    return SQLGenerationPlan(
        sql="""
            SELECT COALESCE(v.name, 'Unknown') AS vendor_name,
                   COUNT(d.id) AS document_count,
                   ROUND(SUM(d.total_amount), 2) AS total_spend,
                   ROUND(SUM(d.total_tax), 2) AS total_tax
            FROM documents d
            LEFT JOIN vendors v ON v.id = d.vendor_id
            GROUP BY v.name
            ORDER BY total_spend DESC
            LIMIT 25
        """.strip(),
        chart_type="bar",
        chart_title="Spend & Tax by Vendor",
        x_key="vendor_name",
        y_key="total_spend",
        reasoning="Summarizes total spend and tax by vendor.",
    )


def _serialize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for row in rows:
        clean: dict[str, Any] = {}
        for k, v in row.items():
            if isinstance(v, Decimal):
                clean[k] = float(v)
            elif hasattr(v, "isoformat"):
                clean[k] = v.isoformat()
            else:
                clean[k] = v
        serialized.append(clean)
    return serialized


def _synthesize_fallback_answer(
    question: str,
    rows: list[dict[str, Any]],
    semantic_matches: list[dict[str, Any]],
) -> str:
    if not rows and not semantic_matches:
        return "No matching financial records or invoice notes were found for your query."

    parts: list[str] = []
    if rows:
        top = rows[0]
        formatted_top = ", ".join(f"{k}: {v}" for k, v in top.items())
        parts.append(f"Query returned {len(rows)} record(s). Top result -> {formatted_top}.")
        if len(rows) > 1:
            parts.append(
                "Additional rows include "
                + "; ".join(", ".join(f"{k}={v}" for k, v in r.items()) for r in rows[1:4])
                + "."
            )
    if semantic_matches:
        parts.append(
            f"Found {len(semantic_matches)} semantically relevant invoice note(s) "
            f"(e.g., {semantic_matches[0].get('invoice_number') or semantic_matches[0]['document_id']}: "
            f"\"{semantic_matches[0]['chunk_text'][:140]}\")."
        )
    return " ".join(parts)


def run_financial_qa_agent(
    db: Session,
    question: str,
    company_id: str,
    top_k_notes: int = 5,
) -> QAResponse:
    """
    Company-scoped hybrid pgvector + safe Read-Only Text-to-SQL Financial Q&A Agent.
    """
    settings = get_settings()
    dialect = db.bind.dialect.name if db.bind else "sqlite"

    with start_trace(
        "financial_qa_agent",
        {"question": question, "company_id": company_id},
        company_id=company_id,
    ) as trace_ctx:
        # 1. Company-scoped semantic search over unstructured invoice notes
        t_sem = time.perf_counter()
        semantic_raw = search_document_notes(db, question, company_id=company_id, top_k=top_k_notes)
        semantic_matches = [SemanticMatch(**m) for m in semantic_raw]
        trace_ctx.record_step(
            db=db,
            agent_step="pgvector_semantic_search",
            model_name=settings.gemini_embedding_model if settings.has_gemini_key else "local-hash-embedding",
            latency_ms=int((time.perf_counter() - t_sem) * 1000),
            output_payload={"matches": len(semantic_matches)},
        )

        # 2. Generate SQL + chart plan
        t_sql_gen = time.perf_counter()
        plan: SQLGenerationPlan | None = None
        if settings.has_gemini_key:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(
                    api_key=settings.gemini_api_key,
                    http_options=types.HttpOptions(timeout=25000),
                )
                notes_ctx = "\n".join(
                    f"- Doc {m.invoice_number or m.document_id} ({m.vendor_name}): {m.chunk_text}"
                    for m in semantic_matches
                )
                prompt = (
                    f"You are a PostgreSQL financial analyst.\n{SCHEMA_CONTEXT}\n"
                    f"Relevant invoice notes from pgvector:\n{notes_ctx or 'None'}\n\n"
                    f"User question: {question}\n"
                    "Generate a strictly read-only SELECT/WITH SQL query (dialect: "
                    f"{dialect}) and suggest a chart configuration."
                )
                resp = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=SQLGenerationPlan,
                        temperature=0.0,
                    ),
                )
                plan = SQLGenerationPlan.model_validate_json(resp.text)
                usage = getattr(resp, "usage_metadata", None)
                pt = int(getattr(usage, "prompt_token_count", 0) or 0)
                ct = int(getattr(usage, "candidates_token_count", 0) or 0)
                trace_ctx.record_step(
                    db=db,
                    agent_step="text_to_sql_planner",
                    model_name=settings.gemini_model,
                    prompt_tokens=pt,
                    completion_tokens=ct,
                    latency_ms=int((time.perf_counter() - t_sql_gen) * 1000),
                    output_payload=plan.model_dump(mode="json"),
                )
            except Exception as exc:
                logger.warning("Gemini SQL generation failed (%s); using fallback SQL plan.", exc)

        if plan is None:
            plan = _fallback_sql_plan(question, dialect=dialect)
            trace_ctx.record_step(
                db=db,
                agent_step="text_to_sql_planner",
                model_name="deterministic-nl-sql",
                latency_ms=int((time.perf_counter() - t_sql_gen) * 1000),
                output_payload=plan.model_dump(mode="json"),
            )

        # 3. Validate SQL safety and execute on strictly read-only DB session
        safe_sql = ""
        sql_rows: list[dict[str, Any]] = []
        sql_error: str | None = None
        try:
            safe_sql = validate_readonly_sql(plan.sql)
            scoped_sql = scope_sql_to_company(safe_sql, dialect=dialect)
            with get_readonly_db_session() as ro_db:
                result = ro_db.execute(text(scoped_sql), {"company_id": company_id})
                sql_rows = _serialize_rows([dict(r._mapping) for r in result.fetchall()])
        except SQLSafetyError as exc:
            sql_error = f"Blocked unsafe SQL: {exc}"
            logger.warning(sql_error)
        except Exception as exc:
            sql_error = f"SQL execution error: {exc}"
            logger.warning(sql_error)

        # 4. Synthesize exact numerical answer
        t_ans = time.perf_counter()
        answer_text: str | None = None
        if settings.has_gemini_key and sql_error is None:
            try:
                from google import genai
                from google.genai import types

                client = genai.Client(
                    api_key=settings.gemini_api_key,
                    http_options=types.HttpOptions(timeout=25000),
                )
                synth_prompt = (
                    f"User Question: {question}\n"
                    f"Executed SQL: {safe_sql}\n"
                    f"SQL Result Rows: {sql_rows[:25]}\n"
                    f"Semantic Note Matches: {[m.model_dump() for m in semantic_matches]}\n\n"
                    "Provide a concise, accurate answer grounded strictly in the SQL rows and semantic notes above."
                )
                resp = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=synth_prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=QAAnswerSynthesis,
                        temperature=0.1,
                    ),
                )
                answer_text = QAAnswerSynthesis.model_validate_json(resp.text).answer
                usage = getattr(resp, "usage_metadata", None)
                pt = int(getattr(usage, "prompt_token_count", 0) or 0)
                ct = int(getattr(usage, "candidates_token_count", 0) or 0)
                trace_ctx.record_step(
                    db=db,
                    agent_step="qa_answer_synthesizer",
                    model_name=settings.gemini_model,
                    prompt_tokens=pt,
                    completion_tokens=ct,
                    latency_ms=int((time.perf_counter() - t_ans) * 1000),
                )
            except Exception as exc:
                logger.warning("Gemini answer synthesis failed (%s); using fallback.", exc)

        if not answer_text:
            if sql_error:
                answer_text = f"Unable to execute query safely ({sql_error})."
            else:
                answer_text = _synthesize_fallback_answer(question, sql_rows, semantic_raw)

        db.commit()

        # Infer x_key / y_key cleanly if not set or absent from returned columns
        x_key = plan.x_key
        y_key = plan.y_key
        if sql_rows:
            cols = list(sql_rows[0].keys())
            if not x_key or x_key not in cols:
                x_key = cols[0]
            if not y_key or y_key not in cols:
                numeric_cols = [
                    c for c in cols if isinstance(sql_rows[0].get(c), (int, float))
                ]
                y_key = numeric_cols[0] if numeric_cols else (cols[1] if len(cols) > 1 else cols[0])

        chart = ChartSpec(
            type=plan.chart_type,
            title=plan.chart_title,
            x_key=x_key,
            y_key=y_key,
            data=sql_rows,
        )

        return QAResponse(
            question=question,
            answer=answer_text,
            sql_query=safe_sql or plan.sql,
            sql_rows=sql_rows,
            semantic_matches=semantic_matches,
            chart=chart,
            trace_id=trace_ctx.trace_id,
            latency_ms=trace_ctx.elapsed_ms,
            token_usage=trace_ctx.total_tokens,
        )

