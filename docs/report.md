# Memoria del proyecto: Kivora pipeline

## 1. Decisiones con el agente

Las decisiones de diseño se especifican en design.md (D1-D16). Aquí se registra
quién propuso cada una y por qué se resolvió así, incluyendo las que surgieron
al revisar la planificación que el agente generó en la fase 2.

### Origen: huecos en la planificación de fase 2 
En fase 2 el agente generó la spec y el plan, pero quedaron (a) errorres
factuales en los ejemplos y (b) ambigüedades sin decidir.
Al implementar en fase 4 los detecté y los cerré.
Detalle en el Anexo A y en la sección 3 (vuelta 9).

### Decisiones y quién las propuso

| Decisión                                                 | Propuesta por                            | Alternativa                               | Por qué se decidió así                                                                                                                  |
|----------------------------------------------------------|------------------------------------------|-------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------|
| **D1**: `metric_date` es la fecha de la devolución       | Agente, confirmada por mí                | que sea la fecha del pedido               | para que la devolución se registra el día que ocurre                                                                                    |
| **D2**: dedup de devoluciones por `refund_id`            | Agente                                   | enviar los duplicados a `rejected.csv`    | `R-1006` es un reenvío idéntico, no un error de negocio                                                                                 |
| **D3**: rechazo de `order_id` inexistente                | Agente                                   | incluir con el `customer_id` conocido     | sin pedido no hay bruto de referencia para el control de calidad                                                                        |
| **D4**: `country = UNKNOWN` para clientes sin registro   | Agente                                   | rechazar el pedido                        | el importe es válido; perder la fila sería peor                                                                                         |
| **D5**: Hacer devolución en la moneda del pedido         | **Yo**, al cuestionar el caso GBP/EUR    | usar la moneda del propio refund          | ticket dice que `amount` viene "en la moneda del pedido", por lo que ignoramos el campo `currency` de refunds                           |
| **D6**: `last_purchase_date` global                      | **Yo**                                   | `MAX` solo del propio día                 | para saber cuándo compró por última vez ese cliente al ver una fila, independientemente de si esa fila tiene compras o solo devolucione |
| **D7**: redondeo a 2 decimales antes de agregar          | Agente, confirmada por mí                | redondear solo al exportar                | evita acumular errores de punto flotante en el control `net = gross − refunded`                                                         |
| **D8**: rechazo de devolución sobre pedido no confirmado | **Yo**, tras detectar R-1005             | rechazar solo si el `order_id` no existe  | un pedido cancelado no es una venta                                                                                                     |
| **D9**: tercer control de calidad por pedido             | **Yo**, tras ver que K-10148 se ocultaba | cambiar el control per-cliente existente  | para no devolver más de lo que se compró en un pedido                                                                                   |
| **D10**: rechazo de devolución con importe negativo      | **Yo**, al revisar casos límite          | aceptarla como ajuste contable            | importe negativo es corrupción en origen; aceptarlo inflaría el neto artificialmente                                                    |
| **D11**: rechazo de devolución anterior al pedido        | **Yo**, al revisar casos límite          | aceptarla con atribución a `refunded_at`  | no se puede devolver antes de comprar; indica dato corrupto                                                                             |
| **D12**: rechazo de devolución con fecha futura          | **Yo**, al revisar casos límite          | aceptarla si llega antes del cierre       | dato corrupto; "futuro" se mide por `MAX(_day)` (última carpeta del inbox) para ser determinista                                        |
| **D13**: lógica en SQL + Python mínimo                   | Agente                                   | implementar la agregación en Python       | coherencia con el patrón del proyecto                                                                                                   |
| **D14**: rechazo de la devolución que supera el pedido   | Corrección externa                       | avisar solo en el informe (D9)            | K-10148 devolvía 101,20 € de 92 € y K-10155, 90 € de 80 €                                                                               |
| **D15**: una venta exige un pago cobrado                 | Corrección externa                       | contar todo pedido `confirmed` (A14)      | K-10062 sumaba 99 € con sus dos pagos fallidos y no cuadraba con `daily_sales`                                                          |
| **D16**: `rejected.csv` recoge todo registro no usado    | Corrección externa                       | descartar duplicados en silencio (D2)     | el ticket pide saber qué registros no se usan y por qué                                                                                 |

D14, D15 y D16 son posteriores a la entrega (2026-12-29) y sustituyen a D9, A14 y D2 en lo que las contradicen.

