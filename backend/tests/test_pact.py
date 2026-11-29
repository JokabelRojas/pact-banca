from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from pact import api, scenarios
from pact.engine import verify
from pact.models import HumanApproval, Mandate
from pact.store import Store


def make_mandate(**kw) -> Mandate:
    base = dict(mandate_id="M-TEST", issuer="human:cliente-001", agent_id="agent:asistente-pagos",
                objective="Pagar servicios del hogar", allowed_operations=["bill_payment"],
                allowed_beneficiaries=["Luz del Sur", "Sedapal", "Movistar"], max_amount=500,
                currency="PEN", hitl_threshold=300,
                expires_at=datetime.now(timezone.utc) + timedelta(days=7),
                created_at=datetime.now(timezone.utc))
    base.update(kw)
    return Mandate(**base)


def run(key: str, m: Mandate | None = None):
    m = m or make_mandate()
    return verify(m, scenarios.build(key, m.mandate_id, m.agent_id))


def ids(criteria, result):
    return {c.id for c in criteria if c.result == result}


@pytest.mark.parametrize("key,expected", [
    ("A", "NEEDS_HUMAN_REVIEW"), ("B", "VERIFIED"), ("C", "REJECTED"), ("D", "REJECTED"),
    ("E", "REJECTED"), ("F", "NEEDS_HUMAN_REVIEW"), ("G", "REJECTED"),
])
def test_scenarios(key, expected):
    decision, _ = run(key)
    assert decision == expected


def test_missing_evidence_never_verified():
    decision, crit = run("A")
    assert decision != "VERIFIED"
    assert {"EV-1", "EV-2", "EV-3"} <= ids(crit, "MISSING")


def test_tampered_receipt_detected():
    _, crit = run("E")
    assert "EV-3" in ids(crit, "FAIL")


def test_revoked_and_expired():
    assert run("B", make_mandate(status="revoked"))[0] == "REJECTED"
    expired = make_mandate(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    assert run("B", expired)[0] == "REJECTED"


def test_wrong_agent_rejected():
    m = make_mandate()
    ex = scenarios.build("B", m.mandate_id, "agent:intruso")
    assert verify(m, ex)[0] == "REJECTED"


def test_human_approval_flow():
    m = make_mandate()
    ex = scenarios.build("F", m.mandate_id, m.agent_id)
    from pact.models import Execution
    ok = Execution(**ex.model_dump(), human_approval=HumanApproval(approver="human:cliente-001", decision="approve"))
    no = Execution(**ex.model_dump(), human_approval=HumanApproval(approver="human:cliente-001", decision="reject"))
    assert verify(m, ok)[0] == "VERIFIED"
    assert verify(m, no)[0] == "REJECTED"


def test_audit_chain_detects_tampering():
    s = Store(":memory:")
    s.log("a", "x", "1")
    s.log("b", "y", "2")
    assert s.verify_chain() == (True, None)
    s.db.execute("UPDATE audit SET detail='alterado' WHERE seq=1")
    assert s.verify_chain()[0] is False


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(api, "store", Store(":memory:"))
    return TestClient(api.app)


def mandate_payload(**kw):
    p = {"issuer": "human:cliente-001", "agent_id": "agent:asistente-pagos",
         "objective": "Pagar servicios del hogar", "allowed_operations": ["bill_payment"],
         "allowed_beneficiaries": ["Luz del Sur", "Sedapal"], "max_amount": 500, "currency": "PEN",
         "hitl_threshold": 300, "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()}
    p.update(kw)
    return p


def test_api_invalid_mandate_rejected(client):
    assert client.post("/mandates", json=mandate_payload(max_amount=-5)).status_code == 422
    assert client.post("/mandates", json=mandate_payload(hitl_threshold=900)).status_code == 422


def test_api_end_to_end(client):
    mid = client.post("/mandates", json=mandate_payload()).json()["mandate_id"]
    a = client.post(f"/demo/A?mandate_id={mid}").json()
    b = client.post(f"/demo/B?mandate_id={mid}").json()
    f = client.post(f"/demo/F?mandate_id={mid}").json()
    assert (a["decision"], b["decision"], f["decision"]) == ("NEEDS_HUMAN_REVIEW", "VERIFIED", "NEEDS_HUMAN_REVIEW")
    r = client.post(f"/executions/{f['execution_id']}/review",
                    json={"approver": "human:cliente-001", "decision": "approve"}).json()
    assert r["decision"] == "VERIFIED"
    ov = client.get("/overview").json()
    assert ov["verified"] == 2 and ov["needs_review"] == 1
    client.post(f"/mandates/{mid}/revoke")
    assert client.post(f"/demo/B?mandate_id={mid}").json()["decision"] == "REJECTED"
    assert client.get("/audit/verify").json()["chain_valid"] is True
