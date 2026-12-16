# Diseño del agente LangGraph de ventas (Hito 8, Partes 1 y 2)

> _English version: [agent-design.md](./agent-design.md)._

Este documento explica el agente sin tener que leer el código: qué grafo ejecuta, qué estado lleva, qué hace cada nodo, cómo decide el camino, qué guarda de cada corrida y cómo se evalúa.

- **Decisiones fechadas:** [`analysis.es.md`](./analysis.es.md) (§4 A–I y §7 registro por fase).
- **Guía para revisar la Parte 1 paso a paso:** [`review.es.md`](./review.es.md).
- **El RAG que reutiliza:** [`docs/rag/rag-design.es.md`](../rag/rag-design.es.md). El agente no lo reescribe: llama a sus dos pasos.
- **Contrato HTTP:** [`services/api/SPECS.md`](../../services/api/SPECS.md), Parte L.

**Para qué sirve.** Es el mismo asistente de ventas del Hito 7 (SDRs y account managers de Marcos Ibáñez), pero como un grafo explícito: cada paso es un nodo, el camino lo deciden funciones que leen el estado, cada corrida deja un checkpoint por transición y un trace consultable. La Parte 2 añade un enrutador y dos tools de solo lectura fuera del RAG (incidencias e inventario): §10.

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

Grafo de la Parte 1, tal como se construyó (desde la Parte 2 tiene 11 nodos: §10.1). Diagrama generado con `draw_mermaid()` del grafo compilado (`agent.graph.mermaid(compile_graph())`), sin retocar. Las flechas discontinuas son aristas condicionales:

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

Traces de la Parte 1 tal como se grabaron por primera vez el 2026-12-14 (18:29 UTC, versión 2 del trace; regrabados con la versión 3 a las 20:21 UTC, mismos resultados y hechos: §10.7) con el Qdrant (13 chunks) y el gateway reales, `gpt-6-luna`, `min_score` 0.25 y `top_k` 5:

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

## 10. Parte 2: herramientas fuera del RAG

Desde la Parte 2 el agente también responde desde dos servicios vivos, elegidos por el contenido de la pregunta: el **gestor de incidencias** (el `IncidentRepository` de TinyDB, Parte E de SPECS) y el **inventario** (PostgreSQL, Parte F). Las §1–§9 describen la Parte 1 tal como se construyó; esta sección es lo que cambia. Análisis y decisiones A–K: [`tools-analysis.es.md`](./tools-analysis.es.md); guía de revisión: [`review.es.md`](./review.es.md) §9.

**Piezas nuevas:**

| Pieza | Archivo | Responsabilidad única |
|---|---|---|
| Enrutador | [`services/agent/router.py`](../../services/agent/router.py) | `route_question`: pide a `GENERATION_MODEL` una decisión en JSON y la valida de forma determinista |
| Tools | [`services/agent/tools.py`](../../services/agent/tools.py) | Contratos tipados, los dos Protocols de lectura, `lookup_incidents`, `lookup_inventory`, `TOOL_TIMEOUT_SECONDS = 3` |
| Respuestas | [`services/agent/answers.py`](../../services/agent/answers.py) | Plantillas deterministas, los textos fijos de fallback y cómo se une una respuesta mixta |
| Lectores | [`services/api/app/modules/agent/readers.py`](../../services/api/app/modules/agent/readers.py) | Adaptadores de solo lectura sobre el propio repositorio y el propio motor de la API |

### 10.1 El grafo

Diagrama generado con `draw_mermaid()` a partir del grafo compilado (`agent.graph.mermaid(compile_graph(build_graph()))`), sin retocar:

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

| Camino | Cuándo |
|---|---|
| `receive_question → route_question → retrieve → generate` (o `no_information`) | Una pregunta de conocimiento, o el enrutador falló y la pregunta no nombra una incidencia (comportamiento de la Parte 1) |
| `… route_question → lookup_incidents → compose_tool_answer` | Una pregunta de incidencias y la tool respondió; también cuando el enrutador falló y la pregunta lleva la referencia de una incidencia |
| `… route_question → lookup_inventory → compose_tool_answer` | Una pregunta de stock y la tool respondió |
| `… lookup_* → tool_fallback` | La tool agotó el tiempo, falló, no encontró un registro señalado, o la pregunta no traía una referencia utilizable o solo daba criterios que el gestor no tiene |
| `… lookup_incidents → compose_tool_answer` (o `tool_fallback`) `→ retrieve → generate → combine_answers` | Una pregunta mixta: primero la tool, luego el RAG solo con la parte de conocimiento |
| `receive_question → invalid_question` | Vacía o demasiado larga: el enrutador no se llama |

