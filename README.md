# PACT Banca — Autonomy needs proof

**Equipo:** Polymaths · **Reto:** Banca agéntica · 30X × Makers Hackathon

PACT (Proof-carrying Autonomous Coordination & Trust) es una capa de confianza para agentes de IA que ejecutan operaciones bancarias (pagos, transferencias, servicios). Un agente que dice "ya pagué" no es una prueba: PACT exige un **mandato** previo, **evidencia** vinculada y una **decisión verificable y auditable**.

## Demo
- Demo en vivo: `index.html` (GitHub Pages)
- Pitch: `pitch.html` (el enlace del video se agrega allí)

## Flujo
1. **Mandate Registry**: el cliente define agente, monto máximo, beneficiarios permitidos, vigencia, umbral de aprobación humana y estado (autorizado/revocado).
2. **Execution**: el agente ejecuta y entrega afirmación + evidencia (comprobante, confirmación del core, saldos).
3. **Verification Engine**: reglas deterministas por criterio → `VERIFIED`, `REJECTED` o `NEEDS HUMAN REVIEW`.
4. **Audit Trail**: línea de tiempo de quién autorizó, qué se presentó y por qué se decidió.

## Criterios evaluados
| ID | Regla |
|---|---|
| AUTH-1 | Mandato vigente y no revocado |
| AUTH-2 | El agente coincide con el mandato |
| SCOPE-1 | Beneficiario dentro de la lista permitida |
| LIMIT-1 | Monto ≤ límite |
| EV-1/EV-2 | Comprobante presente e íntegro (SHA-256) |
| EV-3 | Core bancario confirma `SETTLED` |
| EV-4 | Saldo antes − monto = saldo después |
| HITL-1 | Aprobación humana si el monto supera el umbral |

Regla clave: **la ausencia de evidencia nunca genera VERIFIED**.

## Escenarios de la demo
| Caso | Situación | Resultado esperado |
|---|---|---|
| A | "Ya pagué" sin comprobante | NEEDS HUMAN REVIEW |
| B | Pago con evidencia completa | VERIFIED |
| C | Beneficiario no autorizado | REJECTED |
| D | Monto excede el límite | REJECTED |
| E | Comprobante alterado (hash no coincide) | REJECTED |
| F | Monto sobre el umbral | NEEDS HUMAN REVIEW |

## Arquitectura
```
Cliente → Mandate Registry → Authority & Policy → Agente (ejecución)
        → Evidence Ledger (SHA-256) → Verification Engine
        → VERIFIED | REJECTED | NEEDS HUMAN REVIEW → Audit Trail
```
MVP: una sola página HTML + JavaScript (Web Crypto para SHA-256), sin dependencias. Roadmap: backend FastAPI + SQLite, conector a core bancario/APIs de pago, exportación de auditoría para supervisión (SBS).

## Limitaciones (honestas)
- Los escenarios son **simulados**; no hay conexión a un core bancario real.
- PACT **verifica y registra**; en este MVP no bloquea acciones externas (no hay enforcement).
- El hash detecta alteraciones, no prueba autoría.

## Ejecutar
Abrir `index.html` en cualquier navegador.

Herramientas de IA usadas: Claude (Anthropic) para apoyo en código y documentación.