---

## 2. Configuración del agente

La configuración está en `.claude/settings.json` y en los scripts de `.claude/hooks/`.

### Tabla de protecciones

| Mecanismo                                        | Tipo                                  | Qué cubre                                                                                                 | Justificación                                                                                                                                                                                                                 |
|--------------------------------------------------|---------------------------------------|-----------------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `allow: Bash(uv run python tasks.py *)`          | Permiso automático                    | Comandos `run`, `test`, `check`, `acceptance`, `deliver`                                                  | Son las operaciones habituales del ciclo de trabajo; pedirlos cada vez ralentiza sin aportar seguridad.                                                                                                                       |
| `allow: Bash(uv run python -m kivora *)`         | Permiso automático                    | Ejecución directa del módulo                                                                              | Mismo motivo; el agente lo usa para verificar la salida.                                                                                                                                                                      |
| `allow: Bash(git status/diff/log)`               | Permiso automático                    | Lectura del estado del repo                                                                               | Solo lectura; no tiene consecuencias irreversibles.                                                                                                                                                                           |
| `allow: Read(*)`                                 | Permiso automático                    | Lectura de cualquier archivo                                                                              | El agente necesita leer código, datos y contratos para razonar.                                                                                                                                                               |
| `ask: Bash(git commit *)`                        | Confirmación manual                   | Creación de commits                                                                                       | Un commit mal etiquetado o prematuro es difícil de deshacer limpiamente; requiere juicio humano.                                                                                                                              |
| `ask: Bash(git push *)`                          | Confirmación manual                   | Subida al remoto                                                                                          | Acción visible para otros y difícil de revertir; siempre requiere aprobación explícita.                                                                                                                                       |
| `deny: pip install / uv add / uv pip install`    | Denegación permanente                 | Instalación de dependencias                                                                               | El enunciado restringe las dependencias a stdlib + `tzdata` + `pytest`. Cualquier instalación sería una infracción.                                                                                                           |
| `deny: Write(data/inbox/*), Write(deliveries/*)` | Denegación permanente (capa permisos) | Escritura directa por herramienta `Write`                                                                 | Primera línea de defensa contra modificaciones accidentales de los datos de entrada.                                                                                                                                          |
| `PreToolUse` hook `guard_protected_dirs.py`      | Bloqueo duro (hook)                   | Escritura sobre `data/inbox/` y `deliveries/` vía `Edit`, `Write`, `NotebookEdit`, `Bash` y `PowerShell`  | El `deny` por glob no cubre comandos Bash con redirección. El hook inspecciona el tool call en stdin y sale con código 2, impidiendo la acción antes de que se ejecute. Cubre el caso que el permiso no puede.                |
| `Stop` hook `stop_quality_gate.py`               | Bloqueo al terminar (hook)            | Suite de tests y oráculo de aceptación al cerrar sesión                                                   | Impide que el agente termine con la suite en rojo (código 2, un reintento). Ejecuta `tasks.py test` y `tasks.py acceptance`; si `acceptance` aún no existe (fase 4 pendiente), degrada con aviso en lugar de romper el gate.  |

### Decisiones de diseño

- **Dos capas para `data/inbox/`**: el `deny` en permisos bloquea la herramienta `Write` por glob; el hook `PreToolUse` cubre además `Edit`, Bash y PowerShell. Resuelve cada ruta a absoluta antes de compararla, porque `Edit` y `Write` envían rutas absolutas. En las shells busca texto en el comando, así que no detecta una ruta construida con variables ni lo que haga un script por dentro.
- **El `Stop` hook bloquea**: si fallan los tests o `acceptance`, sale con código 2 y devuelve el detalle al agente por stderr. Si tras ese bloqueo sigue en rojo, sale con 1: el usuario ve el fallo y se evita un bucle infinito.
- **Hook escrito en Python stdlib**: coherente con la restricción del proyecto (sin dependencias externas).
- **Degradación del `Stop` hook**: el oráculo `acceptance` solo existe desde la fase 4. El hook detecta el exit 2 de argparse ("invalid choice") y avisa sin bloquear, para no romper el flujo de trabajo en fases anteriores.

---

## 3. Ciclo de iteración


Cada entrada registra una vuelta de retroalimentación con el agente durante la fase 4 (implementación del change `add-customer-metrics`).

---

### Vuelta 1: Plan de tests desde la spec

