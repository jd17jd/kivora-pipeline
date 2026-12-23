# Tasks

## 1. Ingesta de devoluciones

- [x] 1.1 Añadir en `kivora/ingest.py` la función `load_refunds(conn, inbox)`
  que lee `refunds.json` de cada subcarpeta de inbox, deduplica por `refund_id`
  (primera ocurrencia por orden de carpeta) e inserta en `raw_refunds`
  (`refund_id`, `order_id`, `refunded_at`, `amount`, `currency`, `_day`).
  - Verificación: `uv run python tasks.py test -k test_load_refunds` pasa en verde.

- [x] 1.2 Llamar a `load_refunds` desde `kivora/pipeline.py` tras `load_inbox`. 
  - Verificación: `uv run python -m kivora` termina con código 0 sin errores en
    consola; `warehouse.db` contiene la tabla `raw_refunds` con al menos 31 filas
    (32 registros − 1 duplicado de R-1006).

- [x] 1.3 Test: día sin `refunds.json` no produce error ni filas para ese día
  en `raw_refunds`. 
  - Verificación: `uv run python tasks.py test -k test_missing_refunds_file` verde.

## 2. Staging y rechazo

- [x] 2.1 Crear `sql/staging_refunds.sql`: construye `stg_refunds` a partir de
  `raw_refunds` convirtiendo `amount` a EUR con `ref_fx_rates`. Los registros
  con moneda no encontrada van a `stg_rejected` (`source='refunds'`,
  `record_id=refund_id`, `reason='currency not found: <XYZ>'`).
  - Verificación: `uv run python tasks.py test -k test_staging_refunds` verde.

- [x] 2.2 Ampliar `sql/staging.sql` (o crear script separado): añadir
  `stg_rejected` para los pedidos con moneda no encontrada y para los pedidos
  con `amount` nulo o no numérico.
  Verificación: `uv run python tasks.py test -k test_staging_rejected` verde.

- [x] 2.3 Añadir a `sql/staging_refunds.sql`: las devoluciones cuyo `order_id`
  no existe en `stg_orders` van a `stg_rejected`
  con `reason='order not found: <id>'`.
  Verificación: con inbox completo, `stg_rejected` contiene exactamente una fila
  para `R-1003` con `reason='order not found: K-19999'`.

- [x] 2.4 Test: rechazo por `order_id` inexistente, rechazo por moneda
  desconocida, rechazo por `amount` nulo.
  Verificación: `uv run python tasks.py test -k test_rejected` pasa con 3 casos.

- [x] 2.5 Test (D8 — devolución sobre pedido no confirmado): datos reales.
  R-1005 (C014, 75.00 EUR, `refunded_at = 2026-09-05`) referencia K-10149, cuyo
  `status` más reciente es `cancelled` (`2026-09-05/orders.csv`).
  - `rejected.csv` contiene R-1005 con `reason = 'order not confirmed: K-10149
    (status=cancelled)'`.
  - R-1003 sigue con su razón distinta: `'order not found: K-19999'` (el pedido
    no existe en absoluto; ambas razones deben convivir en `rejected.csv`).
  - La fila `(2026-09-05, C014)` **no** incluye los 75.00 EUR de R-1005 en
    `refunded_amount` (C014 no tiene pedidos confirmados ese día, así que la
    fila no debe existir o tener `refunded_amount = 0.00`).
  Datos reales: `data/inbox/2026-09-04/orders.csv`,
  `data/inbox/2026-09-05/orders.csv`, `data/inbox/2026-09-05/refunds.json`.
  El test falla si R-1005 aparece con razón incorrecta, si no aparece en
  `rejected.csv`, o si su importe suma a `refunded_amount` de C014.
  Verificación: `uv run python tasks.py test -k test_refund_on_cancelled_order` verde.

- [x] 2.6 Test (D10 — devolución con importe negativo): fixture mínimo (no hay
  caso real en `data/inbox/`). Un refund `R-NEG` con `amount = -5.00` sobre un
  pedido confirmado válido.
  - `rejected.csv` contiene R-NEG con `reason = 'invalid amount: negative'`.
  - No aparece ninguna fila en `daily_customer_metrics.csv` con ese importe.
  El test falla si R-NEG no aparece en `rejected.csv`, si aparece con otra
  reason, o si su importe suma a `refunded_amount`.
  Verificación: `uv run python tasks.py test -k test_negative_amount_rejected` verde.

