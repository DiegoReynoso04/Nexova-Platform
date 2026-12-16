# Review guide for the LangGraph agent (Milestone 8, Parts 1 and 2)

> _Versión en español: [review.es.md](./review.es.md)._

A guide for a reviewer to check Part 1 step by step, with commands; Part 2 (tools outside the RAG) in §9. Design in [`agent-design.md`](./agent-design.md); dated decisions in [`analysis.md`](./analysis.md) (§4 A–I and §7: what was done and measured in each phase); HTTP contract in [`services/api/SPECS.md`](../../services/api/SPECS.md) Part L.

Commands are PowerShell on Windows, from the repository root unless stated otherwise. On Linux or macOS, `.venv/bin/python` instead of `.venv\Scripts\python`.

## 0. Before you start

- **Docker** with the platform (`docs/local-development.md`) and **Qdrant indexed** (`docs/rag/review.md` §2: 13 chunks).
- **Root `.env`** with the RAG variables (Milestone 7; names in `.env.example`). The agent adds only `AGENT_TRACES_DIR`, optional (default `data/agent_traces` inside `services/api`, git-ignored). **Do not print the `.env`.**
- **The `services/api` venv** (`services/api/README.md`): the only one with `langgraph`. Never `uv sync`.
- **Nothing goes to third parties beyond the Milestone 7 gateway:** `langsmith` arrives with `langgraph` and is switched off (§2).
- **The demo database is not written:** in Part 1 the agent does not use PostgreSQL; since Part 2 its inventory tool **reads** it in a `READ ONLY` session (§9). Its checkpoints live in memory and its traces in a local folder.

## 1. Start-up and image

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

**Expected:** `api`, `redis`, `worker`, `flower` and `qdrant` `healthy` and `ui` running.

**What goes into the image** (`services/Dockerfile`: `COPY agent ./agent`; `docker-compose.yml`: the `./services/agent:/app/api/agent` mount only in `api`):

```powershell
docker compose exec -T api python -c "import agent, langgraph, importlib.metadata as m; print(agent.__file__, m.version('langgraph'))"
docker compose exec -T api sh -c 'env | cut -d= -f1 | grep -E "^(LANGSMITH|LANGCHAIN)_" || echo "no LANGSMITH_/LANGCHAIN_ variables"'
```

**Expected:** `/app/api/agent/__init__.py 1.3.2` and "no LANGSMITH_/LANGCHAIN_ variables". `services/api/tests/test_agent_architecture.py` pins the `COPY` list, the mounts, that `agent` is not in `worker`, `flower` or `ui`, the authorised dependency and the unauthorised ones (`langsmith` direct, `langchain-openai`, `langgraph-checkpoint-sqlite`…).

## 2. Tests

| What | Command | Expected |
|---|---|---|
| Graph with a RAG double (routes, compilation, broken graph, checkpointing, trace, CLI, LangSmith) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py -W error` | `41 passed` |
| Evals against the recorded traces | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_evals.py -W error` | All passed (§3) |
| The RAG, unchanged | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rag.py` | `74 passed` |
| API (unittest; includes `test_agent_api.py`, `test_agent_architecture.py` and `test_knowledge_api.py`) | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` | `OK` |
| API (pytest, from `services/api`) | `uv run --no-sync python -m pytest` | All passed |
| The lock | from `services/api`: `uv lock --check` | No changes |

Exact figures of the last run: `memory-bank/progress.md` and the PR draft. **The LangSmith test** (`test_agent_graph.py`) starts a local endpoint, switches LangSmith on with a fake key and runs a graph twice in a subprocess: plain `langgraph` sends to it (the control, so the test can fail) and the same graph after `import agent` sends nothing.

**Broken graph:** the tests build graphs with an edge to a missing node, a conditional edge to a missing node, an unconnected node and a badly typed state (`dict`, `int`, a TypedDict without `chunks` and one with `chunks` as text); `compile_graph()` raises `GraphStructureError` in all of them. The unconnected node and the badly typed state are the agent's own checks: `langgraph` alone compiles them (`analysis.md` §7, Phase 2 and the contrast with the ticket).

## 3. Evals with real traces

