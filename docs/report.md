# Memoria del proyecto — Kivora pipeline

## 1. Decisiones con el agente

### Fase 4 — Preparación de la implementación (add-customer-metrics)

#### Tarea `acceptance` en `tasks.py`

Se implementó la tarea `uv run python tasks.py acceptance` que ejecuta el
pipeline sobre `data/inbox/` real y verifica seis escenarios concretos de
la spec: fila de C011 en 2026-09-04, R-1003 en `rejected.csv`, dos checks
en `quality_report.json` con `passed=true`, R-1006 deduplicado, fila de
C011 en 2026-09-06, e idempotencia byte a byte entre dos ejecuciones
consecutivas. Sale con código 0 solo si todos pasan.

#### Ampliación del plan de tests en `tasks.md`

Se añadieron diez nuevas tareas de test a `openspec/changes/add-customer-metrics/tasks.md`,
distribuidas en las secciones correctas:

| Tarea | Decisión | Test name | Fallo discriminante |
|-------|----------|-----------|---------------------|
| 3.2 | D1 — fecha del evento | `test_refund_date_attribution` | agrupa refunds por `created_at` del pedido |
| 3.3 | D1 + join sin multiplicación | `test_multiple_refunds_same_order` | join multiplica filas de pedido |
| 3.4 | D2 — dedup cross-day | `test_cross_day_dedup` | K-10060 contado dos veces |
| 3.5 | A7 — solo confirmed | `test_cancelled_order_excluded` | K-10149 cancelled entra en métricas |
| 3.6 | D5 — moneda de refund | `test_refund_currency_conversion` | usa importe crudo sin convertir |
| 3.7 | A4/D4 — UNKNOWN | `test_unknown_country` | fila omitida o `country=NULL` |
| 3.8 | D7 — `last_purchase_date` global | `test_last_purchase_date_global` | MAX solo del día → NULL en fila sin pedidos |
| 3.9 | D8 — redondeo coherente | `test_rounding_consistency` | `net ≠ gross − refunded` en aritmética decimal |
| 4.3 | Formato CSV | `test_output_format` | coma decimal o fecha sin cero de relleno |
| 4.4 | `rejected.csv` cabecera sola | `test_rejected_header_only` | fichero no existe o contiene datos con inbox limpio |
| 6.2 | Idempotencia (pytest) | `test_pipeline_idempotent` | segunda ejecución duplica filas |

#### Decisión D7 — `last_purchase_date` semántica global

`last_purchase_date` es el `MAX(DATE(created_at))` de los pedidos confirmados
del cliente con fecha ≤ `metric_date`, no solo los del propio día. Esto
garantiza que filas generadas únicamente por devoluciones también muestren
la última compra conocida. La alternativa (MAX solo del día) fue rechazada
porque devuelve NULL en filas sin pedidos, lo que sería confuso para Finanzas.
Documentado en `design.md` como D7 y en la spec como Requirement independiente
con Scenario concreto.

#### Decisión D8 — política de redondeo

Los importes se redondean a 2 decimales al convertir a EUR (`ROUND(x, 2)`),
antes de agregar. Esto evita acumulación de errores de punto flotante que
harían fallar el control de calidad `net = gross − refunded`. La alternativa
(redondear solo al exportar) fue rechazada. Documentado en `design.md` como
D8 y en la tabla de ambigüedades como A9.

---

## 2. Configuración del agente

La configuración está en `.claude/settings.json` y en los scripts de `.claude/hooks/`.

### Tabla de protecciones

