# `data/pipelines` folder

This folder groups **all data pipelines in the monorepo** related to the company: ingestion, ETL/ELT, cleaning, transformation, and loading into analytical or production systems.

Each subfolder or file under `data/pipelines/` should represent **one pipeline or job set** (for example `sales-etl`, `telemetry-stream`, `customer-segmentation`) and include the required configuration (scripts, orchestration, connectors, schemas, etc.).

- **Main purpose**: consolidate in one place the data movement and transformation logic that powers the company’s applications and analytics.
- **Recommendation**: document pipelines as you add them—their goal, data sources and sinks, dependencies, and how to run them in development, testing, and production.

## Business performance pipeline (`pipeline.py`)

The "Weekly Performance Report by Office and Programme": a Prefect 3 flow that aggregates the 4 BRIEFING KPIs per week, office and programme into `reporting.weekly_office_program_performance` and logs every run in `reporting.pipeline_runs`. Design: [`PIPELINE_DESIGN.md`](./PIPELINE_DESIGN.md) (frequency and commands in §4.5); decisions: [`docs/reporting/implementation-analysis.md`](../../docs/reporting/implementation-analysis.md); verification guide: [`docs/reporting/implementation-review.md`](../../docs/reporting/implementation-review.md).


**Scheduling (DEV-53 change, 2026-11-16).** The pipeline no longer has a cron in Prefect: the `weekly` deployment (Monday 06:00 `Europe/Madrid`) was removed from `business_performance/serve.py`, and the worker only serves `manual` (`POST /reporting/pipeline-runs`). Scheduling moved to the nightly job `scripts/nightly_export.py` (Compose profile `nightly`, `0 2 * * *` UTC), which runs `python data/pipelines/pipeline.py --week-start <monday>` every night and is the only scheduled trigger. Why: it recalculates the same week with fresher data, once the `nightly` profile is active, keeps the `/reporting` freshness strip up to date without the `pipelines` profile (today both profiles are off), and avoids two triggers for the same computation. Details: [`docs/telemetry/nightly-export-analysis.md`](../../docs/telemetry/nightly-export-analysis.md) (Spanish).

