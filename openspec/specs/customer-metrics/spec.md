# customer-metrics Specification

## Purpose

Capacidad que calcula, por cliente y día, las métricas de compra y devolución
en euros a partir de `orders.csv` y `refunds.json`, y produce tres ficheros de
salida: métricas, registros rechazados e informe de calidad.

## Requirements

### Requirement: Ingesta de devoluciones

El pipeline SHALL leer `refunds.json` de cada subcarpeta de `--inbox`; su
ausencia (un día sin devoluciones) no es un error. Cada elemento tiene
`refund_id`, `order_id`, `refunded_at` (ISO 8601 UTC), `currency` y el importe
de la devolución. El nombre del campo del importe depende del formato de la
entrega —`amount` o `refund_amount`— y el pipeline SHALL aceptar ambos. Un
campo `reason` opcional SHALL ignorarse.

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

---

### Requirement: Deduplicación de devoluciones

El pipeline SHALL deduplicar las devoluciones por `refund_id`. Si el mismo
`refund_id` aparece en más de un día de inbox, se usa solo la primera
ocurrencia (orden cronológico de carpeta). Las demás no suman y SHALL
registrarse en `rejected.csv` con `reason = 'duplicate record'`.

#### Scenario: refund_id duplicado en dos días

- **WHEN** `R-1006` aparece con los mismos datos en `2026-09-05/refunds.json`
  y en `2026-09-06/refunds.json`
- **THEN** `daily_customer_metrics.csv` contiene exactamente una fila para el
  cliente de `K-10157` (C028) en la fecha `2026-09-05` con
  `refunded_amount = 12.00` (un solo cómputo)
- **AND** `rejected.csv` contiene la fila `refunds,R-1006,duplicate record`

---

### Requirement: Conversión a EUR

El pipeline SHALL convertir todos los importes a EUR usando
`data/reference/fx_rates.csv` (`importe × rate_to_eur`). Las monedas
conocidas son EUR (1.0), GBP (1.17) y USD (0.92). La moneda se lee del
campo `currency` del pedido tanto para `gross_amount` como para
`refunded_amount`. El campo `currency` de la devolución se ignora.

Si la moneda de un pedido no existe en `fx_rates.csv`, ese pedido MUST ir a
`rejected.csv` con `reason = "currency not found: <XYZ>"`.

#### Scenario: Devolución en GBP (moneda del pedido)

- **WHEN** el pedido `K-10060` tiene `currency = GBP` (rate 1.17) y la
  devolución `R-1017` tiene `amount = 33.62` (en la moneda del pedido)
- **THEN** el importe devuelto para ese registro se computa como
  `33.62 × 1.17 = 39.34 EUR` (redondeo a 2 decimales)

---

### Requirement: Venta válida

Un pedido SHALL contar como venta solo si su versión más reciente no está
cancelada, tiene al menos un pago con `status = captured`, su moneda existe en
`fx_rates.csv` y su importe no es nulo. `daily_customer_metrics`,
`daily_sales` y `top_customers` SHALL usar esta misma definición. Los pedidos
que no la cumplen SHALL ir a `rejected.csv`, y las devoluciones de un pedido
sin cobrar SHALL rechazarse con `reason = 'order not paid: <order_id>'`; las de
un pedido rechazado por otra causa, con `reason = 'order rejected: <order_id>'`.

#### Scenario: Pedido confirmado sin pago cobrado

- **WHEN** el pedido `K-10062` (C024, 99.00 EUR, 2026-09-02) está `confirmed`
  y sus dos pagos están `failed`
- **THEN** la fila `(2026-09-02, C024)` tiene `orders_count = 1` y
  `gross_amount = 197.51`, sin los 99.00 EUR
- **AND** `rejected.csv` contiene la fila `orders,K-10062,no captured payment`

#### Scenario: Coherencia con daily_sales

- **WHEN** se procesa el inbox completo (días 01–10)
- **THEN** para cada día y país, `orders_count` y `gross_amount` sumados en
  `daily_customer_metrics.csv` coinciden con los de `daily_sales.csv`
  (total: 213 pedidos, 25072.41 EUR)

#### Scenario: Devolución de un pedido sin cobrar (hipotético)

- **WHEN** una devolución `R-1` referencia el pedido `K-1`, cuyo único pago
  está `failed`
- **THEN** `rejected.csv` contiene la fila `refunds,R-1,order not paid: K-1`
- **AND** su importe no suma a `refunded_amount`