**Entrada:** "Genera las tareas de test obligatorias a partir de la spec."

**Resultado del agente:** borrador de `tasks.md` con los 7 tests obligatorios de la entrega: eliminación correcta de duplicados y tratamiento de valores nulos, devoluciones parciales, varias devoluciones sobre un mismo pedido, devoluciones sin pedido asociado, cálculo del importe neto, ausencia de duplicaciones por joins, formato de salida.

**Sin corrección necesaria.** El borrador fue aceptado como base.

---

### Vuelta 2: Edge cases de las decisiones no estaban en tasks.md

**Entrada:** "Falta cubrir los edge cases que derivan de D1–D5 y A1–A7 con datos reales del inbox."

**Resultado del agente:** añadidas diez tareas de test a `tasks.md` con datos reales concretos (order_ids, refund_ids, fechas exactas) y fallo discriminante explícito por tarea.

**Sin corrección necesaria.**

---

### Vuelta 3: `last_purchase_date` sin semántica decidida

**Entrada:** "`last_purchase_date` debería ser la compra confirmada más reciente con fecha ≤ `metric_date`, no solo la del día."

**Resultado del agente:** documentado en `design.md` como D7 y en `spec.md` como requisito independiente con scenario (fila de C011 el 2026-09-06, solo-devolución, `last_purchase_date = 2026-09-04`).
Implementado en SQL mediante subconsulta. Test `test_last_purchase_date_global` añadido y verificado.

**Sin corrección necesaria.**

---

### Vuelta 4: R-1005 devolvía un pedido cancelado (K-10149)

**Entrada:** "R-1005 referencia K-10149, cuyo estado más reciente es `cancelled`. ¿Qué hacemos con una devolución cuyo pedido no está confirmado?"

**Resultado del agente:** Añadida la decisión D8: rechazar a `rejected.csv` con razón `order not confirmed: <id> (status=<status>)`.
Implementado en `staging_refunds.sql` (nuevo bloque INSERT antes de construir `stg_refunds`; la tabla final solo join con `status = 'confirmed'`).
Dedup de pedidos por `MAX(updated_at)` añadido a `staging.sql`. Test `test_refund_on_cancelled_order` verificado con datos reales.

**Corrección aplicada durante implementación:** el agente afirmó inicialmente que C014 acumulaba "150 EUR" (R-1005 × 2) cuando el dato real era 75 EUR (un único refund). Se detectó comprobando `data/inbox/` directamente y se corrigió antes de cerrar la tarea.

---

### Vuelta 5: El check per-cliente no detecta K-10148

**Entrada:** "El check `refunded_not_exceeds_gross` per-cliente no detecta K-10148 (C022 tiene suficiente gross global). Falta un control per-pedido."

**Resultado del agente:** Añadida la decisión D9: tercer check `refunded_not_exceeds_order` aditivo (no sustituye al per-cliente). Implementado en `pipeline.py._write_quality_report`. Test `test_quality_refund_exceeds_order` añadido. `acceptance` actualizado para esperar `passed=False` con `failed_records=1` para K-10148 (estado conocido y correcto en los datos reales).

**Sin corrección necesaria.**

---

### Vuelta 6: Tests con asserts débiles

**Entrada:** "Muchos tests solo verifican que hay filas, sin comprobar valores concretos."

**Resultado del agente:** tests endurecidos con valores exactos (importes a 2 decimales, `orders_count`, `refunds_count`, `last_purchase_date`, razón de rechazo exacta). Auxiliares `find_row`, `metrics` añadidos para reducir boilerplate.

**Sin corrección necesaria.**

---

### Vuelta 7: Orden incorrecto de los tests

**Entrada:** "El orden de los tests no refleja la jerarquía de la spec (ingesta → staging → métricas → calidad)."

**Resultado del agente:** tests reorganizados en secciones numeradas (Ingesta, Staging, Métricas, Calidad, Integración, Otros) con comentarios de sección.

**Sin corrección necesaria.**

---

### Vuelta 8: Tests sobre casos no cubiertos

**Entrada:** "Faltan tests para: `last_purchase_date` global, formato de salida, `rejected.csv` sin devoluciones (solo cabecera), idempotencia, redondeo con R-1007 (net negativo)."

**Resultado del agente:** añadidos `test_last_purchase_date_global`, `test_output_format`, `test_rejected_header_only`, `test_pipeline_idempotent`, `test_negative_net_amount` (C030/R-1027: `net_amount = -72.62`).

