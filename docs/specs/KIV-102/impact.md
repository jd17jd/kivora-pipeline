# KIV-102 · Análisis de impacto: nuevo formato de `refunds.json`

- **Ticket:** KIV-102 (abierto por Jorge Prieto, Plataforma, 2026-09-11)
- **Autor del análisis:** equipo de datos
- **Fecha:** 2026-12-23
- **Estado:** análisis previo — redactado *antes de tocar código, SQL o tests*
  (el ticket pide saber el impacto "antes de tocar nada").

> Material de trabajo ampliado: `docs/analysis/KIV-102-cambio-formato-refunds.md`
> y el cambio OpenSpec `openspec/changes/archive/2026-12-23-refunds-format-change/`.

---

## 1. Resumen ejecutivo

La tienda cambió el formato de `refunds.json` a partir del **8 de septiembre**. En
`data/inbox/` conviven ahora los dos formatos. El pipeline actual **no arranca con los
datos nuevos**: aborta con `KeyError: 'amount'` y **no genera ninguna salida** (ni siquiera
`daily_sales.csv` o `top_customers.csv`, que no dependen de devoluciones). Finanzas no
recibe nada.

El cambio real es mínimo en términos de negocio (un campo renombrado + un campo nuevo
descriptivo), pero la rotura es total porque la ingesta lee el nombre antiguo del campo con
acceso directo por clave.

Segundo hallazgo, igual de importante: **la suite de tests está en verde y no detecta el
fallo**, porque solo ejercita los días 01–07 (formato antiguo). Da un falso sentido de
seguridad.

---

## 2. El cambio de formato

| | Formato antiguo (días 04–07) | Formato nuevo (días 08–10) |
| --- | --- | --- |
| `refund_id` | texto | texto |
| `order_id` | texto | texto |
| `refunded_at` | ISO 8601 UTC | ISO 8601 UTC |
| **importe** | **`amount`** (número) | **`refund_amount`** (número) — *renombrado* |
| `currency` | texto ISO 4217 | texto ISO 4217 |
| **`reason`** | — | **nuevo**: texto libre, puede ser `null` |

- El renombrado `amount → refund_amount` es puramente nominal: mismo significado (importe
  devuelto en la moneda del pedido), mismo tipo.
- `reason` es informativo y no participa en ningún cálculo.

### Datos reales presentes hoy en `data/inbox/`

| Día | Registros | `amount` (antiguo) | `refund_amount` (nuevo) |
| --- | --- | --- | --- |
| 2026-09-04 | 6 | 6 | 0 |
| 2026-09-05 | 10 | 10 | 0 |
| 2026-09-06 | 8 | 8 | 0 |
| 2026-09-07 | 8 | 8 | 0 |
| 2026-09-08 | 5 | 0 | 5 |
| 2026-09-09 | 6 | 0 | 6 |
| 2026-09-10 | 4 | 0 | 4 |
| **Total bruto** | **47** | **32** | **15** |

Tras deduplicar por `refund_id` quedan **46** devoluciones (R-1006 aparece repetido en dos
días). Comprobado:

```bash
uv run python -c "import sqlite3; c=sqlite3.connect('output/warehouse.db'); \
print(c.execute('SELECT COUNT(*) FROM raw_refunds').fetchone()[0])"   # 46
```

---

## 3. Qué pasa hoy con los datos nuevos

Ejecutando la interfaz oficial:

```bash
uv run python -m kivora --inbox data/inbox --reference data/reference --out output
```

```
Traceback (most recent call last):
  ...
  File ".../kivora/ingest.py", line 53, in load_refunds
    [rid, r["order_id"], r["refunded_at"], r["amount"], r["currency"], day.name],
                                           ~^^^^^^^^^^
KeyError: 'amount'
```

El proceso aborta en la ingesta de devoluciones, **antes** de generar cualquier salida.
`daily_sales.csv` y `top_customers.csv`, que ni siquiera usan devoluciones, tampoco se
producen. Finanzas y Dirección Comercial se quedan sin datos.

### El falso verde de los tests

```bash
uv run python tasks.py test   # pasa en verde pese al crash en producción
```

Motivo: `tests/test_pipeline.py` fija el rango de días procesados a 01–07 (todos de formato
antiguo), por lo que el código nuevo **nunca se ejecuta en los tests**. `test_load_refunds`
afirma `total >= 31`: seguiría pasando aunque los días 08–10 estuvieran rotos. No hay
ningún caso que ingiera `refund_amount`.

---

## 4. Impacto por componente

| Componente | Fichero / ubicación | ¿Afectado? | Detalle |
| --- | --- | --- | --- |
| **Ingesta (rotura)** | `kivora/ingest.py` (`load_refunds`) | 🔴 **Sí — causa del fallo** | Lee `r["amount"]` por clave directa. Debe aceptar `refund_amount` además de `amount`. |
| **Esquema raw** | `kivora/ingest.py` (`raw_refunds`) | 🟡 Decisión | No tiene columna `reason`. Solo cambia si se decide persistir el motivo (ver decisión D2). |
| **Staging SQL** | `sql/staging_refunds.sql` | 🟢 No, si se normaliza en ingesta | Usa `raw_refunds.amount` en las reglas de rechazo y en `stg_refunds`. Si la ingesta sigue escribiendo la columna `amount`, no cambia. |
| **Métricas SQL** | `sql/daily_customer_metrics.sql` | 🟢 No | Trabaja sobre `stg_refunds.amount_eur`; no referencia nombres del JSON crudo. |
| **Rechazos SQL** | `sql/rejected.sql` | 🟢 No | Agnóstico al formato. |
| **Pipeline** | `kivora/pipeline.py` | 🟢 No | Orquestación; no toca nombres de campo. |
| **daily_sales / top_customers** | `sql/daily_sales.sql`, `sql/top_customers.sql` | 🟢 No | No usan devoluciones. |
| **Tests — fixtures** | `tests/test_pipeline.py` | 🟡 Cobertura | Todos los fixtures usan el formato antiguo. Falta un caso con `refund_amount` y `reason`. |
| **Tests — alcance** | `tests/test_pipeline.py` (`ALL_DAYS`) | 🟡 Cobertura | Fijado a 01–07: la integración no ve nunca el formato nuevo. |
| **Spec** | `openspec/specs/customer-metrics/spec.md` | 🔴 Sí | Enuncia los campos del refund; debe reflejar ambos formatos. |
| **Fuentes** | `docs/sources.md` | 🟡 Sí (hueco) | No documenta `refunds.json` en absoluto. |
| **Ticket histórico** | `docs/tickets/KIV-101.md` | ⚪ No tocar | Documenta el formato antiguo; es histórico. |

---

## 5. Impacto en las cifras de Finanzas

- **Hoy:** cero cifras — el pipeline no produce salida.
- **Tras la corrección:** `refund_amount` es semánticamente igual a `amount`, y `reason` no
  entra en ningún cálculo. Por tanto **las cifras de los días 04–07 no cambian** y las de
  **los días 08–10 se incorporan con la misma lógica** (conversión a EUR por moneda del
  pedido, dedup por `refund_id`, mismas reglas de rechazo D8/D10/D11/D12). No hay recálculo
  retroactivo ni cambio de definición.
