# PACT Banca — *Autonomy needs proof*

> Capa de confianza para la **banca agéntica**: mandatos verificables, evidencia cruzada y auditoría para agentes de IA que operan en nombre de clientes.

**Equipo Polymaths** · Reto **Banca agéntica** · 30X × Makers Hackathon (Ed. 3)

| | |
|---|---|
| 🖥️ Demo | https://jokabelrojas.github.io/pact-banca/ |
| 🎤 Pitch | https://jokabelrojas.github.io/pact-banca/pitch.html · [video en Drive](https://drive.google.com/drive/folders/1EtFSGkYCVbggBGBOKReiuix53LKHOPY5?usp=sharing) |
| 📐 Arquitectura | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |

---

## 1. Problema
Un agente de IA paga un recibo y responde **“ya pagué”**. ¿Lo hizo? ¿Al beneficiario correcto? ¿Dentro del monto autorizado? ¿Con un comprobante real? Hoy esa respuesta se acepta por confianza. **Una afirmación de cumplimiento no es una prueba de cumplimiento**, y en banca un error es dinero real.

## 2. Solución
PACT (*Proof-carrying Autonomous Coordination & Trust*) introduce tres piezas:

1. **Mandato**: contrato estructurado del cliente (agente, operaciones, beneficiarios, monto máximo, vigencia, umbral de aprobación humana, revocable).
2. **Evidencia**: comprobante del agente + confirmación del core (estado `SETTLED` y SHA-256 del comprobante) + snapshot de saldos.
3. **Verificación**: 15 reglas deterministas → `VERIFIED`, `REJECTED` o `NEEDS HUMAN REVIEW`, cada una con su evidencia y motivo, registradas en un audit trail encadenado por hash.

## 3. Flujo
```
Cliente ─► Mandato ─► Agente ejecuta ─► Evidencia (agente + core) ─► Motor de verificación
                                                                     ├─ VERIFIED
                                                                     ├─ REJECTED
                                                                     └─ NEEDS HUMAN REVIEW ─► cliente aprueba/rechaza ─► re-verificación
                         todo queda en el Audit Trail (hash encadenado)
```

## 4. Criterios
| ID | Regla |
|---|---|
| AUTH-1 | La ejecución referencia este mandato |
| AUTH-2 | Mandato autorizado (no revocado) |
| AUTH-3 | Mandato vigente |
| AUTH-4 | El agente es el autorizado |
| SCOPE-1 | Tipo de operación permitido |
| SCOPE-2 | Beneficiario en la lista permitida |
| LIMIT-1 | Monto ≤ límite |
| LIMIT-2 | Moneda coincide |
| EV-1 | Comprobante presente |
| EV-2 | Confirmación del core presente |
| EV-3 | SHA-256 del comprobante = hash registrado por el core |
| EV-4 | Comprobante coincide con lo declarado (monto, beneficiario, mandato) |
| EV-5 | Core confirma `SETTLED` |
| EV-6 | Saldo antes − monto = saldo después |
| HITL-1 | Aprobación humana si el monto supera el umbral |

**Regla de oro:** la ausencia de evidencia nunca produce `VERIFIED`.

## 5. Escenarios de la demo (simulados)
| Caso | Situación | Resultado |
|---|---|---|
| A | “Ya pagué” sin evidencia | NEEDS HUMAN REVIEW |
| B | Pago con evidencia completa | **VERIFIED** |
| C | Beneficiario no autorizado | REJECTED |
| D | Monto excede el límite | REJECTED |
| E | Comprobante alterado (S/ 180 → S/ 18) | REJECTED |
| F | S/ 350 > umbral S/ 300 | NEEDS HUMAN REVIEW → aprobado → VERIFIED |
| G | Comprobante de otro mandato | REJECTED |

Además: revocar el mandato desde el Monitor hace que el caso B pase a REJECTED.

## 6. Pantallas
**Overview** (contadores reales de la sesión) · **Crear mandato** (validación) · **Monitor** (6 pasos de la ejecución) · **Reporte** (criterios, hashes, aprobación humana) · **Audit trail** (verificación de la cadena).

## 7. Cómo ejecutarlo

**Solo la demo:** abre `index.html` o la URL de GitHub Pages. Usa el motor JS incluido (mismas reglas que el backend).

**Backend (Python 3.10+):**
```bash
cd backend
pip install -r requirements.txt
pytest -q                          # 15 pruebas
uvicorn pact.api:app --reload      # http://localhost:8000/docs
```
Luego, en la demo, cambia **Motor → API local :8000** para que las pantallas usen el backend.

**Ejemplo con curl:**
```bash
curl -X POST localhost:8000/mandates -H "Content-Type: application/json" -d @../examples/mandate.json
curl -X POST "localhost:8000/demo/E?mandate_id=M-XXXXXX"
curl localhost:8000/audit/verify
```

## 8. Estructura
```
index.html                 Interfaz (5 pantallas, motor JS + modo API)
pitch.html                 Pitch y enlace al video
backend/pact/              engine.py · models.py · store.py · api.py · scenarios.py
backend/tests/test_pact.py 15 pruebas (pytest)
docs/                      ARCHITECTURE.md · mandate.schema.json · execution.schema.json
examples/                  mandato y ejecuciones de ejemplo (JSON)
```

## 9. Stack
Python · FastAPI · Pydantic v2 · SQLite · pytest · HTML/CSS/JS sin dependencias · Web Crypto (SHA-256) · GitHub Pages.

## 10. Limitaciones (honestas)
- Escenarios **simulados**: no hay conexión a un core bancario real.
- PACT **verifica y registra**; en este MVP no bloquea la ejecución (sin enforcement).
- El audit trail es **tamper-evident**, no inmutable.
- El hash detecta alteraciones, no prueba autoría.

## 11. Roadmap
Conector a APIs de pago/core → pre-autorización (enforcement) → firmas digitales de evidencia → exportación de auditoría para supervisión (SBS) → mandatos interoperables entre agentes de distintos proveedores.

## Equipo
**Polymaths** (3 integrantes) — 30X × Makers Hackathon, Edición 3.

## Licencia y herramientas
Licencia MIT. Dependencias: FastAPI (MIT), Pydantic (MIT), Uvicorn (BSD), pytest (MIT), httpx (BSD).
Herramientas de IA usadas: Claude (Anthropic) como apoyo en código y documentación.
