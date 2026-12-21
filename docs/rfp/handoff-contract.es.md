# Contrato del handoff a la Parte 2 (versión 1.0)

> _English version: [handoff-contract.md](./handoff-contract.md)._

Lo que la Parte 1 deja listo para que la Parte 2 (borradores) empiece **sin volver a leer el PDF**. Los modelos están en [`handoff.py`](../../services/api/app/modules/rfp/handoff.py) y el esquema JSON, generado de ellos, en [`handoff-schema.json`](./handoff-schema.json): un test comprueba que coinciden.

## Dónde está y cómo se consume

- **Dónde:** en la fila del ticket, en PostgreSQL: `rfp_tickets.handoff_status` y `rfp_tickets.handoff_payload` (JSONB). No hay otra API ni otra cola.
- **Cuándo:** el nodo `persist_and_handoff` lo escribe **en la misma transacción** que `status = analisis_completo`, los metadatos y las secciones. Si existe el payload, existe todo lo demás.
- **Qué lee la Parte 2:** los tickets con `status = 'analisis_completo'` y `handoff_status = 'pending'`. Al empezar, pasa `handoff_status` a `consumed` en la misma transacción en la que reclama el ticket, para que dos consumidores no lo tomen a la vez.
- **Un ticket descartado o fallido no tiene handoff:** las dos columnas están a `NULL`.

## Campos

| Campo | Qué es |
|---|---|
| `contract_version` | `"1.0"`. La Parte 2 tiene que rechazar una versión que no conoce |
| `ticket_id` | Identificador interno del ticket |
| `rfp_id` | Referencia que trae el documento, o `null` |
| `metadata` | `client_name`, `client_hq` (`España` o `Miami`), `currency` (`EUR` o `USD`, siempre la de la sede), `services_requested`, `scope`, `deadline` (tal como lo escribe el cliente), `budget_range` y `departments_needed` |
| `departments[]` | Un elemento por departamento activo: `department_id`, `name`, `owner`, `key_aspects`, `open_questions` y `source_excerpts` |
| `departments[].key_aspects[]` | `aspect` (clave), `label`, `value` y `source_ids` (los fragmentos que lo sostienen) |
| `departments[].source_excerpts[]` | `id`, `start`, `end` y `preview` (160 caracteres como máximo) |
| `overview` | Dos o tres frases para Ventas |
| `workstreams[]` | Qué pedir a quién: `department_id`, `name`, `owner`, `request` y `asks` |
| `open_questions[]` | Lo que falta y no es de un solo departamento |
| `conflicts[]` | Contradicciones sin resolver: `topic`, `description` y `values` (`source`, `value`) |
| `unmapped_requests[]` | Lo que pide la RFP y ningún departamento ofrece: `request` y `reason` |

## Garantías

- Lo que la RFP no dice es `null`, una lista vacía o una pregunta abierta. Nunca un valor estimado.
- Cada cifra de un `key_aspects[].value` está en los fragmentos que cita. Las de `overview`, `request` y `asks` están en los datos que recibió el sintetizador.
- `owner` sale del vocabulario compartido (`nexova_shared.rfp`), no del modelo.
- `start` y `end` son posiciones en el Markdown guardado junto al PDF (`data/raw/rfp/<ticket_id>.md`): `texto[start:end]` es el fragmento completo.
- Los conflictos se entregan tal cual. Arbitrarlos es trabajo de la Parte 3.

## Ejemplo (datos ficticios)

```json
{
  "contract_version": "1.0",
  "ticket_id": "0a6b4f5e-3c1d-4f55-9a53-6f0d9b1c7e10",
  "rfp_id": null,
  "metadata": {
    "client_name": "Almendra Logística S.L.",
    "client_hq": "España",
    "currency": "EUR",
    "services_requested": ["Selección de jefes de almacén"],
    "scope": ["7 puestos"],
    "deadline": null,
    "budget_range": null,
    "departments_needed": ["seleccion"]
  },
  "departments": [
    {
      "department_id": "seleccion",
      "name": "Talent Selection Operations",
      "owner": "Javier Almeida",
      "key_aspects": [
        {"aspect": "roles", "label": "Roles a cubrir", "value": "7 jefes de almacén.", "source_ids": ["F2"]}
      ],
      "open_questions": ["¿Qué plazo espera el cliente para cubrir los puestos?"],
      "source_excerpts": [{"id": "F2", "start": 120, "end": 168, "preview": "- Selección de 7 jefes de almacén"}]
    }
  ],
  "overview": "Almendra Logística pide una propuesta para cubrir 7 puestos de jefe de almacén.",
  "workstreams": [
    {
      "department_id": "seleccion",
      "name": "Talent Selection Operations",
      "owner": "Javier Almeida",
      "request": "Preparar el planteamiento para cubrir 7 puestos de jefe de almacén.",
      "asks": ["Estimar el tiempo de cierre."]
    }
  ],
  "open_questions": ["¿Con qué presupuesto cuenta el cliente? El documento no lo indica."],
  "conflicts": [],
  "unmapped_requests": []
}
```

## Cambiar el contrato

Añadir, quitar o cambiar el significado de un campo obliga a subir `HANDOFF_CONTRACT_VERSION`, regenerar `handoff-schema.json` y actualizar este documento. Los modelos prohíben campos desconocidos (`extra="forbid"`), así que un cambio sin versión falla en los tests.