- [x] 2.7 Test (D11 — devolución anterior al pedido): fixture mínimo (no hay
  caso real en `data/inbox/`). Pedido con `created_at = 2026-09-03`, refund
  `R-EARLY` con `refunded_at = 2026-09-02T10:00:00Z` (un día antes).
  - `rejected.csv` contiene R-EARLY con `reason = 'refund before order: <id>'`.
  - No aparece ninguna fila en `daily_customer_metrics.csv` con ese importe.
  El test falla si R-EARLY no aparece en `rejected.csv`, si aparece con otra
  reason, o si su importe suma a `refunded_amount`.
  Verificación: `uv run python tasks.py test -k test_refund_before_order_rejected` verde.

- [x] 2.8 Test (D12 — devolución con fecha futura): fixture mínimo (no hay
  caso real en `data/inbox/`). Un inbox de un solo día (`2026-09-01`) con un
  pedido confirmado. La fecha de proceso es `2026-09-01` (MAX created_at).
  Refund `R-FUTURE` con `refunded_at = 2026-09-02T10:00:00Z` (un día después).
  - `rejected.csv` contiene R-FUTURE con `reason = 'refund date in the future:
    <id>'`.
  - No aparece ninguna fila en `daily_customer_metrics.csv` con ese importe.
  El test falla si R-FUTURE no aparece en `rejected.csv`, si aparece con otra
  reason, o si su importe suma a `refunded_amount`.
  Verificación: `uv run python tasks.py test -k test_refund_future_date_rejected` verde.

## 3. Tabla `daily_customer_metrics`

- [x] 3.1 Crear `sql/daily_customer_metrics.sql`: agrega `stg_orders` por
  (`date(created_at)`, `customer_id`) para `orders_count`, `gross_amount` y
  `last_purchase_date`; une con `stg_refunds` agrupados por
  (`date(refunded_at)`, `customer_id`) para `refunded_amount` y
  `refunds_count`; calcula `net_amount = gross_amount - refunded_amount`.
  Incluye `country` desde `customers` (`UNKNOWN` si no existe).
  Verificación: `uv run python tasks.py test -k test_daily_customer_metrics` verde.

- [x] 3.2 Test (Atribución por fecha del evento): la devolución R-1001 corresponde
  al pedido K-10068 (`created_at 2026-09-03`) pero se realizó el
  `2026-09-04T10:15:00Z`. El `refunded_amount` debe aparecer
  en la fila `(2026-09-04, C011)`, **no** en `(2026-09-03, C011)`.
  Datos reales: `data/inbox/2026-09-04/refunds.json` y
  `data/inbox/2026-09-03/orders.csv`.
  El test falla si la implementación agrupa refunds por `created_at` del pedido
  en lugar de por `refunded_at` de la devolución.
  Verificación: `uv run python tasks.py test -k test_refund_date_attribution` verde.

- [x] 3.3 Test (varias devoluciones sobre el mismo pedido + no multiplicación por
  join): K-10068 (C011, 89.90 EUR, `2026-09-03`) tiene dos devoluciones válidas:
  R-1001 (20.00 EUR, `2026-09-04`) y R-1007 (15.50 EUR, `2026-09-06`).
  - `(2026-09-03, C011)`: `orders_count=1`, `gross_amount=89.90`,
    `refunded_amount=0.00`, `refunds_count=0` (el pedido no tiene refunds ese día).
  - `(2026-09-04, C011)`: `refunded_amount=20.00`, `refunds_count=1`.
  - `(2026-09-06, C011)`: `refunded_amount` incluye 15.50 EUR de R-1007.
  El test falla si el join entre orders y refunds multiplica filas haciendo que
  `orders_count > 1` o `gross_amount > 89.90` en la fila del 2026-09-03.
  Datos reales: `data/inbox/2026-09-03/orders.csv`,
  `data/inbox/2026-09-04/refunds.json`, `data/inbox/2026-09-06/refunds.json`.
  Verificación: `uv run python tasks.py test -k test_multi_refunds_no_join_multiplication` verde.

