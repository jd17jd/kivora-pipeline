# Design

## Context

El pipeline carga cada día de `--inbox` en SQLite (tablas `raw_*`), ejecuta
scripts SQL y exporta CSV. Ver `proposal.md – Why` para la motivación.
Hoy no existe ninguna tabla de devoluciones ni lógica de rechazo estructurada.

## Goals / Non-Goals

**Goals:**
- Ingestar `refunds.json` siguiendo el mismo patrón que `orders.csv`.
- Producir `daily_customer_metrics.csv`, `rejected.csv` y `quality_report.json`
  en `--out` sin romper las salidas existentes.
- Que las reglas de rechazo y calidad sean explícitas y verificables en tests.

**Non-Goals:**
- Modificar `daily_sales` ni `top_customers`.
- Backfill de días anteriores al 4 de septiembre.
- Alertas en tiempo real ni integración con sistemas de contabilidad externos.

## Decisions

### D1: `metric_date` usa la fecha del evento, no la fecha del día procesado

**Decisión:** `orders_count` y `gross_amount` se agrupan por la fecha de
creación del pedido (`created_at`); `refunded_amount` y `refunds_count`, por
la fecha de la devolución (`refunded_at`).

**Alternativa considerada:** usar siempre la fecha del pedido para las
devoluciones (atribuir la devolución al día del pedido original).

**Motivo:** Finanzas quiere cuadrar con contabilidad: en contabilidad, una
devolución se registra el día en que ocurre, no el día del pedido original.
El enfoque por fecha de evento es consistente con cómo los sistemas de
contabilidad registran asientos. El inconveniente (un cliente puede tener
`refunded_amount > 0` en un día con `orders_count = 0`) se documenta en la
spec y es asumible.

**Ejemplo — C011 (Pablo Vidal, ES):** R-1001 devuelve K-10068 (pedido del
día 03), pero ocurrió el 2026-09-04. Con D1, los 20.00 EUR van al día 04:

| metric_date | customer_id | country | orders_count | gross_amount | refunded_amount | net_amount | refunds_count | last_purchase_date |
|---|---|---|---|---|---|---|---|---|
| 2026-09-03 | C011 | ES | 2 | 256.61 | 0.00 | 256.61 | 0 | 2026-09-03 |
| 2026-09-04 | C011 | ES | 1 | 49.04 | 20.00 | 29.04 | 1 | 2026-09-04 |

Con la alternativa rechazada, los 20.00 EUR habrían ido al día 03.

---

### D2: Deduplicación de devoluciones por `refund_id`

**Decisión:** si el mismo `refund_id` aparece en más de un día de inbox
(como `R-1006` en días 05 y 06), se usa la primera ocurrencia y se descartan
las siguientes silenciosamente.

**Alternativa considerada:** enviar los duplicados a `rejected.csv`.

**Motivo:** `R-1006` aparece en ambos días con datos idénticos; es un reenvío
del sistema de la tienda, no un error de negocio. Registrarlo como rechazo
generaría falso ruido en los informes de Finanzas.

**Ejemplo — R-1006 (C028, K-10157, 12.00 EUR, `refunded_at = 2026-09-05`):**
aparece en `2026-09-05/refunds.json` y en `2026-09-06/refunds.json`.

Sin D2 (sin deduplicar):

| metric_date | customer_id | refunded_amount | refunds_count |
|---|---|---|---|
| 2026-09-05 | C028 | 24.00 | 2 |

Con D2 (se usa solo la primera ocurrencia, día 05):

| metric_date | customer_id | refunded_amount | refunds_count |
|---|---|---|---|
| 2026-09-05 | C028 | 12.00 | 1 |

---

### D3: Rechazo de devoluciones con `order_id` inexistente

**Decisión:** las devoluciones cuyo `order_id` no existe en ningún día del
inbox van a `rejected.csv` (source=`refunds`, record_id=`refund_id`,
reason=`order not found: <id>`). No se propagan a métricas.

**Alternativa considerada:** incluirlas igualmente en la fila del cliente
si se conoce el `customer_id` por otra vía.

**Motivo:** sin el pedido no hay importe bruto de referencia, lo que
invalida el control de calidad `refunded_not_exceeds_gross`. Es más seguro
rechazarlas y que Finanzas las revise manualmente.

**Ejemplo — R-1003 (25.00 EUR, `order_id = K-19999`):** no hay ningún pedido
K-19999 en el inbox. Con D3:

`rejected.csv`:

| source | record_id | reason |
|---|---|---|
| refunds | R-1003 | order not found: K-19999 |

`daily_customer_metrics.csv`: ninguna fila contiene los 25.00 EUR de R-1003.

---

### D4: `country = UNKNOWN` para clientes sin registro

**Decisión:** si un `customer_id` de un pedido confirmado no aparece en
ningún `customers.csv`, se usa `country = UNKNOWN` y se incluye la fila.

