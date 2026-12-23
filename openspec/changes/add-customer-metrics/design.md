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

### D7: Semántica de `last_purchase_date`

**Decisión:** `last_purchase_date` es la fecha del pedido confirmado más
reciente del cliente cuya `DATE(created_at)` sea ≤ `metric_date` dentro del
periodo procesado. Si no hay ninguno, el valor es `NULL`.

**Alternativa considerada:** `MAX(DATE(created_at))` solo entre los pedidos
agrupados en esa fila (es decir, los del propio `metric_date`).

**Motivo:** Finanzas quiere saber cuándo compró por última vez ese cliente
al ver una fila, independientemente de si esa fila tiene compras o solo
devoluciones. La alternativa haría que las filas de solo-devolución devuelvan
siempre `NULL`, lo que sería confuso y poco útil.

**Efecto en SQL:** la columna se calcula con una subconsulta o window function
sobre todos los pedidos del cliente anteriores o iguales a `metric_date`, no
solo sobre los del día:

```sql
MAX(DATE(o.created_at)) FILTER (WHERE DATE(o.created_at) <= m.metric_date)
```

### D8: Política de redondeo de importes

**Decisión:** todos los importes en `daily_customer_metrics.csv` se
almacenan con exactamente 2 decimales usando `ROUND(x, 2)` en SQLite.
El redondeo se aplica al resultado de la conversión a EUR antes de
agregarlo, de modo que `net_amount = gross_amount − refunded_amount`
es exacto en la aritmética de 2 decimales del CSV (sin acumular errores
de punto flotante en la suma).

**Alternativa considerada:** redondear solo al exportar (guardar los
cálculos internos con precisión completa y redondear la fila final).

**Motivo:** redondear antes de agregar garantiza que el control de calidad
`net_equals_gross_minus_refunded` (tolerancia ±0.01) pase de forma fiable
con cualquier número de filas. Redondear solo al exportar puede acumular
errores de punto flotante que hagan fallar el control.

**Ejemplo:** R-1017 (GBP, 33.62) → `ROUND(33.62 × 1.17, 2) = 39.34 EUR`.
C021 compró K-10060 (GBP 67.25) → `ROUND(67.25 × 1.17, 2) = 78.68 EUR`.
En la fila `(2026-09-04, C021)`: `net_amount = 78.68 − 39.34 = 39.34 EUR`.

### D9: Rechazo de devoluciones sobre pedidos no confirmados

**Decisión:** una devolución cuyo `order_id` existe en `stg_orders` pero con
`status ≠ confirmed` se rechaza a `rejected.csv` con
`reason = 'order not confirmed: <id> (status=<status>)'`. No suma a
`refunded_amount` ni a `refunds_count`.

**Motivo:** surgida en implementación al introducir la deduplicación por
`MAX(updated_at)` (que hace que K-10149 sobreviva como `cancelled` en
`stg_orders`). Sin esta regla, R-1005 (75.00 EUR sobre K-10149 cancelled)
entraría en `stg_refunds` y distorsionaría las métricas de C014.

**Alternativa considerada:** solo rechazar si el `order_id` no existe (D3
original). Descartada porque no cubre el caso de pedidos que primero aparecen
como `confirmed` y luego son actualizados a `cancelled` entre entregas.

**Distinción respecto a D3:**

| Situación | Razón en `rejected.csv` |
|---|---|
| `order_id` no encontrado en ningún inbox | `order not found: <id>` |
| `order_id` existe pero `status ≠ confirmed` | `order not confirmed: <id> (status=<status>)` |

**Caso real:** R-1005 → K-10149 (`status=cancelled` tras `MAX(updated_at)`).

### D10: Tercer control de calidad — `refunded_not_exceeds_order`

**Decisión:** añadir un tercer check en `quality_report.json` que verifica,
para cada pedido confirmado, que `SUM(amount_eur de sus refunds) ≤ importe_eur
del pedido`. Se añade SIN modificar el check per-cliente existente
(`refunded_not_exceeds_gross`), que responde una pregunta distinta.

**Motivo:** el check per-cliente de C022 pasa (466.95 EUR gross vs 126.02 EUR
refunded) aunque K-10148 viola a nivel de pedido (101.20 EUR devueltos >
92.00 EUR de pedido). La violación queda absorbida por los otros pedidos del
cliente. Un check per-pedido expone esta situación sin romper el contrato del
check existente.

**Alternativa considerada:** cambiar `refunded_not_exceeds_gross` de per-cliente
a per-pedido. Descartada porque modifica el contrato ya especificado y rompe
el test 5.2 existente; añadir un tercer check es estrictamente aditivo.

**Caso real:** K-10148 (C022, 100.00 USD × 0.92 = 92.00 EUR). Devoluciones:
R-1004 (55.20 EUR) + R-1009 (46.00 EUR) = 101.20 EUR > 92.00 EUR.

**Implementación:** consulta SQL agrupada por `order_id` sobre `stg_orders`
y `stg_refunds`, con `SUM(amount_eur) > ROUND(total_amount * rate_to_eur, 2)`.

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
| A8 | ¿`last_purchase_date` = MAX del día o MAX acumulado ≤ `metric_date`? | (a) MAX acumulado ≤ `metric_date`; (b) MAX del propio día | (a) MAX acumulado — ver D7 | Filas de solo-devolución deben mostrar la última compra conocida |
| A9 | ¿Cuándo redondear los importes EUR? | (a) al convertir, antes de agregar; (b) solo al exportar | (a) al convertir — ver D8 | Evita acumulación de errores de punto flotante en el control `net = gross − refunded` |
| A10 | ¿Devolución sobre pedido cancelado → rechazada o incluida? | (a) rechazada con razón explícita; (b) incluida (ya no hay gross pero se contabiliza) | (a) rechazada — ver D9 | Sin pedido confirmado no hay gross de referencia; incluirla crearía `net_amount` negativo sin causa visible |
| A11 | ¿Control `refunded_not_exceeds_gross` per-cliente o per-pedido? | (a) cambiar a per-pedido; (b) añadir tercer check per-pedido | (b) añadir tercer check — ver D10 | Cambiar el check existente rompe su contrato; un tercer check es aditivo y expone K-10148 sin ocultar la perspectiva de cliente |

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