- [x] 3.4 Test (deduplicación de pedidos entre carpetas de día distintas):
  K-10059 aparece en `2026-09-01/orders.csv` dos veces (duplicado exacto dentro
  del mismo día). K-10060 aparece en `2026-09-02/orders.csv` y en
  `2026-09-03/orders.csv` (mismo `order_id`, mismos datos, duplicado cross-day).
  - Para K-10059 (`C009`, 45.90 EUR): `orders_count=1`, `gross_amount=45.90` en
    la fila `(2026-09-01, C009)`.
  - Para K-10060 (`C021`, 67.25 GBP → 78.68 EUR): `orders_count=1`,
    `gross_amount=78.68` en la fila `(2026-09-02, C021)` (fecha del `created_at`).
  El test falla si el pipeline cuenta K-10060 dos veces (`gross_amount=157.36`).
  Datos reales: `data/inbox/2026-09-01/orders.csv`,
  `data/inbox/2026-09-02/orders.csv`, `data/inbox/2026-09-03/orders.csv`.
  Verificación: `uv run python tasks.py test -k test_cross_day_order_dedup` verde.

- [x] 3.5 Test (solo `status=confirmed`): K-10149 (`C014`, 75.00 EUR,
  `created_at 2026-09-04`) tiene `status=cancelled` en
  `data/inbox/2026-09-05/orders.csv`. Ese pedido NO debe contribuir a
  `orders_count` ni a `gross_amount`. Si la fila `(2026-09-04, C014)` existe,
  sus valores reflejan únicamente pedidos confirmados.
  El test falla si la implementación no filtra por `status`.
  Datos reales: `data/inbox/2026-09-05/orders.csv`.
  Verificación: `uv run python tasks.py test -k test_cancelled_order_excluded` verde.

  - [x] 3.6 Test (Conversión de moneda en refunds, datos reales): R-1017
    (`order_id=K-10060`, `2026-09-04T13:20:00Z`) tiene `amount=33.62` y
    `currency=GBP` (rate 1.17 → 39.34 EUR). R-1004 (`order_id=K-10148`,
    `2026-09-05T09:30:00Z`) tiene `amount=60.00` y `currency=USD` (rate 0.92 →
    55.20 EUR). Ambos deben aparecer convertidos en `daily_customer_metrics` en
    sus respectivas filas de día y cliente.
    El test falla si se usa el `amount` crudo sin conversión.
    Datos reales: `data/inbox/2026-09-04/refunds.json`,
    `data/inbox/2026-09-05/refunds.json`, `data/reference/fx_rates.csv`.
    Verificación: `uv run python tasks.py test -k test_refund_currency_conversion` verde.

- [x] 3.7 Test (`country=UNKNOWN` para cliente sin registro en `customers.csv`):
  fixture mínimo: un pedido confirmado de un `customer_id` que no existe en ningún
  `customers.csv` del inbox. La fila resultante debe  tener `country=UNKNOWN`.
  **Fixture:** no hay caso real en `data/inbox/`; el test construye un inbox
  temporal con `write_day` (helper existente en `tests/test_pipeline.py`).
  El test falla si la implementación omite la fila o la deja con `country=NULL`.
  Verificación: `uv run python tasks.py test -k test_unknown_country` verde.

- [x] 3.8 Test (`last_purchase_date` global, no del día): fixture mínimo con
  un cliente que tiene un pedido el día A y una devolución el día B > A sin
  pedidos en B. La fila `(B, cliente)` debe tener `last_purchase_date = A`.
  **Fixture:** el test construye un inbox temporal con `write_day` (no se usa
  el inbox real porque todos los candidatos tienen también pedidos ese día).
  El test falla si la implementación usa `MAX(DATE(created_at))` solo sobre los
  pedidos del día B → la fila devuelve `last_purchase_date = NULL`.
  Verificación: `uv run python tasks.py test -k test_last_purchase_date_global` verde.

