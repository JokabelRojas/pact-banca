# Arquitectura de PACT Banca

```mermaid
flowchart TD
  U[Persona] -->|define reglas| M[Mandato: beneficiarios, límite, presupuesto, umbral, vigencia]
  LLM[Agente: LLM vía MCP o agente de la demo] -->|proponer_pago| P[Control PREVIO · policy.py]
  M --> P
  P -->|ALLOW| X[Ejecutar]
  P -->|NEEDS_APPROVAL| H[Persona aprueba o rechaza · solo API/UI]
  H -->|aprueba| X
  P -->|BLOCK| B[No se mueve dinero + explicación]
  X --> W[Billetera estilo Belo · SIMULADA · ARS, USDC, conversión, tarjeta]
  W -->|comprobante + SHA-256 registrado + saldos| V[Verificación POSTERIOR · engine.py]
  V --> E[Explicación simple · explain.py]
  V --> A[Audit trail encadenado por hash · store.py]
```

## Dos controles, no uno
1. **Antes de ejecutar** (`policy.py`): decide si el agente *puede* mover el dinero. Revisa mandato vigente y no revocado, agente autorizado, operación y beneficiario permitidos, cobro duplicado, límite por pago, tarjeta activa, fondos (o conversión USDC→ARS permitida), presupuesto del mes y umbral de aprobación.
2. **Después de ejecutar** (`engine.py`): comprueba que el agente *realmente* hizo lo que dice. Compara el SHA-256 del comprobante con el hash que registró el core, revisa el estado `SETTLED`, que el saldo cuadre y que la aprobación humana haya quedado registrada.

## El agente no puede aprobarse
| Acción | Agente (MCP) | Persona (API/UI) |
|---|---|---|
| Ver saldos, reglas y cobros | ✅ | ✅ |
| Proponer pago | ✅ | ✅ |
| Ejecutar pago `ALLOW` o aprobado | ✅ | ✅ |
| **Aprobar o rechazar** | ❌ no existe la herramienta | ✅ `POST /proposals/{id}/decision` |
| Congelar tarjeta (protección) | ✅ | ✅ |

`test_mcp_tools_cannot_approve` verifica que ninguna herramienta MCP permita aprobar.

## API
| Método | Ruta | Uso |
|---|---|---|
| POST | `/agent/setup` | Reinicia la billetera simulada y crea el mandato de la demo |
| GET | `/wallet` | Saldos, tarjeta y cotización simulada |
| GET | `/agent/inbox` | Cobros del mes (simulados) |
| POST | `/proposals` | El agente propone; responde ALLOW, NEEDS_APPROVAL o BLOCK con la explicación |
| POST | `/proposals/{id}/decision` | Aprobación humana |
| POST | `/proposals/{id}/execute` | Ejecuta si está permitido (403 si no) |
| POST | `/card/freeze` | Congela la tarjeta |
| GET | `/executions/{id}` | Reporte de verificación |
| GET | `/audit`, `/audit/verify` | Auditoría y verificación de la cadena |
| POST/GET | `/mandates…` | Gestión de mandatos (crear, revocar) |

## Amenazas y controles
| Amenaza | Control | Prueba |
|---|---|---|
| Pago alto sin consentimiento | HITL-1 antes de ejecutar | `test_high_amount_needs_approval_before_moving_money` |
| El agente se aprueba solo | Sin herramienta MCP de aprobación | `test_mcp_tools_cannot_approve` |
| Pasarse del presupuesto | BUDGET-1 pide aprobación | `test_budget_overrun_asks_approval` |
| Cobro raro o desconocido | SCOPE-2 bloquea y sugiere congelar | `test_unknown_merchant_and_duplicate_blocked` |
| Cobro duplicado | DUP-1 | ídem |
| Tarjeta comprometida | CARD-1 | `test_frozen_card_blocks` |
| Agente suplantado | AUTH-4 | `test_wrong_agent_blocked` |
| Comprobante alterado | EV-3 (hash vs core) | `test_tampered_receipt_detected` |
| Mandato revocado o expirado | AUTH-2, AUTH-3 | `test_revoked_and_expired` |
| Alterar el historial | Cadena de hashes | `test_audit_chain_detects_tampering` |

## Llevarlo a Belo
`wallet.py` es la única pieza simulada. Si se reemplazan `pay`, `convert_usdc_to_ars` y `freeze_card` por llamadas al MCP o la API de Belo, la evidencia `core_confirmation` pasa a venir de Belo y el resto del sistema no cambia.

## Límites honestos
Datos simulados, cotización ficticia, estado del agente en memoria y audit trail tamper-evident (no inmutable).
