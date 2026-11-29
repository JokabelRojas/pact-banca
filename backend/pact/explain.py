"""Explicaciones en lenguaje simple: qué hizo el agente, por qué y con cuánta plata."""
from __future__ import annotations

from typing import Optional

from .models import Mandate
from .wallet import FX_USDC_ARS


def money(v: float, cur: str = "ARS") -> str:
    if cur == "USDC":
        return f"{v:,.2f} USDC".replace(",", "X").replace(".", ",").replace("X", ".")
    txt = f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"
    return "$" + txt.replace(",", "X").replace(".", ",").replace("X", ".")


def explain(p, m: Mandate, spent_after: Optional[float] = None, decision_post: Optional[str] = None) -> str:
    who = f"{p.beneficiary}" + (f" ({p.concept})" if p.concept else "")
    fails = [c for c in p.checks if c.result == "FAIL"]
    reviews = [c for c in p.checks if c.result == "REVIEW"]
    if p.status == "blocked" or fails:
        reasons = "; ".join(c.reason for c in fails)
        tip = " Te recomiendo congelar la tarjeta y revisar el cobro." if any(c.id == "SCOPE-2" for c in fails) else ""
        return f"No pagué {money(p.amount)} a {who}. Motivo: {reasons}.{tip}"
    if p.status == "pending_approval":
        reasons = "; ".join(c.reason for c in reviews)
        return (f"Quiero pagar {money(p.amount)} a {who}, pero necesito tu aprobación antes: {reasons}. "
                f"No moví nada todavía.")
    if p.status == "rejected_by_human":
        return f"No pagué {money(p.amount)} a {who} porque rechazaste la operación."
    if p.status == "executed":
        parts = [f"Pagué {money(p.amount)} a {who}."]
        if p.conversion_usdc:
            parts.append(f"Como no alcanzaban tus pesos, convertí {money(p.conversion_usdc, 'USDC')} a pesos "
                         f"(cotización simulada 1 USDC = {money(FX_USDC_ARS)}).")
        if p.human_approval:
            parts.append(f"Lo aprobaste tú ({p.human_approval.approver}).")
        else:
            parts.append(f"Estaba dentro de tus reglas: beneficiario autorizado y hasta {money(m.hitl_threshold)}.")
        if m.monthly_budget is not None and spent_after is not None:
            if spent_after > m.monthly_budget:
                parts.append(f"Con tu aprobación te pasaste {money(spent_after - m.monthly_budget)} de tu presupuesto de {money(m.monthly_budget)}.")
            else:
                parts.append(f"Llevas {money(spent_after)} de tu presupuesto de {money(m.monthly_budget)}.")
        if decision_post == "VERIFIED":
            parts.append("El comprobante coincide con el registro del banco: verificado.")
        elif decision_post:
            parts.append(f"Ojo: la verificación del comprobante dio {decision_post.replace('_', ' ')}.")
        return " ".join(parts)
    if p.status == "ready":
        return f"Puedo pagar {money(p.amount)} a {who}: cumple todas tus reglas."
    return f"La operación con {who} falló."
