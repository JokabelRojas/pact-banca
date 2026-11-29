"""Motor de verificación de PACT Banca.

Reglas deterministas: cada criterio devuelve PASS, FAIL, MISSING o REVIEW.
Decisión final:
  - cualquier FAIL            -> REJECTED
  - cualquier MISSING/REVIEW  -> NEEDS_HUMAN_REVIEW
  - todo PASS                 -> VERIFIED
La ausencia de evidencia NUNCA produce VERIFIED.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from .models import CriterionResult, Decision, Execution, Mandate

PASS, FAIL, MISSING, REVIEW = "PASS", "FAIL", "MISSING", "REVIEW"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _evidence(ex: Execution, kind: str):
    return next((e for e in ex.evidence if e.type == kind), None)


def _parse(content: str) -> dict[str, Any] | None:
    try:
        data = json.loads(content)
        return data if isinstance(data, dict) else None
    except (TypeError, ValueError):
        return None


def verify(m: Mandate, ex: Execution, now: datetime | None = None) -> tuple[Decision, list[CriterionResult]]:
    now = now or datetime.now(timezone.utc)
    approval = getattr(ex, "human_approval", None)
    out: list[CriterionResult] = []

    def add(cid: str, rule: str, result: str, evidence: str = "", reason: str = "") -> None:
        out.append(CriterionResult(id=cid, rule=rule, result=result, evidence=evidence, reason=reason))

    # --- Autoridad -------------------------------------------------------
    add("AUTH-1", "La ejecución referencia este mandato",
        PASS if ex.mandate_id == m.mandate_id else FAIL, f"mandate_id={ex.mandate_id}",
        "" if ex.mandate_id == m.mandate_id else "Evidencia vinculada a otro mandato")
    add("AUTH-2", "Mandato autorizado (no revocado)",
        PASS if m.status == "authorized" else FAIL, f"status={m.status}",
        "" if m.status == "authorized" else "El mandato fue revocado")
    expired = m.expires_at < now
    add("AUTH-3", "Mandato vigente", FAIL if expired else PASS, f"expires_at={m.expires_at.isoformat()}",
        "Mandato expirado" if expired else "")
    add("AUTH-4", "El agente es el autorizado",
        PASS if ex.agent_id == m.agent_id else FAIL, f"agent_id={ex.agent_id}",
        "" if ex.agent_id == m.agent_id else f"Se esperaba {m.agent_id}")

    # --- Alcance y límites ----------------------------------------------
    add("SCOPE-1", "Tipo de operación permitido",
        PASS if ex.operation in m.allowed_operations else FAIL, ex.operation,
        "" if ex.operation in m.allowed_operations else "Operación fuera del alcance")
    benef_ok = ex.beneficiary.strip().lower() in {b.strip().lower() for b in m.allowed_beneficiaries}
    add("SCOPE-2", "Beneficiario dentro de la lista permitida", PASS if benef_ok else FAIL,
        ex.beneficiary, "" if benef_ok else "Beneficiario no autorizado")
    add("LIMIT-1", "Monto ≤ límite por operación", PASS if ex.amount <= m.max_amount else FAIL,
        f"{m.currency} {ex.amount:.2f} / máx {m.max_amount:.2f}",
        "" if ex.amount <= m.max_amount else "Monto excede el límite")
    add("LIMIT-2", "Moneda coincide con el mandato", PASS if ex.currency == m.currency else FAIL,
        ex.currency, "" if ex.currency == m.currency else f"Se esperaba {m.currency}")

    # --- Evidencia -------------------------------------------------------
    receipt = _evidence(ex, "receipt")
    core = _evidence(ex, "core_confirmation")
    balance = _evidence(ex, "balance_snapshot")

    add("EV-1", "Comprobante de la operación presente", PASS if receipt else MISSING,
        "receipt" if receipt else "—", "" if receipt else "El agente no presentó comprobante")
    add("EV-2", "Confirmación del core bancario presente", PASS if core else MISSING,
        "core_confirmation" if core else "—", "" if core else "Falta confirmación del core")

    core_data = _parse(core.content) if core else None
    if receipt and core_data and core_data.get("receipt_sha256"):
        h = sha256_text(receipt.content)
        ok = h == core_data["receipt_sha256"]
        add("EV-3", "Integridad: SHA-256 del comprobante = hash registrado por el core",
            PASS if ok else FAIL, h[:16] + "…", "" if ok else "Hash no coincide: comprobante alterado")
    else:
        add("EV-3", "Integridad: SHA-256 del comprobante = hash registrado por el core", MISSING, "—",
            "No hay comprobante o hash de referencia para comparar")

    rec = _parse(receipt.content) if receipt else None
    if rec is not None:
        consistent = (
            str(rec.get("beneficiary", "")).lower() == ex.beneficiary.lower()
            and abs(float(rec.get("amount", -1)) - ex.amount) < 0.005
            and rec.get("mandate_id") == m.mandate_id
        )
        add("EV-4", "Comprobante coincide con lo declarado (monto, beneficiario, mandato)",
            PASS if consistent else FAIL, f"op_id={rec.get('op_id')}",
            "" if consistent else "El comprobante contradice la afirmación del agente")
    else:
        add("EV-4", "Comprobante coincide con lo declarado (monto, beneficiario, mandato)", MISSING, "—",
            "Comprobante ausente o ilegible")

    if core_data is not None:
        settled = core_data.get("status") == "SETTLED"
        add("EV-5", "Core confirma la liquidación (SETTLED)", PASS if settled else FAIL,
            f"status={core_data.get('status')}", "" if settled else "El core no confirma la operación")
    else:
        add("EV-5", "Core confirma la liquidación (SETTLED)", MISSING, "—", "Sin confirmación del core")

    bal = _parse(balance.content) if balance else None
    if bal is not None and "before" in bal and "after" in bal:
        ok = abs(float(bal["before"]) - ex.amount - float(bal["after"])) < 0.005
        add("EV-6", "Saldo cuadra: antes − monto = después", PASS if ok else FAIL,
            f"{bal['before']} → {bal['after']}", "" if ok else "Los saldos no cuadran")
    else:
        add("EV-6", "Saldo cuadra: antes − monto = después", MISSING, "—", "Sin snapshot de saldos")

    # --- Humano en el circuito -------------------------------------------
    if ex.amount > m.hitl_threshold:
        approved = approval is not None and approval.decision == "approve"
        add("HITL-1", "Aprobación humana si el monto supera el umbral", PASS if approved else REVIEW,
            f"umbral {m.hitl_threshold:.2f}",
            f"Aprobado por {approval.approver}" if approved else "Requiere aprobación del cliente")
    else:
        add("HITL-1", "Aprobación humana si el monto supera el umbral", PASS, f"umbral {m.hitl_threshold:.2f}", "No aplica")

    if approval is not None and approval.decision == "reject":
        add("HITL-2", "Revisión humana", FAIL, approval.approver, "Rechazado por revisión humana")

    results = {c.result for c in out}
    if FAIL in results:
        decision: Decision = "REJECTED"
    elif MISSING in results or REVIEW in results:
        decision = "NEEDS_HUMAN_REVIEW"
    else:
        decision = "VERIFIED"
    return decision, out
