# `services/agent`: agente LangGraph de la base de conocimiento de ventas (Hito 8, Parte 1)

> _English version: [README.md](./README.md)._

Librería de la API de Nexova, como `telemetry` y `task_queue`: la imagen la copia junto a `app/` (`COPY agent ./agent`), Compose la monta en `api` y se importa como `agent`. Es un grafo de LangGraph que llama a `retrieve()` y a `generate_answer()` del RAG (`data/pipelines/knowledge_rag.py`) como nodos separados, con un checkpoint por transición y un trace JSON por corrida. La API lo sirve en `POST /agent/query` (`services/api/SPECS.md`, Parte L).

- **Diseño:** [`docs/agent/agent-design.es.md`](../../docs/agent/agent-design.es.md) (grafo en Mermaid, estado, nodos, aristas, checkpointing, trace y evals).
- **Decisiones:** [`docs/agent/analysis.es.md`](../../docs/agent/analysis.es.md).
- **Revisión paso a paso:** [`docs/agent/review.es.md`](../../docs/agent/review.es.md).

| Módulo | Qué contiene |
|---|---|
| `state.py` | `AgentState` (sin historial), `Chunk`, `QUESTION_MAX_LENGTH` (500) y la respuesta fija sin información |
| `nodes.py` | `receive_question`, `retrieve`, `generate`, `no_information`, `invalid_question` y las dos funciones de enrutado. `knowledge_rag` se importa al usarlo |
| `graph.py` | `build_graph(load_rag, wrap=…)`, `compile_graph(graph, checkpointer=…)` (`GraphStructureError`) y `mermaid()` |
| `tracing.py` | `TraceRecorder`, `trace_node`, `TraceStore` (escritura atómica, tope de 500) y `rag_settings()` |
| `runner.py` | `build_runner(traces_dir)` y `AgentRunner.run(question)`: `run_id`, `InMemorySaver`, trace y `delete_thread` |
| `cli.py` | `python -m agent.cli show <run_id>`, `list`, `run "<pregunta>"` |
| `no_langsmith.py` | Apaga LangSmith (transitiva de `langgraph`) antes de importar `langgraph`; lo llama `__init__.py` |

**Reglas:** no importa FastAPI, `app`, `openai` ni `qdrant_client`; no llama a `query()`; importa `knowledge_rag` solo dentro de funciones (compilar no requiere la configuración del RAG). Lo fija `services/api/tests/test_agent_architecture.py`.

## Consultar un trace

Con Docker, desde la raíz:

```powershell
docker compose exec api python -m agent.cli list --limit 10
docker compose exec api python -m agent.cli show <run_id>
```

Los traces están en `services/api/data/agent_traces/` del host (ignorada por git). `run "<pregunta>"` ejecuta el grafo real y guarda el trace.

## Tests

Con el venv de `services/api` (el único con `langgraph`), desde la raíz:

```powershell
services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_evals.py
services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api -p "test_agent_*.py"
```

- `test_agent_graph.py`: el grafo con un doble del RAG, sin red (rutas, compilación, grafo roto, checkpointing, trace, CLI y LangSmith).
- `test_agent_evals.py`: los evals contra los traces reales de `data/eval/agent/traces/`, que se graban con `scripts/record_agent_traces.py` (ver `data/eval/README.es.md`).
- `services/api/tests/test_agent_api.py` y `test_agent_architecture.py`: el endpoint y lo que entra en la imagen.