**Sin corrección necesaria.**

---

### Vuelta 9: Errores factuales detectados en artefactos del agente

Dos errores en la documentación generada automáticamente, detectados al contrastar con los datos reales:

| #   | Dónde                                    | Error del agente                                                  | Dato correcto                                            | Cómo se detectó                                                        |
|-----|------------------------------------------|-------------------------------------------------------------------|----------------------------------------------------------|------------------------------------------------------------------------|
| 9.1 | `acceptance` / comentarios de tarea      | El agente afirmó que C014 acumularía "150 EUR" (R-1005 duplicado) | R-1005 es un único refund de 75 EUR sobre K-10149        | Revisión manual de `data/inbox/2026-09-05/refunds.json`                |
| 9.2 | `design.md` D5 y `spec.md` scenario C011 | R-1016 citado como devolución en GBP; R-1001 vinculado a K-10077  | R-1016 es EUR; R-1001 corresponde a K-10068 (no K-10077) | Revisión manual de `data/inbox/2026-09-04/refunds.json` y `orders.csv` |

Ambos errores estaban ya registrados en la tabla del Anexo A de este mismo documento y corregidos en los artefactos antes del commit de fase 4.

---

### Vuelta 10: Validaciones de casos límite en devoluciones (D10–D12)

**Entrada:** "Faltan decisiones y tests para tres casos límite de validación: importe negativo, fecha anterior al pedido, fecha en el futuro."

**Resultado del agente:** documentadas D10, D11 y D12 en `design.md` con motivo y ejemplo hipotético (no hay caso real en días 1–7); añadidas entradas A12–A14 en la tabla de aclaraciones; añadidos tres requisitos + scenario en `spec.md`; implementadas las tres reglas de rechazo en `staging_refunds.sql` siguiendo el patrón existente; añadidas tareas 2.6–2.8 a `tasks.md` y tests unitarios `test_negative_amount_rejected`, `test_refund_before_order_rejected`, `test_refund_future_date_rejected`.

Para D12 se decidió que "fecha de proceso" es `MAX(_day)` (la última carpeta del inbox, vía `raw_orders`), no `date('now')` ni `MAX(created_at)`, para garantizar determinismo y no marcar como futura una devolución legítima fechada después del último pedido pero dentro del periodo entregado.

**Sin corrección necesaria.**

---

## 4. Trazabilidad

Una sola tabla para KIV-101 y KIV-102. "Escenario" es el nombre exacto en
`openspec/specs/customer-metrics/spec.md`; "—" indica un requisito sin escenario
propio. "Tarea" es la del `tasks.md` de cada change; "Corr." marca lo añadido
tras la corrección del 2026-12-29. Con ✔ en "Acc." lo comprueba además
`uv run python tasks.py acceptance` sobre el inbox real.

