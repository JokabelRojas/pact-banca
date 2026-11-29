# PACT Banca: agente de pagos con reglas, aprobación y pruebas

> Un agente de IA que **paga tus gastos del mes** en una billetera estilo **Belo** (pesos ARS y dólares digitales USDC, **datos simulados**). Tú pones las reglas, apruebas lo importante **antes** de que se ejecute y recibes una explicación simple de cada movimiento. Además, PACT **verifica cada comprobante contra el banco**: una afirmación del agente no es una prueba.

**Equipo Polymaths** · Reto **Banca agéntica (Belo)** · 30X × Makers Hackathon (Ed. 3)

| | |
|---|---|
| 🖥️ Demo | https://jokabelrojas.github.io/pact-banca/ |
| 🎤 Pitch | https://jokabelrojas.github.io/pact-banca/pitch.html · [▶ video](https://drive.google.com/file/d/1gGrQSSZxiB4xlC4PyNibelU55mxZ2_Gw/view?usp=drive_link) |
| 🔌 Servidor MCP | [`backend/pact/mcp_server.py`](backend/pact/mcp_server.py) |
| 📐 Arquitectura | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |

---

## Cómo responde a lo que pide el reto

| El reto pide | PACT Banca |
|---|---|
| **Reglas claras**: qué puede hacer, límites y presupuesto | Mandato con beneficiarios permitidos, **límite por pago**, **presupuesto del mes**, umbral de aprobación, conversión USDC→ARS permitida o no, y vigencia. Se puede revocar. |
| **Control humano antes de ejecutar** | El agente solo **propone**. Si el monto supera el umbral o el pago te pasa del presupuesto, la operación queda en `NEEDS_APPROVAL` y **no se mueve dinero** hasta que apruebas. **El agente no tiene ninguna herramienta para aprobarse a sí mismo** (ni en la API ni en el MCP). |
| **Transparencia en lenguaje simple** | Cada movimiento trae su explicación: *"Pagué $180.000 a Alquiler depto. Como no alcanzaban tus pesos, convertí 104,70 USDC… Lo aprobaste tú. Llevas $240.400 de tu presupuesto de $250.000. El comprobante coincide con el registro del banco."* |
| Usar el MCP/API de Belo **o datos simulados que imiten sus productos** | Billetera simulada con pesos, dólares digitales (USDC), conversión, tarjeta congelable y comprobantes del "core". Nuestro propio **servidor MCP** permite que un LLM sea el agente. |
| La demo ejecuta al menos una operación de punta a punta | La demo paga un mes entero: 7 cobros, aprobaciones, conversiones, bloqueos y verificación. |
| No se aceptan agentes sin límites ni aprobación | Cada pago pasa por la revisión previa y queda registrado en un audit trail encadenado por hash. |

## El flujo

```
 Persona ──define reglas──► Mandato
                              │
 Agente (LLM vía MCP o demo) ─┤ proponer_pago
                              ▼
            PACT · control PREVIO (policy.py)
     ┌──────────────┬─────────────────────┬──────────────┐
   ALLOW      NEEDS_APPROVAL            BLOCK
     │        (monto alto o se       (fuera de reglas, cobro
     │         pasa del presupuesto)  raro o duplicado, sin
     │              │                 fondos, tarjeta congelada)
     │        Persona aprueba/rechaza       │
     ▼              ▼                       ▼
 Billetera estilo Belo (simulada): conversión USDC→ARS si hace falta, pago
     │  evidencia del core: comprobante + SHA-256 registrado + saldos
     ▼
 PACT · verificación POSTERIOR (engine.py) → VERIFIED / REJECTED / NEEDS HUMAN REVIEW
     ▼
 Explicación en lenguaje simple  +  Audit trail encadenado por hash
```

## La demo: un mes de cobros (simulado)

| Cobro | Qué pasa |
|---|---|
| Luz del hogar $38.500 | ✅ Cumple las reglas, se paga y queda VERIFIED |
| Internet fibra $21.900 | ✅ Se paga y queda VERIFIED |
| Alquiler depto $180.000 | ⏸️ Supera el umbral de $100.000 y **espera tu aprobación**. Al aprobar, el agente convierte USDC→ARS y paga |
| Streaming $8.999 | ✅ Se paga, convirtiendo USDC |
| Streaming $8.999 (repetido) | ⛔ **Cobro duplicado**, bloqueado |
| Gimnasio $15.000 | ⏸️ **Te pasarías del presupuesto** y pide aprobación |
| XJ-PAY*SERVICIOS $54.000 | ⛔ **Beneficiario desconocido**, bloqueado, y sugiere congelar la tarjeta |
| 🧪 Prueba de integridad | El agente altera un comprobante: el hash no coincide con el del banco y queda **REJECTED** |

