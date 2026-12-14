# LangGraph agent, Part 2: analysis of the tools outside the RAG (Phase 0)

> _Versión en español: [tools-analysis.es.md](./tools-analysis.es.md)._

Branch `feature/langgraph-external-tools`, created from `main` at `dda7639` (the merge of PR #44, Part 1). This document is Phase 0: what has been checked in the code versus what is assumed, how decisions A–K of the assignment are applied, and the risks. Later phases extend it in §7 when a decision changes.

## 1. Sources read

| Source | What it gives |
|---|---|
| The Part 2 assignment (the user's master prompt, 2026-12-14) | Decisions A–K, phases, no new dependencies, minimum evals and report format |
| `contexts/hito8/langgraph-parte2-ticket.md` (git-ignored; read, not copied) | The tech lead's brief: a read-only tool over the live incident manager, an optional inventory tool, typed contracts, explicit numeric timeout, honest fallback, routing decided by the agent, one responsibility per tool, trace with sources and order, ≥ 2 routing evals |
| [`docs/agent/agent-design.md`](./agent-design.md), [`docs/agent/analysis.md`](./analysis.md), `services/agent/*.py` | The Part 1 graph, state checks, trace v2, runner, CLI and their tests |
| `services/api/app/main.py`, `app/modules/incident_manager/{repository,models,router}.py`, `SPECS.md` Part E, [`docs/centralized-incident-manager.md`](../centralized-incident-manager.md) | The incident repository, its read methods, the instance the API uses and the authentication of its routes |
| `packages/shared/nexova_shared/incidents/{vocabulary,rules}.py` | The vocabulary (statuses, categories, origins, branches) and `validate_filters` |
| `services/api/app/modules/inventory/{service,database,router,schemas,seed}.py`, `SPECS.md` Part F | The read functions of the inventory, the engine, `AssetRead` and the seed's product names |
| `data/pipelines/knowledge_index.py`, `knowledge_rag.py` | The LLM client (`llm_settings`, `llm_client`, `llm_timeout`), the generation model and the RAG steps |
| `services/api/tests/test_agent_architecture.py`, `test_agent_api.py`, `tests/pipelines/{conftest,test_agent_graph,test_agent_evals}.py`, `scripts/record_agent_traces.py` | What Part 1 pins and how the evals are recorded |

## 2. Verified versus assumed

**Verified in the code (2026-12-14):**

- **Incident repository.** `IncidentRepository` (`services/api/app/modules/incident_manager/repository.py:79`) has two read methods: `find(*, status, origin, branch, category)` (`:101`, AND of the filters, newest first) and `get(incident_id: UUID)` (`:121`, `None` if it does not exist), plus `summary()` (`:153`). Its writes are `create` (`:127`), `change_status` (`:134`) and `seed` (`:163`). Reads never create the file (`_documents`, `:93`): without a database they return `[]`.
- **The instance the API uses.** `create_app` builds one repository, `app.state.incident_repository = IncidentRepository(settings.incidents_db_path)` (`app/main.py:82`), and the router reads it from there (`get_incident_repository`, `incident_manager/router.py`). The runner is built after it (`app/main.py:98`), so the adapter can receive that very instance.
- **The record.** `Incident` (`incident_manager/models.py`) has `id, title, description, category, status, origin, branch, created_at, updated_at`; `GET /api/incidents/{id}` answers all nine (`IncidentRead`), the list all but `updated_at`.
- **Vocabulary.** `IncidentStatus` (`open, in_progress, resolved, discarded`), `IncidentOrigin` (`customer, branch, internal`), `IncidentCategory` (8 values) and `Branch` (`central, valencia_operations, miami_office, remote`) live in `nexova_shared.incidents.vocabulary`; `validate_filters` rejects any value outside them.
- **Inventory.** `inventory.service.list_assets(session)` (`service.py:90`) and `get_asset(session, asset_id)` (`:96`, raises `AssetNotFoundError`) compute `current_stock` in one query and return `AssetRead` (`id, name, sku, category, office, current_stock`). The writes are `create_asset` (`:108`), `add_inbound_order` (`:190`), `add_outbound_order` (`:208`), `create_inbound_order` (`:264`) and `create_outbound_order` (`:282`). The engine is one per app, `app.state.inventory_engine` (`app/main.py:74`), `NullPool` with `connect_timeout=5` (`database.py:41`) against Supabase (the demo).
- **Authentication.** `create_app` registers `incident_manager_router` (`app/main.py:106`), `inventory_router` (`:109`) and `agent_router` (`:127`) with the same `dependencies=[Depends(get_current_user)]` (`:102`). `GET /api/incidents`, `GET /api/incidents/{id}` (`incident_manager/router.py:228` and `:261`) and `GET /inventory/products*` (`inventory/router.py:84` and `:102`) declare no role check: any active user with a valid Bearer reads them. So whoever passes `/agent/query` already has permission for the reads the tools do.
- **The cache.** `GET /api/incidents` (30 s) and `GET /inventory/products*` (60 s) are cached in the router (`app/core/cache.py`). The adapters call the repository and the service, not the routes: the agent reads the live value.
- **LLM client.** `knowledge_index.llm_settings()` reads `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL` and `GENERATION_MODEL`; `llm_client(settings)` is cached per configuration with `max_retries=0`; `llm_timeout(read_seconds)` gives a short connect (2 s). `generate_answer` uses `GENERATION_MODEL` with `temperature=0.1`.
- **What Part 1 pins.** `test_agent_architecture.py` forbids `app`, `fastapi`, `openai`, `qdrant_client` and **`knowledge_index`** in `services/agent`, and `knowledge_rag` at module level. The Part 1 unit tests and evals assert the exact path `receive_question → retrieve → generate` and its checkpoints.
- **Local data.** `services/api/data/incidents.json` (mounted in the `api` container) has 97 incidents; `91fa0c77-d6cb-442a-945c-c49cfe5520f4` exists (`open`). The inventory seed names six products (`seed.py:49–54`), among them «Hub USB-C» and «Ratón ergonómico».

**Assumed (to verify in later phases):**

- That the gateway's `GENERATION_MODEL` returns parseable JSON when asked to, at `temperature=0` and within 5 s (Phase 3, real traces in Phase 5).
- That Supabase answers the inventory reads within 3 s (Phase 4/5). If it does not, the inventory fallback is the recorded trace (the assignment allows it).
- That `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout` behave in the Supabase transaction pooler (port 6543) as in plain PostgreSQL: both are transaction-scoped, which is what a transaction pooler keeps.

## 3. Transport: in process (option b), and why

The agent runs inside the API (`app.state.agent_runner`). Calling `GET /api/incidents` over HTTP from inside the same process would need the API to call itself: with `--workers 1` the request would wait for a worker that is busy serving `/agent/query` (the handler is `def`, so it runs in the thread pool, and the self-call would only work while threads are free), and there are no service credentials (only user JWTs; minting one for the agent would be a new kind of secret). The ticket accepts both transports and rejects only a fake dataset; option (b) reads the same repository instance and the same service functions the routes use, so the data is exactly the API's, live and without the cache.

**Authentication for the PR:** the incident and inventory reads need the Bearer of an active user, for any role. `/agent/query` requires that same Bearer for any role before the graph runs, so the tools perform reads that the person asking is already entitled to. No token is created, stored or forwarded: in process there is no HTTP hop to authenticate.

## 4. How decisions A–K are applied

- **A.** `memory-bank/progress.md` records that Part 1 was merged with PR #44 (`dda7639`); the `techContext.md` heading says so too.
- **B.** `services/agent/tools.py` defines the `IncidentReader` and `InventoryReader` Protocols (read methods only) and the typed contracts. `services/api/app/modules/agent/readers.py` implements them: `IncidentRepositoryReader` over `app.state.incident_repository` (only `find` and `get`) and `InventoryServiceReader` over `app.state.inventory_engine` (only `list_assets` and `get_asset`, in a read-only transaction that is always rolled back). `build_agent_runner` receives both; `services/agent` still never imports `app`.
- **C.** `lookup_incidents(reader, query)` and `lookup_inventory(reader, query)`: one responsibility each, typed input and output (TypedDict). Incident output: `found`, `total` and up to 10 incidents with `id, title, category, status, origin, branch, created_at, updated_at`. **No `description`**: it is free text written by staff that may carry personal data of candidates or clients (the CSV origin is customer tickets), it is not needed to answer "what state is it in", and the trace stores the tool output. The adapter drops it, so it never reaches the agent. Inventory output: `id, sku, name, category, office, current_stock`.
- **D.** `TOOL_TIMEOUT_SECONDS = 3`. Every tool call runs in a daemon thread and is waited for at most 3 s (`call_with_timeout`); on timeout the graph goes on to the fallback and the thread is abandoned (Python cannot kill it; a daemon thread does not block shutdown). In PostgreSQL the transaction also runs `SET LOCAL statement_timeout = 3000`.
- **E.** `tool_fallback`: fixed answers, no LLM, per tool and cause (`timeout`, `unavailable`, `not_found`, and `no_reference` when the question names an identifier that is not a valid UUID or prefix — the tech lead's "ticket 482"). A tool failure is never a 503: the run ends with 200 and the honest answer; the trace keeps the cause and the error class.
- **F.** `compose_tool_answer`: a deterministic template (status, category, origin, branch, dates) that ends in «Fuentes: gestor de incidencias» or «Fuentes: inventario». The model never sees the tool's data, so it cannot invent a status.
- **G.** `route_question`: `GENERATION_MODEL` with the `knowledge_index` client, `temperature=0`, a hard 5 s limit, and a JSON answer validated against a schema (`sources` and the arguments of each tool). Then deterministic checks: an id or prefix that does not appear literally in the question is discarded, a filter outside the vocabulary is discarded, at most one tool per run (§6), the tool goes before knowledge. If the model fails, times out or returns invalid JSON, the route is `knowledge` (Part 1) and the trace says why. The `architecture` test is relaxed for this one case: `knowledge_index` may be imported **inside a function of `agent/router.py`** only; `openai` is still forbidden.
- **H.** `receive_question → route_question →` `lookup_incidents | lookup_inventory | retrieve`; each lookup → `compose_tool_answer | tool_fallback`; after them, `retrieve` if knowledge is pending, otherwise END; `generate | no_information` → `combine_answers` if a tool answered first, otherwise END. `combine_answers` joins the two texts without any LLM. `compile_graph()` keeps its checks (every node reachable, typed state).
- **I.** New state keys: `route` (the validated decision), `tool_result` (the typed output or the failure) and `tool_answer` (the text of the tool part). No history.
- **J.** Trace version 3: `sources_used` (in order, derived from the nodes that ran), `route` (sources, validated arguments, fallback and reason, discarded proposals; never the raw model text), each tool node's input, output summary (ids and statuses, no `description`), duration, cause and error class, and the checkpoints as in v2. Versions 1 and 2 are still read. The CLI `list` shows the sources.
- **K.** `/agent/query` keeps `{answer, run_id}` and no logic of its own. A tool failure is a 200 with the honest answer; a RAG or LLM failure on the knowledge route is the same 503 as before.

## 5. What Part 1 behaviour changes and what does not

- `/knowledge/query` does not change (it does not use the agent).
- A knowledge question gets the same answer path (`retrieve` once, then `generate` or `no_information`) with the **original** question; the only difference is the `route_question` node in between, one extra LLM call (≈ 1–2 s) whose failure falls back to knowledge.
- An invalid question still ends in `invalid_question` without calling any model (the router comes after `receive_question`).
- The Part 1 tests that assert the exact path, edges or checkpoints get `route_question` added; the behaviour they check is kept. The Part 1 fixtures are re-recorded with trace v3 and their evals keep passing with the new path.

## 6. Risks

| Risk | Mitigation |
|---|---|
| The model routes a status question to knowledge (or the opposite) | Evals over real traces (Phase 5); the prompt describes each source with examples; a router failure is visible in the trace (`route.fallback`) |
| The model invents an id | Discarded unless it appears literally in the question; a discarded id never turns into a listing (`no_reference`) |
| A slow TinyDB or Supabase hangs the run | 3 s hard limit per call (thread + `future`-style wait) and `statement_timeout` in PostgreSQL; the abandoned thread is a daemon |
| A write slips into a tool | Protocols with read methods only, adapters that hold the repository privately, an AST test over `services/agent` and `app/modules/agent/readers.py`, and a read-only transaction that is always rolled back (in SQLite, `PRAGMA query_only`) |
| Personal data in the trace or the answer | No `description` anywhere; the trace stores ids and statuses, not free text from the incident manager beyond the title |
| Two tools in one question | Out of scope: at most one tool per run (the first one the model names); the other is recorded as discarded. Documented as a limit |
| One more LLM call per question (latency, 429 from the gateway) | 5 s limit and fallback to knowledge; the recorder keeps its pause between cases |

## 7. Change log of this analysis

- 2026-12-14, Phase 0: first version.
- 2026-12-14, Phase 1: `call_with_timeout` uses a daemon thread and `threading.Event.wait(3)` instead of `ThreadPoolExecutor.result(timeout=3)`: same real limit, but an executor's threads are joined at exit, so a hung read would block the API shutdown. `services/api/tests/test_inventory_database.py` now lists `modules/agent/readers.py:read_only_session` among the places that open an inventory session (the agent's request does not go through `get_db`). The read-only session is verified against a real PostgreSQL 17 (a local ephemeral container, never the demo) with `AGENT_READERS_TEST_DATABASE_URL`.
- 2026-12-14, Phase 3: verified against the real gateway (an unversioned probe): `GENERATION_MODEL` returns parseable JSON at `temperature=0` in 1.0–2.8 s and routes the six test questions as expected, including the brief's "ticket 482" (discarded → `no_reference`). The Part 1 tests that pin the path, the edges or the checkpoints now include `route_question` and use a router double; `test_agent_api.py` too. Filter-only lookups with no match are an answer ("no hay ninguna…"), not `not_found`: only a question that names one record (id, prefix or product) can be `not_found`.
- 2026-12-14, Phase 4: the six Part 1 fixtures are re-recorded here, not in Phase 5, because trace v3 makes them stale (`trace_version` 2 and a path without `route_question`); they went through the real router (all six → `knowledge`, no fallback) and their evals pass unchanged except for the added node. `scripts/record_agent_traces.py` accepts case ids to record only those, so Phase 5 adds the new cases without re-recording these. The tool node's trace keeps ids and statuses (or id, SKU and stock), never the title or the description; the error **class**, never its message. `python -m agent.cli run` has no API readers: a question routed to a tool answers the `unavailable` fallback (tools are exercised through `POST /agent/query`). In Docker, with Qdrant stopped, a knowledge question still returns the same 503 while an incident question returns 200: the tools do not depend on the RAG.
- 2026-12-14, Phase 5: the recording script builds the API's own readers (`IncidentRepositoryReader` over the local `services/api/data/incidents.json`, `InventoryServiceReader` over `DATABASE_URL` — the demo, in a `READ ONLY` session that always rolls back) and checks that `incidents.json` keeps its SHA-256. The timeout case wraps the real reader in one that hangs, injected only for that case: the real manager is never stopped. Supabase answered, so the inventory eval uses a successful run (no fallback trace was needed). Two evals beyond the brief's six: a filter listing («en curso» → `in_progress`) and the brief's "ticket 482" (`no_reference`). The fixtures carry incident titles (answers show them, as `GET /api/incidents` does), never a `description`.
