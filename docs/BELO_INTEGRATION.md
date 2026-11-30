# Integración con el MCP real de Belo

Belo dio acceso a su MCP (`https://b2b.belo.app/mcp`, OAuth con registro automático). Lo conectamos como conector de Claude y verificamos el acceso con consultas **de solo lectura** el 29/11/2026.

## Qué comprobamos en la cuenta real
| Consulta (solo lectura) | Resultado |
|---|---|
| `belo_get_balances` | Responde 12 monedas: ARGt, BRAt, PERt, MEXt, COLt, CHLt, BOLt, USDC, USDT, BTC, ETH, SOL, cada una con su tasa anual (p. ej. ARGt 19,00 %, USDC 2,32 %). Montos como **strings decimales**. |
| `belo_get_transfer_networks` (ARGt) | BELOTAG (Belo→Belo, comisión 0), BASE y ARBITRUM_ONE (mínimo 1751,99). |
| `belo_list_transactions` | Responde con paginación (`pagination.total`). La cuenta de prueba no tenía movimientos. |

Herramientas que expone el MCP de Belo con permiso **Consultar**: `belo_get_balances`, `belo_list_transactions`, `belo_get_transaction`, `belo_list_contacts`, `belo_get_contact`, `belo_list_vaults`, `belo_get_vault`, `belo_get_deposit_addresses`, `belo_get_transfer_networks`, `belo_find_pix_recipient` y `belo_get_pix_payout_price`. Con permiso **Operar** se suman las operaciones en dos pasos (cotización + confirmación), y la persona siempre aprueba en Belo con un código que le llega por correo.

> No publicamos saldos ni datos personales de la cuenta. La cuenta de prueba tenía saldo 0, así que **no se ejecutó ningún pago real**.

## Cómo encajan PACT y Belo
```
Agente (Claude con 2 conectores MCP)
   │
   ├─► PACT.proponer_pago ─────────► ALLOW / NEEDS_APPROVAL / BLOCK
   │      (reglas del cliente: beneficiarios, presupuesto, duplicados, límite)
   │
   ├─► si no es BLOCK: Belo.cotización → la persona aprueba EN BELO con su código → Belo.confirmación
   │
   ├─► Belo.belo_get_transaction  (estado success / approval approved)
   │
   └─► PACT.registrar_operacion_belo ─► verifica la transacción REAL contra lo aprobado
                                         (BELO-1…5) → explicación simple + auditoría
```
**Belo pone la aprobación con código. PACT pone las reglas previas, la verificación, la explicación y la auditoría.**

| Control | Dónde vive |
|---|---|
| Beneficiarios permitidos, presupuesto mensual, cobros duplicados, límite por pago | PACT (antes de cotizar) |
| Aprobación de cada operación con código por correo | Belo |
| Verificar que lo ejecutado coincide con lo aprobado (monto, destinatario, estado, aprobación) | PACT (`belo.py`) |
| Explicación en lenguaje simple y audit trail encadenado | PACT |

## Criterios de verificación de una operación de Belo
| ID | Regla |
|---|---|
| BELO-1 | Belo reporta `success` (si está `pending` o `awaiting_approval`, queda pendiente y no se da por verificada) |
| BELO-2 | La aprobación en Belo es `approved` (si fue `rejected` o `expired`, la operación falla) |
| BELO-3 | El monto de Belo es **igual** al aprobado, comparado como `Decimal` y nunca como float |
| BELO-4 | La moneda coincide (ARGt ↔ ARS) |
| BELO-5 | El destinatario del comprobante (nombre, belotag, alias o dirección) es el beneficiario aprobado |

Si PACT **bloqueó** la propuesta, no se puede registrar en Belo. Si la propuesta necesitaba aprobación, vale la aprobación que la persona dio en Belo con su código.

## Configurarlo
1. **Belo en Claude:** Configuración → Plugins → Conectores → Agregar → nombre `belo`, URL `https://b2b.belo.app/mcp` → Conectar → elegir permisos (Consultar y, para pagar, Operar).
2. **PACT:** `uvicorn pact.api:app --port 8000` y agregar el servidor MCP de PACT (`docs/claude_desktop_config.json`).
3. Pedirle a Claude: *"Con el mandato M-XXXX, paga mis cobros pendientes usando mi cuenta de Belo"*.

## Límites honestos
- PACT recibe la transacción de Belo **a través del agente**. En producción, PACT debería consultar Belo directamente con su propia credencial para que el agente no pueda alterar la evidencia.
- No probamos una operación real porque la cuenta tenía saldo 0. La verificación usa los campos que documenta `belo_get_transaction`, y las pruebas (`tests/test_belo.py`) reproducen ese formato.
- La demo web sigue usando la billetera simulada para que sea reproducible.