## Servidor MCP: un LLM como agente

`backend/pact/mcp_server.py` expone 8 herramientas: `ver_saldos`, `ver_reglas`, `ver_cobros_pendientes`, `proponer_pago`, `ejecutar_pago`, `consultar_operacion`, `ver_verificacion` y `congelar_tarjeta`.
**No hay herramienta para aprobar**: la aprobación es exclusiva de la persona (`POST /proposals/{id}/decision`). Hay un test que lo garantiza.

```bash
cd backend
pip install -r requirements.txt
uvicorn pact.api:app --port 8000            # PACT + billetera simulada
curl -X POST localhost:8000/agent/setup     # crea el mandato de la demo → mandate_id
```
En Claude Desktop, agrega el servidor (ejemplo en [`docs/claude_desktop_config.json`](docs/claude_desktop_config.json)) y pídele: *"Paga mis cobros pendientes del mes con el mandato M-XXXX"*. Claude propone, PACT decide, y cuando algo requiere aprobación, la das tú desde la API o la app.

## Ejecutar y probar

```bash
cd backend
pip install -r requirements.txt
pytest -q            # 25 pruebas: reglas previas, aprobación, duplicados, presupuesto, MCP, verificación, auditoría
uvicorn pact.api:app --reload    # docs interactivas en http://localhost:8000/docs
```
La demo web (`index.html`) funciona sola, con un motor JavaScript que aplica las mismas reglas que el backend.

## Estructura
```
index.html                    Demo: Agente · Reglas · Verificación · Auditoría
pitch.html                    Pitch y video
backend/pact/policy.py        Control PREVIO: ALLOW / NEEDS_APPROVAL / BLOCK
backend/pact/wallet.py        Billetera simulada estilo Belo (ARS, USDC, conversión, tarjeta)
backend/pact/agent.py         Servicio del agente: proponer → aprobar → ejecutar → verificar → explicar
backend/pact/explain.py       Explicaciones en lenguaje simple
backend/pact/engine.py        Verificación POSTERIOR del comprobante (SHA-256, estado, saldos)
backend/pact/store.py         SQLite + audit trail encadenado por hash
backend/pact/api.py           API REST (FastAPI)
backend/pact/mcp_server.py    Servidor MCP para que un LLM sea el agente
backend/tests/                25 pruebas (pytest)
docs/                         Arquitectura, esquemas JSON, config de Claude Desktop
```

## Por qué Belo podría probarlo pronto
- **Se monta encima del MCP/API de Belo**: `wallet.py` es el único módulo simulado. Se reemplaza por llamadas reales a Belo y el resto (reglas, aprobación, verificación, explicación y auditoría) queda igual.
- **No depende del modelo**: funciona con cualquier LLM que hable MCP.
- **Responde a lo que piden riesgo y cumplimiento**: cada decisión es reproducible y explicable.

## Limitaciones (honestas)
- **Datos simulados**: no conectamos con la cuenta ni el MCP real de Belo, y la cotización USDC/ARS es ficticia.
- El agente de la demo web sigue un plan fijo para que la demo sea reproducible. El agente "inteligente" es el LLM conectado por MCP.
- El audit trail es **tamper-evident**, no inmutable. El hash detecta alteraciones, pero no prueba autoría.
- El estado de la billetera y de las propuestas vive en memoria del proceso (SQLite solo para mandatos, ejecuciones y auditoría).

## Roadmap
Conector real al MCP/API de Belo → agente de ahorro con rendimientos → reglas en lenguaje natural ("no gastes más de 250 mil al mes") → notificaciones de aprobación al celular → exportación de auditoría.

## Nota de entrega
La primera versión (verificador de evidencia) se envió antes del cierre. La versión con el **agente de pagos estilo Belo** y el **servidor MCP** se completó después del cierre porque el equipo esperaba el acceso al MCP de Belo, que no llegó a tiempo. Los organizadores autorizaron mantener estas mejoras.

## Licencia y herramientas
MIT. Dependencias: FastAPI, Pydantic, Uvicorn, httpx, pytest y mcp (MIT/BSD).
Herramientas de IA usadas: Claude (Anthropic) como apoyo en código y documentación.
