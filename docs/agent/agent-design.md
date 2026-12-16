# Design of the LangGraph sales agent (Milestone 8, Parts 1 and 2)

> _Versión en español: [agent-design.es.md](./agent-design.es.md)._

This document explains the agent without having to read the code: which graph it runs, what state it carries, what each node does, how it chooses the path, what it keeps from each run and how it is evaluated.

- **Dated decisions:** [`analysis.md`](./analysis.md) (§4 A–I and §7 log per phase).
- **Step-by-step guide to review Part 1:** [`review.md`](./review.md).
- **The RAG it reuses:** [`docs/rag/rag-design.md`](../rag/rag-design.md). The agent does not rewrite it: it calls its two steps.
- **HTTP contract:** [`services/api/SPECS.md`](../../services/api/SPECS.md), Part L.

**What it is for.** It is the same sales assistant as Milestone 7 (Marcos Ibáñez's SDRs and account managers), but as an explicit graph: each step is a node, the path is decided by functions that read the state, each run leaves one checkpoint per transition and a trace that can be looked up. Part 2 adds a router and two read-only tools outside the RAG (incidents and inventory): §10.

**Pieces:**

| Piece | File | Single responsibility |
|---|---|---|
| State | [`services/agent/state.py`](../../services/agent/state.py) | `AgentState`, `Chunk`, the 500-character limit and the fixed no-information answer |
| Nodes and routing | [`services/agent/nodes.py`](../../services/agent/nodes.py) | The five nodes and the two routing functions |
| Graph | [`services/agent/graph.py`](../../services/agent/graph.py) | `build_graph()` (nodes and edges) and `compile_graph()` (validation and compilation) |
| Trace | [`services/agent/tracing.py`](../../services/agent/tracing.py) | Per-node recording, one JSON per run and retention |
| Runner | [`services/agent/runner.py`](../../services/agent/runner.py) | One run: `run_id`, checkpoint, trace and releasing the thread |
| CLI | [`services/agent/cli.py`](../../services/agent/cli.py) | `show`, `list` and `run` |
| LangSmith off | [`services/agent/no_langsmith.py`](../../services/agent/no_langsmith.py) | The tracing flags set to `false` before importing `langgraph` |
| Endpoint | [`services/api/app/modules/agent/`](../../services/api/app/modules/agent/) | `POST /agent/query` only runs the runner |
| Evals | [`tests/pipelines/test_agent_evals.py`](../../tests/pipelines/test_agent_evals.py) + [`data/eval/agent/`](../../data/eval/agent/) | Verifiable criteria on recorded real traces |

## 1. The graph

Part 1 graph, as built (since Part 2 it has 11 nodes: §10.1). Diagram generated with `draw_mermaid()` from the compiled graph (`agent.graph.mermaid(compile_graph())`), untouched. Dashed arrows are conditional edges:

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	receive_question(receive_question)
	retrieve(retrieve)
	generate(generate)
	no_information(no_information)
	invalid_question(invalid_question)
	__end__([<p>__end__</p>]):::last
	__start__ --> receive_question;
	receive_question -.-> invalid_question;
	receive_question -.-> retrieve;
	retrieve -.-> generate;
	retrieve -.-> no_information;
	generate --> __end__;
	invalid_question --> __end__;
	no_information --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

Three possible paths, and only three:

| Path | When | External calls |
|---|---|---|
| `receive_question → retrieve → generate` | Valid question and at least one chunk with score ≥ 0.25 | Embedding + Qdrant + generation |
| `receive_question → retrieve → no_information` | Valid question and no chunk passes the threshold | Embedding + Qdrant (no generation model) |
| `receive_question → invalid_question` | Empty question or longer than 500 characters | None |

## 2. The state

```python
class AgentState(TypedDict):
    run_id: str                          # uuid4; also the checkpoint thread_id
    question: str                        # normalised by receive_question
    chunks: NotRequired[list[Chunk]]     # source_document, section, chunk_index, score, text
    answer: NotRequired[str | None]
    outcome: NotRequired[Outcome | None] # answered | no_information | invalid_question
    error: NotRequired[QuestionError | None]  # question_empty | question_too_long
```

**Why like this:**

- **Minimal:** each field is written by one node and read by another (or by the runner). `chunks` carries exactly what `generate_answer()` needs for the prompt and the citations, plus `score` and `chunk_index` for the trace. The payload's `company` and `language` are dropped: they are always `nexova` and `es`.
- **Explicit:** a `TypedDict` with names and types, not a free dict. langgraph uses it as the state schema.
- **No conversation history:** Part 1 is single-question. The endpoint has no session and receives no client `thread_id`, and each run starts with a new `run_id`. A message list would be memory nobody reads and prospect data piling up for no reason; if Part 2 needs conversation, it is added then, with its retention.
- **`outcome` instead of `route`:** routes are not stored in the state, they are decided by the routing functions reading it (§4). The trace records the observed route (§6).

## 3. The nodes

| Node | Reads | Writes | What it does |
|---|---|---|---|
| `receive_question` | `question` | `question`, `error` | Trims and collapses runs of spaces and line breaks. Empty (or not text) → `question_empty`; over 500 characters → `question_too_long` (the same limit as `KnowledgeQuestion`, checked by a test) |
| `retrieve` | `question` | `chunks` | `knowledge_rag.retrieve(question)`: the RAG's same `embed()`, `top_k` = 5 and threshold 0.25 |
| `generate` | `question`, `chunks` | `answer`, `outcome` | `knowledge_rag.generate_answer(question, chunks)`: the RAG's same prompt, model and temperature, with the chunks already retrieved |
| `no_information` | — | `answer`, `outcome` | Fixed answer «La base de conocimiento no tiene información suficiente para responder a esta pregunta.» + «Fuentes: ninguna», **without calling the model** |
| `invalid_question` | — | `answer` (`None`), `outcome` | Ends the run; the error stays in `error` |

- **Never `query()`:** `query()` is `retrieve()` + `generate_answer()` together; the graph needs them apart to decide between them. An architecture test checks it (no `.query(` call in `services/agent`), and so does a `knowledge_rag` double whose `query()` fails if anyone calls it.
- **A deliberate difference from `/knowledge/query`:** there, with 0 chunks, the model receives the empty context and writes the "no information" sentence itself. The agent already knows there is no context: it does not spend a call to the gateway (which is rate-limited), answers in milliseconds and always the same way. The threshold is the same, so both agree on when there is no information.
- **Lazy import:** `knowledge_rag` is imported the first time a node needs it (`load_knowledge_rag`). Importing it reads `RAG_TOP_K` and `RAG_MIN_SCORE`; compiling the graph does not, so the API starts without the RAG configuration.
- **Errors:** those of `retrieve()` and `generate_answer()` propagate untouched. Whoever runs the graph classifies them with `knowledge_rag.failure_reason()`; in the API, with the same 503 as `/knowledge/query`.

## 4. The edges

- `START → receive_question`: fixed.
- `receive_question → {retrieve, invalid_question}`: conditional, `route_after_question(state)` reads `error`.
- `retrieve → {generate, no_information}`: conditional, `route_after_retrieve(state)` reads whether `chunks` is empty.
- `generate`, `no_information` and `invalid_question → END`: fixed.

Both conditional edges are declared with an explicit destination map (`add_conditional_edges(source, function, {name: node})`), so langgraph knows and draws the possible destinations, and rejects a missing destination at compile time.

**Compilation (`compile_graph`).** Compiled once: in `create_app` (with `InMemorySaver`) and in each test. It fails with `GraphStructureError` if langgraph rejects the graph (an edge or conditional destination to a missing node, a graph without an entry) if a node is not reachable from `START`, or if the state is not `AgentState` (a TypedDict with its keys, types and required keys): langgraph 1.3.2 compiles a loose node and a `dict`, `int` or incomplete state without complaint, so those two checks are ours (on `get_graph()` and on the state schema, before compiling). A node without outgoing edges is not an error in langgraph: it ends the run.

## 5. Checkpointing

- **`InMemorySaver`** from `langgraph` (no persistent checkpointer: it is not authorised and not needed for a single question).
- **`thread_id = run_id`** (uuid4, one per run).
- **One checkpoint per transition:** the input (`step -1`, next `__start__`) and one after each node. For an answer: next `__start__` → `receive_question` → `retrieve` → `generate` → nothing (5 checkpoints). Checked by `test_checkpoint_history_has_one_entry_per_transition_of_an_answered_run` with `get_state_history`.
- **In the trace (version 2):** before deleting the thread, the runner reads its history (`get_state_history`) and saves it in the trace as `checkpoints`, from the oldest to the newest: `checkpoint_id`, `step` (`metadata.step`), `source` (`input` for the input, `loop` for the rest), `written_by` and `next`. langgraph 1.3.2 no longer keeps in the metadata which node wrote a checkpoint, so `written_by` is the previous checkpoint's `next` (`__start__` at step 0, `null` for the input). For an answer: `null`, `__start__`, `receive_question`, `retrieve`, `generate`, with `next` empty in the last one. In a failed run the list ends at the checkpoint before the failing node, whose `next` is that node: it never wrote its own. Without a checkpointer, or if the history cannot be read, `checkpoints` is `null` (and a line `agent checkpoints not read` is logged with the error class); the trace is saved anyway.
- **Bounded memory in the API:** as soon as the trace is on disk (success or failure), the runner deletes the thread (`delete_thread`). The checkpointer is empty between requests; the tests check it. What it held of each transition stays in the trace.
- **`--workers 1`:** like the API cache, the checkpointer lives in the process memory.

## 6. The trace

One JSON per run, our own (no LangSmith), in `AGENT_TRACES_DIR` (by default `services/api/data/agent_traces/`, git-ignored and mounted in Docker). The runner writes it atomically (temporary file + `os.replace`) **also when the run fails**.

| Field | Content |
|---|---|
| `run_id`, `created_at` | The run's UUID and UTC date |
| `question`, `question_length` | The normalised question (cut to 500) and its length. Kept because the evals need it |
| `generation_model`, `min_score`, `top_k` | What the RAG ran with (`GENERATION_MODEL`, `RAG_MIN_SCORE`, `RAG_TOP_K`) |
| `outcome`, `answer` | `answered`, `no_information`, `invalid_question` or `failed`; the answer (`null` if it failed) |
| `error` | `{"node", "class"}` of the failed node; **never the message** (it may carry the provider's or Qdrant's URL) |
| `duration_ms`, `path` | Total duration and nodes run, in order |
| `nodes[]` | Per node: `node`, `started_at`, `duration_ms`, `route` (the node that ran next, or `__end__`), `result` and `error` (class) |
| `checkpoints[]` | Since version 2: the run's checkpoints, oldest first (§5) |
| `trace_version` | `2`. Version 1 traces (without `checkpoints`) are still read by `TraceStore` and the CLI; an unknown version is refused by `show` and skipped by `list` |

`result` per node: `question_length` (and `error` if the question is not valid); `chunks` and `sources` (`source_document`, `section` and `score`, **without the chunk text**); `answer_length`, `answer` and `outcome`.

- **How it is measured:** `build_graph(wrap=trace_node)` wraps each node. The wrapper looks for a `TraceRecorder` in the run's `config["configurable"]`; without one (someone using the graph without the runner) it does nothing. The route is **observed** (the next node that enters), not recomputed.
- **Retention:** at most 500 files; saving a new one deletes the oldest.
- **If it cannot be written** (permissions, disk), the answer is delivered anyway and an `agent trace not saved` line is logged with the error class.
- **Lookup:** `docker compose exec api python -m agent.cli show <run_id>` (and `list --limit N`). The `run_id` comes in the 200 response; a failed one's, with `list` (outcome `failed`).
- **LangSmith, never:** `langsmith` arrives as a transitive dependency of `langgraph`. `agent/__init__.py` sets `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING` and `LANGCHAIN_TRACING_V2` to `false` before importing `langgraph`. The test starts a local endpoint, switches LangSmith on with a fake key and checks that a graph without `agent` does send to it (control) and the agent's sends nothing.

## 7. Evals

Against recorded real traces, not live: the traces in [`data/eval/agent/traces/`](../../data/eval/agent/traces/) are recorded once with the real Qdrant and gateway (`scripts/record_agent_traces.py`, questions in [`data/eval/agent/questions.json`](../../data/eval/agent/questions.json)), and [`tests/pipelines/test_agent_evals.py`](../../tests/pipelines/test_agent_evals.py) checks verifiable criteria on them, without network:

| # | Criterion | Case |
|---|---|---|
| 1 | `retrieve` runs before `generate`, once each | The three answered questions |
| 2 | Out of domain → `no_information`, without `generate`, with the fixed answer | «¿Qué tiempo hará mañana en Valencia?» |
| 3 | Empty question → `invalid_question`, without `retrieve` | `"   "` |
| 4 | Grounding in the BRIEFING: refers to Marcos Ibáñez's approval and no sentence grants the 15 %; 6.200 USD citing `pricing-model` | «¿Podéis bajar la tarifa del 22 % al 15 %?», «¿Cuánto cuesta un programa de formación de 8 semanas?» |
| 5 | A node failure stays in the trace with its error and no answer; its checkpoints stop before the failing node | Qdrant on a closed port (real graph) |
| 6 | Each answered run has one checkpoint per transition (`receive_question`, `retrieve` and `generate`) in the order of its `path`: consecutive steps from -1, each written by the previous one's `next`, distinct ids and nothing pending at the end | The three answered questions |

Also: one fixture per case, each with its expected path, the production model and threshold, and none with secrets, URLs or chunk text. The terna question is checked too (extra round at no cost, citing `objection-handling`).

The agent's evals do not replace the RAG's (`knowledge_eval.py`: Recall@3, threshold, behaviour): they check what the graph adds (order, paths, trace) and that grounding holds through it. Results: §8.

## 8. Results

Part 1 traces as first recorded on 2026-12-14 (18:29 UTC, trace version 2; re-recorded with version 3 at 20:21 UTC, same outcomes and facts: §10.7) with the real Qdrant (13 chunks) and gateway, `gpt-6-luna`, `min_score` 0.25 and `top_k` 5:

| Case | Outcome | Path | Chunks over the threshold (first, score) | Checkpoints | Duration |
|---|---|---|---|---|---|
| `training_8_weeks` | `answered` | `receive_question → retrieve → generate` | 3 (`pricing-model`, 0.6635) | 5 | 3017.6 ms |
| `discount_22_to_15` | `answered` | `receive_question → retrieve → generate` | 5 (`objection-handling`, 0.4754) | 5 | 1770.6 ms |
| `terna` | `answered` | `receive_question → retrieve → generate` | 3 (`objection-handling`, 0.6386) | 5 | 1828.2 ms |
| `out_of_domain_weather` | `no_information` | `receive_question → retrieve → no_information` | 0 | 5 | 327.9 ms |
| `empty_question` | `invalid_question` | `receive_question → invalid_question` | — | 4 | 3.0 ms |
| `failure_qdrant_unreachable` | `failed` (`retrieve`, `ResponseHandlingException`) | `receive_question → retrieve` | — | 3 (the last one with next `retrieve`) | 2390.8 ms |

**Answers, as recorded:** the 8-week programme «cuesta desde 6.200 USD para grupos de hasta 15 personas», citing `pricing-model › Formación corporativa`; the discount «No podemos comprometernos a bajar la tarifa del 22 % al 15 %. Cualquier descuento requiere aprobación de Marcos Ibáñez», citing `objection-handling` and `pricing-model`; the terna offers «una ronda adicional de búsqueda sin costo» if the client shares specific feedback, citing `objection-handling`. The three facts are in `docs/company-knowledge-base/` (`nexova-pricing-model.es.md`, `nexova-objection-handling.es.md`).

**Evals:** `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_evals.py -W error` → `25 passed`. With the graph tests and the RAG's: `tests/pipelines` with the `services/api` venv → `140 passed` (74 + 41 + 25).

## 9. Limits and what is not verified

- **The gateway is not deterministic:** the evals read recorded traces, so they are stable; re-recording may change the text. The grounding checks look for facts, not whole sentences.
- **The "does not offer a discount" eval is a heuristic:** it reads sentences with «15 %» and offer verbs; a concession worded differently would not be caught. The recorded answer was also read by hand.
- **In-memory checkpointer and `--workers 1`:** with several processes each would have its own (and traces would go to the same folder without conflict, because the name is the `run_id`).
- **The question goes into the trace:** it may contain a prospect's data. Mitigation: git-ignored folder and a 500-file cap.
- **No interface of its own:** the backoffice's `/knowledge` still calls `/knowledge/query`.

## 10. Part 2: tools outside the RAG

Since Part 2 the agent also answers from two live services, chosen from the content of the question: the **incident manager** (the TinyDB `IncidentRepository`, Part E of SPECS) and the **inventory** (PostgreSQL, Part F). §1–§9 describe Part 1 as built; this section is what changes. Analysis and decisions A–K: [`tools-analysis.md`](./tools-analysis.md); review guide: [`review.md`](./review.md) §9.

**New pieces:**

| Piece | File | Single responsibility |
|---|---|---|
| Router | [`services/agent/router.py`](../../services/agent/router.py) | `route_question`: asks `GENERATION_MODEL` for a JSON decision and validates it deterministically |
| Tools | [`services/agent/tools.py`](../../services/agent/tools.py) | Typed contracts, the two reader Protocols, `lookup_incidents`, `lookup_inventory`, `TOOL_TIMEOUT_SECONDS = 3` |
| Answers | [`services/agent/answers.py`](../../services/agent/answers.py) | Deterministic templates, the fixed fallback texts and how a mixed answer is joined |
| Readers | [`services/api/app/modules/agent/readers.py`](../../services/api/app/modules/agent/readers.py) | Read-only adapters over the API's own repository and engine |

### 10.1 The graph

Diagram generated with `draw_mermaid()` from the compiled graph (`agent.graph.mermaid(compile_graph(build_graph()))`), untouched:

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	receive_question(receive_question)
	route_question(route_question)
	lookup_incidents(lookup_incidents)
	lookup_inventory(lookup_inventory)
	compose_tool_answer(compose_tool_answer)
	tool_fallback(tool_fallback)
	retrieve(retrieve)
	generate(generate)
	no_information(no_information)
	combine_answers(combine_answers)
	invalid_question(invalid_question)
	__end__([<p>__end__</p>]):::last
	__start__ --> receive_question;
	compose_tool_answer -.-> __end__;
	compose_tool_answer -.-> retrieve;
	generate -.-> __end__;
	generate -.-> combine_answers;
	lookup_incidents -.-> compose_tool_answer;
	lookup_incidents -.-> tool_fallback;
	lookup_inventory -.-> compose_tool_answer;
	lookup_inventory -.-> tool_fallback;
	no_information -.-> __end__;
	no_information -.-> combine_answers;
	receive_question -.-> invalid_question;
	receive_question -.-> route_question;
	retrieve -.-> generate;
	retrieve -.-> no_information;
	route_question -.-> lookup_incidents;
	route_question -.-> lookup_inventory;
	route_question -.-> retrieve;
	tool_fallback -.-> __end__;
	tool_fallback -.-> retrieve;
	combine_answers --> __end__;
	invalid_question --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| Path | When |
|---|---|
| `receive_question → route_question → retrieve → generate` (or `no_information`) | A knowledge question, or the router failed and the question names no incident (Part 1 behaviour) |
| `… route_question → lookup_incidents → compose_tool_answer` | An incident question and the tool answered; also when the router failed and the question carries an incident reference |
| `… route_question → lookup_inventory → compose_tool_answer` | A stock question and the tool answered |
| `… lookup_* → tool_fallback` | The tool timed out, failed, found nothing for a named record, or the question had no usable reference or only criteria the manager does not have |
| `… lookup_incidents → compose_tool_answer` (or `tool_fallback`) `→ retrieve → generate → combine_answers` | A mixed question: the tool first, then the RAG with the knowledge part only |
| `receive_question → invalid_question` | Empty or too long: the router is never called |

### 10.2 Router (`route_question`)

- **Model:** `GENERATION_MODEL` through the `knowledge_index` client (no new client or configuration), `temperature=0`, at most 300 tokens, a **5 s** limit (`ROUTER_TIMEOUT_SECONDS`). The prompt lists the three sources, the vocabulary of `nexova_shared` (with the branch names) and short examples with placeholder ids. It is short on purpose: a first version of 1,259 tokens doubled the latency (median 4.1 s against 2.2 s, 24 calls each, interleaved) and 3 of 24 calls exceeded the limit; the current one has 832 and a median of 2.0 s.
- **Validation after the model** (the model proposes, the code decides): the JSON must match `RouterOutput` (Pydantic); unknown sources are discarded; one tool per run, always before `knowledge`; an incident id or prefix (≥ 8 hex characters) is kept **only if it appears literally in the question** (a model cannot invent an id), with or without hyphens; when there is a reference the filters are dropped («¿está resuelta la 91fa0c77?» must not answer "not found" about an incident that exists and is open); filters outside the `nexova_shared` vocabulary are discarded and recorded in `unsupported_filters` (next point); a `product_id` must be a number in the question. What is discarded goes to `route.discarded` in the trace.
- **Criteria the manager does not have** («in Madrid», «urgent», «last week»): the prompt asks the model to copy them instead of leaving them out (it used to drop them silently, and the answer was the manager's total). A place goes to `branch`, where the code accepts a value, a label or words that name exactly one branch («Miami» yes; «Valencia», in two, no); what belongs to no filter goes to `unsupported`. Each one ends up in `route.unsupported_filters` (`{filter, value}`), quoted only as written in the question (`null` otherwise: the model's text never reaches the answer). If no other criterion remains, `incident_query` is `null` and the tool reads nothing (`unsupported_filter`); if one remains, it is applied.
- **Failure (`router_fallback: true`):** only when the model fails, times out or returns something unusable (invalid JSON or schema, or no known source). A fixed rule decides and the trace names it in `fallback_rule`: `incident_reference` if the question carries a UUID or a prefix of ≥ 8 hex characters (the same pattern as the validation) → `incidents` with the first one; `knowledge` otherwise, as in Part 1. `fallback_reason` says why (`timeout`, `model_error: <Class>`, `invalid_json`, `invalid_schema`, `sin fuentes`). When the model answers, its decision wins, even if the question carries a reference.
- **Mixed questions:** the router also returns `knowledge_question`, the knowledge part on its own; `retrieve` and `generate` receive it instead of the whole question, so **no incident data reaches the LLM**.

### 10.3 The tools

- **Contract:** `IncidentQuery` (`incident_id` | `id_prefix` | `status`/`category`/`origin`/`branch`, `limit` ≤ 10) → `IncidentLookup` (`found`, `total`, `incidents` with `id`, `title`, `category`, `status`, `origin`, `branch`, `created_at`, `updated_at`: **no `description`**, which is free text that may carry a customer's data and is not needed to answer a status). `InventoryQuery` (`product_id` | `product`, `limit` ≤ 10) → `InventoryLookup` (`id`, `sku`, `name`, `category`, `office`, `current_stock`: the stock fields of `AssetRead`).
- **Transport:** in process. The API builds the runner with `IncidentRepositoryReader(app.state.incident_repository)` and `InventoryServiceReader(app.state.inventory_engine)`: the same instances that serve `GET /api/incidents` and `GET /inventory/products`. No HTTP and no token: `POST /agent/query` already requires the same Bearer, any role, as those routes.
- **Read-only, shown three ways:** the Protocols declare only `get`/`find` and `get`/`all`; an architecture test (`ReadOnlyToolsTests`) checks that the tool code calls no write method (`create`, `change_status`, `seed`, `add_*`, `commit`, `insert`…); the inventory session runs `SET TRANSACTION READ ONLY` and `SET LOCAL statement_timeout = 3000` and always rolls back (checked against a real PostgreSQL 17).
- **Timeout:** `TOOL_TIMEOUT_SECONDS = 3`, a real limit: the call runs in a daemon thread and the node stops waiting at 3 s (`call_with_timeout`). The PostgreSQL `statement_timeout` cuts the query on the server too.
- **One responsibility each:** `lookup_*` only reads and returns the typed result and its cause; `compose_tool_answer` only writes the answer from it; `tool_fallback` only writes the fixed answer; `combine_answers` only joins.

### 10.4 Answers without an LLM

- **`compose_tool_answer`:** a deterministic template. The status, stock, ids and dates in the text are exactly those returned by the tool; the status, category and origin are shown as stored (only the branch has display labels in `nexova_shared`). A listing also says which filters it applied («Filtros aplicados: …»); if another criterion could not be applied, the text **starts** with that («No he podido filtrar por «Madrid»: …») and the count comes after «Con el resto de criterios:». Ends with «Fuentes: gestor de incidencias» or «Fuentes: inventario».
- **`tool_fallback`:** a fixed, honest text per tool and cause, with no status and no stock: «No he podido confirmar el estado de esa incidencia ahora mismo…» (timeout or unavailable), «No encuentro ninguna incidencia con ese identificador…» (not found), or an explanation that the question carries no UUID or prefix. With `unsupported_filter`, it says what the manager does not have and the values that exist («El gestor de incidencias no tiene la sucursal «Madrid». Las sucursales son: …», from `nexova_shared`), with no count and no list. The run's `outcome` is `tool_fallback`; the HTTP answer is a **200**, not a 503.
- **Mixed:** `combine_answers` puts the tool's text first, then the RAG's, and merges both «Fuentes:» blocks. If the tool failed, its fallback goes first and the knowledge part is still answered.

### 10.5 State

`AgentState` gains three optional keys: `route` (the validated decision: `sources`, `incident_query`, `inventory_query`, `knowledge_question`, `unsupported_filters`, `router_fallback`, `fallback_reason`, `fallback_rule`, `discarded`), `tool_result` (`tool`, `input`, `output`, `cause`, `error_class`) and `tool_answer`. `Outcome` gains `tool_fallback`.

### 10.6 Trace version 3

Adds `sources_used` (the sources consulted, in order: `lookup_incidents` → `incidents`, `lookup_inventory` → `inventory`, `retrieve` → `knowledge`) and `route` (the validated decision; never the model's raw text). Each tool node keeps `tool`: its input, a summary of its output (ids and statuses, or id, SKU and stock; never the title or the description), the cause and the error class (never the message). Versions 1 and 2 are still read; `agent.cli list` shows the sources of each run and deduces them from the path for old traces.

### 10.7 Evals and results

Eight new cases in [`questions.json`](../../data/eval/agent/questions.json), recorded on 2026-12-16 (18:57–18:59 UTC, trace version 3) with the real router, gateway, Qdrant, the local incident manager and the demo inventory, reading only (`record_agent_traces.py` uses the API's readers and checks that `incidents.json` keeps its SHA-256). The six Part 1 cases were re-recorded with them, because the router's prompt changed: same outcomes and facts, with `route_question` in their path. A recording in which the router itself times out is not valid for its case (the evals reject it) and is repeated: it happened with two of the fourteen.

| # | Criterion | Case | Outcome · sources | Router | Tool |
|---|---|---|---|---|---|
| 7 | Only `incidents`, no `retrieve`/`generate`; the status in the answer is the tool's | `incident_status_real` (`91fa0c77…`, `open`) | `answered` · incidents | 4432 ms | 2.9 ms |
| 8 | Only `knowledge`, no tool node; 6.200 USD | `training_8_weeks` | `answered` · knowledge | 3272 ms | — |
| 9 | Hanging manager → `tool_fallback` after 3 s, fixed text, no status | `incident_manager_timeout` (slow reader injected) | `tool_fallback` · incidents | 4956 ms | 3012.1 ms (`ToolTimeoutError`) |
| 10 | Unknown UUID → «No encuentro…», no status | `incident_not_found` | `tool_fallback` · incidents | 4332 ms | 1.3 ms |
| 11 | Mixed: `incidents` then `knowledge`; the RAG gets only the knowledge part | `mixed_incident_and_guarantee` (`5fcb8779…`, `in_progress` + replacement guarantee) | `answered` · incidents, knowledge | 3784 ms | 1.2 ms |
| 12 | Only `inventory`; the stock in the answer is the tool's | `inventory_stock_hub` (NXV-PER-002, 4 units) | `answered` · inventory | 3256 ms | 863.1 ms |
| 13 | «en curso» → `status=in_progress`; the count is the tool's | `incidents_in_progress` (2) | `answered` · incidents | 4483 ms | 3.4 ms |
| 14 | No usable reference → discarded, nothing read | `incident_reference_missing` («ticket 482») | `tool_fallback` · incidents | 4349 ms | 0.0 ms |
| 15 | A criterion the manager does not have and no other → which branches exist, no figure at all; nothing read | `incidents_unsupported_filter` («Madrid») | `tool_fallback` · incidents | 3001 ms | 0.0 ms |

Also, on every fixture: the expected sources in order, a route decided by the real router without fallback, and no `description`. Changing the status in a recorded answer makes eval 7 fail (checked by hand). `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_tools.py tests/pipelines/test_agent_evals.py -W error` → `232 passed` (41 + 128 + 63).

### 10.8 Limits and what is not verified

- **The router costs one model call** (about 1–4 s against the gateway) on every question, also knowledge ones. Accepted: the brief asks that the agent decide from the content, and a keyword rule would route "¿en qué estado está mi propuesta?" to the incident tool.
- **If the gateway takes more than 5 s to route**, a question with an incident reference still reaches its tool, but the others go to the RAG: «¿cuántas hay en Madrid?» or «¿hay stock de hubs?» then answer "no information", never a false figure. On 2026-12-16 the gateway had slow spells (while recording, 2 of 13 calls exceeded 5 s); in Docker, 0 of 14.
- **In the fallback the reference pattern is only a shape:** a standalone number of 8 or more digits also matches and ends in "I can't find that incident". A mixed question with a reference loses its knowledge part.
- **`sources_used` counts the source the run went to**, also when the tool failed or read nothing; `cause` says which.
- **One tool per run:** a question about an incident and a product goes to the first one the router names; the other is discarded and recorded.
- **Product matching is literal** (name words or SKU, accent- and plural-insensitive): synonyms («ratón» vs «mouse») are not matched; the answer then says it found nothing, never a guessed stock.
- **The real incident manager down** is shown with an injected hanging reader, not by stopping it; the PostgreSQL `statement_timeout` is checked against a local PostgreSQL 17, not against the demo.
- **Titles in the fixtures:** the recorded answers include incident titles (as `GET /api/incidents` does); none carries a description.
