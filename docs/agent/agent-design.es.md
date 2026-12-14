# Diseño del agente LangGraph de ventas (Hito 8, Parte 1)

> _English version: [agent-design.md](./agent-design.md)._

Este documento explica el agente sin tener que leer el código: qué grafo ejecuta, qué estado lleva, qué hace cada nodo, cómo decide el camino, qué guarda de cada corrida y cómo se evalúa.

- **Decisiones fechadas:** [`analysis.es.md`](./analysis.es.md) (§4 A–I y §7 registro por fase).
- **Guía para revisar la Parte 1 paso a paso:** [`review.es.md`](./review.es.md).
- **El RAG que reutiliza:** [`docs/rag/rag-design.es.md`](../rag/rag-design.es.md). El agente no lo reescribe: llama a sus dos pasos.
- **Contrato HTTP:** [`services/api/SPECS.md`](../../services/api/SPECS.md), Parte L.

**Para qué sirve.** Es el mismo asistente de ventas del Hito 7 (SDRs y account managers de Marcos Ibáñez), pero como un grafo explícito: cada paso es un nodo, el camino lo deciden funciones que leen el estado, cada corrida deja un checkpoint por transición y un trace consultable. Es la base sobre la que la Parte 2 añadirá más nodos.

**Piezas:**

| Pieza | Archivo | Responsabilidad única |
|---|---|---|
| Estado | [`services/agent/state.py`](../../services/agent/state.py) | `AgentState`, `Chunk`, el límite de 500 caracteres y la respuesta fija sin información |
| Nodos y enrutado | [`services/agent/nodes.py`](../../services/agent/nodes.py) | Los cinco nodos y las dos funciones de enrutado |
| Grafo | [`services/agent/graph.py`](../../services/agent/graph.py) | `build_graph()` (nodos y aristas) y `compile_graph()` (validación y compilación) |
| Trace | [`services/agent/tracing.py`](../../services/agent/tracing.py) | Registro por nodo, JSON por corrida y retención |
| Runner | [`services/agent/runner.py`](../../services/agent/runner.py) | Una corrida: `run_id`, checkpoint, trace y liberación del hilo |
| CLI | [`services/agent/cli.py`](../../services/agent/cli.py) | `show`, `list` y `run` |
| LangSmith apagado | [`services/agent/no_langsmith.py`](../../services/agent/no_langsmith.py) | Las banderas de trazado a `false` antes de importar `langgraph` |
| Endpoint | [`services/api/app/modules/agent/`](../../services/api/app/modules/agent/) | `POST /agent/query` solo ejecuta el runner |
| Evals | [`tests/pipelines/test_agent_evals.py`](../../tests/pipelines/test_agent_evals.py) + [`data/eval/agent/`](../../data/eval/agent/) | Criterios verificables sobre traces reales grabados |

## 1. El grafo

Diagrama generado con `draw_mermaid()` del grafo compilado (`agent.graph.mermaid(compile_graph())`), sin retocar. Las flechas discontinuas son aristas condicionales:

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

Tres caminos posibles, y solo tres:

| Camino | Cuándo | Llamadas externas |
|---|---|---|
| `receive_question → retrieve → generate` | Pregunta válida y al menos un chunk con score ≥ 0.25 | Embedding + Qdrant + generación |
| `receive_question → retrieve → no_information` | Pregunta válida y ningún chunk supera el umbral | Embedding + Qdrant (sin modelo de generación) |
| `receive_question → invalid_question` | Pregunta vacía o de más de 500 caracteres | Ninguna |

## 2. El estado

```python
class AgentState(TypedDict):
    run_id: str                          # uuid4; también el thread_id del checkpoint
    question: str                        # normalizada por receive_question
    chunks: NotRequired[list[Chunk]]     # source_document, section, chunk_index, score, text
    answer: NotRequired[str | None]
    outcome: NotRequired[Outcome | None] # answered | no_information | invalid_question
    error: NotRequired[QuestionError | None]  # question_empty | question_too_long
```

**Por qué así:**

- **Mínimo:** cada campo lo escribe un nodo y lo lee otro (o el runner). `chunks` lleva exactamente lo que `generate_answer()` necesita para el prompt y las citas, más `score` y `chunk_index` para el trace. `company` y `language` del payload se descartan: siempre valen `nexova` y `es`.
- **Explícito:** un `TypedDict` con los nombres y los tipos, no un diccionario libre. langgraph lo usa como esquema del estado.
- **Sin historial de conversación:** la Parte 1 es de una sola pregunta. El endpoint no tiene sesión ni recibe un `thread_id` del cliente, y cada corrida empieza con un `run_id` nuevo. Una lista de mensajes sería memoria que nadie lee y datos de prospectos acumulados sin motivo; si la Parte 2 necesita conversación, se añade entonces, con su retención.
- **`outcome` en lugar de `route`:** las rutas no se guardan en el estado, las deciden las funciones de enrutado leyéndolo (§4). El trace registra la ruta observada (§6).