| Ticket | Escenario | Tarea | Decisión | Test | Fallo que detecta | Acc. |
|---|---|---|---|---|---|---|
| KIV-101 | Día sin refunds.json | | | `test_missing_refunds_file` | el pipeline aborta o crea devoluciones | |
| KIV-101 | refund_id duplicado en dos días | Corr. | D2, D16 | `test_load_refunds`, `test_rejected_lists_every_unused_record` | R-1006 cuenta dos veces o su copia desaparece | ✔ |
| KIV-101 | Devolución en GBP (moneda del pedido) | 3.6 | D5 | `test_refund_currency_conversion`, `test_staging_refunds` | usa el importe sin convertir | |
| KIV-101 | Pedido confirmado sin pago cobrado | Corr. | D15 | `test_unpaid_order_is_not_a_sale` | K-10062 suma 99 € a C024 | ✔ |
| KIV-101 | Coherencia con daily_sales | Corr. | D15 | `test_metrics_match_daily_sales` | las dos tablas usan definiciones de venta distintas | ✔ |
| KIV-101 | Devolución de un pedido sin cobrar (hipotético) | Corr. | D15 | `test_refund_on_unpaid_order_rejected` | se acepta la devolución de algo no pagado | |
| KIV-101 | Fila de métricas para C011 el 2026-09-04 | | | `test_daily_customer_metrics` | bruto, devuelto o neto incorrectos | ✔ |
| KIV-101 | `last_purchase_date` en fila de solo-devolución | 3.8 | D6 | `test_last_purchase_date_global` | fecha vacía en días sin pedidos | |
| KIV-101 | Métricas del día 2026-09-04 para C011 | 3.2 | D1 | `test_refund_date_attribution` | la devolución cae en el día del pedido | ✔ |
| KIV-101 | Múltiples devoluciones sobre el mismo pedido | 3.3, Corr. | D1 | `test_multi_refunds_no_join_multiplication`, `test_second_partial_refund_exact` | el join duplica pedidos, o R-1007 (15,50 €) falta o cae en otro día | ✔ |
| KIV-101 | Devolución sin pedido asociado | | D3 | `test_refund_on_cancelled_order`, `test_staging_rejected` | R-1003 no se rechaza o cambia su motivo | ✔ |
| KIV-101 | Pedido cancelado y versiones descartadas | 3.5, Corr. | D16 | `test_cancelled_order_excluded`, `test_rejected_lists_every_unused_record` | K-10149 suma, o un descarte no deja constancia | ✔ |
| KIV-101 | Devolución que supera el importe pendiente | Corr. | D14 | `test_excess_refunds_rejected`, `test_rejected_excess_does_not_consume_order` | R-1009 o R-1035 suman, o se rechaza una devolución que cabía | ✔ |
| KIV-101 | Devolución sobre pedido cancelado | 2.5 | D8 | `test_refund_on_cancelled_order` | R-1005 suma a C014 o no se rechaza | ✔ |
| KIV-101 | Devolución con importe negativo (hipotético) | 2.6 | D10 | `test_negative_amount_rejected` | R-NEG suma o no aparece en `rejected.csv` | |
| KIV-101 | Devolución anterior al pedido (hipotético) | 2.7 | D11 | `test_refund_before_order_rejected` | R-EARLY suma o lleva otro motivo | |
| KIV-101 | Devolución con fecha futura (hipotético) | 2.8 | D12 | `test_refund_future_date_rejected` | R-FUTURE suma o lleva otro motivo | |
| KIV-101 | Informe sin incidencias | | | `test_quality_report`, `test_quality_report_fail` | un control falla con datos limpios o no salta con datos malos | ✔ |
| KIV-101 | Los excesos rechazados no llegan al control | 5.3, Corr. | D9, D14 | `test_quality_refund_exceeds_order` | el exceso vuelve a entrar en la tabla | ✔ |
| KIV-101 | Ejecución repetida produce el mismo resultado | 6.2 | | `test_pipeline_idempotent` | la segunda ejecución cambia la salida | ✔ |
| KIV-101 | — Pedido repetido entre días | 3.4 | | `test_cross_day_order_dedup` | K-10060 cuenta dos veces | |
| KIV-101 | — Cliente sin país | 3.7 | D4 | `test_unknown_country` | fila omitida o país vacío | |
| KIV-101 | — Redondeo coherente | 3.9 | D7 | `test_rounding_consistency` | el neto no es bruto menos devuelto | |
| KIV-101 | — Formato de salida | 4.3 | | `test_output_format` | coma decimal o fecha mal formada | |
| KIV-101 | — `rejected.csv` sin descartes | 4.4 | | `test_rejected_header_only` | fichero ausente o con filas de más | |
| KIV-102 | Devolución en formato nuevo con `refund_amount` y `reason` | | | `test_new_format_refund_in_staging`, `test_new_format_refund_in_daily_metrics`, `test_new_format_reason_ignored` | `KeyError: 'amount'`, importe perdido o `reason` en la salida | |
| KIV-102 | Conviven ambos formatos en el mismo inbox | | | `test_both_formats_coexist_old_figures_unchanged` | cambian las cifras de los días 04–07 | |
| KIV-102 | — Formato nuevo en otra moneda | | D5 | `test_new_format_refund_currency_conversion` | R-1044 no se convierte de GBP | |

---

## 5. Cambio de esquema

**El cambio (KIV-102).** Desde el **8 de septiembre de 2026** la tienda publica
`refunds.json` en un formato nuevo: el campo `amount` pasa a llamarse
`refund_amount` y aparece un campo `reason` (texto, puede ser `null`). Ambos
formatos conviven en `data/inbox/`, que es inmutable: días 04–07 en formato
antiguo (32 devoluciones) y días 08–10 en formato nuevo (15). El pipeline debe
aceptar los dos.

