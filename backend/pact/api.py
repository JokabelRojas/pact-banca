"""API REST de PACT Banca (FastAPI)."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from . import scenarios
from .agent import DEMO_BILLS, DEMO_MANDATE, AgentService
from .engine import sha256_text, verify
from .policy import Proposal, ProposalIn
from .wallet import Wallet
from .models import Execution, ExecutionIn, HumanApproval, Mandate, MandateIn, Report
from .store import Store

app = FastAPI(title="PACT Banca", version="0.2.0",
              description="Mandatos verificables, evidencia y auditoría para agentes de IA en banca.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
store = Store(os.environ.get("PACT_DB", "pact.db"))
agent = AgentService(store)


def _mandate(mid: str) -> Mandate:
    row = store.get("mandates", mid)
    if not row:
        raise HTTPException(404, "Mandato no encontrado")
    return Mandate(**row["body"])


def _run(eid: str, ex: Execution) -> Report:
    m = _mandate(ex.mandate_id)
    decision, criteria = verify(m, ex)
    report = Report(execution_id=eid, mandate_id=m.mandate_id, decision=decision, criteria=criteria,
                    evidence_hashes={e.type: sha256_text(e.content) for e in ex.evidence},
                    claim=ex.claim, verified_at=datetime.now(timezone.utc))
    store.put("executions", eid, ex.model_dump(mode="json"), mandate_id=m.mandate_id,
              report=report.model_dump_json())
    store.log("pact:verifier", "decision", eid, decision)
    return report


@app.post("/mandates", response_model=Mandate, status_code=201)
def create_mandate(body: MandateIn) -> Mandate:
    if body.hitl_threshold > body.max_amount:
        raise HTTPException(422, "El umbral de aprobación humana no puede superar el monto máximo")
    m = Mandate(**body.model_dump(), mandate_id=f"M-{uuid.uuid4().hex[:6].upper()}",
                created_at=datetime.now(timezone.utc))
    store.put("mandates", m.mandate_id, m.model_dump(mode="json"))
    store.log(m.issuer, "mandate.created", m.mandate_id, f"agente={m.agent_id} max={m.max_amount}")
    return m


@app.get("/mandates", response_model=list[Mandate])
def list_mandates() -> list[Mandate]:
    return [Mandate(**r["body"]) for r in store.all("mandates")]


@app.get("/mandates/{mid}", response_model=Mandate)
def get_mandate(mid: str) -> Mandate:
    return _mandate(mid)


@app.post("/mandates/{mid}/revoke", response_model=Mandate)
def revoke(mid: str, actor: str = "human:cliente") -> Mandate:
    m = _mandate(mid).model_copy(update={"status": "revoked"})
    store.put("mandates", mid, m.model_dump(mode="json"))
    store.log(actor, "mandate.revoked", mid)
    return m


@app.post("/executions", response_model=Report, status_code=201)
def submit(body: ExecutionIn) -> Report:
    eid = f"X-{uuid.uuid4().hex[:6].upper()}"
    store.log(body.agent_id, "execution.claim", eid, body.claim)
    for e in body.evidence:
        store.log(e.source, "evidence.received", eid, f"{e.type} sha256={sha256_text(e.content)[:16]}")
    return _run(eid, Execution(**body.model_dump()))


@app.get("/executions/{eid}", response_model=Report)
def get_report(eid: str) -> Report:
    row = store.get("executions", eid)
    if not row:
        raise HTTPException(404, "Ejecución no encontrada")
    return Report.model_validate(row["report"])


@app.post("/executions/{eid}/review", response_model=Report)
def review(eid: str, approval: HumanApproval) -> Report:
    row = store.get("executions", eid)
    if not row:
        raise HTTPException(404, "Ejecución no encontrada")
    ex = Execution(**row["body"]).model_copy(update={"human_approval": approval})
    store.log(approval.approver, f"human.{approval.decision}", eid, approval.note)
    return _run(eid, ex)


@app.post("/demo/{key}", response_model=Report, status_code=201)
def demo(key: str, mandate_id: str) -> Report:
    m = _mandate(mandate_id)
    try:
        return submit(scenarios.build(key, m.mandate_id, m.agent_id))
    except KeyError:
        raise HTTPException(404, f"Escenario desconocido. Opciones: {list(scenarios.CATALOG)}")


@app.get("/overview")
def overview() -> dict:
    reports = [Report.model_validate(r["report"]) for r in store.all("executions")]
    count = lambda d: sum(r.decision == d for r in reports)  # noqa: E731
    return {"mandates_active": sum(m.status == "authorized" for m in list_mandates()),
            "executions": len(reports), "verified": count("VERIFIED"),
            "rejected": count("REJECTED"), "needs_review": count("NEEDS_HUMAN_REVIEW")}


@app.get("/audit")
def audit() -> list[dict]:
    return store.audit()


@app.get("/audit/verify")
def audit_verify() -> dict:
    ok, broken = store.verify_chain()
    return {"chain_valid": ok, "broken_at_seq": broken}


# ======================= Agente de pagos (estilo Belo, datos simulados) =======================
@app.get("/wallet")
def wallet() -> dict:
    return agent.wallet.snapshot()


@app.post("/agent/setup", response_model=Mandate, status_code=201)
def demo_setup() -> Mandate:
    """Reinicia la billetera simulada y crea el mandato de la demo."""
    global agent
    agent = AgentService(store, Wallet())
    from datetime import timedelta
    return create_mandate(MandateIn(**DEMO_MANDATE, expires_at=datetime.now(timezone.utc) + timedelta(days=30)))


@app.get("/agent/inbox")
def inbox() -> list[dict]:
    return DEMO_BILLS


@app.post("/proposals", response_model=Proposal, status_code=201)
def propose(body: ProposalIn) -> Proposal:
    try:
        return agent.propose(body)
    except KeyError as e:
        raise HTTPException(404, str(e))


@app.get("/proposals", response_model=list[Proposal])
def proposals() -> list[Proposal]:
    return agent.history()


@app.post("/proposals/{pid}/decision", response_model=Proposal)
def human_decision(pid: str, approval: HumanApproval) -> Proposal:
    """Aprobación HUMANA. No se expone por MCP: el agente no puede aprobarse a sí mismo."""
    if pid not in agent.proposals:
        raise HTTPException(404, "Propuesta no encontrada")
    try:
        return agent.decide(pid, approval)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/proposals/{pid}/execute", response_model=Proposal)
def execute(pid: str) -> Proposal:
    if pid not in agent.proposals:
        raise HTTPException(404, "Propuesta no encontrada")
    try:
        return agent.execute(pid)
    except PermissionError as e:
        raise HTTPException(403, str(e))


@app.post("/card/freeze")
def freeze(actor: str = "human:cliente-001") -> dict:
    return agent.freeze_card(actor)


# ======================= Puente con el MCP REAL de Belo =======================
from pydantic import BaseModel as _BM  # noqa: E402


class BeloEvidence(_BM):
    transaction: dict
    address: Optional[str] = None


@app.post("/proposals/{pid}/belo", response_model=Proposal)
def belo_evidence(pid: str, body: BeloEvidence) -> Proposal:
    """Registra y verifica la transacción REAL de Belo (salida de belo_get_transaction)."""
    if pid not in agent.proposals:
        raise HTTPException(404, "Propuesta no encontrada")
    try:
        return agent.register_belo_operation(pid, body.transaction, body.address)
    except PermissionError as e:
        raise HTTPException(403, str(e))


@app.post("/wallet/sync-belo")
def sync_belo(payload: dict) -> dict:
    """Carga en PACT los saldos reales de Belo (salida de belo_get_balances)."""
    from .belo import balances_from_belo
    bal = balances_from_belo(payload)
    for k in ("ARS", "USDC"):
        if k in bal:
            agent.wallet.balances[k] = float(bal[k])
    store.log("belo", "wallet.synced", "wallet", ", ".join(f"{k}={v}" for k, v in bal.items()))
    return {"synced": {k: str(v) for k, v in bal.items()}, "wallet": agent.wallet.snapshot()}
