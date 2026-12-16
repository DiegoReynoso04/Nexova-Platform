# `services/agent`: agente LangGraph de la base de conocimiento de ventas (Hito 8, Partes 1 y 2)

> _English version: [README.md](./README.md)._

Librería de la API de Nexova, como `telemetry` y `task_queue`: la imagen la copia junto a `app/` (`COPY agent ./agent`), Compose la monta en `api` y se importa como `agent`. Es un grafo de LangGraph que llama a `retrieve()` y a `generate_answer()` del RAG (`data/pipelines/knowledge_rag.py`) como nodos separados, con un checkpoint por transición y un trace JSON por corrida. Desde la Parte 2, un enrutador decide por el contenido de la pregunta entre el RAG y dos tools de **solo lectura**: el gestor de incidencias y el inventario (o una incidencia y el RAG en una misma respuesta). La API lo sirve en `POST /agent/query` (`services/api/SPECS.md`, Parte L).

- **Diseño:** [`docs/agent/agent-design.es.md`](../../docs/agent/agent-design.es.md) (grafo en Mermaid, estado, nodos, aristas, checkpointing, trace y evals; la Parte 2, en §10).
- **Decisiones:** [`docs/agent/analysis.es.md`](../../docs/agent/analysis.es.md) (Parte 1) y [`docs/agent/tools-analysis.es.md`](../../docs/agent/tools-analysis.es.md) (Parte 2).
- **Revisión paso a paso:** [`docs/agent/review.es.md`](../../docs/agent/review.es.md) (la Parte 2, en §9).

| Módulo | Qué contiene |
|---|---|
| `state.py` | `AgentState` (sin historial), `Chunk`, `RouteDecision`, `QUESTION_MAX_LENGTH` (500) y la respuesta fija sin información |
| `nodes.py` | `receive_question`, `retrieve`, `generate`, `no_information`, `invalid_question`; Parte 2: `route_question`, `lookup_incidents`, `lookup_inventory`, `compose_tool_answer`, `tool_fallback`, `combine_answers`; y las funciones de enrutado. `knowledge_rag` se importa al usarlo |
| `router.py` | `decide()`: pide a `GENERATION_MODEL` una decisión en JSON (5 s) y la valida de forma determinista; si el modelo falla → la tool de incidencias cuando la pregunta lleva una referencia y, si no, la ruta de conocimiento |
| `tools.py` | Contratos tipados, los Protocols `IncidentReader` e `InventoryReader` (solo lecturas), las dos consultas, `TOOL_TIMEOUT_SECONDS = 3` y `call_with_timeout` |
| `answers.py` | Respuestas sin LLM: plantillas, textos fijos de fallback y cómo se une una respuesta mixta |
| `graph.py` | `build_graph(load_rag, route_model=…, incidents=…, inventory=…, wrap=…)`, `compile_graph(graph, checkpointer=…)` (`GraphStructureError`) y `mermaid()` |
| `tracing.py` | `TraceRecorder`, `trace_node`, `TraceStore` (escritura atómica, tope de 500), `sources_of` y `rag_settings()`. Trace versión 3 (la 1 y la 2 se siguen leyendo) |
| `runner.py` | `build_runner(traces_dir, incidents=…, inventory=…)` y `AgentRunner.run(question)`: `run_id`, `InMemorySaver`, trace y `delete_thread` |
| `cli.py` | `python -m agent.cli show <run_id>`, `list`, `run "<pregunta>"` |
| `no_langsmith.py` | Apaga LangSmith (transitiva de `langgraph`) antes de importar `langgraph`; lo llama `__init__.py` |

**Reglas:** no importa FastAPI, `app`, `openai` ni `qdrant_client`; no llama a `query()`; importa `knowledge_rag` solo dentro de funciones (compilar no requiere la configuración del RAG), y `knowledge_index` solo en `router.py`, también dentro de una función. Las tools reciben sus lectores de fuera (`services/api/app/modules/agent/readers.py`) y no llaman a ningún método de escritura. Lo fija `services/api/tests/test_agent_architecture.py`.

## Consultar un trace

Con Docker, desde la raíz:

```powershell
docker compose exec api python -m agent.cli list --limit 10
docker compose exec api python -m agent.cli show <run_id>
```

Los traces están en `services/api/data/agent_traces/` del host (ignorada por git). `list` muestra las fuentes de cada corrida en orden. `run "<pregunta>"` ejecuta el grafo real y guarda el trace; no tiene los lectores de la API, así que una pregunta enrutada a una tool responde el fallback `unavailable`: las tools se prueban por `POST /agent/query`.

## Tests

Con el venv de `services/api` (el único con `langgraph`), desde la raíz:

```powershell
services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_tools.py tests/pipelines/test_agent_evals.py -W error
services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api -p "test_agent_*.py"
```

- `test_agent_graph.py`: el grafo con un doble del RAG, sin red (rutas, compilación, grafo roto, checkpointing, trace, CLI y LangSmith).
- `test_agent_tools.py`: las tools y el enrutador con lectores y modelos dobles (contratos, el límite real de 3 s, validación, fallbacks, trace v3).
- `test_agent_evals.py`: los evals contra los traces reales de `data/eval/agent/traces/`, que se graban con `scripts/record_agent_traces.py` (ver `data/eval/README.es.md`).
- `services/api/tests/test_agent_api.py`, `test_agent_readers.py` y `test_agent_architecture.py`: el endpoint, los lectores de solo lectura, que el código de las tools nunca escribe y lo que entra en la imagen.
