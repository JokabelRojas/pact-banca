# Arquitectura — PACT Banca

```mermaid
flowchart TD
  C[Cliente] -->|define límites| MR[Mandate Registry]
  MR --> AP[Authority & Policy<br/>vigencia · revocación · agente]
  AP --> AG[Agente de IA<br/>ejecuta el pago]
  AG -->|afirmación + comprobante| EL[Evidence Ledger<br/>SHA-256]
  CORE[Core bancario] -->|SETTLED + hash del comprobante + saldos| EL
  EL --> VE[Verification Engine<br/>15 reglas deterministas]
  VE -->|todo PASS| V[VERIFIED]
  VE -->|algún FAIL| R[REJECTED]
  VE -->|MISSING / REVIEW| H[NEEDS HUMAN REVIEW]
  H -->|aprueba / rechaza| VE
  VE --> AT[Audit Trail<br/>encadenado por hash]
```

## Componentes

| Módulo | Archivo | Responsabilidad |
|---|---|---|
| Modelos / contratos | `backend/pact/models.py` | Esquemas Pydantic de mandato, ejecución, evidencia, reporte |
| Motor de verificación | `backend/pact/engine.py` | Reglas por criterio y decisión final |
| Persistencia + auditoría | `backend/pact/store.py` | SQLite; audit trail con `prev_hash` → `hash` |
| API | `backend/pact/api.py` | Endpoints REST (FastAPI, docs en `/docs`) |
| Escenarios | `backend/pact/scenarios.py` | Casos A–G simulados para la demo |
| Interfaz | `index.html` | 5 pantallas; motor JS equivalente o modo API |

## Por qué la evidencia es cruzada
El comprobante lo entrega el **agente**; el hash de referencia y el estado `SETTLED` vienen del **core**. Si el agente altera el comprobante después de liquidar, su SHA-256 deja de coincidir con el que registró el core (caso E). Un solo emisor de evidencia no basta.

## Lógica de decisión
1. Cualquier criterio `FAIL` → **REJECTED**
2. Si no, cualquier `MISSING` o `REVIEW` → **NEEDS HUMAN REVIEW**
3. Si todo es `PASS` → **VERIFIED**

La ausencia de información nunca se convierte en un resultado positivo.

## API
| Método | Ruta | Uso |
|---|---|---|
| POST | `/mandates` | Crear mandato (valida esquema y umbral ≤ máximo) |
| GET | `/mandates`, `/mandates/{id}` | Consultar |
| POST | `/mandates/{id}/revoke` | Revocar |
| POST | `/executions` | Enviar afirmación + evidencia → reporte |
| GET | `/executions/{id}` | Reporte |
| POST | `/executions/{id}/review` | Aprobación/rechazo humano → re-verificación |
| POST | `/demo/{A..G}?mandate_id=` | Ejecutar escenario simulado |
| GET | `/overview` | Contadores reales |
| GET | `/audit`, `/audit/verify` | Línea de tiempo y verificación de la cadena |

## Amenazas consideradas
| Amenaza | Control | Prueba |
|---|---|---|
| Afirmar sin evidencia | EV-1..EV-6 → MISSING | `test_missing_evidence_never_verified` |
| Comprobante alterado | EV-3 hash vs core | `test_tampered_receipt_detected` |
| Evidencia de otro mandato | AUTH-1, EV-4 | escenario G |
| Mandato revocado / expirado | AUTH-2, AUTH-3 | `test_revoked_and_expired` |
| Agente suplantado | AUTH-4 | `test_wrong_agent_rejected` |
| Beneficiario / monto fuera de límite | SCOPE-2, LIMIT-1 | escenarios C, D |
| Montos altos sin consentimiento | HITL-1 | `test_human_approval_flow` |
| Alterar el historial | cadena de hashes | `test_audit_chain_detects_tampering` |

## Límites honestos
- **Sin enforcement:** PACT verifica y registra; no bloquea la ejecución del agente. Integrarse antes del core (pre-autorización) es el siguiente paso.
- **Tamper-evident, no inmutable:** quien controla la base podría reescribir toda la cadena; para producción se anclaría el último hash fuera del sistema o se usarían firmas.
- **Datos simulados:** no hay conexión a un core bancario real.
