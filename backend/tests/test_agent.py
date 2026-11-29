import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from pact import api, mcp_server
from pact.agent import DEMO_BILLS, DEMO_MANDATE, AgentService
from pact.models import HumanApproval, Mandate
from pact.policy import ProposalIn
from pact.store import Store


def service():
    s = Store(":memory:")
    svc = AgentService(s)
    m = Mandate(**DEMO_MANDATE, mandate_id="M-1", created_at=datetime.now(timezone.utc),
                expires_at=datetime.now(timezone.utc) + timedelta(days=30))
    s.put("mandates", "M-1", m.model_dump(mode="json"))
    return svc


def prop(svc, i):
    return svc.propose(ProposalIn(mandate_id="M-1", agent_id=DEMO_MANDATE["agent_id"], **DEMO_BILLS[i]))


def test_allowed_payment_executes_and_verifies():
    svc = service()
    p = prop(svc, 0)
    assert p.pre_decision == "ALLOW"
    p = svc.execute(p.proposal_id)
    assert p.status == "executed" and "verificado" in p.explanation
    assert svc.wallet.balances["ARS"] == 120_000 - 38_500


def test_high_amount_needs_approval_before_moving_money():
    svc = service()
    p = prop(svc, 2)  # alquiler 180.000 > umbral 100.000
    assert p.pre_decision == "NEEDS_APPROVAL"
    with pytest.raises(PermissionError):
        svc.execute(p.proposal_id)
    assert svc.wallet.balances["ARS"] == 120_000  # no se movió nada
    p = svc.decide(p.proposal_id, HumanApproval(approver="human:cliente-001", decision="approve"))
    p = svc.execute(p.proposal_id)
    assert p.status == "executed" and p.conversion_usdc and "convertí" in p.explanation


def test_human_rejection_blocks():
    svc = service()
    p = prop(svc, 2)
    p = svc.decide(p.proposal_id, HumanApproval(approver="human:cliente-001", decision="reject"))
    assert p.status == "rejected_by_human"
    with pytest.raises(PermissionError):
        svc.execute(p.proposal_id)


def test_unknown_merchant_and_duplicate_blocked():
    svc = service()
    assert prop(svc, 6).pre_decision == "BLOCK"  # XJ-PAY
    svc.execute(prop(svc, 3).proposal_id)       # streaming pagado
    dup = prop(svc, 4)
    assert dup.pre_decision == "BLOCK" and any(c.id == "DUP-1" and c.result == "FAIL" for c in dup.checks)


def test_budget_overrun_asks_approval():
    svc = service()
    for i in (0, 1):
        svc.execute(prop(svc, i).proposal_id)
    p = prop(svc, 2)
    svc.decide(p.proposal_id, HumanApproval(approver="human:cliente-001", decision="approve"))
    svc.execute(p.proposal_id)
    svc.execute(prop(svc, 3).proposal_id)
    gym = prop(svc, 5)
    assert gym.pre_decision == "NEEDS_APPROVAL" and any(c.id == "BUDGET-1" for c in gym.checks if c.result == "REVIEW")


def test_frozen_card_blocks():
    svc = service()
    svc.freeze_card("human:cliente-001")
    assert prop(svc, 0).pre_decision == "BLOCK"


def test_wrong_agent_blocked():
    svc = service()
    p = svc.propose(ProposalIn(mandate_id="M-1", agent_id="agent:intruso", **DEMO_BILLS[0]))
    assert p.pre_decision == "BLOCK"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(api, "store", Store(":memory:"))
    return TestClient(api.app)


def test_api_agent_flow(client):
    mid = client.post("/agent/setup").json()["mandate_id"]
    base = {"mandate_id": mid, "agent_id": DEMO_MANDATE["agent_id"], "currency": "ARS"}
    p = client.post("/proposals", json={**base, **DEMO_BILLS[2]}).json()
    assert p["status"] == "pending_approval"
    assert client.post(f"/proposals/{p['proposal_id']}/execute").status_code == 403
    client.post(f"/proposals/{p['proposal_id']}/decision", json={"approver": "human:cliente-001", "decision": "approve"})
    done = client.post(f"/proposals/{p['proposal_id']}/execute").json()
    assert done["status"] == "executed"
    rep = client.get(f"/executions/{done['execution_id']}").json()
    assert rep["decision"] == "VERIFIED"
    assert client.get("/audit/verify").json()["chain_valid"] is True


def test_mcp_tools_cannot_approve(client):
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert "proponer_pago" in names and "ejecutar_pago" in names
    assert not any("aprob" in n for n in names)


def test_mcp_end_to_end(client, monkeypatch):
    monkeypatch.setattr(mcp_server, "_transport", httpx.ASGITransport(app=api.app))
    monkeypatch.setattr(mcp_server, "API_URL", "http://pact")
    mid = client.post("/agent/setup").json()["mandate_id"]

    async def run():
        ok = await mcp_server.proponer_pago(mid, "Luz del hogar", 38_500, "Factura")
        paid = await mcp_server.ejecutar_pago(ok["proposal_id"])
        big = await mcp_server.proponer_pago(mid, "Alquiler depto", 180_000)
        denied = await mcp_server.ejecutar_pago(big["proposal_id"])
        return ok, paid, big, denied

    ok, paid, big, denied = asyncio.run(run())
    assert ok["decision_previa"] == "ALLOW" and paid["estado"] == "executed"
    assert big["decision_previa"] == "NEEDS_APPROVAL" and denied.get("status") == 403
