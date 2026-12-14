# Design of the LangGraph sales agent (Milestone 8, Part 1)

> _Versión en español: [agent-design.es.md](./agent-design.es.md)._

This document explains the agent without having to read the code: which graph it runs, what state it carries, what each node does, how it chooses the path, what it keeps from each run and how it is evaluated.

- **Dated decisions:** [`analysis.md`](./analysis.md) (§4 A–I and §7 log per phase).
- **Step-by-step guide to review Part 1:** [`review.md`](./review.md).
- **The RAG it reuses:** [`docs/rag/rag-design.md`](../rag/rag-design.md). The agent does not rewrite it: it calls its two steps.
- **HTTP contract:** [`services/api/SPECS.md`](../../services/api/SPECS.md), Part L.

**What it is for.** It is the same sales assistant as Milestone 7 (Marcos Ibáñez's SDRs and account managers), but as an explicit graph: each step is a node, the path is decided by functions that read the state, each run leaves one checkpoint per transition and a trace that can be looked up. It is the base on which Part 2 will add more nodes.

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

Diagram generated with `draw_mermaid()` from the compiled graph (`agent.graph.mermaid(compile_graph())`), untouched. Dashed arrows are conditional edges:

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

Traces recorded on 2026-12-14 (18:29 UTC, trace version 2) with the real Qdrant (13 chunks) and gateway, `gpt-6-luna`, `min_score` 0.25 and `top_k` 5:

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
