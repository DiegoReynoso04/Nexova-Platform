# Guía de revisión del agente LangGraph (Hito 8, Parte 1)

> _English version: [review.md](./review.md)._

Guía para que quien revisa compruebe la Parte 1 paso a paso, con comandos. Diseño en [`agent-design.es.md`](./agent-design.es.md); decisiones fechadas en [`analysis.es.md`](./analysis.es.md) (§4 A–I y §7: qué se hizo y midió en cada fase); contrato HTTP en [`services/api/SPECS.md`](../../services/api/SPECS.md) Parte L.

Comandos en PowerShell sobre Windows, desde la raíz del repositorio salvo que se diga otra cosa. En Linux o macOS, `.venv/bin/python` en lugar de `.venv\Scripts\python`.

## 0. Antes de empezar

- **Docker** con la plataforma (`docs/local-development.md`) y **Qdrant indexado** (`docs/rag/review.es.md` §2: 13 chunks).
- **`.env` de la raíz** con las variables del RAG (Hito 7; nombres en `.env.example`). El agente añade solo `AGENT_TRACES_DIR`, opcional (por defecto `data/agent_traces` dentro de `services/api`, ignorada por git). **No imprimir el `.env`.**
- **El venv de `services/api`** (`services/api/README.md`): el único con `langgraph`. Nunca `uv sync`.
- **Nada sale a terceros más allá del gateway del Hito 7:** `langsmith` llega con `langgraph` y está apagado (§2).
- **La base de la demo no se toca:** el agente no usa PostgreSQL. Sus checkpoints viven en memoria y sus traces en una carpeta local.

## 1. Arranque e imagen

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

**Esperado:** `api`, `redis`, `worker`, `flower` y `qdrant` `healthy` y `ui` en marcha.

**Qué entra en la imagen** (`services/Dockerfile`: `COPY agent ./agent`; `docker-compose.yml`: el montaje `./services/agent:/app/api/agent` solo en `api`):

```powershell
docker compose exec -T api python -c "import agent, langgraph, importlib.metadata as m; print(agent.__file__, m.version('langgraph'))"
docker compose exec -T api sh -c 'env | cut -d= -f1 | grep -E "^(LANGSMITH|LANGCHAIN)_" || echo "no LANGSMITH_/LANGCHAIN_ variables"'
```

**Esperado:** `/app/api/agent/__init__.py 1.3.2` y «no LANGSMITH_/LANGCHAIN_ variables». `services/api/tests/test_agent_architecture.py` fija la lista de `COPY`, los montajes, que `agent` no está en `worker`, `flower` ni `ui`, la dependencia autorizada y las no autorizadas (`langsmith` directa, `langchain-openai`, `langgraph-checkpoint-sqlite`…).

## 2. Tests

| Qué | Comando | Esperado |
|---|---|---|
| Grafo con un doble del RAG (rutas, compilación, grafo roto, checkpointing, trace, CLI, LangSmith) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py -W error` | `41 passed` |
| Evals contra los traces grabados | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_evals.py -W error` | Todos pasan (§3) |
| El RAG, sin cambios | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rag.py` | `74 passed` |
| API (unittest; incluye `test_agent_api.py`, `test_agent_architecture.py` y `test_knowledge_api.py`) | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` | `OK` |
| API (pytest, desde `services/api`) | `uv run --no-sync python -m pytest` | Todos pasan |
| El lock | desde `services/api`: `uv lock --check` | Sin cambios |

Cifras exactas de la última ejecución: `memory-bank/progress.md` y el borrador de la PR. **El test de LangSmith** (`test_agent_graph.py`) arranca un endpoint local, enciende LangSmith con una clave falsa y ejecuta un grafo dos veces en un subproceso: `langgraph` a secas le envía (el control, para que el test pueda fallar) y el mismo grafo tras `import agent` no envía nada.

**Grafo roto:** los tests construyen grafos con una arista a un nodo que no existe, una arista condicional a un nodo que no existe, un nodo sin conectar y un estado mal tipado (`dict`, `int`, un TypedDict sin `chunks` y otro con `chunks` como texto); `compile_graph()` lanza `GraphStructureError` en todos. El nodo sin conectar y el estado mal tipado son comprobaciones propias del agente: `langgraph` solo los compila (`analysis.es.md` §7, Fase 2 y el contraste con el ticket).

## 3. Evals con traces reales