### 10.2 Enrutador (`route_question`)

- **Modelo:** `GENERATION_MODEL` por el cliente de `knowledge_index` (sin cliente ni configuración nuevos), `temperature=0`, como mucho 300 tokens y un límite de **5 s** (`ROUTER_TIMEOUT_SECONDS`). El prompt enumera las tres fuentes, el vocabulario de `nexova_shared` (con los nombres de las sucursales) y ejemplos cortos con ids de relleno. Es corto a propósito: una primera versión de 1 259 tokens dobló la latencia (mediana de 4,1 s frente a 2,2 s, 24 llamadas de cada una, alternadas) y 3 de 24 llamadas superaron el límite; la actual tiene 832 y una mediana de 2,0 s.
- **Validación después del modelo** (el modelo propone, el código decide): el JSON debe cumplir `RouterOutput` (Pydantic); las fuentes desconocidas se descartan; una tool por corrida y siempre antes que `knowledge`; un id o prefijo de incidencia (≥ 8 hexadecimales) se conserva **solo si aparece literalmente en la pregunta** (el modelo no puede inventar un id), con o sin guiones; si hay una referencia, los filtros no se usan («¿está resuelta la 91fa0c77?» no puede responder «no la encuentro» de una incidencia que existe y está abierta); los filtros fuera del vocabulario de `nexova_shared` se descartan y quedan en `unsupported_filters` (punto siguiente); un `product_id` tiene que ser un número de la pregunta. Lo descartado queda en `route.discarded` del trace.
- **Criterios que el gestor no tiene** («en Madrid», «urgentes», «la semana pasada»): el prompt pide al modelo que los copie en vez de omitirlos (antes los perdía en silencio y la respuesta era el total del gestor). Un lugar va en `branch`, donde el código acepta un valor, una etiqueta o palabras que nombran una única sucursal («Miami» sí; «Valencia», que está en dos, no); lo que no es de ningún filtro va en `unsupported`. Cada uno acaba en `route.unsupported_filters` (`{filter, value}`), citado solo como está escrito en la pregunta (si no, `null`: el texto del modelo nunca llega a la respuesta). Si no queda ningún otro criterio, `incident_query` es `null` y la tool no lee nada (`unsupported_filter`); si queda alguno, se aplica.
- **Fallo (`router_fallback: true`):** solo cuando el modelo falla, agota el tiempo o devuelve algo inutilizable (JSON o esquema inválido, o ninguna fuente conocida). Decide una regla fija y el trace la nombra en `fallback_rule`: `incident_reference` si la pregunta lleva un UUID o un prefijo de ≥ 8 hexadecimales (el mismo patrón que la validación) → `incidents` con la primera; si no, `knowledge`, como en la Parte 1. `fallback_reason` dice por qué (`timeout`, `model_error: <Clase>`, `invalid_json`, `invalid_schema`, `sin fuentes`). Cuando el modelo responde, su decisión manda, aunque la pregunta lleve una referencia.
- **Preguntas mixtas:** el enrutador devuelve además `knowledge_question`, la parte de conocimiento sola; `retrieve` y `generate` la reciben en lugar de la pregunta entera, así que **ningún dato de la incidencia llega al LLM**.

### 10.3 Las tools

