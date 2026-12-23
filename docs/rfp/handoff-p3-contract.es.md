# Contrato del paso a la Parte 3 (versión 1.0)

> _English version: [handoff-p3-contract.md](./handoff-p3-contract.md)._

Lo que la Parte 2 deja listo para la aprobación por departamento de la Parte 3. Los modelos están en [`response_handoff.py`](../../services/api/app/modules/rfp/response_handoff.py) y el esquema JSON, generado de ellos, en [`handoff-p3-schema.json`](./handoff-p3-schema.json): un test comprueba que coinciden.

## Dónde está y cómo se consume

- **Dónde:** `rfp_tickets.handoff_p3_status` y `rfp_tickets.handoff_p3_payload` (JSONB).
- **Cuándo:** el nodo `synthesize_p3` lo escribe cuando **todas** las secciones han terminado, en la misma transacción que cierra la corrida. Si una sección falla por una causa técnica, no hay paso a la Parte 3.
- **Qué lee la Parte 3:** los tickets con `handoff_p3_status = 'ready'`. Al reclamar uno, lo pasa a `consumed` en esa misma transacción.
- **Los dos resultados llegan con `ready`:** todo aprobado (`needs_human_review = false`; el ticket sigue en `en_evaluacion`) o alguna sección pendiente de una persona (`true`; el ticket está en `needs_human_review`).

## Campos

| Campo | Qué es |
|---|---|
| `contract_version` | `"1.0"`. Hay que rechazar una versión desconocida |
| `ticket_id`, `rfp_id` | Los de la Parte 1 |
| `client_name`, `client_hq`, `currency` | Del handoff de la Parte 1. `null` si la RFP no lo dice; sin sede no hay moneda |
| `needs_human_review` | Alguna sección agotó sus iteraciones |
| `departments[]` | Una por departamento activo, en el orden del handoff de la Parte 1 |
| `departments[].department_id`, `name`, `owner` | Del vocabulario compartido |
| `departments[].section_status` | `passed` o `needs_human_review` |
| `departments[].iterations` | Cuántos borradores se escribieron |
| `departments[].draft_content` | El último borrador, con su lista «Pendiente de confirmar:». Texto plano |
| `departments[].evaluation` | El `EvaluationResult` de **ese** borrador (forma en [`response-design.es.md`](./response-design.es.md) §4) |
| `departments[].sources` | Los apartados de la base de conocimiento que el generador dice haber usado |

## Garantías

- Un borrador `needs_human_review` llega entero, con el motivo en `evaluation`. No se oculta ni se da por bueno.
- Las preguntas abiertas de cada sección de la Parte 1 están en su borrador.
- Las contradicciones entre departamentos no se arbitran aquí: es trabajo de la Parte 3. Las del documento siguen en `handoff_payload.conflicts`.
- El historial de iteraciones no viaja: está en `rfp_section_iterations`.

## Ejemplo (datos ficticios)

```json
{
  "contract_version": "1.0",
  "ticket_id": "0a6b4f5e-3c1d-4f55-9a53-6f0d9b1c7e10",
  "rfp_id": null,
  "client_name": "Almendra Logística S.L.",
  "client_hq": "España",
  "currency": "EUR",
  "needs_human_review": true,
  "departments": [
    {
      "department_id": "soporte",
      "name": "Customer Support (outsourcing)",
      "owner": "Roberto Díaz",
      "section_status": "needs_human_review",
      "iterations": 3,
      "draft_content": "Nexova pondrá en marcha un equipo de 9 agentes…\n\nPendiente de confirmar:\n- ¿En qué idiomas hay que atender?",
      "evaluation": {
        "department_id": "soporte",
        "readability": {
          "pass": true,
          "score": 71.4,
          "details": "Fernández Huerta 71,4 (mínimo 50,0); 13,1 palabras por frase."
        },
        "relevance": {
          "pass": true,
          "missing_aspects": []
        },
        "compliance": {
          "pass": false,
          "rule_ids": [
            "support-sla-24h"
          ],
          "violations": [
            "Falta el SLA de respuesta de 24 horas. Dilo de forma explícita: «SLA de respuesta de 24 horas»."
          ],
          "checked_rule_ids": [
            "guarantee-90-days",
            "currency-by-hq",
            "support-sla-24h",
            "no-client-names",
            "no-invented-figures"
          ]
        },
        "overall_pass": false,
        "feedback_for_generator": "- Falta el SLA de respuesta de 24 horas. Dilo de forma explícita: «SLA de respuesta de 24 horas»."
      },
      "sources": []
    }
  ]
}
```
