# Guía de revisión del agente LangGraph (Hito 8, Partes 1 y 2)

> _English version: [review.md](./review.md)._

Guía para que quien revisa compruebe la Parte 1 paso a paso, con comandos; la Parte 2 (herramientas fuera del RAG), en §9. Diseño en [`agent-design.es.md`](./agent-design.es.md); decisiones fechadas en [`analysis.es.md`](./analysis.es.md) (§4 A–I y §7: qué se hizo y midió en cada fase); contrato HTTP en [`services/api/SPECS.md`](../../services/api/SPECS.md) Parte L.

Comandos en PowerShell sobre Windows, desde la raíz del repositorio salvo que se diga otra cosa. En Linux o macOS, `.venv/bin/python` en lugar de `.venv\Scripts\python`.

## 0. Antes de empezar

- **Docker** con la plataforma (`docs/local-development.md`) y **Qdrant indexado** (`docs/rag/review.es.md` §2: 13 chunks).
- **`.env` de la raíz** con las variables del RAG (Hito 7; nombres en `.env.example`). El agente añade solo `AGENT_TRACES_DIR`, opcional (por defecto `data/agent_traces` dentro de `services/api`, ignorada por git). **No imprimir el `.env`.**
- **El venv de `services/api`** (`services/api/README.md`): el único con `langgraph`. Nunca `uv sync`.
- **Nada sale a terceros más allá del gateway del Hito 7:** `langsmith` llega con `langgraph` y está apagado (§2).
- **En la base de la demo no se escribe:** en la Parte 1 el agente no usa PostgreSQL; desde la Parte 2 su tool de inventario la **lee** en una sesión `READ ONLY` (§9). Sus checkpoints viven en memoria y sus traces en una carpeta local.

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

## 9. Parte 2: herramientas fuera del RAG

Lo que añade la Parte 2 y cómo comprobarlo. Diseño: [`agent-design.es.md`](./agent-design.es.md) §10; decisiones: [`tools-analysis.es.md`](./tools-analysis.es.md); contrato: SPECS Parte L §67.

**Lo que toca fuera del agente (solo lectura):** la TinyDB del gestor de incidencias (`services/api/data/incidents.json`, por el propio `IncidentRepository` de la API) y el PostgreSQL del inventario (la demo, por el propio motor de la API, en una sesión `READ ONLY` que siempre se deshace). Nada de la Parte 2 escribe en ninguno de los dos.

### 9.1 Tests

