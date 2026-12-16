from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field


class FindingItem(BaseModel):
    rule_code: str
    severity: Literal["low", "medium", "high", "critical"]
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ComplianceReport(BaseModel):
    passed: bool
    requires_human_review: bool
    math_verified: bool
    duplicate_detected: bool
    price_spike_detected: bool
    tax_discrepancy: Decimal = Decimal("0.00")
    findings: list[FindingItem] = Field(default_factory=list)
    summary: str = ""

