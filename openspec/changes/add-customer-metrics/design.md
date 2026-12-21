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

---

### D2: Deduplicación de devoluciones por `refund_id`

**Decisión:** si el mismo `refund_id` aparece en más de un día de inbox
(como `R-1006` en días 05 y 06), se usa la primera ocurrencia y se descartan
las siguientes silenciosamente.

**Alternativa considerada:** enviar los duplicados a `rejected.csv`.

**Motivo:** `R-1006` aparece en ambos días con datos idénticos; es un reenvío
del sistema de la tienda, no un error de negocio. Registrarlo como rechazo
generaría falso ruido en los informes de Finanzas.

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

---

### D4: `country = UNKNOWN` para clientes sin registro

**Decisión:** si un `customer_id` de un pedido confirmado no aparece en
ningún `customers.csv`, se usa `country = UNKNOWN` y se incluye la fila.

**Alternativa considerada:** rechazar el pedido.

**Motivo:** el pedido existe y el importe es válido; perder la fila sería
peor que informar `UNKNOWN`. Finanzas puede filtrar o corregir.

---

### D5: Moneda de la devolución vs. moneda del pedido

**Decisión:** para convertir el importe devuelto a EUR se usa la moneda del
campo `currency` de la propia devolución (no la del pedido).

**Motivo:** el ticket especifica que `refunds.json` incluye `currency`. El
campo existe y contiene la moneda real del reembolso, que puede diferir de
la del pedido (el ejemplo `R-1016` → K-10017 EUR, pero devolución en GBP).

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