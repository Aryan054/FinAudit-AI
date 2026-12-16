from __future__ import annotations

import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import ObservabilityMetric

logger = logging.getLogger(__name__)

_langfuse_client = None


def get_langfuse_client():
    """Initialize Langfuse client if keys are provided; gracefully returns None otherwise."""
    global _langfuse_client
    settings = get_settings()
    if not settings.langfuse_enabled:
        return None
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        return None
    if _langfuse_client is None:
        try:
            from langfuse import Langfuse

            _langfuse_client = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key,
                host=settings.langfuse_host,
            )
        except Exception as exc:
            logger.warning("Failed to initialize Langfuse client: %s", exc)
            return None
    return _langfuse_client


def is_langfuse_configured() -> bool:
    settings = get_settings()
    return bool(settings.langfuse_enabled and settings.langfuse_public_key and settings.langfuse_secret_key)


@dataclass
class TraceContext:
    trace_id: str
    workflow: str
    company_id: str | None = None
    langfuse_trace: Any = None
    total_tokens: int = 0
    start_time: float = field(default_factory=time.perf_counter)

    @property
    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self.start_time) * 1000)

    def record_step(
        self,
        db: Session | None,
        agent_step: str,
        model_name: str,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        latency_ms: int = 0,
        status: str = "success",
        input_payload: Any = None,
        output_payload: Any = None,
    ) -> None:
        step_total = prompt_tokens + completion_tokens
        self.total_tokens += step_total

        if self.langfuse_trace is not None:
            try:
                self.langfuse_trace.generation(
                    name=agent_step,
                    model=model_name,
                    input=input_payload,
                    output=output_payload,
                    usage={
                        "input": prompt_tokens,
                        "output": completion_tokens,
                        "total": step_total,
                    },
                    metadata={"latency_ms": latency_ms, "status": status},
                )
            except Exception as exc:
                logger.debug("Langfuse generation logging skipped: %s", exc)

        if db is not None:
            db.add(
                ObservabilityMetric(
                    company_id=self.company_id,
                    trace_id=self.trace_id,
                    workflow=self.workflow,
                    agent_step=agent_step,
                    model_name=model_name,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=step_total,
                    latency_ms=latency_ms,
                    status=status,
                )
            )


@contextmanager
def start_trace(workflow: str, metadata: dict[str, Any] | None = None, company_id: str | None = None):
    trace_id = str(uuid.uuid4())
    lf = get_langfuse_client()
    lf_trace = None
    if lf is not None:
        try:
            lf_trace = lf.trace(id=trace_id, name=workflow, metadata=metadata or {})
        except Exception as exc:
            logger.debug("Langfuse trace creation failed: %s", exc)

    ctx = TraceContext(
        trace_id=trace_id,
        workflow=workflow,
        company_id=company_id,
        langfuse_trace=lf_trace,
    )
    try:
        yield ctx
    finally:
        if lf is not None:
            try:
                lf.flush()
            except Exception:
                pass

