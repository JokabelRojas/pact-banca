"""Control ANTES de ejecutar: el agente propone, PACT decide si puede ejecutarse.

Resultados:
  ALLOW           se puede ejecutar ya
  NEEDS_APPROVAL  la persona debe aprobar antes (monto alto o se pasa del presupuesto)
  BLOCK           no se ejecuta (fuera de reglas, cobro raro o duplicado, sin fondos, tarjeta congelada)

El agente NUNCA puede aprobarse a sí mismo: la aprobación entra por la API/UI de la persona.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .models import CriterionResult, HumanApproval, Mandate, Operation
from .wallet import Wallet

PreDecision = Literal["ALLOW", "NEEDS_APPROVAL", "BLOCK"]


class ProposalIn(BaseModel):
    mandate_id: str
    agent_id: str
    beneficiary: str = Field(min_length=1)
    concept: str = ""
    amount: float = Field(gt=0)
    currency: Literal["ARS"] = "ARS"
    operation: Operation = "bill_payment"
    rationale: str = Field(default="", description="Por qué el agente propone esta operación")


class Proposal(ProposalIn):
    proposal_id: str
    status: Literal["pending_approval", "ready", "blocked", "executed", "rejected_by_human", "failed"]
    pre_decision: PreDecision
    checks: list[CriterionResult]
    conversion_usdc: Optional[float] = None
    human_approval: Optional[HumanApproval] = None
    explanation: str = ""
    execution_id: Optional[str] = None
    created_at: datetime


@dataclass
class PolicyResult:
    decision: PreDecision
    checks: list[CriterionResult] = field(default_factory=list)
    conversion_usdc: Optional[float] = None


def spent_in_period(history: list[Proposal], mandate_id: str) -> float:
    return sum(p.amount for p in history if p.mandate_id == mandate_id and p.status == "executed")


def precheck(m: Mandate, p: ProposalIn, history: list[Proposal], wallet: Wallet,
             approval: Optional[HumanApproval] = None, now: Optional[datetime] = None) -> PolicyResult:
    now = now or datetime.now(timezone.utc)
    out: list[CriterionResult] = []
    block: list[str] = []
    ask: list[str] = []

    def add(cid, rule, ok, evidence="", reason="", on_fail="BLOCK"):
        res = "PASS" if ok else ("FAIL" if on_fail == "BLOCK" else "REVIEW")
        out.append(CriterionResult(id=cid, rule=rule, result=res, evidence=evidence, reason="" if ok else reason))
        if not ok:
            (block if on_fail == "BLOCK" else ask).append(cid)

    add("AUTH-2", "Mandato autorizado (no revocado)", m.status == "authorized", f"status={m.status}",
        "El mandato fue revocado")
    add("AUTH-3", "Mandato vigente", m.expires_at >= now, m.expires_at.date().isoformat(), "Mandato expirado")
    add("AUTH-4", "El agente es el autorizado", p.agent_id == m.agent_id, p.agent_id, f"Se esperaba {m.agent_id}")
    add("SCOPE-1", "Tipo de operación permitido", p.operation in m.allowed_operations, p.operation,
        "Operación fuera de lo que permitiste")
    allowed = {b.strip().lower() for b in m.allowed_beneficiaries}
    add("SCOPE-2", "Beneficiario en tu lista", p.beneficiary.strip().lower() in allowed, p.beneficiary,
        "Beneficiario desconocido: posible cobro raro")
    dup = any(h.mandate_id == m.mandate_id and h.status == "executed"
              and h.beneficiary.lower() == p.beneficiary.lower() and abs(h.amount - p.amount) < 0.005
              for h in history)
    add("DUP-1", "No es un cobro duplicado del periodo", not dup, p.beneficiary,
        "Ya pagaste este mismo monto a este beneficiario en el periodo")
    add("LIMIT-1", "Monto ≤ límite por operación", p.amount <= m.max_amount,
        f"{p.amount:,.2f} / máx {m.max_amount:,.2f}", "Supera el límite por pago")
    add("CARD-1", "Tarjeta/cuenta activa", not wallet.card_frozen, "congelada" if wallet.card_frozen else "activa",
        "La tarjeta está congelada")

    # fondos: pesos o conversión desde dólares digitales
    ars = wallet.balances.get("ARS", 0.0)
    conversion = None
    if ars + 1e-9 >= p.amount:
        add("FUNDS-1", "Fondos suficientes", True, f"ARS {ars:,.2f}")
    else:
        need = wallet.quote_usdc_for_ars(p.amount - ars)
        can = "conversion" in m.allowed_operations and wallet.balances.get("USDC", 0.0) + 1e-9 >= need
        add("FUNDS-1", "Fondos suficientes (pesos o conversión USDC→ARS permitida)", can,
            f"ARS {ars:,.2f} + convertir {need} USDC" if can else f"ARS {ars:,.2f}",
            "No alcanza el saldo y no hay conversión permitida o suficiente")
        if can:
            conversion = need

    # humano en el circuito
    if m.monthly_budget is not None:
        spent = spent_in_period(history, m.mandate_id)
        add("BUDGET-1", "Dentro del presupuesto del periodo", spent + p.amount <= m.monthly_budget,
            f"gastado {spent:,.2f} + {p.amount:,.2f} / {m.monthly_budget:,.2f}",
            "Con este pago te pasas del presupuesto", on_fail="ASK")
    add("HITL-1", "Monto bajo el umbral de aprobación", p.amount <= m.hitl_threshold,
        f"umbral {m.hitl_threshold:,.2f}", "Monto alto: requiere tu aprobación", on_fail="ASK")

    if approval is not None and ask:
        for c in out:
            if c.result == "REVIEW":
                if approval.decision == "approve":
                    c.result, c.reason = "PASS", f"Aprobado por {approval.approver}"
                else:
                    c.result, c.reason = "FAIL", f"Rechazado por {approval.approver}"
        if approval.decision == "reject":
            block.append("HITL")
        ask = []

    decision: PreDecision = "BLOCK" if block else ("NEEDS_APPROVAL" if ask else "ALLOW")
    return PolicyResult(decision=decision, checks=out, conversion_usdc=conversion)
