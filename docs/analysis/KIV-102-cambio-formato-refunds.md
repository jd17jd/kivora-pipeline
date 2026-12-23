# KIV-102 · Especificación del cambio y análisis de impacto: nuevo formato de `refunds.json`

- **Ticket:** KIV-102 (abierto por Jorge Prieto, Plataforma, 2026-09-11)
- **Autor del análisis:** equipo de datos
- **Fecha:** 2026-12-23
- **Estado:** análisis previo — *no se ha tocado código, SQL ni tests* (el ticket pide saber el impacto "antes de tocar nada")

---

## 1. Resumen ejecutivo

La tienda cambió el formato de `refunds.json` a partir del **8 de septiembre**. En `data/inbox/`
conviven ahora los dos formatos. El pipeline actual **no arranca con los datos nuevos**: aborta con
`KeyError: 'amount'` y **no genera ninguna salida** (ni siquiera `daily_sales.csv` o
`top_customers.csv`, que no dependen de devoluciones). Finanzas no recibe nada.

El cambio real es mínimo en términos de negocio (un campo renombrado + un campo nuevo descriptivo),
pero la rotura es total porque la ingesta lee el nombre antiguo del campo con acceso directo por clave.

Un segundo hallazgo, igual de importante: **la suite de tests está en verde y no detecta el fallo**,
porque solo ejercita los días 01–07 (formato antiguo). Da un falso sentido de seguridad.

---

## 2. El cambio de formato

| | Formato antiguo (días 04–07) | Formato nuevo (días 08–10) |
| --- | --- | --- |
| `refund_id` | ✅ texto | ✅ texto |
| `order_id` | ✅ texto | ✅ texto |
| `refunded_at` | ✅ ISO 8601 UTC | ✅ ISO 8601 UTC |
| **importe** | **`amount`** (número) | **`refund_amount`** (número) — *renombrado* |
| `currency` | ✅ texto ISO 4217 | ✅ texto ISO 4217 |
| **`reason`** | — | **nuevo**: texto libre, puede ser `null` |

- El renombrado `amount → refund_amount` es puramente nominal: mismo significado (importe devuelto en
  la moneda del pedido), mismo tipo.
- `reason` es descriptivo (motivo de la devolución: "talla incorrecta", "cambio de opinión",
  `null`, …). **Ninguna métrica actual lo usa.**
- Los ficheros antiguos no se reenviarán: la convivencia de formatos es permanente.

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
| **Total** | **47** | **32** | **15** |

Ningún fichero mezcla ambos campos en el mismo registro: el formato es por día.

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

- **Punto de fallo:** `kivora/ingest.py:53`, acceso directo `r["amount"]`.
- **Momento:** al llegar al primer registro de formato nuevo (R-1033, día 2026-09-08). Los días 04–07
  se procesan sin problema; la excepción salta en el día 08.
- **Consecuencia:** `pipeline.run()` no captura la excepción → el proceso termina con **código de
  salida ≠ 0** y **no se ejecuta ninguna transformación SQL ni ninguna exportación**. En `output/`
  no se escribe *ningún* CSV ni `quality_report.json`. El fallo en devoluciones tumba también las
  salidas que no tienen nada que ver con ellas (`daily_sales.csv`, `top_customers.csv`).

### El falso verde de los tests

```bash
uv run python tasks.py test   # 28 passed
```

La suite pasa **a pesar** del crash en producción. Motivo: `tests/test_pipeline.py:90` define

```python
ALL_DAYS = [f"2026-09-0{i}" for i in range(1, 8)]   # solo 01..07
```

y `full_inbox()` (`:93`) copia únicamente esos 7 días —todos de formato antiguo— al `tmp_path`. El
código nuevo **nunca se ejecuta en los tests**. `test_load_refunds` (`:132`) afirma `total >= 31` y
obtiene 32 con los días 01–07; seguiría pasando aunque los días 08–10 estuvieran rotos. No hay
ninguna cobertura del formato nuevo ni del campo `reason`.

---

## 4. Análisis de impacto por componente