Los seis fixtures de [`data/eval/agent/traces/`](../../data/eval/agent/traces/) se grabaron con el Qdrant y el gateway reales. Para regrabarlos (desde `services/api`, no imprime el `.env`):

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py
```

**Esperado:** una línea por caso con su `outcome` y su camino; `failure_qdrant_unreachable` acaba `failed` en `retrieve`. Después, `git diff data/eval/agent/traces` y **leer las respuestas**: el texto cambia de una grabación a otra; los evals comprueban hechos (orden, caminos, la aprobación de Marcos Ibáñez, 6.200 USD, la fuente citada), no frases enteras.

Qué comprueba cada eval: `agent-design.es.md` §7. Abrir un fixture y comprobar a mano que no tiene URLs, claves ni texto de chunks: cada fuente solo tiene `source_document`, `section` y `score`.

## 4. Endpoint en `/docs`

En `http://localhost:8000/docs` (o por el origen del backoffice, `http://localhost:3001/backend/agent/query`): *Authorize* con un usuario y `POST /agent/query`.

| Caso | Body | Esperado |
|---|---|---|
| Respuesta real | `{"question": "¿Cuánto cuesta un programa de formación de 8 semanas?"}` | 200 solo con `answer` (6.200 USD, «Fuentes: pricing-model…») y `run_id` (UUID); `Cache-Control: no-store` |
| Fuera de dominio | `{"question": "¿Qué tiempo hará mañana en Valencia?"}` | 200 con la respuesta fija «La base de conocimiento no tiene información suficiente…» y «Fuentes: ninguna» |
| Sin token | cualquiera | 401 |
| Body vacío | `{}` | 422 `validation_error`, sin ejecutar el grafo (no se escribe trace) |
| En blanco o > 500 caracteres | `{"question": "   "}` | 422 |
| Qdrant parado | `docker compose stop qdrant`, preguntar y **`docker compose start qdrant` justo después** | 503 con el mismo código y mensaje fijo que `/knowledge/query` (`knowledge_unavailable`, o `knowledge_timeout` si la conexión se queda colgada), sin URL ni clase; el trace acaba `failed` en `retrieve` |

Tras el 503, `docker compose ps` debe mostrar `qdrant` `healthy` otra vez. `POST /knowledge/query` sigue respondiendo como antes (sus tests no han cambiado).

**Diferencia con `/knowledge/query`:** si ningún chunk supera el umbral, `/knowledge/query` pregunta al modelo con el contexto vacío; el agente va a `no_information` y responde el texto fijo sin llamar al modelo (`agent-design.es.md` §1).

## 5. El trace de una corrida

Con el `run_id` de §4:

```powershell
docker compose exec api python -m agent.cli show <run_id>
docker compose exec api python -m agent.cli list --limit 5
```

**Esperado:** la pregunta, el modelo, `min_score` y `top_k`, el camino (`receive_question → retrieve → generate`), cada nodo con su inicio, duración y ruta, las fuentes con su score (sin texto), la respuesta y, desde la versión 2 del trace, los cinco `checkpoints` de la corrida (escritos por `null`, `__start__`, `receive_question`, `retrieve` y `generate`), leídos antes de liberar el hilo. En el caso del 503: `outcome: failed`, el nodo y **solo la clase del error** (sin mensaje, que puede llevar una URL). Códigos de salida: 0 encontrado, 1 no encontrado, 2 uso incorrecto. La carpeta guarda los últimos 500 traces.

## 6. Los criterios del ticket

La tabla de cada criterio con su evidencia (`ruta:línea`) está en el informe final y en el borrador de la PR. Los criterios son los de «Qué Vamos a Evaluar» del ticket (`contexts/hito8/langgraph-parte1-ticket.md`, no versionado); su contraste con el trabajo está en `analysis.es.md` §7.

## 7. No verificado

- **Un fallo real dentro de `generate`** (gateway que responde embeddings pero no chat): cubierto con un doble en `test_agent_api.py` y `test_agent_graph.py`, no reproducido contra el gateway.
- **Varios procesos de la API:** el checkpointer está en memoria y solo vale con `--workers 1`, como la caché.
- **Tests en Linux:** las suites corrieron en el host Windows; en Linux solo se ejercitó la imagen de Docker (arranque, importaciones, el endpoint y la CLI). Las wheels de `langgraph` se resolvieron para los dos.

## 8. Limpieza

- Los traces de la revisión quedan en `services/api/data/agent_traces/` (ignorada por git). Se pueden borrar sin efecto en nada.
- Si se creó un usuario de prueba en `/docs`, está en la TinyDB local, no en Supabase.
- Si se paró `qdrant`, `docker compose start qdrant` y `docker compose ps`.