**Impacto primero, código después.** Antes de tocar nada, pedí al agente un
análisis de impacto y lo verifiqué contra los datos. Lo que pasaba *hoy* con los
datos nuevos: `kivora/ingest.py` leía la clave `r["amount"]` de forma directa,
así que el pipeline **abortaba con `KeyError: 'amount'`** en el primer registro
del día 08 (R-1033) y **no generaba ninguna salida** —ni siquiera
`daily_sales.csv` ni `top_customers.csv`, que no dependen de devoluciones—.
Finanzas y Dirección Comercial se quedaban sin cifras. El análisis se consolidó
en `docs/specs/KIV-102/impact.md` y se commiteó **antes** del primer commit de
código (se comprueba en el historial).

| Componente                                                  | ¿Afectado?         | Por qué                                                                         |
|-------------------------------------------------------------|--------------------|---------------------------------------------------------------------------------|
| `kivora/ingest.py` (`load_refunds`)                         | **Sí: la rotura**  | leía `r["amount"]` por clave directa                                            |
| `sql/staging_refunds.sql`, `sql/daily_customer_metrics.sql` | No                 | si el importe se normaliza en la ingesta, el SQL sigue leyendo la misma columna |
| `tests/test_pipeline.py`                                    | Sí                 | cobertura ciega: la suite solo procesaba los días 01–07                         |
| `docs/sources.md`, spec `customer-metrics`                  | Sí                 | documentar los dos formatos y `reason`                                          |
| Contrato `daily_sales`, esquema de `output/`                | No                 | el cambio **no es BREAKING**                                                    |

**Especificación y plan (solo lo que cambia).** El cambio se gestionó como un
change de OpenSpec, `support-refunds-v2` (archivado en
`openspec/changes/archive/2026-12-23-support-refunds-v2/`), con sus entregables
replicados en `docs/specs/KIV-102/` (`impact.md`, `spec.md`, `plan.md`). La
decisión de diseño central: **normalizar el importe en la ingesta**
(`r.get("refund_amount", r.get("amount"))`) e insertarlo en la misma columna
`raw_refunds.amount`, de modo que el SQL y la exportación no cambian; y
**ignorar `reason`** sin añadir columna, porque no entra en ninguna métrica ni
en los contratos de salida. Superficie de cambio en código: una función.

**Tests que fallan con el código viejo y pasan con el nuevo.** Se eligieron
devoluciones reales del inbox y se verificó cada cifra contra el dato antes de
escribir el assert (tolerancia `pytest.approx(x, abs=0.005)`):

| Test | Dato real | Cifra esperada | Falla con el código viejo porque… |
| --- | --- | --- | --- |
| `test_new_format_refund_in_staging` | R-1038 → K-10098 (EUR) | `amount_eur = 26.94` | `KeyError: 'amount'` en la ingesta |
| `test_new_format_refund_in_daily_metrics` | R-1038, C006, 2026-09-08 | `refunded_amount = 26.94`, `refunds_count = 1` | ídem |
| `test_new_format_refund_currency_conversion` | R-1044 → K-10101 (GBP) | `35.42 × 1.17 = 41.44` | ídem; además prueba que la conversión usa la moneda del **pedido** |
| `test_new_format_reason_ignored` | R-1038 (lleva `reason`) | `reason` no es columna de salida | ídem |
| `test_both_formats_coexist_old_figures_unchanged` | R-1017 = 39.34; C011/09-04 = 20.00 | cifras antiguas idénticas con inbox 01–10 | ídem |

El hallazgo que destapó el análisis: la suite estaba en **falso verde**. El
helper fijaba `ALL_DAYS = 01–07` (todo formato antiguo), así que los 28 tests
pasaban sin tocar nunca el código roto. Para cubrir el formato nuevo se añadió
un helper que copia el inbox real completo (hasta el día 10, necesario para que
`MAX(_day)` no rechace las devoluciones nuevas como «futuras»).

**Cierre.** Tras implementar: `uv run python tasks.py test` → **33 passed**;
`tasks.py check` sin errores; `git diff sql/` vacío (SQL intacto). Al archivar,
el delta se sincronizó sobre `openspec/specs/customer-metrics/spec.md`
(requisito "Ingesta de devoluciones") y `openspec validate --specs` pasa en
verde.

---

## 6. Revisión

El detalle está en [`docs/review.md`](review.md); aquí el resumen.

