# Revisión de código — Fase 6

Revisión del trabajo completo del pipeline Kivora (`kivora/`, `sql/`, `tests/`)
realizada por un revisor independiente de la sesión que escribió el código.

- **Revisor:** subagente de revisión independiente (equivalente a `/code-review`),
  lanzado el 2026-12-23. Cada hallazgo se verificó después contra el código real
  antes de registrarlo aquí.
- **Contrato de referencia:** `docs/data-contracts/daily_sales.md`.

## Hallazgos

| # | Hallazgo | Ubicación | Encontrado por | Gravedad | Decisión | Motivo |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `daily_sales.gross_amount` suma `total_amount` crudo (EUR+GBP+USD) sin aplicar `rate_to_eur`; viola el contrato que exige EUR. | `sql/daily_sales.sql:10` | Revisor independiente (verificado) | Alta | Aceptado | Incumple el contrato (`daily_sales.md:18,31-33`). `daily_customer_metrics.sql` ya convierte, lo que confirma la incoherencia. |
| 2 | `top_customers` también suma sin convertir a EUR; el ranking del top 10 opera sobre monedas mezcladas. | `sql/top_customers.sql:8,15` | Revisor independiente (verificado) | Alta | Aceptado | El orden del top 10 queda incorrecto al comparar importes en monedas distintas. |
| 3 | `sales_date` sale de `substr(created_at,1,10)` (fecha UTC), no de `Europe/Madrid`. Un pedido nocturno UTC cae en el día equivocado. | `sql/staging.sql:17`; usado por `daily_sales.sql:7` | Revisor independiente (verificado) | Alta | Aceptado | El contrato (`daily_sales.md:15`) exige día natural en hora peninsular. `tzdata` está declarado como dependencia pero no se usa. |
| 4 | `daily_sales` usa `INNER JOIN stg_customers`, descartando ventas sin cliente conocido en vez de asignar `country='UNKNOWN'`. | `sql/daily_sales.sql:15-16` | Revisor independiente (verificado) | Alta | Aceptado | El contrato (`daily_sales.md:16`) exige `UNKNOWN`. `daily_customer_metrics.sql` ya lo hace con `LEFT JOIN` + `COALESCE`. |
| 5 | `test_gross_matches_source_total` calcula `expected` sumando `total_amount` sin FX, consagrando el bug #1 en lugar de proteger el contrato. | `tests/test_pipeline.py:81` | Revisor independiente (verificado) | Alta | Aceptado | Un test debe fallar con el código roto; este pasa precisamente porque el pipeline tampoco convierte. Hay que recalcular `expected` con `rate_to_eur` y añadir tests de zona horaria y de `UNKNOWN`. |
| 6 | Pedidos con moneda desconocida o importe nulo se marcan en `stg_rejected` pero siguen en `stg_orders`, por lo que aún se cuentan en `daily_sales`/`top_customers`. | `sql/staging.sql:23-37` | Revisor independiente (verificado) | Media | Aceptado | El contrato (`daily_sales.md:34-35`) dice que no se usan. Hay que excluirlos de las dos salidas (o de `stg_orders`). |
| 7 | `stg_customers` no deduplica por `customer_id`; si un cliente aparece en varios días con algún campo distinto, el `JOIN` de `daily_sales` multiplica sus ventas. | `sql/staging.sql:40-46` | Revisor independiente (verificado) | Baja | Aceptado | Riesgo de doble conteo. `daily_customer_metrics.sql` ya deduplica; conviene unificar el criterio. |
| 8 | Las columnas monetarias de `daily_customer_metrics` se almacenan como TEXTO (`printf('%.2f',...)`) y luego se agregan con `SUM`/`ABS`/comparaciones. | `sql/daily_customer_metrics.sql` | Revisor independiente | Baja | Rechazado | Funciona por coerción de SQLite y no afecta a las salidas contractuales. El formato a 2 decimales debería hacerse al exportar, pero se deja como mejora futura fuera del alcance de esta entrega. |
| 9 | `export_table` interpola el nombre de tabla en el SQL (`f"SELECT * FROM {table}"`). | `kivora/pipeline.py:25` | Revisor independiente | Baja | Rechazado | Los nombres vienen de una constante fija (`EXPORTS`); no hay entrada externa ni riesgo real de inyección. |
| 10 | `daily_sales`/`top_customers` unían con `stg_payments`, duplicando pedidos con más de un pago `captured` (3 casos reales) en `orders_count` y `gross_amount`. | `sql/daily_sales.sql`, `sql/top_customers.sql` | Autor, al implementar 1-7 | Media | Aceptado | El contrato (`daily_sales.md:27`) dice que cada venta cuenta una sola vez. Resuelto sustituyendo el `JOIN` por `EXISTS (... status='captured')`. |
| 11 | `daily_customer_metrics` calcula `metric_date` y `last_purchase_date` con `DATE(created_at)`/`DATE(refunded_at)` (fecha UTC), igual que el bug 3 de `daily_sales`, en lugar de `Europe/Madrid`. | `sql/daily_customer_metrics.sql:8,13,19,26,30,36,47,52` | Autor, al implementar 1-7 | Media | Aceptado | KIV-101 no especifica zona horaria, pero se unifica con el "día" peninsular de `daily_sales` por coherencia. Resuelto reutilizando `madrid_date` en los seis puntos; nuevo test `test_metric_date_uses_madrid_timezone` y tests de KIV-101 siguen en verde. |
| 12 | `daily_customer_metrics` dejaba el `country` vacío (`''`) de los clientes no informados (4 casos reales) en vez de `UNKNOWN`, mientras `daily_sales` sí los mapea. | `sql/daily_customer_metrics.sql:55` | Autor, al implementar 11 | Baja | Aceptado | Mismo criterio que el hallazgo 4. Unificado con `MIN(NULLIF(country, ''))` + `COALESCE(..., 'UNKNOWN')`; nuevo test `test_metrics_empty_country_is_unknown`. |

