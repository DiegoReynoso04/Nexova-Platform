# RFP response generation and evaluation: review guide

> _Versión en español: [response-review.es.md](./response-review.es.md)._

How to try Part 2 of Milestone 9 end to end. Design in [`response-design.md`](./response-design.md). Part 1 has its own guide: [`review.md`](./review.md).

## 1. Setup

1. The Part 1 `.env`. `QDRANT_URL` is optional: without it, drafts are written without the knowledge base.
2. `docker compose up -d --build` and `docker compose ps`: `api`, `worker`, `redis`, `qdrant` and `flower` `healthy`, and `ui` running. The worker does not reload by itself: after changing the pipeline, `docker compose restart worker`.
3. The tables, the new columns and the statuses. In the demo database **they are already there**. In another one:

```powershell
docker compose exec api python -m app.modules.rfp.migrate --dry-run
```

```powershell
docker compose exec api python -m app.modules.rfp.migrate
```

## 2. Browser walkthrough

At `http://localhost:3001/rfp` (through `localhost`), upload the first two sample RFPs from the BRIEFING. The list changes by itself: «Analizando» → «Análisis completo» → «Generando borradores» → «En evaluación» → «Evaluación completa». In the tests, less than a minute each.

| PDF | What to look at in the detail |
|---|---|
| `nexova-request-1` (EUR) | Two drafts. *Selection*: 5 positions, shortlist in 3 weeks as a milestone separate from the closing, closing no shorter than 15 business days. *Training*: 40 participants, quarterly. 90-day guarantee in both and **no amounts**: the knowledge-base rates are in USD |
| `nexova-request-2` (USD) | One *support* draft: about 12 agents, 24/7, 24-hour response SLA, 90-day guarantee and the knowledge-base rate per agent |

The text and the number of iterations change from run to run. The rules, the currency and the figures do not.

**Tickets older than Part 2.** They stay in «Análisis completo» and only enter through the script:

```powershell
docker compose exec worker python /scripts/rfp_tickets.py respond <ticket_id>
```

**A human review.** With a single iteration, any failure causes it:

```powershell
docker compose exec worker python /scripts/rfp_tickets.py respond <ticket_id> --inline --max-iterations 1
```

If it passes the first time, there will be none. To force it, a rule has to be tightened **in that process only**; that is how it was done in this branch, with the readability threshold at 95:

```powershell
docker compose exec worker python -c "import sys; sys.path.insert(0, '/scripts'); from uuid import UUID; from rfp_response import readability_check; readability_check.MIN_SCORE = 95.0; from rfp_response.runner import Responder; from rfp_response.store import ResponseStore; from task_queue.database import get_engine; import rfp_tickets; s = ResponseStore(get_engine()); rfp_tickets.respond(s, UUID('<ticket_id>'), responder=Responder(s))"
```

In the detail, the notice «Borrador provisional: necesita revisión humana» and the reason sit above the text.

## 3. Under the hood

```powershell
docker compose exec worker python /scripts/rfp_tickets.py show <ticket_id>
```

A section that runs out of iterations (real, 2026-12-23, ticket `17cc614e`). The three evaluators start together:

```text
rfp_response  corrida 9151b03c-…  intento 1  completed  28246 ms  llamadas al modelo: 6  departamentos: soporte
  +    32 ms  load_handoff              598 ms  ok
  +   631 ms  assign                      0 ms  ok
  +   631 ms  section_soporte         26573 ms  ok
  +   632 ms  retrieve_policies        2178 ms  ok  soporte, extractos: 3
  +  2811 ms  generate_soporte         5714 ms  ok  soporte, iteración 1
  +  8525 ms  compliance                  2 ms  ok  soporte, iteración 1, pasa
  +  8528 ms  readability               733 ms  ok  soporte, iteración 1, no pasa
  +  8528 ms  relevance                1346 ms  ok  soporte, iteración 1, pasa
  +  9875 ms  merge_evaluation          617 ms  ok  soporte, iteración 1, no pasa, sección generating
  …
  + 26558 ms  merge_evaluation          646 ms  ok  soporte, iteración 3, no pasa, sección needs_human_review
  + 27205 ms  synthesize_p3            1041 ms  ok
```

Through the API, `GET /rfp/tickets/{ticket_id}/iterations` returns every draft with its evaluation.

## 4. Tests

| What | Command (from the root) |
|---|---|
| Evaluators, generators, cycle and runs (no network, model or external database) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_evaluators.py tests/pipelines/test_rfp_generators.py tests/pipelines/test_rfp_response_graph.py tests/pipelines/test_rfp_response_runner.py -W error` |
| Routes, tables, migration and architecture | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` |
| Queue tasks | `services\api\.venv\Scripts\python -m unittest discover -s services/task_queue/tests -t services` |
| Vocabulary and transitions | `python -m unittest discover -s packages/shared/tests -t packages/shared` |
| Interface | the `uis/backoffice` row of [`AGENTS.md`](../../AGENTS.md) §4 |

## 5. Ticket criteria

| Criterion | Where |
|---|---|
| One generator per department | [`generators/`](../../data/pipelines/rfp_response/generators/) |
| Consumes the handoff; does not read the PDF again | [`handoff.py`](../../data/pipelines/rfp_response/handoff.py); `test_rfp_architecture.py` watches it |
| Evaluators in parallel, without blocking other departments | [`section_graph.py`](../../data/pipelines/rfp_response/section_graph.py), [`graph.py`](../../data/pipelines/rfp_response/graph.py) |
| Bounded cycle and human review | `MAX_ITERATIONS` in [`vocabulary.py`](../../packages/shared/nexova_shared/rfp/vocabulary.py), [`section_graph.py`](../../data/pipelines/rfp_response/section_graph.py) |
| The ticket reflects the progress | [`store.py`](../../data/pipelines/rfp_response/store.py), [`rfp-format.ts`](../../uis/backoffice/lib/rfp-format.ts) |
| `EvaluationResult` | [`evaluation.py`](../../services/api/app/modules/rfp/evaluation.py) |
| Drafts and evaluations in PostgreSQL, a single API | [`models.py`](../../services/api/app/modules/rfp/models.py), [`router.py`](../../services/api/app/modules/rfp/router.py) |
| Tests for success, generic failure and compliance failure | [`test_rfp_evaluators.py`](../../tests/pipelines/test_rfp_evaluators.py), [`test_rfp_response_graph.py`](../../tests/pipelines/test_rfp_response_graph.py) |
| BRIEFING guidelines | [`compliance.py`](../../data/pipelines/rfp_response/compliance.py) |

## 6. Not verified

- A real 429 or timeout from the provider halfway through a cycle: retries and resuming are tested with doubles.
- A real RFP with all three departments at once: tested with doubles; the samples activate two at most.
- The client-name rule with a real list, which is empty today.

## 7. Data a test leaves behind

Every upload creates rows in the `DATABASE_URL` database (the demo) and two files in `data/raw/rfp/`. This branch left four new tickets and answered seven that already existed. Nothing was deleted.