**Revisor independiente.** El trabajo completo (`kivora/`, `sql/`, `tests/`) lo
revisó un subagente de revisión distinto de la sesión que escribió el código
(equivalente a `/code-review`). Cada hallazgo se verificó después contra el
código real antes de registrarlo, y las decisiones (aceptado/rechazado) son
mías.

**Resultado: 12 hallazgos, 10 aceptados y aplicados, 2 rechazados.**

- El problema grave estaba en las dos salidas que venían del **esqueleto inicial
  y nunca se habían vuelto a tocar**: `daily_sales` y `top_customers` no cumplían
  el contrato (importes sin convertir a EUR, fecha en UTC en vez de
  `Europe/Madrid`, país faltante descartado en vez de `UNKNOWN`, pedidos
  rechazados que seguían sumando y doble conteo de pedidos con varios pagos). El
  único test que podía protegerlo (`test_gross_matches_source_total`) validaba el
  comportamiento incorrecto, así que la suite en verde daba falsa confianza.
- Esos fallos **no afectaban a `daily_customer_metrics.csv`**: las salidas son
  ramas independientes desde `staging.sql` y esa tabla ya convertía a EUR
  correctamente. Las mejoras que sí recibió (fecha en `Europe/Madrid`, país vacío
  → `UNKNOWN`) fueron de coherencia con `daily_sales`, no arrastres.
- **Aceptados (1–7, 10–12):** conversión a EUR, día en `Europe/Madrid` vía la
  función SQLite `madrid_date`, `UNKNOWN` con cliente deduplicado, exclusión de
  rechazados, conteo único de cada venta con `EXISTS`, y la corrección del test
  más los nuevos de zona horaria, `UNKNOWN`, conversión y moneda no convertible.
- **Rechazados (8, 9):** columnas monetarias como texto y la interpolación del
  nombre de tabla en `export_table`; fuera de alcance y sin impacto en las
  salidas, con el motivo registrado en la tabla.
- Los hallazgos 10, 11 y 12 no los encontró el revisor, sino que surgieron al
  implementar los anteriores (conteo con varios pagos, fecha UTC y país vacío en
  `daily_customer_metrics`): la implementación cuidadosa destapó lo que la
  revisión automática no vio.

**Verificación:** `uv run python tasks.py test` → **40 passed**; `tasks.py check`
sin errores; salida idempotente entre ejecuciones.

---

### Corrección externa (2026-12-29)

La corrección señaló fallos que ni la revisión ni la suite habían detectado. Se
cambió:

- **Ventas sin cobrar (D15) y exceso de devolución (D14).** En los diez días, el
  bruto de `daily_customer_metrics` baja 99,00 € y lo devuelto, 66,00 €;
  `daily_sales` y `top_customers` no cambian.
- **`rejected.csv` completo (D16):** pasa de 3 a 16 filas.
- **Hooks:** el de protección dejaba pasar rutas absolutas y PowerShell, y el de
  `Stop` nunca bloqueaba. `tests/test_hooks.py` cubre los dos.
- **K-10068:** su segunda devolución (15,50 €) se comprueba con valor exacto en un
  test y en `acceptance`, que antes aceptaba cualquier importe mayor.

**Verificación:** `uv run python tasks.py test` → **75 passed**; `check` y
`acceptance` sin errores. De esos tests, 27 fallan con el código anterior.

**Pendiente** (hallazgos de la misma revisión sin efecto en los datos actuales):
un `created_at` vacío o una devolución sin `currency` detienen el pipeline; una
devolución del último día se rechaza como futura si ese día no trae pedidos; el
país se elige por orden alfabético si un cliente cambia de país; los importes
negativos de pedidos no se rechazan; y los hooks se lanzan con ruta relativa.

---

## 7. Qué haría distinto

- **Probar los contratos, no solo los tickets.** El trabajo se concentró en la
  funcionalidad nueva (devoluciones y `daily_customer_metrics`) y nadie volvió a
  `daily_sales`/`top_customers`, que ya venían rotas del esqueleto. Un test
  derivado directamente del contrato de `daily_sales` (EUR, `Europe/Madrid`,
  `UNKNOWN`) desde la fase 1 habría cazado el fallo mucho antes de la fase 6.
- **Desconfiar del código heredado, no solo de los datos.** Verifiqué cada cifra
  contra `data/inbox/`, pero asumí que la parte ya existente del pipeline cumplía
  su contrato. El análisis de la fase 1 llegó a documentar los fallos (B1–B3),
  pero no se abrió un ticket para corregirlos; los habría enlazado a una tarea en
  vez de dejarlos solo anotados.
