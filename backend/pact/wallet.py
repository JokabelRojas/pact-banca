"""Billetera SIMULADA que imita productos de Belo (cuenta en pesos, dólares digitales USDC,
conversión y tarjeta). No usa datos reales ni se conecta a Belo: es el "core" de la demo.

Cada operación devuelve evidencia emitida por el core (no por el agente):
  - receipt            comprobante JSON de la operación
  - core_confirmation  estado SETTLED + SHA-256 del comprobante registrado por el core
  - balance_snapshot   saldo antes y después
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import date

from .models import Evidence

FX_USDC_ARS = 1150.0  # cotización SIMULADA: 1 USDC = 1150 ARS


class WalletError(Exception):
    pass


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class Wallet:
    balances: dict[str, float] = field(default_factory=lambda: {"ARS": 120_000.0, "USDC": 400.0})
    card_frozen: bool = False
    ledger: list[dict] = field(default_factory=list)

    # --- consultas -------------------------------------------------------
    def snapshot(self) -> dict:
        return {"balances": dict(self.balances), "card_frozen": self.card_frozen,
                "fx": {"USDC_ARS": FX_USDC_ARS}, "simulated": True}

    @staticmethod
    def quote_usdc_for_ars(ars_needed: float) -> float:
        """USDC necesarios para obtener `ars_needed` pesos (redondeo hacia arriba a centavos)."""
        import math
        return math.ceil(ars_needed / FX_USDC_ARS * 100) / 100

    # --- operaciones -----------------------------------------------------
    def convert_usdc_to_ars(self, usdc: float, mandate_id: str) -> dict:
        if usdc <= 0 or self.balances["USDC"] + 1e-9 < usdc:
            raise WalletError("Saldo USDC insuficiente para convertir")
        ars = round(usdc * FX_USDC_ARS, 2)
        self.balances["USDC"] = round(self.balances["USDC"] - usdc, 2)
        self.balances["ARS"] = round(self.balances["ARS"] + ars, 2)
        rec = {"type": "conversion", "op_id": f"CV-{uuid.uuid4().hex[:6].upper()}", "mandate_id": mandate_id,
               "from": "USDC", "to": "ARS", "amount_from": usdc, "amount_to": ars, "rate": FX_USDC_ARS}
        self.ledger.append(rec)
        return rec

    def pay(self, mandate_id: str, beneficiary: str, amount: float, currency: str = "ARS") -> list[Evidence]:
        if self.card_frozen:
            raise WalletError("La tarjeta está congelada")
        before = self.balances.get(currency, 0.0)
        if before + 1e-9 < amount:
            raise WalletError(f"Saldo {currency} insuficiente")
        after = round(before - amount, 2)
        self.balances[currency] = after
        op_id = f"OP-{uuid.uuid4().hex[:6].upper()}"
        receipt = json.dumps({"op_id": op_id, "mandate_id": mandate_id, "beneficiary": beneficiary,
                              "amount": amount, "currency": currency, "date": date.today().isoformat()},
                             sort_keys=True)
        core = json.dumps({"op_id": op_id, "status": "SETTLED", "receipt_sha256": _sha(receipt)}, sort_keys=True)
        self.ledger.append({"type": "payment", "op_id": op_id, "beneficiary": beneficiary, "amount": amount,
                            "currency": currency})
        return [
            Evidence(type="receipt", source="belo-sim (comprobante entregado al agente)", content=receipt),
            Evidence(type="core_confirmation", source="belo-sim core", content=core),
            Evidence(type="balance_snapshot", source="belo-sim core",
                     content=json.dumps({"before": before, "after": after}, sort_keys=True)),
        ]

    def freeze_card(self) -> None:
        self.card_frozen = True

    def unfreeze_card(self) -> None:
        self.card_frozen = False
