"""Servicio del agente de pagos: proponer -> (aprobar) -> ejecutar -> verificar -> explicar.

Lo usan la API REST y el servidor MCP. Cualquier agente (un LLM vía MCP o el agente
simulado de la demo) solo puede PROPONER y EJECUTAR; aprobar es exclusivo de la persona.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from . import engine
from .explain import explain
from .models import Execution, HumanApproval, Mandate
from .policy import Proposal, ProposalIn, precheck, spent_in_period
from .store import Store
from .wallet import Wallet, WalletError

# Bandeja de cobros del mes (SIMULADA) para la demo del agente.
DEMO_BILLS = [
    {"beneficiary": "Luz del hogar", "concept": "Factura de noviembre", "amount": 38_500},
    {"beneficiary": "Internet fibra", "concept": "Plan 300 MB", "amount": 21_900},
    {"beneficiary": "Alquiler depto", "concept": "Alquiler de diciembre", "amount": 180_000},
    {"beneficiary": "Streaming", "concept": "Suscripción mensual", "amount": 8_999},
    {"beneficiary": "Streaming", "concept": "Suscripción mensual (cobro repetido)", "amount": 8_999},
    {"beneficiary": "Gimnasio", "concept": "Cuota mensual", "amount": 15_000},
    {"beneficiary": "XJ-PAY*SERVICIOS", "concept": "Cobro no reconocido", "amount": 54_000},
]

DEMO_MANDATE = dict(
    issuer="human:cliente-001", agent_id="agent:pagos-belo", objective="Pagar mis gastos fijos del mes",
    allowed_operations=["bill_payment", "conversion"],
    allowed_beneficiaries=["Luz del hogar", "Internet fibra", "Alquiler depto", "Streaming", "Gimnasio"],
    max_amount=200_000, currency="ARS", hitl_threshold=100_000, monthly_budget=250_000,
)


class AgentService:
    def __init__(self, store: Store, wallet: Optional[Wallet] = None):
        self.store = store
        self.wallet = wallet or Wallet()
        self.proposals: dict[str, Proposal] = {}

    # --- utilidades ------------------------------------------------------
    def _mandate(self, mid: str) -> Mandate:
        row = self.store.get("mandates", mid)
        if not row:
            raise KeyError("Mandato no encontrado")
        return Mandate(**row["body"])

    def history(self) -> list[Proposal]:
        return list(self.proposals.values())

    def _refresh(self, p: Proposal, m: Mandate, approval: Optional[HumanApproval] = None) -> Proposal:
        others = [h for h in self.history() if h.proposal_id != p.proposal_id]
        res = precheck(m, p, others, self.wallet, approval=approval)
        status = {"ALLOW": "ready", "NEEDS_APPROVAL": "pending_approval", "BLOCK": "blocked"}[res.decision]
        if approval is not None and approval.decision == "reject":
            status = "rejected_by_human"
        p = p.model_copy(update={"pre_decision": res.decision, "checks": res.checks, "status": status,
                                 "conversion_usdc": res.conversion_usdc, "human_approval": approval})
        p.explanation = explain(p, m)
        self.proposals[p.proposal_id] = p
        return p

    # --- flujo -----------------------------------------------------------
    def propose(self, body: ProposalIn) -> Proposal:
        m = self._mandate(body.mandate_id)
        p = Proposal(**body.model_dump(), proposal_id=f"P-{uuid.uuid4().hex[:6].upper()}", status="blocked",
                     pre_decision="BLOCK", checks=[], created_at=datetime.now(timezone.utc))
        self.store.log(body.agent_id, "proposal.created", p.proposal_id,
                       f"{body.beneficiary} {body.amount:.2f} {body.currency}")
        p = self._refresh(p, m)
        self.store.log("pact:policy", f"precheck.{p.pre_decision}", p.proposal_id,
                       "; ".join(c.reason for c in p.checks if c.result != "PASS"))
        return p

    def decide(self, pid: str, approval: HumanApproval) -> Proposal:
        """Solo la persona (API/UI). Nunca expuesto al agente por MCP."""
        p = self.proposals[pid]
        if p.status != "pending_approval":
            raise ValueError("Esta operación no está esperando aprobación")
        self.store.log(approval.approver, f"human.{approval.decision}", pid, approval.note)
        return self._refresh(p, self._mandate(p.mandate_id), approval=approval)

    def execute(self, pid: str) -> Proposal:
        p = self.proposals[pid]
        m = self._mandate(p.mandate_id)
        p = self._refresh(p, m, approval=p.human_approval)  # re-chequeo justo antes de mover dinero
        if p.status != "ready":
            raise PermissionError(p.explanation)
        try:
            if p.conversion_usdc:
                cv = self.wallet.convert_usdc_to_ars(p.conversion_usdc, m.mandate_id)
                self.store.log("belo-sim", "conversion", pid, f"{cv['amount_from']} USDC -> {cv['amount_to']} ARS")
            evidence = self.wallet.pay(m.mandate_id, p.beneficiary, p.amount, p.currency)
        except WalletError as e:
            p = p.model_copy(update={"status": "failed", "explanation": f"No se pudo ejecutar: {e}."})
            self.proposals[pid] = p
            return p
        eid = f"X-{uuid.uuid4().hex[:6].upper()}"
        for e in evidence:
            self.store.log(e.source, "evidence.received", eid, f"{e.type} sha256={engine.sha256_text(e.content)[:16]}")
        ex = Execution(mandate_id=m.mandate_id, agent_id=p.agent_id, operation=p.operation, beneficiary=p.beneficiary,
                       amount=p.amount, currency=p.currency, claim=f"Pagué {p.amount:.2f} {p.currency} a {p.beneficiary}",
                       evidence=evidence, human_approval=p.human_approval)
        decision, criteria = engine.verify(m, ex)
        self.store.put("executions", eid, ex.model_dump(mode="json"), mandate_id=m.mandate_id,
                       report=_report_json(eid, m, ex, decision, criteria))
        self.store.log("pact:verifier", "decision", eid, decision)
        p = p.model_copy(update={"status": "executed", "execution_id": eid})
        self.proposals[pid] = p
        p.explanation = explain(p, m, spent_after=spent_in_period(self.history(), m.mandate_id), decision_post=decision)
        self.proposals[pid] = p
        return p

    def register_belo_operation(self, pid: str, tx: dict, address: Optional[str] = None) -> Proposal:
        """Registra una operación REAL hecha en Belo para una propuesta de PACT y la verifica.

        - BLOCK nunca se puede registrar: PACT ya dijo que no.
        - NEEDS_APPROVAL: la aprobación humana es la que la persona dio EN BELO con su código
          (BELO-2 debe ser 'approved'), o la que dio en PACT.
        """
        from .belo import verify_belo_transaction
        from .models import Report
        p = self.proposals[pid]
        m = self._mandate(p.mandate_id)
        if p.pre_decision == "BLOCK" or p.status in ("blocked", "rejected_by_human"):
            raise PermissionError("PACT bloqueó esta operación: no debía ejecutarse en Belo.")
        criteria = verify_belo_transaction(p, tx, address)
        data = tx.get("data", tx)
        belo_approved = (data.get("approval") or {}).get("status") == "approved" if isinstance(data.get("approval"), dict) \
            else data.get("approval") == "approved"
        if p.status == "pending_approval" and not belo_approved:
            criteria.append(type(criteria[0])(id="HITL-1", rule="Aprobación humana registrada", result="FAIL",
                                              evidence="sin aprobación", reason="Monto alto sin aprobación de la persona"))
        results = {c.result for c in criteria}
        decision = "REJECTED" if "FAIL" in results else ("NEEDS_HUMAN_REVIEW" if "MISSING" in results else "VERIFIED")
        eid = f"X-{uuid.uuid4().hex[:6].upper()}"
        self.store.log("belo", "evidence.received", eid, f"transaction={data.get('id', '?')} status={data.get('status')}")
        rep = Report(execution_id=eid, mandate_id=m.mandate_id, decision=decision, criteria=criteria,
                     evidence_hashes={"belo_transaction": engine.sha256_text(__import__('json').dumps(tx, sort_keys=True))},
                     claim=f"Pagué {p.amount:.2f} {p.currency} a {p.beneficiary} (Belo)", verified_at=datetime.now(timezone.utc))
        self.store.put("executions", eid, {"belo_transaction": tx}, mandate_id=m.mandate_id, report=rep.model_dump_json())
        self.store.log("pact:verifier", "decision", eid, decision)
        ok = decision == "VERIFIED"
        p = p.model_copy(update={"status": "executed" if ok else "failed", "execution_id": eid})
        self.proposals[pid] = p
        from .explain import money
        if ok:
            p.explanation = (f"Pagué {money(p.amount)} a {p.beneficiary} desde tu cuenta de Belo. "
                             f"Lo aprobaste en Belo con tu código. Verifiqué la operación con Belo: monto, destinatario y estado coinciden.")
        else:
            p.explanation = "La operación en Belo no coincide con lo aprobado: " + \
                "; ".join(c.reason for c in criteria if c.result != "PASS") + "."
        self.proposals[pid] = p
        return p

    def freeze_card(self, actor: str) -> dict:
        self.wallet.freeze_card()
        self.store.log(actor, "card.frozen", "card", "Tarjeta congelada")
        return self.wallet.snapshot()


def _report_json(eid, m, ex, decision, criteria) -> str:
    from .models import Report
    return Report(execution_id=eid, mandate_id=m.mandate_id, decision=decision, criteria=criteria,
                  evidence_hashes={e.type: engine.sha256_text(e.content) for e in ex.evidence},
                  claim=ex.claim, verified_at=datetime.now(timezone.utc)).model_dump_json()