## Resumen

### Dónde estaba el problema

El fallo grave estaba en las dos salidas contractuales que venían del esqueleto
inicial y nunca se habían vuelto a tocar: `daily_sales` y `top_customers` no
cumplían el contrato (sin conversión a EUR, fecha en UTC en lugar de
`Europe/Madrid`, país faltante descartado en vez de `UNKNOWN`, pedidos rechazados
que seguían sumando y doble conteo de pedidos con varios pagos). Además, el único
test que podía protegerlo (`test_gross_matches_source_total`) validaba el
comportamiento incorrecto, por lo que la suite en verde daba falsa confianza.

La rama de refunds y `daily_customer_metrics` (tickets KIV-101/102) estaba
sólida: ya convertía a EUR correctamente y estaba bien cubierta por tests. Es
importante subrayar que **los bugs de `daily_sales`/`top_customers` no afectaban
a `daily_customer_metrics.csv`**: las tres salidas son ramas independientes que
parten de `staging.sql`; ninguna lee a las otras como fuente. Sus importes eran
correctos desde el principio.

### Qué se ha aplicado (12 hallazgos, 10 aceptados)

Salidas `daily_sales` y `top_customers`:

- Conversión a EUR con `rate_to_eur` (1, 2).
- `sales_date` en `Europe/Madrid` mediante la función SQLite `madrid_date`, sobre
  `staging.sql` (3).
- `country` no informado (NULL o cadena vacía) → `UNKNOWN`, con cliente
  deduplicado por `LEFT JOIN` (4, 7).
- Pedidos rechazados (moneda no convertible / importe nulo) excluidos (6).
- Cada venta cuenta una sola vez pese a varios pagos `captured`, usando `EXISTS`
  en vez de `JOIN stg_payments` (10, detectado al implementar).

Salida `daily_customer_metrics` (mejoras de coherencia, no arrastres de lo
anterior):

- `metric_date` y `last_purchase_date` en `Europe/Madrid` con `madrid_date` (11).
- `country` vacío → `UNKNOWN`, unificando el criterio del hallazgo 4 (12).

Tests (5):

- `test_gross_matches_source_total` recalculado aplicando FX y exclusiones.
- Nuevos tests de zona horaria, `UNKNOWN`, conversión EUR y moneda no convertible
  en `daily_sales`, más zona horaria y `UNKNOWN` en `daily_customer_metrics`.

### Rechazados

- **8** (columnas monetarias como texto en `daily_customer_metrics`) y
- **9** (interpolación del nombre de tabla en `export_table`): fuera del alcance y sin
  impacto en las salidas contractuales. Motivo en la tabla.

### Verificación

`uv run python tasks.py test` → **40 pasan**; `check` sin errores; salida
idempotente entre ejecuciones.