| Componente | Fichero / ubicación | ¿Afectado? | Detalle |
| --- | --- | --- | --- |
| **Ingesta (rotura)** | `kivora/ingest.py:46-54` (`load_refunds`) | 🔴 **Sí — causa del fallo** | Lee `r["amount"]` por clave directa. Debe aceptar `refund_amount` además de `amount`. |
| **Esquema raw** | `kivora/ingest.py:40` | 🟡 Decisión | `raw_refunds` no tiene columna `reason`. Solo cambia si se decide persistir el motivo. |
| **Staging SQL** | `sql/staging_refunds.sql` | 🟢 No, si se normaliza en ingesta | Usa la columna `raw_refunds.amount` en todas las reglas de rechazo y en `stg_refunds`. Si la ingesta sigue escribiendo la columna con nombre `amount`, este SQL **no cambia**. |
| **Métricas SQL** | `sql/daily_customer_metrics.sql` | 🟢 No | Trabaja sobre `stg_refunds.amount_eur`; no referencia nombres de campo del JSON crudo. |
| **Rechazos SQL** | `sql/rejected.sql` | 🟢 No | Agnóstico al formato. |
| **Pipeline** | `kivora/pipeline.py` | 🟢 No | Orquestación; no toca nombres de campo. (Opcional: podría envolver la ingesta para no tumbar las demás salidas, pero no es parte de este cambio.) |
| **Tests — fixtures** | `tests/test_pipeline.py` (23 usos de `"amount"`) | 🟡 Cobertura | Todos los fixtures usan el formato antiguo. Siguen siendo válidos si la ingesta soporta ambos, pero **falta** un test con formato nuevo y con `reason`. |
| **Tests — alcance** | `tests/test_pipeline.py:90` (`ALL_DAYS`) | 🟡 Cobertura | Fijado a días 01–07: la integración no ve nunca el formato nuevo. Hay que ampliarlo o añadir un caso que cubra 08–10. |
| **Spec (autoritativa)** | `openspec/specs/customer-metrics/spec.md:17-18` | 🔴 Sí | Dice que cada elemento tiene campos `… amount … currency`. Debe reflejar ambos formatos (`amount`/`refund_amount` + `reason` opcional). |
| **Fuentes** | `docs/sources.md` | 🟡 Sí (hueco) | No documenta `refunds.json` en absoluto (solo orders/customers/payments). Conviene añadir la sección con el formato dual. |
| **Ticket histórico** | `docs/tickets/KIV-101.md` | ⚪ No tocar | Documenta el formato antiguo; es histórico. Queda como estaba. |
| **Informe de decisiones** | `docs/report.md:23` (D5) | 🟡 Menor | Cita `amount` "en la moneda del pedido". Conviene una nota de que ahora puede llamarse `refund_amount`. |
| **Contrato `daily_sales`** | `docs/data-contracts/daily_sales.md` | 🟢 No | No depende de devoluciones (0 referencias). |
| **Salida `daily_sales` / `top_customers`** | `output/` | 🟢 Sin cambio de contenido | Solo afectadas hoy porque el crash impide generarlas; una vez corregido, idénticas. |

---

## 5. Especificación del cambio propuesto

> Alcance mínimo que respeta la arquitectura existente. La corrección vive donde está la invariante
> (la ingesta normaliza el formato crudo); el resto del pipeline no se entera del cambio.

### 5.1 Ingesta — normalizar el nombre del importe (obligatorio)

En `kivora/ingest.load_refunds`, leer el importe de forma tolerante al formato:

- usar `refund_amount` si está presente, en caso contrario `amount`;
- seguir insertando el valor en la **misma columna `amount`** de `raw_refunds`.

Con esto, `sql/staging_refunds.sql` y `sql/daily_customer_metrics.sql` **no se modifican**. Es la
superficie de cambio más pequeña y mantiene una única representación interna.

### 5.2 Campo `reason` (decisión de negocio — ver §8)

