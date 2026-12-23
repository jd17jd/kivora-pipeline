# Tasks

## 1. Normalizar la ingesta de devoluciones

- [ ] 1.1 En `kivora/ingest.py`, `load_refunds`: leer el importe del campo
  `refund_amount` si está presente y, si no, de `amount` (nulo si falta
  ninguno), e insertarlo en la columna `raw_refunds.amount`. No añadir columnas
  nuevas. Verificar ejecutando `uv run python -m kivora --inbox data/inbox
  --reference data/reference --out output` sin que aborte y generando
  `output/daily_sales.csv`, `output/top_customers.csv` y
  `output/daily_customer_metrics.csv`.

## 2. Tests que fallen con el código roto

- [ ] 2.1 Añadir a `tests/test_pipeline.py` un test que ingiera una devolución
  en formato nuevo (campo `refund_amount` + `reason`) y afirme el importe
  resultante en `daily_customer_metrics.csv` con `pytest.approx(x, abs=0.005)`.
  La cifra esperada se calcula a partir de un registro real de
  `data/inbox/2026-09-08..10/refunds.json` y su tarifa de cambio; verificar el
  valor contra el dato antes de escribir el assert. Verificar que el test falla
  si se revierte el cambio de 1.1 (KeyError) y pasa con él.
- [ ] 2.2 Ampliar la prueba de extremo a extremo para que procese también los
  días en formato nuevo (incluir 08–10 en el rango de días del helper, p. ej.
  `ALL_DAYS`), afirmando que las cifras de los días en formato antiguo (01–07)
  no cambian. Verificar con `uv run python tasks.py test` en verde.

## 3. Documentación de origen

- [ ] 3.1 Actualizar la sección de `refunds.json` en `docs/sources.md` para
  describir los dos formatos admitidos (`amount` / `refund_amount`) y el campo
  `reason` como presente pero ignorado. Verificar que el documento coincide con
  los datos reales de los días 04–07 y 08–10.

## 4. Verificación integral

- [ ] 4.1 Ejecutar `uv run python tasks.py test` (verde) y `uv run python
  tasks.py check` (sin errores), y comprobar que
  `git diff kivora/ sql/ tests/` solo refleja los cambios de este ticket
  (SQL sin cambios).

## Workflow follow-up

- Archivar el cambio tras implementarlo y pasar la revisión, con `openspec
  archive`, que sincroniza el delta sobre `openspec/specs/customer-metrics/spec.md`.