| Qué | Comando | Esperado |
|---|---|---|
| Grafo, tools, enrutador y evals (un paso) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_tools.py tests/pipelines/test_agent_evals.py -W error` | `232 passed` (41 + 128 + 63) |
| Lectores en PostgreSQL (opcional; un PostgreSQL **local** desechable, nunca la demo) | `$env:AGENT_READERS_TEST_DATABASE_URL = "postgresql://…@127.0.0.1:…/…"` y luego `services\api\.venv\Scripts\python -m unittest services/api/tests/test_agent_readers.py` | `Ran 18 tests … OK` (sin la variable: 4 omitidos) |
| El resto de la API | los comandos de §2 | `OK` / todo en verde |

Lo que prueba `test_agent_tools.py` con dobles: el límite de 3 s es real (un lector colgado → `tool_fallback` en 3–4 s, el hilo es daemon), la validación del enrutador (un id que no está en la pregunta, un prefijo de menos de 8 hexadecimales, un filtro fuera del vocabulario, una segunda tool), su regla de fallback (un modelo que falla, tarda o devuelve algo inutilizable → `incidents` si la pregunta lleva una referencia y `knowledge` si no; cuando el modelo responde, su decisión manda), los criterios no soportados (solos → ni recuento ni listado; con otro aplicado → van primero), las plantillas y los fallbacks fijos (sin estado ni stock en ningún fallback) y los campos del trace v3. Lo que prueba `test_agent_architecture.py`: el código de las tools no llama a ningún método de escritura, y solo `router.py` importa `knowledge_index`, dentro de una función.

### 9.2 En Docker

Por `localhost:3001/backend` (o `/docs`), *Authorize* con cualquier usuario, `POST /agent/query`:

| Pregunta | Esperado (200 salvo que se diga) |
|---|---|
| «¿En qué estado está la incidencia `<un UUID real de GET /api/incidents>`?» | «La incidencia … está en estado «…».» con el mismo estado que `GET /api/incidents/{id}` y «Fuentes: gestor de incidencias» |
| «¿Cuánto cuesta un programa de formación de 8 semanas?» | 6.200 USD, «Fuentes: … pricing-model …» (como en la Parte 1) |
| «¿En qué estado está la incidencia `<UUID>` y qué garantía ofrecéis si el candidato no funciona?» | Primero el estado, luego la garantía de reemplazo; «Fuentes:» con «gestor de incidencias» y una cita de la base de conocimiento |
| «¿Tenemos stock de hubs USB-C?» | «Del producto «Hub USB-C» (SKU …) hay N unidades…» con el stock de `GET /inventory/products` |
| «¿En qué estado está la incidencia 00000000-0000-4000-8000-000000000000?» | «No encuentro ninguna incidencia con ese identificador…», sin estado |
| «¿En qué estado está el ticket 482?» | La respuesta fija que explica que las incidencias se identifican con un UUID; no se lee nada |
| «¿Está resuelta la incidencia `<8 primeros caracteres de una abierta>`?» | Su estado real («open»), nunca «no encuentro» |
| «¿Cuántas incidencias hay en la sucursal de Madrid?» | «El gestor de incidencias no tiene la sucursal «Madrid». Las sucursales son: …», sin ninguna cifra; `cause: unsupported_filter` en el trace |
| «¿Cuántas incidencias abiertas hay en la sucursal de Madrid?» | Empieza por «No he podido filtrar por «Madrid»: …»; después, «Con el resto de criterios:» y las abiertas |
| `docker compose stop qdrant`, luego una pregunta de incidencias y una de conocimiento, y después **`docker compose start qdrant`** | Incidencias: 200 (las tools no dependen del RAG). Conocimiento: el mismo 503 `knowledge_unavailable` de la Parte 1 |

Después, `docker compose exec api python -m agent.cli list --limit 10`: una línea por corrida con sus fuentes en orden (`incidents`, `knowledge`, `incidents,knowledge`, `inventory`) y su camino; y `show <run_id>` de la corrida de incidencias: `trace_version` 3, `sources_used`, `route` (la decisión validada) y, en `lookup_incidents`, `tool` con la entrada, el id y el estado, la causa y la clase del error; ni título ni descripción.

**El fallback de «servicio caído»** no se reproduce parando el gestor de incidencias (vive dentro del proceso de la API): está en el trace grabado `incident_manager_timeout` (un lector colgado inyectado solo en ese caso, 3012,1 ms → `tool_fallback`) y en `test_agent_api.py` (`get` que lanza → 200 con «No he podido confirmar…» y `unavailable`/`OSError` en el trace).

### 9.3 Regrabar los traces

Desde `services/api`, con Qdrant indexado (no imprime el `.env`):

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py incident_status_real inventory_stock_hub
```

Con ids de caso graba solo esos. Lee el gestor de incidencias local y el inventario de `DATABASE_URL` con los lectores de solo lectura de la API, se niega a guardar un trace con un secreto, una URL o una `description`, y falla si `incidents.json` cambió. Después, leer las respuestas nuevas y ejecutar los evals.

### 9.4 No verificado en la Parte 2

- El `statement_timeout` y el `READ ONLY` de PostgreSQL contra la demo (comprobados solo contra un PostgreSQL 17 local).
- El gestor de incidencias real colgado de verdad (simulado con un lector inyectado).
- El enrutador con preguntas lejos del conjunto de prueba: se evalúa con 14 casos grabados y los ejemplos del brief.