- **Contrato:** `IncidentQuery` (`incident_id` | `id_prefix` | `status`/`category`/`origin`/`branch`, `limit` ≤ 10) → `IncidentLookup` (`found`, `total`, `incidents` con `id`, `title`, `category`, `status`, `origin`, `branch`, `created_at`, `updated_at`: **sin `description`**, que es texto libre que puede llevar datos de un cliente y no hace falta para responder un estado). `InventoryQuery` (`product_id` | `product`, `limit` ≤ 10) → `InventoryLookup` (`id`, `sku`, `name`, `category`, `office`, `current_stock`: los campos de stock de `AssetRead`).
- **Transporte:** en proceso. La API construye el runner con `IncidentRepositoryReader(app.state.incident_repository)` e `InventoryServiceReader(app.state.inventory_engine)`: las mismas instancias que sirven `GET /api/incidents` y `GET /inventory/products`. Sin HTTP y sin token: `POST /agent/query` ya exige el mismo Bearer, de cualquier rol, que esas rutas.
- **Solo lectura, demostrado de tres formas:** los Protocols declaran solo `get`/`find` y `get`/`all`; un test de arquitectura (`ReadOnlyToolsTests`) comprueba que el código de las tools no llama a ningún método de escritura (`create`, `change_status`, `seed`, `add_*`, `commit`, `insert`…); la sesión del inventario ejecuta `SET TRANSACTION READ ONLY` y `SET LOCAL statement_timeout = 3000` y siempre hace `rollback` (comprobado contra un PostgreSQL 17 real).
- **Timeout:** `TOOL_TIMEOUT_SECONDS = 3`, un límite real: la llamada corre en un hilo daemon y el nodo deja de esperar a los 3 s (`call_with_timeout`). El `statement_timeout` de PostgreSQL corta además la consulta en el servidor.
- **Una responsabilidad cada una:** `lookup_*` solo lee y devuelve el resultado tipado y su causa; `compose_tool_answer` solo escribe la respuesta a partir de él; `tool_fallback` solo escribe la respuesta fija; `combine_answers` solo une.

### 10.4 Respuestas sin LLM

- **`compose_tool_answer`:** una plantilla determinista. El estado, el stock, los ids y las fechas del texto son exactamente los que devolvió la tool; estado, categoría y origen se muestran tal cual se guardan (solo la sucursal tiene etiquetas en `nexova_shared`). Un listado dice además qué filtros aplicó («Filtros aplicados: …»); si otro criterio no se pudo aplicar, el texto **empieza** por eso («No he podido filtrar por «Madrid»: …») y el recuento va después, tras «Con el resto de criterios:». Termina en «Fuentes: gestor de incidencias» o «Fuentes: inventario».
- **`tool_fallback`:** un texto fijo y honesto por tool y causa, sin estado ni stock: «No he podido confirmar el estado de esa incidencia ahora mismo…» (timeout o no disponible), «No encuentro ninguna incidencia con ese identificador…» (no encontrada) o la explicación de que la pregunta no trae un UUID ni un prefijo. Con `unsupported_filter`, dice qué no tiene el gestor y qué valores existen («El gestor de incidencias no tiene la sucursal «Madrid». Las sucursales son: …», de `nexova_shared`), sin recuento ni listado. El `outcome` de la corrida es `tool_fallback`; la respuesta HTTP es un **200**, no un 503.
- **Mixta:** `combine_answers` pone primero el texto de la tool, luego el del RAG, y une los dos bloques «Fuentes:». Si la tool falló, su fallback va primero y la parte de conocimiento se responde igual.

### 10.5 Estado

`AgentState` gana tres claves opcionales: `route` (la decisión validada: `sources`, `incident_query`, `inventory_query`, `knowledge_question`, `unsupported_filters`, `router_fallback`, `fallback_reason`, `fallback_rule`, `discarded`), `tool_result` (`tool`, `input`, `output`, `cause`, `error_class`) y `tool_answer`. `Outcome` gana `tool_fallback`.

### 10.6 Trace versión 3

Añade `sources_used` (las fuentes consultadas, en orden: `lookup_incidents` → `incidents`, `lookup_inventory` → `inventory`, `retrieve` → `knowledge`) y `route` (la decisión validada; nunca el texto del modelo). Cada nodo de tool guarda `tool`: su entrada, un resumen de su salida (ids y estados, o id, SKU y stock; nunca el título ni la descripción), la causa y la clase del error (nunca el mensaje). Las versiones 1 y 2 se siguen leyendo; `agent.cli list` muestra las fuentes de cada corrida y las deduce del camino en los traces antiguos.

### 10.7 Evals y resultados

Ocho casos nuevos en [`questions.json`](../../data/eval/agent/questions.json), grabados el 2026-12-16 (18:57–18:59 UTC, trace versión 3) con el enrutador, el gateway, Qdrant, el gestor de incidencias local y el inventario de la demo reales, solo con lecturas (`record_agent_traces.py` usa los lectores de la API y comprueba que `incidents.json` conserva su SHA-256). Los seis casos de la Parte 1 se regrabaron con ellos, porque cambió el prompt del enrutador: mismos resultados y hechos, con `route_question` en su camino. Una grabación en la que el propio enrutador agota el tiempo no vale para su caso (los evals la rechazan) y se repite: pasó con dos de los catorce.

