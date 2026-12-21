# Tasks

## 1. Ingesta de devoluciones

- [ ] 1.1 Añadir en `kivora/ingest.py` la función `load_refunds(conn, inbox)`
  que lee `refunds.json` de cada subcarpeta de inbox, deduplica por `refund_id`
  (primera ocurrencia por orden de carpeta) e inserta en `raw_refunds`
  (`refund_id`, `order_id`, `refunded_at`, `amount`, `currency`, `_day`).
  Verificación: `uv run python tasks.py test -k test_load_refunds` pasa en verde.

- [ ] 1.2 Llamar a `load_refunds` desde `kivora/pipeline.py` tras `load_inbox`.
  Verificación: `uv run python -m kivora` termina con código 0 sin errores en
  consola; `warehouse.db` contiene la tabla `raw_refunds` con al menos 31 filas
  (32 registros − 1 duplicado de R-1006).

- [ ] 1.3 Test: día sin `refunds.json` no produce error ni filas para ese día
  en `raw_refunds`.
  Verificación: `uv run python tasks.py test -k test_missing_refunds_file` verde.

## 2. Staging y rechazo

- [ ] 2.1 Crear `sql/staging_refunds.sql`: construye `stg_refunds` a partir de
  `raw_refunds` convirtiendo `amount` a EUR con `ref_fx_rates`. Los registros
  con moneda no encontrada van a `stg_rejected` (`source='refunds'`,
  `record_id=refund_id`, `reason='currency not found: <XYZ>'`).
  Verificación: `uv run python tasks.py test -k test_staging_refunds` verde.

- [ ] 2.2 Ampliar `sql/staging.sql` (o crear script separado): añadir
  `stg_rejected` para los pedidos con moneda no encontrada y para los pedidos
  con `amount` nulo o no numérico.
  Verificación: `uv run python tasks.py test -k test_staging_rejected` verde.

- [ ] 2.3 Añadir a `sql/staging_refunds.sql` (o script separado): las
  devoluciones cuyo `order_id` no existe en `stg_orders` van a `stg_rejected`
  con `reason='order not found: <id>'`.
  Verificación: con inbox completo, `stg_rejected` contiene exactamente una fila
  para `R-1003` con `reason='order not found: K-19999'`.

- [ ] 2.4 Tests: rechazo por `order_id` inexistente, rechazo por moneda
  desconocida, rechazo por `amount` nulo.
  Verificación: `uv run python tasks.py test -k test_rejected` pasa con 3 casos.

## 3. Tabla `daily_customer_metrics`

- [ ] 3.1 Crear `sql/daily_customer_metrics.sql`: agrega `stg_orders` por
  (`date(created_at)`, `customer_id`) para `orders_count`, `gross_amount` y
  `last_purchase_date`; une con `stg_refunds` agrupados por
  (`date(refunded_at)`, `customer_id`) para `refunded_amount` y
  `refunds_count`; calcula `net_amount = gross_amount - refunded_amount`.
  Incluye `country` desde `customers` (`UNKNOWN` si no existe).
  Verificación: `uv run python tasks.py test -k test_daily_customer_metrics` verde.

- [ ] 3.2 Tests:
  - Fila correcta para C011 en 2026-09-04: `orders_count=1`, `gross_amount=49.04`,
    `refunded_amount=20.00`, `net_amount=29.04`, `refunds_count=1`.
  - Múltiples devoluciones sobre K-10068 se distribuyen en sus días (ver spec,
    scenario "Múltiples devoluciones sobre el mismo pedido").
  - `net_amount` negativo cuando devoluciones superan compras ese día.
  - `country=UNKNOWN` para cliente sin registro.
  - Sin duplicados de `(metric_date, customer_id)` tras el join.
  Verificación: `uv run python tasks.py test -k test_customer_metrics_cases` verde.

## 4. Exportación de los tres ficheros nuevos

- [ ] 4.1 Añadir en `kivora/pipeline.py` la exportación de `daily_customer_metrics`
  a CSV, `rejected` a CSV y `quality_report` a JSON.
  Scripts a ejecutar (en orden tras los existentes):
  `staging_refunds.sql`, `daily_customer_metrics.sql`, `rejected.sql`,
  `quality_report.sql` (o equivalentes según la organización elegida).
  Verificación: `uv run python -m kivora` produce los tres ficheros en `output/`;
  `uv run python tasks.py check` no reporta errores.

- [ ] 4.2 Crear `sql/rejected.sql`: selecciona de `stg_rejected` y exporta con
  columnas `source`, `record_id`, `reason`. Si no hay rechazos, produce solo
  cabecera.
  Verificación: `rejected.csv` existe siempre tras la ejecución; con inbox
  completo contiene al menos la fila de `R-1003`.

## 5. Informe de calidad

- [ ] 5.1 Crear `sql/quality_report.sql` (o lógica Python): calcula los dos
  controles obligatorios:
  1. `net_equals_gross_minus_refunded` — para cada fila de
     `daily_customer_metrics`, `|net - (gross - refunded)| ≤ 0.01`.
  2. `refunded_not_exceeds_gross` — `SUM(refunded_amount) ≤ SUM(gross_amount)`
     por `customer_id` sobre todos los días.
  Escribe `quality_report.json` con la estructura especificada.
  Verificación: `uv run python tasks.py test -k test_quality_report` verde;
  con inbox limpio ambos checks tienen `passed=true`.

- [ ] 5.2 Test: control `refunded_not_exceeds_gross` falla con un cliente cuyo
  total devuelto supera el total comprado en los datos de prueba.
  Verificación: `uv run python tasks.py test -k test_quality_report_fail` verde.

## 6. Tests de integración y oráculo

- [ ] 6.1 Añadir tarea `acceptance` en `tasks.py` que ejecute el pipeline sobre
  `data/inbox/` y compruebe los escenarios concretos de la spec:
  fila de C011 en 2026-09-04, R-1003 en `rejected.csv`, dos checks en
  `quality_report.json` con `passed=true`.
  Sale con código 0 solo si todos los escenarios pasan.
  Verificación: `uv run python tasks.py acceptance` → código 0.

- [ ] 6.2 Ejecutar suite completa de tests y oráculo.
  Verificación: `uv run python tasks.py test` verde y
  `uv run python tasks.py acceptance` → código 0.

## Workflow follow-up

- Revisar el borrador del plan y hacer commit de la versión revisada con
  sección "Revisión del plan".
- Archivar el change con `openspec archive add-customer-metrics` antes del
  tag `phase-4`.