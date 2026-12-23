# Proposal

## Why

Desde el 8 de septiembre de 2026 la tienda publica `refunds.json` en un formato
nuevo: el campo `amount` pasa a llamarse `refund_amount` y aparece un campo
`reason` (texto, puede ser `null`). El pipeline lee la clave `amount` de forma
directa (`kivora/ingest.py`), así que **hoy aborta con `KeyError: 'amount'`** en
el primer registro del día 08 y **no genera ninguna salida** —ni siquiera
`daily_sales.csv` ni `top_customers.csv`, que no dependen de devoluciones—.
Finanzas y Dirección Comercial se quedan sin cifras. Ambos formatos conviven en
el inbox (días 04–07 antiguos, 08–10 nuevos), que es inmutable, de modo que el
pipeline debe aceptar los dos.

## What Changes

- La ingesta de `refunds.json` SHALL aceptar tanto el campo antiguo `amount`
  como el nuevo `refund_amount`, normalizándolos a un único importe. El resto
  del pipeline (SQL y exportación) no cambia porque el importe se sigue
  almacenando en la misma columna interna.
- El nuevo campo `reason` SHALL ignorarse: no entra en ninguna métrica
  (`daily_customer_metrics`, `daily_sales`, `top_customers`) ni en los contratos
  de salida. Se documenta como campo presente pero no usado.
- Se actualiza el requisito de spec "Ingesta de devoluciones" para describir los
  dos formatos de entrada admitidos.
- Se amplía la cobertura de tests para ejercitar el formato nuevo (hoy la suite
  está en falso verde: `tests/test_pipeline.py` solo procesa los días 01–07, de
  formato antiguo, por lo que no toca el código roto).
- Se actualiza la documentación de origen (`docs/sources.md`) para reflejar
  ambos formatos.

No es **BREAKING**: ni el contrato `docs/data-contracts/daily_sales.md` ni el
esquema de `output/` cambian. Las columnas y los valores de salida son idénticos
una vez restaurada la ejecución; los días 04–07 no varían y los 08–10 se
incorporan con la misma lógica. Se respetan las reglas invariables: `data/inbox/`
no se toca, la interfaz de ejecución no cambia y la idempotencia se mantiene.

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `customer-metrics`: el requisito "Ingesta de devoluciones" cambia para admitir
  dos formatos de `refunds.json` (`amount` y `refund_amount`) y declarar el campo
  `reason` como ignorado.

## Impact

- **Código**: `kivora/ingest.py` (`load_refunds` y el esquema de `raw_refunds`).
- **SQL**: `sql/staging_refunds.sql` y `sql/daily_customer_metrics.sql` sin
  cambios, siempre que la normalización del importe ocurra en la ingesta.
- **Tests**: `tests/test_pipeline.py` (fixtures de formato nuevo y ampliar el
  rango de días procesados en la prueba de extremo a extremo).
- **Documentación**: `docs/sources.md` (sección de `refunds.json`) y
  `openspec/specs/customer-metrics/spec.md` (vía este cambio).
- **Consumidores**: Finanzas y Dirección Comercial recuperan sus cifras; el
  contenido no cambia respecto a lo esperado.
- **Entrada inmutable**: `data/inbox/` no se modifica; el problema se resuelve en
  el pipeline.