The six fixtures in [`data/eval/agent/traces/`](../../data/eval/agent/traces/) were recorded with the real Qdrant and gateway. To re-record them (from `services/api`, does not print the `.env`):

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py
```

**Expected:** one line per case with its `outcome` and path; `failure_qdrant_unreachable` ends `failed` in `retrieve`. Then `git diff data/eval/agent/traces` and **read the answers**: the text changes from one recording to another; the evals check facts (order, paths, Marcos Ibáñez's approval, 6.200 USD, the cited source), not whole sentences.

What each eval checks: `agent-design.md` §7. Open one fixture and check by hand that it has no URL, key or chunk text: each source has only `source_document`, `section` and `score`.

## 4. Endpoint in `/docs`

At `http://localhost:8000/docs` (or by the backoffice's origin, `http://localhost:3001/backend/agent/query`): *Authorize* with a user, then `POST /agent/query`.

| Case | Body | Expected |
|---|---|---|
| Real answer | `{"question": "¿Cuánto cuesta un programa de formación de 8 semanas?"}` | 200 with only `answer` (6.200 USD, «Fuentes: pricing-model…») and `run_id` (UUID); `Cache-Control: no-store` |
| Out of domain | `{"question": "¿Qué tiempo hará mañana en Valencia?"}` | 200 with the fixed answer «La base de conocimiento no tiene información suficiente…» and «Fuentes: ninguna» |
| No token | any | 401 |
| Empty body | `{}` | 422 `validation_error`, without running the graph (no trace is written) |
| Blank or > 500 characters | `{"question": "   "}` | 422 |
| Qdrant stopped | `docker compose stop qdrant`, ask, **`docker compose start qdrant` right after** | 503 with the same code and fixed message as `/knowledge/query` (`knowledge_unavailable`, or `knowledge_timeout` if the connection hangs), no URL or class; the trace ends `failed` in `retrieve` |

After the 503, `docker compose ps` must show `qdrant` `healthy` again. `POST /knowledge/query` still answers as before (its tests have not changed).

**Difference with `/knowledge/query`:** with no chunk above the threshold, `/knowledge/query` asks the model with an empty context; the agent goes to `no_information` and answers the fixed text without calling the model (`agent-design.md` §1).

## 5. The trace of a run

With the `run_id` of §4:

```powershell
docker compose exec api python -m agent.cli show <run_id>
docker compose exec api python -m agent.cli list --limit 5
```

**Expected:** the question, the model, `min_score` and `top_k`, the path (`receive_question → retrieve → generate`), each node with its start, duration and route, the sources with their score (without text), the answer and, since `trace_version` 2, the five `checkpoints` of the run (written by `null`, `__start__`, `receive_question`, `retrieve` and `generate`), read before the thread was released. In the 503 case: `outcome: failed`, the node and the **error class only** (no message, which may carry a URL). Exit codes: 0 found, 1 not found, 2 wrong use. The folder keeps the last 500 traces.

## 6. The ticket's criteria

The table of each criterion with its evidence (`path:line`) is in the final report and the PR draft. The criteria are those of «Qué Vamos a Evaluar» in the ticket (`contexts/hito8/langgraph-parte1-ticket.md`, not versioned); its contrast with the work is in `analysis.md` §7.

## 7. Not verified

- **A real failure inside `generate`** (gateway answering embeddings but not chat): covered with a double in `test_agent_api.py` and `test_agent_graph.py`, not reproduced against the gateway.
- **Several API processes:** the checkpointer is in memory and only valid with `--workers 1`, like the cache.
- **Tests on Linux:** the test suites ran on the Windows host; on Linux only the Docker image was exercised (start-up, imports, the endpoint and the CLI). The `langgraph` wheels were resolved for both.

## 8. Clean-up

- The traces of the review stay in `services/api/data/agent_traces/` (git-ignored). They can be deleted without affecting anything.
- If a test user was created in `/docs`, it is in the local TinyDB, not in Supabase.
- If `qdrant` was stopped, `docker compose start qdrant` and `docker compose ps`.

## 9. Part 2: tools outside the RAG

What Part 2 adds and how to check it. Design: [`agent-design.md`](./agent-design.md) §10; decisions: [`tools-analysis.md`](./tools-analysis.md); contract: SPECS Part L §67.

**What it touches outside the agent (read-only):** the incident manager's TinyDB (`services/api/data/incidents.json`, through the API's own `IncidentRepository`) and the inventory's PostgreSQL (the demo, through the API's own engine, in a `READ ONLY` session that always rolls back). Nothing in Part 2 writes to either.

### 9.1 Tests

