# Handoff contract for Part 2 (version 1.0)

> _Spanish version: [handoff-contract.es.md](./handoff-contract.es.md)._

What Part 1 leaves ready so that Part 2 (drafts) can start **without reading the PDF again**. The models live in [`handoff.py`](../../services/api/app/modules/rfp/handoff.py); the JSON schema generated from them is [`handoff-schema.json`](./handoff-schema.json), and a test checks that they match.

## Where it is and how to consume it

- **Where:** on the ticket row in PostgreSQL: `rfp_tickets.handoff_status` and `rfp_tickets.handoff_payload` (JSONB). There is no other API and no other queue.
- **When:** the `persist_and_handoff` node writes it **in the same transaction** as `status = analisis_completo`, the metadata and the sections. If the payload exists, everything else does too.
- **What Part 2 reads:** tickets with `status = 'analisis_completo'` and `handoff_status = 'pending'`. When it starts, it sets `handoff_status` to `consumed` in the same transaction that claims the ticket, so that two consumers cannot take it at once.
- **A discarded or failed ticket has no handoff:** both columns are `NULL`.

## Fields

| Field | What it is |
|---|---|
| `contract_version` | `"1.0"`. Part 2 must reject a version it does not know |
| `ticket_id` | Internal ticket identifier |
| `rfp_id` | The reference the document itself carries, or `null` |
| `metadata` | `client_name`, `client_hq` (`España` or `Miami`), `currency` (`EUR` or `USD`, always that of the headquarters), `services_requested`, `scope`, `deadline` (as the client wrote it), `budget_range` and `departments_needed` |
| `departments[]` | One item per active department: `department_id`, `name`, `owner`, `key_aspects`, `open_questions` and `source_excerpts` |
| `departments[].key_aspects[]` | `aspect` (key), `label`, `value` and `source_ids` (the fragments that support it) |
| `departments[].source_excerpts[]` | `id`, `start`, `end` and `preview` (at most 160 characters) |
| `overview` | Two or three sentences for Sales |
| `workstreams[]` | What to ask of whom: `department_id`, `name`, `owner`, `request` and `asks` |
| `open_questions[]` | What is missing and does not belong to a single department |
| `conflicts[]` | Unresolved contradictions: `topic`, `description` and `values` (`source`, `value`) |
| `unmapped_requests[]` | What the RFP asks for and no department offers: `request` and `reason` |

## Guarantees

- Whatever the RFP does not say is `null`, an empty list or an open question. Never an estimate.
- Every figure in a `key_aspects[].value` is in the fragments it cites. Those in `overview`, `request` and `asks` are in the data the synthesizer received.
- `owner` comes from the shared vocabulary (`nexova_shared.rfp`), not from the model.
- `start` and `end` are positions in the Markdown stored next to the PDF (`data/raw/rfp/<ticket_id>.md`): `text[start:end]` is the whole fragment.
- Conflicts are handed over as they are. Arbitrating them is Part 3's job.

The text values are in Spanish, the working language of Sales. A full example with made-up data is in the [Spanish version](./handoff-contract.es.md#ejemplo-datos-ficticios).

## Changing the contract

Adding, removing or changing the meaning of a field requires raising `HANDOFF_CONTRACT_VERSION`, regenerating `handoff-schema.json` and updating this document. The models reject unknown fields (`extra="forbid"`), so an unversioned change fails the tests.
