# FinAudit AI — Autonomous Multi-Agent Financial Document & Audit Assistant

Production-grade multi-agent financial auditing system powered by **LangGraph**, **Gemini Structured Outputs**, **PostgreSQL + pgvector**, **FastAPI**, **Celery + Redis**, **Langfuse**, and **React + TypeScript**.

## Architecture & Core Features

### 1. Multi-Agent Ingestion & Extraction Pipeline (`backend/app/agents/`)
- **LangGraph Supervisor (`supervisor.py`)**: Orchestrates document ingestion across specialized nodes (`extractor` → `compliance` → `human_review` [HITL `interrupt()`] → `finalize`).
- **Extractor Agent (`extractor.py`)**: Uses Google GenAI (`google-genai`) with Pydantic `response_schema=ExtractedDocument` Structured Outputs to parse messy B2B invoices, bank statements, and tax PDFs into strict JSON (vendor details, GSTIN, line items, CGST/SGST/IGST breakdown, due dates, confidence score). Includes an offline deterministic parser fallback when `GEMINI_API_KEY` is unset.
- **Compliance & Anomaly Agent (`compliance.py`)**:
  - Cross-checks `subtotal + total_tax == total_amount`, `cgst + sgst + igst + other_tax == total_tax`, and line item sums using exact `Decimal` arithmetic.
  - Flags duplicate invoice numbers in PostgreSQL.
  - Detects unusual pricing spikes compared to historical vendor totals and per-item unit prices.
- **Human-in-the-Loop (HITL) State**: Pauses LangGraph execution via `interrupt()` whenever anomalies or low confidence are detected, surfacing the flagged document in the UI for human approval, rejection, or figure correction before resuming via `Command(resume=...)`.

### 2. Natural Language SQL & Financial Q&A Agent (`backend/app/agents/qa_agent.py`)
- **Hybrid Retrieval**: Combines `pgvector` cosine similarity search (`document_note_embeddings`) over unstructured invoice notes with a **Text-to-SQL Agent**.
- **Read-Only SQL Safety (`services/sql_safety.py`)**: Validates AST/tokens via `sqlparse` (allows single `SELECT`/`WITH` only, blocks DML/DDL/comments/system schemas, enforces table allowlist and `LIMIT`) and executes on a strictly `SET TRANSACTION READ ONLY` session with `statement_timeout`.
- Returns exact numerical answers, executed SQL transparency, semantic matches, and auto-generated Recharts chart configurations.

### 3. Backend Engineering & Observability
- **Async Batch Processing**: FastAPI + Celery + Redis handles multi-file uploads without blocking the API.
- **Idempotency & Rate Limiting (`services/redis_service.py`)**: Redis-backed sliding-window rate limiter (`429 Too Many Requests` + `Retry-After`) and `Idempotency-Key` response caching/locking so duplicate uploads never corrupt financial records.
- **LLM Tracing (`services/observability.py`)**: Integrates **Langfuse** traces and step-level token/latency generations alongside local PostgreSQL `observability_metrics` telemetry.

---

## Quick Start

### Option A: Full Stack with Docker Compose (Recommended)
1. Copy `.env.example` to `.env` and add your `GEMINI_API_KEY` (and optional `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY`):
   ```bash
   cp .env.example .env
   ```
2. Launch PostgreSQL (`pgvector`), Redis, FastAPI, Celery Worker, and React UI:
   ```bash
   docker compose up --build
   ```
3. Open:
   - **Frontend Dashboard**: http://localhost:5173
   - **FastAPI Docs (Swagger)**: http://localhost:8000/docs

### Option B: Local Backend Development & Tests
```bash
cd backend
uv venv .venv
.venv\Scripts\activate
uv pip install -r requirements.txt
pytest -v
```
Start the backend locally:
```bash
uvicorn app.main:app --reload
```
And the frontend:
```bash
cd frontend
npm install
npm run dev
```