| What | Command | Expected |
|---|---|---|
| Graph, tools, router and evals (one step) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_tools.py tests/pipelines/test_agent_evals.py -W error` | `232 passed` (41 + 128 + 63) |
| Readers on PostgreSQL (optional; a **local** throwaway PostgreSQL, never the demo) | `$env:AGENT_READERS_TEST_DATABASE_URL = "postgresql://…@127.0.0.1:…/…"`, then `services\api\.venv\Scripts\python -m unittest services/api/tests/test_agent_readers.py` | `Ran 18 tests … OK` (without the variable: 4 skipped) |
| The rest of the API | the commands of §2 | `OK` / all passed |

What `test_agent_tools.py` proves with doubles: the 3 s limit is real (a hanging reader → `tool_fallback` in 3–4 s, the thread is a daemon), the router's validation (an id not in the question, a prefix under 8 hex characters, a filter outside the vocabulary, a second tool), its fallback rule (a failing, slow or unusable model → `incidents` if the question carries a reference, `knowledge` if not; when the model answers, its decision wins), the unsupported criteria (alone → no count and no list; with an applied one → they go first), the templates and fixed fallbacks (no status or stock in any fallback), and the trace v3 fields. What `test_agent_architecture.py` proves: the tool code calls no write method, and only `router.py` imports `knowledge_index`, inside a function.

### 9.2 In Docker

By `localhost:3001/backend` (or `/docs`), *Authorize* with any user, `POST /agent/query`:

| Question | Expected (200 unless stated) |
|---|---|
| «¿En qué estado está la incidencia `<a real UUID from GET /api/incidents>`?» | «La incidencia … está en estado «…».» with the same status as `GET /api/incidents/{id}`, then «Fuentes: gestor de incidencias» |
| «¿Cuánto cuesta un programa de formación de 8 semanas?» | 6.200 USD, «Fuentes: … pricing-model …» (as in Part 1) |
| «¿En qué estado está la incidencia `<UUID>` y qué garantía ofrecéis si el candidato no funciona?» | The status first, then the replacement guarantee; «Fuentes:» with «gestor de incidencias» and a knowledge-base citation |
| «¿Tenemos stock de hubs USB-C?» | «Del producto «Hub USB-C» (SKU …) hay N unidades…» with the stock of `GET /inventory/products` |
| «¿En qué estado está la incidencia 00000000-0000-4000-8000-000000000000?» | «No encuentro ninguna incidencia con ese identificador…», no status |
| «¿En qué estado está el ticket 482?» | The fixed answer explaining that incidents are identified by a UUID; nothing read |
| «¿Está resuelta la incidencia `<first 8 characters of an open one>`?» | Its real status («open»), never "not found" |
| «¿Cuántas incidencias hay en la sucursal de Madrid?» | «El gestor de incidencias no tiene la sucursal «Madrid». Las sucursales son: …», with no figure; `cause: unsupported_filter` in the trace |
| «¿Cuántas incidencias abiertas hay en la sucursal de Madrid?» | Starts with «No he podido filtrar por «Madrid»: …»; then «Con el resto de criterios:» and the open ones |
| `docker compose stop qdrant`, then an incident question and a knowledge question, then **`docker compose start qdrant`** | Incident: 200 (the tools do not depend on the RAG). Knowledge: the same 503 `knowledge_unavailable` as Part 1 |

Then `docker compose exec api python -m agent.cli list --limit 10`: one line per run with its sources in order (`incidents`, `knowledge`, `incidents,knowledge`, `inventory`) and its path; and `show <run_id>` of the incident run: `trace_version` 3, `sources_used`, `route` (the validated decision) and, in `lookup_incidents`, `tool` with the input, the id and status, the cause and the error class — no title, no description.

**The "service down" fallback** is not reproduced by stopping the incident manager (it lives inside the API process): it is in the recorded trace `incident_manager_timeout` (a hanging reader injected only for that case, 3012.1 ms → `tool_fallback`) and in `test_agent_api.py` (`get` raising → 200 with «No he podido confirmar…» and `unavailable`/`OSError` in the trace).

### 9.3 Re-recording the traces

From `services/api`, with Qdrant indexed (does not print the `.env`):

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py incident_status_real inventory_stock_hub
```

With case ids it records only those. It reads the local incident manager and the inventory of `DATABASE_URL` with the API's read-only readers, refuses to save a trace with a secret, a URL or a `description`, and fails if `incidents.json` changed. Then read the new answers and run the evals.

### 9.4 Not verified in Part 2

- The PostgreSQL `statement_timeout` and `READ ONLY` against the demo (checked against a local PostgreSQL 17 only).
- The real incident manager actually hanging (simulated by an injected reader).
- The router with questions far from the test set: it is evaluated on 14 recorded cases and the brief's examples.