`reason` no interviene en ninguna métrica de KIV-101 (`orders_count`, `gross`, `refunded`, `net`,
`refunds_count`, `last_purchase_date`) ni en `daily_sales`/`top_customers`.

- **Opción A (recomendada por defecto):** ignorarlo. No añade columna a `raw_refunds` ni a ninguna
  salida. Es coherente con "resolver en el pipeline solo lo que afecta a las cifras".
- **Opción B:** persistirlo en `raw_refunds` (columna `reason`) para trazabilidad, sin exponerlo en
  los CSV de negocio. Requiere tocar `kivora/ingest.py:40` y la inserción.
- **Opción C:** exponerlo a Finanzas. Solo si lo piden explícitamente (nuevo requisito, no es KIV-102).

### 5.3 Tests (obligatorio para evitar regresión del falso verde)

- Añadir un fixture/caso de **formato nuevo** (`refund_amount` + `reason`, incluido `reason: null`)
  que verifique que se ingiere y convierte igual que el antiguo (valor exacto esperado).
- Ampliar el alcance de integración (`ALL_DAYS` o un test dedicado) para que cubra los días 08–10 y
  afirme el total real de 47 devoluciones ingeridas, no `>= 31`.

### 5.4 Documentación (obligatorio)

- `openspec/specs/customer-metrics/spec.md:17-18`: enunciar el formato dual.
- `docs/sources.md`: añadir sección `refunds.json` con ambos formatos y la nota sobre convivencia.
- `docs/report.md` (D5): nota breve sobre el renombrado.
- `docs/tickets/KIV-102.md`: completar "Notas del equipo de datos" y "Respuesta" con la conclusión.

---

## 6. Impacto en las cifras de Finanzas

- **Hoy:** cero cifras — el pipeline no produce salida.
- **Tras la corrección:** `refund_amount` es semánticamente igual a `amount`, y `reason` no entra en
  ningún cálculo. Por tanto **las cifras de los días 04–07 no cambian** y las de **los días 08–10 se
  incorporan con la misma lógica** (conversión a EUR por moneda del pedido, dedup por `refund_id`,
  mismas reglas de rechazo D8/D10/D11/D12). No hay recálculo retroactivo ni cambio de definición.
- Respuesta directa a Finanzas: *el cambio no altera cómo se calculan las cifras; solo hay que
  adaptar la lectura del fichero para que el importe nuevo se recoja. El motivo (`reason`) es
  informativo y no afecta a los importes.*

---

## 7. Plan de validación (criterios de aceptación)

1. `uv run python -m kivora --inbox data/inbox --reference data/reference --out output` termina con
   **código 0** y genera los cuatro CSV + `quality_report.json`.
2. `raw_refunds` contiene **47** devoluciones; las 15 de los días 08–10 están presentes.
3. Un refund de formato nuevo con importe en divisa (p. ej. R-1044, GBP) se convierte a EUR igual que
   uno antiguo equivalente (valor exacto comprobado contra `data/inbox/`).
4. Las reglas de rechazo (D8/D10/D11/D12) siguen aplicándose a los días 08–10.
5. `uv run python tasks.py test` en verde **con** el nuevo caso de formato nuevo incluido.
6. `uv run python tasks.py check` sin errores.
7. `git diff` acotado a `kivora/`, `sql/` (si aplica), `tests/` y docs.

---

## 8. Decisiones abiertas / riesgos

- **D-KIV102-1 — ¿Se persiste/expone `reason`?** Recomendación: Opción A (ignorar) salvo que Finanzas
  lo pida. Es la única decisión con contenido de negocio; el resto es mecánico.
- **Riesgo de regresión silenciosa:** mientras `ALL_DAYS` siga fijado a 01–07, cualquier rotura
  futura del formato nuevo volverá a pasar inadvertida en verde. La ampliación de cobertura (§5.3) es
  parte del cambio, no un extra.
- **Robustez de ingesta:** la causa raíz es el acceso por clave directa a un nombre de campo volátil.
  La normalización en ingesta (§5.1) es la defensa correcta; no procede añadir configuración ni capas
  especulativas para formatos que no existen.