**Alternativa considerada:** rechazar el pedido.

**Motivo:** el pedido existe y el importe es válido; perder la fila sería
peor que informar `UNKNOWN`. Finanzas puede filtrar o corregir.

**Ejemplo ilustrativo** (no hay caso real en los datos actuales): si un
pedido tiene `customer_id = C999` y C999 no aparece en ningún
`customers.csv`, la fila se incluye con `country = UNKNOWN`:

| metric_date | customer_id | country | orders_count | gross_amount | … |
|---|---|---|---|---|---|
| 2026-09-04 | C999 | UNKNOWN | 1 | 85.00 | … |

En lugar de rechazar el pedido y perder el importe.

---

### D5: Moneda de la devolución vs. moneda del pedido

**Decisión:** para convertir el importe devuelto a EUR se usa la moneda del
campo `currency` de la propia devolución (no la del pedido).

**Motivo:** el ticket especifica que `refunds.json` incluye `currency`. El
campo existe y contiene la moneda real del reembolso, que puede diferir de
la del pedido. No hay ningún caso real en los datos actuales (días 1–7), pero el campo `currency` en `refunds.json` es independiente del pedido por diseño del origen.

**Ejemplo hipotético** (no existe en los datos actuales): pedido K-XXXX en
EUR (100.00 EUR), devolución con `currency: GBP`, `amount: 20.00`:

- Con D5 (moneda del refund): `20.00 GBP × 1.17 = 23.40 EUR`
- Con alternativa B (moneda del pedido): `20.00 EUR × 1.00 = 20.00 EUR`
- El pipeline usa D5 → `refunded_amount = 23.40 EUR`

---

### D6: Implementación en SQL + Python mínimo

**Decisión:** toda la lógica de agregación, rechazo y calidad se implementa
en SQL (SQLite). Python solo gestiona la ingesta (lectura de JSON → INSERT)
y la exportación (SELECT → CSV / JSON).

**Motivo:** sigue el patrón establecido en el proyecto. Mantener la lógica
en SQL facilita el razonamiento sobre los datos y la depuración.

## Aclaraciones sobre ambigüedades del ticket

| # | Ambigüedad | Opciones | Decisión | Motivo |
|---|---|---|---|---|
| A1 | ¿`metric_date` = fecha del pedido o fecha de la devolución? | (a) fecha del evento; (b) siempre fecha del pedido | (a) fecha del evento — ver D1 | Contabilidad registra por fecha de ocurrencia |
| A2 | ¿Duplicados de `refund_id` → rechazo o dedup silencioso? | (a) silencioso; (b) a `rejected.csv` | (a) silencioso — ver D2 | Son reenvíos idempotentes, no errores de negocio |
| A3 | ¿Devolución sin pedido → rechazada o incluida con importe 0? | (a) rechazada; (b) incluida | (a) rechazada — ver D3 | Sin pedido no hay gross para el control de calidad |
| A4 | ¿Cliente sin registro en `customers.csv`? | (a) `UNKNOWN`; (b) rechazar pedido | (a) `UNKNOWN` — ver D4 | Importe válido; `UNKNOWN` es auditables |
| A5 | ¿Moneda de conversión de la devolución: la del pedido o la de la devolución? | (a) moneda de la devolución; (b) moneda del pedido | (a) moneda de la devolución — ver D5 | El ticket indica `currency` en `refunds.json` |
| A6 | ¿Qué columnas adicionales puede tener `rejected.csv`? | Mínimo `source`, `record_id`, `reason` | Añadir `day` para facilitar diagnóstico | El ticket pide "como mínimo"; añadir ayuda a Finanzas |
| A7 | ¿Pedidos con `status ≠ confirmed` se incluyen o ignoran? | (a) solo confirmed; (b) todos | (a) solo confirmed — igual que `daily_sales` | Consistencia con el pipeline existente |

## Risks / Trade-offs

- **`net_amount` negativo**: si un cliente tiene devoluciones un día sin
  pedidos ese mismo día, `net_amount = 0 - refunded > 0` → negativo.
  Decisión aceptada (ver D1). Se documenta en la spec.
- **Escala**: si el inbox crece mucho, la carga JSON de `refunds.json` en
  memoria puede ser lenta. No aplica a los volúmenes actuales.
- **`refunds.json` malformado**: si el JSON es inválido, el pipeline fallará
  con excepción Python. Se acepta por ahora; la tienda envía JSON bien formado
  según el contrato.

## Migration Plan

1. Despliegue en frío: se borra `warehouse.db` al inicio de cada ejecución
   (comportamiento actual). No hay estado persistente que migrar.
2. Las tres salidas nuevas aparecen en `--out` junto a las existentes.
   Si una ejecución anterior no las tenía, simplemente se crean.
3. Rollback: revertir los commits de esta rama. El pipeline anterior no
   produce los tres ficheros nuevos; Plataforma debe tolerarlo o bloquear
   el despliegue.