| Mecanismo | Tipo | Qué cubre | Justificación |
|-----------|------|-----------|---------------|
| `allow: Bash(uv run python tasks.py *)` | Permiso automático | Comandos `run`, `test`, `check`, `acceptance`, `deliver` | Son las operaciones habituales del ciclo de trabajo; pedirlos cada vez ralentiza sin aportar seguridad. |
| `allow: Bash(uv run python -m kivora *)` | Permiso automático | Ejecución directa del módulo | Mismo motivo; el agente lo usa para verificar la salida. |
| `allow: Bash(git status/diff/log)` | Permiso automático | Lectura del estado del repo | Solo lectura; no tiene consecuencias irreversibles. |
| `allow: Read(*)` | Permiso automático | Lectura de cualquier archivo | El agente necesita leer código, datos y contratos para razonar. |
| `ask: Bash(git commit *)` | Confirmación manual | Creación de commits | Un commit mal etiquetado o prematuro es difícil de deshacer limpiamente; requiere juicio humano. |
| `ask: Bash(git push *)` | Confirmación manual | Subida al remoto | Acción visible para otros y difícil de revertir; siempre requiere aprobación explícita. |
| `deny: pip install / uv add / uv pip install` | Denegación permanente | Instalación de dependencias | El enunciado restringe las dependencias a stdlib + `tzdata` + `pytest`. Cualquier instalación sería una infracción. |
| `deny: Write(data/inbox/*), Write(deliveries/*)` | Denegación permanente (capa permisos) | Escritura directa por herramienta `Write` | Primera línea de defensa contra modificaciones accidentales de los datos de entrada. |
| `PreToolUse` hook `guard_protected_dirs.py` | Bloqueo duro (hook) | Escritura sobre `data/inbox/` y `deliveries/` vía `Edit`, `Write`, `NotebookEdit` y `Bash` | El `deny` por glob no cubre comandos Bash con redirección. El hook inspecciona el tool call en stdin y sale con código 2, impidiendo la acción antes de que se ejecute. Cubre el caso que el permiso no puede. |
| `Stop` hook `stop_quality_gate.py` | Señal de calidad | Suite de tests y oráculo de aceptación al cerrar sesión | Garantiza que el agente no deja el trabajo en rojo al finalizar. Ejecuta `tasks.py test` y `tasks.py acceptance`; si `acceptance` aún no existe (fase 4 pendiente), degrada con aviso en lugar de romper el gate. |

### Decisiones de diseño

- **Dos capas para `data/inbox/`**: el `deny` en permisos bloquea la herramienta `Write` por glob; el hook `PreToolUse` cubre además `Edit` y comandos Bash con redirección. La redundancia es intencionada: una capa puede esquivarse, las dos juntas no.
- **Hook escrito en Python stdlib**: coherente con la restricción del proyecto (sin dependencias externas).
- **Degradación del `Stop` hook**: el oráculo `acceptance` solo existe desde la fase 4. El hook detecta el exit 2 de argparse ("invalid choice") y avisa sin bloquear, para no romper el flujo de trabajo en fases anteriores.

---

## 3. Ciclo de iteración

_Pendiente de completar en fase 4._

---

## 4. Trazabilidad

_Pendiente de completar en fase 4._

---

## 5. Cambio de esquema

_Pendiente de completar en fase 5._

---

## 6. Revisión

_Pendiente de completar en fase 6._

---

## 7. Qué haría distinto

_Pendiente de completar en fase 6._

---

## Revisión del plan — add-customer-metrics (fase 2)

Revisión crítica del borrador generado por el agente en el change
`add-customer-metrics`. Todos los cambios son correcciones de datos
incorrectos o mejoras de claridad; no hubo cambios de alcance ni de
decisiones de diseño.

| # | Artefacto | Qué se cambió | Por qué |
|---|---|---|---|
| 1 | `specs/customer-metrics/spec.md` | Corregido el escenario "Fila de métricas para C011 el 2026-09-04": el WHEN decía que R-1001 correspondía a K-10077, pero R-1001 es una devolución de K-10068 (pedido del día 03). Los números (49.04 gross, 20.00 refunded, 29.04 net) eran correctos; solo la descripción era inexacta. | Error factual detectado al contrastar con `data/inbox/2026-09-04/refunds.json`. |
| 2 | `design.md` | Corregida la cita de R-1016 como ejemplo de devolución en GBP: R-1016 es EUR. El refund en GBP es R-1017 (K-10060, 33.62 GBP). | Error factual detectado al abrir `data/inbox/2026-09-04/refunds.json` en el IDE. |
| 3 | `design.md` | Corregido el ejemplo de D5 (moneda de la devolución vs. moneda del pedido): R-1017/K-10060 se citaba como caso de moneda distinta entre pedido y devolución, pero K-10060 también es GBP. No existe ningún caso real de mismatch en los datos actuales (días 1–7). Se sustituyó por un ejemplo hipotético marcado como tal. | Error factual detectado al consultar `data/inbox/2026-09-02/orders.csv`. |
| 4 | `specs/customer-metrics/spec.md` | Movida la tabla de ejemplo de Pablo Vidal del cuerpo del requisito "estructura de salida" al interior del escenario, para pasar `openspec validate --strict` (límite de 500 caracteres en el texto del requisito). | Exigencia del validador. |
| 5 | `design.md` | Añadidos ejemplos concretos con datos reales (o hipotéticos marcados) a las decisiones D1–D5 para ilustrar el comportamiento esperado. | Mejora de claridad solicitada durante la revisión. |
| 6 | `openspec/config.yaml` | Corregida regla YAML mal formateada en `rules.proposal[2]` (`:` sin comillas generaba un mapping). | Warning del CLI al ejecutar cualquier comando OpenSpec. |