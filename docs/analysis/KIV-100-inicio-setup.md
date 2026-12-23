# Análisis del pipeline Kivora · Fase 1

## 1. Qué hace el pipeline, paso a paso

### Entrada

- `data/inbox/YYYY-MM-DD/` — carpetas diarias con `orders.csv`, `customers.csv` y `payments.csv`. Contienen los registros nuevos o modificados del día, no una foto completa. No se modifican nunca.
- `data/reference/fx_rates.csv` — tipos de cambio fijos a EUR.

### Pasos

| Paso | Responsable | Qué hace |
|---|---|---|
| 1. Arranque | `kivora/__main__.py:16-28` | Parsea `--inbox`, `--reference`, `--out` y llama a `pipeline.run()` |
| 2. Base de datos | `kivora/pipeline.py:28-29` | Crea una base de datos SQLite en memoria (`:memory:`) |
| 3. Ingesta raw | `kivora/ingest.py:19-34` | Itera todas las carpetas de inbox en orden, carga cada CSV en `raw_orders`, `raw_customers` y `raw_payments` como texto puro (todo VARCHAR). Añade columna `_day`. |
| 4. Carga de referencia | `kivora/ingest.py:37-42` | Carga `fx_rates.csv` en `ref_fx_rates` |
| 5. Staging | `sql/staging.sql` | Deduplica con `SELECT DISTINCT` y castea tipos: `stg_orders` (con `order_date = substr(created_at,1,10)`), `stg_customers`, `stg_payments` |
| 6. `daily_sales` | `sql/daily_sales.sql` | JOIN entre `stg_orders`, `stg_payments` (solo `captured`) y `stg_customers`; filtra cancelados; agrupa por `order_date` y `country` |
| 7. `top_customers` | `sql/top_customers.sql` | Misma lógica; agrupa por `customer_id`, devuelve top 10 |
| 8. Exportación | `kivora/pipeline.py:17-23` | Escribe `output/daily_sales.csv` y `output/top_customers.csv` |

### Verificación

```
$ uv run python tasks.py run
Días procesados: 3 (2026-09-01 .. 2026-09-03)
Pedidos en staging: 68
Salida en output/: daily_sales.csv, top_customers.csv
```

---

## 2. ¿Cumple `daily_sales` su contrato?

**No.** Se incumplen cuatro requisitos del contrato (`docs/data-contracts/daily_sales.md`).

### B1 — `sales_date` no convierte a Europe/Madrid

**Contrato:** `sales_date` es el día natural en hora peninsular española (`Europe/Madrid`), a partir de `created_at` (UTC).

**Código:** `sql/staging.sql:14`
```sql
substr(created_at, 1, 10) AS order_date
```
Extrae los primeros 10 caracteres del timestamp UTC. No se aplica ninguna conversión de zona horaria.

**Impacto:** Un pedido realizado a las 23:30 UTC del 1 de septiembre (01:30 del 2 en Madrid, UTC+2 en verano) queda asignado al día 1 en lugar del día 2.

### B2 — `gross_amount` no convierte a EUR

**Contrato:** `gross_amount` en EUR usando `importe × rate_to_eur` de `fx_rates.csv`, redondeado a 2 decimales.

**Código:** `sql/daily_sales.sql:10`
```sql
ROUND(SUM(o.total_amount), 2) AS gross_amount
```
No hay ningún JOIN con `ref_fx_rates`. Se suma `total_amount` en la moneda original del pedido.

**Evidencia numérica** (verificado con script sobre `data/inbox/` y `data/reference/fx_rates.csv`):
```
Total gross_amount esperado en EUR: 7905.15
Total gross_amount en CSV (sin FX): 7840.72
```
Ejemplo — GB el 2026-09-01: CSV muestra `325.25`, esperado en EUR (GBP × 1.17) = `380.54`.

### B3 — `country` puede ser NULL en lugar de `'UNKNOWN'`

**Contrato:** Si el cliente no tiene país informado, el valor debe ser `'UNKNOWN'`.

**Código:** `sql/daily_sales.sql:8` — `c.country AS country` sin `COALESCE`.

**Evidencia en el output:**
```
2026-09-01,,3,314.95   ← country vacío
2026-09-02,,1,173.58
2026-09-03,,1,81.25
```

