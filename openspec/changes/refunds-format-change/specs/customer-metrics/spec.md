# Spec Delta

## MODIFIED Requirements

### Requirement: Ingesta de devoluciones

El pipeline SHALL leer `refunds.json` de cada subcarpeta de `--inbox` que
contenga ese fichero. Los días sin devoluciones no traen el fichero; su
ausencia no es un error.

Cada elemento del JSON tiene los campos `refund_id`, `order_id`,
`refunded_at` (ISO 8601 UTC), el importe de la devolución (número) y
`currency` (ISO 4217). El importe viene en uno de dos nombres de campo según
el formato de la entrega:

- formato antiguo (hasta el 7 de septiembre de 2026): campo `amount`;
- formato nuevo (desde el 8 de septiembre de 2026): campo `refund_amount`.

El pipeline SHALL aceptar ambos formatos y leer el importe del campo presente,
sin que el nombre del campo de origen afecte a ninguna cifra de salida. El
formato nuevo puede incluir además un campo `reason` (texto, puede ser `null`);
el pipeline SHALL ignorarlo: no participa en ninguna métrica ni en los ficheros
de salida.

#### Scenario: Día sin refunds.json

- **WHEN** la carpeta `data/inbox/2026-09-07/` no contiene `refunds.json`
- **THEN** el pipeline termina con código 0 y no hay registros de ese día
  en `rejected.csv` atribuibles a devoluciones ausentes

#### Scenario: Devolución en formato nuevo con `refund_amount` y `reason`

- **WHEN** un elemento de `refunds.json` trae el importe en el campo
  `refund_amount` en lugar de `amount` y además un campo `reason`
- **THEN** el pipeline lo ingiere sin error y usa el valor de `refund_amount`
  como importe de la devolución
- **AND** el campo `reason` no aparece en `daily_customer_metrics.csv` ni
  influye en `refunded_amount`, `refunds_count`, `net_amount` ni en ninguna
  otra cifra de salida

#### Scenario: Conviven ambos formatos en el mismo inbox

- **WHEN** el inbox contiene días en formato antiguo (`amount`) y días en
  formato nuevo (`refund_amount`)
- **THEN** el pipeline procesa todos los días y las cifras de los días en
  formato antiguo son idénticas a las que producía antes del cambio de formato