| # | Criterio | Caso | Resultado · fuentes | Enrutador | Tool |
|---|---|---|---|---|---|
| 7 | Solo `incidents`, sin `retrieve`/`generate`; el estado de la respuesta es el de la tool | `incident_status_real` (`91fa0c77…`, `open`) | `answered` · incidents | 4432 ms | 2,9 ms |
| 8 | Solo `knowledge`, sin nodos de tool; 6.200 USD | `training_8_weeks` | `answered` · knowledge | 3272 ms | — |
| 9 | Gestor colgado → `tool_fallback` a los 3 s, texto fijo, sin estado | `incident_manager_timeout` (lector lento inyectado) | `tool_fallback` · incidents | 4956 ms | 3012,1 ms (`ToolTimeoutError`) |
| 10 | UUID inexistente → «No encuentro…», sin estado | `incident_not_found` | `tool_fallback` · incidents | 4332 ms | 1,3 ms |
| 11 | Mixta: `incidents` y luego `knowledge`; el RAG recibe solo la parte de conocimiento | `mixed_incident_and_guarantee` (`5fcb8779…`, `in_progress` + garantía de reemplazo) | `answered` · incidents, knowledge | 3784 ms | 1,2 ms |
| 12 | Solo `inventory`; el stock de la respuesta es el de la tool | `inventory_stock_hub` (NXV-PER-002, 4 unidades) | `answered` · inventory | 3256 ms | 863,1 ms |
| 13 | «en curso» → `status=in_progress`; el recuento es el de la tool | `incidents_in_progress` (2) | `answered` · incidents | 4483 ms | 3,4 ms |
| 14 | Sin referencia utilizable → descartada, nada leído | `incident_reference_missing` («ticket 482») | `tool_fallback` · incidents | 4349 ms | 0,0 ms |
| 15 | Un criterio que el gestor no tiene y ningún otro → qué sucursales hay, sin ninguna cifra; nada leído | `incidents_unsupported_filter` («Madrid») | `tool_fallback` · incidents | 3001 ms | 0,0 ms |

Además, en cada fixture: las fuentes esperadas en orden, una ruta decidida por el enrutador real sin fallback y ninguna `description`. Cambiar el estado de una respuesta grabada hace fallar el eval 7 (comprobado a mano). `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_tools.py tests/pipelines/test_agent_evals.py -W error` → `232 passed` (41 + 128 + 63).

### 10.8 Límites y lo no verificado

- **El enrutador cuesta una llamada al modelo** (unos 1–4 s contra el gateway) en cada pregunta, también en las de conocimiento. Aceptado: el encargo pide que el agente decida por el contenido, y una regla de palabras clave mandaría «¿en qué estado está mi propuesta?» a la tool de incidencias.
- **Si el gateway tarda más de 5 s en enrutar**, una pregunta con la referencia de una incidencia llega igual a su tool, pero las demás van al RAG: «¿cuántas hay en Madrid?» o «¿hay stock de hubs?» responden entonces «sin información», nunca una cifra falsa. El 2026-12-16 el gateway tuvo rachas lentas (al grabar, 2 de 13 llamadas pasaron de 5 s); en Docker, 0 de 14.
- **En el fallback, el patrón de referencia es solo forma:** un número suelto de 8 o más cifras también encaja y acaba en «no encuentro esa incidencia». Una pregunta mixta con referencia pierde su parte de conocimiento.
- **`sources_used` cuenta la fuente a la que fue la corrida**, también cuando la tool falló o no leyó nada; `cause` dice cuál de los casos es.
- **Una tool por corrida:** una pregunta sobre una incidencia y un producto va a la primera que nombre el enrutador; la otra se descarta y queda registrada.
- **La búsqueda de producto es literal** (palabras del nombre o SKU, sin distinguir tildes ni plurales): los sinónimos («ratón» frente a «mouse») no se encuentran; la respuesta dice entonces que no lo encuentra, nunca un stock adivinado.
- **El gestor de incidencias real caído** se muestra con un lector colgado inyectado, no parándolo; el `statement_timeout` de PostgreSQL se comprueba contra un PostgreSQL 17 local, no contra la demo.
- **Títulos en los fixtures:** las respuestas grabadas incluyen títulos de incidencias (como `GET /api/incidents`); ninguna lleva una descripción.
