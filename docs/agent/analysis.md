# LangGraph agent, Part 1: analysis (Phase 0)

> _Versión en español: [analysis.es.md](./analysis.es.md)._

Branch `feature/langgraph-agent-base`, created from `main` at `c2f5b6a` (the merge of PR #43, the Milestone 7 RAG). This document is Phase 0: what has been checked in the code versus what is assumed, how decisions A–I of the assignment are applied, the `langgraph` version and its wheels, and the risks. Later phases extend it in §7 when a decision changes.

## 1. Sources read

| Source | What it gives |
|---|---|
| The Part 1 assignment (the user's master prompt, 2026-12-11) | Decisions A–I, phases, authorised dependencies (only `langgraph`), minimum evals and report format |
| `contexts/hito8/langgraph-parte1-ticket.md` | Did not exist in the checkout during Phases 0–4 (D0, **resolved 2026-12-14**: the user saved it then; contrast in §7) |
| [`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md) (BRIEFING) | Audience (Marcos Ibáñez's SDRs and account managers), salesperson voice, the 22 % rule, timelines as averages, threshold and "not enough information" |
| [`docs/rag/rag-design.md`](../rag/rag-design.md), [`docs/rag/analysis.md`](../rag/analysis.md) | `retrieve()`/`generate_answer()`/`query()`, threshold 0.25, per-call timeouts, five 503 causes, gpt-6-luna, §8 "how the agent will reuse it" |
| `AGENTS.md`, `memory-bank/{projectbrief,techContext,progress}.md`, the `memory-bank-sync` skill, `services/README.md` | Pre-commit flow, folder convention, validation per subproject |
| `data/pipelines/knowledge_rag.py`, `data/pipelines/knowledge_index.py` | Real signatures, configuration read on import, error classification |
| `services/api/app/{main.py,core/config.py,core/errors.py}`, `app/modules/knowledge/*`, `SPECS.md` Part K | How a router is registered, the knowledge 503 and how the query is injected into `app.state` |
| `services/Dockerfile`, `services/.dockerignore`, `docker-compose.yml` | What the image copies and what Compose mounts |
| `services/api/tests/{__init__,test_knowledge_architecture,test_reporting_architecture,test_requirements_lock}.py`, `tests/pipelines/conftest.py` | What the architecture tests pin and how `tests/pipelines` is split by environment |

## 2. Verified versus assumed

| Statement | Status | Evidence |
|---|---|---|
| The Part 1 ticket is in `contexts/hito8/` | **False until 2026-12-14** | `ls contexts/` → `COMPANY-CHOICE.md CONTEXT.md dev-55 hito1 hito2 hito3 hito7 sales-forecasting`. The master prompt was the specification (D0) until the user saved the ticket |
| `retrieve()` returns dicts with the payload and `score`, highest first, and may return 0 | **Verified** | `data/pipelines/knowledge_rag.py`, `retrieve()`: `[{**point.payload, "score": …}]`, filtered by `min_score` and sorted |
| `generate_answer(question, context)` accepts an empty context and **still calls the model** | **Verified** | `generate_answer()` docstring; `format_context([])` returns `NO_CONTEXT`. The agent's `no_information` node does not call it (C) |
| `generate_answer()` only needs `source_document`, `section` and `text` from each chunk | **Verified** | `citation()` reads `section` and `source_document`; `format_context()` reads `text` |
| Importing `knowledge_rag` reads `RAG_TOP_K`/`RAG_MIN_SCORE` and may fail with `KnowledgeConfigError` | **Verified** | `RAG_TOP_K = top_k_from(os.environ)` at module level. That is why the agent imports `knowledge_rag` on a node's first run, not when compiling (E) |
| The knowledge 503 is built with `unavailable(error)` and `KnowledgeUnavailableError` | **Verified** | `app/modules/knowledge/service.py` (`unavailable`, `failure_reason`) and `app/core/errors.py:215` |
| `services/` is on `sys.path` in the API suite (hence `import telemetry`, `import task_queue`) | **Verified** | `services/api/tests/__init__.py:8`. A `services/agent/` package imports as `agent` with no change |
| The image copies each `services/` library next to `app/` and Compose mounts it on top | **Verified** | `services/Dockerfile`: `COPY telemetry ./telemetry`, `COPY task_queue ./task_queue`…; `docker-compose.yml` (`api`): `./services/task_queue:/app/api/task_queue` |
| No test pins the list of `COPY` lines for `services/` libraries today | **Verified** | `grep -rn "COPY task_queue" --include=*.py` finds nothing. Phase 1 adds a test that pins `COPY agent ./agent` and the mount |
| `services/api/data/` is git-ignored and mounted at `/app/api/data` | **Verified** | `.gitignore:34`; `docker-compose.yml` (`api`): `./services/api/data:/app/api/data` |
| The suite's fingerprint of `services/api/data` only looks at `data/*.json` (not subfolders) | **Verified** | `services/api/tests/conftest.py`, `_data_fingerprint()` uses `glob("*.json")`. Even so, no test writes traces into the real folder (a temporary one is used) |
| `langgraph` has Python 3.14 wheels on Windows and Linux, with its transitive dependencies | **Verified** | §3 |

## 3. `langgraph`: version, transitive dependencies and wheels

Resolved with `uv pip compile` (uv 0.12.21) for `langgraph` with wheels only (`--only-binary :all:`), Python 3.14, for `x86_64-manylinux_2_28` and for `windows`: both resolve without building anything.

- **`langgraph` 1.3.2**, with `langgraph-checkpoint` 4.3.2 (the `InMemorySaver`), `langgraph-prebuilt` 1.1.3, `langgraph-sdk` 0.4.16 and `langchain-core` 1.9.4.
- **Transitive dependencies that matter:** `langsmith` 0.16.12 (brought by `langchain-core`), `ormsgpack`, `xxhash`, `zstandard`, `uuid-utils`, `jsonpatch`, `tenacity`, `pyyaml`, `requests` and `websockets`. None is direct: `pyproject.toml` only gains `langgraph`.
- **`langsmith` is transitive and not authorised as a direct dependency.** It only sends traces if `LANGSMITH_TRACING`/`LANGCHAIN_TRACING_V2` are on and there is a key. The `agent` package forces those flags to `false` before importing `langgraph`, and a test checks it against a local endpoint that records connections (§4, "LangSmith").
- **Possible clash:** the isolated resolution picks `httpx` 0.29, and the API's `dev` group pins `httpx>=0.28,<0.29`. uv resolves the whole project together, so Phase 1 checks which version ends up in `uv.lock`; if `langgraph` required 0.29, that would be a separate decision.

## 4. How decisions A–I are applied

**A. Location.** `services/agent/` (package `agent`): `state.py`, `nodes.py`, `graph.py`, `tracing.py`, `runner.py` and `cli.py`. It is an API library, like `telemetry` and `task_queue`: `COPY agent ./agent` in `services/Dockerfile` and `./services/agent:/app/api/agent` in Compose. The endpoint lives in `services/api/app/modules/agent/`. New architecture tests (`services/api/tests/test_agent_architecture.py`): the exact `COPY` and mount, `agent` without FastAPI or `app`, without direct `openai`/`qdrant_client`, without `query()`, `knowledge_rag` imported lazily, and only `app/modules/agent/` imports `agent` and nobody in `app/` imports `langgraph`.

**B. State.** `AgentState` (`TypedDict`): `run_id`, `question`, `chunks` (`source_document`, `section`, `chunk_index`, `score`, `text`), `answer`, `outcome` (`answered`, `no_information` or `invalid_question`) and `error` (the invalid question's code). **No history:** Part 1 is single-question; the endpoint has no session or client `thread_id`, each run is a new `run_id` and the checkpoint is released when the trace is saved. Keeping history would be unused memory and a privacy risk. `outcome` is used instead of `route`: routes are decided by the routing functions (D) reading the state, and the trace records them (G).

**C. Nodes.** `receive_question` (normalises: trims and collapses spaces; validates empty and > 500 characters, the same limit as `KnowledgeQuestion`, checked by a test), `retrieve` (`knowledge_rag.retrieve(question)`), `generate` (`knowledge_rag.generate_answer(question, chunks)`), `no_information` (fixed text with «Fuentes: ninguna», **no LLM**) and `invalid_question` (→ `END` with the error). **A deliberate difference from `/knowledge/query`:** there, with 0 chunks, the model receives the empty context and writes the sentence itself; here the agent does not spend a call to the gateway (which is rate-limited) when it already knows there is no context, and the answer is deterministic. Both use the same threshold, so they agree on when there is no information.

**D. Conditional edges.** `route_after_question` (`error` → `invalid_question`, otherwise → `retrieve`) and `route_after_retrieve` (empty `chunks` → `no_information`, otherwise → `generate`). `add_conditional_edges` with an explicit map of destinations.

**E. Compilation.** `build_graph(rag=None)` returns the uncompiled `StateGraph` and `compile_graph(checkpointer=None)` compiles it. `create_app` compiles it once and keeps it in `app.state`. `knowledge_rag` is imported on a node's first call, so compiling does not read the RAG configuration. A test with a broken graph (an edge to a missing node and an unconnected node) fails at compile time.

**F. Checkpointing.** `langgraph`'s `InMemorySaver`, `thread_id = run_id` (uuid4). Test with `get_state_history`. In the API, the runner deletes the thread (`delete_thread`) as soon as the trace is on disk, whether the run succeeded or not: memory does not grow with runs.

**G. Trace.** One JSON per run, our own (no LangSmith), written atomically to `AGENT_TRACES_DIR` (by default `services/api/data/agent_traces/`, git-ignored and mounted in Docker). Fields: `run_id`, date, generation model, threshold, question, outcome and, per node in order: name, start, duration, result (chosen route; number of chunks with `source_document`, `section` and `score`, without the text; answer length and text) and error (class only). Retention: a cap of 500 files, the oldest are deleted. A failed run's trace is saved too. Lookup: `python -m agent.cli show <run_id>`. **How each node is timed:** a wrapper per node that receives the recorder through the run's `config`; without one (someone calling the graph directly) it does nothing. Confirmed against the installed version in Phase 2.

**H. Endpoint `POST /agent/query`.** Reuses `KnowledgeQuestion` (422 before the graph), answers `{"answer", "run_id"}`, `def` handler, token like the rest, `Cache-Control: no-store`. It only calls the runner in `app.state`. Failures go through `app.modules.knowledge.service.unavailable` (same five 503s, same log). Contract in `SPECS.md`, Part L.

**I. Evals against traces.** Real traces (real Qdrant and gateway) saved as fixtures in `data/eval/agent/traces/`, generated with a documented command. The simulated failure is generated with the real graph and Qdrant unreachable (a closed port on `127.0.0.1`): the failure is real and the trace keeps only the error class. `tests/pipelines/test_agent_evals.py` reads the fixtures (five minimum evals and a check that they carry no secrets or URLs); `tests/pipelines/test_agent_graph.py` tests the graph with doubles, without network. `conftest.py` gains a `HAS_AGENT_ENV` gate.

## 5. Risks

- **The gateway is not deterministic** (not even at 0): the evals read recorded traces, so they are stable, but regenerating may change the text. The grounding checks look for facts (6.200 USD, Marcos Ibáñez, pricing-model), not whole sentences.
- **Gateway rate limit** (429 after ~40 calls in a row): generating the fixtures is a handful of calls; the Docker checks are spaced out.
- **The question goes into the trace** (the evals need it). It may contain a prospect's name. Mitigation: git-ignored folder, a 500-file cap and never chunks or secrets.
- **Image weight:** `langgraph` and `langchain-core` add dependencies to the API; measured in Phase 1.
- **`langsmith` installed:** mitigated with the forced flags and the test (§3).
- **Missing ticket (resolved 2026-12-14):** the ticket asked for one thing the master prompt did not spell out (a badly typed state must fail at compile time); it was added (§7).

## 6. Decisions taken without asking

- **D0 (resolved 2026-12-14).** Without the ticket in the checkout, the specification was the master prompt. The user saved the ticket on 2026-12-14; it was contrasted with Phases 0–4 (§7) and the final report's criteria table follows its «Qué Vamos a Evaluar».
- **D1.** `outcome` in the state instead of `route` (B).
- **D2.** `knowledge_rag` is loaded lazily through an injectable provider (`RagSteps`), which the tests replace without network.
- **D3.** Failure fixture with a really unreachable Qdrant, instead of a double.
- **D4.** Trace cap of 500 files.

## 7. Change log of this analysis

- **Phase 0 (2026-12-11):** first version.
- **Phase 1 (2026-12-11):** `uv add` resolved `langgraph` 1.3.2 in the API project without changing `httpx` (0.28.1). The only bump to an existing package: `certifi` 2026.7.22 → 2026.11.20, because `langchain-core` 1.9.4 requires `certifi>=2026.10.19` (checked with `uv pip compile`). The image grows by ≈ 41 MB.
- **Phase 2 (2026-12-11):**
  - **E, verified:** langgraph 1.3.2 rejects at compile time an edge or a conditional destination to a missing node and a graph without an entry point, but **it compiles an unconnected node**. `compile_graph()` checks it on `get_graph()` (every node reachable from `START`) and turns langgraph's `ValueError` into `GraphStructureError`. "Path to `END`" is not checked: in langgraph a node without outgoing edges ends the run (the drawn graph joins it to `END`), so it is not a structural error.
  - **LangSmith:** with the flags on and a fake key pointing at a local endpoint, a langgraph graph without `agent` opens connections (`GET /info`, `POST /runs/multipart`); the same graph through `agent.graph`, none. The test does both, so the control proves it would detect a send. The pytest process switches the flags off when importing `agent.graph`; the control starts from an environment without them.
  - **Cost of importing `langgraph.graph`:** ≈ 2 s warm; the first time on Windows, 28.7 s (bytecode).
- **Phase 3 (2026-12-11):**
  - **G, how each node is timed:** confirmed: the recorder goes in `config["configurable"]` and reaches the wrapper (`trace_node`), which langgraph requires to be typed as `RunnableConfig` (any other type raises a `UserWarning`). Checkpoint metadata does not copy that object.
  - **LangSmith is switched off in `agent/__init__.py`** (not in `graph.py`): so it is off even if another module of the package (`runner.py`) imports `langgraph` before `graph`.
  - **A failed run's `run_id`** travels as a note on the exception (`add_note`; `runner.run_id_of`), not in its message: the API and the CLI can quote it without touching the 503 classification.
  - **A trace that cannot be written does not drop the answer:** an `agent trace not saved` log line with the error class.
  - **Provider down during the phase:** at 19:35 UTC, the RAG's own `embed()` (without the agent) gave `APITimeoutError` with the 4 s limit and also with 40 s, as did generation; `https://llm.4geeks.ai/` did not answer in 20 s while PyPI did. The first real trace saved is that failure (`retrieve`, `APITimeoutError`).
- **Phase 4 (2026-12-11):**
  - **H, applied:** `app/modules/agent/` (`schemas.py` reuses `KnowledgeQuestion`; `service.py` builds the runner; `router.py` only runs it and translates failures with `knowledge.service.unavailable`). `AGENT_TRACES_DIR` in `Settings` (by default `services/api/data/agent_traces`). Contract in `SPECS.md` Part L (§63–§66) and the variable in §7 and `.env.example`.
  - **Defensive answer:** if the runner returned `invalid_question` (unreachable over HTTP, because Pydantic validates first), the route answers 422 with the node's text, never a 200 without an answer.
  - **`test_serialization.py`** counts the audited endpoints: it goes from 39 to 40 with `POST /agent/query`, as it went from 38 to 39 with `/knowledge/query`. It is not a test of the RAG or of `/knowledge/query`, whose assertions do not change.
  - **Docker, with the gateway still down (19:47 UTC):** 401 without a token, 422 with an empty body, a blank question, 501 characters and an extra field; a real query gave 503 `knowledge_timeout` in 6.10 s with `Cache-Control: no-store`, the `knowledge query failed: reason=timeout error=APITimeoutError` line and its failure trace. The real 200 and the 503 with `qdrant` stopped are pending on the provider (with the gateway down, `retrieve()` fails at the embedding before reaching Qdrant).
- **Phase 5 and 6 (2026-12-11), stopped by the provider:**
  - **Written, not committed:** the eval cases (`data/eval/agent/questions.json`), the recording script (`scripts/record_agent_traces.py`), the evals (`tests/pipelines/test_agent_evals.py`) and the Phase 6 documentation. Phase 6 is not committed before Phase 5 because it names fixtures that do not exist yet.
  - **Blocking point:** `https://llm.4geeks.ai` did not answer from 19:35 to 20:28 UTC (checked every 45 s for 30 minutes; DNS resolves and PyPI answers). Without it no real trace can be recorded, so the evals have not run. The master prompt (§6) says to stop when the provider does not answer persistently; the exact resume steps are in `memory-bank/progress.md`.
- **Contrast with the ticket (2026-12-14):** the user saved `contexts/hito8/langgraph-parte1-ticket.md`. Requirement by requirement, against Phases 0–4:
  - **Minimal state, single-responsibility nodes, conditional edges, empty question → END, no context → honest answer, `retrieve()` and `generate_answer(question, context)` in separate nodes, no `query()`, reuse of `data/pipelines`, checkpointing, a trace that can be looked up, endpoint without business logic and clear errors:** already covered, as the master prompt asked.
  - **Not covered: a badly typed state must fail at compile time** («nodo sin conexión, estado mal tipado, etc.»). Measured on langgraph 1.3.2: a graph whose state is `int` or `dict`, or a TypedDict without `chunks`, compiles; only an annotation with an undefined name fails (`NameError`, when the `StateGraph` is created). **Fix:** `compile_graph()` checks before compiling that the state is a TypedDict with the same keys, types and required keys as `AgentState`, and raises `GraphStructureError` otherwise. Four new tests in `test_agent_graph.py` (`dict` and `int`, a missing key, a wrongly typed key, and that the agent's graph uses `AgentState`); the small test graph moves from `StateGraph(dict)` to `StateGraph(AgentState)` so that each broken-graph test still fails for its own reason. 30 → 35 tests.
  - **Interpreted differently, kept:** the ticket asks for checkpointing so that a run «pueda inspeccionarse o retomarse». The runner releases the thread once the trace is saved (decision F of the master prompt): a finished run is inspected through its trace, not through the checkpointer, and is not resumed. The history of every transition is checked in the tests before the thread is released.
  - **The ticket's example eval** («el nodo retrieve debe ejecutarse antes que query») is eval 1: `retrieve` before `generate`, once each (the agent has no `query` node).
  - **Delivery:** a PR with the `langgraph-agent-base` label, an export of a complete trace and the evals' output: in `contexts/hito8/pr-draft.md`. Opening it is the user's step (no push or PR in this work).
- **Phases 5–7 resumed (2026-12-14):**
  - **Gateway back:** the six traces recorded at 18:10 UTC with the paths expected; answers read by hand before committing them (`agent-design.md` §8). Evals `22 passed`.
  - **Docker:** `api`, `ui` and `flower` had exited with 255 at the same time (a Docker restart: the last API log lines were `/health` 200); `docker compose up -d` brought them back `healthy`, as the master prompt allows. Real 200 for the four report questions, 401, four 422 and 503 `knowledge_unavailable` with `qdrant` stopped (started right after: `healthy`, 13 points).
  - **Image, measured:** the `agent` package is in the shared `runtime` stage of `services/Dockerfile`, like `job_runner`, `reporting` and `telemetry`, so it is also present in the `worker` and `flower` images. It is mounted and imported only in `api` (what `test_agent_architecture.py` pins). Kept: splitting the stage would change the image of the other services for no gain.
- **Checkpoints in the trace (2026-12-14, after the user's audit):** the checkpointing was only visible in the tests with doubles; in a real run the thread was deleted when the trace was saved and nothing was left of it.
  - **Change:** `AgentRunner` reads the thread's history (`get_state_history`) before `delete_thread` and saves it in the trace as `checkpoints`, oldest first: `checkpoint_id`, `step` (`metadata.step`), `source`, `written_by` and `next`. `trace_version` goes to 2; `TraceStore` and the CLI still read version 1, refuse an unknown version in `show` (`TraceVersionError`, exit 1) and skip it in `list`.
  - **Measured on langgraph 1.3.2:** the checkpoint metadata only has `source`, `step` and `parents` (no `writes`), so the node that wrote a checkpoint is the previous checkpoint's `next` (`__start__` at step 0, none for the input). In a failed run the last checkpoint is the one before the failing node (`next` = that node).
  - **If the history cannot be read** (or there is no checkpointer), `checkpoints` is `null`, a line `agent checkpoints not read: run_id=… error=<class>` is logged and the trace and the answer are kept.
  - **Evidence:** `test_agent_graph.py` from 35 to 41 tests; the six fixtures re-recorded at 18:29 UTC (answers read: still grounded; the discount now also states the guarantee's condition, which is in `nexova-pricing-model.es.md`); eval 6 in `test_agent_evals.py` (one checkpoint per transition in the order of the `path` for the three answered runs) and eval 5 extended (the checkpoints stop before `retrieve`): 25 passed. A new run by `POST /agent/query` in Docker (`11b5c9ce-afd8-4f51-998e-a5cf4936f3f8`) saved a version 2 trace with its five checkpoints, and `agent.cli show` still reads the earlier version 1 traces.
