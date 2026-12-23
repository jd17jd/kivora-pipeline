# Design

## Context

Ver `proposal.md` (Why) para la motivación. Estado actual relevante:

- `kivora/ingest.py` crea `raw_refunds` con columnas
  `[refund_id, order_id, refunded_at, amount, currency, _day]` y en
  `load_refunds` inserta leyendo cada registro con acceso directo por clave,
  incluido `r["amount"]`. Con el formato nuevo (`refund_amount`) ese acceso
  lanza `KeyError` y aborta toda la ejecución.
- Toda la lógica posterior consume la columna `raw_refunds.amount`:
  `sql/staging_refunds.sql` la valida, la convierte a EUR (con la moneda del
  pedido) y construye `stg_refunds`; `sql/daily_customer_metrics.sql` agrega a
  partir de `stg_refunds`. Ninguno de esos SQL conoce el nombre del campo de
  origen en el JSON; solo conoce la columna de la tabla.
- La ingesta carga "sin limpiar", pero sí mapea campos JSON → columnas; el punto
  natural para absorber un renombrado de campo de origen es ahí.

## Goals / Non-Goals

**Goals:**

- Que el pipeline procese `refunds.json` en formato antiguo y nuevo que conviven
  en el inbox inmutable, sin tocar SQL ni la exportación.
- Que la corrección quede cubierta por tests que fallen con el código roto.

**Non-Goals:**

- No se persiste ni se expone `reason` en ninguna tabla de salida.
- No se cambian las reglas de rechazo, conversión de moneda, deduplicación ni
  atribución de fechas: solo el mapeo del nombre del campo de importe.
- No se modifican el contrato `daily_sales` ni el esquema de `output/`.

## Decisions

### D1: Normalizar el importe en la ingesta, no en SQL

El importe se lee del campo presente (`refund_amount` si existe; si no,
`amount`) y se inserta en la misma columna `raw_refunds.amount`. Así todo el SQL
y la exportación quedan intactos y las cifras de los días en formato antiguo no
cambian.

*Alternativas descartadas:*
- Renombrar la columna a `refund_amount` y propagar el cambio por
  `staging_refunds.sql` y `daily_customer_metrics.sql`: superficie de cambio
  mucho mayor y riesgo de regresión en cifras, sin beneficio.
- Normalizar en SQL con `COALESCE(refund_amount, amount)`: obligaría a cargar
  dos columnas crudas y a que el nombre de columna dependa del formato; la
  ingesta ya es el dueño del mapeo campo→columna.

Falta de ambos campos: si un registro no trae ni `amount` ni `refund_amount`, el
importe se trata como nulo (igual que hoy un `amount` nulo), de modo que la
regla de rechazo "amount nulo o no numérico" de `staging_refunds.sql` sigue
aplicando sin cambios.

### D2: Ignorar `reason`

`reason` no participa en ninguna métrica ni en los contratos de salida (ver
`specs/customer-metrics/spec.md`). No se añade la columna a `raw_refunds`: añadir
una columna que nada consume solo aumenta la superficie sin valor, y el contrato
de salida no la pide. Si Finanzas la solicitara en el futuro, sería un cambio
nuevo con su propio contrato.

### D3: Ampliar la cobertura de tests al formato nuevo

Hoy `tests/test_pipeline.py` fija el rango de días procesados a 01–07 (todos de
formato antiguo), por lo que la suite pasa en verde pese al crash en producción.
El diseño exige: (a) un fixture/test que ingiera un registro con `refund_amount`
(+ `reason`) y verifique su importe en la salida; (b) que la prueba de extremo a
extremo cubra días en formato nuevo. Los valores esperados se verifican contra
los datos reales de `data/inbox/` (días 08–10) antes de afirmarlos.

## Risks / Trade-offs

- **Un tercer formato futuro vuelve a romper la ingesta** → el mapeo queda
  centralizado en un único punto de `load_refunds`, fácil de extender; el spec
  documenta explícitamente los dos nombres admitidos.
- **El fixture de test afirma una cifra equivocada por confiar en un número
  propuesto** → se calcula la cifra esperada a partir del dato real de inbox y la
  tarifa de cambio antes de escribir el assert (tolerancia `abs=0.005`).
- **Regresión silenciosa en días antiguos** → el escenario "Conviven ambos
  formatos" y la prueba de extremo a extremo con días 01–10 fijan que las cifras
  de los días antiguos no cambian.

## Migration Plan

Cambio de solo lectura sobre datos ya presentes; no hay estado que migrar. El
despliegue es desplegar el código corregido y reejecutar el pipeline sobre
`data/inbox/`. Rollback: revertir el commit; el pipeline volvería a abortar en
los días en formato nuevo, que es el estado actual (no hay datos corruptos que
deshacer, el inbox es inmutable y el output es regenerable).
