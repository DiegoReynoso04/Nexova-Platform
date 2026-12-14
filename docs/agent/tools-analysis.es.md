# Agente LangGraph, Parte 2: análisis de las herramientas fuera del RAG (Fase 0)

> _English version: [tools-analysis.md](./tools-analysis.md)._

Rama `feature/langgraph-external-tools`, creada desde `main` en `dda7639` (el merge de la PR #44, Parte 1). Este documento es la Fase 0: lo comprobado en el código frente a lo supuesto, cómo se aplican las decisiones A–K del encargo y los riesgos. Las fases siguientes lo amplían en el §7 cuando cambia una decisión.

## 1. Fuentes leídas

| Fuente | Qué aporta |
|---|---|
| El encargo de la Parte 2 (master prompt del usuario, 2026-12-14) | Decisiones A–K, fases, ninguna dependencia nueva, evals mínimos y formato del informe |
| `contexts/hito8/langgraph-parte2-ticket.md` (ignorado por git; leído, no copiado) | El brief del tech lead: una tool de solo lectura sobre el gestor de incidencias en vivo, una tool opcional de inventario, contratos tipados, timeout explícito y numérico, fallback honesto, enrutado decidido por el agente, una responsabilidad por tool, trace con fuentes y orden, ≥ 2 evals de enrutado |
| [`docs/agent/agent-design.es.md`](./agent-design.es.md), [`docs/agent/analysis.es.md`](./analysis.es.md), `services/agent/*.py` | El grafo de la Parte 1, las comprobaciones del estado, el trace v2, el runner, la CLI y sus tests |
| `services/api/app/main.py`, `app/modules/incident_manager/{repository,models,router}.py`, `SPECS.md` Parte E, [`docs/centralized-incident-manager.md`](../centralized-incident-manager.md) | El repositorio de incidencias, sus métodos de lectura, la instancia que usa la API y la autenticación de sus rutas |
| `packages/shared/nexova_shared/incidents/{vocabulary,rules}.py` | El vocabulario (estados, categorías, orígenes, sucursales) y `validate_filters` |
| `services/api/app/modules/inventory/{service,database,router,schemas,seed}.py`, `SPECS.md` Parte F | Las funciones de lectura del inventario, el motor, `AssetRead` y los nombres de producto del seed |
| `data/pipelines/knowledge_index.py`, `knowledge_rag.py` | El cliente LLM (`llm_settings`, `llm_client`, `llm_timeout`), el modelo de generación y los pasos del RAG |
| `services/api/tests/test_agent_architecture.py`, `test_agent_api.py`, `tests/pipelines/{conftest,test_agent_graph,test_agent_evals}.py`, `scripts/record_agent_traces.py` | Lo que fija la Parte 1 y cómo se graban los evals |

## 2. Comprobado frente a supuesto

**Comprobado en el código (2026-12-14):**

- **Repositorio de incidencias.** `IncidentRepository` (`services/api/app/modules/incident_manager/repository.py:79`) tiene dos métodos de lectura: `find(*, status, origin, branch, category)` (`:101`, AND de los filtros, de la más reciente a la más antigua) y `get(incident_id: UUID)` (`:121`, `None` si no existe), además de `summary()` (`:153`). Sus escrituras son `create` (`:127`), `change_status` (`:134`) y `seed` (`:163`). Las lecturas nunca crean el archivo (`_documents`, `:93`): sin base, devuelven `[]`.
- **La instancia que usa la API.** `create_app` construye un solo repositorio, `app.state.incident_repository = IncidentRepository(settings.incidents_db_path)` (`app/main.py:82`), y el router lo lee de ahí (`get_incident_repository`, `incident_manager/router.py`). El runner se construye después (`app/main.py:98`), así que el adaptador puede recibir esa misma instancia.
- **El registro.** `Incident` (`incident_manager/models.py`) tiene `id, title, description, category, status, origin, branch, created_at, updated_at`; `GET /api/incidents/{id}` responde los nueve (`IncidentRead`), el listado todos menos `updated_at`.
- **Vocabulario.** `IncidentStatus` (`open, in_progress, resolved, discarded`), `IncidentOrigin` (`customer, branch, internal`), `IncidentCategory` (8 valores) y `Branch` (`central, valencia_operations, miami_office, remote`) viven en `nexova_shared.incidents.vocabulary`; `validate_filters` rechaza cualquier valor fuera de ellos.
- **Inventario.** `inventory.service.list_assets(session)` (`service.py:90`) y `get_asset(session, asset_id)` (`:96`, lanza `AssetNotFoundError`) calculan `current_stock` en una consulta y devuelven `AssetRead` (`id, name, sku, category, office, current_stock`). Las escrituras son `create_asset` (`:108`), `add_inbound_order` (`:190`), `add_outbound_order` (`:208`), `create_inbound_order` (`:264`) y `create_outbound_order` (`:282`). El motor es uno por app, `app.state.inventory_engine` (`app/main.py:74`), `NullPool` con `connect_timeout=5` (`database.py:41`) contra Supabase (la demo).
- **Autenticación.** `create_app` registra `incident_manager_router` (`app/main.py:106`), `inventory_router` (`:109`) y `agent_router` (`:127`) con las mismas `dependencies=[Depends(get_current_user)]` (`:102`). `GET /api/incidents`, `GET /api/incidents/{id}` (`incident_manager/router.py:228` y `:261`) y `GET /inventory/products*` (`inventory/router.py:84` y `:102`) no comprueban el rol: cualquier usuario activo con un Bearer válido los lee. Así que quien pasa `/agent/query` ya tiene permiso para las lecturas que hacen las tools.
- **La caché.** `GET /api/incidents` (30 s) y `GET /inventory/products*` (60 s) se cachean en el router (`app/core/cache.py`). Los adaptadores llaman al repositorio y al servicio, no a las rutas: el agente lee el valor vivo.
- **Cliente LLM.** `knowledge_index.llm_settings()` lee `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL` y `GENERATION_MODEL`; `llm_client(settings)` se cachea por configuración con `max_retries=0`; `llm_timeout(read_seconds)` da una conexión corta (2 s). `generate_answer` usa `GENERATION_MODEL` con `temperature=0.1`.
- **Lo que fija la Parte 1.** `test_agent_architecture.py` prohíbe en `services/agent` `app`, `fastapi`, `openai`, `qdrant_client` y **`knowledge_index`**, y `knowledge_rag` al nivel del módulo. Los tests unitarios y los evals de la Parte 1 comprueban el camino exacto `receive_question → retrieve → generate` y sus checkpoints.
- **Datos locales.** `services/api/data/incidents.json` (montado en el contenedor `api`) tiene 97 incidencias; `91fa0c77-d6cb-442a-945c-c49cfe5520f4` existe (`open`). El seed del inventario nombra seis productos (`seed.py:49–54`), entre ellos «Hub USB-C» y «Ratón ergonómico».

**Supuesto (a comprobar en fases siguientes):**

- Que el `GENERATION_MODEL` del gateway devuelve JSON legible cuando se le pide, con `temperature=0` y en menos de 5 s (Fase 3; traces reales en la Fase 5).
- Que Supabase responde a las lecturas del inventario en menos de 3 s (Fases 4 y 5). Si no, el trace grabado es el del fallback de inventario (el encargo lo admite).
- Que `SET TRANSACTION READ ONLY` y `SET LOCAL statement_timeout` funcionan en el transaction pooler de Supabase (puerto 6543) como en PostgreSQL: los dos son de la transacción, que es lo que conserva un pooler de transacciones.

## 3. Transporte: en proceso (opción b), y por qué

El agente corre dentro de la API (`app.state.agent_runner`). Llamar a `GET /api/incidents` por HTTP desde el mismo proceso obligaría a la API a llamarse a sí misma: con `--workers 1` la petición esperaría a un worker ocupado sirviendo `/agent/query` (el handler es `def` y corre en el threadpool; la autollamada solo funcionaría mientras queden hilos libres), y no hay credenciales de servicio (solo JWT de usuarios; emitir uno para el agente sería un tipo de secreto nuevo). El ticket acepta los dos transportes y solo rechaza un dataset falso; la opción (b) lee la misma instancia del repositorio y las mismas funciones del servicio que usan las rutas, así que el dato es exactamente el de la API, en vivo y sin la caché.

**Autenticación, para la PR:** las lecturas de incidencias e inventario exigen el Bearer de un usuario activo, de cualquier rol. `/agent/query` exige ese mismo Bearer, para cualquier rol, antes de ejecutar el grafo, así que las tools hacen lecturas a las que quien pregunta ya tiene derecho. No se crea, guarda ni reenvía ningún token: en proceso no hay un salto HTTP que autenticar.

## 4. Cómo se aplican las decisiones A–K

- **A.** `memory-bank/progress.md` dice que la Parte 1 se integró con la PR #44 (`dda7639`); el título de `techContext.md` también.
- **B.** `services/agent/tools.py` define los Protocols `IncidentReader` e `InventoryReader` (solo métodos de lectura) y los contratos tipados. `services/api/app/modules/agent/readers.py` los implementa: `IncidentRepositoryReader` sobre `app.state.incident_repository` (solo `find` y `get`) e `InventoryServiceReader` sobre `app.state.inventory_engine` (solo `list_assets` y `get_asset`, en una transacción de solo lectura que siempre se deshace). `build_agent_runner` recibe los dos; `services/agent` sigue sin importar `app`.
- **C.** `lookup_incidents(reader, query)` y `lookup_inventory(reader, query)`: una responsabilidad cada una, entrada y salida tipadas (TypedDict). Salida de incidencias: `found`, `total` y hasta 10 incidencias con `id, title, category, status, origin, branch, created_at, updated_at`. **Sin `description`**: es texto libre escrito por el personal que puede llevar datos personales de candidatos o clientes (el CSV de origen son tickets de clientes), no hace falta para responder «en qué estado está» y el trace guarda la salida de la tool. El adaptador la quita, así que nunca llega al agente. Salida de inventario: `id, sku, name, category, office, current_stock`.
- **D.** `TOOL_TIMEOUT_SECONDS = 3`. Cada llamada a una tool corre en un hilo daemon y se espera como mucho 3 s (`call_with_timeout`); al agotarse, el grafo sigue hacia el fallback y el hilo se abandona (Python no puede matarlo; un hilo daemon no bloquea el cierre). En PostgreSQL la transacción ejecuta además `SET LOCAL statement_timeout = 3000`.
- **E.** `tool_fallback`: respuestas fijas, sin LLM, por tool y causa (`timeout`, `unavailable`, `not_found`, y `no_reference` cuando la pregunta nombra un identificador que no es un UUID ni un prefijo válido: el «ticket 482» del tech lead). Un fallo de una tool nunca es un 503: la corrida termina con 200 y la respuesta honesta; el trace guarda la causa y la clase del error.
- **F.** `compose_tool_answer`: una plantilla determinista (estado, categoría, origen, sucursal y fechas) que termina en «Fuentes: gestor de incidencias» o «Fuentes: inventario». El modelo nunca ve los datos de la tool, así que no puede inventar un estado.
- **G.** `route_question`: `GENERATION_MODEL` con el cliente de `knowledge_index`, `temperature=0`, un límite duro de 5 s y una respuesta JSON validada contra un esquema (`sources` y los argumentos de cada tool). Después, comprobaciones deterministas: un id o prefijo que no aparece literalmente en la pregunta se descarta, un filtro fuera del vocabulario se descarta, como mucho una tool por corrida (§6) y la tool va antes que el conocimiento. Si el modelo falla, agota el tiempo o devuelve JSON inválido, la ruta es `knowledge` (la Parte 1) y el trace dice por qué. El test de arquitectura se relaja solo para este caso: `knowledge_index` se puede importar **dentro de una función de `agent/router.py`** y en ningún otro sitio; `openai` sigue prohibido.
- **H.** `receive_question → route_question →` `lookup_incidents | lookup_inventory | retrieve`; cada lookup → `compose_tool_answer | tool_fallback`; después, `retrieve` si queda la parte de conocimiento y si no END; `generate | no_information` → `combine_answers` si antes respondió una tool, y si no END. `combine_answers` une los dos textos sin LLM. `compile_graph()` mantiene sus comprobaciones (todos los nodos alcanzables, estado tipado).
- **I.** Claves nuevas del estado: `route` (la decisión validada), `tool_result` (la salida tipada o el fallo) y `tool_answer` (el texto de la parte de la tool). Sin historial.
- **J.** Trace versión 3: `sources_used` (en orden, a partir de los nodos que corrieron), `route` (fuentes, argumentos validados, fallback y su motivo, propuestas descartadas; nunca el texto bruto del modelo), la entrada de cada nodo de tool, el resumen de su salida (ids y estados, sin `description`), la duración, la causa y la clase del error, y los checkpoints como en la v2. Las versiones 1 y 2 se siguen leyendo. `list` de la CLI muestra las fuentes.
- **K.** `/agent/query` mantiene `{answer, run_id}` y sigue sin lógica propia. Un fallo de tool es un 200 con la respuesta honesta; un fallo del RAG o del LLM en la ruta de conocimiento es el mismo 503 que antes.

## 5. Qué cambia del comportamiento de la Parte 1 y qué no

- `/knowledge/query` no cambia (no usa el agente).
- Una pregunta de conocimiento sigue el mismo camino de respuesta (`retrieve` una vez, luego `generate` o `no_information`) con la pregunta **original**; la única diferencia es el nodo `route_question` en medio, una llamada más al LLM (≈ 1–2 s) cuyo fallo vuelve al conocimiento.
- Una pregunta inválida sigue terminando en `invalid_question` sin llamar a ningún modelo (el enrutador va después de `receive_question`).
- Los tests de la Parte 1 que comprueban el camino exacto, las aristas o los checkpoints añaden `route_question`; el comportamiento que comprueban se mantiene. Los fixtures de la Parte 1 se regraban con el trace v3 y sus evals siguen pasando con el camino nuevo.

## 6. Riesgos

| Riesgo | Mitigación |
|---|---|
| El modelo manda una pregunta de estado al conocimiento (o al revés) | Evals sobre traces reales (Fase 5); el prompt describe cada fuente con ejemplos; un fallo del enrutador se ve en el trace (`route.fallback`) |
| El modelo inventa un id | Se descarta salvo que aparezca literalmente en la pregunta; un id descartado nunca se convierte en un listado (`no_reference`) |
| Una TinyDB o un Supabase lentos cuelgan la corrida | Límite duro de 3 s por llamada (hilo y espera con límite) y `statement_timeout` en PostgreSQL; el hilo abandonado es daemon |
| Se cuela una escritura en una tool | Protocols solo con lecturas, adaptadores que guardan el repositorio en privado, un test AST sobre `services/agent` y `app/modules/agent/readers.py`, y una transacción de solo lectura que siempre se deshace (en SQLite, `PRAGMA query_only`) |
| Datos personales en el trace o en la respuesta | Ninguna `description` en ningún sitio; el trace guarda ids y estados, no texto libre del gestor más allá del título |
| Dos tools en una pregunta | Fuera de alcance: como mucho una tool por corrida (la primera que nombra el modelo); la otra queda como descartada. Documentado como límite |
| Una llamada más al LLM por pregunta (latencia, 429 del gateway) | Límite de 5 s y vuelta al conocimiento; el grabador mantiene su pausa entre casos |

## 7. Registro de cambios de este análisis

- 2026-12-14, Fase 0: primera versión.
- 2026-12-14, Fase 1: `call_with_timeout` usa un hilo daemon y `threading.Event.wait(3)` en lugar de `ThreadPoolExecutor.result(timeout=3)`: el mismo límite real, pero los hilos de un executor se esperan al salir, así que una lectura colgada bloquearía la parada de la API. `services/api/tests/test_inventory_database.py` añade `modules/agent/readers.py:read_only_session` a los sitios que abren una sesión del inventario (la petición del agente no pasa por `get_db`). La sesión de solo lectura se comprueba contra un PostgreSQL 17 real (un contenedor efímero local, nunca la demo) con `AGENT_READERS_TEST_DATABASE_URL`.
- 2026-12-14, Fase 3: comprobado contra el gateway real (una sonda no versionada): `GENERATION_MODEL` devuelve JSON legible con `temperature=0` en 1,0–2,8 s y enruta como se espera las seis preguntas de prueba, incluido el «ticket 482» del brief (descartado → `no_reference`). Los tests de la Parte 1 que fijan el camino, las aristas o los checkpoints incluyen ahora `route_question` y usan un enrutador doble; `test_agent_api.py` también. Una consulta solo con filtros que no encuentra nada es una respuesta («no hay ninguna…»), no `not_found`: solo una pregunta que señala un registro (id, prefijo o producto) puede ser `not_found`.
- 2026-12-14, Fase 4: los seis fixtures de la Parte 1 se regraban aquí y no en la Fase 5, porque el trace v3 los deja obsoletos (`trace_version` 2 y un camino sin `route_question`); pasaron por el enrutador real (los seis → `knowledge`, sin fallback) y sus evals pasan sin más cambio que el nodo nuevo. `scripts/record_agent_traces.py` acepta ids de caso para grabar solo esos, así la Fase 5 añade los casos nuevos sin regrabar estos. El trace del nodo de tool guarda ids y estados (o id, SKU y stock), nunca el título ni la descripción; la **clase** del error, nunca su mensaje. `python -m agent.cli run` no tiene los lectores de la API: una pregunta enrutada a una tool responde el fallback `unavailable` (las tools se ejercitan por `POST /agent/query`). En Docker, con Qdrant parado, una pregunta de conocimiento sigue dando el mismo 503 y una de incidencias da 200: las tools no dependen del RAG.
