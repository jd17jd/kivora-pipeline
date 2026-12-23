# Kivora. Pipeline de ventas

> **Práctica final del módulo Desarrollo asistido por agentes.**
> Enunciado en [`assignment.md`](assignment.md): Leer antes de empezar.

**Kivora** es una tienda online de moda y complementos con clientes en España y
en el resto de Europa, Reino Unido y Estados Unidos. Cada día la tienda deja en
`data/inbox/` una carpeta con los pedidos, clientes y pagos del día.

Este repositorio contiene el **pipeline diario de ventas** del equipo de datos.
Éste toma esas carpetas, resuelve (limpia) los problemas de los datos de entrada
y produce las tablas de negocio que consume el resto de la empresa.

Todo el trabajo se ha desarrollado **con agentes de código**, usando **Claude Code**
como herramienta principal.


El trabajo se ha organizado alrededor de tres peticiones de negocio
(`docs/tickets/`):
1. **KIV-100**: la incorporación inicial al pipeline sobre un código ya existente
2. **KIV-101**: la tabla de métricas por cliente y devoluciones
3. **KIV-102**: un cambio de formato en las devoluciones. 

Las decisiones de diseño y su justificación están en `docs/`,
la revisión final del código, en [`docs/review.md`](docs/review.md).



## Entradas:
### `data/inbox/`

Cada día es una carpeta `data/inbox/AAAA-MM-DD/` con las fuentes de ese día.
El formato completo de cada fichero está en [`docs/sources.md`](docs/sources.md):

| Fichero         | Qué contiene                                                                           |
|-----------------|----------------------------------------------------------------------------------------|
| `orders.csv`    | Pedidos: cliente, fechas (UTC), estado (`confirmed`/`cancelled`), moneda e importe     |
| `customers.csv` | Clientes: nombre, país (ISO, puede venir vacío) y fecha de alta                        |
| `payments.csv`  | Pagos de cada pedido: método, estado (`captured`/`failed`) e importe                   |
| `refunds.json`  | Devoluciones: pedido, momento (UTC), importe y moneda. Solo en los días que las tienen |

Los importes vienen en la moneda del pedido (EUR, GBP o USD), las fechas en UTC 
y algunos campos pueden faltar o venir vacíos.

**Esta carpeta no se modifica nunca**, toda la limpieza ocurre en el pipeline.

### `data/reference/`

Tablas de referencia. `fx_rates.csv` contiene los tipos de cambio para convertir cada moneda a EUR.



## Qué produce el pipeline

A partir de `data/inbox/` y de los tipos de cambio de `data/reference/`, el  pipeline escribe en `output/`:

| Salida                       | Qué contiene                                                                                                         | Consumidor                    |
|------------------------------|----------------------------------------------------------------------------------------------------------------------|-------------------------------|
| `daily_sales.csv`            | Ventas por día y país, en EUR. Contrato: [`docs/data-contracts/daily_sales.md`](docs/data-contracts/daily_sales.md). | Dirección Comercial           |
| `top_customers.csv`          | Los diez clientes que más han comprado, en EUR.                                                                      | Dirección Comercial           |
| `daily_customer_metrics.csv` | Por cliente y día: pedidos, importe bruto, devuelto y neto, nº de devoluciones y fecha de la última compra, en EUR.  | Finanzas (Control de Gestión) |
| `rejected.csv`               | Registros descartados (moneda no convertible, importe nulo, devoluciones inválidas…) con su motivo.                  | Equipo de datos               |
| `quality_report.json`        | Resultado de los controles de calidad sobre la salida.                                                               | Equipo de datos               |



## Cómo funciona el pipeline

![Diagrama del pipeline Kivora](docs/images/kivora_pipeline_estado_actual.png)

### Pasos

| Paso                         | Responsable                      | Qué hace                                                                                                                                                                                            |
|------------------------------|----------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| 1. Arranque                  | `kivora/__main__.py:19-27`       | Lee los argumentos y arranca el pipeline                                            |
| 2. Base de datos             | `kivora/pipeline.py:91-95`       | Crea la base SQLite y registra `madrid_date` (UTC → `Europe/Madrid`)                |
| 3. Ingesta raw               | `kivora/ingest.py:20-36`         | Carga pedidos, clientes y pagos de cada día como texto                              |
| 4. Ingesta de devoluciones   | `kivora/ingest.py:38-60`         | Carga `refunds.json`, deduplicando por `refund_id`                                  |
| 5. Carga de referencia       | `kivora/ingest.py:62-66`         | Carga los tipos de cambio (`fx_rates.csv`)                                          |
| 6. Staging                   | `sql/staging.sql`                | Deduplica, castea tipos y rechaza pedidos sin moneda convertible o importe nulo     |
| 7. `daily_sales`             | `sql/daily_sales.sql`            | Ventas por día y país en EUR (día en Madrid, país `UNKNOWN` si falta)               |
| 8. `top_customers`           | `sql/top_customers.sql`          | Top 10 de clientes por compra, en EUR                                               |
| 9. Staging de devoluciones   | `sql/staging_refunds.sql`        | Valida las devoluciones y las convierte a EUR; las inválidas se rechazan            |
| 10. `daily_customer_metrics` | `sql/daily_customer_metrics.sql` | Métricas por cliente y día: pedidos, bruto, devuelto, neto y última compra, en EUR  |
| 11. `rejected`               | `sql/rejected.sql`               | Reúne todo lo rechazado con su motivo                                               |
| 12. Exportación              | `kivora/pipeline.py:102-103`     | Escribe los cuatro CSV de salida                                                    |
| 13. Informe de calidad       | `kivora/pipeline.py:53-85,104`   | Pasa tres controles de calidad y escribe `quality_report.json`                      |



