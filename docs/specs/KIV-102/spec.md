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
---

# Spec Delta

## MODIFIED Requirements

### Requirement: Ingesta de devoluciones

El pipeline SHALL leer `refunds.json` de cada subcarpeta de `--inbox` que
contenga ese fichero. Los días sin devoluciones no traen el fichero; su
ausencia no es un error.

Cada elemento del JSON tiene los campos `refund_id`, `order_id`,
`refunded_at` (ISO 8601 UTC), el importe de la devolución (número) y
`currency` (ISO 4217). El importe viene en uno de dos nombres de campo según
el formato de la entrega:

- formato antiguo (hasta el 7 de septiembre de 2026): campo `amount`;
- formato nuevo (desde el 8 de septiembre de 2026): campo `refund_amount`.

El pipeline SHALL aceptar ambos formatos y leer el importe del campo presente,
sin que el nombre del campo de origen afecte a ninguna cifra de salida. El
formato nuevo puede incluir además un campo `reason` (texto, puede ser `null`);
el pipeline SHALL ignorarlo: no participa en ninguna métrica ni en los ficheros
de salida.

#### Scenario: Día sin refunds.json

- **WHEN** la carpeta `data/inbox/2026-09-07/` no contiene `refunds.json`
- **THEN** el pipeline termina con código 0 y no hay registros de ese día
  en `rejected.csv` atribuibles a devoluciones ausentes

#### Scenario: Devolución en formato nuevo con `refund_amount` y `reason`

- **WHEN** un elemento de `refunds.json` trae el importe en el campo
  `refund_amount` en lugar de `amount` y además un campo `reason`
- **THEN** el pipeline lo ingiere sin error y usa el valor de `refund_amount`
  como importe de la devolución
- **AND** el campo `reason` no aparece en `daily_customer_metrics.csv` ni
  influye en `refunded_amount`, `refunds_count`, `net_amount` ni en ninguna
  otra cifra de salida

#### Scenario: Conviven ambos formatos en el mismo inbox

- **WHEN** el inbox contiene días en formato antiguo (`amount`) y días en
  formato nuevo (`refund_amount`)
- **THEN** el pipeline procesa todos los días y las cifras de los días en
  formato antiguo son idénticas a las que producía antes del cambio de formato