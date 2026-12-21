# RFP intake and routing: review guide

> _Spanish version: [review.es.md](./review.es.md)._

How to try Part 1 of Milestone 9 end to end. Design in [`design.md`](./design.md); contract with Part 2 in [`handoff-contract.md`](./handoff-contract.md).

## 1. Setup

1. In the root `.env`: `DATABASE_URL`, `REDIS_URL` and the four model variables (`LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL`, `GENERATION_MODEL`). The inventory, the queue and the RAG already use them: there is no new required variable.
2. `docker compose up -d --build` and `docker compose ps`: `api`, `worker`, `redis`, `qdrant` and `flower` `healthy`, and `ui` running.
3. The tables. In the demo database they **already exist**. In another database:

```powershell
docker compose exec api python -m app.modules.rfp.migrate --dry-run
```

```powershell
docker compose exec api python -m app.modules.rfp.migrate
```

With a non-local database the script refuses to run without `--allow-demo`. It is idempotent and only creates the four `rfp_*` tables.

## 2. Walkthrough in the browser

Open `http://localhost:3001/rfp` (through `localhost`, not `127.0.0.1`) and upload the BRIEFING's three sample RFPs together. The list updates itself while they are analysed.

| PDF | Expected result | What to look at in the detail |
|---|---|---|
| `nexova-request-1` (formal) | **Análisis completo**, EUR | *Talent Selection Operations* (Javier Almeida): 5 middle-management positions, shortlist in 3 weeks. *Corporate Training* (Elena Vargas): leadership, 40 participants, quarterly format. The budget, as an open question |
| `nexova-request-2` (informal email) | **Análisis completo**, USD | Only *Customer Support* (Roberto Díaz): about 12 agents, 24/7. The SLA and the budget, as open questions |
| `nexova-request-3` (not an RFP) | **Descartado** | The reason: it is a vendor trying to sell software to Nexova |

The wording varies slightly between runs; the departments, owners, currency and figures do not.

Other cases:

- **A PDF without text** (scanned) → «Error en el análisis», the reason in plain language and a note that it is pending reprocessing. It does not show as discarded.
- **A file that is not a PDF** → rejected without uploading it.
- **Stop the API** → a warning with «Reintentar» and the last list still visible.
- **375 px wide** → no horizontal scroll.

## 3. Under the hood

```powershell
docker compose exec worker python /scripts/rfp_tickets.py list
```

```powershell
docker compose exec worker python /scripts/rfp_tickets.py show <ticket_id>
```

```powershell
docker compose exec worker python /scripts/rfp_tickets.py reprocess <ticket_id>
```

`show` prints the nodes of every attempt. In `nexova-request-1` both workers start at the same time (real, 2026-12-18):

```text
corrida 60b8aba9-…  intento 1  completed  21474 ms  llamadas al modelo: 6  departamentos: seleccion, capacitacion
  +    21 ms  convert                1814 ms  ok
  +  1836 ms  classify               2202 ms  ok
  +  4039 ms  extract_metadata       4328 ms  ok
  +  8368 ms  readability             625 ms  ok
  +  8993 ms  orchestrate            2112 ms  ok
  + 11106 ms  worker_seleccion       2629 ms  ok
  + 11107 ms  worker_capacitacion    5219 ms  ok
  + 16327 ms  synthesize             4564 ms  ok
  + 20892 ms  persist_and_handoff     581 ms  ok
```

`reprocess` only accepts `failed` tickets. From Git Bash, prefix it with `MSYS_NO_PATHCONV=1`.

Through the API (`http://localhost:8000/docs`, with *Authorize*): `POST /rfp/tickets` answers 202 in under a second; without a token, 401; with other content, 400 `invalid_pdf`; with another extension, 415.

## 4. Tests

| What | Command (from the root) |
|---|---|
| Agents, graph and runs (no network, model or external database) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_agents.py tests/pipelines/test_rfp_graph.py tests/pipelines/test_rfp_runner.py -W error` |
| Routes, tables and architecture | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` |
| Queue task | `services\api\.venv\Scripts\python -m unittest discover -s services/task_queue/tests -t services` |
| Interface | the `uis/backoffice` row in [`AGENTS.md`](../../AGENTS.md) §4 |

The NLTK data for readability ships in the image. In the host venv it is installed once: download `punkt_tab.zip` from the address pinned in [`services/Dockerfile`](../../services/Dockerfile), check the SHA-256 next to it and extract `punkt_tab/english/` into `services/api/.venv/nltk_data/tokenizers/`. Without it, readability is `null` with its reason.

## 5. Ticket criteria

| Criterion | Where |
|---|---|
| A single backend; the pipeline in `data/pipelines/` | [`main.py`](../../services/api/app/main.py), [`rfp_intake/`](../../data/pipelines/rfp_intake/); guarded by `test_rfp_architecture.py` |
| Ticket, metadata and key aspects in PostgreSQL | [`models.py`](../../services/api/app/modules/rfp/models.py), [`store.py`](../../data/pipelines/rfp_intake/store.py) |
| PDF in `data/raw/`, uploaded from the interface | [`files.py`](../../services/api/app/modules/rfp/files.py), [`upload-form.tsx`](../../uis/backoffice/components/rfp/upload-form.tsx) |
| The status reflects reality | Design §4 |
| Asynchronous upload and a status to query | [`router.py`](../../services/api/app/modules/rfp/router.py), [`task_queue/rfp.py`](../../services/task_queue/rfp.py) |
| Rejects non-RFPs without stopping the others | [`classify.py`](../../data/pipelines/rfp_intake/classify.py) and §2 of this guide |
| Metadata and readability per document | [`metadata.py`](../../data/pipelines/rfp_intake/metadata.py), [`readability_metrics.py`](../../data/pipelines/rfp_intake/readability_metrics.py) |
| Orchestrator-worker-synthesizer in its own graph | [`graph.py`](../../data/pipelines/rfp_intake/graph.py) |
| Handoff with `ticket_id` and the analysis | [`handoff-contract.md`](./handoff-contract.md) |
| Key aspects and contact per department | [`rfp-ticket-view.tsx`](../../uis/backoffice/components/rfp/rfp-ticket-view.tsx) |
| Tests for the classifier and the workers | [`test_rfp_agents.py`](../../tests/pipelines/test_rfp_agents.py), [`test_rfp_graph.py`](../../tests/pipelines/test_rfp_graph.py) |
| The BRIEFING's departments and format | [`vocabulary.py`](../../packages/shared/nexova_shared/rfp/vocabulary.py) |

## 6. Not verified

- A real 429 from the provider: the 60 s wait is tested with doubles.
- A real PDF that is very long or scanned. The textless case was tried with an empty PDF.
- The worker on a Linux host: it runs there as uid 10001, which needs write permission on `data/raw/rfp/`. On Windows and macOS, Docker Desktop handles it.

## 7. What a test run leaves behind

Each upload creates rows in the `DATABASE_URL` database (the demo) and two files in `data/raw/rfp/`. The tests of this branch left 13 tickets there: they were not deleted because the assignment forbids deleting data in that database.