### B4 — Deduplicación no garantiza la última versión del pedido

**Contrato:** Usar solo la última versión de cada `order_id` (el que tenga `updated_at` más reciente).

**Código:** `sql/staging.sql:6` — `SELECT DISTINCT` sobre todas las columnas elimina filas idénticas, pero si un mismo `order_id` aparece en dos días con valores distintos (p. ej., `status` cambia de `confirmed` a `cancelled`), ambas versiones quedan en `stg_orders`. No hay `ORDER BY updated_at DESC` ni agrupación que fuerce la selección de la versión más reciente.

### Resumen de cumplimiento

| Requisito del contrato | Archivo:línea | Estado |
|---|---|---|
| Una fila por día y país | `daily_sales.sql:18` | ✓ |
| Venta = pedido no cancelado con ≥ 1 pago capturado | `daily_sales.sql:12-17` | ✓ |
| Cada venta cuenta una sola vez (filas idénticas) | `staging.sql:6` | ✓ parcial (ver B4) |
| `sales_date` en hora Europe/Madrid | `staging.sql:14` | ✗ B1 |
| `gross_amount` en EUR via fx_rates | `daily_sales.sql:10` | ✗ B2 |
| `country = 'UNKNOWN'` si no informado | `daily_sales.sql:8` | ✗ B3 |
| Idempotente | — | ✗ (consecuencia de B1, B2, B3) |

---

## 3. ¿Qué comprueban los tests? ¿Qué falta?

### Qué comprueban de verdad

| Test | Línea | Qué comprueba realmente | ¿Pasaría con código roto? |
|---|---|---|---|
| `test_pipeline_generates_daily_sales` | `tests/test_pipeline.py:41` | Que `daily_sales.csv` existe y tiene al menos una fila | Sí — no valida contenido |
| `test_sales_dates_are_iso` | `tests/test_pipeline.py:47` | Que las fechas tienen formato `YYYY-MM-DD` | Sí — no verifica zona horaria |
| `test_exact_duplicate_orders_counted_once` | `tests/test_pipeline.py:53` | Que `SELECT DISTINCT` elimina filas **idénticas** | Sí — no prueba última versión ni FX |
| `test_gross_matches_source_total` | `tests/test_pipeline.py:66` | Que la suma del CSV == suma de `total_amount` raw sin conversión | Sí — el test espera totales sin EUR; pasa porque el pipeline tampoco convierte |

El caso más grave: `test_gross_matches_source_total` valida el comportamiento incorrecto. Si el pipeline se corrigiera para convertir a EUR, este test fallaría aunque el pipeline estuviera bien.

### Qué debería comprobarse (gaps)

- Que `gross_amount` en EUR coincide con `total_amount × rate_to_eur` para pedidos en GBP y USD.
- Que un pedido creado a las 23:30 UTC aparece en el día correcto de Madrid.
- Que filas con `country` vacío generan `'UNKNOWN'`, no cadena vacía.
- Que si un mismo `order_id` aparece en dos días con `updated_at` distintos, solo cuenta la versión más reciente.
- Que un pedido con múltiples pagos capturados sigue contando como una única venta.
- Que un pedido en moneda sin tipo de cambio no se incluye en el output.
- Que el pipeline es idempotente: dos ejecuciones sobre los mismos datos producen el mismo CSV.

---

## 4. ¿Se puede fiar de la documentación?

### CLAUDE.md (heredado) — contiene una afirmación incorrecta

> "Los importes ya vienen en euros."

**Falso.** Los datos contienen pedidos en EUR, GBP y USD (`data/inbox/2026-09-01/orders.csv:2-4`). El contrato exige conversión a EUR con `fx_rates.csv`. Esta afirmación probablemente originó que la conversión (Bug B2) nunca se implementara.

El resto de los comandos es funcional pero incompleto: falta la restricción de no modificar `data/inbox/`, la interfaz fija (`python -m kivora`) y el criterio de "trabajo terminado".

### docs/data-contracts/daily_sales.md — correcto

Describe con precisión los requisitos. Es la fuente de verdad para los bugs B1–B4.

### docs/sources.md — correcto

Describe fielmente el formato de los CSV de entrada.
