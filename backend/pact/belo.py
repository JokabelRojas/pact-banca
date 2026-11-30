"""Puente PACT ↔ MCP real de Belo (https://b2b.belo.app/mcp).

Arquitectura: el agente (un LLM) tiene conectados DOS servidores MCP:
  - PACT  (este repo): reglas antes de mover dinero, verificación, explicación y auditoría.
  - Belo  (oficial):   saldos, cotizaciones, transferencias; la persona aprueba en Belo con un código por correo.

Flujo:
  1. PACT.proponer_pago            → ALLOW / NEEDS_APPROVAL / BLOCK (reglas del cliente)
  2. Belo.preview → la persona aprueba en Belo con su código → Belo.confirm
  3. Belo.belo_get_transaction     → el agente entrega ese JSON a PACT.registrar_operacion_belo
  4. PACT verifica la transacción REAL de Belo contra la propuesta aprobada y lo explica en simple.

Este módulo traduce el formato real de Belo (observado con belo_get_balances,
belo_list_transactions y belo_get_transfer_networks el 29/11/2026) al modelo de PACT.
Los montos de Belo son strings decimales: se manejan con Decimal, nunca float.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from .models import CriterionResult

# Código de moneda en Belo → código que muestra PACT al usuario
BELO_TO_PACT = {"ARGt": "ARS", "BRAt": "BRL", "PERt": "PEN", "MEXt": "MXN", "COLt": "COP",
                "CHLt": "CLP", "BOLt": "BOB", "USDC": "USDC", "USDT": "USDT"}
PACT_TO_BELO = {v: k for k, v in BELO_TO_PACT.items()}


def dec(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def balances_from_belo(payload: dict) -> dict[str, Decimal]:
    """Respuesta de belo_get_balances → {"ARS": Decimal, "USDC": Decimal, ...}."""
    out: dict[str, Decimal] = {}
    for item in payload.get("data", []):
        code = BELO_TO_PACT.get(item.get("currencyCode"), item.get("currencyCode"))
        amount = dec(item.get("available"))
        if code and amount is not None:
            out[code] = amount
    return out


def _counterparty_matches(tx: dict, beneficiary: str, address: str | None) -> bool:
    receipt = tx.get("receipt") or {}
    cp = receipt.get("counterparty") or {}
    meta = tx.get("metadata") or {}
    candidates = {str(v).strip().lower() for v in (cp.get("name"), cp.get("belotag"), cp.get("alias"),
                                                     cp.get("cvu"), cp.get("cbu"), meta.get("address")) if v}
    wanted = {beneficiary.strip().lower()} | ({address.strip().lower()} if address else set())
    return bool(candidates & wanted)


def verify_belo_transaction(proposal: Any, tx: dict, address: str | None = None) -> list[CriterionResult]:
    """Verifica una transacción REAL de Belo (belo_get_transaction) contra la propuesta que PACT aprobó."""
    out: list[CriterionResult] = []

    def add(cid, rule, ok, evidence="", reason="", missing=False):
        res = "PASS" if ok else ("MISSING" if missing else "FAIL")
        out.append(CriterionResult(id=cid, rule=rule, result=res, evidence=evidence, reason="" if ok else reason))

    data = tx.get("data", tx)
    status = data.get("status")
    add("BELO-1", "Belo confirma la operación (success)", status == "success", f"status={status}",
        "La operación no terminó en éxito" if status not in (None, "pending", "awaiting_approval")
        else "La operación sigue pendiente en Belo", missing=status in (None, "pending", "awaiting_approval"))

    approval = (data.get("approval") or {}).get("status") if isinstance(data.get("approval"), dict) else data.get("approval")
    add("BELO-2", "La persona aprobó en Belo (o no hizo falta)", approval in (None, "approved"),
        f"approval={approval}", "La persona rechazó o dejó vencer la aprobación en Belo")

    want = dec(proposal.amount)
    receipt = data.get("receipt") or {}
    debits = receipt.get("debits") or []
    got = dec(receipt.get("netAmount")) if receipt.get("netAmount") is not None else (
        dec(debits[0].get("amount")) if debits and isinstance(debits[0], dict) else dec(data.get("amount")))
    add("BELO-3", "El monto en Belo coincide con el aprobado", got is not None and want is not None and got == want,
        f"{got} vs {want}", "El monto de Belo no coincide con lo aprobado", missing=got is None)

    belo_cur = data.get("currencyCode") or data.get("currency")
    expected = PACT_TO_BELO.get(proposal.currency, proposal.currency)
    add("BELO-4", "La moneda coincide", belo_cur in (None, expected, proposal.currency), f"{belo_cur}",
        f"Se esperaba {expected}", missing=belo_cur is None)

    add("BELO-5", "El destinatario en Belo es el beneficiario aprobado", _counterparty_matches(data, proposal.beneficiary, address),
        str((receipt.get("counterparty") or {}).get("name") or (data.get("metadata") or {}).get("address")),
        "El destinatario no coincide con el beneficiario aprobado")
    return out
