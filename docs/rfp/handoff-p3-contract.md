# Handoff contract for Part 3 (version 1.0)

> _Versión en español: [handoff-p3-contract.es.md](./handoff-p3-contract.es.md)._

What Part 2 leaves ready for Part 3's approval by department. The models live in [`response_handoff.py`](../../services/api/app/modules/rfp/response_handoff.py) and the JSON schema, generated from them, in [`handoff-p3-schema.json`](./handoff-p3-schema.json): a test checks that they match.

## Where it is and how to consume it

- **Where:** `rfp_tickets.handoff_p3_status` and `rfp_tickets.handoff_p3_payload` (JSONB).
- **When:** the `synthesize_p3` node writes it once **every** section has ended, in the same transaction that closes the run. If a section fails for a technical cause, there is no handoff to Part 3.
- **What Part 3 reads:** tickets with `handoff_p3_status = 'ready'`. When it claims one, it sets it to `consumed` in that same transaction.
- **Both outcomes arrive as `ready`:** everything approved (`needs_human_review = false`; the ticket stays in `en_evaluacion`) or some section waiting for a person (`true`; the ticket is in `needs_human_review`).

## Fields

| Field | What it is |
|---|---|
| `contract_version` | `"1.0"`. An unknown version must be rejected |
| `ticket_id`, `rfp_id` | Those from Part 1 |
| `client_name`, `client_hq`, `currency` | From the Part 1 handoff. `null` if the RFP does not say; without an HQ there is no currency |
| `needs_human_review` | Some section ran out of iterations |
| `departments[]` | One per active department, in the order of the Part 1 handoff |
| `departments[].department_id`, `name`, `owner` | From the shared vocabulary |
| `departments[].section_status` | `passed` or `needs_human_review` |
| `departments[].iterations` | How many drafts were written |
| `departments[].draft_content` | The last draft, with its «Pendiente de confirmar:» list. Plain text |
| `departments[].evaluation` | The `EvaluationResult` of **that** draft (shape in [`response-design.md`](./response-design.md) §4) |
| `departments[].sources` | The knowledge-base sections the generator says it used |

## Guarantees

- A `needs_human_review` draft arrives whole, with the reason in `evaluation`. It is neither hidden nor taken as good.
- The open questions of each Part 1 section are in its draft.
- Contradictions between departments are not arbitrated here: that is Part 3's job. Those in the document stay in `handoff_payload.conflicts`.
- The iteration history does not travel: it is in `rfp_section_iterations`.

## Example (fictional data)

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