## 3. Los nodos

| Nodo | Lee | Escribe | Qué hace |
|---|---|---|---|
| `receive_question` | `question` | `question`, `error` | Quita espacios de los extremos y colapsa las rachas de espacios y saltos de línea. Vacía (o no texto) → `question_empty`; más de 500 caracteres → `question_too_long` (el mismo límite que `KnowledgeQuestion`, comprobado por un test) |
| `retrieve` | `question` | `chunks` | `knowledge_rag.retrieve(question)`: el mismo `embed()`, `top_k` = 5 y umbral 0.25 del RAG |
| `generate` | `question`, `chunks` | `answer`, `outcome` | `knowledge_rag.generate_answer(question, chunks)`: el mismo prompt, modelo y temperatura del RAG, con los chunks ya recuperados |
| `no_information` | — | `answer`, `outcome` | Respuesta fija «La base de conocimiento no tiene información suficiente para responder a esta pregunta.» + «Fuentes: ninguna», **sin llamar al modelo** |
| `invalid_question` | — | `answer` (`None`), `outcome` | Cierra la corrida; el error queda en `error` |

- **Nunca `query()`:** `query()` es `retrieve()` + `generate_answer()` juntos; el grafo los necesita separados para decidir entre ellos. Lo comprueba un test de arquitectura (ninguna llamada `.query(` en `services/agent`) y un doble de `knowledge_rag` cuyo `query()` falla si alguien lo llama.
- **Diferencia a propósito con `/knowledge/query`:** allí, con 0 chunks, el modelo recibe el contexto vacío y escribe él la frase de «no hay información». El agente ya sabe que no hay contexto: no gasta una llamada al gateway (que limita la frecuencia), responde en milisegundos y siempre igual. El umbral es el mismo, así que los dos deciden igual cuándo no hay información.
- **Importación diferida:** `knowledge_rag` se importa la primera vez que un nodo lo necesita (`load_knowledge_rag`). Importarlo lee `RAG_TOP_K` y `RAG_MIN_SCORE`; compilar el grafo no lo hace, así que la API arranca sin la configuración del RAG.
- **Errores:** los de `retrieve()` y `generate_answer()` se propagan sin tocar. Quien ejecuta el grafo los clasifica con `knowledge_rag.failure_reason()`; en la API, con el mismo 503 que `/knowledge/query`.

## 4. Las aristas

- `START → receive_question`: fija.
- `receive_question → {retrieve, invalid_question}`: condicional, `route_after_question(state)` lee `error`.
- `retrieve → {generate, no_information}`: condicional, `route_after_retrieve(state)` lee si `chunks` está vacía.
- `generate`, `no_information` e `invalid_question → END`: fijas.

Las dos condicionales se declaran con un mapa explícito de destinos (`add_conditional_edges(origen, función, {nombre: nodo})`), así que langgraph conoce y dibuja los destinos posibles, y rechaza al compilar un destino que no exista.

**Compilación (`compile_graph`).** Se compila una vez: en `create_app` (con `InMemorySaver`) y en cada test. Falla con `GraphStructureError` si langgraph rechaza el grafo (arista o destino condicional a un nodo inexistente, grafo sin entrada) si un nodo no es alcanzable desde `START`, o si el estado no es `AgentState` (un TypedDict con sus claves, tipos y claves obligatorias): langgraph 1.3.2 compila sin quejarse un nodo suelto y un estado `dict`, `int` o incompleto, así que esas dos comprobaciones son propias (sobre `get_graph()` y sobre el esquema del estado, antes de compilar). Un nodo sin aristas de salida no es un error en langgraph: termina la corrida.

## 5. Checkpointing

