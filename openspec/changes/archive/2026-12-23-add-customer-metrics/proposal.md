# Proposal

## Why

Finanzas necesita supervisar devoluciones cliente a cliente para cuadrar con
contabilidad. Hoy el pipeline no ingesta `refunds.json` ni produce ninguna
tabla por cliente, así que no es posible auditar importe neto, número de
devoluciones ni calidad de los datos de retorno.

## What Changes

- Se ingesta `refunds.json` de cada día de `data/inbox/` (fichero opcional:
  los días sin devoluciones no lo traen).
- Se añade la tabla `daily_customer_metrics` (CSV) con métricas por cliente y
  día: pedidos, importe bruto, devuelto y neto en EUR, número de devoluciones
  y fecha de última compra.
- Se añade `rejected.csv`: un registro por cada pedido o devolución que no
  pudo procesarse, con el motivo.
- Se añade `quality_report.json`: resultado de al menos dos controles de
  calidad (neto = bruto − devuelto; devuelto ≤ bruto).
- Las tablas existentes `daily_sales` y `top_customers` no cambian.

## Capabilities

### New Capabilities

- `customer-metrics`: Cálculo diario de métricas de compra y devolución por
  cliente, con rechazo de registros inválidos e informe de calidad.

### Modified Capabilities

_(ninguna: `daily_sales` y `top_customers` no cambian en requisitos ni
esquema)_

## Impact

- **`kivora/ingest.py`**: añadir carga de `refunds.json` a SQLite
  (`raw_refunds`).
- **`sql/`**: nuevos scripts para `staging_refunds`, `daily_customer_metrics`,
  `rejected` y `quality_report`.
- **`kivora/pipeline.py`**: ejecutar los nuevos scripts y exportar los tres
  nuevos ficheros.
- **`tests/`**: nuevos tests de integración para los casos listados en la
  especificación.
- **Sin cambios en la interfaz de ejecución** (`uv run python -m kivora ...`).
- **Sin nuevas dependencias** (solo biblioteca estándar + SQLite).