---

### Requirement: Métricas diarias por cliente — estructura de salida

El pipeline SHALL producir `daily_customer_metrics.csv` con una fila por
`(metric_date, customer_id)` y las columnas: `metric_date`, `customer_id`,
`country`, `orders_count`, `gross_amount`, `refunded_amount`, `net_amount`,
`refunds_count`, `last_purchase_date`. Solo las ventas válidas (requisito
"Venta válida") contribuyen a `orders_count` y `gross_amount`.
`country` es `UNKNOWN` si el cliente no está en `customers.csv`.

#### Scenario: Fila de métricas para C011 el 2026-09-04

`daily_customer_metrics.csv` es una fila por cliente + día que responde:
¿cuánto compró y devolvió este cliente este día?

- **WHEN** C011 (Pablo Vidal, ES) tiene el pedido `K-10077` (49.04 EUR,
  `created_at = 2026-09-04`) y la devolución `R-1001` (20.00 EUR,
  `refunded_at = 2026-09-04T10:15:00Z`, correspondiente al pedido `K-10068`
  del 2026-09-03)
- **THEN** `daily_customer_metrics.csv` contiene la fila:

```
┌─────────────┬─────────────┬──────────────┬──────────────┬─────────────────┬────────────┬───────────────┐
│ metric_date │ customer_id │ orders_count │ gross_amount │ refunded_amount │ net_amount │ refunds_count │
├─────────────┼─────────────┼──────────────┼──────────────┼─────────────────┼────────────┼───────────────┤
│ 2026-09-04  │ C011        │ 1            │ 49.04        │ 20.00           │ 29.04      │ 1             │
└─────────────┴─────────────┴──────────────┴──────────────┴─────────────────┴────────────┴───────────────┘
```

Ese día hizo 1 pedido de 49.04 EUR, le devolvieron 20.00 EUR, neto = 29.04 EUR.

---

### Requirement: Métricas diarias por cliente — `last_purchase_date`

`last_purchase_date` SHALL ser la fecha (`Europe/Madrid`) más reciente de las ventas
válidas del cliente cuya fecha sea ≤ `metric_date` en el periodo
procesado. Si no existe ninguna venta válida hasta esa fecha, el valor
es `NULL`. Esto garantiza que filas con `orders_count = 0` (generadas solo
por devoluciones) también reflejen la última compra conocida del cliente.

#### Scenario: `last_purchase_date` en fila de solo-devolución

- **WHEN** C022 no tiene ninguna venta el 2026-09-06, pero sí una devolución de
  24.82 EUR ese día, y su última venta con fecha ≤ 2026-09-06 es `K-10102`
  (`created_at = 2026-09-05T21:18:02Z`)
- **THEN** la fila `(2026-09-06, C022)` tiene `orders_count = 0`,
  `gross_amount = 0.00`, `refunded_amount = 24.82` y
  `last_purchase_date = 2026-09-05`

---

### Requirement: Métricas diarias por cliente — atribución de fechas

`orders_count` y `gross_amount` se agrupan por la fecha de creación del
pedido (`created_at`). `refunded_amount` y `refunds_count` se agrupan por
la fecha de la devolución (`refunded_at`). Un cliente SHALL tener una fila
por cada día en que tenga pedidos confirmados; las devoluciones de ese día
se añaden aunque no haya pedidos ese mismo día.

#### Scenario: Métricas del día 2026-09-04 para C011

- **WHEN** se procesa el inbox completo (días 01–07)
- **THEN** `daily_customer_metrics.csv` contiene la fila:

  ```
  metric_date,customer_id,country,orders_count,gross_amount,refunded_amount,net_amount,refunds_count,last_purchase_date
  2026-09-04,C011,ES,1,49.04,20.00,29.04,1,2026-09-04
  ```

  _(C011 tiene 1 pedido el día 04: K-10077, 49.04 EUR. La devolución R-1001
  de K-10068 se realizó el 2026-09-04T10:15:00Z → 20.00 EUR)_

#### Scenario: Múltiples devoluciones sobre el mismo pedido

- **WHEN** el pedido `K-10068` (C011, 89.90 EUR) tiene dos devoluciones
  válidas: `R-1001` (20.00 EUR, 2026-09-04) y `R-1007` (15.50 EUR, 2026-09-06)
