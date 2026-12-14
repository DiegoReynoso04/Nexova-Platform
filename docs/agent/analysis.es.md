# Agente LangGraph, Parte 1: análisis (Fase 0)

> _English version: [analysis.md](./analysis.md)._

Rama `feature/langgraph-agent-base`, creada desde `main` en `c2f5b6a` (el merge de la PR #43, el RAG del Hito 7). Este documento es la Fase 0: lo comprobado en el código frente a lo supuesto, cómo se aplican las decisiones A–I del encargo, la versión de `langgraph` y sus wheels, y los riesgos. Las fases siguientes lo amplían en §7 cuando una decisión cambia.

## 1. Fuentes leídas

| Fuente | Qué aporta |
|---|---|
| El encargo de la Parte 1 (master prompt del usuario, 2026-12-11) | Decisiones A–I, fases, dependencias autorizadas (solo `langgraph`), evals mínimos y formato del informe |
| `contexts/hito8/langgraph-parte1-ticket.md` | No existía en el checkout durante las Fases 0–4 (D0, **resuelta el 2026-12-14**: el usuario lo guardó entonces; contraste en §7) |
| [`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md) (BRIEFING) | Audiencia (SDRs y account managers de Marcos Ibáñez), voz de vendedor, la regla del 22 %, plazos como promedios, umbral y «sin información suficiente» |
| [`docs/rag/rag-design.md`](../rag/rag-design.md), [`docs/rag/analysis.md`](../rag/analysis.md) | `retrieve()`/`generate_answer()`/`query()`, umbral 0.25, tiempos por llamada, cinco causas de 503, gpt-6-luna, §8 «cómo lo reutilizará el agente» |
| `AGENTS.md`, `memory-bank/{projectbrief,techContext,progress}.md`, skill `memory-bank-sync`, `services/README.md` | Flujo antes de commit, convención de carpetas, validación por subproyecto |
| `data/pipelines/knowledge_rag.py`, `data/pipelines/knowledge_index.py` | Firmas reales, configuración leída al importar, clasificación de errores |
| `services/api/app/{main.py,core/config.py,core/errors.py}`, `app/modules/knowledge/*`, `SPECS.md` Parte K | Cómo se registra un router, el 503 de knowledge y cómo se inyecta la consulta en `app.state` |
| `services/Dockerfile`, `services/.dockerignore`, `docker-compose.yml` | Qué copia la imagen y qué monta Compose |
| `services/api/tests/{__init__,test_knowledge_architecture,test_reporting_architecture,test_requirements_lock}.py`, `tests/pipelines/conftest.py` | Qué fijan los tests de arquitectura y cómo se reparte `tests/pipelines` por entornos |

## 2. Comprobado frente a supuesto

| Afirmación | Estado | Evidencia |
|---|---|---|
| El ticket de la Parte 1 está en `contexts/hito8/` | **Falso hasta el 2026-12-14** | `ls contexts/` → `COMPANY-CHOICE.md CONTEXT.md dev-55 hito1 hito2 hito3 hito7 sales-forecasting`. El master prompt fue la especificación (D0) hasta que el usuario guardó el ticket |
| `retrieve()` devuelve dicts con el payload y `score`, de mayor a menor, y puede devolver 0 | **Comprobado** | `data/pipelines/knowledge_rag.py`, `retrieve()`: `[{**point.payload, "score": …}]`, filtrado por `min_score` y ordenado |
| `generate_answer(question, context)` acepta el contexto vacío y **llama al modelo** igualmente | **Comprobado** | Docstring de `generate_answer()`; `format_context([])` devuelve `NO_CONTEXT`. El nodo `no_information` del agente no lo llama (C) |
| `generate_answer()` solo necesita `source_document`, `section` y `text` de cada chunk | **Comprobado** | `citation()` lee `section` y `source_document`; `format_context()` lee `text` |
| Importar `knowledge_rag` lee `RAG_TOP_K`/`RAG_MIN_SCORE` y puede fallar con `KnowledgeConfigError` | **Comprobado** | `RAG_TOP_K = top_k_from(os.environ)` al nivel del módulo. Por eso el agente importa `knowledge_rag` en la primera ejecución de un nodo, no al compilar (E) |
| El 503 de knowledge se construye con `unavailable(error)` y `KnowledgeUnavailableError` | **Comprobado** | `app/modules/knowledge/service.py` (`unavailable`, `failure_reason`) y `app/core/errors.py:215` |
| `services/` está en `sys.path` en la suite de la API (de ahí `import telemetry`, `import task_queue`) | **Comprobado** | `services/api/tests/__init__.py:8`. Un paquete `services/agent/` se importa como `agent` sin tocar nada |
| La imagen copia cada librería de `services/` junto a `app/` y Compose la monta encima | **Comprobado** | `services/Dockerfile`: `COPY telemetry ./telemetry`, `COPY task_queue ./task_queue`…; `docker-compose.yml` (`api`): `./services/task_queue:/app/api/task_queue` |
| Ningún test fija hoy la lista de `COPY` de librerías de `services/` | **Comprobado** | `grep -rn "COPY task_queue" --include=*.py` no encuentra nada. La Fase 1 añade un test que fija `COPY agent ./agent` y el montaje |
| `services/api/data/` está ignorada por git y montada en `/app/api/data` | **Comprobado** | `.gitignore:34`; `docker-compose.yml` (`api`): `./services/api/data:/app/api/data` |
| La huella de `services/api/data` en la suite solo mira `data/*.json` (no subcarpetas) | **Comprobado** | `services/api/tests/conftest.py`, `_data_fingerprint()` usa `glob("*.json")`. Aun así, ningún test escribe traces en la carpeta real (se usa una temporal) |
| `langgraph` tiene wheels para Python 3.14 en Windows y Linux, con sus transitivas | **Comprobado** | §3 |

## 3. `langgraph`: versión, transitivas y wheels

Resolución con `uv pip compile` (uv 0.12.21) de `langgraph` solo con wheels (`--only-binary :all:`), Python 3.14, para `x86_64-manylinux_2_28` y para `windows`: las dos resuelven sin compilar nada.

- **`langgraph` 1.3.2**, con `langgraph-checkpoint` 4.3.2 (el `InMemorySaver`), `langgraph-prebuilt` 1.1.3, `langgraph-sdk` 0.4.16 y `langchain-core` 1.9.4.
- **Transitivas que importan:** `langsmith` 0.16.12 (la trae `langchain-core`), `ormsgpack`, `xxhash`, `zstandard`, `uuid-utils`, `jsonpatch`, `tenacity`, `pyyaml`, `requests` y `websockets`. Ninguna es directa: `pyproject.toml` solo gana `langgraph`.
- **`langsmith` es transitiva y no autorizada como directa.** Solo envía trazas si se activan `LANGSMITH_TRACING`/`LANGCHAIN_TRACING_V2` y hay clave. El paquete `agent` fuerza esas banderas a `false` antes de importar `langgraph` y un test lo comprueba con un endpoint local que registra conexiones (§4, «LangSmith»).
- **Choque posible:** la resolución aislada elige `httpx` 0.29, y el grupo `dev` de la API fija `httpx>=0.28,<0.29`. uv resuelve todo el proyecto junto, así que en la Fase 1 se comprueba qué versión queda en `uv.lock`; si `langgraph` exigiera 0.29, sería una decisión aparte.

## 4. Cómo se aplican las decisiones A–I

**A. Ubicación.** `services/agent/` (paquete `agent`): `state.py`, `nodes.py`, `graph.py`, `tracing.py`, `runner.py` y `cli.py`. Es una librería de la API, como `telemetry` y `task_queue`: `COPY agent ./agent` en `services/Dockerfile` y `./services/agent:/app/api/agent` en Compose. El endpoint vive en `services/api/app/modules/agent/`. Tests de arquitectura nuevos (`services/api/tests/test_agent_architecture.py`): el `COPY` y el montaje exactos, `agent` sin FastAPI ni `app`, sin `openai`/`qdrant_client` directos, sin `query()`, `knowledge_rag` importado de forma diferida, y que solo `app/modules/agent/` importa `agent` y nadie en `app/` importa `langgraph`.

**B. Estado.** `AgentState` (`TypedDict`): `run_id`, `question`, `chunks` (`source_document`, `section`, `chunk_index`, `score`, `text`), `answer`, `outcome` (`answered`, `no_information` o `invalid_question`) y `error` (código de la pregunta inválida). **Sin historial:** la Parte 1 es de una sola pregunta; el endpoint no tiene sesión ni `thread_id` del cliente, cada corrida es un `run_id` nuevo y el checkpoint se libera al guardar el trace. Guardar historial sería memoria sin uso y un riesgo de privacidad. Se usa `outcome` en lugar de `route`: las rutas las deciden las funciones de enrutado (D) leyendo el estado, y el trace las registra (G).

**C. Nodos.** `receive_question` (normaliza: quita extremos y colapsa espacios; valida vacía y > 500 caracteres, el mismo límite que `KnowledgeQuestion`, comprobado por un test), `retrieve` (`knowledge_rag.retrieve(question)`), `generate` (`knowledge_rag.generate_answer(question, chunks)`), `no_information` (texto fijo con «Fuentes: ninguna», **sin LLM**) e `invalid_question` (→ `END` con el error). **Diferencia a propósito con `/knowledge/query`:** allí, con 0 chunks, el modelo recibe el contexto vacío y escribe él la frase; aquí el agente no gasta una llamada al gateway (que limita la frecuencia) cuando ya sabe que no hay contexto, y la respuesta es determinista. Los dos usan el mismo umbral, así que deciden igual cuándo no hay información.

**D. Aristas condicionales.** `route_after_question` (`error` → `invalid_question`, si no → `retrieve`) y `route_after_retrieve` (`chunks` vacía → `no_information`, si no → `generate`). `add_conditional_edges` con un mapa explícito de destinos.

**E. Compilación.** `build_graph(rag=None)` devuelve el `StateGraph` sin compilar y `compile_graph(checkpointer=None)` lo compila. `create_app` lo compila una vez y lo deja en `app.state`. `knowledge_rag` se importa en la primera llamada a un nodo, así que compilar no lee la configuración del RAG. Test con un grafo roto (arista a un nodo inexistente y nodo sin conexión) que falla al compilar.

**F. Checkpointing.** `InMemorySaver` de `langgraph`, `thread_id = run_id` (uuid4). Test con `get_state_history`. En la API, el runner borra el hilo (`delete_thread`) en cuanto el trace está en disco, haya ido bien o mal: la memoria no crece con las corridas.

**G. Trace.** Un JSON por corrida, propio (sin LangSmith), escrito de forma atómica en `AGENT_TRACES_DIR` (por defecto `services/api/data/agent_traces/`, ignorada por git y montada en Docker). Campos: `run_id`, fecha, modelo de generación, umbral, pregunta, resultado y, por nodo en orden: nombre, inicio, duración, resultado (ruta elegida; número de chunks con `source_document`, `section` y `score`, sin el texto; longitud y texto de la respuesta) y error (solo la clase). Retención: tope de 500 archivos, se borran los más antiguos. El de un fallo también se guarda. Consulta: `python -m agent.cli show <run_id>`. **Cómo se mide cada nodo:** un envoltorio por nodo que recibe el registrador por el `config` de la corrida; si no lo hay (quien llame al grafo directamente), no hace nada. Se confirma con la versión instalada en la Fase 2.

**H. Endpoint `POST /agent/query`.** Reutiliza `KnowledgeQuestion` (422 antes del grafo), responde `{"answer", "run_id"}`, handler `def`, token como el resto, `Cache-Control: no-store`. Solo llama al runner de `app.state`. Los fallos pasan por `app.modules.knowledge.service.unavailable` (mismos cinco 503, mismo log). Contrato en `SPECS.md`, Parte L.

**I. Evals contra traces.** Traces reales (Qdrant y gateway reales) guardados como fixtures en `data/eval/agent/traces/`, generados con un comando documentado. El fallo simulado se genera con el grafo real y Qdrant inalcanzable (un puerto cerrado de `127.0.0.1`): el fallo es real y el trace guarda solo la clase del error. `tests/pipelines/test_agent_evals.py` lee los fixtures (cinco evals mínimos y comprobación de que no llevan secretos ni URLs); `tests/pipelines/test_agent_graph.py` prueba el grafo con dobles, sin red. `conftest.py` gana una puerta `HAS_AGENT_ENV`.

## 5. Riesgos

- **El gateway no es determinista** (ni a 0): los evals leen traces grabados, así que son estables, pero una regeneración puede cambiar el texto. Las comprobaciones de anclaje buscan hechos (6.200 USD, Marcos Ibáñez, pricing-model), no frases enteras.
- **Límite de frecuencia del gateway** (429 tras ~40 llamadas seguidas): generar los fixtures son pocas llamadas; las pruebas con Docker se espacian.
- **La pregunta va en el trace** (lo piden los evals). Puede contener el nombre de un prospecto. Mitigación: carpeta ignorada por git, tope de 500 archivos y nunca chunks ni secretos.
- **Peso de la imagen:** `langgraph` y `langchain-core` añaden dependencias a la API; se mide en la Fase 1.
- **`langsmith` instalado:** mitigado con las banderas forzadas y el test (§3).
- **Ticket ausente (resuelto el 2026-12-14):** el ticket pedía una cosa que el master prompt no detallaba (un estado mal tipado debe fallar al compilar); se añadió (§7).

## 6. Decisiones tomadas sin consultar

- **D0 (resuelta el 2026-12-14).** Sin el ticket en el checkout, la especificación fue el master prompt. El usuario guardó el ticket el 2026-12-14; se contrastó con las Fases 0–4 (§7) y la tabla de criterios del informe final sigue su «Qué Vamos a Evaluar».
- **D1.** `outcome` en el estado en lugar de `route` (B).
- **D2.** `knowledge_rag` se carga de forma diferida a través de un proveedor inyectable (`RagSteps`), que los tests sustituyen sin red.
- **D3.** Fixture de fallo con Qdrant inalcanzable real, en lugar de un doble.
- **D4.** Tope de traces de 500 archivos.

## 7. Registro de cambios de este análisis

- **Fase 0 (2026-12-11):** primera versión.
- **Fase 1 (2026-12-11):** `uv add` resolvió `langgraph` 1.3.2 en el proyecto de la API sin cambiar `httpx` (0.28.1). Única subida de un paquete existente: `certifi` 2026.7.22 → 2026.11.20, porque `langchain-core` 1.9.4 exige `certifi>=2026.10.19` (comprobado con `uv pip compile`). La imagen crece ≈ 41 MB.
- **Fase 2 (2026-12-11):**
  - **E, comprobado:** langgraph 1.3.2 rechaza al compilar una arista o un destino condicional a un nodo inexistente y un grafo sin entrada, pero **compila un nodo sin conexión**. `compile_graph()` lo comprueba sobre `get_graph()` (cada nodo, alcanzable desde `START`) y convierte el `ValueError` de langgraph en `GraphStructureError`. No se comprueba «camino hasta `END`»: en langgraph un nodo sin aristas de salida termina la corrida (el grafo dibujado lo une a `END`), así que no es un error estructural.
  - **LangSmith:** con las banderas activadas y una clave ficticia hacia un endpoint local, un grafo de langgraph sin `agent` abre conexiones (`GET /info`, `POST /runs/multipart`); el mismo grafo a través de `agent.graph`, ninguna. El test hace las dos cosas, para que el control demuestre que sabría detectar un envío. El proceso de pytest apaga las banderas al importar `agent.graph`; el control parte de un entorno sin ellas.
  - **Coste de importar `langgraph.graph`:** ≈ 2 s en caliente; la primera vez en Windows, 28,7 s (bytecode).
- **Fase 3 (2026-12-11):**
  - **G, cómo se mide cada nodo:** confirmado: el registrador va en `config["configurable"]` y llega al envoltorio (`trace_node`), que langgraph exige tipar como `RunnableConfig` (con otro tipo avisa con un `UserWarning`). Los metadatos de los checkpoints no copian ese objeto.
  - **LangSmith se apaga en `agent/__init__.py`** (no en `graph.py`): así queda apagado aunque otro módulo del paquete (`runner.py`) importe `langgraph` antes que `graph`.
  - **El `run_id` de una corrida fallida** viaja como nota de la excepción (`add_note`; `runner.run_id_of`), no en su mensaje: la API y la CLI pueden citarlo sin tocar la clasificación del 503.
  - **Un trace que no se puede escribir no tumba la respuesta:** línea `agent trace not saved` en el log con la clase del error.
  - **Proveedor caído durante la fase:** a las 19:35 UTC, `embed()` del propio RAG (sin el agente) daba `APITimeoutError` con el límite de 4 s y también con 40 s, igual que la generación; `https://llm.4geeks.ai/` no respondía en 20 s mientras PyPI sí. El primer trace real guardado es el de ese fallo (`retrieve`, `APITimeoutError`).
- **Fase 4 (2026-12-11):**
  - **H, aplicado:** `app/modules/agent/` (`schemas.py` reutiliza `KnowledgeQuestion`; `service.py` construye el runner; `router.py` solo lo ejecuta y traduce los fallos con `knowledge.service.unavailable`). `AGENT_TRACES_DIR` en `Settings` (por defecto `services/api/data/agent_traces`). Contrato en `SPECS.md` Parte L (§63–§66) y la variable en §7 y `.env.example`.
  - **Respuesta defensiva:** si el runner devolviera `invalid_question` (inalcanzable por HTTP, porque Pydantic valida antes), la ruta responde 422 con el texto del nodo, nunca un 200 sin respuesta.
  - **`test_serialization.py`** cuenta los endpoints auditados: pasa de 39 a 40 con `POST /agent/query`, como pasó de 38 a 39 con `/knowledge/query`. No es un test del RAG ni de `/knowledge/query`, cuyas aserciones no cambian.
  - **Docker, con el gateway todavía caído (19:47 UTC):** 401 sin token, 422 con body vacío, pregunta en blanco, 501 caracteres y campo extra; una consulta real dio 503 `knowledge_timeout` en 6,10 s con `Cache-Control: no-store`, la línea `knowledge query failed: reason=timeout error=APITimeoutError` y su trace de fallo. El 200 real y el 503 con `qdrant` parado quedan pendientes del proveedor (con el gateway caído, `retrieve()` falla en el embedding antes de llegar a Qdrant).
- **Fases 5 y 6 (2026-12-11), paradas por el proveedor:**
  - **Escrito, sin commitear:** los casos de eval (`data/eval/agent/questions.json`), el script de grabación (`scripts/record_agent_traces.py`), los evals (`tests/pipelines/test_agent_evals.py`) y la documentación de la Fase 6. La Fase 6 no se commitea antes que la 5 porque nombra fixtures que aún no existen.
  - **Punto de bloqueo:** `https://llm.4geeks.ai` no respondió de las 19:35 a las 20:28 UTC (comprobado cada 45 s durante 30 minutos; la DNS resuelve y PyPI responde). Sin él no se puede grabar ningún trace real, así que los evals no se han ejecutado. El master prompt (§6) pide parar cuando el proveedor no responde de forma persistente; los pasos exactos para retomar están en `memory-bank/progress.md`.
- **Contraste con el ticket (2026-12-14):** el usuario guardó `contexts/hito8/langgraph-parte1-ticket.md`. Requisito a requisito, frente a las Fases 0–4:
  - **Estado mínimo, nodos de responsabilidad única, aristas condicionales, pregunta vacía → END, sin contexto → respuesta honesta, `retrieve()` y `generate_answer(question, context)` en nodos separados, sin `query()`, reutilización de `data/pipelines`, checkpointing, trace consultable, endpoint sin lógica de negocio y errores claros:** ya cubiertos, como pedía el master prompt.
  - **No cubierto: un estado mal tipado debe fallar al compilar** («nodo sin conexión, estado mal tipado, etc.»). Medido en langgraph 1.3.2: un grafo cuyo estado es `int` o `dict`, o un TypedDict sin `chunks`, compila; solo falla una anotación con un nombre sin definir (`NameError`, al crear el `StateGraph`). **Corrección:** `compile_graph()` comprueba antes de compilar que el estado es un TypedDict con las mismas claves, tipos y claves obligatorias que `AgentState`, y si no lanza `GraphStructureError`. Cuatro tests nuevos en `test_agent_graph.py` (`dict` e `int`, una clave que falta, una clave mal tipada y que el grafo del agente usa `AgentState`); el grafo pequeño de los tests pasa de `StateGraph(dict)` a `StateGraph(AgentState)` para que cada test de grafo roto siga fallando por su propio motivo. De 30 a 35 tests.
  - **Interpretado de otra forma, se mantiene:** el ticket pide checkpointing para que una corrida «pueda inspeccionarse o retomarse». El runner libera el hilo cuando el trace está guardado (decisión F del master prompt): una corrida terminada se inspecciona por su trace, no por el checkpointer, y no se retoma. El historial de cada transición se comprueba en los tests antes de liberar el hilo.
  - **El eval de ejemplo del ticket** («el nodo retrieve debe ejecutarse antes que query») es el eval 1: `retrieve` antes que `generate`, una vez cada uno (el agente no tiene nodo `query`).
  - **Entrega:** PR con la etiqueta `langgraph-agent-base`, export de un trace completo y la salida de los evals: en `contexts/hito8/pr-draft.md`. Abrirla es un paso del usuario (sin push ni PR en este trabajo).
- **Fases 5–7 retomadas (2026-12-14):**
  - **Gateway de vuelta:** los seis traces grabados a las 18:10 UTC con los caminos esperados; respuestas leídas a mano antes de comitearlas (`agent-design.es.md` §8). Evals `22 passed`.
  - **Docker:** `api`, `ui` y `flower` habían salido con 255 a la vez (un reinicio de Docker: las últimas líneas del log de la API eran `/health` 200); `docker compose up -d` los devolvió `healthy`, como permite el master prompt. 200 real en las cuatro preguntas del informe, 401, cuatro 422 y 503 `knowledge_unavailable` con `qdrant` parado (arrancado justo después: `healthy`, 13 puntos).
  - **Imagen, medido:** el paquete `agent` está en la etapa `runtime` compartida de `services/Dockerfile`, como `job_runner`, `reporting` y `telemetry`, así que también está en las imágenes de `worker` y `flower`. Solo se monta y se importa en `api` (lo que fija `test_agent_architecture.py`). Se mantiene: separar la etapa cambiaría la imagen de los otros servicios sin ganar nada.
- **Checkpoints en el trace (2026-12-14, tras la auditoría del usuario):** el checkpointing solo se veía en los tests con dobles; en una corrida real el hilo se borraba al guardar el trace y no quedaba rastro.
  - **Cambio:** `AgentRunner` lee el historial del hilo (`get_state_history`) antes de `delete_thread` y lo guarda en el trace como `checkpoints`, del más antiguo al más reciente: `checkpoint_id`, `step` (`metadata.step`), `source`, `written_by` y `next`. `trace_version` pasa a 2; `TraceStore` y la CLI siguen leyendo la versión 1, rechazan una versión desconocida en `show` (`TraceVersionError`, salida 1) y la saltan en `list`.
  - **Medido en langgraph 1.3.2:** la metadata de un checkpoint solo tiene `source`, `step` y `parents` (sin `writes`), así que el nodo que escribió un checkpoint es el `next` del anterior (`__start__` en el paso 0, ninguno en el de la entrada). En una corrida fallida el último checkpoint es el anterior al nodo que falló (`next` = ese nodo).
  - **Si el historial no se puede leer** (o no hay checkpointer), `checkpoints` es `null`, queda una línea `agent checkpoints not read: run_id=… error=<clase>` en el log y se conservan el trace y la respuesta.
  - **Evidencia:** `test_agent_graph.py` de 35 a 41 tests; los seis fixtures regrabados a las 18:29 UTC (respuestas leídas: siguen ancladas; el descuento añade ahora la condición de la garantía, que está en `nexova-pricing-model.es.md`); eval 6 en `test_agent_evals.py` (un checkpoint por transición en el orden del `path` en las tres corridas respondidas) y eval 5 ampliado (los checkpoints acaban antes de `retrieve`): 25 passed. Una corrida nueva por `POST /agent/query` en Docker (`11b5c9ce-afd8-4f51-998e-a5cf4936f3f8`) guardó un trace de versión 2 con sus cinco checkpoints, y `agent.cli show` sigue leyendo los traces anteriores de la versión 1.