- **Vigilar los tests que "pasan por construcción".** Dos veces apareció el mismo
  patrón: `ALL_DAYS` limitado a los días 01–07 (falso verde del cambio de
  esquema) y `test_gross_matches_source_total` calculando el esperado con la
  misma fórmula rota. Revisaría explícitamente, por cada test, con qué versión
  del código fallaría.
- **Adelantar la revisión independiente.** Dejarla solo para la fase 6 hizo que
  hallazgos básicos aparecieran al final. Pasar un revisor independiente al cerrar
  cada ticket habría repartido el esfuerzo y detectado antes las incoherencias
  entre salidas.

---

## Anexo A: Revisión del plan de la fase 2 (`add-customer-metrics`)

Material de apoyo citado por las secciones 1 y 3. Revisión crítica del borrador
generado por el agente en el change `add-customer-metrics`. En la fase 2 la
revisión se quedó en correcciones de datos y de claridad (filas 1 a 6): no
cuestionó el alcance ni el diseño, y ese fue su fallo. Los cambios de fondo
llegaron después y se recogen en la segunda tabla.

| # | Artefacto | Qué se cambió | Por qué |
|---|---|---|---|
| 1 | `specs/customer-metrics/spec.md` | Corregido el escenario "Fila de métricas para C011 el 2026-09-04": el WHEN decía que R-1001 correspondía a K-10077, pero R-1001 es una devolución de K-10068 (pedido del día 03). Los números (49.04 gross, 20.00 refunded, 29.04 net) eran correctos; solo la descripción era inexacta. | Error factual detectado al contrastar con `data/inbox/2026-09-04/refunds.json`. |
| 2 | `design.md` | Corregida la cita de R-1016 como ejemplo de devolución en GBP: R-1016 es EUR. El refund en GBP es R-1017 (K-10060, 33.62 GBP). | Error factual detectado al abrir `data/inbox/2026-09-04/refunds.json` en el IDE. |
| 3 | `design.md` | Corregido el ejemplo de D5 (moneda de la devolución vs. moneda del pedido): R-1017/K-10060 se citaba como caso de moneda distinta entre pedido y devolución, pero K-10060 también es GBP. No existe ningún caso real de mismatch en los datos actuales (días 1–7). Se sustituyó por un ejemplo hipotético marcado como tal. | Error factual detectado al consultar `data/inbox/2026-09-02/orders.csv`. |
| 4 | `specs/customer-metrics/spec.md` | Movida la tabla de ejemplo de Pablo Vidal del cuerpo del requisito "estructura de salida" al interior del escenario, para pasar `openspec validate --strict` (límite de 500 caracteres en el texto del requisito). | Exigencia del validador. |
| 5 | `design.md` | Añadidos ejemplos concretos con datos reales (o hipotéticos marcados) a las decisiones D1–D5 para ilustrar el comportamiento esperado. | Mejora de claridad solicitada durante la revisión. |
| 6 | `openspec/config.yaml` | Corregida regla YAML mal formateada en `rules.proposal[2]` (`:` sin comillas generaba un mapping). | Warning del CLI al ejecutar cualquier comando OpenSpec. |

**Cambios de alcance y de diseño posteriores al borrador**

| Cuándo | Tipo | Qué decía el plan | Qué se cambió |
|---|---|---|---|
| Fase 4 (2026-12-23) | Diseño | D5: convertir con la moneda de la devolución | Se convierte con la moneda del pedido, que es la que indica el ticket |
| Fase 4 (2026-12-23) | Alcance | Solo se rechazaba la devolución sin pedido | Se añaden los rechazos D8 (pedido cancelado) y D10–D12 (importe negativo, fecha anterior y fecha futura) |
| Fase 4 (2026-12-23) | Alcance | Dos controles de calidad | Se añade el control por pedido (D9) |
| Corrección (2026-12-29) | Diseño | Todo pedido `confirmed` era venta | D15: hace falta un pago cobrado, con una definición única para las tres tablas |
| Corrección (2026-12-29) | Diseño | El exceso de devolución se sumaba y se avisaba | D14: se rechaza la devolución que supera el pedido |
| Corrección (2026-12-29) | Alcance | Duplicados y cancelados se descartaban en silencio | D16: quedan en `rejected.csv` |
