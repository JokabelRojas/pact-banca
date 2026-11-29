from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Decision = Literal["VERIFIED", "REJECTED", "NEEDS_HUMAN_REVIEW"]
Operation = Literal["bill_payment", "transfer", "card_payment"]


class MandateIn(BaseModel):
    issuer: str = Field(min_length=3, examples=["human:cliente-001"])
    agent_id: str = Field(min_length=3, examples=["agent:asistente-pagos"])
    objective: str = Field(min_length=5)
    allowed_operations: list[Operation] = Field(min_length=1)
    allowed_beneficiaries: list[str] = Field(min_length=1)
    max_amount: float = Field(gt=0)
    currency: Literal["PEN", "USD"] = "PEN"
    hitl_threshold: float = Field(ge=0)
    expires_at: datetime

    @field_validator("allowed_beneficiaries")
    @classmethod
    def no_empty(cls, v: list[str]) -> list[str]:
        v = [b.strip() for b in v if b.strip()]
        if not v:
            raise ValueError("al menos un beneficiario")
        return v


class Mandate(MandateIn):
    mandate_id: str
    status: Literal["authorized", "revoked"] = "authorized"
    created_at: datetime


class Evidence(BaseModel):
    type: Literal["receipt", "core_confirmation", "balance_snapshot"]
    source: str
    content: str  # JSON serializado; su SHA-256 se calcula en el servidor


class HumanApproval(BaseModel):
    approver: str = Field(min_length=3)
    decision: Literal["approve", "reject"]
    note: str = ""


class ExecutionIn(BaseModel):
    mandate_id: str
    agent_id: str
    operation: Operation
    beneficiary: str
    amount: float = Field(gt=0)
    currency: Literal["PEN", "USD"] = "PEN"
    claim: str = Field(min_length=1, description="Lo que el agente afirma haber hecho")
    evidence: list[Evidence] = []


class Execution(ExecutionIn):
    human_approval: Optional[HumanApproval] = None


class CriterionResult(BaseModel):
    id: str
    rule: str
    result: Literal["PASS", "FAIL", "MISSING", "REVIEW"]
    evidence: str = ""
    reason: str = ""


class Report(BaseModel):
    execution_id: str
    mandate_id: str
    decision: Decision
    criteria: list[CriterionResult]
    evidence_hashes: dict[str, str]
    claim: str
    verified_at: datetime
