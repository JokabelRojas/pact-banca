"""Servidor MCP de PACT Banca.

Conecta cualquier LLM compatible con MCP (por ejemplo Claude Desktop) como el AGENTE de pagos.
El agente puede consultar, proponer y ejecutar; PACT aplica las reglas antes de mover dinero y
verifica la evidencia después. La aprobación humana NO está expuesta aquí: la persona aprueba
desde la app/API de PACT, así el agente no puede aprobarse a sí mismo.

Uso:
    uvicorn pact.api:app --port 8000          # PACT + billetera simulada estilo Belo
    python -m pact.mcp_server                  # servidor MCP por stdio (PACT_API_URL=http://localhost:8000)
"""
from __future__ import annotations

import os
from typing import Any, Optional

import httpx
from mcp.server.fastmcp import FastMCP

API_URL = os.environ.get("PACT_API_URL", "http://localhost:8000")
AGENT_ID = os.environ.get("PACT_AGENT_ID", "agent:pagos-belo")

mcp = FastMCP(
    "pact-banca",
    instructions=(
        "Eres un agente de pagos que opera una billetera estilo Belo (pesos ARS y dólares digitales USDC, "
        "datos simulados). Antes de pagar SIEMPRE usa proponer_pago: PACT revisa las reglas del cliente. "
        "Si la respuesta es NEEDS_APPROVAL, pide a la persona que apruebe en la app de PACT y espera; "
        "nunca intentes evitar la aprobación. Si es BLOCK, no insistas: explica el motivo. "
        "Después de ejecutar, cuenta en lenguaje simple qué hiciste, por qué y con cuánta plata. "
        "Si también tienes el MCP de Belo: primero proponer_pago en PACT; solo si no es BLOCK, cotiza en Belo y "
        "deja que la persona apruebe en Belo; luego pasa belo_get_transaction a registrar_operacion_belo."
    ),
)

_transport: Optional[httpx.AsyncBaseTransport] = None  # inyectable en pruebas


async def _call(method: str, path: str, **kw) -> Any:
    async with httpx.AsyncClient(base_url=API_URL, transport=_transport, timeout=20) as c:
        r = await c.request(method, path, **kw)
        data = r.json() if r.content else {}
        if r.status_code >= 400:
            return {"error": data.get("detail", r.text), "status": r.status_code}
        return data


def _brief(p: dict) -> dict:
    if "error" in p:
        return p
    return {"proposal_id": p["proposal_id"], "estado": p["status"], "decision_previa": p["pre_decision"],
            "explicacion": p["explanation"], "conversion_usdc": p.get("conversion_usdc"),
            "verificacion_id": p.get("execution_id"),
            "pendiente": [c["reason"] for c in p["checks"] if c["result"] != "PASS"]}


@mcp.tool()
async def ver_saldos() -> dict:
    """Saldos de la billetera (ARS, USDC), estado de la tarjeta y cotización simulada."""
    return await _call("GET", "/wallet")


@mcp.tool()
async def ver_reglas(mandate_id: str) -> dict:
    """Reglas que definió la persona: beneficiarios, límite por pago, umbral de aprobación y presupuesto."""
    return await _call("GET", f"/mandates/{mandate_id}")


@mcp.tool()
async def ver_cobros_pendientes() -> list:
    """Cobros del mes por pagar (bandeja simulada)."""
    return await _call("GET", "/agent/inbox")


@mcp.tool()
async def proponer_pago(mandate_id: str, beneficiario: str, monto_ars: float, concepto: str = "",
                        motivo: str = "") -> dict:
    """Propone un pago en pesos. PACT responde ALLOW, NEEDS_APPROVAL o BLOCK con la explicación.
    No mueve dinero: para pagar llama luego a ejecutar_pago."""
    p = await _call("POST", "/proposals", json={
        "mandate_id": mandate_id, "agent_id": AGENT_ID, "beneficiary": beneficiario, "amount": monto_ars,
        "concept": concepto, "rationale": motivo, "currency": "ARS", "operation": "bill_payment"})
    return _brief(p)


@mcp.tool()
async def ejecutar_pago(proposal_id: str) -> dict:
    """Ejecuta una propuesta que PACT dejó lista (ALLOW o aprobada por la persona).
    Si no está permitida, PACT la rechaza y explica por qué."""
    return _brief(await _call("POST", f"/proposals/{proposal_id}/execute"))


@mcp.tool()
async def consultar_operacion(proposal_id: str) -> dict:
    """Estado actual de una propuesta (por ejemplo, si la persona ya la aprobó)."""
    items = await _call("GET", "/proposals")
    for p in items:
        if p["proposal_id"] == proposal_id:
            return _brief(p)
    return {"error": "Propuesta no encontrada"}


@mcp.tool()
async def ver_verificacion(execution_id: str) -> dict:
    """Reporte de verificación del comprobante (criterios, evidencia y hashes)."""
    return await _call("GET", f"/executions/{execution_id}")


@mcp.tool()
async def congelar_tarjeta() -> dict:
    """Congela la tarjeta ante un cobro raro. Es una acción de protección: no mueve dinero."""
    return await _call("POST", "/card/freeze", params={"actor": AGENT_ID})


@mcp.tool()
async def sincronizar_saldos_belo(respuesta_belo_get_balances: dict) -> dict:
    """Carga en PACT los saldos REALES de Belo. Pásale tal cual la respuesta de belo_get_balances."""
    return await _call("POST", "/wallet/sync-belo", json=respuesta_belo_get_balances)


@mcp.tool()
async def registrar_operacion_belo(proposal_id: str, transaccion_belo: dict, direccion: str = "") -> dict:
    """Después de pagar en Belo (la persona aprobó con su código), pásale a PACT la respuesta de
    belo_get_transaction. PACT la verifica contra la propuesta aprobada, la explica y la audita.
    Nunca uses Belo para una propuesta que PACT bloqueó."""
    return _brief(await _call("POST", f"/proposals/{proposal_id}/belo",
                              json={"transaction": transaccion_belo, "address": direccion or None}))


if __name__ == "__main__":
    mcp.run()