## Cómo se ejecuta

```bash
uv run python tasks.py run
```



## Cómo se prueba

```bash
uv run python tasks.py test    # tests (pytest)
uv run python tasks.py check   # comprobaciones básicas sobre output/
```

Los tests usan los datos reales de `data/inbox/` (y fixtures para los casos que
no aparecen en ellos) con valores exactos esperados, de modo que fallen si el
código se rompe. El trabajo está terminado cuando `test` pasa en verde y `check`
no reporta errores.



## Cómo se trabaja en el proyecto con el agente

El desarrollo se apoya en agentes de código (**Claude Code**) y se gestiona con
el framework **OpenSpec** (carpeta `openspec/`): cada cambio se especifica antes
de escribir código. El ciclo de un cambio es:

| Fase del ciclo | Comando                    | Quién actúa | Qué ocurre                                                   |
|----------------|----------------------------|-------------|--------------------------------------------------------------|
| 1. Proponer    | `/openspec-propose`        | IA          | Redacta los artefactos del change (specs, plan, decisiones)  |
| 2. Revisar     | —                          | Persona     | Lees, corriges y apruebas la propuesta antes de tocar código |
| 3. Aplicar     | `/openspec-apply-change`   | IA          | Escribe el código que implementa el change aprobado          |
| 4. Archivar    | `/openspec-archive-change` | IA          | Cierra el change; sus specs pasan a `openspec/specs/`        |

El trabajo completo está organizado por fases:

1. **Fases.** El trabajo avanza en fases ordenadas, cada una apoyada en la
   anterior (descritas en [`assignment.md`](assignment.md)).
2. **Análisis inicial.** Antes de tocar código se analiza el pipeline existente
   en **modo plan** (solo lectura), y el resultado se recoge en `docs/`.
3. **Preparación del agente.** Se configura el agente mediante extensiones
   (OpenSpec, convenciones de [`CLAUDE.md`](CLAUDE.md), etc.).
4. **Implementación por tickets.** Cada petición de negocio (`docs/tickets/`) se
   desarrolla como un change de OpenSpec, con sus decisiones documentadas.
5. **Validación de cada cambio.** Cada change se revisa y valida con **la persona
   en el bucle** (_human in the loop_), tests y las comprobaciones de `check`.
6. **Archivado.** Los changes completados se archivan en OpenSpec y sus specs
   pasan a `openspec/specs/`.
7. **Revisión final independiente.** El trabajo completo lo revisa un **agente
   revisor independiente** de la sesión que escribió el código (un subagente
   equivalente a `/code-review`). Cada hallazgo se anota en
   [`docs/review.md`](docs/review.md) con su gravedad, la decisión (aceptado o
   rechazado) y el motivo, y se aplican los cambios aceptados.



## Preparar el entorno

Se necesitan [uv](https://docs.astral.sh/uv/), Git y Claude Code. `uv`
descarga Python 3.12 si no está instalado.

```bash
uv sync
uv run python tasks.py setup
uv run python tasks.py run
uv run python tasks.py test
```



## Tareas

| Orden                       | Qué hace                                                    |
|-----------------------------|-------------------------------------------------------------|
| `python tasks.py setup`     | Comprueba la versión de Python y las dependencias           |
| `python tasks.py run`       | Ejecuta el pipeline sobre `data/inbox/` y escribe `output/` |
| `python tasks.py test`      | Ejecuta los tests                                           |
| `python tasks.py check`     | Comprobaciones básicas sobre `output/`                      |
| `python tasks.py deliver N` | Recibe la entrega `N` de la tienda                          |
| `python tasks.py reset`     | Borra `output/`                                             |



## Interfaz de ejecución

El equipo de Plataforma lanza el pipeline así, y esta interfaz **no se puede cambiar**:

```bash
uv run python -m kivora --inbox data/inbox --reference data/reference --out output
```

Las tres opciones tienen esos valores por defecto.



## Estructura

```text
kivora-pipeline/
├── kivora/                 código del pipeline
│   ├── __main__.py         punto de entrada (python -m kivora)
│   ├── ingest.py           carga las fuentes en SQLite sin limpiarlas
│   ├── pipeline.py         orquesta la carga, el SQL y la exportación
│   └── check.py            comprobaciones básicas de output/
├── sql/                    transformaciones en SQL (SQLite)
├── tests/                  tests (pytest)
├── data/
│   ├── inbox/              entregas de la tienda: no se modifican nunca
│   └── reference/          tablas de referencia (tipos de cambio)
├── deliveries/             entregas futuras, para python tasks.py deliver
├── docs/
│   ├── sources.md          formato de cada fuente
│   ├── data-contracts/     qué garantiza cada tabla de salida
│   ├── tickets/            peticiones de negocio
│   └── review.md           revisión del código (Fase 6)
├── assignment.md           enunciado de la práctica
└── tasks.py                lanzador de tareas
```

Solo se usa la biblioteca estándar de Python (SQLite incluido), más
`tzdata` para las zonas horarias en Windows y `pytest` para los tests.