- **THEN** `daily_customer_metrics.csv` recoge cada devolución en la fila del
  día correspondiente:
  - fila `(2026-09-04, C011)` incluye 20.00 EUR de `refunded_amount`
  - fila `(2026-09-06, C011)` incluye 15.50 EUR en `refunded_amount` de ese día

---

### Requirement: Registros rechazados

El pipeline SHALL escribir `rejected.csv` en `--out`. Tiene al menos las
columnas `source`, `record_id` y `reason`. Contiene una fila por cada registro
recibido que no se usa, también las copias descartadas de un registro que sí se
usa: por eso un `record_id` puede aparecer varias veces y su presencia no
implica que el pedido quede fuera de las ventas. Si no hay descartes, el fichero
existe con solo la cabecera.

Causas de rechazo obligatorias:
- Devolución cuyo `order_id` no existe en ningún día del inbox.
- Pedido con moneda no encontrada en `fx_rates.csv`.
- Pedido o devolución con importe nulo o vacío.
- Pedido cancelado (`order cancelled`) o sin pago cobrado (`no captured payment`).
- Copia idéntica de un pedido, cliente o devolución (`duplicate record`).
- Versión antigua de un pedido (`superseded by newer version`).
- Devolución que supera el importe pendiente de su pedido.

#### Scenario: Devolución sin pedido asociado

- **WHEN** la devolución `R-1003` referencia `order_id = K-19999`, que no
  existe en ningún `orders.csv` del inbox
- **THEN** `rejected.csv` contiene la fila:

  ```
  refunds,R-1003,order not found: K-19999
  ```

#### Scenario: Pedido cancelado y versiones descartadas

- **WHEN** `K-10149` llega `confirmed` el día 04 y `cancelled` el día 05, y
  `K-10213` llega el día 08 y dos veces, idéntico y con importe corregido, los
  días 09 y 10
- **THEN** `rejected.csv` contiene las filas:

  ```
  orders,K-10149,order cancelled
  orders,K-10149,superseded by newer version
  orders,K-10213,duplicate record
  orders,K-10213,superseded by newer version
  ```
- **AND** `K-10213` sigue contando como una venta de 89.90 EUR

---

### Requirement: Rechazo de devoluciones que superan el pedido

Las devoluciones válidas de un pedido SHALL recorrerse por `refunded_at` y
`refund_id`. La que haga que el total devuelto supere el importe del pedido, en
la moneda del pedido, SHALL rechazarse entera con
`reason = 'refund exceeds order: <order_id>'`. Las anteriores se conservan y la
rechazada no consume importe.

#### Scenario: Devolución que supera el importe pendiente

- **WHEN** `K-10148` (100.00 USD) tiene `R-1004` (60.00 USD, 2026-09-05) y
  `R-1009` (50.00 USD, 2026-09-07), y `K-10155` (80.00 EUR) tiene `R-1013`
  (70.00 EUR, 2026-09-07) y `R-1035` (20.00 EUR, 2026-09-09)
- **THEN** `rejected.csv` contiene las filas:

  ```
  refunds,R-1009,refund exceeds order: K-10148
  refunds,R-1035,refund exceeds order: K-10155
  ```
- **AND** la fila `(2026-09-05, C022)` conserva los 55.20 EUR de `R-1004`, y los
  46.00 EUR de `R-1009` no suman en `(2026-09-07, C022)`

---

### Requirement: Rechazo de devoluciones sobre pedidos no confirmados

Una devolución cuyo `order_id` existe en el inbox pero cuyo pedido tiene
`status ≠ confirmed` SHALL rechazarse a `rejected.csv` con
`reason = 'order not confirmed: <id> (status=<status>)'`.
No suma a `refunded_amount` ni a `refunds_count`.

#### Scenario: Devolución sobre pedido cancelado

- **WHEN** el pedido `K-10149` aparece como `confirmed` en
  `2026-09-04/orders.csv` y como `cancelled` en `2026-09-05/orders.csv`
  (el pipeline retiene la versión más reciente: `cancelled`), y la
  devolución `R-1005` (75.00 EUR, `refunded_at = 2026-09-05`) referencia
  `order_id = K-10149`
- **THEN** `rejected.csv` contiene la fila:

  ```
  refunds,R-1005,order not confirmed: K-10149 (status=cancelled)
  ```
- **AND** la fila `(2026-09-05, C014)` **no** incluye los 75.00 EUR de
  `R-1005` en `refunded_amount`

