# Spec: daily_sales (comportamiento actual)

> Esta spec documenta cómo funciona `daily_sales` **hoy**, defectos incluidos.
> No es el comportamiento deseado; es la línea base sobre la que se aplicarán los cambios de KIV-101.

## Purpose

Línea base del comportamiento **actual** de `daily_sales` (defectos incluidos):
la referencia sobre la que se aplicarán los cambios de KIV-101. No describe el
comportamiento deseado. Las secciones posteriores detallan fuentes, cada punto
del comportamiento, los defectos conocidos (B1–B4) y los tests existentes.

## Requirements

### Requirement: Composición actual de `daily_sales`

`daily_sales` SHALL producir `output/daily_sales.csv` con una fila por
combinación de día y país y las columnas `sales_date`, `country`,
`orders_count` y `gross_amount`, incluyendo solo pedidos con `status` distinto
de `cancelled` y con al menos un pago `captured`, y contando cada pedido una
vez. El comportamiento actual arrastra los defectos B1–B4 (detallados abajo):
fecha en UTC, `gross_amount` sin convertir a EUR y `country` vacío.

#### Scenario: Salida actual sobre los días 1–3 de `data/inbox/`

- **WHEN** se ejecuta el pipeline sobre `data/inbox/` para los días
  `2026-09-01`, `2026-09-02` y `2026-09-03`
- **THEN** el `gross_amount` agregado es **7840.72** (moneda sin convertir), no
  **7905.15** (el valor en EUR)
- **AND** las filas de clientes sin país salen con `country` vacío, p. ej.
  `2026-09-01,,3,314.95`

## Qué produce

`output/daily_sales.csv` — una fila por combinación de día y país, con el número de pedidos y el importe bruto agregado.

Columnas: `sales_date`, `country`, `orders_count`, `gross_amount`

## Fuentes

| Fichero | Tabla staging | Contenido |
|---|---|---|
| `data/inbox/*/orders.csv` | `stg_orders` | Pedidos con estado, moneda e importe |
| `data/inbox/*/customers.csv` | `stg_customers` | País del cliente |
| `data/inbox/*/payments.csv` | `stg_payments` | Pagos con estado |
| `data/reference/fx_rates.csv` | `ref_fx_rates` | Tipos de cambio a EUR |

## Comportamiento actual

### Qué se incluye

- Solo pedidos con `status != 'cancelled'` que tengan al menos un pago con `status = 'captured'`.
- Cada pedido se cuenta una vez (`COUNT(DISTINCT o.order_id)`).

### Deduplicación (`sql/staging.sql:6`)

`stg_orders` se construye con `SELECT DISTINCT *` sobre `raw_orders`. Esto elimina filas completamente idénticas, pero si un mismo `order_id` aparece con distintos valores (p. ej., un pedido modificado), **ambas versiones quedan en staging**. No hay lógica de "última versión por `updated_at`".

### Fecha de venta (`sql/staging.sql:14`)

```sql
substr(created_at, 1, 10) AS order_date
```

Se extrae la fecha directamente del timestamp UTC. **No se convierte a la zona horaria `Europe/Madrid`**. Órdenes creadas entre las 22:00 y las 23:59 UTC en verano (UTC+2) quedan asignadas al día UTC, que puede ser distinto del día Madrid.

### Importe bruto (`sql/daily_sales.sql:10`)

```sql
ROUND(SUM(o.total_amount), 2) AS gross_amount
```

Se suma `total_amount` en la **moneda original** del pedido. No hay join con `ref_fx_rates`. Los pedidos pueden estar en EUR, GBP o USD; el resultado mezcla monedas sin convertir.

Evidencia con los datos de `data/inbox/` (días 1-3):
- Esperado en EUR: **7905.15**
- Producido por el pipeline actual: **7840.72**

### País (`sql/daily_sales.sql:8`)

```sql
c.country
```

Sin `COALESCE`. Si el cliente no tiene país informado, la columna queda **vacía** en el CSV. El contrato exige `'UNKNOWN'`.

Evidencia en `output/daily_sales.csv`:
```
2026-09-01,,3,314.95
2026-09-02,,1,173.58
2026-09-03,,1,81.25
```

## Defectos conocidos (a corregir en KIV-101)

| ID | Fichero | Línea | Descripción |
|---|---|---|---|
| B1 | `sql/staging.sql` | 14 | Fecha en UTC, no en `Europe/Madrid` |
| B2 | `sql/daily_sales.sql` | 10 | `gross_amount` sin conversión a EUR |
| B3 | `sql/daily_sales.sql` | 8 | `country` vacío en lugar de `'UNKNOWN'` |
| B4 | `sql/staging.sql` | 6 | `SELECT DISTINCT` no garantiza última versión del pedido |

## Tests existentes y sus límites

| Test | Archivo:línea | Qué verifica | Qué no verifica |
|---|---|---|---|
| `test_pipeline_generates_daily_sales` | `tests/test_pipeline.py:41` | El CSV existe y tiene filas | Nada de contenido |
| `test_sales_dates_are_iso` | `tests/test_pipeline.py:47` | Formato `YYYY-MM-DD` | Que la fecha sea correcta en Madrid |
| `test_exact_duplicate_orders_counted_once` | `tests/test_pipeline.py:53` | Filas idénticas no duplicadas | Versiones distintas del mismo pedido |
| `test_gross_matches_source_total` | `tests/test_pipeline.py:66` | Suma CSV == suma fuente | Pasa porque ambos lados no convierten a EUR; fallaría si se corrige el pipeline |
