"""Pruebas del puente con Belo.

`BALANCES` replica la FORMA exacta de una respuesta real de belo_get_balances (29/11/2026),
con montos de ejemplo. Las transacciones siguen los campos que documenta belo_get_transaction
(status, approval, receipt.counterparty, receipt.netAmount, metadata.address); la cuenta usada
no tenía movimientos, así que los valores son de ejemplo.
"""
from decimal import Decimal

import pytest

from pact.agent import DEMO_BILLS, DEMO_MANDATE
from pact.belo import balances_from_belo, verify_belo_transaction
from pact.models import HumanApproval
from pact.policy import ProposalIn
from tests.test_agent import service

BALANCES = {"data": [
    {"currencyCode": "ARGt", "name": "Argentine Peso Token", "type": "fiat_token", "decimals": 2,
     "available": "150000.50", "earned": {"total": "0.00", "today": "0.00", "month": "0.00"}, "yield": {"rate": "19.00%"}},
    {"currencyCode": "USDC", "name": "USD Coin", "type": "stablecoin", "decimals": 6,
     "available": "120.000000", "earned": {"total": "0.000000", "today": "0.000000", "month": "0.000000"}, "yield": {"rate": "2.32%"}},
    {"currencyCode": "PERt", "name": "Peruvian Sol Token", "type": "fiat_token", "decimals": 2,
     "available": "0.00", "earned": {"total": "0.00", "today": "0.00", "month": "0.00"}, "yield": {"rate": "2.50%"}},
]}


def tx(amount="38500", name="Luz del hogar", status="success", approval="approved"):
    return {"id": "3f1c2b9e-0000-4000-8000-000000000001", "type": "transfer", "status": status,
            "currencyCode": "ARGt", "approval": {"status": approval},
            "metadata": {"address": "luzdelhogar", "addressType": "BELOTAG"},
            "receipt": {"counterparty": {"name": name, "belotag": "luzdelhogar"},
                        "netAmount": amount, "debits": [{"currency": "ARS", "amount": amount}]}}


def test_balances_use_decimal_and_map_codes():
    bal = balances_from_belo(BALANCES)
    assert bal["ARS"] == Decimal("150000.50") and bal["USDC"] == Decimal("120.000000") and bal["PEN"] == 0


def test_real_belo_payment_verified():
    svc = service()
    p = svc.propose(ProposalIn(mandate_id="M-1", agent_id=DEMO_MANDATE["agent_id"], **DEMO_BILLS[0]))
    p = svc.register_belo_operation(p.proposal_id, tx())
    assert p.status == "executed" and "Belo" in p.explanation


@pytest.mark.parametrize("bad,cid", [
    ({"amount": "3850"}, "BELO-3"),           # monto distinto
    ({"name": "Otra persona"}, "BELO-5"),     # destinatario distinto
    ({"status": "failed"}, "BELO-1"),
    ({"approval": "rejected"}, "BELO-2"),
])
def test_mismatches_rejected(bad, cid):
    svc = service()
    p = svc.propose(ProposalIn(mandate_id="M-1", agent_id=DEMO_MANDATE["agent_id"], **DEMO_BILLS[0]))
    crit = verify_belo_transaction(p, tx(**bad))
    assert any(c.id == cid and c.result == "FAIL" for c in crit)
    assert svc.register_belo_operation(p.proposal_id, tx(**bad)).status == "failed"


def test_pending_is_not_verified():
    svc = service()
    p = svc.propose(ProposalIn(mandate_id="M-1", agent_id=DEMO_MANDATE["agent_id"], **DEMO_BILLS[0]))
    assert svc.register_belo_operation(p.proposal_id, tx(status="pending")).status == "failed"


def test_blocked_proposal_cannot_be_registered():
    svc = service()
    p = svc.propose(ProposalIn(mandate_id="M-1", agent_id=DEMO_MANDATE["agent_id"], **DEMO_BILLS[6]))  # XJ-PAY
    with pytest.raises(PermissionError):
        svc.register_belo_operation(p.proposal_id, tx(name="XJ-PAY*SERVICIOS", amount="54000"))


def test_high_amount_needs_belo_or_pact_approval():
    svc = service()
    p = svc.propose(ProposalIn(mandate_id="M-1", agent_id=DEMO_MANDATE["agent_id"], **DEMO_BILLS[2]))  # alquiler
    assert p.status == "pending_approval"
    ok = svc.register_belo_operation(p.proposal_id, tx(amount="180000", name="Alquiler depto"))
    assert ok.status == "executed"  # aprobado en Belo con código