- [x] 3.9 Test (redondeo a 2 decimales, coherencia `net = gross − refunded`):
  usa datos reales: K-10060 (C021, GBP 67.25 × 1.17 → 78.68 EUR) y la
  devolución R-1017 (GBP 33.62 × 1.17 → 39.34 EUR). En la fila `(2026-09-04, C021)`
  del CSV: `gross_amount = 78.68`, `refunded_amount = 39.34`, `net_amount = 39.34`,
  y `gross_amount − refunded_amount = net_amount` exacto (sin desviación por p. flotante).
  Datos reales: `data/inbox/2026-09-02/orders.csv`,
  `data/inbox/2026-09-04/refunds.json`, `data/reference/fx_rates.csv`.
  El test falla si los importes tienen más de 2 decimales o si
  `net_amount ≠ gross_amount − refunded_amount` (en aritmética decimal de 2dp).
  Verificación: `uv run python tasks.py test -k test_rounding_consistency` verde.

- [x] 3.10 Test (`net_amount` negativo aceptado): comportamiento
  documentado: cuando un cliente tiene una devolución un día en que no compró
  nada, la fila tiene `orders_count=0`, `gross_amount=0.00` y
  `net_amount = -refunded_amount` (negativo). Esto NO es un error.
  **Datos reales:** R-1027 (C030, 72.62 EUR, `refunded_at=2026-09-06`);
  C030 no tiene ningún pedido confirmado el 2026-09-06 (sus pedidos caen en
  los días 01, 04 y 05). El pedido asociado K-10083 es del 2026-09-04.
  La fila esperada en `daily_customer_metrics.csv`:
  `metric_date=2026-09-06, customer_id=C030, orders_count=0,
  gross_amount=0.00, refunded_amount=72.62, net_amount=-72.62, refunds_count=1`.
  Datos reales: `data/inbox/2026-09-06/refunds.json`,
  `data/inbox/2026-09-04/orders.csv`.
  El test falla si la implementación omite la fila, pone `net_amount=0`, o
  recorta `net_amount` a un mínimo de 0 (clamp).
  Verificación: `uv run python tasks.py test -k test_negative_net_amount` verde.

## 4. Exportación de los tres ficheros nuevos

- [x] 4.1 Añadir en `kivora/pipeline.py` la exportación de `daily_customer_metrics`
  a CSV, `rejected` a CSV y `quality_report` a JSON.
  Scripts a ejecutar (en orden tras los existentes):
  `staging_refunds.sql`, `daily_customer_metrics.sql`, `rejected.sql`,
  `quality_report.sql` (o equivalentes según la organización elegida).
  Verificación: `uv run python -m kivora` produce los tres ficheros en `output/`;
  `uv run python tasks.py check` no reporta errores.

- [x] 4.2 Crear `sql/rejected.sql`: selecciona de `stg_rejected` y exporta con
  columnas `source`, `record_id`, `reason`. Si no hay rechazos, produce solo
  cabecera.
  Verificación: `rejected.csv` existe siempre tras la ejecución; con inbox
  completo contiene al menos la fila de `R-1003`.

- [x] 4.3 Test (formato de salida, fechas e importes): con inbox completo,
  verifica que `daily_customer_metrics.csv` cumple:
  (a) `metric_date` y `last_purchase_date` siguen exactamente el patrón
  `YYYY-MM-DD` (p.ej. `2026-09-04`, no `2026-9-4` ni timestamp);
  (b) `gross_amount`, `refunded_amount` y `net_amount` usan punto decimal y
  exactamente 2 decimales (p.ej. `49.04`, no `49,04` ni `49.040`).
  Datos reales: fila `(2026-09-04, C011)` con `gross_amount=49.04` como ancla.
  El test falla si la exportación a CSV usa coma decimal, trunca decimales o
  deja fechas sin cero de relleno.
  Verificación: `uv run python tasks.py test -k test_output_format` verde.

- [x] 4.4 Test (`rejected.csv` con solo cabecera cuando no hay rechazos): fixture
  mínimo con un inbox sin ningún pedido ni devolución rechazable (todos con
  monedas conocidas, `amount` numérico, y todos los `order_id` de devoluciones
  existen). El fichero `rejected.csv` debe existir y contener exactamente una
  línea: la cabecera `source,record_id,reason`.
  El test falla si el fichero no existe o contiene filas de datos.
  Verificación: `uv run python tasks.py test -k test_rejected_header_only` verde.

