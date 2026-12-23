# Kivora pipeline

Pipeline diario de ventas de la tienda online Kivora. Procesa los pedidos, clientes y pagos de `data/inbox/` y genera dos tablas de negocio en `output/`.

## Salida

- `output/daily_sales.csv` — ventas por día y país, en EUR. Consumidor: Dirección Comercial. Contrato: `docs/data-contracts/daily_sales.md`.
- `output/top_customers.csv` — los diez clientes que más han comprado.

## Comandos

```bash
uv run python tasks.py run     # ejecuta el pipeline sobre data/inbox/
uv run python tasks.py test    # ejecuta los tests (pytest)
uv run python tasks.py check   # comprobaciones básicas sobre output/
```

## Interfaz de ejecución (no se puede cambiar)

```bash
uv run python -m kivora --inbox data/inbox --reference data/reference --out output
```

Los tres argumentos tienen esos valores por defecto.

## Estructura

- `kivora/` — código del pipeline (`__main__.py`, `ingest.py`, `pipeline.py`, `check.py`)
- `sql/` — transformaciones SQL (SQLite): `staging.sql`, `daily_sales.sql`, `top_customers.sql`
- `data/inbox/` — entregas de la tienda; **no se modifican nunca**
- `data/reference/` — tablas de referencia (`fx_rates.csv`: tipos de cambio a EUR)
- `output/` — salida del pipeline (regenerable; no incluir en commits)
- `tests/` — tests pytest

## Restricciones

- `data/inbox/` y `deliveries/` **no se tocan nunca**. Los problemas de los datos se resuelven en el pipeline.
- Los importes de entrada **no vienen en euros**: pueden ser EUR, GBP o USD. La conversión a EUR se hace en el pipeline usando `data/reference/fx_rates.csv` (`importe × rate_to_eur`).
- Solo se usa la biblioteca estándar de Python (SQLite incluido), más `tzdata` y `pytest`. No añadir otras dependencias.

## Convenciones de tests

- Idioma: docstrings y comentarios en español; nombres de función y claves de JSON/SQL en inglés (son identificadores).
- `import` al inicio del archivo, nunca dentro de funciones.
- Cada test debe **fallar con el código roto**: usa valores exactos esperados, no `>=` ni `!=` que pasarían con cualquier número.
- Datos reales de `data/inbox/` siempre que existan; verifica la cifra contra los datos antes de afirmarla (no te fíes de números propuestos por el agente). Usa fixtures solo para casos que no existen en inbox (p. ej. `country=UNKNOWN`).
- Si una fila no debe existir, afírmalo (`assert row is None`); no uses `if row:`, que hace pasar el test en vacío.
- Tolerancia monetaria: compara importes con `pytest.approx(x, abs=0.005)`.

## Cuándo está terminado un trabajo

- `uv run python tasks.py test` pasa en verde.
- `uv run python tasks.py check` no reporta errores.
- `git diff kivora/ sql/ tests/` refleja solo los cambios del ticket.