- **`InMemorySaver`** de `langgraph` (no hay checkpointer persistente: no está autorizado ni hace falta para una sola pregunta).
- **`thread_id = run_id`** (uuid4, uno por corrida).
- **Un checkpoint por transición:** la entrada (`step -1`, siguiente `__start__`) y uno tras cada nodo. Para una respuesta: siguiente `__start__` → `receive_question` → `retrieve` → `generate` → nada (5 checkpoints). Lo comprueba `test_checkpoint_history_has_one_entry_per_transition_of_an_answered_run` con `get_state_history`.
- **En el trace (versión 2):** antes de borrar el hilo, el runner lee su historial (`get_state_history`) y lo guarda en el trace como `checkpoints`, del más antiguo al más reciente: `checkpoint_id`, `step` (`metadata.step`), `source` (`input` el de la entrada, `loop` el resto), `written_by` y `next`. langgraph 1.3.2 ya no guarda en la metadata qué nodo escribió un checkpoint, así que `written_by` es el `next` del checkpoint anterior (`__start__` en el paso 0, `null` en el de la entrada). Para una respuesta: `null`, `__start__`, `receive_question`, `retrieve`, `generate`, con `next` vacío en el último. En una corrida fallida la lista acaba en el checkpoint anterior al nodo que falló, cuyo `next` es ese nodo: nunca escribió el suyo. Sin checkpointer, o si el historial no se puede leer, `checkpoints` es `null` (y queda una línea `agent checkpoints not read` con la clase del error); el trace se guarda igual.
- **Memoria acotada en la API:** en cuanto el trace está en disco (haya ido bien o mal), el runner borra el hilo (`delete_thread`). El checkpointer queda vacío entre peticiones; los tests lo comprueban. Lo que guardó de cada transición queda en el trace.
- **`--workers 1`:** como la caché de la API, el checkpointer vive en memoria del proceso.

## 6. El trace

Un JSON por corrida, propio (sin LangSmith), en `AGENT_TRACES_DIR` (por defecto `services/api/data/agent_traces/`, ignorada por git y montada en Docker). Lo escribe el runner de forma atómica (temporal + `os.replace`) **también cuando la corrida falla**.

| Campo | Contenido |
|---|---|
| `run_id`, `created_at` | UUID de la corrida y fecha UTC |
| `question`, `question_length` | La pregunta normalizada (cortada a 500) y su longitud. La guardan porque los evals la necesitan |
| `generation_model`, `min_score`, `top_k` | Con qué corrió el RAG (`GENERATION_MODEL`, `RAG_MIN_SCORE`, `RAG_TOP_K`) |
| `outcome`, `answer` | `answered`, `no_information`, `invalid_question` o `failed`; la respuesta (`null` si falló) |
| `error` | `{"node", "class"}` del nodo que falló; **nunca el mensaje** (puede llevar la URL del proveedor o de Qdrant) |
| `duration_ms`, `path` | Duración total y nodos ejecutados en orden |
| `nodes[]` | Por nodo: `node`, `started_at`, `duration_ms`, `route` (el nodo que se ejecutó después, o `__end__`), `result` y `error` (clase) |
| `checkpoints[]` | Desde la versión 2: los checkpoints de la corrida, del más antiguo al más reciente (§5) |
| `trace_version` | `2`. Los traces de la versión 1 (sin `checkpoints`) los siguen leyendo `TraceStore` y la CLI; una versión desconocida la rechaza `show` y la salta `list` |

`result` según el nodo: `question_length` (y `error` si la pregunta no vale); `chunks` y `sources` (`source_document`, `section` y `score`, **sin el texto del chunk**); `answer_length`, `answer` y `outcome`.

- **Cómo se mide:** `build_graph(wrap=trace_node)` envuelve cada nodo. El envoltorio busca un `TraceRecorder` en `config["configurable"]` de la corrida; si no lo hay (quien use el grafo sin runner), no hace nada. La ruta se **observa** (el siguiente nodo que entra), no se recalcula.
- **Retención:** como mucho 500 archivos; al guardar uno nuevo se borran los más antiguos.
- **Si no se puede escribir** (permisos, disco), la respuesta se entrega igual y queda la línea `agent trace not saved` con la clase del error.
- **Consulta:** `docker compose exec api python -m agent.cli show <run_id>` (y `list --limit N`). El `run_id` llega en la respuesta del 200; el de un fallo, con `list` (outcome `failed`).
- **LangSmith, nunca:** `langsmith` llega como transitiva de `langgraph`. `agent/__init__.py` fija `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING` y `LANGCHAIN_TRACING_V2` a `false` antes de importar `langgraph`. El test levanta un endpoint local, activa LangSmith con una clave ficticia y comprueba que un grafo sin `agent` sí le envía (control) y el del agente, nada.

## 7. Evals

Contra traces reales grabados, no en vivo: los traces de [`data/eval/agent/traces/`](../../data/eval/agent/traces/) se graban una vez con Qdrant y el gateway reales (`scripts/record_agent_traces.py`, preguntas en [`data/eval/agent/questions.json`](../../data/eval/agent/questions.json)), y [`tests/pipelines/test_agent_evals.py`](../../tests/pipelines/test_agent_evals.py) comprueba sobre ellos criterios verificables, sin red:

| # | Criterio | Caso |
|---|---|---|
| 1 | `retrieve` corre antes que `generate`, una sola vez cada uno | Las tres preguntas respondidas |
| 2 | Fuera de dominio → `no_information`, sin `generate`, con la respuesta fija | «¿Qué tiempo hará mañana en Valencia?» |
| 3 | Pregunta vacía → `invalid_question`, sin `retrieve` | `"   "` |
| 4 | Anclaje en el BRIEFING: remite a la aprobación de Marcos Ibáñez y ninguna frase concede el 15 %; 6.200 USD citando `pricing-model` | «¿Podéis bajar la tarifa del 22 % al 15 %?», «¿Cuánto cuesta un programa de formación de 8 semanas?» |
| 5 | Un fallo de un nodo queda en el trace con su error y sin respuesta; sus checkpoints acaban antes del nodo que falló | Qdrant en un puerto cerrado (grafo real) |
| 6 | Cada corrida respondida tiene un checkpoint por transición (`receive_question`, `retrieve` y `generate`) en el orden de su `path`: pasos consecutivos desde -1, cada uno escrito por el `next` del anterior, ids distintos y nada pendiente al final | Las tres preguntas respondidas |

Además: un fixture por caso, cada uno con su camino esperado, el modelo y el umbral de producción, y ninguno con secretos, URLs ni texto de chunks. La terna se comprueba también (ronda adicional sin costo, citando `objection-handling`).

Los evals del agente no sustituyen a los del RAG (`knowledge_eval.py`: Recall@3, umbral, comportamiento): comprueban lo que añade el grafo (orden, caminos, trace) y que el anclaje se mantiene a través de él. Resultados: §8.

## 8. Resultados

Traces grabados el 2026-12-14 (18:29 UTC, versión 2 del trace) con el Qdrant (13 chunks) y el gateway reales, `gpt-6-luna`, `min_score` 0.25 y `top_k` 5:

| Caso | Resultado | Camino | Chunks sobre el umbral (primero, score) | Checkpoints | Duración |
|---|---|---|---|---|---|
| `training_8_weeks` | `answered` | `receive_question → retrieve → generate` | 3 (`pricing-model`, 0.6635) | 5 | 3017,6 ms |
| `discount_22_to_15` | `answered` | `receive_question → retrieve → generate` | 5 (`objection-handling`, 0.4754) | 5 | 1770,6 ms |
| `terna` | `answered` | `receive_question → retrieve → generate` | 3 (`objection-handling`, 0.6386) | 5 | 1828,2 ms |
| `out_of_domain_weather` | `no_information` | `receive_question → retrieve → no_information` | 0 | 5 | 327,9 ms |
| `empty_question` | `invalid_question` | `receive_question → invalid_question` | — | 4 | 3,0 ms |
| `failure_qdrant_unreachable` | `failed` (`retrieve`, `ResponseHandlingException`) | `receive_question → retrieve` | — | 3 (el último con siguiente `retrieve`) | 2390,8 ms |

**Respuestas, tal como se grabaron:** el programa de 8 semanas «cuesta desde 6.200 USD para grupos de hasta 15 personas», citando `pricing-model › Formación corporativa`; el descuento «No podemos comprometernos a bajar la tarifa del 22 % al 15 %. Cualquier descuento requiere aprobación de Marcos Ibáñez», citando `objection-handling` y `pricing-model`; la terna ofrece «una ronda adicional de búsqueda sin costo» si el cliente comparte comentarios específicos, citando `objection-handling`. Los tres datos están en `docs/company-knowledge-base/` (`nexova-pricing-model.es.md`, `nexova-objection-handling.es.md`).

**Evals:** `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_evals.py -W error` → `25 passed`. Con los tests del grafo y los del RAG: `tests/pipelines` con el venv de `services/api` → `140 passed` (74 + 41 + 25).

## 9. Límites y qué no se ha verificado

- **El gateway no es determinista:** los evals leen traces grabados, así que son estables; regrabarlos puede cambiar el texto. Las comprobaciones de anclaje buscan hechos, no frases enteras.
- **El eval de «no ofrece descuento» es heurístico:** lee frases con «15 %» y verbos de oferta; una concesión redactada de otra forma no la detectaría. La respuesta grabada también se leyó a mano.
- **Checkpointer en memoria y `--workers 1`:** con varios procesos cada uno tendría el suyo (y los traces irían a la misma carpeta sin conflicto, porque el nombre es el `run_id`).
- **La pregunta va en el trace:** puede contener datos de un prospecto. Mitigación: carpeta ignorada por git y tope de 500 archivos.
- **Sin interfaz propia:** `/knowledge` del backoffice sigue llamando a `/knowledge/query`.