## 5. Informe de calidad

- [x] 5.1 Crear `sql/quality_report.sql` (o lógica Python): calcula los dos
  controles obligatorios:
  1. `net_equals_gross_minus_refunded`: para cada fila de
     `daily_customer_metrics`, `|net - (gross - refunded)| ≤ 0.01`.
  2. `refunded_not_exceeds_gross`: `SUM(refunded_amount) ≤ SUM(gross_amount)`
     por `customer_id` sobre todos los días.
  Escribe `quality_report.json` con la estructura especificada.
  Verificación: `uv run python tasks.py test -k test_quality_report` verde;
  con inbox limpio ambos checks tienen `passed=true`.

- [x] 5.2 Test: control `refunded_not_exceeds_gross` falla con un cliente cuyo
  total devuelto supera el total comprado en los datos de prueba.
  Verificación: `uv run python tasks.py test -k test_quality_report_fail` verde.

- [x] 5.3 Test (D9 — `refunded_not_exceeds_order`, datos reales): ejecuta el
  pipeline sobre `data/inbox/` completo y verifica que `quality_report.json`:
  - contiene el check `refunded_not_exceeds_order` con `passed=false` y
    `failed_records=1`, correspondiente a K-10148 (C022, 100.00 USD × 0.92 =
    92.00 EUR de pedido; R-1004 55.20 EUR + R-1009 46.00 EUR = 101.20 EUR
    devueltos > 92.00 EUR).
  - el check `refunded_not_exceeds_gross` sigue con `passed=true` (C022 tiene
    466.95 EUR gross vs 126.02 EUR refunded en total).
  Datos reales: `data/inbox/2026-09-04/orders.csv`,
  `data/inbox/2026-09-05/refunds.json`, `data/inbox/2026-09-07/refunds.json`,
  `data/reference/fx_rates.csv`.
  El test falla si K-10148 no aparece como infractor en `refunded_not_exceeds_order`,
  si `failed_records ≠ 1`, o si `refunded_not_exceeds_gross` pasa a `passed=false`.
  Verificación: `uv run python tasks.py test -k test_quality_refund_exceeds_order` verde.

## 6. Tests de integración y oráculo

- [x] 6.1 Añadir tarea `acceptance` en `tasks.py` que ejecute el pipeline sobre
  `data/inbox/` y compruebe los escenarios concretos de la spec:
  fila de C011 en 2026-09-04, R-1003 en `rejected.csv`, dos checks en
  `quality_report.json` con `passed=true`, R-1006 deduplicado, idempotencia.
  Sale con código 0 solo si todos los escenarios pasan.
  Verificación: `uv run python tasks.py acceptance` → código 0.

- [x] 6.2 Test (idempotencia, pytest): fixture con inbox mínimo que incluya al
  menos un pedido y una devolución válidos. Ejecuta el pipeline dos veces sobre
  el mismo inbox en el mismo `tmp_path`. Compara los tres ficheros de salida
  (`daily_customer_metrics.csv`, `rejected.csv`, `quality_report.json`) byte a
  byte entre la primera y la segunda ejecución.
  El test falla si la segunda ejecución añade filas extra (p.ej. por no vaciar
  tablas temporales) o modifica contenido existente.
  Nota: la tarea 6.1 (`acceptance`) ya verifica idempotencia sobre el inbox real;
  este test lo cubre en pytest para detectar regresiones en CI.
  Verificación: `uv run python tasks.py test -k test_pipeline_idempotent` verde.

- [x] 6.3 Ejecutar suite completa de tests y oráculo.
  Verificación: `uv run python tasks.py test` verde y
  `uv run python tasks.py acceptance` → código 0.

## Workflow follow-up

- Revisar el borrador del plan y hacer commit de la versión revisada con
  sección "Revisión del plan".
- Archivar el change con `openspec archive add-customer-metrics` antes del
  tag `phase-4`.