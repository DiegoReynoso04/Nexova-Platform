# `services/agent`: LangGraph agent of the sales knowledge base (Milestone 8, Parts 1 and 2)

> _Versión en español: [README.es.md](./README.es.md)._

Library of the Nexova API, like `telemetry` and `task_queue`: the image copies it next to `app/` (`COPY agent ./agent`), Compose mounts it in `api` and it is imported as `agent`. It is a LangGraph graph that calls the RAG's `retrieve()` and `generate_answer()` (`data/pipelines/knowledge_rag.py`) as separate nodes, with one checkpoint per transition and one JSON trace per run. Since Part 2 a router decides, from the content of the question, between the RAG and two **read-only** tools: the incident manager and the inventory (or an incident and the RAG in one answer). The API serves it at `POST /agent/query` (`services/api/SPECS.md`, Part L).

- **Design:** [`docs/agent/agent-design.md`](../../docs/agent/agent-design.md) (graph in Mermaid, state, nodes, edges, checkpointing, trace and evals; Part 2 in §10).
- **Decisions:** [`docs/agent/analysis.md`](../../docs/agent/analysis.md) (Part 1) and [`docs/agent/tools-analysis.md`](../../docs/agent/tools-analysis.md) (Part 2).
- **Step-by-step review:** [`docs/agent/review.md`](../../docs/agent/review.md) (Part 2 in §9).

| Module | What it holds |
|---|---|
| `state.py` | `AgentState` (no history), `Chunk`, `RouteDecision`, `QUESTION_MAX_LENGTH` (500) and the fixed no-information answer |
| `nodes.py` | `receive_question`, `retrieve`, `generate`, `no_information`, `invalid_question`; Part 2: `route_question`, `lookup_incidents`, `lookup_inventory`, `compose_tool_answer`, `tool_fallback`, `combine_answers`; and the routing functions. `knowledge_rag` is imported when used |
| `router.py` | `decide()`: asks `GENERATION_MODEL` for a JSON decision (5 s) and validates it deterministically; if the model fails → the incident tool when the question carries a reference, the knowledge route otherwise |
| `tools.py` | Typed contracts, the `IncidentReader` and `InventoryReader` Protocols (reads only), the two lookups, `TOOL_TIMEOUT_SECONDS = 3` and `call_with_timeout` |
| `answers.py` | Answers without an LLM: templates, fixed fallback texts and how a mixed answer is joined |
| `graph.py` | `build_graph(load_rag, route_model=…, incidents=…, inventory=…, wrap=…)`, `compile_graph(graph, checkpointer=…)` (`GraphStructureError`) and `mermaid()` |
| `tracing.py` | `TraceRecorder`, `trace_node`, `TraceStore` (atomic writes, 500 cap), `sources_of` and `rag_settings()`. Trace version 3 (1 and 2 are still read) |
| `runner.py` | `build_runner(traces_dir, incidents=…, inventory=…)` and `AgentRunner.run(question)`: `run_id`, `InMemorySaver`, trace and `delete_thread` |
| `cli.py` | `python -m agent.cli show <run_id>`, `list`, `run "<question>"` |
| `no_langsmith.py` | Switches LangSmith (transitive from `langgraph`) off before importing `langgraph`; called by `__init__.py` |

**Rules:** it does not import FastAPI, `app`, `openai` or `qdrant_client`; it does not call `query()`; it imports `knowledge_rag` only inside functions (compiling needs no RAG configuration), and `knowledge_index` only in `router.py`, also inside a function. The tools receive their readers from outside (`services/api/app/modules/agent/readers.py`) and call no write method. Pinned by `services/api/tests/test_agent_architecture.py`.

## Looking up a trace

With Docker, from the root:

```powershell
docker compose exec api python -m agent.cli list --limit 10
docker compose exec api python -m agent.cli show <run_id>
```

Traces are in the host's `services/api/data/agent_traces/` (git-ignored). `list` shows the sources of each run in order. `run "<question>"` runs the real graph and saves the trace; it has no API readers, so a question routed to a tool answers the `unavailable` fallback: exercise the tools through `POST /agent/query`.

## Tests

With the `services/api` venv (the only one with `langgraph`), from the root:

```powershell
services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_tools.py tests/pipelines/test_agent_evals.py -W error
services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api -p "test_agent_*.py"
```

- `test_agent_graph.py`: the graph with a RAG double, without network (paths, compilation, broken graph, checkpointing, trace, CLI and LangSmith).
- `test_agent_tools.py`: the tools and the router with reader and model doubles (contracts, the real 3 s limit, validation, fallbacks, trace v3).
- `test_agent_evals.py`: the evals against the real traces in `data/eval/agent/traces/`, recorded with `scripts/record_agent_traces.py` (see `data/eval/README.md`).
- `services/api/tests/test_agent_api.py`, `test_agent_readers.py` and `test_agent_architecture.py`: the endpoint, the read-only readers, that the tool code never writes, and what goes into the image.