- **Own environment** (Prefect `>=3.9.2,<3.10`; the API never installs it), from `data/pipelines`: `uv venv .venv --python 3.14` and `uv pip install --python .venv --require-hashes -r requirements.txt` (no `uv sync`).
- **Run**, from the repository root: `data\pipelines\.venv\Scripts\python data\pipelines\pipeline.py` (Windows) or `data/pipelines/.venv/bin/python data/pipelines/pipeline.py` (Linux/macOS). No options: the last closed week; `--week-start YYYY-MM-DD` for one week; `--from YYYY-MM-DD [--to …]` to backfill.
- **Database:** `DATABASE_URL` from the terminal or, if missing, that single key from the root `.env` (**the demo**); only the host is printed. Run the migration first (`python -m business_performance.migrate`, from `data/pipelines`); against a non-local host it needs `--allow-demo` (only with the user's confirmation).
- **Docker:** `docker compose --profile pipelines up -d` (Prefect server at `http://localhost:4200` and the worker).

- **Subflows (Part 3):** the main flow `weekly_office_program_performance` calls 4 subflows with explicit inputs and outputs: `extract_telemetry_events`, `transform_weekly_kpis`, `load_weekly_office_program_performance` and the optional `snapshot_weekly_performance`. Each can be called on its own from Python, with the Python of the `data/pipelines` environment (or the `nexova-pipeline` image), never with the one of `services/api`. For example, the transformation needs no database: `import pipeline; pipeline.transform_weekly_kpis(pipeline.EventBatch(events), QualityCounts(), week_from, week_to)`. The load needs a database and a `run_id` that exists in `reporting.pipeline_runs`. Details: [`PIPELINE_DESIGN.md`](./PIPELINE_DESIGN.md) §4.1; what Prefect stores (`EventBatch`): §4.3; known volume limit: §4.6.
- **Tests**, from the repository root and always with the Python of the `data/pipelines` environment (or the image):
  - `python -m unittest discover -s data/pipelines/tests -t data/pipelines` (Prefect test harness; the Postgres integration only with `PIPELINE_TEST_DATABASE_URL` pointing to a local database).
  - `python -m pytest tests/pipelines/test_pipeline.py`: the KPI transformation tasks, called with `.fn` (no Prefect server, no database). It needs pytest, a **development-only** dependency (`requirements-dev.txt`, with hashes): `uv pip install --python data/pipelines/.venv --require-hashes -r data/pipelines/requirements-dev.txt` (no `uv sync`).
  - In the image (no `.env`: only `data/`, `packages/` and `tests/` are mounted), PowerShell from the root: `docker run --rm -v "${PWD}/data:/repo/data" -v "${PWD}/packages:/repo/packages" -v "${PWD}/tests:/repo/tests" -w /repo nexova-pipeline:dev sh -c "uv pip install --system --no-cache --require-hashes -q -r data/pipelines/requirements-dev.txt && python -m pytest tests/pipelines/test_pipeline.py"`. In Git Bash, prefix `MSYS_NO_PATHCONV=1` and use `$(pwd -W)` instead of `${PWD}`.

## RFP intake (Milestone 9): `rfp_intake/`

The LangGraph graph that analyses a request for proposal: PDF → Markdown, classifier, metadata, readability, orchestrator, one agent per department in parallel and synthesizer. It saves the result to PostgreSQL with the handoff for Part 2. Design in [`docs/rfp/design.md`](../../docs/rfp/design.md).

- **Who runs it:** the queue worker (`task_queue.rfp_intake`), never the API. It is not a Prefect flow and shares nothing with the graph in `services/agent`. From the RAG it only uses the model client (`knowledge_index.llm_client`).
- **Configuration:** `DATABASE_URL`, `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL` and `GENERATION_MODEL`. After changing the code, `docker compose restart worker`.
- **Maintenance:** `scripts/rfp_tickets.py` (list, show the trace, reprocess and recover).
- **Tests:** `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_agents.py tests/pipelines/test_rfp_graph.py tests/pipelines/test_rfp_runner.py -W error` (Windows; `services/api/.venv/bin/python …` on Linux/macOS): no network, model or external database.

## Sales knowledge base (Milestone 7, RAG): `knowledge_index.py`

Indexes the four documents of [`docs/company-knowledge-base/`](../../docs/company-knowledge-base/) into Qdrant's `nexova_knowledge` collection. It is not a Prefect flow and does not run in the `nexova-pipeline` image (it is excluded in `data/.dockerignore`): it needs `openai` and `qdrant-client`, which only the `services/api` venv has. Design and decisions in [`docs/rag/analysis.md`](../../docs/rag/analysis.md) (§4 B, C and F).

- **`embed(text)`:** a vector with `EMBEDDING_MODEL` through the OpenAI-compatible endpoint (`LLM_BASE_URL`, `LLM_API_KEY`). It fails if a variable is missing or if `EMBEDDING_MODEL` and `GENERATION_MODEL` are equal; provider errors propagate. The API uses it through `knowledge_rag.query()` and gets this file as `/pipelines/knowledge_index.py`.
- **`setup()`:** reads the corpus, splits it with [`data/process/knowledge_chunking.py`](../process/knowledge_chunking.py), computes one embedding per chunk (`section` + text) **before** touching Qdrant and recreates the collection (cosine, with the dimension of the real vectors: 1024 today). Payload: `company`, `source_document`, `section`, `language`, `chunk_index` and `text`. `uuid5` IDs of `source_document:chunk_index`: two runs write the same 13 points.
- **When to run it:** after changing the corpus, the chunking or `EMBEDDING_MODEL`, and the first time on a new machine (the `qdrant-data` volume keeps the collection). From `services/api`, with Qdrant running (`docker compose up -d qdrant`), in PowerShell:

  ```powershell
  $env:QDRANT_URL = "http://127.0.0.1:6333"
  uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
  ```

  `uv run --env-file` loads the root `.env` into the process without printing it, and the shell's `QDRANT_URL` wins over the file's. It prints the chunks per document and the total; it exits with 2 if configuration is missing and with 1 if the provider or Qdrant fails (no traceback, no secrets).
- **Tests:** [`tests/pipelines/test_rag.py`](../../tests/pipelines/test_rag.py), with no network, Qdrant or LLM, using the `services/api` venv: `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rag.py` (Windows) or `services/api/.venv/bin/python -m pytest tests/pipelines/test_rag.py`. With another environment, `conftest.py` does not collect it and says so in the header.

### Query: `knowledge_rag.py`

- **`retrieve(query, *, k=RAG_TOP_K, min_score=RAG_MIN_SCORE)`:** `embed()` of the question and `query_points` (qdrant-client's current API) on `nexova_knowledge`, filtering `company = nexova`. It returns dicts (payload + `score`) from highest to lowest score, drops those below `min_score` and may return fewer than `k` or none. `RAG_TOP_K` (5 by default) and `RAG_MIN_SCORE` (0.25 by default, calibrated in Phase 5: [`data/eval/rag/evaluation_report.md`](../eval/rag/evaluation_report.md)) are read when `knowledge_rag` is imported: an invalid value fails there (in the API, which imports it on the first query, that is a 503 `knowledge_not_configured`).
- **`generate_answer(question, context)`:** the only call to `GENERATION_MODEL`, with a fixed temperature of **0.1** and up to 900 tokens. The system prompt carries the BRIEFING rules (§1, §4 and §6): a seller's voice, only the context, each figure with its case (never combining figures from different fragments), no discount on the 22 %, turnaround times as averages, transparency about competitors, plain text and "Fuentes:" at the end with the `source_document › section` labels (a title longer than 12 words is shortened in the citation to its first 8 + "…": today, the two SLA paragraphs). With an empty context the model is still called, in "no information" mode. An empty or truncated answer is a `GenerationError`.
- **`query(question)`:** `retrieve()` + `generate_answer()`. It logs to the `nexova.knowledge` logger the number of chunks and, for each one, its score and citation; never the text of the question or of the chunks. Provider and Qdrant errors propagate; `failure_reason(error)` classifies them by type (`config`, `rate_limited`, `timeout`, `unavailable`, `generation`) for the 503 of `POST /knowledge/query` (`services/api/SPECS.md` Part K).
- **Timeouts and retries (Phase 6):** each call has its own limit (connect 2 s, embedding 4 s, Qdrant 3 s, generation 12 s; worst case ≈ 23 s) and the client **does not retry**: the gateway answers 429 with `Retry-After: 60` after about 40 calls in a row and the SDK would wait that minute. The batch scripts (`knowledge_index.py`, the manual test below and `knowledge_eval.py`) call `use_batch_retries()` and do retry (2), honouring that `Retry-After`. Measurement in [`docs/rag/analysis.md`](../../docs/rag/analysis.md) §7.
- **Manual test** from `services/api`, with the collection indexed:

  ```powershell
  $env:QDRANT_URL = "http://127.0.0.1:6333"
  uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_rag.py "¿cuánto tarda una búsqueda?"
  ```

  To try another generation model without touching `.env`, set `$env:GENERATION_MODEL = "…"` in that shell (it wins over the file's).

### Evaluation: `knowledge_eval.py`

Recall@3 with and without the threshold, calibration of `RAG_MIN_SCORE` with in-domain, near-domain and out-of-domain questions, and behaviour checks of `query()` (discount → approval, no information, heuristic faithfulness) per generation model. Subcommands `retrieval`, `behaviour` and `compare`; commands, files and when to re-run them in [`data/eval/README.md`](../eval/README.md). Like the other `knowledge_*.py` files, it goes neither into the `nexova-pipeline` image (`data/.dockerignore`) nor into the API image (which only copies `knowledge_index.py` and `knowledge_rag.py`).

Full instructions (in Spanish) in [README.es.md](./README.es.md).

> _Spanish version: [README.es.md](./README.es.md)._

## RFP responses (Milestone 9, Part 2): `rfp_response/`

The graph that writes each department's section from the `rfp_intake` handoff, evaluates it with three evaluators in parallel and corrects it up to three times. Design in [`docs/rfp/response-design.md`](../../docs/rfp/response-design.md); review in [`docs/rfp/response-review.md`](../../docs/rfp/response-review.md).

- **Who runs it:** the worker (`task_queue.rfp_response`), by itself, when the analysis ends. From the RAG it uses `knowledge_rag.retrieve()`, and goes on without it if it fails.
- **Maintenance:** `scripts/rfp_tickets.py respond <ticket_id>` starts it on a ticket already analysed or failed; `show` prints its trace and iterations.
- **Tests:** `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_evaluators.py tests/pipelines/test_rfp_generators.py tests/pipelines/test_rfp_response_graph.py tests/pipelines/test_rfp_response_runner.py -W error` (Windows).
