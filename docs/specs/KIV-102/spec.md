# KIV-102 · Especificación del cambio: soportar el nuevo formato de `refunds.json`

- **Ticket:** KIV-102
- **Alcance:** solo lo que cambia. El resto del pipeline permanece intacto.

> Esta especificación se implementó por la ruta OpenSpec; el delta autoritativo vive en
> `openspec/specs/customer-metrics/spec.md` y el cambio en
> `openspec/changes/archive/2026-12-23-refunds-format-change/`.

---

## 1. Objetivo

Que el pipeline procese `refunds.json` tanto en formato antiguo (`amount`) como en formato
nuevo (`refund_amount` + `reason`), que **conviven** en el inbox inmutable, sin alterar las
cifras de negocio ni la estructura de las salidas.

## 2. Fuera de alcance

- No se persiste ni se expone `reason` en ninguna tabla o CSV de salida.
- No se cambian las reglas de rechazo, la conversión de moneda, la deduplicación ni la
  atribución de fechas.
- No se modifican el contrato `daily_sales` ni el esquema de `output/`.
- No se toca `data/inbox/`: el problema se resuelve en el pipeline.

## 3. Requisitos

1. **R1 — Lectura tolerante del importe.** `load_refunds` lee el importe de `refund_amount`
   si está presente y, en caso contrario, de `amount`. El valor se inserta en la **misma
   columna `raw_refunds.amount`** que hoy. Con ello `sql/staging_refunds.sql` y
   `sql/daily_customer_metrics.sql` **no cambian**.
2. **R2 — `reason` ignorado.** El campo `reason` (texto libre, admite `null`) se lee pero no
   se persiste ni se usa en ningún cálculo. No se añade columna a `raw_refunds`.
3. **R3 — Convivencia de formatos.** Días en formato antiguo y nuevo en el mismo inbox se
   procesan correctamente en una sola ejecución; las cifras de los días antiguos no cambian.
4. **R4 — Sin regresiones.** Todas las reglas de rechazo de KIV-101 (D8 pedido no
   confirmado, D10 importe negativo, D11 refund anterior al pedido, D12 fecha futura) y la
   conversión a EUR por moneda del pedido (D5) siguen aplicándose a los días 08–10.
5. **R5 — Cobertura de tests.** Un test ingiere un refund en formato nuevo y verifica su
   importe en la salida; la prueba de extremo a extremo cubre los días 08–10 (se corrige el
   falso verde).

## 4. Diseño (decisiones)

- **D1 — Normalizar en la ingesta, no en SQL.** El importe se lee del campo presente y se
  inserta en la columna `amount`. Superficie de cambio mínima; SQL y exportación intactos.
  Descartado renombrar la columna y propagar por el SQL (mayor riesgo, sin beneficio) y
  `COALESCE(refund_amount, amount)` en SQL (obligaría a cargar dos columnas crudas).
- **D2 — Ignorar `reason`.** No participa en ninguna métrica ni contrato de salida. Añadir
  una columna que nada consume solo aumenta la superficie. Si Finanzas la pidiera, sería un
  cambio nuevo con su propio contrato.
- **D3 — Ampliar la cobertura al formato nuevo**, para que la suite deje de pasar en verde
  pese a un crash en producción.

## 5. Escenarios de aceptación (datos reales de `data/inbox/`)

- **E1 · Refund nuevo en divisa se convierte igual que uno antiguo.** R-1044
  (`data/inbox/2026-09-10/refunds.json`, formato nuevo, `refund_amount` GBP 35.42, pedido
  K-10101 en GBP, tarifa 1.17) ⇒ `stg_refunds.amount_eur = 41.44 EUR`
  (`35.42 × 1.17 = 41.44`, tolerancia `abs=0.005`).
- **E2 · Refund nuevo en EUR.** R-1036 (`refund_amount` 9.95 EUR) ⇒ `amount_eur = 9.95`.
- **E3 · Convivencia.** Procesando los días 01–10 juntos, `raw_refunds` contiene **46**
  devoluciones tras dedup (47 brutas, R-1006 repetido); las 15 de los días 08–10 están
  presentes y las cifras de los días 01–07 no cambian.
- **E4 · El código viejo falla.** Al revertir R1, la ingesta de los días 08–10 lanza
  `KeyError: 'amount'` y aborta: el test de E1 debe fallar con el código anterior y pasar
  con el nuevo.
