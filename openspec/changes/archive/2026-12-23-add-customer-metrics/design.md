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

**Ejemplo: C011 (Pablo Vidal, ES):** R-1001 devuelve K-10068 (pedido del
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

**Ejemplo: R-1006 (C028, K-10157, 12.00 EUR, `refunded_at = 2026-09-05`):**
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

**Ejemplo: R-1003 (25.00 EUR, `order_id = K-19999`):** no hay ningún pedido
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

**Ejemplo hipotético**: (no hay caso real en los datos actuales): si un
pedido tiene `customer_id = C999` y C999 no aparece en ningún
`customers.csv`, la fila se incluye con `country = UNKNOWN`:

| metric_date | customer_id | country | orders_count | gross_amount | … |
|---|---|---|---|---|---|
| 2026-09-04 | C999 | UNKNOWN | 1 | 85.00 | … |

En lugar de rechazar el pedido y perder el importe.

---

### D5: Moneda de la devolución vs. moneda del pedido

**Decisión:** para convertir el importe devuelto a EUR se usa la moneda del
campo `currency` del PEDIDO asociado (`stg_orders`). El campo `currency` del
propio registro de devolución se ignora por contrato.

**Motivo:** el ticket indica que `amount` en `refunds.json` viene "en la moneda
del pedido". En todos los datos reales (días 1–7) la moneda del refund coincide
con la del pedido. Usar la moneda del pedido elimina la necesidad de rechazar
devoluciones por moneda desconocida: si el pedido superó el staging, su moneda
ya es válida.

**Ejemplo hipotético** (no hay caso real en los datos actuales): pedido K-XXXX en
EUR (100.00 EUR), devolución con `currency: GBP`, `amount: 20.00`:

- Con alternativa A (moneda del refund): `20.00 GBP × 1.17 = 23.40 EUR`
- Con D5 (moneda del pedido): `20.00 EUR × 1.00 = 20.00 EUR`
- El pipeline usa D5 → `refunded_amount = 20.00 EUR`

---

### D6: Semántica de `last_purchase_date`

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

### D7: Política de redondeo de importes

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

### D8: Rechazo de devoluciones sobre pedidos no confirmados

**Decisión:** una devolución cuyo `order_id` existe en `stg_orders` pero con
`status ≠ confirmed` se rechaza a `rejected.csv` con
`reason = 'order not confirmed: <id> (status=<status>)'`. No suma a
`refunded_amount` ni a `refunds_count`.

**Motivo:** un pedido cancelado no es una venta, así que una devolución sobre
él no debe contar como `refunded_amount` (no hay bruto real que reducir). Si
contara, un cliente podría mostrar devoluciones sin ninguna compra válida
detrás, descuadrando las métricas de Finanzas.

El caso apareció al implementar la deduplicación por `MAX(updated_at)`:
K-10149 llega como `confirmed` el día 04 y como `cancelled` el día 05; al
quedarnos con la versión más reciente, sobrevive como `cancelled` en
`stg_orders`. La regla D3 original (que solo rechaza si el `order_id` no
existe) no lo detecta, porque K-10149 **sí existe** (pero cancelado). Sin
esta regla D8, R-1005 (75.00 EUR sobre K-10149) se colaría en `stg_refunds` y
sumaría 75 EUR a C014 el día 05 sin ninguna compra confirmada detrás.

**Alternativa considerada:** solo rechazar si el `order_id` no existe (D3
original). Descartada porque no cubre el caso de pedidos que primero aparecen
como `confirmed` y luego son actualizados a `cancelled` entre entregas.

**Distinción respecto a D3:**

| Situación | Razón en `rejected.csv` |
|---|---|
| `order_id` no encontrado en ningún inbox | `order not found: <id>` |
| `order_id` existe pero `status ≠ confirmed` | `order not confirmed: <id> (status=<status>)` |

**Caso real:** R-1005 → K-10149 (`status=cancelled` tras `MAX(updated_at)`).

### D9: Tercer control de calidad: `refunded_not_exceeds_order`

**Decisión:** añadir un tercer check en `quality_report.json` que verifica,
para cada pedido confirmado, que `SUM(amount_eur de sus refunds) ≤ importe_eur
del pedido`. Se añade SIN modificar el check per-cliente existente
(`refunded_not_exceeds_gross`), que responde una pregunta distinta.

**Los dos checks miden la misma idea ("no devolver más de lo comprado") a
niveles distintos:**

- `refunded_not_exceeds_gross`: **por cliente**: suma todo lo que el cliente
  compró y todo lo que devolvió, y compara los totales. Pregunta: *"¿este
  cliente, en conjunto, ha devuelto más de lo que me compró?"*
- `refunded_not_exceeds_order`: **por pedido**: mira cada pedido por separado,
  lo devuelto de ese pedido frente a lo que costó. Pregunta: *"¿de este pedido
  concreto se ha devuelto más de lo que valía?"*

**Motivo:** el check por cliente puede *tapar* un error de un pedido, porque los
demás pedidos del cliente tienen margen de sobra. C022 lo ilustra:

| Pedido                   | Comprado (EUR) | Devuelto (EUR) | ¿Viola?                               |
|--------------------------|----------------|----------------|---------------------------------------|
| K-10148                  | 92.00          | 101.20         | **Sí** (devuelve más de lo que costó) |
| resto de pedidos de C022 | 374.95         | 24.82          | No                                    |
| **TOTAL cliente**        | **466.95**     | **126.02**     | No                                    |

- El check **por cliente** solo mira la fila TOTAL: 126.02 ≤ 466.95 → **pasa**,
  no detecta nada.
- El check **por pedido** mira la fila de K-10148: 101.20 > 92.00 → **falla**,
  detecta el error.

Los dos checks no se solapan: responden preguntas distintas y ambas útiles para
Finanzas. Por eso D9 añade el segundo en lugar de sustituir el primero.

**Alternativa considerada:** cambiar `refunded_not_exceeds_gross` de per-cliente
a per-pedido. Descartada porque modifica el contrato ya especificado y rompe
el test 5.2 existente; añadir un tercer check es estrictamente aditivo.

**Caso real:** K-10148 (C022, 100.00 USD × 0.92 = 92.00 EUR). Devoluciones:
R-1004 (55.20 EUR) + R-1009 (46.00 EUR) = 101.20 EUR > 92.00 EUR.

**Implementación:** consulta SQL agrupada por `order_id` sobre `stg_orders`
y `stg_refunds`, con `SUM(amount_eur) > ROUND(total_amount * rate_to_eur, 2)`.

### D10: Rechazo de devoluciones con importe negativo

**Decisión:** una devolución con `amount < 0` SHALL rechazarse a `rejected.csv`
con `reason = 'invalid amount: negative'`. No suma a `refunded_amount`.

**Alternativa considerada:** tratar el importe negativo como un ajuste contable
y sumarlo (reduciría el bruto devuelto).

**Motivo:** un importe devuelto negativo es un dato corrupto en el origen; no
existe devolución legítima con importe negativo. Aceptarlo silenciosamente
podría inflar artificialmente `gross_amount` neto. Es más seguro rechazarlo
para que Finanzas lo revise.

**Nota:** no hay ningún caso real en los datos actuales (días 1–7).

---

### D11: Rechazo de devoluciones con fecha anterior a la del pedido

**Decisión:** una devolución cuya `DATE(refunded_at) < DATE(created_at)` del
pedido asociado SHALL rechazarse a `rejected.csv` con
`reason = 'refund before order: <order_id>'`.

**Alternativa considerada:** aceptarla y atribuirla al día de `refunded_at`
(puede producir filas de solo-devolución en fechas anteriores al pedido).

**Motivo:** no es posible devolver un artículo antes de haberlo comprado;
el dato indica corrupción en el sistema de origen. Una devolución anterior al
pedido produciría `refunded_amount` en un día en que el pedido ni existía,
lo que es incoherente para Finanzas.

**Nota:** no hay ningún caso real en los datos actuales (días 1–7).

---

### D12: Rechazo de devoluciones con fecha en el futuro

**Decisión:** una devolución cuya `DATE(refunded_at)` sea posterior a la
**fecha de proceso** SHALL rechazarse a `rejected.csv` con
`reason = 'refund date in the future: <order_id>'`.

**Fecha de proceso:** se usa `MAX(_day)` = la última carpeta de día presente
en el inbox (`SELECT MAX(_day) FROM raw_orders`). Es el último día del que se
han recibido datos, calculable de forma determinista a partir del propio inbox.
No depende de `date('now')` ni del reloj del sistema, lo que garantiza que los
tests reproducen el mismo comportamiento independientemente del día de ejecución.

**Alternativa considerada:** (a) `date('now')` de SQLite (reloj del sistema);
(b) `MAX(DATE(created_at))` de los pedidos confirmados.

**Motivo:** (a) se descarta porque el reloj del sistema haría los tests
dependientes de la fecha de ejecución. (b) se descarta porque el último pedido
creado puede ser anterior al último día entregado; usar `MAX(created_at)`
marcaría como "futura" una devolución legítima fechada después del último
pedido pero dentro del periodo recibido. `MAX(_day)` refleja el periodo
realmente entregado y evita ese falso positivo con datos desconocidos.

**Nota:** no hay ningún caso real en los datos actuales (días 1–7).

---

### D13: Implementación en SQL + Python mínimo

**Decisión:** toda la lógica de agregación, rechazo y calidad se implementa
en SQL (SQLite). Python solo gestiona la ingesta (lectura de JSON → INSERT)
y la exportación (SELECT → CSV / JSON).

**Motivo:** sigue el patrón establecido en el proyecto. Mantener la lógica
en SQL facilita el razonamiento sobre los datos y la depuración.


## Revisión posterior al archivado (2026-12-29)

Decisiones tomadas tras la corrección externa. Sustituyen a lo que digan las
anteriores donde se contradigan; la especificación vigente es
`openspec/specs/customer-metrics/spec.md`.

### D14: Rechazo de devoluciones que superan el pedido

**Decisión:** las devoluciones de un pedido se recorren por fecha y la que
supera el importe pendiente se rechaza entera
(`refund exceeds order: <order_id>`). Cambia D9 y A9: el control de calidad se
mantiene, pero solo como red de seguridad.

**Motivo:** avisar en el informe dejaba cifras imposibles en la tabla: K-10148
sumaba 101.20 EUR devueltos de 92.00 y K-10155, 90.00 de 80.00.

**Alternativas descartadas:** recortar la devolución al importe pendiente
(inventa una cifra que no existe en origen) y rechazar todas las del pedido
(descarta también la primera, que es válida).

### D15: Una venta exige un pago cobrado

**Decisión:** `stg_sales` define una sola vez qué es una venta (no cancelada,
con pago `captured`, moneda conocida e importe informado) y la usan las tres
tablas y la validación de devoluciones. Cambia A14.

**Motivo:** A14 decía ser coherente con `daily_sales`, pero no comprobaba el
cobro: K-10062 sumaba 99.00 EUR con sus dos pagos fallidos.

### D16: `rejected.csv` recoge todo registro no usado

**Decisión:** se registran también los pedidos cancelados o sin cobrar, las
copias idénticas y las versiones antiguas. Cambia D2 y A2.

**Motivo:** el ticket pide saber qué registros no se usan y por qué. Como un
pedido válido puede aparecer por una copia descartada, ninguna tabla filtra
por `stg_rejected`.

## Aclaraciones sobre ambigüedades del ticket

Tres aclaraciones de la tabla de esta sección ya no están vigentes. Se mantienen
solo como registro de lo que se decidió al principio:

| Aclaración antigua | Qué decía                                                             | Qué vale ahora                                         |
|--------------------|-----------------------------------------------------------------------|--------------------------------------------------------|
| **A2**             | Las devoluciones duplicadas se descartan sin dejar constancia         | **D16**: también se anotan en `rejected.csv`           |
| **A9**             | Si se devuelve más de lo que costó el pedido, se suma y solo se avisa | **D14**: se rechaza la devolución que supera el pedido |
| **A14**            | Todo pedido confirmado cuenta como venta                              | **D15**: además tiene que haberse cobrado              |

Tabla original de aclaraciones:

| #   | Ambigüedad                                                                            | Opciones                                                                               | Decisión                       | Motivo                                                                                                                           |
|-----|---------------------------------------------------------------------------------------|----------------------------------------------------------------------------------------|--------------------------------|----------------------------------------------------------------------------------------------------------------------------------|
| A1  | ¿`metric_date` = fecha del pedido o fecha de la devolución?                           | (a) fecha del evento; (b) siempre fecha del pedido                                     | (a) fecha del evento (D1)      | Contabilidad registra por fecha de ocurrencia                                                                                    |
| A2  | ¿Duplicados de `refund_id` → rechazo o dedup silencioso?                              | (a) silencioso; (b) a `rejected.csv`                                                   | (a) silencioso (D2)            | Son reenvíos idempotentes, no errores de negocio                                                                                 |
| A3  | ¿Devolución sin pedido → rechazada o incluida con importe 0?                          | (a) rechazada; (b) incluida                                                            | (a) rechazada (D3)             | Sin pedido no hay gross para el control de calidad                                                                               |
| A4  | ¿Cliente sin registro en `customers.csv`?                                             | (a) `UNKNOWN`; (b) rechazar pedido                                                     | (a) `UNKNOWN` (D4)             | Importe válido; `UNKNOWN` es auditable                                                                                           |
| A5  | ¿Moneda de conversión de la devolución: la del pedido o la de la devolución?          | (a) moneda de la devolución; (b) moneda del pedido                                     | (b) moneda del pedido (D5)     | El ticket indica que `amount` viene "en la moneda del pedido"; `currency` del refund se ignora                                   |
| A6  | ¿`last_purchase_date` = MAX del día o MAX acumulado ≤ `metric_date`?                  | (a) MAX acumulado ≤ `metric_date`; (b) MAX del propio día                              | (a) MAX acumulado (D6)         | Filas de solo-devolución deben mostrar la última compra conocida                                                                 |
| A7  | ¿Cuándo redondear los importes EUR?                                                   | (a) al convertir, antes de agregar; (b) solo al exportar                               | (a) al convertir (D7)          | Evita acumulación de errores de punto flotante en el control `net = gross − refunded`                                            |
| A8  | ¿Devolución sobre pedido cancelado → rechazada o incluida?                            | (a) rechazada con razón explícita; (b) incluida (ya no hay gross pero se contabiliza)  | (a) rechazada (D8)             | Sin pedido confirmado no hay gross de referencia; incluirla crearía `net_amount` negativo sin causa visible                      |
| A9  | ¿Control `refunded_not_exceeds_gross` per-cliente o per-pedido?                       | (a) cambiar a per-pedido; (b) añadir tercer check per-pedido                           | (b) añadir tercer check (D9)   | Cambiar el check existente rompe su contrato; un tercer check es aditivo y expone K-10148 sin ocultar la perspectiva de cliente  |
| A10 | ¿Devolución con `amount < 0` → rechazada o ajuste contable?                           | (a) rechazada; (b) ajuste (reduce bruto)                                               | (a) rechazada (D10)            | Importe negativo es corrupción en origen; aceptarlo inflaría neto artificialmente                                                |
| A11 | ¿Devolución con `refunded_at < created_at` del pedido → rechazada o aceptada?         | (a) rechazada; (b) aceptada con atribución a `refunded_at`                             | (a) rechazada (D11)            | No se puede devolver antes de comprar; indica dato corrupto                                                                      |
| A12 | ¿"Fecha de proceso" para detectar fechas futuras: reloj del sistema o dato del inbox? | (a) `date('now')`; (b) `MAX(DATE(created_at))` de `stg_orders`                         | (b) dato del inbox (D12)       | Determinismo: los tests producen el mismo resultado sea cual sea el día de ejecución                                             |
| A13 | ¿Qué columnas adicionales puede tener `rejected.csv`?                                 | Mínimo `source`, `record_id`, `reason`                                                 | Añadir `day` para diagnóstico  | El ticket pide "como mínimo"; añadir ayuda a Finanzas                                                                            |
| A14 | ¿Pedidos con `status ≠ confirmed` se incluyen o ignoran?                              | (a) solo confirmed; (b) todos                                                          | (a) solo confirmed (D13)       | Coherencia con `daily_sales`                                                                                                     |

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