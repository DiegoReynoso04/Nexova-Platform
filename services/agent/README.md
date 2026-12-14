# `services/agent`: LangGraph agent of the sales knowledge base (Milestone 8, Part 1)

> _Versión en español: [README.es.md](./README.es.md)._

Library of the Nexova API, like `telemetry` and `task_queue`: the image copies it next to `app/` (`COPY agent ./agent`), Compose mounts it in `api` and it is imported as `agent`. It is a LangGraph graph that calls the RAG's `retrieve()` and `generate_answer()` (`data/pipelines/knowledge_rag.py`) as separate nodes, with one checkpoint per transition and one JSON trace per run. The API serves it at `POST /agent/query` (`services/api/SPECS.md`, Part L).

- **Design:** [`docs/agent/agent-design.md`](../../docs/agent/agent-design.md) (graph in Mermaid, state, nodes, edges, checkpointing, trace and evals).
- **Decisions:** [`docs/agent/analysis.md`](../../docs/agent/analysis.md).
- **Step-by-step review:** [`docs/agent/review.md`](../../docs/agent/review.md).

| Module | What it holds |
|---|---|
| `state.py` | `AgentState` (no history), `Chunk`, `QUESTION_MAX_LENGTH` (500) and the fixed no-information answer |
| `nodes.py` | `receive_question`, `retrieve`, `generate`, `no_information`, `invalid_question` and the two routing functions. `knowledge_rag` is imported when used |
| `graph.py` | `build_graph(load_rag, wrap=…)`, `compile_graph(graph, checkpointer=…)` (`GraphStructureError`) and `mermaid()` |
| `tracing.py` | `TraceRecorder`, `trace_node`, `TraceStore` (atomic writes, 500 cap) and `rag_settings()` |
| `runner.py` | `build_runner(traces_dir)` and `AgentRunner.run(question)`: `run_id`, `InMemorySaver`, trace and `delete_thread` |
| `cli.py` | `python -m agent.cli show <run_id>`, `list`, `run "<question>"` |
| `no_langsmith.py` | Switches LangSmith (transitive from `langgraph`) off before importing `langgraph`; called by `__init__.py` |

**Rules:** it does not import FastAPI, `app`, `openai` or `qdrant_client`; it does not call `query()`; it imports `knowledge_rag` only inside functions (compiling needs no RAG configuration). Pinned by `services/api/tests/test_agent_architecture.py`.

## Looking up a trace

With Docker, from the root:

```powershell
docker compose exec api python -m agent.cli list --limit 10
docker compose exec api python -m agent.cli show <run_id>
```

Traces are in the host's `services/api/data/agent_traces/` (git-ignored). `run "<question>"` runs the real graph and saves the trace.

## Tests

With the `services/api` venv (the only one with `langgraph`), from the root:

```powershell
services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_evals.py
services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api -p "test_agent_*.py"
```

- `test_agent_graph.py`: the graph with a RAG double, without network (paths, compilation, broken graph, checkpointing, trace, CLI and LangSmith).
- `test_agent_evals.py`: the evals against the real traces in `data/eval/agent/traces/`, recorded with `scripts/record_agent_traces.py` (see `data/eval/README.md`).
- `services/api/tests/test_agent_api.py` and `test_agent_architecture.py`: the endpoint and what goes into the image.
