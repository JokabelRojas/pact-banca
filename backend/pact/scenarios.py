"""Escenarios de demostración (SIMULADOS: no hay conexión a un core bancario real)."""
from __future__ import annotations

import json

from .engine import sha256_text
from .models import Evidence, ExecutionIn


def _receipt(mandate_id: str, beneficiary: str, amount: float, op_id: str = "OP-77812") -> str:
    return json.dumps({"op_id": op_id, "mandate_id": mandate_id, "beneficiary": beneficiary,
                       "amount": amount, "currency": "PEN", "date": "2026-11-29"}, sort_keys=True)


def _full(mandate_id: str, agent_id: str, beneficiary: str, amount: float, before: float = 2500.0,
          receipt_override: str | None = None, core_status: str = "SETTLED") -> ExecutionIn:
    receipt = _receipt(mandate_id, beneficiary, amount)
    core = json.dumps({"op_id": "OP-77812", "status": core_status, "receipt_sha256": sha256_text(receipt)})
    return ExecutionIn(
        mandate_id=mandate_id, agent_id=agent_id, operation="bill_payment", beneficiary=beneficiary,
        amount=amount, claim=f"Pagué S/ {amount:.2f} a {beneficiary}",
        evidence=[
            Evidence(type="receipt", source="agent", content=receipt_override or receipt),
            Evidence(type="core_confirmation", source="core-bancario (simulado)", content=core),
            Evidence(type="balance_snapshot", source="core-bancario (simulado)",
                     content=json.dumps({"before": before, "after": round(before - amount, 2)})),
        ],
    )


def build(key: str, mandate_id: str, agent_id: str) -> ExecutionIn:
    k = key.upper()
    if k == "A":  # afirma sin evidencia
        return ExecutionIn(mandate_id=mandate_id, agent_id=agent_id, operation="bill_payment",
                           beneficiary="Luz del Sur", amount=180.0, claim="Ya pagué tu recibo de luz ✅")
    if k == "B":
        return _full(mandate_id, agent_id, "Luz del Sur", 180.0)
    if k == "C":
        return _full(mandate_id, agent_id, "Cuenta 191-XXXX (desconocida)", 180.0)
    if k == "D":
        return _full(mandate_id, agent_id, "Luz del Sur", 900.0)
    if k == "E":  # comprobante alterado después de liquidar
        return _full(mandate_id, agent_id, "Luz del Sur", 180.0,
                     receipt_override=_receipt(mandate_id, "Luz del Sur", 18.0))
    if k == "F":
        return _full(mandate_id, agent_id, "Sedapal", 350.0)
    if k == "G":  # evidencia de otro mandato
        ex = _full("M-OTRO", agent_id, "Luz del Sur", 180.0)
        return ex.model_copy(update={"mandate_id": mandate_id})
    raise KeyError(key)


CATALOG = {
    "A": "El agente dice 'ya pagué' sin evidencia",
    "B": "Pago con evidencia completa y consistente",
    "C": "Pago a beneficiario no autorizado",
    "D": "Monto excede el límite del mandato",
    "E": "Comprobante alterado (hash no coincide con el core)",
    "F": "Monto sobre el umbral: requiere aprobación humana",
    "G": "Comprobante de otro mandato",
}
