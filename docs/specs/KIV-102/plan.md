# KIV-102 · Plan de implementación

Orden de trabajo (el historial de git refleja la secuencia: análisis → spec → tests rojos →
implementación → respuesta al ticket).

> Plan operativo equivalente en
> `openspec/changes/archive/2026-12-23-refunds-format-change/tasks.md`.

---

## 1. Normalizar la ingesta de devoluciones

- [x] 1.1 En `kivora/ingest.py`, `load_refunds`: leer el importe de `refund_amount` si está
  presente y, si no, de `amount`, e insertarlo en la columna `raw_refunds.amount`. No añadir
  columnas nuevas. Verificar que `uv run python -m kivora` no aborta y genera
  `daily_sales.csv`, `top_customers.csv` y `daily_customer_metrics.csv`.

## 2. Tests que fallen con el código roto (rojo → verde)

- [x] 2.1 Añadir a `tests/test_pipeline.py` un test que ingiera una devolución en formato
  nuevo (`refund_amount` + `reason`) y afirme el importe resultante con
  `pytest.approx(x, abs=0.005)`. La cifra esperada se calcula a partir de un registro real
  de `data/inbox/2026-09-08..10/refunds.json` y su tarifa de cambio, **verificada contra el
  dato** antes de escribir el assert (R-1044 → 41.44 EUR). Comprobar que el test **falla**
  con el código anterior (`KeyError`) y **pasa** con 1.1.
- [x] 2.2 Ampliar la prueba de extremo a extremo para que procese también los días 08–10
  (rango del helper `ALL_DAYS`), afirmando que las cifras de los días 01–07 **no cambian**.

## 3. Documentación de origen

- [x] 3.1 Actualizar / añadir la sección de `refunds.json` en `docs/sources.md`: describir
  los dos formatos (`amount` / `refund_amount`) y el campo `reason` como presente pero
  ignorado. Verificar contra los datos reales de los días 04–07 y 08–10.

## 4. Spec

- [x] 4.1 Actualizar `openspec/specs/customer-metrics/spec.md` para enunciar el formato dual
  (vía el cambio OpenSpec, sincronizado al archivar).

## 5. Verificación integral (definición de "terminado")

- [x] 5.1 `uv run python tasks.py test` en verde (33 passed).
- [x] 5.2 `uv run python tasks.py check` sin errores.
- [x] 5.3 `uv run python -m kivora` procesa los 10 días y genera las salidas.
- [x] 5.4 `git diff` acotado a `kivora/`, `tests/` y documentación; SQL sin cambios.
- [x] 5.5 Responder el ticket en `docs/tickets/KIV-102.md`.

## Riesgos

- **Un tercer formato futuro vuelve a romper la ingesta** → el mapeo queda centralizado en
  un único punto de `load_refunds`, fácil de extender; el spec documenta los nombres
  admitidos.
- **Regresión silenciosa en días antiguos** → el escenario de convivencia y la prueba de
  extremo a extremo con días 01–10 fijan que las cifras antiguas no cambian.
- **Fixture con cifra equivocada** → la cifra esperada se calcula del dato real de inbox y
  su tarifa de cambio antes del assert (tolerancia `abs=0.005`).