---

### Requirement: Rechazo de devoluciones con importe negativo

Una devolución con `amount < 0` SHALL rechazarse a `rejected.csv` con
`reason = 'invalid amount: negative'`. No suma a `refunded_amount` ni a
`refunds_count`. No hay caso real en los datos actuales (días 1–7).

#### Scenario: Devolución con importe negativo (hipotético)

- **WHEN** una devolución `R-XXXX` tiene `amount = -10.00`
- **THEN** `rejected.csv` contiene:

  ```
  refunds,R-XXXX,invalid amount: negative
  ```
- **AND** no aparece ninguna fila en `daily_customer_metrics` con ese importe

---

### Requirement: Rechazo de devoluciones anteriores al pedido

Una devolución cuya `DATE(refunded_at)` sea anterior a `DATE(created_at)` del
pedido asociado SHALL rechazarse con
`reason = 'refund before order: <order_id>'`. No hay caso real en los datos
actuales (días 1–7).

#### Scenario: Devolución anterior al pedido (hipotético)

- **WHEN** el pedido `K-YYYY` tiene `created_at = 2026-09-04T10:00:00Z` y la
  devolución `R-YYYY` tiene `refunded_at = 2026-09-03T08:00:00Z`
- **THEN** `rejected.csv` contiene:

  ```
  refunds,R-YYYY,refund before order: K-YYYY
  ```

---

### Requirement: Rechazo de devoluciones con fecha en el futuro

Una devolución cuya `DATE(refunded_at)` sea posterior a la fecha de proceso
SHALL rechazarse con `reason = 'refund date in the future: <order_id>'`. La
fecha de proceso es `MAX(_day)`, la última carpeta de día presente en el inbox
(determinista; no usa el reloj del sistema). No hay caso real en los datos
actuales (días 1–7).

#### Scenario: Devolución con fecha futura (hipotético)

- **WHEN** la fecha de proceso (`MAX(_day)`, última carpeta del inbox) es
  `2026-09-07` y una devolución `R-ZZZZ` tiene `refunded_at = 2026-09-10`
- **THEN** `rejected.csv` contiene:

  ```
  refunds,R-ZZZZ,refund date in the future: <order_id>
  ```

---

### Requirement: Informe de calidad

El pipeline SHALL escribir `quality_report.json` en `--out` con la estructura:

```json
{"checks": [{"name": "...", "passed": true, "failed_records": 0}, ...]}
```

Los controles obligatorios son:

1. **net_equals_gross_minus_refunded**: para cada fila de
   `daily_customer_metrics`, `net_amount = gross_amount − refunded_amount`
   (tolerancia ±0.01 EUR por redondeo).
2. **refunded_not_exceeds_gross**: el total devuelto por cliente
   (`SUM(refunded_amount)` sobre todos los días) no supera el total bruto
   (`SUM(gross_amount)`).

`passed` es `true` si `failed_records = 0`.

#### Scenario: Informe sin incidencias

- **WHEN** todos los registros procesados son válidos
- **THEN** `quality_report.json` contiene exactamente tres checks, todos con
  `"passed": true` y `"failed_records": 0`

---

### Requirement: Control de calidad por pedido — `refunded_not_exceeds_order`

El pipeline SHALL incluir en `quality_report.json` un tercer check
`refunded_not_exceeds_order`: para cada venta, la suma de sus devoluciones
aceptadas no supera el importe del pedido, en la moneda del pedido.
`failed_records` cuenta los `order_id` infractores. El exceso ya se rechaza
antes, así que un fallo de este check indica un error del pipeline.

#### Scenario: Los excesos rechazados no llegan al control

- **WHEN** se procesa el inbox completo, con los excesos de `K-10148` y `K-10155`
- **THEN** `quality_report.json` tiene el check `refunded_not_exceeds_order`
  con `"passed": true` y `"failed_records": 0`

---

### Requirement: Idempotencia

Dos ejecuciones del pipeline sobre el mismo `--inbox` MUST producir ficheros
de salida idénticos (mismo contenido, mismo orden de filas).

#### Scenario: Ejecución repetida produce el mismo resultado

- **WHEN** se ejecuta el pipeline dos veces seguidas sobre `data/inbox/`
- **THEN** los ficheros `daily_customer_metrics.csv`, `rejected.csv` y
  `quality_report.json` son byte a byte idénticos en ambas ejecuciones
