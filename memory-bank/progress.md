# Progress — Nexova Monorepo

Estado vivo del proyecto. Cada entrada nueva se añade **arriba**, con fecha, y se corrige (no solo se acumula) si contradice el estado actual del repo. Ver skill `.agents/skills/memory-bank-sync/SKILL.md`.

---

## 2026-12-23 — Generación y evaluación de respuestas a RFP, Parte 2 (Hito 9)

**Estado: en curso en la rama `feature/rfp-response-generation` (desde `main` en `cbd9193`, el merge de la PR #46).** Modo desatendido (master prompt del usuario del 2026-12-23). **Ticket y BRIEFING:** `contexts/09-agentics-workflows/` (ignorado por git). Una fase por commit; sin push, PR ni merge.

- **Fase 0 (análisis):** la Parte 1 consta como integrada en `main` con la PR #46; `docs/rfp/response-analysis.md` (+ `.es.md`): lo comprobado en el código y en la base, cómo se aplican las decisiones A–G, las respuestas a las cuatro preguntas de diseño y los riesgos. Hallazgo principal: el `CHECK` de `rfp_tickets.status` solo admite los estados de la Parte 1 y cambiarlo no es «solo añadir», así que los estados nuevos van en una columna nueva (`response_status`). Sin código.
- **Fase 1 (modelos y migración):** `nexova_shared.rfp` gana los estados de la Parte 2 con sus transiciones, `SectionStatus`, `ResponseHandoffStatus`, `PipelineName` y `MAX_ITERATIONS = 3`. En `services/api` → `app/modules/rfp/models.py`: `response_status`, `handoff_p3_status` y `handoff_p3_payload` en `rfp_tickets`; `iteration`, `section_status` y `updated_at` en `rfp_department_sections`; `pipeline` en `rfp_pipeline_runs`; y la tabla `rfp_section_iterations`. `business_status()` es el único sitio que decide el estado del ticket. `migrate.py` añade también columnas (`ADD COLUMN IF NOT EXISTS` con su `CHECK` dentro). Probada en un Postgres efímero sobre un esquema de la Parte 1 con filas (dos veces; la segunda, nada) y **aplicada en Supabase el 2026-12-23** (autorizado en el prompt): los conteos de las demás tablas no cambian.
- **Fase 2 (evaluadores):** `data/pipelines/rfp_response/` con `readability_check.py` (fórmula Fernández Huerta sobre las estadísticas de `py-readability-metrics`, mínimo 50 y 100 palabras; un texto corto nunca aprueba), `relevance.py` (el modelo cita y el código comprueba la cita y las cifras), `compliance.py` (seis reglas deterministas del BRIEFING §5 con `rule_id` estable) y `merge.py` (feedback por regla y aspecto). La forma, `EvaluationResult`, vive en `services/api` → `app/modules/rfp/evaluation.py`. Tests en `tests/pipelines/test_rfp_evaluators.py` (52), con el fallo anclado del ticket («cierre en 10 días hábiles»). **`CURRENT_CLIENT_NAMES` está vacía a propósito:** ninguna fuente da un cliente actual; la completa Ventas.
- **Fase 3 (generadores):** un módulo por departamento en `data/pipelines/rfp_response/generators/` (`seleccion`, `capacitacion`, `soporte`), con su prompt y las reglas del BRIEFING que le tocan; lo común (qué recibe, cómo se pide el JSON, preguntas) en `common.py`. Reciben solo su parte del handoff. Las preguntas abiertas las añade el código al final («Pendiente de confirmar») y los evaluadores leen solo el cuerpo, porque el generador no podría corregirlas. `policies.py` consulta la base de conocimiento como ayuda opcional y quita lo que choca con el BRIEFING: precios en otra moneda y otras garantías. 16 tests en `tests/pipelines/test_rfp_generators.py`.
- **Fase 4 (grafo `rfp_response`):** `graph.py` (carga y valida el handoff, reparte y sintetiza) y `section_graph.py` (el ciclo de un departamento: generar → tres evaluadores en paralelo → juntar → aprobar, repetir o pedir revisión humana). El fallo técnico de una sección no para a las demás y, al repetir la corrida, solo se retoma lo que falta, desde su última iteración guardada. `store.py`: cada escritura es una transacción corta que comprueba de quién es el ticket. Handoff a la Parte 3 v1.0 en `app/modules/rfp/response_handoff.py` y `docs/rfp/handoff-p3-schema.json`. Tarea `task_queue.rfp_response` (360/420 s): la publica la del análisis al terminar, que deja el ticket ya en cola en la misma transacción. El worker recibe `QDRANT_URL` y monta `rfp_response` y `knowledge_rag.py`; `stop_grace_period`, 430 s. Ciclo real probado sin escribir en la base (Vantex y NubeSoft): los borradores leídos cumplen moneda, garantía, plazo y SLA.
- **Fase 5 (estado técnico, trace, script y consulta):** el trace de una corrida de respuesta lleva, por nodo, su departamento, su iteración y qué dijo cada evaluador, sin contenido. `scripts/rfp_tickets.py` gana `respond <id>` (encola) y `respond <id> --inline --max-iterations N` (se ejecuta allí; solo así se baja el límite), y `show` enseña también las iteraciones. En la API: `status` publica el estado efectivo, el resumen lleva `handoff_p3_status`, cada sección su `draft`, el detalle `last_response_run`, y hay una ruta nueva, `GET /rfp/tickets/{ticket_id}/iterations` (44 endpoints). No hay ruta para lanzar la respuesta: la lanza el análisis.
- **Fase 6 (interfaz):** `/rfp` muestra los estados de la Parte 2 («Generando borradores», «En evaluación», «Evaluación completa», «Necesita revisión humana») y se actualiza sola hasta el final; el detalle añade los borradores por departamento con su iteración y su evaluación (`components/rfp/response-drafts.tsx`). Un `npx tsc --noEmit` a secas falla en este equipo por tipos generados el 2026-11-06 en `uis/backoffice/.next/dev/types` (ignorados por git, anteriores a `/rfp`); excluyendo esa carpeta, sin errores.
- **Fase 7 (extremo a extremo real, Docker + Supabase + gateway):** subidas nuevas de Vantex y NubeSoft recorren solas análisis → borradores → evaluación; `/rfp` lo muestra sin recargar («Generando borradores» → «En evaluación» → «Evaluación completa»). Con el modelo real apareció un falso «falta»: el evaluador de pertinencia unía varias frases en una cita y el código la descartaba entera, así que NubeSoft agotó las 3 iteraciones con un borrador correcto (ticket `eb011401`, se conserva). Ahora se comprueba cada frase de la cita. Revisión humana forzada en un solo proceso (umbral de legibilidad 95) en el ticket `17cc614e`: llega a la entrega de la Parte 3 con el último borrador y el motivo. Quedan en la demo 3 tickets nuevos y, en la TinyDB local, la cuenta `rfp-parte2@test.example`.
- **Fase 8 (documentación):** `docs/rfp/response-design`, `response-review` y `handoff-p3-contract` (`.md` y `.es.md`), SPECS Parte N, fila propia en `AGENTS.md` §4 y READMEs de las carpetas tocadas. Los diagramas salen de `draw_mermaid()`.
- **Fase 9 (autoauditoría):** todas las filas de `AGENTS.md` §4 que toca la rama, en verde; la cola (131) y `job_runner` (191) con PostgreSQL y Redis efímeros, 0 omitidos. Docker, `healthy`. **Pendiente del usuario:** subir la rama y abrir la PR; lista de clientes actuales para `no-client-names` (Ventas).
- **Ajuste tras la auditoría del usuario (autorizado expresamente):** `rfp_tickets.status` es la única fuente del estado de negocio en las Partes 1 y 2. La migración amplía `ck_rfp_tickets_status`, copia `response_status` a `status` y borra esa columna, en una transacción; corrige lo dicho en las fases 0 y 1. Probada en un PostgreSQL efímero (esquemas de la Parte 1 y de la rama, base nueva y fallo a mitad) y **aplicada en Supabase**: 20 tickets, 19 metadatos, 18 secciones, 31 corridas y 20 iteraciones antes y después. Un ticket nuevo (`fd01a2f2`) recorrió `analizando` → `analisis_completo` → `generando_borrador` → `en_evaluacion` en la columna y en `/rfp`. La interfaz no necesitó cambios: ya leía un único `status`. Queda además la cuenta local `rfp-status@test.example`.

## 2026-12-18 — Recepción y enrutamiento de RFPs, Parte 1 (Hito 9)

**Estado: hecha e integrada en `main` con la PR #46 (merge `cbd9193`).** Rama `feature/rfp-intake` (desde `main` en `ebbe027`, el merge de la PR #45), fases 0–9. Modo desatendido (master prompt del usuario del 2026-12-18). **Ticket y BRIEFING:** `contexts/09-agentics-workflows/` (ignorado por git). Una fase por commit; sin push, PR ni merge.

- **Fase 0 (análisis):** la Parte 2 del agente consta como integrada en `main` con la PR #45; `docs/rfp/analysis.md` (+ `.es.md`): lo comprobado en el código, las dependencias con wheels para Python 3.14, cómo se aplican las decisiones A–J, las respuestas a las cinco preguntas de diseño y los riesgos. Sin código.
- **Fase 1 (dependencias, modelos y migración):** `markitdown[pdf]` y `py-readability-metrics` en `services/api` (solo adiciones en `uv.lock`; ninguna versión existente cambia). Vocabulario y reglas en `packages/shared` → `nexova_shared.rfp` (departamentos y responsables del BRIEFING, estados, transiciones, moneda por sede, causas de fallo). Cuatro tablas en `services/api` → `app/modules/rfp/models.py`: `rfp_tickets`, `rfp_metadata`, `rfp_department_sections` y `rfp_pipeline_runs`; la moneda solo puede ser la de la sede también por `CHECK`. `python -m app.modules.rfp.migrate` (`--dry-run`; `--allow-demo` para la demo), probada en un Postgres efímero y **aplicada en Supabase el 2026-12-18** (autorizado en el prompt): solo crea las cuatro tablas, RLS y `REVOKE`; los conteos de las demás tablas no cambian y la segunda ejecución no hace nada. `data/raw/rfp/` ignorado por git.
- **Fase 2 (rutas, cola y Docker):** `POST /rfp/tickets` (202, solo valida, guarda y encola), `GET /rfp/tickets` y `GET /rfp/tickets/{id}` (SPECS Parte M); contrato del handoff en `app/modules/rfp/handoff.py`. La imagen de `services/` copia `data/pipelines/rfp_intake` y los datos de NLTK (`punkt_tab`, por commit y SHA-256); el `worker` recibe además las cuatro variables del modelo y monta el grafo y `data/raw/rfp`. El consumidor de la tarea llega en la Fase 5.
- **Fase 3 (conversión, clasificador, metadatos, legibilidad):** `data/pipelines/rfp_intake/`: `documents.py` (MarkItDown solo con su conversor de PDF: con todos, un PDF corrupto caía al de texto plano), `classify.py` (solo descarta con confianza ≥ 0,7), `metadata.py` (cada dato, comprobado literalmente; moneda por código), `readability_metrics.py`, `literal.py` (cifras en número o en palabra), `llm.py` (JSON validado, un segundo intento) y `errors.py` (causas y qué se reintenta). `tests/pipelines/test_rfp_agents.py`. Probado con el modelo real sobre los tres PDF: dos RFP con sus metadatos y el descarte del tercero.
- **Fase 4 (grafo, workers, sintetizador y handoff):** `orchestrate.py` (un departamento necesita un servicio y un fragmento que lo pida; lo que nadie cubre, a `unmapped_requests`), `workers.py` (un worker por departamento con `Send`, su prompt y solo sus fragmentos; una cifra que no está en ellos pasa a pregunta abierta sin repetirla), `conflicts.py` (contradicciones en código), `synthesize.py`, `graph.py`, `store.py` (todo el análisis en una transacción, solo si la corrida sigue siendo dueña del ticket) y `handoff.py` (contrato 1.0, `docs/rfp/handoff-schema.json`). `tests/pipelines/test_rfp_graph.py` (SQLite, sin red). Con el modelo real, ~22 s por RFP.
- **Fase 5 (estado técnico, reintentos, trace y reproceso):** `rfp_intake/runner.py` (reclama el ticket, corre el grafo y deja constancia; un fallo transitorio lo deja `queued` y uno definitivo `failed`, siempre en `analizando`), `tracing.py` (nodos, duración, llamadas y errores, sin contenido) y `store.py` (`pipeline_run_id` impide que dos corridas se pisen; `running` más de 15 min pasa a `failed` al arrancar el worker y antes de cada análisis). En la cola: `task_queue/rfp.py`, tarea `task_queue.rfp_intake` (límites 240/300 s; `stop_grace_period` del worker a 310 s) y `RetryableTaskError` con `retry_after` (un 429 espera lo que pide el gateway). `scripts/rfp_tickets.py` (`list`, `show`, `reprocess`, `recover`), montado en el worker. Comprobado en Docker con los tres tickets que quedaron en cola en la Fase 2.
- **Fase 6 (interfaz):** `uis/backoffice` → `/rfp` (subida de uno o varios PDF y lista que se actualiza sola) y `/rfp/[ticketId]` (qué pedir a quién, preguntas abiertas, datos, legibilidad, descarte y fallo). Octava pieza del backoffice; reglas en su `CLAUDE.md`. Validación completa de su fila (749 tests de `node:test`, 315 de Jest, `tsc`, `lint` y `build`) y recorrido real en el navegador: las tres RFP subidas seguidas, un PDF sin texto, un ticket inexistente, la API respondiendo 503 (simulado en la página) y 375 px sin scroll horizontal.
- **Fase 7 (punta a punta real, con Docker, la base de la demo y el gateway):** las tres RFP de ejemplo subidas a la vez → `nexova-request-1` completa (selección y capacitación, EUR), `nexova-request-2` completa (solo soporte, USD) y `nexova-request-3` descartada sin bloquear a las otras, en 28 s en total. Leídas y comparadas con los PDF. La lectura encontró un aviso engañoso («cuánto costaría» como petición que nadie cubre), corregido en el prompt del orquestador con su test. Un PDF sin texto → `failed` con su causa; reprocesado con `scripts/rfp_tickets.py`, segundo intento registrado. Los 13 tickets de prueba siguen en la base de la demo (la regla del hito prohíbe borrar datos).
- **Fase 8 (documentación):** `docs/rfp/design.md`, `handoff-contract.md` y `review.md` (los tres con `.es.md`), el §8 del análisis, SPECS (índice de las Partes L y M), los README afectados, la fila nueva de `AGENTS.md`, `techContext.md` y `projectbrief.md`.
- **Fase 9 (autoauditoría, 2026-12-18):** todas las filas afectadas, en verde: `packages/shared` 96, `incident-analyzer` 121 (7 omitidos), `services/api` 890 con `unittest` y 1089 con pytest (4 omitidos; corridos aparte con un PostgreSQL efímero, 18 de 18), `task_queue` 124 y `job_runner` 191 en la imagen con PostgreSQL y Redis efímeros (0 omitidos), RFP 102, agente 232, RAG 74, `data/process` 43 y los esquemas de telemetría. Imágenes reconstruidas, servicios `healthy` y variables de cada contenedor comprobadas sin imprimir valores. La migración, aplicada dos veces en el efímero: la segunda no hace nada.
- **Pendiente o no verificado:** un 429 real del proveedor (la espera está probada con dobles), un PDF real largo o escaneado y el worker en un host Linux (uid 10001 con escritura en `data/raw/rfp/`). Con `ops` sin migrar en la demo, un fallo definitivo queda en el ticket y en el log, pero no en la DLQ. Quedan en la demo 13 tickets de prueba y, en la TinyDB local, un usuario de prueba (`rfp-e2e-…@example.com`).
- **Siguiente:** la Parte 2 (entrada del 2026-12-23), que empieza por `docs/rfp/handoff-contract.es.md`.

## 2026-12-14 — Agente LangGraph, Parte 2 (Hito 8): herramientas fuera del RAG

**Estado: hecha e integrada en `main` con la PR #45 (merge `ebbe027`).** Rama `feature/langgraph-external-tools` (desde `main` en `dda7639`, el merge de la PR #44), fases 0–7. Modo desatendido (master prompt del usuario del 2026-12-14). **Ticket:** `contexts/hito8/langgraph-parte2-ticket.md` (ignorado por git). Una fase por commit; sin push, PR ni merge.

- **Fase 0 (análisis):** `docs/agent/tools-analysis.md` (+ `.es.md`): lo comprobado en el código (`IncidentRepository.find/get` en `app.state.incident_repository`, `inventory.service.list_assets/get_asset` sobre `app.state.inventory_engine`, y que `/agent/query`, `GET /api/incidents*` y `GET /inventory/products*` exigen el mismo Bearer para cualquier rol), cómo se aplican las decisiones A–K y los riesgos. Sin código.
- **Fase 1 (contratos, lectores y timeout):** `services/agent/tools.py` (contratos TypedDict sin `description`, Protocols `IncidentReader`/`InventoryReader` solo con lecturas, `TOOL_TIMEOUT_SECONDS = 3` y `call_with_timeout` con un hilo daemon) y `services/api/app/modules/agent/readers.py` (`IncidentRepositoryReader` con `get`/`find` y filtros validados por `nexova_shared`; `InventoryServiceReader` con `get_asset`/`list_assets` dentro de `read_only_session`: `SET TRANSACTION READ ONLY`, `SET LOCAL statement_timeout = 3000`, `PRAGMA query_only` en SQLite y siempre `rollback`). Tests: `services/api/tests/test_agent_readers.py` (18; los 4 de PostgreSQL con `AGENT_READERS_TEST_DATABASE_URL` en un contenedor efímero `postgres:17-alpine` local: `transaction_read_only = on`, `statement_timeout = 3s`, `ReadOnlySqlTransaction` y `QueryCanceled`), `ReadOnlyToolsTests` en `test_agent_architecture.py` (ninguna escritura en `tools.py`, `nodes.py` ni `readers.py`) y `tests/pipelines/test_agent_tools.py` (9: el timeout real de 3 s). `test_inventory_database.py` admite `readers.py:read_only_session` como sitio que abre una sesión (la tool no pasa por `get_db`). Validación: `services/api` pytest «1032 passed» + el test ajustado (1 fallo antes del ajuste) y unittest «Ran 834 tests … OK (skipped=4)»; `tests/pipelines` agente + RAG «149 passed» (`-W error`). Commit `b40a496`.
- **Fase 2 (tools y nodos):** `lookup_incidents` (id → `get`; prefijo o filtros → `find`; `total` y hasta `limit` ≤ 10) y `lookup_inventory` (id → `get`; nombre o SKU → `all` + `product_matches`, sin adivinar) en `agent/tools.py`; nodos `lookup_incidents`/`lookup_inventory` (`run_tool`: nunca lanza; causas `timeout`, `unavailable` con la clase, `not_found` si la pregunta señalaba un registro, `no_reference` sin llamar al lector), `compose_tool_answer`, `tool_fallback` y `combine_answers` en `agent/nodes.py`; plantillas deterministas en `agent/answers.py` (estado, categoría y origen tal cual, sucursal con `BRANCH_LABELS` de `nexova_shared`; cada texto termina en «Fuentes: …»). `AgentState` gana `route`, `tool_result` y `tool_answer`, y `Outcome` gana `tool_fallback`. `retrieve`/`generate` reciben `route.knowledge_question` en una pregunta mixta y la original en el resto. Aún sin conectar al grafo (Fase 3). Validación: `test_agent_tools.py` 56, `test_agent_graph.py` + `test_agent_evals.py` 66 (sin cambios), `test_rag.py` 74 (`-W error`); `services/api` `test_agent_*` 53 OK (4 omitidos). Commit `bb6d3f6`.
- **Fase 3 (enrutador y aristas):** `services/agent/router.py`: `route_question` con `GENERATION_MODEL` por el cliente de `knowledge_index` (importado dentro de `llm_route_model`), `temperature=0`, límite de 5 s, JSON validado con Pydantic (`RouterOutput`) y validación determinista (fuentes conocidas, una tool por corrida y antes que `knowledge`, id o prefijo literal en la pregunta, filtros con el vocabulario de `nexova_shared`, `product_id` literal); ante fallo, timeout, JSON inválido o esquema inválido, ruta `knowledge` con `fallback_reason`. Grafo de 11 nodos (`receive_question → route_question → lookup_* | retrieve`, `compose_tool_answer | tool_fallback`, `combine_answers`); `build_graph`/`build_runner` aceptan `route_model`, `incidents`, `inventory` y `tool_timeout`. Los tests de la Parte 1 que fijan camino, aristas o checkpoints añaden `route_question` y usan un enrutador doble (`KNOWLEDGE_ROUTE`); `test_agent_architecture.py` permite `knowledge_index` solo dentro de una función de `router.py`. Sonda real (no versionada) con el gateway: las seis preguntas de prueba enrutadas bien en 1–2,8 s (incidencia por UUID, 8 semanas → knowledge, mixta con prefijo y `knowledge_question`, hubs USB-C → inventory, «ticket 482» → `no_reference`, «en curso» → `status=in_progress`). Validación: `tests/pipelines` agente + RAG «227 passed» (graph 41, tools 87, evals 25, RAG 74; `-W error`); `services/api` `test_agent_*` 54 OK (4 omitidos). Commit `e411783`.
- **Fase 4 (trace v3, CLI y endpoint):** `agent/tracing.py` con `TRACE_VERSION = 3` (lee 1–3): `sources_used` en orden (`lookup_incidents`/`lookup_inventory`/`retrieve`), `route` (la decisión validada, con `fallback` y su motivo; nunca el texto del modelo) y, en cada nodo de tool, entrada, salida resumida (ids y estados, o id, SKU y stock), causa y clase del error. `agent.cli list` muestra las fuentes (las deduce del `path` en traces v1/v2). `app/modules/agent/service.py`: `build_agent_runner(settings, incident_repository, inventory_engine)` con `IncidentRepositoryReader`/`InventoryServiceReader` sobre las mismas instancias de `app.state` (transporte en proceso, sin token); contrato `{answer, run_id}` sin cambios; fallo de una tool → 200 con el fallback, 503 solo del RAG. Los seis fixtures de la Parte 1 se regrabaron con el enrutador real (v3, `route_question` en `expected_path`); `record_agent_traces.py` acepta ids de caso. Docker (por `localhost:3001/backend`, usuario de prueba nuevo `agent-tools-check-…@example.com` en la TinyDB local): 200 en incidencia real (`91fa0c77…` open), 8 semanas (6.200 USD), mixta (`5fcb8779…` in_progress + garantía de reemplazo, fuentes `incidents,knowledge`), stock de hubs USB-C (4 unidades, Supabase en solo lectura), UUID inexistente («No encuentro…») y «ticket 482» (`no_reference`); 401 sin token, 422 con `{}`; con `qdrant` parado, 503 `knowledge_unavailable` en la de conocimiento y 200 en la de incidencias (arrancado justo después, `healthy`); `agent.cli list`/`show` en `api`; `/knowledge/query` 200; `incidents.json` sin modificar (mtime 2026-10-28); `docker compose config --quiet`. Validación: `services/api` unittest «Ran 841 tests … OK (skipped=4)» y pytest «1040 passed, 4 skipped»; `tests/pipelines` agente + RAG «233 passed» (graph 41, tools 93, evals 25, RAG 74; `-W error`). Commit `e3c41ff`.
- **Fase 5 (evals con traces reales):** 7 casos nuevos en `data/eval/agent/questions.json` (todos con `expected_sources`), grabados con `record_agent_traces.py <ids>` contra el enrutador, Qdrant, el gateway y los servicios reales, solo con lecturas (lectores de la API; `incidents.json` con el mismo SHA-256; inventario de la demo en sesión `READ ONLY`): incidencia real `91fa0c77…` (open), timeout con un lector colgado inyectado (3008 ms → `tool_fallback`), UUID inexistente (`not_found`), «ticket 482» (`no_reference`), listado «en curso» (2, `in_progress`), mixta `5fcb8779…` + garantía (`incidents`, `knowledge`) y stock de hubs USB-C (4, NXV-PER-002). Evals 7–14 en `tests/pipelines/test_agent_evals.py`, más: fuentes esperadas por fixture, el enrutador real decidió todas las rutas sin fallback, y ningún fixture lleva `description`. Comprobado que no son vacíos (alterar el estado de la respuesta grabada hace fallar el eval 7). Filas de AGENTS.md actualizadas (siete archivos en `tests/pipelines`; comando de un paso con `test_agent_tools.py`). Validación: `test_agent_graph.py` + `test_agent_tools.py` + `test_agent_evals.py` «193 passed» (41 + 93 + 59; `-W error`), `test_rag.py` «74 passed». Commit `68f524c`.
- **Fase 6 (documentación):** `docs/agent/agent-design.md`/`.es.md` §10 (Mermaid de `mermaid(compile_graph(build_graph()))`), `docs/agent/review.md`/`.es.md` §9, SPECS Parte L (§63–§67; commit `7e26bc8`), `services/agent/README.md`/`.es.md`, la sección del agente de `data/eval/README.md`/`.es.md`, la fila de `services/README.md`/`.es.md` y `techContext.md`. Sin enlaces rotos en los `.md` de la rama.
- **Fase 7 (autoauditoría, 2026-12-16):** leyendo el código y probando con el enrutador y el gestor reales aparecieron tres respuestas falsas sin ningún fallo; corregidas con los tests primero: UUID completo sin guiones (decía «no encuentro»), referencia + filtros del modelo («¿está resuelta la 91fa0c77?» podía decir «no encuentro» de una abierta; ahora la referencia descarta los filtros) y listados con un criterio que el gestor no tiene («en Madrid» → «Hay 97 incidencias»; ahora dicen «Filtros aplicados: …»). Caso nuevo `incidents_unsupported_filter` y eval 15; `incidents_in_progress` regrabado. Validación: `services/api` unittest «Ran 841 tests … OK (skipped=4)» y pytest «1040 passed, 4 skipped, 9372 subtests passed»; `tests/pipelines` agente «201 passed» (41 + 97 + 63), RAG «74 passed», `test_pipeline.py` «12 passed», previsión «112 passed»; `services/task_queue` 113 OK (14 omitidos), `services/job_runner` 191 OK (57 omitidos); `uv lock --check` sin cambios. Commit `1e6ebf4`. Borrador de la PR e informe final en `contexts/hito8/pr-draft-parte2.md` e `informe-final-parte2.md` (ignorados por git).
- **Docker verificado con el código final (2026-12-16):** Docker Desktop lo abrió el usuario; `docker compose up -d` con los cinco servicios con healthcheck `healthy` y el código del contenedor idéntico al de la rama. Por `localhost:3001/backend`: 200 en incidencia real, 8 semanas, mixta, inventario, UUID inexistente, «ticket 482» y las tres preguntas corregidas en `1e6ebf4`; 401 sin token, 422 con `{}`; con `qdrant` parado, 503 en la de conocimiento y 200 en la de incidencias (reiniciado después); `/knowledge/query` 200; `agent.cli list/show` con las fuentes en orden; `incidents.json` sin cambios. La prueba deja un usuario `agent-tools-check-…@example.com` en la TinyDB local.
- **Ajustes tras la revisión del usuario (2026-12-16):** (1) un criterio que el gestor no tiene ya no recibe su total: solo → `unsupported_filter`, sin leer, contar ni listar, con los valores que existen (de `nexova_shared`); con otro filtro aplicado → la respuesta empieza por «No he podido filtrar por…». El modelo omitía «Madrid» (`discarded: []`), así que el prompt le pide copiarlo. (2) Fallback del enrutador (solo si el modelo falla, tarda o devuelve algo inutilizable): `incidents` con la referencia de la pregunta o, sin ella, `knowledge`; `router_fallback`, `fallback_reason` y `fallback_rule` en el trace. **Latencia:** el primer prompt la dobló (mediana 4,1 s frente a 2,2 s); acortado a 832 tokens (2,0 s) y con un test de longitud. Los 14 traces regrabados (dos, repetidos porque el gateway agotó los 5 s). Validación: agente «232 passed» (41 + 128 + 63), RAG «74 passed», `services/api` unittest «Ran 841 tests … OK (skipped=4)» y pytest «1040 passed, 4 skipped, 9380 subtests passed». Docker: «¿Cuántas… en Madrid?» y «¿Está resuelta la 91fa0c77?», correctas 4 veces de 4; 14 corridas, ninguna en fallback; `incidents.json` sin cambios. Sin push.

## 2026-12-11 — Agente LangGraph, Parte 1 (Hito 8): migración del RAG a un grafo

**Estado: hecha e integrada en `main` con la PR #44 (merge `dda7639`).** Rama `feature/langgraph-agent-base` (desde `main` en `c2f5b6a`, la PR #43): Fase 0 en `04f171a`, Fase 1 en `5c534c1`, Fase 2 en `bcd30b2`, Fase 3 en `942b8a9`, Fase 4 en `e2a6b5e`, contraste con el ticket en `8470ed9`, Fase 5 en `86f3ef1`, Fase 6 en `474f6c8`, Fase 7 en `9629fd4` y, tras la auditoría del usuario (aprobada), los checkpoints en el trace en `ae85ea5`. Modo desatendido (master prompt del usuario del 2026-12-11; parado el 2026-12-11 por el gateway y retomado el 2026-12-14 a petición del usuario). **Ticket:** `contexts/hito8/langgraph-parte1-ticket.md`, guardado por el usuario el 2026-12-14 (D0 resuelta). Borrador de la PR en `contexts/hito8/pr-draft.md` e informe final en `contexts/hito8/informe-final.md` (los dos ignorados por git).

- **Fase 0 (análisis):** `docs/agent/analysis.md` (+ `.es.md`): lo comprobado en el código, cómo se aplican A–I, `langgraph` 1.3.2 con wheels para Python 3.14 en Windows y Linux (`uv pip compile --only-binary :all:`), `langsmith` como transitiva y los riesgos. Sin código.
- **Fase 1 (dependencia, paquete y Docker):** `langgraph>=1.3,<1.4` en `services/api` con `uv add --no-sync` (1.3.2; `langsmith` 0.16.12 transitiva; `certifi` sube a 2026.11.20 porque `langchain-core` 1.9.4 lo exige), `requirements.txt` y `requirements-flower.txt` regenerados, `services/agent/` vacío (con README provisional), `COPY agent ./agent` y montaje en `api`, `services/api/tests/test_agent_architecture.py` (12 tests). Validación: `services/api` unittest «Ran 793 tests … OK» y pytest «996 passed, 8943 subtests passed»; `docker compose config --quiet`; `docker compose up -d --build` con todo `healthy`, `/health` por `api:8000` y `localhost:3001/backend`, `agent` y `langgraph` 1.3.2 dentro de `api`, sin variables `LANGSMITH_*`/`LANGCHAIN_*`, `docker history --no-trunc` sin secretos.
- **Fase 2 (estado, nodos, aristas y compilación):** `services/agent/{state,nodes,graph,no_langsmith}.py`: `AgentState` sin historial, cinco nodos (`no_information` sin LLM), dos funciones de enrutado con `add_conditional_edges`, `compile_graph()` con `GraphStructureError` (langgraph 1.3.2 compila un nodo sin conexión; se valida aparte) y LangSmith apagado antes de importar `langgraph`. `tests/pipelines/test_agent_graph.py` (20 tests, sin red; el de LangSmith con un endpoint local y un control que sí envía) y puerta `HAS_AGENT_ENV` en `conftest.py`. Validación: `tests/pipelines` con el venv de `services/api` «94 passed» (`-W error`), `test_pipeline.py` «12 passed» (venv de `data/pipelines`), previsión «112 passed» (raíz), `test_agent_architecture.py` OK.
- **Fase 3 (checkpointing y trace):** `services/agent/{tracing,runner,cli}.py`. `InMemorySaver` con `thread_id = run_id` (uuid4); el runner guarda el trace y después borra el hilo (`delete_thread`). Trace JSON por corrida en `AGENT_TRACES_DIR` (la API: `services/api/data/agent_traces/`), escritura atómica, tope de 500 archivos; el de un fallo también, con nodo y clase. CLI: `docker compose exec api python -m agent.cli show <run_id>` (y `list`, `run`). LangSmith apagado en `agent/__init__.py`. `test_agent_graph.py` pasa a 30 tests (historial de checkpoints, trace, fallo, retención, CLI); `tests/pipelines` con el venv de `services/api` «104 passed». **Gateway caído a las 19:35 UTC** (timeouts con 4 y 40 s también en `embed()` del RAG sin el agente; `llm.4geeks.ai` sin respuesta, PyPI sí): `cli run` dentro de `api` dejó dos traces reales de fallo en `retrieve` (`APITimeoutError`).
- **Fase 4 (endpoint `POST /agent/query`):** `services/api/app/modules/agent/` (reutiliza `KnowledgeQuestion` y el 503 de knowledge), runner compilado en `create_app` (`app.state.agent_runner`), `AGENT_TRACES_DIR` en `Settings` y `.env.example`, SPECS Parte L (§63–§66), `tests/test_agent_api.py` (19 tests) y `test_serialization.py` de 39 a 40 endpoints. Validación: `services/api` unittest «Ran 812 tests … OK» tras el ajuste de `test_serialization` y pytest «1014 passed» + el test ajustado; `uv lock --check`. Docker (API recargada sin reconstruir): 401, cuatro 422 y un 503 real `knowledge_timeout` (gateway caído) con su trace. **Pendiente del proveedor:** el 200 real y el 503 con `qdrant` parado. Usuario de prueba `agent-check-…@example.com` en la TinyDB local del stack.
- **Fase 5 (evals con traces reales):** `data/eval/agent/questions.json` (6 casos con su camino esperado), `scripts/record_agent_traces.py` (graba cada caso con el grafo real en `data/eval/agent/traces/<id>.json`; se niega a escribir URLs o claves; el caso de fallo usa Qdrant en un puerto cerrado) y `tests/pipelines/test_agent_evals.py` (evals 1–5 del master prompt, la terna y que ningún fixture lleva secretos ni texto de chunks). Traces grabados el 2026-12-14 a las 18:10 UTC con Qdrant (13 chunks) y el gateway reales: los seis caminos son los esperados y las respuestas, leídas a mano, están ancladas (6.200 USD con `pricing-model`; descuento remitido a Marcos Ibáñez sin concederlo; ronda adicional sin costo con `objection-handling`). Validación: `test_agent_evals.py` «22 passed»; `tests/pipelines` con el venv de `services/api` «131 passed» (74 del RAG + 35 + 22), `-W error`.
- **Fase 6 (documentación):** `docs/agent/agent-design.md` (+ `.es.md`: piezas, Mermaid generado con `draw_mermaid()`, estado, nodos, aristas, compilación, checkpointing, trace, evals y §8 con los resultados reales), `docs/agent/review.md` (+ `.es.md`: guía paso a paso con comandos), READMEs de `services/agent/` y fila nueva del agente en `AGENTS.md` §4 (y «seis archivos» en la de `tests/pipelines`). La sección del agente de `data/eval/README.md` va con la Fase 5.
- **Bloqueo (2026-12-11):** `https://llm.4geeks.ai` sin respuesta desde las 19:35 UTC hasta la última comprobación a las 20:28 UTC (curl con 15 s: código 000; la DNS resuelve y PyPI responde 200). Comprobado cada 45 s durante 30 min. Qdrant indexado (13 puntos) y el stack `healthy`.
- **Punto exacto para retomar (2026-12-11; retomado el 2026-12-14):** 1) desde `services/api`, `$env:QDRANT_URL = "http://127.0.0.1:6333"` y `uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py`; leer las seis respuestas; 2) `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_graph.py tests/pipelines/test_agent_evals.py -W error`; 3) commit de la Fase 5 y, tras rellenar `agent-design.md` §8 con los resultados, el de la Fase 6; 4) Docker: 200 real de `POST /agent/query` y 503 con `docker compose stop qdrant` (y `start` justo después), y las respuestas literales de las cuatro preguntas del informe; 5) Fase 7: todas las filas de validación, `contexts/hito8/pr-draft.md` e informe final.
- **Contraste con el ticket (2026-12-14):** todo lo de «Qué Vamos a Evaluar» estaba cubierto salvo que un **estado mal tipado** falle al compilar (langgraph 1.3.2 compila un estado `int`, `dict` o un TypedDict incompleto): `compile_graph()` comprueba ahora que el estado es `AgentState` (claves, tipos y claves obligatorias) y lanza `GraphStructureError`. `test_agent_graph.py` de 30 a 35 tests (`35 passed`, `-W error`); `services/api` `unittest -p "test_agent_*.py"` 31 OK. El checkpointing se mantiene como en la decisión F (el hilo se libera tras guardar el trace; la corrida se inspecciona por su trace): registrado en `analysis.md` §7.
- **Checkpoints en el trace (2026-12-14, último ajuste tras la auditoría):** el runner lee el historial del hilo (`get_state_history`) antes de `delete_thread` y lo guarda en el trace como `checkpoints` (`checkpoint_id`, `step`, `source`, `written_by`, `next`, del más antiguo al más reciente); `trace_version` 2, la 1 se sigue leyendo (`TraceVersionError` para una desconocida). Fixtures regrabados a las 18:29 UTC (respuestas leídas, ancladas) y eval 6 (un checkpoint por transición en el orden del `path`). Corrida nueva por `POST /agent/query` en Docker (`11b5c9ce-…`) con su trace v2 exportado en `contexts/hito8/pr-draft.md`. Validación: `test_agent_graph.py` 41, `test_agent_evals.py` 25, `tests/pipelines` «140 passed» (venv de `services/api`, `-W error`); `services/api` unittest «Ran 812 tests … OK» y pytest «1015 passed, 9137 subtests passed». `contexts/hito8/informe-final.md` no se ha tocado: sus cifras son las de la Fase 7.
- **Fase 7 (autoauditoría, 2026-12-14):** Docker con el stack caído (`api`, `ui` y `flower` en 255 tras un reinicio de Docker; su último log era `/health` 200): `docker compose up -d`, todo `healthy`. `POST /agent/query` por `localhost:3001/backend`: 200 real en las cuatro preguntas del informe (6.200 USD con `pricing-model`; descuento remitido a Marcos Ibáñez; ronda adicional sin costo; fuera de dominio con la respuesta fija), 401, cuatro 422 y 503 `knowledge_unavailable` con `qdrant` parado (arrancado justo después, `healthy` y 13 puntos); `agent.cli show` y `list` dentro de `api`; `/knowledge/query` sigue en 200. Validación: `services/api` unittest «Ran 812 tests … OK» y pytest «1015 passed, 9137 subtests passed»; `tests/pipelines` «131 passed» (venv de `services/api`), `test_pipeline.py` «12 passed», previsión «112 passed»; `services/task_queue` 113 OK (14 omitidos) y `services/job_runner` 191 OK (57 omitidos), sin las bases de integración; `uv lock --check`; `docker compose config --quiet` y `up -d --build` con todo `healthy`, sin `LANGSMITH_*`/`LANGCHAIN_*` y `docker history` sin secretos. El paquete `agent` está en la etapa `runtime` compartida de la imagen (como `job_runner` o `telemetry`), así que también existe en `worker` y `flower`, pero solo se monta e importa en `api`. Usuario de prueba nuevo `agent-check-…@example.com` en la TinyDB local del stack (el token del 2026-12-11 había caducado).

## 2026-12-09/11 — Hito 7, RAG y base de conocimiento: Fases 0–9 (análisis, infraestructura, proveedor, indexación, consulta, tests, eval, endpoint, UI, documentación y autoauditoría)

**Estado: Fases 0–9 y comprobaciones del proveedor hechas y commiteadas en la rama `feature/rag-knowledge-base` (desde `main` en `b14fce5`; Fase 0 en `01c0a7e`, Fase 1 en `f2aed04`, proveedor en `a36ae22`, Fase 2 en `d9a7aaf`, Fase 3 en `e5cb050`, regla de cifras por caso en `e72b8e8`, Fase 4 en `95fde67`, Fase 5 en `bbdb40e`, Fase 6 en `51f1a8b`, Fase 7 en `c2d5f50`, Fase 8 en `378077d`; Fase 9 en el commit siguiente).** Hecho en modo desatendido (petición del usuario del 2026-12-11). Borrador de la PR en `contexts/hito7/pr-draft.md` e informe final en `contexts/hito7/informe-final.md` (los dos ignorados por git). **Pendiente del usuario:** revisar, push y abrir la PR «feat: rag knowledge base».

- **Fase 5 (eval y umbral, 2026-12-11; aprobada por el usuario: umbral 0.25 y gpt-6-luna):**
  - `data/pipelines/knowledge_eval.py` (`retrieval`, `behaviour`, `compare`), `data/eval/test-queries.json` (13 del dominio, con «¿Cuánto tarda una búsqueda?»), `data/eval/rag/calibration-queries.json` (5 cercanas al dominio y 6 fuera), salidas e informe en `data/eval/rag/` (`evaluation_report.md` + `.es.md`), README de `data/eval` en los dos idiomas.
  - Recall@3 100 % (13/13) con y sin umbral; Recall@1 92,3 %. `RAG_MIN_SCORE` = **0.25** (punto medio entre 0.1886, máximo fuera de dominio, y 0.3129, chunk útil más bajo); ningún secundario útil perdido; `retrieval` dos veces con archivos idénticos. Dentro de `api`: `min_score 0.25` y la pregunta del tiempo con «0 chunks recuperados».
  - Comportamiento: gpt-6-luna 24/24 en dos rondas; deepseek-v4-flash 20/24 y 17/24 (6 respuestas vacías en 48, un descuento por volumen inventado, nóminas negadas). Se mantiene gpt-6-luna. DeepSeek pasado solo en la ejecución (hash del `.env` sin cambios).
  - Tests: `test_rag.py` «65 passed» (`-W error`); 5 de 5 mutantes de `knowledge_eval.py` fallan.
  - **Validación (salidas reales):** `services/api` unittest «Ran 760 tests … OK» y pytest «963 passed»; `data/process` «Ran 43 tests … OK»; `data/pipelines` «Ran 91 tests … OK (skipped=5)»; `tests/pipelines` «65 passed» (venv de `services/api`), «12 passed» (`data/pipelines`) y «112 passed» (raíz); `docker compose config --quiet`; servicios `healthy` y `/health` por `api:8000` y `localhost:3001/backend`.
  - Docker Desktop se reinició durante la fase (`api`, `ui` y `flower` salieron con 255); el usuario levantó el stack de nuevo.
- **Fase 6 (endpoint `POST /knowledge/query`, 2026-12-11; modo desatendido):**
  - **Medición del timeout:** las recuperaciones de ~61 s de la Fase 5 eran el 429 con `Retry-After: 60` del gateway (primer 429 en la llamada 41, a los 12,6 s), que el SDK esperaba antes de reintentar; no timeouts. Antes (30 s, 2 reintentos, 96 embeddings): máximo 60,81 s. Después (cliente interactivo sin reintentos; conexión 2 s, embedding 4 s, Qdrant 3 s, generación 12 s; peor caso ≈ 23 s): 24 `retrieve()` con máximo 2,026 s, un 429 falla en 0,113 s, embeddings colgados en 5,47 s y generación colgada en 13,54 s. Los scripts por lotes conservan 2 reintentos (`use_batch_retries()`).
  - `knowledge_eval.py retrieval` tras el cambio: Recall@3 100 % sin y con umbral y `data/eval/` sin cambios (idéntico a `bbdb40e`).
  - `services/api/app/modules/knowledge/` (`schemas.py`, `service.py`, `router.py`), `KnowledgeUnavailableError` y `log_knowledge_failure` en `core/errors.py`, router en `main.py` con token, paquete en `pyproject.toml`, SPECS Parte K (§59–§62). Handler `def`; cinco 503 `knowledge_*` en español sin detalles; `knowledge_rag.failure_reason()`.
  - **Docker** (por `localhost:3001/backend`): 200 en 3,93 s con «¿Cuánto cuesta un programa de formación de 8 semanas?», 401 sin token, 422 con body vacío y con pregunta en blanco, 503 `knowledge_unavailable` en 8,50 s con `qdrant` parado (`/health` 200 a la vez; 4,03 s son el DNS de Docker) y `qdrant` arrancado justo después, todo `healthy`. Usuario de prueba `rag-check-…@example.com` en la TinyDB local del stack (no borrado).
  - **Validación (salidas reales):** `services/api` unittest «Ran 781 tests … OK» y pytest «984 passed, 8274 subtests passed»; `tests/pipelines/test_rag.py` «74 passed» (`-W error`); `data/process` «Ran 43 tests … OK»; `data/pipelines` «Ran 91 tests … OK (skipped=5)»; `docker compose config --quiet`. Sin cambios en Docker ni Compose. `test_pipeline.py` y los del modelo de ventas no se volvieron a pasar: no tocan nada de esta fase.
  - Decisiones tomadas sin consultar (también en `docs/rag/analysis.md` §7): los valores de tiempo, 500 caracteres y `extra="forbid"`, cinco códigos de 503 con `Retry-After: 60`, mensajes en español, un fallo inesperado como 503, la importación diferida y la prueba HTTP en lugar de pulsar en `/docs`.
- **Fase 7 (UI `/knowledge` en `uis/backoffice`, 2026-12-11; modo desatendido):** séptima pieza del backoffice (BRIEFING §7). Capas vista → `hooks/use-knowledge-query.ts` → `services/knowledge.service.ts` → `lib/api-client.ts`; timeout de 30 s, contador de segundos, nota desde 8 s y «Cancelar»; respuesta en texto plano; errores por `code` con «Reintentar». En el navegador: redirección sin sesión, respuesta real con «Fuentes:», error con `qdrant` parado (arrancado justo después), más de 500 caracteres bloqueado, 375 px sin scroll y cancelación. Validación: `tsc` y `lint` limpios, `build` con `/knowledge`, `node:test` «pass 701», Jest «288 passed». Sin tema oscuro (el backoffice no tiene ninguno; decisión sin consultar en `docs/rag/analysis.md` §7).
- **Fase 8 (documentación, 2026-12-11):** `docs/rag/rag-design.md` (+ `.es.md`): proceso con Mermaid, chunking con la tabla real (13 chunks, de 180 a 458 caracteres), embeddings (IDs, 1024, coseno; Qdrant normaliza al guardar: norma 5,37 del vector crudo frente a 1,0 guardada), idempotencia, prompt, eval con la comparación de modelos, límites y reutilización desde LangGraph. `docs/rag/review.md` (+ `.es.md`): guía paso a paso con comandos y la tabla de criterios del ticket. Completado en el navegador lo que faltaba de la Fase 7: pregunta fuera de dominio y sesión caducada.
- **Fase 9 (autoauditoría, 2026-12-11):** `setup()` desde cero dos veces (13 chunks, 13 puntos). Validación: `test_rag` «74 passed», `data/process` 43 OK, `data/pipelines` 91 OK (5 omitidos), `test_pipeline.py` 12, previsión 112, `services/api` unittest 781 OK y pytest «984 passed», `services/job_runner` 191 OK (57 omitidos: integración), backoffice `tsc`/`lint`/`build` limpios, `node:test` «pass 701» y Jest «288 passed», `docker compose config --quiet` y `up -d --build` con todo `healthy`. Las cuatro preguntas del informe por el endpoint: 200 con solo `answer`. Sin secretos ni dependencias fuera de las autorizadas.
- **Revisión del usuario (2026-12-11):** auditoría de las Fases 6–9 aprobada. Proveedor confirmado: el gateway de 4Geeks para alumnos de AI Engineering (`https://llm.4geeks.ai`), con los IDs del panel de alumno; `docs/rag/rag-design.md` §3 lo recoge y deja de figurar como no verificado. El borrador de la PR usa URLs absolutas de la rama.

- **Fase 4 (tests, 2026-12-11):** los 12 casos de la lista ya los cubrían los tests de las Fases 2 y 3; no se añade ninguno. Tabla caso → test en `docs/rag/analysis.md` §7. Cada archivo de `tests/pipelines` se recoge solo con su entorno (salidas: «43 tests collected» con `services/api`, «12» con `data/pipelines`, «112» con la raíz; «43 passed», «12 passed», «112 passed»). Prueba previa a la Fase 4, sin commit: las cuatro preguntas del master prompt con el umbral 0.0 (mismos scores que en la Fase 3). Sin push ni PR (los hace el usuario).

- **Fase 3 (consulta, 2026-12-10):**
  - `data/pipelines/knowledge_rag.py`: `retrieve()` (`query_points`, filtro `company = nexova`, dicts con payload + `score`, descarta `score < min_score`), `generate_answer()` (única llamada a `GENERATION_MODEL`, temperatura 0.1 fija, 900 tokens; respuesta vacía o cortada → `GenerationError`) y `query()` = `retrieve()` + `generate_answer()`, con log `nexova.knowledge` (scores y citas, sin textos). Prompt de sistema con las reglas del BRIEFING §1, §4 y §6, texto plano y «Fuentes:»; citas `source_document › section` con los dos títulos largos del SLA acortados (8 palabras + «…»).
  - `RAG_TOP_K` = 5 y `RAG_MIN_SCORE` = 0.0 **provisional** (Fase 5). Prueba manual con Qdrant y el LLM reales: las cuatro preguntas del master prompt y «¿cuánto tarda una búsqueda?»; mejor chunk de las del dominio entre 0.4688 y 0.6675, y 0.1291 la de fuera de dominio. La temperatura no hace determinista al gateway (3 respuestas distintas de 3 con 0.1 y con 0.0).
  - **Docker:** `COPY --from=pipelines knowledge_index.py knowledge_rag.py /pipelines/` y los dos bind mounts; `test_reporting_architecture.py` lo fija. `QDRANT_URL` en el `.env` desde el 2026-12-10: presente en `api` y ausente en `ui`, `worker`, `flower` y `qdrant` (solo nombres); `query()` dentro de `api` sin pasar la variable a mano.
  - **Tests:** `tests/pipelines/test_rag.py` pasa a 43 (salida: «43 passed», `-W error`); 5 de 5 mutantes de `knowledge_rag.py` fallan.
  - **Regla de cifras por caso (commit aparte, a petición del usuario):** el prompt lleva como regla 2 «di a qué caso corresponde cada cifra y no combines cifras de fragmentos distintos en una sola», porque las respuestas a «¿cuánto tarda una búsqueda?» mezclaban los plazos por perfil con el «6 a 8 semanas» de `service-lines`. El test de reglas la exige (sin ella: «1 failed, 42 passed»; con ella: «43 passed»). Tres llamadas reales: las tres separan 8/6/5 semanas por perfil del rango de la línea de servicio y dicen que son promedios.
  - **Validación (salidas reales):** `services/api` unittest «Ran 760 tests … OK» y pytest «963 passed»; `data/process` «Ran 43 tests … OK»; `data/pipelines` «Ran 91 tests … OK (skipped=5)»; `test_pipeline.py` «12 passed»; `docker compose config --quiet`, servicios `healthy` y `/health` por `api:8000` y por `localhost:3001/backend`.

- **Fase 2 (indexación):**
  - `data/process/knowledge_chunking.py`: chunking puro por unidad semántica (los documentos solo tienen el `#`), `section` = título `#` › título literal. **13 chunks** (3 + 3 + 3 + 4). La entrada y el cierre de `service-lines` van en cada ítem (cambio sobre el §3 del análisis, en su §7). 21 tests `unittest` en `data/process/tests/test_knowledge_chunking.py` (salida: «Ran 21 tests»); 4 de 5 mutantes fallan y el quinto llevó a quitar un tipo de bloque redundante.
  - `data/pipelines/knowledge_index.py`: `llm_settings()` (falla si falta una variable o si los dos modelos coinciden), `embed()`, lectura del corpus, IDs `uuid5`, `recreate_collection()` (coseno, dimensión de los vectores reales) y `setup()`, que calcula todos los embeddings antes de tocar Qdrant. SDK y `knowledge_chunking` importados de forma diferida.
  - **`setup()` real, dos veces:** 13 chunks las dos (3/3/3/4), dimensión 1024; en Qdrant, 13 puntos, coseno, IDs deterministas y el payload del BRIEFING.
  - **Imagen y Compose:** `COPY --from=pipelines knowledge_index.py /pipelines/` y su bind mount en `api`; `test_reporting_architecture.py` acepta exactamente esas líneas. Dentro de `api`: `embed()` → 1024 y 13 puntos en `qdrant:6333`; `knowledge_chunking` no entra. `data/.dockerignore` excluye `knowledge_*` de `nexova-pipeline` (verificado construyendo la imagen).
  - **Tests:** `tests/pipelines/test_rag.py` (21, sin red, Qdrant ni LLM; 3 de 3 mutantes fallan) con la puerta `HAS_RAG_ENV` en `conftest.py`; fila RAG en `AGENTS.md`. READMEs de `data/process` y `data/pipelines` (`.md` + `.es.md`) y análisis §3.1 y §7.
  - **Validación:** `data/process` 43 OK (21 de chunking + 22 de `weekly_performance`); `test_rag.py` 21 passed (`-W error`); `services/api` unittest 760 OK y pytest 963 passed; `data/pipelines` 91 OK (5 omitidos) — la primera pasada dio 6 errores por el Control de aplicaciones (DLL de SQLAlchemy `_util_cy`/`_cache_key_cy`), ajenos a la rama; `test_pipeline.py` 12 passed; entorno de la raíz 112 passed; `docker compose config --quiet` (también con perfiles) y `up -d --build` con todo `healthy`.

- **Comprobaciones del proveedor (commit aparte, sin código):**
  - `LLM_BASE_URL` sirve tal cual con el SDK de `openai` (el gateway, LiteLLM, atiende con y sin `/v1`).
  - `EMBEDDING_MODEL` = `…/perplexity/pplx-embed-v1-0.6b`: **dimensión 1024**. `GENERATION_MODEL` = `…/openai/gpt-6-luna`: chat real OK (≈ 0,56 s). Distintos entre sí.
  - Modelos de la lista del gateway que no funcionan: `mimo-v2.5` (404/429) y `glm-5.3-flash` (400/403). El `.env` tuvo mimo como `GENERATION_MODEL` hasta que el usuario lo corrigió. Un error del LLM llega como excepción del SDK: `query()` la propagará y el endpoint dará 503 (Fase 6).
  - Tras recrear `api`: las cuatro variables del LLM presentes en `api` y ausentes en `ui`, `worker`, `flower` y `qdrant` (solo nombres). Embeddings y chat reales también desde dentro de `api`.
  - **Pendiente para la Fase 6:** `QDRANT_URL=http://qdrant:6333` en el `.env` (hoy ausente); `RAG_TOP_K` (5 por defecto) y `RAG_MIN_SCORE` (Fase 5).
  - **Fase 5 (petición del usuario):** repetir las comprobaciones de comportamiento con `deepseek-v4-flash` como segundo modelo de generación, sin tocar el `.env`, y recomendar cuál dejar.

- **Fase 1:**
  - **Corpus:** `docs/company-knowledge-base/` con los cuatro `.es.md` del syllabus (commit `48e21bb`; mismos blob SHA) y su README (`.md` + `.es.md`).
  - **Qdrant en Compose:** servicio `qdrant` (`qdrant/qdrant:v1.20.3-unprivileged` fijada por digest, uid 1000, volumen `qdrant-data`, solo `127.0.0.1:6333`, `QDRANT__TELEMETRY_DISABLED`). El healthcheck pide `GET /readyz` con el `/dev/tcp` de bash, porque la imagen no trae `curl`, `wget` ni `nc`.
  - **Dependencias:** `openai>=3.66,<3.67` y `qdrant-client>=1.20,<1.21` en `services/api` (`uv add --no-sync`; 15 paquetes nuevos), con `requirements*.txt` regenerados.
  - **`.env.example`:** variables del RAG comentadas y sin valores.
  - **Tests:** `tests/test_knowledge_architecture.py` (11 tests, comprobados con 4 mutantes). `test_requirements_lock.py` admite un paquete del grupo `dev` si lo exige el cierre de producción de `uv.lock` (caso `httpx`, que necesita `qdrant-client`).
  - **Docs:** `AGENTS.md` (bloque Docker) y `docs/local-development.md` con Qdrant; análisis §2, §4 y §7 actualizados.
- **Verificado en la Fase 1:**
  - Suite de `services/api`: unittest 760 OK y pytest 963 passed.
  - `docker compose config --quiet` sale con 0 (también con los perfiles).
  - Qdrant `healthy`. `get_collections` responde desde el venv del host (`127.0.0.1:6333`) y desde el contenedor de la API (`qdrant:6333`).
  - Variables del RAG ausentes en `ui`, `worker`, `flower` y `qdrant` (solo nombres); `ui` con solo su lista blanca.
  - **Stack completo** (tras reactivar el usuario Supabase): `docker compose up -d --build` sale con 0; `api`, `redis`, `worker`, `flower` y `qdrant` `healthy` y `ui` en marcha; `/health` → `{"status":"ok"}` por `api:8000` desde `ui` y por `localhost:3001/backend`.
  - Tres pasadas más de unittest: 760 OK cada una.
  - `uv run --env-file` no sobrescribe una variable de la terminal.
- **Incidencias de entorno (ajenas a la rama):**
  - Supabase pausado: «tenant/user not found» en el pooler hasta que el usuario restauró el proyecto (mismo ref y región).
  - El error de la primera pasada de unittest (712 tests, 1 error) fue `tests.test_telemetry_analysis` sin importarse: el Control de aplicaciones bloqueó `pandas\_libs\writers.cp314-win_amd64.pyd` a las 22:05:31 (registro CodeIntegrity, 3077/3033). Lo explica el cuadre 760 − 49 + 1 = 712.
  - **Riesgo:** el mismo registro muestra un bloqueo de `google\_upb\_message.pyd` (`protobuf`, transitiva nueva de `qdrant-client`) en su primera carga; después carga `upb` 3 de 3 veces.
- ~~**Sin verificar:** la presencia de las variables del RAG en `api`, porque aún no están en el `.env` (llegan por su `env_file`, como `JWT_SECRET_KEY`).~~ *Verificado en las comprobaciones del proveedor (arriba).*
- **Decisión B revisada por el usuario:** `data/process/knowledge_chunking.py` (chunking puro), `data/pipelines/knowledge_index.py` y `data/pipelines/knowledge_rag.py`. Las líneas de `data/` en la imagen y en Compose entran con cada módulo (Fases 2 y 3).

- **Qué se versiona:** el BRIEFING del hito, `docs/training-rag/milestone-7-rag-knowledge-base.md` (asistente de ventas para los SDRs y account managers de Marcos Ibáñez), y el análisis `docs/rag/analysis.md` + `analysis.es.md`. El ticket (`contexts/hito7/milestone-7-ticket.md`) sigue solo en local.
- **Hallazgos verificados:**
  - Los cuatro documentos fuente del syllabus (commit `48e21bb`) miden de 0,9 a 1,3 KB y solo tienen el encabezado `#`. La `section` se tomará del título literal de cada unidad (etiqueta, ítem numerado u objeción), con unos 13 chunks previstos.
  - `qdrant-client` y `openai` tienen wheels para Python 3.14.
  - `test_reporting_architecture.py` fija exactamente lo que entra de `data/` en la imagen y en Compose, y `test_architecture.py` solo deja registrar en el log a `core/errors|timing|telemetry.py`: los dos condicionan la Fase 1 y la Fase 6.
- **Decisiones del usuario (2026-12-09):** el proveedor es compatible con OpenAI. Las variables de la URL base y de la clave se llamarán `LLM_BASE_URL` y `LLM_API_KEY`.
- ~~**Adaptación propuesta (B):** `knowledge_index.py` en `data/process` importa los SDK dentro de las funciones que los usan.~~ *Superada el mismo día por la decisión B revisada (arriba).*
- **`techContext.md`:** recoge la infraestructura de la Fase 1 (dependencias y Qdrant). `projectbrief.md` se actualiza cuando la pieza de Ventas esté entregada.

---

## 2026-12-06 — Evaluación técnica del modelo de predicción de ventas

**Estado: hecho en la rama `feature/regression-model-eval`, con push y CI en verde; PR a `main` abierta el 2026-12-06, tras el OK del usuario a su título y descripción.** Solo con train (2018-01..2023-12; el test no se lee) y sin cambiar nada del modelo congelado en `43647cf`. Reporte en `data/eval/evaluation_report.md`.

- **Commits:**
  - `f7864e1`: método y criterios (secciones 9–11), antes de calcular nada;
  - `0e656b4`: `data/forecasting/sales_forecast_evaluation.py` y 49 tests, primero en rojo y comprobados con mutantes (folds barajados, ventana sin `shift(1)`, scaler global, curva con las filas más antiguas);
  - `44a5bb1`: CI en `.github/workflows/sales-forecast-tests.yml`, con la excepción a `infra/` en `.agents/rules/monorepo-structure.md`;
  - `f341075`: `scripts/diagnose_sales_forecast.py`, `fit_diagnosis.json` y `learning_curve.png`, reproducibles byte a byte;
  - `e4ad6ff`: prueba de la acción, en versión circular y cruzada;
  - el cierre: respuestas, documentación y este banco de memoria.
- **Diagnóstico:** overfitting leve de varianza, concentrado en entrenamientos cortos.
  - Con 48–60 meses, el train está en el suelo de ruido y la validación dentro del 20 % del suelo, en la frontera de bien ajustado.
  - La regla literal da overfitting por un 1,3 % y depende del fold 1 (12 filas).
- **Estabilidad:** RMSE de validación de 0,0449 ± 0,0045 con los folds 2–5 y de 0,0509 ± 0,0140 con los 5. Las semillas lo mueven ± 0,0002.
- **Acción:** quitar H no mejora en ninguna versión, y el modelo no se cambia. La curva se aplana a partir de 24 meses; se recomienda un mínimo prudente de 36 meses de historia para entrenar o reentrenar.
- **Decisiones posteriores a ver los números:** el usuario las tomó después de ver los resultados y van fechadas en la sección 13 del reporte (etiqueta global, etiquetas por fold, versión cruzada de la acción y precisión por tamaño). Las secciones 9 y 10 no se cambiaron.
- **Hipótesis para un ticket futuro (sin probar):** el sesgo cambia de signo con la fase de la alternancia anual en 5 de 5 folds.
- **Tests:** 112 con `-W error` (53 + 59), en local y en Linux.
- **CI:** los runs 47661342288, 47664037601 (lanzado a mano, porque el filtro de rutas no cubre `scripts/` ni `data/eval/`) y 47665298659, más el del cierre.
- **Sin cambios de negocio:** `projectbrief.md` no se toca.

---

## 2026-12-02 — Modelo de predicción de ventas: modelo, evaluación del test, gráfico y documentación

**Estado: hecho en la rama `feature/sales-forecast-model` (7 commits sobre `ecf71a5`); integrado en `main` con la PR #41, merge `499ccdb`, 2026-12-02.** *Corregido el 2026-12-06: antes decía «sin push ni PR (la PR es el paso siguiente, con el OK del usuario)».* Estudio de viabilidad para Finanzas (briefing en `docs/sales-forecasting/briefing.md`); análisis completo en `docs/sales-forecasting/analysis.md`.

- **Entorno:** proyecto uv virtual en la raíz (`pyproject.toml` + `uv.lock`: pandas, numpy, scikit-learn, matplotlib; pytest solo de desarrollo; autorizadas el 2026-12-01, XGBoost no). No cambia los locks de `data/pipelines` ni de `services/api`.
- **Código:** `data/forecasting/sales_forecasting.py` (carga y validación con política de nulos por columna, split 96/24 meses, target `log(y_t/y_{t-12})`, features causales, predicción recursiva, backtest, banda, referencias y métricas, todo puro); capas finas `scripts/train_sales_forecast.py`, `scripts/evaluate_sales_forecast.py` y `scripts/plot_sales_forecast.py`; salidas versionadas en `data/eval/sales_forecasting/` (`predictions.csv`, `training_summary.json`, `metrics.json`, `forecast_test.png`; sin `.joblib`).
- **Congelación:** rejilla, features, target y banda fijados en `43647cf` antes de evaluar el test (la rejilla se amplió antes porque el primer óptimo, `max_depth=3`, estaba en el extremo; óptimo final `max_depth=2`). La evaluación (`f3921c9`) no reentrena y se niega si `predictions.csv` no es el congelado.
- **Resultado (test 2024-01..2025-12, recursivo a 24 meses):** MAE 32.645 USD/mes, MAPE 3,45 %, RMSE 4,08 % de la media, R² («K2», suposición) 0,794, Gini 0,886; banda oficial 21 de 24 meses. Gana a «2023 × crecimiento medio de train» en 7 de 8 métricas y pierde en el sesgo absoluto; ventaja pequeña y no contrastada estadísticamente (sin Diebold-Mariano, decisión del usuario). PSI de `z` 0,356, percentil 32 de la referencia sin cambio; PSI por línea de negocio no calculable (solo `consolidated`).
- **Tests:** `tests/pipelines/test_sales_forecast.py`, 53 con `-W error` (split 8/2, ausencia de fuga con mutantes, recursión, banda, métricas a mano). `tests/pipelines/conftest.py` deja fuera de la recogida el archivo cuyo entorno falta.
- **No verificado:** `test_pipeline.py` no se pudo ejecutar desde el commit 5 (Windows App Control bloquea `_whenever` en el venv de `data/pipelines`; Docker no estaba en marcha). Última ejecución en verde, 12 passed, con el árbol de `df36cae`; desde entonces no cambió ni `conftest.py` ni `data/pipelines`.
- **Sin cambios de negocio:** `projectbrief.md` no se toca (estudio de viabilidad, no una herramienta entregada).

---

## 2026-11-25 — README raíz como presentación del proyecto

**Estado: hecho** (cambio del usuario, solo documental; rama `docs/readme-portfolio`).

- El briefing de empresa pasa del `README.md` raíz a `docs/briefing.md` (`git mv`, contenido sin cambios).
- `README.md` (inglés) y `README.es.md` (español) nuevos en la raíz: qué contiene el monorepo, arquitectura, arranque con Docker, tests y forma de trabajo.
- Referencias actualizadas a `docs/briefing.md` en `AGENTS.md` (§1 y paso 3 del flujo de commit), `.agents/rules/nexova-context.md`, la skill `memory-bank-sync`, `memory-bank/projectbrief.md` y `memory-bank/techContext.md`. Las entradas históricas de este archivo y los documentos de análisis ya cerrados no se tocan.

---

## 2026-11-22 — DEV-55, cola de tareas: F1, parada 5 (documentación, Flower, verificación final y limpieza)

**Estado: parada 5 hecha; F1 completa (paradas 1–5) en la rama `feature/async-task-queue`; commit de la parada 5 `4de13de`, en la PR #39 (abierta, etiqueta `async-tasks`).** *Corregido el 2026-11-22: antes decía «sin commit de la parada 5, sin push ni PR hasta el OK del usuario».* Sobre `8678323` (parada 4). Nada contra la demo; el stack normal del usuario no se arrancó.

- **Documentación (A15):**
  - `docs/local-development.md`: variables de `.env` (`REDIS_PASSWORD`, `FLOWER_BASIC_AUTH`, `REDIS_URL`), §3.1 «El worker de la cola de tareas» (arrancar, parar, logs, reiniciar, `task_queue.ping`, Flower, qué pasa sin worker o sin Redis), filas de `redis`/`worker`/`flower` y problemas conocidos;
  - `AGENTS.md` §4: fila `services/task_queue/`, fila Docker con `requirements-flower.txt`, aislamiento de `REDIS_URL` en el bloque «Docker» y bloque «Cola de tareas asíncronas (DEV-55)»;
  - `docs/async-tasks/review.md` (nueva): receta del stack aislado, tabla de criterios con sus evidencias, fragmento del log, lo no verificado, limpieza y pendientes;
  - `docs/telemetry/report-review.md`: nota de que desde DEV-55 el endpoint responde 202.
  - No hay versiones `.es.md` de estos archivos.
- **Flower (stack aislado):** capturas con una tarea SUCCESS y la FAILURE de A13, y su fila en `ops.task_dead_letters` (`attempt` 4, `retries` 3, `retries_exhausted`, sin SQL) en `contexts/dev-55/evidencias/` (sin versionar; el usuario la sube a la PR).
- **Verificación final (evidencias en `contexts/dev-55/evidencias/`):**
  - `services/api`: `unittest` 749 OK y `pytest` 952 passed;
  - `services/task_queue`: 113 OK en la imagen con `TASK_QUEUE_TEST_DATABASE_URL` y `TASK_QUEUE_TEST_REDIS_URL`, 0 omitidos;
  - `services/job_runner`: 191 OK con `JOB_RUNNER_TEST_DATABASE_URL`, 0 omitidos;
  - `uis/backoffice`: `typegen`, `tsc`, `lint`, `build`, `node:test` 675/675 (0 omitidos) y Jest 281/281;
  - `validate_event_schemas.py` OK;
  - Docker: `docker compose config --quiet` OK; en el stack aislado, `api`/`redis`/`worker`/`flower` `healthy`; `ui` solo con `API_INTERNAL_URL`, `NEXT_PUBLIC_*` y `WATCHPACK_POLLING`; `REDIS_URL` ausente en `ui`; ningún secreto de la API en `worker`, `flower` ni `ui`; `redis-server` sin la contraseña en sus argumentos; `docker history` sin secretos; imágenes sin `.env*`, `tests`, `.venv` ni `__pycache__`.
- **Limpieza:** stack aislado `nexova-dev55` (contenedores, red y volúmenes), Postgres y Redis efímeros.
- **Pendiente:**
  - migrar `ops.task_dead_letters` en la demo (`python -m task_queue.migrate --allow-demo`), **solo con la confirmación del usuario**; hasta entonces, un fallo definitivo queda solo en el log (`status=dead_letter_not_stored`);
  - `scripts/seed_volume.py inventory` roto desde que `unit_cost` es obligatorio (H14), en una tarea aparte;
  - el error intermitente de `unittest` de `services/api` visto en una parada anterior no se ha reproducido (749 OK en todas las corridas posteriores);
  - ~~push, PR y etiqueta `async-tasks`, con el OK del usuario.~~ *Corregido el 2026-11-22: hecho, PR #39 (abierta, etiqueta `async-tasks`).*

---

## 2026-11-22 — DEV-55, cola de tareas: F1, parada 4 (frontend `/telemetry`), más el análisis de los picos del 202

**Estado: parada 4 hecha, verificada en el navegador contra el stack aislado `nexova-dev55` y aprobada por el usuario (2026-11-22); commit `8678323`, en la PR #39 (abierta, etiqueta `async-tasks`).** *Corregido el 2026-11-22: antes decía «commit local sin push».* Rama `feature/async-task-queue`, sobre `fc84b59` (parada 3). Nada contra la demo.

- **Picos del 202 (petición del usuario):**
  - **«4,8 s»:** era la primera petición de aplicación del proceso en el segundo reinicio, con la máquina lenta (en `sondeo-exito.txt`). Ahora está anotado en `mediciones-202.txt`.
  - **Máximo de 295 ms:** no se reproduce. Con instrumentación temporal (fuera del repo), el único pico es una pausa del GC de generación 2 (59 ms); TinyDB y Redis nunca pasan de 15 ms. Mitigación posible sin aplicar: `gc.freeze()`.
  - **Calentamiento en el lifespan:** se implementó y se midió: la primera petición tras recrear la API tardó 100, 60 y 71 ms con calentamiento y 71, 91 y 59 ms sin él (dentro del ruido). La ráfaga de 200 dio un p95 de 10,3 ms. **Retirado con sus 5 tests por decisión del usuario (2026-11-22):** no se mantiene código sin efecto medible. `gc.freeze()` también se descarta, sin aplicarlo.
  - **A13 repetido:** sin SQL ni parámetros en el log, el result backend ni Flower.
- **Frontend (`uis/backoffice` → `/telemetry`, A16):**
  - servicio con encolado (202) y lectura de la tarea; el sondeo y la cancelación en la sesión del hook; vista con «En cola», «Calculando», resultado y error con «Reintentar»;
  - textos de error movidos a `lib/telemetry-report-format.ts`; normalizadores nuevos; `CLAUDE.md` del backoffice actualizado;
  - sin dependencias nuevas.
- **Tests que cambian:**
  - `tests/telemetry-report.test.mjs`: los 6 del normalizador del reporte no cambian. Los 8 del servicio pasan a `requestTelemetryReport` (el 200 síncrono ya no es el contrato; el 503 es `queue_unavailable`) y hay 6 nuevos de `getTelemetryReportTask`. Los del reducer pasan a «en cola / calculando / datos / error», más uno de recarga. Los de la sesión pasan a encolar y sondear, con esperas y reloj falsos: tope, `dispose` durante la espera, 404, `failure` y 503;
  - `__tests__/utils/telemetry-report-format.test.ts`: 4 nuevos (textos);
  - ~~en la API, `test_tasks_api.py`: 2 nuevos; en `task_queue`, `test_client.py`: 3 nuevos (calentamiento)~~ (*corregido el 2026-11-22: retirados con el calentamiento*).
- **Verificado:**
  - backoffice: `next typegen`, `tsc`, `lint`, `build`, `node:test` 675/675 y Jest 281/281;
  - navegador (Edge headless por CDP, capturas y registro en `contexts/dev-55/evidencias/`):
    - «En cola» → «Calculando» → resultado;
    - fallo real A13;
    - 503 al encolar y «Reintentar» tras el 503;
    - 404 de una tarea caducada;
    - API parada en pleno sondeo;
    - 0 sondeos tras salir (recargando y navegando dentro de la app);
    - 375 px sin scroll horizontal.
  - No verificado en el navegador: el tope de 10 min (test con reloj falso).
- **Otros cambios:**
  - `redis` con `restart: unless-stopped`: tras un reinicio de Docker el worker volvía solo y quedaba `unhealthy`;
  - se volvió a migrar `ops` en el efímero (la suite de integración lo deja borrado).
- ~~**Pendiente para la parada 5:** documentación, la captura de Flower y la limpieza del stack aislado y de los efímeros~~ (*corregido el 2026-11-22: hecho en la parada 5*). El stack normal del usuario sigue parado desde el reinicio de Docker; no se ha tocado.

---

## 2026-11-20 — DEV-55, cola de tareas: F1, parada 3 (la operación, el 202 y `/tasks`)

**Estado: parada 3 hecha, verificada contra el stack aislado `nexova-dev55` (Postgres efímero con 500 049 eventos) y aprobada por el usuario (2026-11-22); commit `fc84b59`, en la PR #39 (abierta, etiqueta `async-tasks`).** *Corregido el 2026-11-22: antes decía «commit local `fc84b59` sin push».* Rama `feature/async-task-queue`, sobre `e624074` (parada 2). Nada contra la demo.

- **Código:**
  - `task_queue`:
    - módulos nuevos: `client.py` (productor), `metadata.py` (A10), `names.py`, `factory.py`, `reports.py` (la tarea) y `memory.py` (dobles para tests);
    - `tasks.telemetry_report(start, end)`;
    - cierre de metadatos al terminar, en `base.py`;
    - `errors.root_error` (desenvuelve el `DatabaseError` de Pandas).
  - API:
    - `app/modules/tasks/` (`GET /tasks/{task_id}`, esquemas y dependencia);
    - `GET /telemetry/report` → 202;
    - `REDIS_URL` opcional en `Settings`;
    - errores `task_queue_unavailable` y `task_not_found`;
    - la caché `telemetry_report` se retira.
  - Compose: la API monta `task_queue` y `job_runner`; el worker monta `services/telemetry` y `services/api/app`.
- **A10 (elegido):** 7 días de TTL de seguridad mientras la tarea está en cola o en curso, y 3600 s (los del resultado) al terminar. Comprobado: 604 763 s en cola con el worker parado y 3587 s tras terminar.
- **Tests que cambian:**
  - `test_telemetry_report.py` se adapta al 202, y ninguno se borra sin sustituto: el resultado se lee de `/tasks`, las 7 de caché pasan a deduplicación, «un fallo no se cachea» pasa a «una tarea fallida no se reutiliza» y «un 422 no deja caché» pasa a «un 422 no crea tarea»;
  - `test_serialization.py` pasa de 37 a 38 endpoints;
  - en `task_queue`, `test_reliable_task.py` intercepta el cierre de metadatos y se separa en una base común.
- **Tests nuevos:** `test_tasks_api.py`; en `task_queue`, `test_client.py` y `test_reports.py`, más los tests de regresión del envoltorio de Pandas.
- **Verificado:**
  - `task_queue`: 113 OK y 0 omitidos en la imagen, con integración;
  - `services/api`: `unittest -v` 749 OK dos veces, **sin el error intermitente** (`contexts/dev-55/evidencias/api-unittest-v.txt`); `pytest` 952 passed; el test de planificadores de `job_runner` pasa sin cambios;
  - en el stack aislado:
    - el 202 con p95 de 32,9 ms (cliente) y 30,0 ms (`api.timing`) en una ráfaga de 50, con dos reportes en curso;
    - los ciclos `pending → started → success` y `pending → started → failure` (A13), este con 4 ejecuciones, esperas de 2,19, 5,12 y 9,35 s y la fila en la DLQ;
    - 404 para un id ajeno, inventado o mal formado;
    - 503 con Redis parado (~4 s, el DNS de Docker);
    - `LRANGE` con solo `start` y `end` (1 117 bytes);
    - Redis reiniciado con AOF: la cola se conserva (5 → 5);
    - `docker compose stop api` con 5 en cola: el worker los termina todos;
    - `kill -9` de un hijo: `WorkerLostError`, el mensaje se reentrega y la tarea acaba en `success`.
  - Evidencias en `contexts/dev-55/evidencias/` (ignorada).
- **Hallazgos y arreglos de esta parada:**
  1. `pandas.read_sql` envuelve el `OperationalError`: no se reintentaba y la SQL llegaba a la DLQ del efímero. Arreglado con `root_error`.
  2. Celery cargaba módulos perezosos en el primer 202: ahora se cargan al crear el cliente, sin red.
  3. La API del stack normal del usuario quedó `unhealthy` un rato (su `--reload` cargó `app/` nuevo sin `task_queue.client`). Arreglado montando `task_queue` y `job_runner` en la API y con `docker compose up -d --build`; vuelve a estar `healthy`.
- **Pendiente:**
  - **`/telemetry` del backoffice espera aún el 200 síncrono:** lo adapta la parada 4 (A16). Mientras tanto, abrirlo en el stack normal encola un reporte que el worker calcula contra la demo (solo `SELECT`, como hacía la API);
  - documentación de telemetría (`docs/telemetry/report-*`), `AGENTS.md` §4 y `docs/local-development.md` en la parada 5;
  - el stack aislado `nexova-dev55` y los efímeros siguen en marcha para la parada 4.

---

## 2026-11-20 — DEV-55, cola de tareas: F1, parada 2 (reintentos, DLQ y migración)

**Estado: parada 2 hecha, verificada contra un Postgres y un Redis efímeros y aprobada por el usuario (2026-11-20); commit `e624074`, en la PR #39 (abierta, etiqueta `async-tasks`).** *Corregido el 2026-11-22: antes decía «commit local `e624074` sin push».* Rama `feature/async-task-queue`, sobre el commit de la parada 1 `d9e585b`. Ninguna migración ni escritura en la demo.

- **Venv del host de `services/api`:** actualizado con `uv pip install --require-hashes -r services/api/requirements.txt` (nunca `uv sync`): celery 5.7.0, kombu, redis 8.1.0 y dateutil 2.9.0.post0. El Control de aplicaciones no lo bloqueó. Con ese venv: `pytest` 927 passed; `unittest` dio 724 con **1 error en la primera ejecución, no reproducido en las dos siguientes (OK)**. Solo se guardó la línea final, así que no se sabe qué test fue.
- **Código (`services/task_queue/`):**
  - `base.py` (`ReliableTask` como `task_cls`, más `DeadLetterRequest` para el límite duro);
  - `retries.py`, `dead_letters.py`, `migrate.py`, `redaction.py`, `database.py`, `logs.py` y `errors.py`;
  - en `config.py`, las constantes de A8/A9.
- **Infraestructura:**
  - `services/Dockerfile` copia `job_runner/` y añade `/app/api` al `PYTHONPATH`. Sin esto, el worker no arrancaba (`ModuleNotFoundError: job_runner`), porque Celery solo pone el directorio actual en `sys.path` al importar la app;
  - en `docker-compose.yml`, el `worker` recibe `DATABASE_URL` (la demo) y monta `job_runner` en solo lectura, y Flower también lo monta;
  - en `.env.example`, la nota de la `DATABASE_URL` del worker.
- **Tests nuevos** (`services/task_queue/tests/`): `test_retries`, `test_redaction`, `test_dead_letters`, `test_reliable_task`, `test_migrate`, `test_postgres_integration` y `test_worker_integration`, más `support.py` e `integration_app.py` (solo tests; no entran en la imagen). **Ningún test existente cambia**: los de `/telemetry/report` y los de `job_runner` no se han tocado.
- **Verificado (efímeros `nexova-dev55-pg` y `nexova-dev55-redis` en la misma red, sin puertos):**
  - `task_queue` **83 OK, 0 omitidos**, en la imagen y con las dos variables de integración;
  - S3 leído en la Celery instalada; backoff medido en el log de un worker real: 3,24, 5,37 y 8,52 s frente a mínimos de 2, 4 y 8;
  - DLQ con `attempt=4`, `retries=3`, `max_retries=3`; `non_retryable`, `time_limit` blando y duro;
  - tabla sin migrar → `dead_letter_not_stored cause=ProgrammingError`;
  - las dos migraciones en los dos órdenes, también con las CLI;
  - el `worker` de Compose con un override no versionado apuntando al efímero: tabla sin migrar → log, migración, registro guardado y base caída → `cause=OperationalError`; después, el stack normal reconstruido y el ping `SUCCESS`;
  - regresiones: `test_reporting_architecture` + `test_requirements_lock` 20 OK, y `job_runner` (`test_architecture` 8 y `test_migrate` 13) OK sin cambios en su código.
- **Para la parada 3 (decidido por el usuario):** la API encola a través de una función de `task_queue` (p. ej. `task_queue.client`), sin `celery` en `services/api/app`. El test de planificadores de `job_runner` no se modifica.
- **Limpieza pendiente al cerrar la parada 3:** `nexova-dev55-pg` y `nexova-dev55-redis` siguen en marcha (sin puertos ni datos de la demo), para reutilizarlos.

---

## 2026-11-20 — DEV-55, cola de tareas: F1, parada 1 (Redis, worker y Flower con una tarea trivial)

**Estado: parada 1 hecha, verificada y aprobada por el usuario (2026-11-20); commit `d9e585b`, en la PR #39 (abierta, etiqueta `async-tasks`).** *Corregido el 2026-11-22: antes decía «commit local sin push».* Rama `feature/async-task-queue`, sobre el commit de F0 `dd2f82b`.

- **Dependencias (A14):**
  - `celery[redis]>=5.7,<5.8` y `redis>=6.4,<9` en `services/api`, y `flower>=2.2,<2.3` en el grupo `flower`, con `uv lock` (nunca `uv sync`);
  - `requirements.txt` regenerado y `requirements-flower.txt` nuevo, los dos con hashes;
  - **python-dateutil 4.0.0 → 2.9.0.post0**, porque celery 5.7.0 fija `==2.9.0.post0` y ninguna 5.7.x estable acepta la 4. Lo aceptó el usuario, con las comprobaciones en `analysis.md` A14: nada nuestro importa dateutil, no cambia ningún otro paquete y la suite pasa con la 2.9.
- **Código:** `services/task_queue/` (`config.py` con `REDIS_URL` y A7, `celery_app.py`, `tasks.py` con `task_queue.ping`), 24 tests y `README.md`/`README.es.md`.
- **Infraestructura:**
  - `services/Dockerfile` con targets `runtime`, `flower` y `api`, la copia de `task_queue/` y el usuario `nexova`;
  - `docker-compose.yml` con `redis` (digest fijado, `127.0.0.1:6379`, contraseña, AOF, 128 MB `noeviction`), `worker` y `flower` (`127.0.0.1:5555`, autenticación básica), por defecto, y `api` → `redis` `healthy`;
  - `.env.example` con `REDIS_PASSWORD`, `REDIS_URL` y `FLOWER_BASIC_AUTH`. **En el `.env` del usuario se añadieron esas tres claves** con valores aleatorios (al final del archivo, sin tocar las demás).
- **Tests adaptados:** `services/api/tests/test_requirements_lock.py`. Los 6 tests de siempre no cambian (solo `read_requirements` acepta una ruta y la comprobación de hashes pasa a una función compartida); hay 5 nuevos para `requirements-flower.txt`.
- **Verificado:**
  - `docker compose config --quiet`; `up -d --build` con salida 0 y los cinco servicios en marcha (`api`, `redis`, `worker` y `flower` `healthy`);
  - el worker conectado a `redis://:**@redis:6379/0`, sin avisos; `celery call task_queue.ping` → `SUCCESS` en el backend, en el log y en Flower (401 sin credenciales);
  - aislamiento: `REDIS_URL` en `api`, `worker` y `flower` y no en `ui`; ningún secreto de la API en `worker`, `flower` ni `ui`; worker y Flower como `nexova`; Redis con `NOAUTH`, `noeviction`, 128 MB y AOF, y la contraseña fuera de los argumentos del proceso;
  - imágenes sin `.env`, tests, `.venv`, `data/` ni `__pycache__`, y sin secretos en `docker history`;
  - suites en la imagen: `task_queue` 24 OK; `services/api` con dateutil 2.9 `unittest` 724 OK y `pytest` 927 passed.
- **Pendiente:**
  - ~~el venv del host de `services/api` no tiene Celery~~ (*corregido el 2026-11-20: actualizado en la parada 2, ver la entrada de arriba*);
  - las filas de `AGENTS.md` §4 y `docs/local-development.md` van en la parada 5;
  - en la parada 3, `services/job_runner/tests/test_architecture.py` (`test_the_api_has_no_scheduler_inside_its_process`) prohíbe `celery` en `services/api/app/`.

---

## 2026-11-18 — DEV-55, cola de tareas asíncronas (Redis + Celery): F0, análisis y decisiones

**Estado: F0 hecha; decisiones A1–A16 tomadas por el usuario el 2026-11-20; commit de F0 `dd2f82b`, en la PR #39 (abierta, etiqueta `async-tasks`).** *Corregido el 2026-11-22: antes decía «commit de F0 en la rama (sin push)».* Rama `feature/async-task-queue`, desde `main` en `5be61d3` (PR #38). Ticket #DEV-55, con el enunciado solo local en `contexts/dev-55/ticket-dev-55.md` (ignorado por git, comprobado con `git check-ignore -v`). Sin impacto técnico en `techContext.md`: solo documentación; ni código, ni dependencias, ni `docker-compose.yml`.

- **Entregable:** [`docs/async-tasks/analysis.md`](../docs/async-tasks/analysis.md): hallazgos H1–H16, medición, elección de la operación, decisiones A1–A16, suposiciones S1–S6, plan de F1 en 5 paradas y tabla de criterios.
- **Medido contra un Postgres efímero y una API de medición aislados** (red propia, sin puertos en el host; el stack del usuario y la demo, sin tocar). `GET /telemetry/report` sin caché: 0,24 s con 10 k eventos, 1,7 s con 100 k y 8,3 s con 500 k. Con 4 en paralelo, ~30 s cada uno y picos de 3,2 s en `/auth/me`. `GET /inventory/orders`: 894 ms con 30 k órdenes (8,7 MB). `POST /api/incidents/analyze`: 81 ms con el CSV máximo de 1 MiB. `POST /reporting/pipeline-runs`: 35–84 ms y ya asíncrono con Prefect.
- **Recomendación:** convertir `GET /telemetry/report`, en un paquete `services/task_queue/` (no `services/celery_app.py` suelto) y con la DLQ en `ops.task_dead_letters`.
- **Decisiones (usuario, 2026-11-20; detalle en §5 del análisis):**
  - A1/A2: `GET /telemetry/report` → `202` + `Location`; A3 confirmada; A4 deduplicación por usuario 60 s; A5 paquete `services/task_queue/`;
  - A6: `redis`, `worker` y `flower` por defecto, con digest, `127.0.0.1`, contraseña, AOF, 128 MB `noeviction`, lista blanca y `REDIS_URL` nunca en `ui`; A7 valores recomendados;
  - A8: backoff propio nunca inmediato y `max_retries=3` literal (4 ejecuciones; la DLQ guarda `attempt` y `retries`);
  - A9: `ops.task_dead_letters`, solo registro; migración en la demo solo con confirmación, y hasta entonces el fallo definitivo va al log;
  - A10: propietario o admin, 404 si no, `RETRY` → `started`, y la clave de metadatos no puede caducar con la tarea en cola o en curso (cómo, en la parada 3);
  - A11 `503 task_queue_unavailable`; A12 `job_runner.redact` + filtro en las trazas de Celery; A13 lock + `statement_timeout`; A16 sondeo «En cola»/«Calculando»;
  - A14: autorizadas `celery[redis]>=5.7,<5.8`, `redis` (rango de `kombu` 5.7) y `flower>=2.2,<2.3` en grupo propio; si algo no va con Python 3.14.6, parar y avisar;
  - A15: además `services/task_queue/README.md` y `README.es.md`, y todo archivo con `.es.md` se actualiza en los dos idiomas;
  - la captura de Flower va solo en la PR; los tests del contrato síncrono de `/telemetry/report` (API y backoffice) se adaptan, nunca se borran, y cada parada dice cuáles cambian.
- **Pendiente fuera de este ticket (H14):** `scripts/seed_volume.py inventory` falla desde que `unit_cost` es obligatorio (`InboundOrderCreate`: `ValidationError: unit_cost Field required`). Hay que arreglarlo en una tarea aparte.
- **Limpieza:** se borraron los contenedores, la red y el volumen del efímero. Quedan 19 volúmenes anónimos huérfanos de sesiones anteriores (2026-10-24 a 2026-11-16), sin tocar.

---

## 2026-11-18 — Memory-bank: sincronización tras las PRs #25–#37

**Estado: hecho.** Sin impacto técnico (solo `memory-bank/`; ni código, ni tests, ni `docs/`). Las PRs #25–#27 se revisaron solo para corregir entradas antiguas; el resto de la lista es lo nuevo desde `390d3aa`. `origin/main` está en **`cc9df5b`** (merge de la PR #37, 2026-11-16), verificado con `git fetch` y `git log --merges 390d3aa..origin/main`: nada posterior. Rama `chore/memory-bank-post-dev53`.

- **PRs integradas (verificadas con `git log --merges`, con su merge y fecha):** #25 `feature/perf-audit` (`d987a06`, 2026-10-28); #26 `feature/serialization-audit` (`9f312e1`, 2026-10-30); #27 `feature/caching-optimisation` (`390d3aa`, 2026-11-01); desde `390d3aa`: #28 `docs/telemetry-plan` (`8a23d17`, 2026-11-02); #29 `feature/telemetry-capture` (`8461f34`, 2026-11-03); #30 `feature/telemetry-storage` (`fed0e39`, 2026-11-05); #31 `feature/telemetry-report` (`fc190f5`, 2026-11-06); #32 `fix/not-found-telemetry-once` (`006aa1e`, 2026-11-09); #33 `docs/business-pipeline-design` (`9d8b0df`, 2026-11-09); #34 `feature/business-pipeline` (`ec5cdac`, 2026-11-12); #35 `feature/business-pipeline-subflows` (`f88e3a4`, 2026-11-13); #36 `feature/nightly-telemetry-export` (`5901486`, 2026-11-16); #37 `fix/prefect-ephemeral-startup-timeout` (`cc9df5b`, 2026-11-16).
- **Entradas corregidas** (solo la línea de estado; el resto no se tocó): el fix del timeout de Prefect → PR #37; DEV-53 → PR #36 (ahora son dos commits, no «un solo commit»); Parte 3 (F0, paradas 1–4 y ajustes antes del push) → PR #35; almacenamiento de telemetría F1 → PR #30; captura F1 y F0 → PR #29; plan F0 → PR #28. Cada una lleva la marca «*Corregido el 2026-11-18*». También las anteriores a #28: la auditoría de rendimiento (F0–F1, F2, revisión de F2 y F3, H1 —dos entradas—, H2 y un pendiente de la entrada de H3/H4/R1 que seguía diciendo «borrar la cuenta de prueba, push y PR») → PR #25 (`d987a06`), y la F0 del caching → PR #27 (`390d3aa`). La auditoría de serialización (PR #26) ya estaba correcta.
- **`projectbrief.md`** (con el OK del usuario): dos filas nuevas en la tabla de departamentos, el reporte semanal de desempeño por oficina y programa (fuente: `docs/proyectos-de-data-pipeline-diseno-implementacion-subflows-tests.md` §1–§2) y la telemetría del inventario (fuente: `docs/proyectos-de-telemetria-plan-captura-almacenamiento-reporte.md` §1, sin responsable porque no consta), y la línea de Dirección Ejecutiva pasa a «solo tiene el Reporte Semanal de Desempeño por Oficina y Programa (material de formación); el resto de su informe semanal sigue sin herramienta».
- **`techContext.md`:** nueva actualización del 2026-11-18 en «Estado real en `main`»; la fila y las secciones del plan, captura, almacenamiento, reporte técnico, dashboard `/reporting` y DEV-53 pasan de «rama» a su PR y su merge.
- **Pendientes vigentes (siguen sin hacer):** migrar el esquema `ops` en la demo (`python -m job_runner.migrate --dry-run` y después `--allow-demo`, solo con la confirmación del usuario) y arrancar el perfil `nightly` contra ella; hoy `ops.job_runs` no existe allí y el perfil sigue apagado. Reconstrucción de las imágenes tras el merge (`docker compose --profile pipelines build` y `--profile nightly build`, sin `up`): **no hecha**. La repetición del caso c en la máquina del usuario también la hace él tras el merge.

---

## 2026-11-16 — fix: timeout de arranque del servidor efímero de Prefect (tras DEV-53)

**Estado: hecho y verificado; integrado en `main` con la PR #37 (merge `cc9df5b`, 2026-11-16; commit `9739010`, rama `fix/prefect-ephemeral-startup-timeout`, desde `main` con la PR #36 ya mergeada).** *Corregido el 2026-11-18: antes decía «sin commit todavía».* El usuario probó la guía y una instancia ganadora del caso c terminó `failed` con `RuntimeError: Timed out while attempting to connect to ephemeral Prefect API server`: el servidor temporal tarda 18–21 s en su máquina y Prefect 3.9.2 le da 20 s por defecto.

- **Cambio:** `data/pipelines/business_performance/_bootstrap.py` fija `PREFECT_SERVER_EPHEMERAL_STARTUP_TIMEOUT_SECONDS=90` con `setdefault` (antes de importar Prefect; una variable ya puesta se respeta). Vale a mano, en el subproceso del job (la variable pasa su lista blanca por el prefijo `PREFECT_`) y en `nightly-scheduler`, sin tocar Compose ni la imagen. Tests: `data/pipelines/tests/test_ephemeral_timeout.py` y dos en `services/job_runner/tests/test_nightly_export_pipeline.py`. Documentado en `PIPELINE_DESIGN.md` §4.5 y en la guía `nightly-export-review.md` §3.
- **Verificado contra un Postgres efímero:** reproducido el fallo (CPU a 0,25 núcleo + 20 s: error y fila `failed`) y el arreglo (mismo caso: arranque de 35,8 s y `completed`); el caso c tres veces seguidas, la ganadora completa y la perdedora sale `locked`.
- **Sin impacto en** `services/api`, `telemetry_events` ni la demo. Tras el merge, reconstruir las imágenes sin `up` (`docker compose --profile pipelines build` y `--profile nightly build`).

---

## 2026-11-16 — DEV-53, script nocturno de telemetría: F1 completa (paradas 1 a 4)

**Estado: hecho; integrado en `main` con la PR #36 (merge `5901486`, 2026-11-16; commits `dda5af9` `feat: add nightly telemetry export job with job_runs state machine` y `273efb0` `docs: align nightly export evidence in review guide`; rama `feature/nightly-telemetry-export`, desde `main` en `f88e3a4`; la PR lleva la etiqueta `cronjob`).** *Corregido el 2026-11-18: antes decía «un solo commit … sin push ni PR hasta el OK del usuario».* M1–M18 aprobadas con 4 precisiones; M19 (`-overlapping`) aprobada.

- **Qué entra:** `services/job_runner/` (`ops.job_runs`, `run_job`, migración), `scripts/nightly_export.py` (CSV atómico con lista blanca de tags, subproceso del pipeline, `TARGET_DATE`, SIGTERM), `data/Dockerfile` en tres etapas con supercronic v0.2.51 (SHA-256), `data/nightly.crontab`, servicio `nightly-scheduler` (perfil `nightly`, apagado), cron `weekly` retirado de `serve.py` (M5, trazado en `PIPELINE_DESIGN.md` y README), `.gitignore`, `AGENTS.md` §4, READMEs, y los documentos `docs/telemetry/nightly-export-analysis.md` y `nightly-export-review.md` (con la tabla de criterios).
- **Verificado contra un Postgres efímero** (nunca la demo): migración (dry-run y dos veces), RLS y `REVOKE`, casos a–g con procesos reales en `nexova-pipeline:dev` sin `.env`, los tres disparos de supercronic (completed, locked, skipped) y el build con checksum incorrecto (falla). Suites con 0 omitidos: `job_runner` y script 189, `data/pipelines` 86 (con Postgres), `services/api` 719 `unittest` + 922 `pytest` (`TESTING.md` §14).
- **Pendiente (decisiones del usuario):** migrar `ops` en la demo y arrancar el perfil `nightly` contra ella (hoy `ops.job_runs` no existe allí); tras el merge, `docker compose --profile pipelines build` y `docker compose --profile nightly build`, sin `up`.
- **Nota de entorno:** el `.venv` de `data/pipelines` no importa SQLAlchemy (Control de aplicaciones de Windows); se validó en la imagen. El efímero y sus bases se borraron al terminar.

*(Entrada de F0, debajo.)*

- **Entregable:** [`docs/telemetry/nightly-export-analysis.md`](../docs/telemetry/nightly-export-analysis.md) (apartados A–L del encargo y las decisiones M1–M18 con su recomendación). Ubicado en `docs/telemetry/` porque esa carpeta ya agrupa los análisis por ticket de telemetría.
- **Hallazgos que condicionan F1:**
  - el comando de referencia del enunciado no existe; el entry point real es `data/pipelines/pipeline.py`, semanal;
  - `check_weeks` rechaza la semana en curso, así que se propone `min(lunes de target_date, última semana cerrada)` cada noche;
  - hoy hay dos disparadores posibles (cron `weekly` de Prefect y el nocturno): se recomienda dejar solo `manual` en Prefect;
  - lock por `UNIQUE (job_name) WHERE status = 'processing'` en `ops.job_runs`, una fila por intento, barrido de zombis a los 45 min, omisión y bloqueo solo en log;
  - CSV sin `user_id`/`session_id` (D9: 90 días de retención), escritura atómica `.part` + `os.replace`;
  - `data/raw/telemetry_*.csv` aún no está en `.gitignore`;
  - disparador recomendado: supercronic en un contenedor con perfil `nightly` (binario nuevo: necesita autorización del usuario).
- **Docker Desktop no estaba en marcha** al hacer F0 (no hacía falta); F1 lo necesita para el Postgres efímero.
- **Sin impacto técnico** en `techContext.md` (solo documentación); nada contra la demo; ningún archivo fuera del repo tocado.

---

## 2026-11-13 — Pipeline de desempeño de negocio, Parte 3: ajustes antes del push

**Estado: hecho; dos commits más sobre el de la Parte 3, en `feature/business-pipeline-subflows`; integrado en `main` con la PR #35 (merge `f88e3a4`, 2026-11-13).** *Corregido el 2026-11-18: antes decía «push y PR contra `main` con el OK del usuario».* El usuario verificó `/reporting` con los datos reales de la demo, en solo lectura (4 KPI con su nombre del BRIEFING; Valencia 16,00 € de costo; Miami 1 kit y 1 escasez; «Sin programa asignado»; franja de frescura sin aviso; «Semana siguiente» desactivada; EUR y USD sin sumar).

- **`docs: clarify pipelines image rebuild without starting the profile`:** la reconstrucción de la imagen tras el merge es `docker compose --profile pipelines build` (solo construye), no `up -d --build`, que arrancaría Prefect y el worker contra la demo con el cron activo. Arrancar el perfil contra la demo es una decisión aparte. La guía ya no lista el dashboard con la demo como no verificado.
- **`fix(backoffice): show currency only on the material cost block`:** «(EUR)» y «(USD)» solo en la cabecera de Valencia y Miami del bloque del costo; los conteos no son dinero. Sin tests que lo comprobaran; backoffice revalidado (typegen, tsc, lint, build, `node --test` 654/654 y Jest 277/277).
- **Sin impacto técnico** en `techContext.md`.

---

## 2026-11-13 — Pipeline de desempeño de negocio, Parte 3: F1, parada 4 (documentación, verificación final y commit)

**Estado: hecho y commiteado en `feature/business-pipeline-subflows` (desde `main` en `ec5cdac`); integrado en `main` con la PR #35 (merge `f88e3a4`, 2026-11-13).** *Corregido el 2026-11-18: antes decía «sin push ni PR hasta el OK del usuario».* Un solo commit: `feat: refactor business performance pipeline into subflows, add unit tests, and add reporting dashboard`. Docker Desktop se cayó a mitad de la verificación; el usuario lo arrancó y se retomó sin reiniciarlo.

- **Contenido de la Parte 3:**
  - 4 subflows en `data/pipelines/pipeline.py` (`extract_telemetry_events`, `transform_weekly_kpis`, `load_weekly_office_program_performance`, `snapshot_weekly_performance`) y 7 tasks nuevas de transformación (`compute_*` por KPI, con la caché de 1 h);
  - `EventBatch`, para que Prefect no guarde `event_id`/`order_id` ni choque con su tope de 512 KiB de parámetros (`<3.10`; lo vigila `test_event_batch.py`);
  - tipado defensivo (H4);
  - `tests/pipelines/test_pipeline.py` (12 tests con `.fn`) y pytest como grupo `dev` de `data/pipelines` (`requirements-dev.txt` con hashes);
  - dashboard `/reporting` en `uis/backoffice`.
- **Verificado contra el Postgres efímero (nunca la demo):**
  - ETL `python data/pipelines/pipeline.py` sin argumentos: salida 0, 4 subflows; segunda corrida con `Cached` en las 4 `compute_*`;
  - `pipeline-check.sql` con 0 diferencias;
  - `data/pipelines` 83 OK con 0 omitidos (los 5 de Postgres incluidos);
  - `data/process` 22 OK con 0 omitidos en la imagen;
  - pytest 12 passed en el venv y en la imagen;
  - `services/api` (`TESTING.md` §14): `unittest` 719 OK y `pytest` 922 passed, `test_reporting_architecture` incluido;
  - `uis/backoffice`: typegen, tsc, lint, build, `node --test` 654/654 y Jest 277/277.
- **Documentación:** `PIPELINE_DESIGN.md` (§2.4, §2.5, §4.1, §4.3, §4.6, §6, §8, §10), READMEs de `data/`, `AGENTS.md` §4, `uis/backoffice/README.md` y `CLAUDE.md`, y `docs/reporting/subflows-dashboard-review.md` (con la tabla de los 12 criterios).
- **Para la PR y la demo:** con el perfil `pipelines` apagado, la demo mostrará «desactualizado» pasada una semana de la última corrida (2026-11-12): comportamiento esperado. Tras el merge hay que reconstruir la imagen `nexova-pipeline`.
- **Sin impacto en:** `telemetry_events`, `services/telemetry/analysis.py`, `services/reporting`, `services/api`, el esquema `reporting` y la imagen de producción (`requirements.txt`).
- **Limpieza:** el contenedor `nexova-pipeline-pg` y el archivo de contraseñas temporales se borran al terminar (ver el informe del usuario).

---

## 2026-11-13 — Pipeline de desempeño de negocio, Parte 3: F1, parada 3 (dashboard `/reporting`)

**Estado: parada 3 hecha y verificada en el navegador contra el efímero; en `feature/business-pipeline-subflows`, integrada en `main` con la PR #35 (merge `f88e3a4`, 2026-11-13); el OK para la parada 4 ya se dio.** *Corregido el 2026-11-18: antes decía «sin commit … a la espera del OK del usuario para la parada 4».* La demo no se ha tocado.

- **Hecho en `uis/backoffice`:** página `/reporting` (`app/reporting/page.tsx`, `components/reporting/*`, `hooks/use-weekly-performance.ts` y `use-pipeline-freshness.ts`, `services/reporting.service.ts`, `lib/reporting-format.ts`, `lib/reporting-routes.ts`, `types/reporting.ts`, normalizadores nuevos) y enlace «Reporte semanal» en la cabecera para cualquier rol. Un bloque por KPI con su nombre del BRIEFING, Valencia (EUR) y Miami (USD) lado a lado sin sumar ni convertir, barras solo en los conteos, «Sin programa asignado», semana anterior/siguiente (404 = «Esta semana todavía no se ha calculado»), franja de frescura con aviso a los 8 días y estados de carga, vacío, error y 503. `services/reporting` sin cambios. Sin dependencias npm nuevas (`package.json` y `package-lock.json` sin diff). `uis/backoffice/CLAUDE.md` pasa a seis piezas de negocio y gana la sección «Reporte semanal».
- **Validación:** `next typegen`, `tsc --noEmit`, `lint` y `build` limpios; `node --test` 654/654; Jest 277/277 (27 nuevos en `reporting-format.test.ts`, incluido que el subtotal lanza con dos monedas); `tests/reporting.test.mjs` y dos reglas nuevas de `production-source.test.mjs`.
- **Navegador:** stack aislado (proyecto `nexova-eph`, puertos 3101 y 8100, red propia) con la API conectada al Postgres efímero; el stack del usuario no se tocó y se desmontó el aislado. Capturas de escritorio y 375 px (sin scroll horizontal) en la carpeta temporal de la sesión, fuera del repo.
- **Pendiente para la parada 4:** `PIPELINE_DESIGN.md` (subflows, `EventBatch`, nota de H4, límite conocido con los tiempos medidos, y el aviso de que la demo mostrará «desactualizado» pasada una semana con el perfil `pipelines` apagado), guía `docs/reporting/subflows-dashboard-review.md`, `AGENTS.md` §4, READMEs y el commit.
- **Efímero:** `nexova-pipeline-pg` sigue en marcha; borrarlo al terminar (`docker rm -f nexova-pipeline-pg`).

---

## 2026-11-12 — Pipeline de desempeño de negocio, Parte 3: F1, parada 2 (pytest y tests de la raíz)

**Estado: parada 2 hecha y verificada; en `feature/business-pipeline-subflows`, integrada en `main` con la PR #35 (merge `f88e3a4`, 2026-11-13); el OK para la parada 3 ya se dio.** *Corregido el 2026-11-18: antes decía «sin commit … a la espera del OK del usuario para la parada 3».*

- **pytest autorizado (H1), solo como grupo `dev` de `data/pipelines`:** `pytest>=9.1,<9.2` en `pyproject.toml`; `uv lock` (nunca `uv sync`) añadió `pytest 9.1.1` e `iniconfig 2.3.1`; nuevo `requirements-dev.txt` con hashes (`uv export --frozen --only-group dev --no-emit-project`). `requirements.txt` de la imagen, byte a byte igual. `test_requirements_lock.py` ahora comprueba además que el grupo solo tiene pytest, que el archivo sigue a `uv.lock`, que lleva hashes y que pytest no entra en el de producción.
- **`tests/pipelines/conftest.py` y `test_pipeline.py`:** 12 tests de las tasks de transformación, llamadas con `.fn`, con filas ficticias con la forma de `telemetry_events`. Sin `__init__.py` en `tests/` ni `tests/pipelines/` (chocaría con `data/pipelines/tests`). Comando: `python -m pytest tests/pipelines/test_pipeline.py`; en Docker, con la imagen `nexova-pipeline:dev` montando solo `data/`, `packages/` y `tests/` (sin `.env`) e instalando `requirements-dev.txt` con hashes en un contenedor desechable.
- **Verificado:** 12 pasan en la imagen y en el venv; con la fórmula del costo cambiada (suma solo `unit_cost`) fallan 2 de pytest y 2 de `data/process`, y revertida el `git diff` es idéntico. Suites: `data/pipelines` 83 (5 de Postgres en el efímero), 0 omitidos; `data/process` 22 en la imagen, 0 omitidos; `pipeline-check.sql` 0 diferencias.
- **Pendiente para la parada 4 (decidido por el usuario):** en `PIPELINE_DESIGN.md` §4 y §8, como límite conocido, los tiempos medidos del subflow de transformación (1 000 / 10 000 / 50 000 eventos: 3,4 / 9,9 / 45,5 s; flow completo 21 s y 129 s con 10 000 y 50 000), que la causa es `visit_collection` de Prefect sobre los argumentos de las tasks y no la transformación, que el volumen actual está muy por debajo, y que la palanca, si crece, es envolver `kept` de forma opaca (no se implementa). Además, `EventBatch` (§4.3/§4.4), la nota de H4 y, en la guía y la PR, que con el perfil `pipelines` apagado la demo mostrará «desactualizado» pasada una semana (comportamiento esperado).

---

## 2026-11-12 — Pipeline de desempeño de negocio, Parte 3: F1, parada 1 (subflows y equivalencia de resultados)

**Estado: parada 1 hecha y verificada en el efímero; aprobada por el usuario; en `feature/business-pipeline-subflows`, integrada en `main` con la PR #35 (merge `f88e3a4`, 2026-11-13).** *Corregido el 2026-11-18: antes decía «sin commit».* El usuario aprobó H1–H9 y eligió la alternativa C para el límite de parámetros de Prefect.

- **Hecho:** `data/process/weekly_performance.py` (pasos puros por KPI, `transform()` como composición, tipos incorrectos rechazados en lugar de lanzar) y `data/pipelines/pipeline.py` (4 subflows, 7 tasks nuevas, caché de 1 h en las 4 `compute_*` y `EventBatch`).
- **`EventBatch`:** envuelve los eventos que recibe `transform_weekly_kpis`. Prefect guarda los parámetros de cada flow run con un tope de 524 288 bytes (unos 1 900 eventos; con más, 422) y quedarían `event_id` y `order_id` en su base. La clase no es serializable para Prefect, que guarda el marcador `<EventBatch>`: depende de `Flow.serialize_parameters` de Prefect 3.9 (`<3.10`). Lo vigila `data/pipelines/tests/test_event_batch.py` (solo el marcador queda guardado; 10 000 eventos pasan; control negativo con una lista). No emite avisos en los logs (es un `logger.debug`).
- **Tests:** `data/process` 22 (0 omitidos en la imagen; 1 en el host por tzdata); `data/pipelines` 78, 0 omitidos, con los 5 de Postgres contra el efímero. `pipeline-check.sql` con 0 diferencias.
- **Rendimiento (límite por defecto):** el subflow de transformación tarda 9,9 s con 10 000 eventos y 45,5 s con 50 000 (la función pura, 0,09 y 0,53 s); el flow completo, 21 s y 129 s. El coste es Prefect recorriendo cada argumento de las 7 tasks (`collect_task_run_inputs`/`visit_collection`), no la transformación. Mejora posible, sin hacer: envolver también `kept` de forma opaca.
- **Efímero:** el contenedor `nexova-pipeline-pg` (red `nexova-net`, 127.0.0.1:55432) sigue en marcha con el seed ficticio; borrarlo al terminar (`docker rm -f nexova-pipeline-pg`). El `lock_timeout` del rol se restauró. La demo no se ha tocado: todas las corridas imprimieron `host 127.0.0.1`.
- Pendiente para la parada 4: documentar `EventBatch` en `PIPELINE_DESIGN.md` §4.3/§4.4 y la nota de H4.

---

## 2026-11-12 — Pipeline de desempeño de negocio, Parte 3 (subflows, tests y dashboard): F0, análisis y decisiones

**Estado: F0 hecho; en `feature/business-pipeline-subflows` (desde `main` en `ec5cdac`), integrado en `main` con la PR #35 (merge `f88e3a4`, 2026-11-13); el usuario aprobó H1–H9 (ver la entrada de F1, parada 1).** *Corregido el 2026-11-18: antes decía «sin commit … a la espera de las decisiones H1–H9 del usuario».* Solo documentación: `docs/reporting/subflows-dashboard-analysis.md` y esta entrada. Ni código, ni dependencias, ni Supabase, ni Docker. Sin impacto técnico: `techContext.md` solo corrige que la implementación de la Parte 2 ya está en `main`.

- **Qué recoge el análisis:** 4 subflows (`extract_telemetry_events`, `transform_weekly_kpis`, `load_weekly_office_program_performance`, `snapshot_weekly_performance`); tasks por KPI como envoltorios de funciones puras de `data/process`; 12 tests en `tests/pipelines/test_pipeline.py`; dashboard `/reporting` sin librerías y sin cambios en `services/reporting`; mejoras opcionales (ninguna de backend).
- **Tres hallazgos:** Prefect guarda los parámetros de un subflow en su servidor; el repositorio de la base no puede ser un parámetro; el tipado actual lanza `AttributeError` con tipos incorrectos en lugar de rechazar.
- **Pendiente de autorizar:** `pytest` como dependencia de desarrollo de `data/pipelines` (H1).
- **Corregido en esta entrada:** las entradas de la Parte 2 decían «sin commit» o «push y PR solo con el OK»; la PR #34 ya está mergeada.

---

## 2026-11-12 — Pipeline de desempeño de negocio, Parte 2: parada 4 completa (disparo desde la API en la demo)

**Estado: hecho y verificado en la demo; integrado en `main` con la PR #34 (merge `ec5cdac`).** Resultado completo en `docs/reporting/implementation-review.md` §6.7.

- **Paso 4 (el usuario, con su admin):**
  - El `POST /reporting/pipeline-runs` dio 202, y el flow run llegó a `COMPLETED`.
  - `/latest`: `manual`, `completed`, `done`, el mismo `prefect_flow_run_id`, 3 eventos leídos, 2 filas escritas y sin `requested_by`.
  - KPI del 2026-11-02 iguales a los de la corrida del script (Miami 0.0 USD, 1 kit y 1 escasez; Valencia 16.0 EUR): el recálculo no duplica.
  - Perfil y volúmenes borrados, el del block con la credencial incluido. `PIPELINE_PREFECT_API_URL` se queda en el `.env` del usuario.
- **Lecturas de cierre (yo, en solo lectura):**
  - El Control de aplicaciones de Windows bloqueó `_collections_cy` de SQLAlchemy en el venv del pipeline, al usuario y a mí al reintentar, así que las hice con la imagen `nexova-pipeline:dev`. Montan el código y el `.env` en solo lectura, y la receta está en la guía §6.
  - `pipeline-check.sql`: 0 diferencias.
  - `demo-reporting-access.sql`: acceso cerrado igual que tras la migración, `pipeline_runs = 2` y `weekly_rows = 2`.
- **La demo solo ganó el esquema `reporting`** (2 tablas, RLS sin políticas, sin privilegios para `PUBLIC` ni los roles de Supabase), con 2 filas de KPI recalculables y 2 corridas en el log. `telemetry_events` y el inventario quedaron intactos.
- **Exposed schemas (lo comprobó el usuario en el panel de Supabase):** `graphql_public` y `public`; `reporting` no está expuesto.
- **Mejora fuera de esta PR:** el proyecto tiene activada *Automatically expose new tables*. En `reporting`, la migración lo neutraliza con los `REVOKE`; desactivarla en el proyecto es una decisión aparte.
- **Opcional:** borrar `data/raw/business_performance/` y `data/eval/business_performance/` (locales e ignorados).

---

## 2026-11-11 — Pipeline de desempeño de negocio, Parte 2: parada 4 en la demo (pasos 1–3)

**Estado: pasos 1–3 hechos contra la demo con el «sí» del usuario; el paso 4 lo hizo el usuario (ver la entrada del 2026-11-12).** Host: el pooler de Supabase de la demo (PostgreSQL 17.11, rol sin superusuario).

- **1. Foto «antes»** (`readonly` + `demo-snapshot.sql`):
  - `reporting` no existía;
  - 66 eventos en `telemetry_events`, todos anteriores a hoy;
  - 6 filas en cada una de `assets`, `asset_entries` y `asset_exits`;
  - semana del 2026-11-02: Valencia, 1 `inbound_order_created` (4 × 4 EUR); Miami, 1 `outbound_order_created` y 1 `stock_threshold_triggered`; ninguna variación. Coincide con lo esperado.
- **2. Migración:**
  - sin `--allow-demo`, se niega y no conecta (salida 1);
  - `--dry-run --allow-demo` lista las 9 sentencias del plan, y no aparece ninguna más;
  - se aplicó en una transacción y la segunda ejecución dio «Nada que migrar»;
  - `demo-reporting-access.sql`: `anon`, `authenticated` y `service_role` sin ningún privilegio, 0 grants a `PUBLIC`, RLS en las dos tablas y 0 políticas;
  - `authenticator_setting` sale sin filas, porque en este Supabase no se ve por SQL. Los esquemas expuestos se comprueban en el panel.
- **3. Corrida:**
  - `python data/pipelines/pipeline.py` desde el host: salida 0, semana del 2026-11-02, `source_rows_read = 3`, 0 rechazados, 0 duplicados, `rows_upserted = 2` y sin el aviso de analítica;
  - `pipeline-check.sql`: 0 diferencias en los dos sentidos y 0 duplicadas;
  - filas: Miami 0 USD, 1 kit, 1 escasez; Valencia 16 EUR, 0, 0; 0 variaciones;
  - foto «después»: idéntica a la de antes salvo la existencia de `reporting` (66 eventos, la misma huella y las mismas huellas del inventario);
  - `pipeline_runs = 1` y `weekly_rows = 2`.
- **Quedan en la demo:** el esquema `reporting`, 2 filas de KPI que se pueden recalcular y 1 fila en `pipeline_runs`. En local, ignorados por git: `data/raw/business_performance/` (fotos y caché) y `data/eval/business_performance/` (snapshot).

---

## 2026-11-11 — Pipeline de desempeño de negocio, Parte 2: documentación final y plan de la demo (parada 4)

**Estado: hecho; integrado en `main` con la PR #34 (merge `ec5cdac`). El plan de la parada 4 lo aprobó el usuario el 2026-11-11 (ver la entrada de arriba).** El usuario verificó y aprobó la parada 3 contra el efímero.

- **Documentación:**
  - `services/api/SPECS.md`, Parte I (§49–§53): requisitos, decisiones, los 3 endpoints, errores y configuración. Se añaden también las filas de los errores nuevos en §4, `PIPELINE_PREFECT_API_URL` en §7 y las Partes H e I en el índice.
  - `AGENTS.md` §4: filas de `data/process/` y `data/pipelines/`, la fila de Docker con `data/Dockerfile` y el bloque del pipeline (documentación, entornos, base, migración, verificación, demo y analítica).
  - `data/process/README.es.md` y `README.md`.
  - Guía §4.3, a raíz de lo que vio el usuario: hay que esperar al estado `COMPLETED` antes de pedir `/latest`, porque si no devuelve la corrida anterior. La guía trae el bucle de espera y la nota también está en SPECS §51.2.
- **`docs/reporting/compose-ephemeral.yml` se versiona:** no lleva secretos (`EPHEMERAL_DATABASE_URL` con `:?`), lo usan la guía y `AGENTS.md`, y hace la verificación reproducible sin overrides fuera del repo.
- **Herramienta nueva para la demo:**
  - `business_performance/readonly.py` ejecuta `.sql` en una transacción `SET TRANSACTION READ ONLY` que siempre termina en `ROLLBACK`. Toma la URL del entorno o del `.env` y solo imprime el host.
  - Archivos de consulta: `docs/reporting/demo-snapshot.sql` (conteos y huellas md5 de `telemetry_events` e inventario, los eventos de negocio de la semana agrupados y sin ids, la existencia de `reporting`) y `demo-reporting-access.sql` (privilegios de `PUBLIC` y de los roles de Supabase, RLS, políticas, dueño y esquemas expuestos de la Data API).
  - `secret.py` resuelve ahora la URL como el script, para crear el block de la demo desde el host sin la URL en la terminal.
  - Tests: `tests/test_readonly_and_secret.py`.
- **Ensayo del plan en un efímero que imita Supabase** (roles `anon`, `authenticated` y `service_role` con privilegios por defecto en las tablas nuevas):
  - **Fotos:** antes y después, iguales en `telemetry_events` y en el inventario.
  - **Migración:** el `--dry-run` muestra 9 sentencias; se aplica y la segunda ejecución da «Nada que migrar».
  - **Acceso:** los tres roles sin privilegios, 0 grants a `PUBLIC`, RLS activo y 0 políticas.
  - **Corrida y cuadre:** el pipeline sale con 0 y `pipeline-check.sql` da 0 diferencias.
  - **Escritura:** un `INSERT` lanzado por `readonly` lo rechaza PostgreSQL (salida 2). El efímero quedó borrado.
- **Incidencias del entorno, no del código:**
  - el Control de aplicaciones de Windows bloqueó una vez una DLL de SQLAlchemy (`_util_cy`); al repetir, pasó;
  - el stack normal estaba parado (código 255, de un reinicio de Docker Desktop) y se volvió a levantar contra el `.env`, `healthy` y sin `PIPELINE_PREFECT_API_URL`.
- **Suites:** `packages/shared`, `data/process`, `data/pipelines` (64 OK, 5 omitidos), `services/api` (unittest OK; pytest 922), validador de esquemas y `docker compose config --quiet` con y sin perfil.
- **Siguiente:** con el «sí» del usuario, la parada 4 según §6. Después, los commits por paso: el último con el mensaje exacto `feat: implement resilient business performance pipeline`, sin cuerpo y sin atribución. Luego `memory-bank-sync`, y push y PR solo con su OK.

---

## 2026-11-10 — Pipeline de desempeño de negocio, Parte 2: F1, parada 3 (disparo manual de punta a punta)

**Estado: parada 3 hecha y verificada por el usuario contra el efímero (limpieza hecha; la API, de vuelta en Supabase); integrada en `main` con la PR #34 (merge `ec5cdac`).** El usuario verificó y aprobó la parada 2.

- **Analítica de Prefect (corrección pedida por el usuario):**
  - **Qué pasaba:** en su primera corrida apareció el aviso «Prefect collects anonymous usage data…». Prefect 3.9.2 tiene dos interruptores y solo estaba apagado el del servidor; el del cliente es `DO_NOT_TRACK`.
  - **Cómo se arregló:** `business_performance/_bootstrap.py` fuerza `DO_NOT_TRACK=1` y `PREFECT_SERVER_ANALYTICS_ENABLED=false` antes de importar Prefect, en el script, el worker y los tests. La imagen y los dos servicios de Compose fijan las mismas dos.
  - **Test:** `tests/test_analytics_off.py`, incluido un subproceso que intenta reactivarla. Anotado en la guía.
- **Hecho:**
  - **Disparo y worker:** `business_performance/trigger.py` (solo librería estándar: deployment por nombre, 409 si hay un flow run activo del deployment `manual`, `create_flow_run`); `serve.py` (deployments `manual` y `weekly`, cron `0 6 * * 1` `Europe/Madrid`, concurrencia 1); `secret.py` (block `Secret` desde el worker, mostrando solo el host).
  - **Semanas compartidas:** `nexova_shared.reporting.weeks`, para que la API valide el `week_start` igual que el pipeline.
  - **Compose:** `pipeline-worker` en el perfil `pipelines`, sin `DATABASE_URL`, con volúmenes `pipeline-raw` y `pipeline-eval` y `restart: unless-stopped`, porque se caía al reiniciarse el servidor de Prefect.
  - **API:**
    - imagen y bind mounts con solo `business_performance/__init__.py` y `trigger.py` en `/pipelines`, `services/reporting` en `/app/api/reporting` y `--reload-dir /pipelines`;
    - `services/reporting/` con los 3 endpoints;
    - `PIPELINE_PREFECT_API_URL` en `Settings` y `.env.example`.
  - **Tests de la API:** `test_reporting_api.py` y `test_reporting_architecture.py` (AST). Se actualizaron `test_serialization.py` (34 → 37 endpoints) y el `PYTHONPATH` del subproceso de `test_inventory_startup.py`.
  - **Tests del pipeline:** `test_trigger_and_serve.py`, con la REST real de Prefect en el harness.
  - **Documentación:**
    - `PIPELINE_DESIGN.md`: cabecera, D7/D8, §4.1 (código, tasks, reintentos con su porqué, caché, opcional, pseudocódigo con `return_state`), §4.3, §4.4, la nueva §4.5 «Frecuencia y ejecución» y la Fase 5 (por qué `request_manual_run` y no el flow, el 503 y el 409);
    - `data/pipelines/README.es.md` y `README.md` (comandos de Windows y Linux);
    - `services/reporting/README.md`;
    - `docs/reporting/compose-ephemeral.yml` (override de verificación sin secretos, con la TinyDB de usuarios en `/tmp` del contenedor);
    - `implementation-review.md` §3–§5.
- **Verificado de punta a punta contra el efímero** (stack normal + perfil `pipelines`, con la API apuntando a `nexova-pipeline-pg` y usuarios de prueba `@example.invalid` en la TinyDB temporal):
  - **Recorrido:** `POST` de un admin → 202 → flow run `Completed` en Prefect (deployment `manual`, `week_start` y `requested_by` del token) → fila en `pipeline_runs` (con `requested_by`, que no sale por la API) → `GET latest` 200 → `GET` de KPI 200 con el contrato del BRIEFING (Miami 40.2 USD, Valencia 2 kits).
  - **Errores:** 401 sin token, 403 no admin, 422 no lunes y semana en curso, 404 sin calcular y sin corridas, 409 con el worker parado (el flow run pendiente se ejecutó al volver), 503 con Prefect parado (el log solo dice `URLError`).
  - **Resto:** el worker se recupera solo tras reiniciar Prefect; `pipeline-check.sql` sigue en 0 diferencias.
- **Suites:**

  | Suite | Resultado |
  |---|---|
  | `services/api` | 719 OK (unittest) y 922 (pytest) |
  | `data/pipelines` | 57 OK, 5 omitidos sin URL de Postgres |
  | `packages/shared` | OK |
  | `data/process` | OK |
  | `incident-analyzer` | OK |
  | validador de esquemas | OK |
  | `docker compose config --quiet` | OK, con y sin perfil |

  El lock, `pyproject.toml` y `requirements.txt` de la API no cambian. `uis/` y `services/telemetry` tampoco.
- **Siguiente:** recorrido del usuario y limpieza (§4.5 de la guía). Después: `services/api/SPECS.md`, filas de `AGENTS.md` §4 y README de `data/process`; la parada 4 (la demo), solo con su confirmación; commits y PR, solo con su OK.

---

## 2026-11-10 — Pipeline de desempeño de negocio, Parte 2: F1, parada 2 (pipeline, migración y tests)

**Estado: parada 2 hecha y verificada por el usuario con la guía (§2); integrada en `main` con la PR #34 (merge `ec5cdac`).** Nada contra la demo; el stack normal se paró durante la prueba y se volvió a levantar después.

- **SQLAlchemy:** se deja el rango `>=2.1.5,<2.2` (lock en 2.1.8) y D1 dice «misma serie 2.1, versión exacta independiente». Son entornos separados por diseño, sin proceso ni lock compartidos.
- **Hecho:**
  - `packages/shared/nexova_shared/reporting/` (nombres del esquema, estados, fases, oficinas y centinela);
  - `data/process/weekly_performance.py` (transformación pura y semanas, solo librería estándar);
  - `data/pipelines/business_performance/` (`config.py` con `DATABASE_URL` del entorno o del `.env`, mostrando solo el host; `repository.py` con la SQL; `migrate.py` con `--allow-demo`);
  - `data/pipelines/pipeline.py`: flow, backfill como subflows y 9 tasks. Caché de 1 h solo en `transform_weekly_rows`, con clave SHA-256 del contenido extraído; reintentos 2 × 10 s y 2 × 30 s, solo de errores transitorios; `return_state=True` en la carga y en el snapshot opcional. CLI con `--week-start` y `--from`/`--to`; salida 2 si falta el esquema;
  - tests en `data/process/tests`, `data/pipelines/tests` y `packages/shared/tests/test_reporting.py`;
  - `docs/reporting/pipeline-seed-ephemeral.sql`, `pipeline-check.sql` y la guía `implementation-review.md`.
- **Verificado en un Postgres efímero** (rol `nexova_app` sin superusuario, solo en `127.0.0.1`):
  - migración: `--dry-run`, aplicada y una segunda vez con «Nada que migrar»;
  - seed de 22 eventos ficticios;
  - `python data/pipelines/pipeline.py`, con salida 0, dos veces: la segunda con `transform_weekly_rows` en `Cached`;
  - backfill desde el 2026-10-19: 3 semanas y 6 celdas;
  - `pipeline-check.sql`: 0 diferencias en los dos sentidos y 0 celdas duplicadas;
  - esquema ausente → salida 2 sin traza.
- **Suites:**
  - `packages/shared` 86 OK;
  - `incident-analyzer` OK;
  - `data/process` 18 OK;
  - `data/pipelines` 45 OK (con la integración contra el efímero);
  - `services/api` 686 OK con unittest y 889 con pytest;
  - `validate_event_schemas.py` OK;
  - imagen `nexova-pipeline:dev` reconstruida: importa el pipeline y no lleva tests ni datos.
- **Siguiente:** parada 3: `trigger.py`, `serve.py`, el worker en el perfil `pipelines`, `services/reporting/` y el disparo de punta a punta contra el efímero. Después, la documentación final (`PIPELINE_DESIGN.md` §4.5, READMEs y filas de `AGENTS.md`).

---

## 2026-11-10 — Pipeline de desempeño de negocio, Parte 2: F1, parada 1 (entorno, imagen y perfil)

**Estado: parada 1 hecha y aprobada por el usuario; integrada en `main` con la PR #34 (merge `ec5cdac`).** El usuario aprobó D1–D16 con cuatro matices (recogidos en la cabecera de `docs/reporting/implementation-analysis.md`): D1-A por arquitectura (`python-dateutil 4.0.0` es transitiva de Pandas, no un pin nuestro); `--allow-demo` solo en la migración, la corrida del ETL no se bloquea y sale con código 2 si falta el esquema; dos líneas sobre por qué la API importa `request_manual_run` y no el flow; el perfil `pipelines`, contra la demo solo con confirmación en el momento.

- **Hecho:** `data/pipelines/pyproject.toml` (proyecto virtual de uv; `prefect>=3.9.2,<3.10`, `sqlalchemy>=2.1.5,<2.2`, `psycopg2-binary>=2.9.13,<2.10`), `uv.lock` y `requirements.txt` (`uv lock` + `uv export`, sin `uv add` ni `uv sync`), venv del host en `data/pipelines/.venv` (Python 3.14.6, ignorado), `data/pipelines/tests/test_requirements_lock.py` (7 tests OK), `data/Dockerfile` + `data/.dockerignore` (imagen `nexova-pipeline:dev`, 472 MB), servicio `prefect-server` en el perfil `pipelines` de `docker-compose.yml` (sin `env_file`, volumen `prefect-data`, UI en el 4200, analítica de Prefect desactivada) y `.gitignore` (D15).
- **Verificado:** resuelve `prefect 3.9.2`, `sqlalchemy 2.1.8` (la API sigue en 2.1.5: entornos separados) y `python-dateutil 2.9.0.post0` **solo en el entorno del pipeline**; `git diff services/api` vacío (lock, `requirements.txt`, `pyproject.toml`); suite de `services/api` 686 OK; `docker compose config --quiet` con y sin perfil; `docker compose up -d --build` → `api` healthy, `ui` en marcha, `/health` OK por `api:8000` y por `/backend`, website 200, la API sin Prefect y `prefect-server` sin arrancar; con `--profile pipelines up -d prefect-server` → healthy, `/api/health` y UI 200, sin `DATABASE_URL` ni ningún secreto. Se paró después; el volumen `prefect-data` queda en Docker. La imagen no lleva `.env*`, `.venv`, `tests`, `__pycache__`, `raw` ni `eval`, y su `docker history` no tiene secretos.
- **Aplazado a la parada 3:** el contexto adicional de `data/pipelines` en la imagen de la API (solo `business_performance/trigger.py`, que aún no existe) y el servicio `pipeline-worker`.
- **Siguiente:** parada 2 (`nexova_shared.reporting`, migración, `data/process/`, `pipeline.py`, tests, efímero con seed ficticio).

---

## 2026-11-09 — Pipeline de desempeño de negocio, Parte 2 (implementación): análisis (F0)

**Estado: F0 hecho; integrado en `main` con la PR #34 (rama `feature/business-pipeline`, desde `main` en `9d8b0df`). Decidido por el usuario el 2026-11-10 (ver la entrada de arriba).** Solo documentación: ni código, ni dependencias instaladas en el repo, ni Supabase, ni Docker. Sin impacto técnico (las decisiones aún no están tomadas): en `techContext.md` solo se corrige que el diseño ya está en `main`.

- **Hecho:** [`docs/reporting/implementation-analysis.md`](../docs/reporting/implementation-analysis.md): estado verificado, Prefect resuelto en copias temporales, conflictos C1–C17, decisiones D1–D16, cambios previstos en `PIPELINE_DESIGN.md` y plan de F1.
- **Por qué:** el ticket implementa el diseño aprobado, pero su enunciado choca con él en varios puntos (flow y tasks en `pipeline.py`, disparo importando desde `data/pipelines/`, caché, paso opcional, `return_state`), y el usuario quiere decidirlos antes.
- **Prefect (verificado sin instalar):** `prefect 3.9.2` resuelve con Python 3.14. **Choque:** exige `python-dateutil<3` y la API tiene `4.0.0` (vía Pandas); en el mismo `uv.lock` bajaría a `2.9.0.post0`. El resto de versiones fijadas no cambia. +≈ 102 MB en la imagen de la API; ≈ 161 MB un entorno solo del pipeline. Sin servidor, el perfil por defecto `ephemeral` arranca un servidor en subproceso con SQLite en `~/.prefect/prefect.db` y la caché en `~/.prefect/storage`.
- **Recomendado (aprobado el 2026-11-10):** Prefect solo en un entorno propio de `data/pipelines/` (ningún pin de la API cambia); la API importa una función de disparo de solo librería estándar que crea el flow run por la REST de Prefect; servidor y worker en el perfil `pipelines`.
- **Corrección:** la entrada siguiente (diseño) decía «sin push ni PR»; se integró en `main` con la PR #33.
- **Siguiente:** que el usuario decida; después, F1 según el plan del §5 del análisis.

---

## 2026-11-09 — Pipeline de desempeño de negocio: análisis (F0) y diseño (F1)

**Estado: hecho en `docs/business-pipeline-design` (desde `main` en `006aa1e`); integrado en `main` con la PR #33 (merge `9d8b0df`).** Solo documentación: ni código, ni `uis/`, ni dependencias, ni Supabase. `techContext.md` recoge las decisiones de arquitectura del diseño (aún sin implementar).

- **F1 (hecho):** [`data/pipelines/PIPELINE_DESIGN.md`](../data/pipelines/PIPELINE_DESIGN.md), autocontenido: Estado Actual y brecha, propósito, extracción, Mermaid, actualizaciones y duplicados, DDL del BRIEFING con `run_id` y `CHECK` aditivos, idempotencia (segunda corrida tras un fallo en la carga), `reporting.pipeline_runs`, Prefect (flow `weekly_office_program_performance`, 8 tasks con el checkpoint `mark_phase`, states, block `Secret`), los 3 endpoints, las 10 preguntas, P1 como prerrequisito de negocio y la tabla de trazabilidad.
- **Decisiones:** el usuario aprobó D1–D14 el 2026-11-09, con tres matices (cabecera de `docs/reporting/pipeline-analysis.md`).
- **Commits:** el BRIEFING versionado como `docs/proyectos-de-data-pipeline-diseno-implementacion-subflows-tests.md` (contenido intacto; su enlace a la versión inglesa está roto y se anota en el commit), el análisis con las decisiones, y el diseño con `feat: add business performance pipeline design document`.
- **F0:** `docs/reporting/pipeline-analysis.md`: estado verificado, C1–C19, respuestas y D1–D14.

- **Por qué:** el ticket de Data Pipelines pide `data/pipelines/PIPELINE_DESIGN.md` (reporte semanal por oficina y programa: coste de material, kits entregados, escasez y variación de coste); antes, los conflictos y las decisiones.
- **Consulta de solo lectura en la demo (autorizada):** 66 filas en `telemetry_events`; de los 4 tipos del BRIEFING, 1 `inbound_order_created` (`valencia`), 1 `outbound_order_created` y 1 `stock_threshold_triggered` (`miami`), todos de la semana del 2026-11-02 y con `programme_id` nulo; 0 `kit_cost_variance_detected`. Solo se leyeron `office` y `programme_id` de `tags`.
- **Hallazgos:** `programme_id` siempre nulo frente al `not null` del BRIEFING (C1); sin `TELEMETRY_SUPPLIER_KEY` no se emite ninguna entrada (el coste sale a 0 sin error); `data/` está fuera del contexto de build de la API; los blocks de Prefect implican un servidor; el pooler de transacciones invalida los advisory locks de sesión; el `TRUNCATE … RESTART IDENTITY` de la demo reutiliza ids de orden; recalcular una semana ya purgada la pondría a cero; el BRIEFING está sin versionar y enlaza a una versión inglesa que no existe; `data/README.md` no existe.
- **Decidido:** centinela `_unassigned` solo en `reporting` (D1); telemetría como fuente con conciliación de solo lectura (D2); conteo de órdenes en kits, con `kits_delivered_units` como v2 (D4); ETL en `data/pipelines/business_performance/`, lectura en `services/reporting/` y contrato en `nexova_shared.reporting` (D7); servidor y worker de Prefect en un perfil de Compose (D8).
- **Siguiente (hecho):** el usuario leyó `PIPELINE_DESIGN.md`; push y PR #33 con merge commit. La implementación es otro ticket (Parte 2, entrada de arriba): Prefect necesita autorización como dependencia nueva, y la migración del esquema `reporting` en la demo, confirmación.

---

## 2026-11-06 — `page_not_found_viewed`, una vez por montaje

**Estado: hecho y comiteado en `fix/not-found-telemetry-once`, desde `main` en `fc190f5`; integrado en `main` con la PR #32 (merge `006aa1e`).** Sin impacto técnico en `techContext.md`: ni dependencias ni arquitectura.

- **Por qué:** con StrictMode en `next dev`, un 404 daba dos eventos, y el stack de la demo corre `next dev`. En producción ya era uno (`docs/telemetry/report-review.md` §7.7).
- **Hecho:** `components/telemetry/not-found-tracker.tsx` lleva la misma guarda con `useRef` que `usePageLoadTelemetry`, y un test en `tests/production-source.test.mjs`, que falla sin ella.
- **Validación:** `tsc`, `lint` y `build` limpios, `node:test` 605 OK y Jest 250 passed.
- **En `next dev`, contra un stub local:** un 404 da un solo `POST` con un solo `page_not_found_viewed`. No se ha tocado la demo.
- **Las filas dobles que ya están en la demo se quedan:** la tabla es inmutable.

---

## 2026-11-05 — Reporte técnico de telemetría, F1: análisis, endpoint y caché

**Estado: hecho y verificado por el usuario en el efímero, en la demo y en el stack; integrado en `main` con la PR #31 (merge `fc190f5`).** Rama `feature/telemetry-report`.

- **Hecho:**
  - `pandas` en `services/api` (con `numpy`, `python-dateutil` y `tzdata`, autorizadas); imagen de 337 a 476 MB en disco (+29 MB comprimida);
  - `services/telemetry/analysis.py`: 5 métricas con la fórmula marcada en cada función;
  - `app/modules/telemetry/report.py` y `GET /telemetry/report`, con `ResponseCache`;
  - documentación: SPECS §41 y §48, README, TESTING, `AGENTS.md`, plan §1.7 y §7.3 y `docs/telemetry/report-review.md`, con el borrador de la PR.
- **Ajustes del usuario:** `events_per_day` rellena los días vacíos con 0; un periodo sin filas también devuelve los días a 0 (justificado en `report-review.md` §3).
- **Validación:** `unittest` 686 OK, `pytest` 889 passed, `validate_event_schemas.py` OK, 14 mutaciones detectadas.
- **PostgreSQL real (contenedor desechable, ya borrado):** `timestamp` con zona y `tags` como `dict`; con la sesión en `Europe/Madrid`, mismo resultado; las 5 métricas coinciden con `report-check.sql`.
- **Hallazgo:** un test arranca uvicorn en un subproceso, que no hereda `sys.path`: lleva `services/` en `PYTHONPATH`. uvicorn en el host necesita lo mismo.
- **Parada 2, verificada por el usuario en el efímero (2026-11-05):** `seeded = 50`; ventana por defecto y con fechas correctas, con el fin exclusivo; 401 y los tres 422; caché (mismo `period.to` y hash, 0,056 s → 0,013 s, y recalcula a los 61 s); las 5 métricas coinciden valor a valor con `report-check.sql`; sin identificadores; C15 confirmado (API parada → `/backend/health` da 500). Efímero borrado y stack de vuelta contra la demo. Detalle en `report-review.md` §6.10.
- **Parada 3:** la lista de acciones, lo que no se verá y el JSON de la demo están en `report-review.md` §7. Con Offline, hay que recuperar la red antes de 5 s, no de 15: en el peor caso el lote solo aguanta unos 7 s.
- **Parada 3, verificada por el usuario en la demo (2026-11-05):** 200 en 0,82 s, sin UUID, emails ni campos de negocio. La muestra está en `report-review.md` §10. El paso Offline no quedó registrado y no se repite: la clase `system` solo está verificada en el efímero. El `error_rate` 1.0 del 04/11 es el efecto del denominador (1 evento técnico ese día).
- **Doble `page_not_found_viewed`:** StrictMode en `next dev`, sin guarda en `not-found-tracker.tsx`. Con el build de producción, 1 evento; con `next dev`, 2. El stack de la demo corre `next dev`, así que allí cada 404 cuenta doble. **Pendiente de una PR aparte**, con la guarda `useRef` de `usePageLoadTelemetry`.
- **Dashboard:** `/telemetry` en `uis/backoffice`, con tablas y una barra de CSS, sin dependencias, comprobado con el build de producción contra un stub local con el JSON de la demo. Su contrato de eventos no cambia: la página no consta en la telemetría (C14).
- **Parada 4, verificada por el usuario en el stack (2026-11-05):** `/telemetry` con datos reales, `/login` sin sesión, error con «Reintentar» con la API parada (500 del proxy, coherente con C15) y recuperación, y 375 px sin desplazar la página. Al recargar con la API parada salta antes el control de sesión global, como en el resto del backoffice.
- **Pendiente, fuera de esta PR:**
  - el doble `page_not_found_viewed` en `next dev`: corregido en `fix/not-found-telemetry-once` (entrada siguiente);
  - P6: cuando se emitan `api_latency_recorded`, `login_failed` y `user_logged_in`, cambian D4, D5 y D6;
  - la retención sigue sin automatizar (2027-02-03) y aún no hay agregados.

---

## 2026-11-05 — Reporte técnico de telemetría, F0: análisis y decisiones

**Estado: hecho; el usuario tomó las decisiones D1–D14 el mismo día, con ajustes (cabecera de `docs/telemetry/report-analysis.md`).** Rama `feature/telemetry-report`, desde `main` en `fed0e39`. Solo documentación: `docs/telemetry/report-analysis.md` y esta entrada. Sin impacto técnico: ni código, ni `uis/`, ni dependencias (`techContext.md` no cambia).

- **Consulta de solo lectura en la demo (autorizada):** 21 filas, 8 de los 15 tipos. `page_viewed` 8, `form_submitted` 4, `form_started` 3, `page_load_recorded` 2, y 1 de `direct_stock_edit_rejected`, `inbound_order_created`, `outbound_order_created` y `stock_threshold_triggered`. Los `tags` no se leyeron.
- **Sin instalar nada:** `uv lock` y `uv export` en una copia temporal fuera del repo. Pandas no se ha ejecutado: lo dicho sobre él viene de leer su código.
- **Hallazgos que no estaban en el ticket:**
  - además de numpy, entran `python-dateutil` y `tzdata`, y numpy con dos versiones en el lock;
  - con Docker, parar la API no genera `client_request_failed`: Next responde 500 (lectura de código, sin ejecutar);
  - cambiar el código con el stack en marcha tira la API hasta reconstruir la imagen (`--reload` y bind mount);
  - `suppressed_count`: una fila con throttle puede ser muchos fallos;
  - `/telemetry` y `/telemetry/report` no están en los enums del contrato.
- **Recomendado:** `analysis.py` real en `services/telemetry/`, copiado junto a `app`; `ResponseCache` con la clave recibida; login por `form_submitted`; eventos de negocio solo en el volumen; dashboard al final. Detalle en el documento, §8.
- **Siguiente:** F1, según el §6 del documento, con sus 4 paradas.

---

## 2026-11-04 — Almacenamiento de telemetría, F1: colector real y tabla `telemetry_events`

**Estado: hecho y verificado por el usuario en el efímero y en la demo; demo migrada el 2026-11-05; integrado en `main` con la PR #30 (`feat: telemetry event storage`; merge `fed0e39`, 2026-11-05).** *Corregido el 2026-11-18: antes decía «PR abierta contra `main`, pendiente de que el usuario suba la captura de Supabase y de la revisión».* Rama `feature/telemetry-storage`. El colector se sustituyó sin tocar `uis/`, `TelemetryEvent`, `event-schemas.json` ni `schemaVersion`, y sin dependencias nuevas.

- **Decisiones del usuario:** D1–D3 y D5–D10, D12 como se recomendaron; D4 = B; D11 en su variante literal (`events: []` → 200 con ceros; más de 50 → los 50 primeros y el resto en `rejected`). Detalle en `docs/telemetry/storage-analysis.md`.
- **Rol de la demo (consultas de solo lectura autorizadas):** `postgres`, `rolsuper = false`, `rolbypassrls = true`, no es miembro de `pg_write_all_data` (sí de `pg_read_all_data`). `anon`, `authenticated` y `service_role` heredan todos los privilegios de una tabla nueva.
- **Hecho:**
  - `app/modules/telemetry/`: `models.py`, `migrate.py`, `collector.py`, `allowlists.py` (copia de 15 eventos, comprobada por la suite); `router.py` y `stock_edit.py` reescritos o ampliados;
  - `TelemetryBatch` laxo y `TelemetryBatchResult`, por debajo de `TelemetryEvent`, que no cambia;
  - `direct_stock_edit_rejected` se guarda con `service='api'` y sigue saliendo a `nexova.telemetry`;
  - documentación: plan §1.6, §2.4, §7.3, §8.3 y §8.4, SPECS Parte H (§45 y §47), README, TESTING, `AGENTS.md`, `docs/telemetry/storage-review.md` y la corrección de `capture-review.md`.
- **Validación:** `unittest` 598 OK, `pytest` 801 passed, `validate_event_schemas.py` OK, el `diff` de C2 sin cambios, `git diff main --stat -- uis/` vacío y sin cambios en dependencias.
- **En PostgreSQL real (efímero, rol sin superusuario):** migración (dry-run, aplicar, segunda sin cambios), `permission denied` en `UPDATE`, `DELETE` y `TRUNCATE`, un rol como el de la demo, las dos negativas, y el colector entero (lote mixto 10/3/7 dos veces, vacío, 51 items, `PUT` → fila `api`, `null` conservados).
- **Verificación del usuario en el efímero:** recorrido real (35 filas), lote mixto 10/3/7 dos veces sin filas nuevas, cuerpos límite de D11 e índices. Después, efímero borrado (contenedor, volumen, red, override y contraseñas).
- **Demo:** 6 sentencias aplicadas; conteos, stock, huellas del inventario y su esquema iguales antes y después. Stack normal sin override después de migrar. Recorrido real del usuario: 21 filas (negocio, técnicos y API), sin lote mixto. **El stock de la demo cambió con ese recorrido** y no se ha restaurado.
- **Cierre:** fecha límite de retención 2027-02-03 (plan §8.3) y tope de `duration_ms` en el plan.
- **Regla nueva del usuario:** nada fuera del repo (procesos, `%LOCALAPPDATA%`, configuración de Docker) sin preguntar. El 2026-11-04 Docker Desktop no arrancaba por sockets huérfanos y el agente renombró carpetas `run` y `docker-secrets-engine` a `*.broken-2026-11-04*`.
- **Pendiente:** la captura de Supabase en la PR y la revisión. La retención sigue sin automatizar: hay que agregar antes de 2027-02-03.

---

## 2026-11-04 — Almacenamiento de telemetría, F0: análisis y decisiones

**Estado: hecho; el usuario tomó las decisiones D1–D12 el mismo día (ver la entrada de F1).** Rama `feature/telemetry-storage`, desde `main` en `8461f34`. Solo documentación.

- **Qué:** [`docs/telemetry/storage-analysis.md`](../docs/telemetry/storage-analysis.md), con el estado verificado, tres opciones para las 8 columnas, los conflictos C1–C16, las decisiones D1–D12, el plan de F1 y la receta de la Fase 3.
- **Por qué:** el ticket sustituye el stub por un colector que guarda en Supabase, y su enunciado no incluye la estructura de la tabla ni el mapeo que anuncia. El esquema es decisión nuestra y hay que justificarlo.
- **Hallazgos que condicionan F1:**
  - la tabla no puede ir en `init_db`: con el stack apuntando a la demo y `--reload`, se crearía en Supabase sin confirmación (C16);
  - `TelemetryEvent` acepta fechas imposibles, `NaN` y `\u0000`, que tirarían el insert de todo el lote (C4);
  - RLS no frena a la API, que conecta como dueña; `REVOKE` no se nota con un superusuario, así que el efímero necesita un rol sin superusuario (C10);
  - `test_architecture.py` prohíbe `re` y el vocabulario del gestor: la allowlist va por Pydantic y solo con los 15 eventos necesarios (§1.4);
  - los 4 obligatorios que emite el frontend se pueden falsificar por la ruta pública, y ahora quedarían guardados (C15).
- **Sin verificar:** el rol real de Supabase y el comportamiento sobre un PostgreSQL real. En F0 se compiló y se probó en SQLite en memoria (§1.5 y §6 del análisis).

---

## 2026-11-03 — Captura de telemetría en el frontend + endpoint stub, F1: implementación

**Estado: hecho y verificado por el usuario en Network; demo migrada; integrado en `main` con la PR #29 (`feat: telemetry event capture`; merge `8461f34`, 2026-11-03).** *Corregido el 2026-11-18: antes decía «PR abierta contra `main`, pendiente de que el usuario suba las capturas y de la revisión».* Rama `feature/telemetry-capture`.

- **Decisiones del usuario (2026-11-03):**
  - D1 «A ligera»: la API calcula y el frontend emite. Las respuestas de Entrada y Salida devuelven lo que solo sabe la API, y el frontend llama a `track()` con eso;
  - `direct_stock_edit_rejected` es la única excepción: lo emite la API (P7), con un emisor mínimo;
  - `min_stock` = `INVENTORY_DEFAULT_MIN_STOCK` (5), sin columna; P1 y P2 quedan para más adelante;
  - P3 con migración solo de `unit_cost`/`currency`, en un Postgres efímero; la base de la demo, solo con su confirmación, antes del merge;
  - el stub acepta cualquier `event_type` del catálogo;
  - D2 los 10 eventos de frontend; D3 fuera; D4–D9 y C4–C9 como se propusieron.
- **Paso 1, stub y configuración:**
  - `POST /telemetry/events` (`app/modules/telemetry/`), público, que responde `200 {"received": N}`;
  - `TelemetryEvent` con las 8 claves del envelope y los patrones del JSON (`[0-9]` en lugar de `\d`, que prohíbe `test_architecture.py`);
  - lotes de 1 a 50 eventos y 64 KiB por ruta (`BodySizeLimitMiddleware.path_limits`);
  - log `api.telemetry` con el número de eventos y sus tipos;
  - `catalog.py` como copia del JSON, comprobada por la suite;
  - `TELEMETRY_ENDPOINT` opcional y validada, sin uso;
  - `NEXT_PUBLIC_TELEMETRY_ENDPOINT=/backend/telemetry/events` en `.env.example` y en `docker-compose.yml` (`:?`). El agente añadió esa línea al `.env` de la raíz del usuario.
  - **Validación:** `unittest` 503 OK y `pytest` 706 passed, en el contenedor efímero; Docker: `config --quiet`, `up -d --build`, `api` healthy, `/backend/health` y el stub por `/backend` → 200, sin secretos en `ui`.
- **Paso 2, `api-client` y `lib/telemetry.ts`:**
  - `lib/api-client.ts`: `keepalive`, `ignoreUnauthorized` (un 401 no borra el token) y `beaconJson` (el único `JSON.stringify` y `sendBeacon`, junto al único `fetch`). Además, un oyente único de fallos de transporte (`setTransportFailureListener`), para que `client_request_failed` no cree un ciclo de imports;
  - `lib/telemetry-api-client.ts`: `NEXT_PUBLIC_TELEMETRY_ENDPOINT` como URL completa; sus propios fallos no se notifican;
  - `lib/telemetry.ts`: `track()` tipado por evento (no `Record<string, unknown>`, que el test estático prohíbe), envelope automático, allowlist en tiempo de ejecución, cola, lote a los 10 s o con 20 eventos, 3 reintentos (1, 2 y 4 s) solo en red, timeout, 5xx y 429, beacon en `visibilitychange: hidden`/`pagehide` y throttle de 60 s con `suppressed_count`;
  - `lib/session-identity.ts` + `normalizeTokenIdentity`: `userId`/`sessionId` desde `sub`/`sid` del JWT, sin guardar nada;
  - `types/telemetry.ts`: los 14 eventos de emisor frontend.
  - **Contrato (D5):** el emisor de `inbound_order_created`, `outbound_order_created`, `stock_threshold_triggered` y `kit_cost_variance_detected` pasa a frontend en el `$comment` del JSON y en los metadatos del plan. Es un metadato, no una propiedad: `1.0.0` no cambia. La prosa del plan va en el paso 5.
  - **Tests:** `tests/telemetry.test.mjs` (`mock.timers`), `tests/telemetry-contract.test.mjs` (con un validador draft-07 mínimo en `tests/support/event-contract.mjs`, que valida contra el JSON real) y reglas estáticas nuevas. `types/telemetry.ts` queda exento de dos reglas que confundían su vocabulario (`DELETE`, `/inventory/...`) con peticiones.
  - **Validación:** `tsc`, `lint`, `build`, `node:test` 551/551, Jest 240/240 y `validate_event_schemas.py` OK.
- **Paso 3, API:**
  - **Respuestas de alta** (`InboundOrderCreated`, `OutboundOrderCreated`, solo en el 201; el listado no los lleva):
    - salida: `stock_before`, `stock_after` (bajo `FOR UPDATE`), `min_stock` (= `INVENTORY_DEFAULT_MIN_STOCK`, 5) y `currency`;
    - entrada: `supplier_key` y `cost_variance`.

    **Desviación del enunciado del usuario:** dijo «`OutboundOrderRead`/`InboundOrderRead` añade», pero el listado no tiene esos valores para órdenes pasadas. Por eso van en subclases de las respuestas de alta. `InboundOrderRead` sí añade `unit_cost` y `currency`, también en el listado.
  - **P3:** `AssetEntry.unit_cost NUMERIC(12,2)` y `currency VARCHAR(3)`, nullable, con `CHECK`; `unit_cost` obligatorio en `InboundOrderCreate` (> 0, 2 decimales); `currency` la pone la API desde la oficina (un `currency` en el body → 422).
    - **Seed:** usa `InboundOrderFields` (sin coste): el CONTEXT no da costes y no se inventan.
    - **Migración:** `python -m app.modules.inventory.migrate [--dry-run]`, idempotente y solo PostgreSQL. Probada en un Postgres efímero (`nexova-telemetry-pg`, `127.0.0.1:55433`) sobre el esquema de `2d5c1d8`: dry-run, aplicar y una segunda ejecución sin cambios; columnas, `CHECK` y RLS comprobados; la fila previa sigue igual, con coste `NULL`. **La demo no se ha tocado.**
  - **P4:** claim `sid` (`uuid4`) en cada token; `read_token_claims` (sin TinyDB).
  - **P9:** `supplier_key` = HMAC-SHA256 del proveedor normalizado (NFKC, casefold, espacios), con `TELEMETRY_SUPPLIER_KEY` (≥ 32, opcional).
  - **P10:** media de las 3 entradas anteriores con coste del mismo activo y proveedor normalizado, con umbral del 10 %, configurable (`TELEMETRY_COST_VARIANCE_*`); 2 decimales con `format` (`round` y `quantize` están prohibidos por `test_architecture.py`).
  - **P7:** `StockEditReporter` vía `app.state`, llamado desde los handlers de 405 y 422 de `core/errors.py`; emisor mínimo en `nexova.telemetry` (una línea JSON); throttle de 60 s por (usuario, plantilla, método). `requestId` propio (P5 pendiente). Excepción a `test_sessions_are_only_opened_inside_get_db` para su lectura del activo: el 405 llega antes de `get_db`.
  - **Validación:** `unittest` 534 OK y `pytest` 737 passed, en el contenedor efímero; los eventos que construiría el frontend desde las respuestas validan contra `event-schemas.json`.
  - **Aviso (paso 3):** el stack de Docker en marcha apunta a la base de la demo, que no tiene las columnas de P3. Hasta migrarla (con confirmación del usuario), las rutas de entradas fallan ahí. Para la verificación se usa el Postgres efímero.
- **Paso 4, instrumentación del backoffice** (los 14 eventos de emisor frontend):
  - **Obligatorios** (`lib/inventory-telemetry.ts`), desde la respuesta 201 en `use-inbound-form`/`use-outbound-form`:
    - `outbound_order_created` + `stock_threshold_triggered` (cruce `>=`/`<`);
    - `inbound_order_created` + `kit_cost_variance_detected`.

    `product_category`/`programme_id` van en `null` (P1 pendiente). No se emiten sin `supplier_key` (API sin clave) ni sin coste.
  - **Formulario de Entrada:** campo «Coste unitario» (obligatorio, coma o punto, 2 decimales; ayuda con la moneda de la oficina). `SelectedAsset` lleva la categoría, solo para la telemetría.
  - **Embudo** (`lib/form-telemetry.ts` + `hooks/use-form-telemetry.ts`): `form_started`, `form_validation_failed`, `form_submitted` y `form_abandoned` (desmontaje y `pagehide` en captura, antes del beacon). Solo en Entrada y Salida; el resto de formularios, pendiente.
  - **Transversal:**
    - `TelemetryProvider` y `PageViewTracker` en el layout (`page_viewed` con 1 s de permanencia y solo plantillas);
    - `page_not_found_viewed` en `not-found.tsx`;
    - `frontend_error_captured` en los dos límites de error (sin pasarles el error);
    - `page_load_recorded` en las 4 páginas de datos (`hooks/use-page-load-telemetry.ts`);
    - `user_logged_out` en `useAuthSession.logout(trigger)`, enviado antes de borrar el token y solo con `sid`;
    - `client_request_failed` desde el oyente de `api-client`.
  - **Tests:** `tests/telemetry-instrumentation.test.mjs` (los obligatorios y el embudo validados contra el JSON, `page_viewed` con `mock.timers` y `parseUnitCost`); fixtures del inventario con las respuestas de alta; dos regex de `production-source` con `category`.
  - **Validación:** `tsc`, `lint` (0), `build`, `node:test` 574/574 y Jest 240/240.
- **Paso 4b, embudo de autenticación (D4):**
  - `useAuthForm(operation, form)` envuelve la operación (`lib/auth-telemetry.ts`) en los 5 formularios de auth. El fallo del login queda en `form_submitted` (`api_rejected` / `network_error`…), sin `login_failed` desde el frontend (es de la API, plan §6.3);
  - sin aviso por campo: el embudo empieza en el primer envío;
  - **Validación:** `node:test` 577/577, Jest 240, `lint` 0 y `build`.
- **Paso 5, plan, esquemas y documentación:**
  - **Plan:** §1.5 (cambios del ticket); D10 anotada; §1.1, §2.4 (stub, reintentos, ids «no confiados», beacon), §2.5, las fichas de los 5 obligatorios (emisor, punto exacto, identidad y prerrequisitos), §8.4 y §9.1; cifras de la cabecera: 38 API / 14 frontend.
  - **JSON:** `$comment` de emisor y prerrequisitos. `1.0.0` no cambia: son metadatos (§5.4).
  - **Validador:** comprueba además las cifras de la cabecera; la mutación 42/10 se detecta.
  - **Documentación:**
    - SPECS: §7, D-AUTH-5, Parte F (§37, §39, §40) y la nueva Parte H;
    - `services/api/README.md` (migración) y `TESTING.md` (534/737);
    - `uis/backoffice/CLAUDE.md` («Telemetría», coste y variables) y su README;
    - `AGENTS.md` (bloque nuevo) e `infra-40-review`;
    - `capture-analysis.md` (decisiones) y `capture-review.md` (nuevo: criterios, eventos y quién los captura, recorrido de Network, migración y pendiente);
    - `techContext.md`.
- **Paso 6, entorno de verificación (2026-11-03):**
  - **Base:** Postgres efímero recreado limpio (`nexova-telemetry-pg`, `127.0.0.1:55433`, red `nexova-telemetry-net`, volumen `nexova-telemetry-pg-data`), con los 6 activos del CONTEXT y sin órdenes: entradas, costes y salidas los crea el usuario.
  - **Stack:** arrancado con un override de Compose fuera del repo (scratchpad de la sesión), que da a `api` la `DATABASE_URL` del efímero y una `TELEMETRY_SUPPLIER_KEY` generada. El `.env` del usuario solo recibió la línea `NEXT_PUBLIC_TELEMETRY_ENDPOINT`.
  - **Humo:** `/backend/health` 200; `PUT /backend/inventory/products/1` → 405 con su `direct_stock_edit_rejected` en `nexova.telemetry`; en el navegador integrado, `/login` sin sesión → un `POST /backend/telemetry/events` (`fetch`) con `page_viewed` → 200 `{"received":1}`.
  - **Recorrido del usuario:** `docs/telemetry/capture-review.md` §3. Para volver a la demo, `docker compose up -d` sin el override, **después** de migrarla (§5.2, con su confirmación).
- **Paso 7, verificación, demo y PR (2026-11-03):**
  - **Network:** verificado por el usuario (lotes, beacon, los 4 obligatorios del frontend, `direct_stock_edit_rejected` y su throttle, sin PII); detalle en `capture-review.md` §3.
  - **Demo:** P3 aplicada con su confirmación. Antes y después, en `READ ONLY`, iguales: conteos (6/5/5), stock, huellas md5 de entradas y salidas, RLS y lo previo; solo 2 columnas y 2 `CHECK` nuevos.
  - **Stack normal:** contra la demo, sin override; `GET /inventory/products`, `/{id}` y `/orders` → 200 por `/backend`, con stock 12/1/0/7/15/0, sin ninguna escritura (la foto final es idéntica).
  - **Limpieza:** Postgres efímero borrado (contenedor, volumen y red), con su override y su contraseña. La imagen `postgres:17.6-alpine3.22` se conserva: ya estaba.
  - **`.env.example`:** añadidas `TELEMETRY_SUPPLIER_KEY`, `INVENTORY_DEFAULT_MIN_STOCK` y `TELEMETRY_COST_VARIANCE_*`, que faltaban.
  - **Pendiente del usuario:** poner `TELEMETRY_SUPPLIER_KEY` en el `.env` de la raíz; sin ella, el stack normal no emite `inbound_order_created` ni `kit_cost_variance_detected`.

---

## 2026-11-02 — Captura de telemetría en el frontend + endpoint stub, F0: análisis y decisiones

**Estado: F0 hecha; el usuario decidió D1–D9 el 2026-11-03 (ver la entrada de F1, arriba).** Rama `feature/telemetry-capture`, desde `main` en `8a23d17`. ~~Sin push.~~ *Corregido el 2026-11-18: integrada en `main` con la PR #29 (merge `8461f34`).* Ningún código.

- **Documento de trabajo:** `docs/telemetry/capture-analysis.md`. El enunciado del ticket no se versiona.
- **Conflictos confirmados entre el enunciado y el plan aprobado (C1–C9):**
  - los 5 obligatorios son de emisor API y el colector rechaza que el cliente los envíe;
  - faltan `unit_cost` y `supplier_key` para `inbound_order_created`, y sin costes `kit_cost_variance_detected` no se puede calcular;
  - `direct_stock_edit_rejected` solo lo ve la API;
  - respuesta `200 {received}` frente a `202 {accepted, rejected}`, y 3 reintentos frente a ninguno;
  - `sessionId` del cliente frente al claim `sid`;
  - la variable va en el `.env` de la raíz y en `docker-compose.yml`, con `/backend`;
  - `sendBeacon` no lleva `Authorization`;
  - el único `fetch`, y un 401 que hoy borra el token.
- **Hallazgos técnicos:**
  - con los datos de hoy, `outbound_order_created`, `stock_threshold_triggered` (con `min_stock` de la configuración) y `direct_stock_edit_rejected` validan el esquema `1.0.0` si los emite la API (`product_category`/`programme_id` en `null`, `currency` derivada de la oficina), aunque §2.5 del plan pide esperar a las columnas;
  - el test estático del backoffice también restringe `unknown`, `JSON.stringify` y `sessionStorage`, así que la firma literal `Record<string, unknown>` del enunciado no pasa;
  - `next/web-vitals` viene con Next 16, sin dependencia nueva;
  - la imagen de la API no contiene `docs/`: la allowlist de P6 tiene que ser un módulo generado;
  - la versión del esquema es global (`SCHEMA_VERSION` del validador).
- **Recomendación:** D1 C (la API emite los obligatorios; C-completo con una migración aditiva y reversible para tener los 5), los 10 eventos de frontend del plan y Web Vitals fuera (§8.1).
- **Validación:** solo documentación. `techContext.md` y `projectbrief.md` no cambian.
- **Pendiente:** las decisiones del usuario y F1 (implementación).

---

## 2026-11-02 — Plan de Telemetría, F1: plan, esquemas y validación

**Estado: F1 hecha, validada e integrada en `main`** con la PR #28 (merge `8a23d17`). *Corregido el 2026-11-02: antes decía «pendiente de la revisión del usuario antes del push y la PR».* Rama `docs/telemetry-plan`. Solo diseño: ningún código de instrumentación.

- **Decisiones del usuario (2026-11-02):**
  - D1 B, D1-a (`null`, nunca un cuarto valor) y D1-b (sin clasificar en este ticket);
  - D2 A, solo con el patrón de slug;
  - D3 con umbral 10 % y media de las 3 anteriores, configurables, y `direction`;
  - D4 `min_stock` 5, `<` y por cruce;
  - D5–D8 A;
  - D9 con HMAC + `inbound_order_id` y retención de 90 días en bruto / agregados sin límite;
  - D10 A, D11 A + B y D12–D14 como se propusieron.
  - Resumen en `docs/telemetry/telemetry-plan.md` §1.4.
- **Entregables:**
  - `docs/telemetry/telemetry-plan.md`: alcance y equivalencias M0–M11, prerrequisitos P1–P10 con su orden, flujo de inventario en 12 pasos con archivo y línea, catálogo, envelope, 52 fichas, entrega, throttle, riesgos, exclusiones y validación;
  - `docs/telemetry/event-schemas.json`: draft-07, envelope común, una definición por evento, `oneOf` raíz, `$comment` con los metadatos y, en los 9 eventos de inventario, un `oneOf` de coherencia oficina–moneda (`valencia`/`EUR`, `miami`/`USD`; `null`/`null` donde la oficina puede faltar);
  - `scripts/validate_event_schemas.py`: librería estándar.
- **Cifras:** 52 eventos, 5 obligatorios y 47 oportunidades, en 10 categorías; 42 los emite la API y 10 el frontend; 13 van por stream y 39 por batch. 43 se pueden emitir sin prerrequisitos de modelo; los 9 de inventario esperan a P1–P3, P7, P9 y P10.
- **Validación:**
  - las 52 frases siguen literalmente la plantilla del enunciado («…, lo que nos permite tomar la decisión de…») y el script lo comprueba;
  - el script, OK (52 eventos, 53 ejemplos), y detecta 13 de 13 mutaciones;
  - `npx --yes ajv-cli@5.0.0` (Node 24.18.0): metaesquema válido, 53 ejemplos `valid` y los dos controles negativos `invalid` (clave fuera de la allowlist y `valencia`/`USD`);
  - la suite `unittest` de `services/api`: 482 OK.
  - Ningún `package.json` ni dependencia nueva.
- **Otros cambios:** fila nueva en la tabla de validación de `AGENTS.md` §4 y en `scripts/README*.md`; estado de `analysis.md` actualizado.
- **Pendiente:**
  - ~~revisión del usuario, push y PR~~ hecho (PR #28);
  - el ticket de captura (F0 en curso, entrada de arriba): P1–P10, la clasificación de activos, el catálogo de programas, los datos semilla del BRIEFING §5 y alinear el indicador «Bajo».

---

## 2026-11-01 — Plan de Telemetría, F0: briefing, inventario de puntos, desajustes y decisiones

**Estado: F0 hecha; el usuario decidió D1–D14 el 2026-11-02 (ver la entrada de F1, arriba).** *Corregido el 2026-11-02: antes decía «pendiente de que el usuario decida D1–D14».* Solo diseño: ningún código de instrumentación. Rama `docs/telemetry-plan`, desde `main` en `390d3aa`. ~~Sin push.~~ *Corregido el 2026-11-18: integrada en `main` con la PR #28 (merge `8a23d17`).*

- **Archivos:**
  - el BRIEFING de telemetría, que se versiona ahora (`docs/proyectos-de-telemetria-plan-captura-almacenamiento-reporte.md`): métricas obligatorias, entidades e identificadores;
  - el documento de trabajo (`docs/telemetry/analysis.md`).
- **Inventario:** puntos de instrumentación con archivo y línea, en la API y en el backoffice, del flujo de inventario y del resto (auth, proveedores, gestor y análisis de incidencias, navegación, abandono, límites de error, timing, 503 y caché). Hoy no se emite ningún evento y no hay cabecera de correlación.
- **Desajustes confirmados (M0–M11):**
  - el BRIEFING describe material de formación e incorporación por programa, y el Hito 5 implementó hardware y material de IT;
  - `product_category` no tiene correspondencia 1:1 con `AssetCategory`;
  - `office` solo difiere en la caja;
  - no existen `programme_id`, coste unitario ni moneda;
  - el umbral es solo `LOW_STOCK_MAX = 5` del frontend.
- **Medido con la app real sobre SQLite (sin Supabase):**
  - `PUT`/`PATCH`/`DELETE /inventory/products/{id}` → 405 **antes de autenticar**, también sin token;
  - `current_stock` en el body → 422 `extra_forbidden` (después de autenticar).
  - Hallazgo lateral: `Allow: GET` en `PUT /inventory/products`, aunque la colección admite `POST`.
- **Decisiones propuestas (D1–D14), las decide el usuario:**
  - `product_category` como campo nuevo;
  - `programme_id` en `Asset`, con un catálogo que no da ninguna fuente;
  - `unit_cost` y `currency` derivada de la oficina;
  - `min_stock` por activo, detectado por cruce en `add_outbound_order`;
  - la definición de `direct_stock_edit_rejected`;
  - `sid` en el JWT y `X-Request-ID`;
  - PII;
  - el emisor (la API para el negocio);
  - JSON Schema draft-07 con validación por librería estándar;
  - criterios de stream/batch y throttle;
  - taxonomía;
  - los prerrequisitos, en el plan.
- **Validación:** solo documentación; sin impacto técnico en el código. Tampoco cambia el negocio en `projectbrief.md`: el BRIEFING es una fuente nueva de contexto, pero no hay herramienta nueva.
- **Pendiente:** las decisiones del usuario, `telemetry-plan.md`, `event-schemas.json` y su validación, y la PR `docs: telemetry design plan`.

---

## 2026-10-31 — Caching y optimización, F1: implementación, medición «después» e informe

**Estado: F1 hecha, verificada e integrada en `main`** con la PR #27 (merge `390d3aa`, 2026-11-01). *Corregido el 2026-11-01: antes decía «pendiente de la revisión del usuario antes del push y la PR».* Rama `feature/caching-optimisation`.

- **Decisiones del usuario (2026-10-31):**
  - D1 A, D2 A (sin la opción B), D3 A con 64 entradas por espacio, D4 y D5 como se propusieron;
  - D6 A, D7 A (D7-B, mejora futura), D8 B;
  - D9 y D10, trabajo futuro; D11 sí.
- **Commits:**
  - `1446a33` caché (`app/core/cache.py`);
  - `248b025` inventario (60 s);
  - `210a5ee` incidencias (30 s);
  - `f6e8d19` `REQUEST_TIMING_LOG` y sin `/health`;
  - `581e269` carga diferida (formulario de alta e `IncidentResults`);
  - `d09f4fa` memo de `SupplierTable`;
  - `a05666b` `scripts/bench_reads.py`;
  - y el de documentación: `CACHING_REPORT.md`, `SPECS.md` Parte G, los README, `AGENTS.md`, `uis/backoffice/CLAUDE.md`, `TESTING.md` y este banco.
- **Validación:**
  - `services/api` en el contenedor efímero: unittest 436 → **482 OK** y pytest 639 → **685 passed**, con mutaciones de las invalidaciones detectadas;
  - backoffice: `tsc`, `lint`, `build`, `node:test` 507 y Jest 240.
- **Medición «después»** (mismo método que F0; TinyDB en un volumen de Docker):
  - **aciertos:** 2,6–4,1 ms en el resumen y los listados filtrados, 13,4 ms en el listado sin filtros (2 MB) y 3,0 ms en el inventario en local;
  - **Supabase, solo GET:** de ~400 ms a 2,4–3,0 ms;
  - **fallos tras invalidación:** iguales al coste sin caché.
- **Frontend:**
  - abrir y cerrar el alta, de 162 y 112 ms a 0 ms;
  - el `useMemo` evita 20–29 ms en los renders de «guardando»;
  - chunks diferidos de 2,1 y 1,6 KB;
  - el hueco reservado no desplaza nada a 375 ni a 1280 px.
- **Limpieza:** contenedores, volúmenes y red de medición borrados; cuentas temporales solo en la TinyDB de pruebas (borrada); `ui` de Docker arrancado de nuevo. Se conserva la imagen `postgres:17.6-alpine3.22`.
- **Pendiente:**
  - ~~revisión del usuario, push y PR~~ (hecho: PR #27);
  - el usuario para el `next start -p 3003` antiguo;
  - D9 (access log de uvicorn con query string), D10 (paginación, pool de Supabase, `auth.json` por petición) y D7-B.

---

## 2026-10-31 — Caching y optimización, F0: medir y proponer

**Estado: F0 cerrada; el usuario decidió D1–D11 el mismo día (ver la entrada de F1, arriba).** Sin ninguna caché implementada y ~~sin push~~ *Corregido el 2026-11-18: integrada en `main` con la PR #27 (merge `390d3aa`, 2026-11-01).* Rama `feature/caching-optimisation`, desde `main` en `9f312e1`.

- **Commits:**
  - `1178ddf`: middleware de timing (`app/core/timing.py`; el brief decía `main.py`, pero la regla de logging de `test_architecture.py` solo admite `core/`);
  - `docs(caching)`: análisis (`docs/caching-analysis.md`) y `scripts/seed_volume.py`.
- **Validación de `services/api`** (contenedor efímero, TESTING §14): unittest 436 → **439 OK**, pytest 639 → **642 passed**. Línea de timing comprobada en `docker compose logs api`.
- **Bases de prueba:**
  - PostgreSQL efímero `postgres:17.6-alpine3.22`, con el esquema creado por el lifespan, y TinyDB en el scratchpad;
  - Supabase de la demo **solo con GET** y `--lifespan off`. La demo tiene hoy 6 activos y **10 órdenes** (antes 7); no se tocó.
  - Todo borrado al cerrar, salvo la imagen de postgres.
- **Volumen sembrado:** 5096 incidencias, 415 proveedores, 126 activos y 30 393 órdenes. Seeder idempotente (segunda ejecución: 0) y con las dos protecciones probadas.
- **Medidas clave:**
  - incidencias, 22–110 ms (lee y valida el archivo entero);
  - inventario en Supabase, ~400 ms fijos por `NullPool`;
  - proveedores, 3–6 ms;
  - `/inventory/orders`, 8,5 MB, con 25,5 s de render en el backoffice;
  - `SupplierTable` se re-renderiza entera al abrir o cerrar el alta (150–372 ms);
  - `next/dynamic` en los candidatos sube el JS inicial unos 0,4 KB;
  - `activeCount` y `upcomingCount` no se recalculan al escribir.
- **Pendiente del usuario:**
  - D1–D11;
  - parar el `next start -p 3003` de la auditoría de rendimiento (PID 28816, vivo desde el 2026-10-28; sin permiso para terminarlo en esta sesión, la medición se hizo en el 3004).

---

## 2026-10-28 — Auditoría de serialización de `services/api` (F0 + F1)

**Estado: hecha, revisada e integrada en `main` con la PR #26 (merge `9f312e1`).** *Anotado al empezar el ticket de caching (2026-10-31): esta entrada se escribió antes del merge.* Rama `feature/serialization-audit`, creada desde `main` en `d987a06` (merge de la PR #25, que este banco no recogía; corregido en la entrada de la auditoría de rendimiento).

- **Documentos:** auditoría en `docs/serialization-audit.md` (32 endpoints, estado original 15 ✅ · 16 ⚠️ · 1 ❌, estado final 32 ✅; decisiones D1–D9; verificación en §9).
- **Decisiones del usuario (2026-10-28):**
  - D1–D5, D7 y D9: las recomendadas;
  - D6 A, con la condición de explicar el reparto: los modelos de entrada del gestor son el contrato publicado y `nexova_shared` la autoridad de validación;
  - D8 B: esquemas de error solo en el gestor; la opción A queda como trabajo futuro.
- **Commits:**
  - `5b0bd38` F0;
  - `29cd134` tests en contenedor;
  - `e452889` auth (`RegisteredUser {id}`, `CurrentUser` sin `is_active`, `ProfileRead` sin ids; normalizadores de las dos apps);
  - `112bed6` proveedores (`SupplierRead`; `Supplier` ya no hereda de `SupplierCreate`);
  - `1384400` gestor (`IncidentRead`, `IncidentListItem` sin `updated_at`, contrato de entrada en OpenAPI, 400 documentado y sin el 422 nativo; backoffice);
  - `0f2ff58` `HealthResponse`, `response_model=None` en la exportación y los `DELETE`, y `test_serialization.py`;
  - y el de documentación de cierre.
- **Tests de la API en un contenedor efímero** (`services/api/TESTING.md` §14): el Control de aplicaciones de Windows bloquea la DLL `_util_cy` de SQLAlchemy en el venv del host. Imagen `nexova-api:latest`, repo montado en solo lectura y dependencias de test fijadas a `uv.lock` solo dentro del contenedor. 415/618 → **436/639**.
- **Frontends:** backoffice `tsc`, `lint`, `build`, `node:test` 505 y Jest 240; tracker `tsc`, `node:test` 55 y `lint` con los 4 errores previos.
- **`/docs` y navegador:** `POST /users`, `GET /auth/me` y `GET /api/incidents` coinciden con sus esquemas; backoffice (login, perfil, guardar, `/suppliers`, `/incident-manager`) correcto. Cuenta temporal borrada con `DELETE /users/{id}` (204, login posterior 401, nada en `auth.json`).
- **No verificado:** el tracker en el navegador (el `.env` no permite `http://localhost:3002` en CORS; no se tocó) y `/register` desde la UI.

---

## 2026-10-28 — Auditoría de rendimiento: H3, H4, R1, medición final y REPORT.md

**Estado: hecha, revisada por el usuario e integrada en `main` con la PR #25 (merge `d987a06`, 2026-10-28).** Rama `feature/perf-audit`. *Anotado al cerrar la auditoría de serialización: esta entrada se escribió antes del merge.*

- **Ajuste tras la revisión (`510434e`):** REPORT.md §4 matiza que la subida de 88 a 100 tras H2 se debe sobre todo a que desaparece el 0,2344, y en parte a la ventana limpia (el 88 de H1 se midió con extensiones).
- **Cuenta de prueba borrada** (2026-10-28, con el OK del usuario). Se borró con la propia API: login con la cuenta, comprobación de que `/auth/me` devuelve su email y `DELETE /users/{id}` (propio) → 204, que borra también el `Profile`. Después, el login de esa cuenta da 401 y `services/api/data/auth.json` ya no contiene su email. El archivo de credenciales del scratchpad se eliminó. «Synthetic ticket 028» sigue en `in_progress` (no se puede restaurar; ver la entrada de H2).

- **Cambio de plan del usuario:**
  - S1 y R2 recortados (documentados como no aplicados);
  - H3, H4 y R1 seguidos y sin mediciones intermedias;
  - medición final con 1 ejecución por caso;
  - el impacto de H3 y H4 se atribuye por sus auditorías y el de H1 y H2 por sus intermedias;
  - REPORT.md es un informe general.
- **H3 (`5823cf7`, `uis/website`): Tailwind precompilado en lugar del Play CDN.**
  - CLI 4.3.3, la misma versión que servía el CDN. Entrada en `src/css/tailwind.css` (`source(none)` y `@source` de los 3 HTML y `src/js/*.js`); salida minificada y versionada en `src/css/styles.css` (17 555 B), enlazada en las 3 páginas (la 404, con ruta absoluta).
  - Las 15 clases del JS y las 151 de los HTML tienen regla.
  - `npx @tailwindcss/cli` a secas no encuentra `tailwindcss`, porque no hay `node_modules` en el árbol. El comando del `uis/website/README.md` nuevo instala el CLI en una carpeta temporal y usa `NODE_PATH`, que `@tailwindcss/node` admite; genera el mismo hash que con `npx`.
  - Sin cambio visual: estilos calculados (50 propiedades) y caja de cada elemento, en 11 estados (3 páginas a 1280 y 375 px, menú abierto, formulario en error y en éxito). 0 diferencias, con un control positivo.
  - También se actualizaron `uis/README.md`, `uis/README.es.md` y la fila del sitio en `AGENTS.md`. `docs/ARCHITECTURE_PROPOSAL.md` no se toca: es una foto histórica.
- **H4 (`1c6bc92`): foto en tamaños adaptados.** `<picture>` con WebP de 768 y 1152 px (43 y 91 KB) más un JPEG de 1152 (98 KB, mozjpeg), generados con `npx sharp-cli@6.1.0`. `sizes` según la rejilla. Se conservan `width`/`height`, `lazy` y el `alt`. El original de 308 KB se queda como fuente; el comando está en el README del sitio.
- **R1 (`bd7d084`, `uis/backoffice`): `components/ui/table-scroll.tsx` (`TableScroll`, `framed` y `className`) en las 7 tablas.**
  - Es solo el contenedor; no es la firma con `caption` y `columns` de `AUDIT.md` §4, que se actualizó con el diseño aplicado.
  - La lista de excepciones del `relative` en `production-source.test.mjs` queda vacía.
  - Una regla nueva exige que `overflow-x-auto` solo esté en el componente, probada con 2 mutaciones.
  - Verificado a 375 px, sin scroll horizontal: `/suppliers`, `/incident-manager`, las 4 de `/inventory` e `/incidents` (con el fixture sintético servido por un servidor temporal en el 3999, desde el scratchpad).
- **Medición final** (usuario, 2026-10-28 19:08–19:25, build de `bd7d084`, 1 ejecución por caso, ventana de invitado sin extensiones, 12 casos con captura y JSON):
  - **Móvil, homogéneo a 412 px:** CLS 0 / 0,003 / 0,001 en las tres vistas con datos, que estaban en 0,373 / 0,136 / 0,135. Performance del backoffice 99 (incident-manager desde 82). En el sitio, FCP 1,9 → 0,9 s, LCP 2,1 → 1,2 s (index) y 2,0 → 1,3 s (application), y el index pasa de 376 a 79 KiB.
  - **Desktop, NO homogéneo:** la ventana medía 870 px en el después, frente a 1526 en el antes, sin emulación en ninguno de los dos lados.
  - **CPU:** el `benchmarkIndex` es un 35–45 % más bajo (2080–2499 frente a 3570–3893). Explica la subida del TBT del backoffice mobile (101–134 ms, todo < 200 ms).
  - **«Clear storage» desmarcado en el sitio:** sin efecto, por el `no-store`.
  - **Residuales desktop, efectos del ancho y no regresiones:**
    - suppliers 0,071: la fila de filtros pasa de línea al llegar el contador (mismo nodo que S5);
    - inventory 0,026: el residual 3 de H1 (el email más ancho que `w-40`).

    Se suma el residual de imagen de H4 (26–45 KiB). Los arreglos posibles quedan como trabajo futuro.
- **Documentación:**
  - `audit/after/runs.md`: guía con el plan final y la regla del ancho de ventana, §3 de la medición final y la prueba del Tab como «no hecha»;
  - `REPORT.md`, nuevo;
  - `AUDIT.md` §3.2, §4 y §5;
  - `audit/skills-findings.md` §7 y §8.
- ~~**Pendiente con el OK del usuario:** borrar la cuenta de prueba de la TinyDB, push y PR.~~ *Corregido el 2026-11-18: la cuenta se borró el 2026-10-28 (ver más arriba en esta entrada) y la auditoría se integró con la PR #25 (merge `d987a06`).*

## 2026-10-28 — Auditoría de rendimiento: H2 (esqueleto del resumen de `/incident-manager`)

**Estado: H2 cerrada** (código en `4039279`, medición en `audit/after/runs.md` §2). Rama `feature/perf-audit`. ~~Sin push.~~ *Corregido el 2026-11-18: integrada en `main` con la PR #25 (merge `d987a06`, 2026-10-28).* **No se empieza H3 hasta que el usuario revise esta medición.**

- **Medición de H2** (`audit/after/steps/H2/incident-manager-mobile.json`, ventana de invitado, 0 peticiones `chrome-extension://`):
  - **Perf** 82 → **100** (88 en H1);
  - **CLS** 0,373 → **0** (0,0000449; 0,240 en H1);
  - **FCP** 0,6 s (625 ms; 58 ms observado), como en el antes: confirma que el 0,9 s de H1 fue por las extensiones;
  - **`layout-shifts`:** desaparecen el 0,2344 del listado y también el 0,0052 de los filtros (no es un redondeo). Solo queda un `dd.tabular-nums` del resumen (0,0000449, al cambiar «—» por el número).
- **Accessibility de H1, comprobada por el usuario en el DOM servido** (JavaScript desactivado en `/suppliers`): `<div aria-hidden="true" inert class="invisible …">` con 6 `<span>` sin `href`, `span.w-40` y el botón `disabled` con `tabindex="-1"`. **Panel Accessibility de DevTools: no consultado. Prueba del Tab: no hecha** (confirmado por el usuario el 2026-10-28).
- **«Synthetic ticket 028», sin restaurar:** el ciclo de vida no permite `in_progress → open` (`ALLOWED_TRANSITIONS` en `nexova_shared`, `INCIDENT_TRANSITIONS` en el frontend). No se forzó el archivo. Los totales del resumen difieren del antes: `open` 26 en lugar de 27 e `in_progress` 2 en lugar de 1, con el mismo total (97). No afecta al CLS: mismas 97 filas y mismas 19 filas del resumen. Documentado en `audit/after/runs.md`.
- **Cierre:** 3003 parado, build sin variables (rewrites vacíos) y `docker compose start ui` (website 200; `/backend/health` OK en el 3001).

- **Decisiones de la revisión de H1 (usuario):**
  - no se repiten las 2 ejecuciones de H1: el CLS no depende de las extensiones, y la contaminación queda documentada en `audit/after/runs.md`;
  - S1, R1 y R2 van sin medición intermedia;
  - se mide en una ventana de invitado de Chrome, y en cada JSON se comprueba que no hay peticiones `chrome-extension://`.
- **Código (`uis/backoffice`):**
  - **`hooks/use-incident-summary.ts`:** lo puro va junto al reducer: `SummaryDisplay` (`count: number | null`), `SUMMARY_PLACEHOLDER` (una fila por valor de `INCIDENT_STATUSES`/`CATEGORIES`/`ORIGINS`/`BRANCHES`, sin números ni total) y `summaryDisplay(summary)`.
  - **`components/incident-manager/incident-summary-panel.tsx`:** en la primera carga pinta la misma rejilla y las mismas `CountList` con `display`: «—» en un `<dd aria-hidden>` y «Cargando resumen…» (`role="status"`, con un spinner `sm`) en el sitio del total. Sin cambios en el error aislado, en la recarga tras un cambio de estado (con la opacidad de siempre), en el listado, en los filtros (S5) ni en la API.
  - **`uis/backoffice/CLAUDE.md`:** la regla del esqueleto y su residual, en «Resumen».
- **Tests:**
  - 3 nuevos en `tests/use-incident-manager.test.mjs`: las filas del esqueleto salen del vocabulario (una por valor, en orden, `count` `null` y sin total); coinciden con las de un resumen normalizado a partir de `summaryBody` (claves literales de la API); y `summaryDisplay` elige entre esqueleto y resumen;
  - mutaciones de control: falta una categoría (2 fallos) y números a 0 en lugar de `null` (1 fallo).
- **Validación:** `tsc` y `lint` limpios; `build` desde PowerShell, sin `Program Files` en los chunks; `node:test` 502/502; Jest 239/239.
- **Verificación en el navegador, con el build de producción en el 3003.** El resumen se retuvo envolviendo `window.fetch` y navegando dentro de la app desde `/suppliers` (Next llama a `fetch` con un `URL`: el envoltorio tiene que aceptarlo, o la navegación pasa a ser completa).
  - **Altura del panel, cargando frente a cargado:**
    - a 1024 px, 298 frente a 298 px, con el listado en 605 en los dos casos;
    - a 375 px, 654 frente a 654 px, listado en 1057;
    - a 412 px, 654 frente a 654 px, listado en 1037;
    - 0 `layout-shift` al llegar los datos.
  - **Fallo aislado** (resumen con 500 simulado; también por *timeout* al retenerlo demasiado): aparece el aviso con «Reintentar resumen» y el listado sigue funcionando (97 filas; filtro `open` → 27). Es el residual conocido: el panel pasa a 206 px a 412 (−448, el listado sube de 1037 a 589) y a 202 px a 1024 (−96, de 605 a 509). «Reintentar resumen» lo recupera.
  - **Cambio de estado:** «Synthetic ticket 028» pasó de `open` a `in_progress` en la TinyDB de desarrollo. El resumen se recarga (`open` 27 → 26, `in_progress` 1 → 2) sin errores; el panel sigue en 654 px y no hay `layout-shift`. **El dato de la TinyDB queda cambiado**, pero el listado sigue teniendo 97 filas.
  - **A 375 y 412 px:** sin scroll horizontal.

## 2026-10-28 — Auditoría de rendimiento: medición intermedia de H1 y cambio de plan

**Estado: H1 cerrada** (código en `4e23d91`, arreglo de CRLF en `126d067`, medición en `audit/after/runs.md` §2). Rama `feature/perf-audit`. ~~Sin push.~~ *Corregido el 2026-11-18: integrada en `main` con la PR #25 (merge `d987a06`, 2026-10-28).* **No se empieza H2 hasta que el usuario revise esta medición.**

- **Cambio de plan del usuario:**
  - **Intermedias:** tras cada corrección, 1 sola ejecución en la URL clave, solo el JSON:
    - H1: `/suppliers` mobile e `/incident-manager` mobile;
    - H2: `/incident-manager` mobile;
    - H3: `/` mobile;
    - H4: sin intermedia.
  - **Medición final:** el control del login, inventory/products, suppliers desktop y el resto, con 12 casos, 3 ejecuciones y capturas.
  - **Lectura del agente, confirmada después por el usuario:** S1, R1 y R2 tampoco tienen intermedia; se cubren en la final.
  - **Dónde consta:** `audit/skills-findings.md` §7, `AUDIT.md` §5 y la guía de `audit/after/runs.md` §1.
- **Medición de H1** (`audit/after/steps/H1/`, 2 JSON, Lighthouse 13.4.1, URLs correctas):
  - **suppliers mobile:** CLS 0,136 → **0,003** y Perf 95 → 100;
  - **incident-manager mobile:** CLS 0,373 → **0,240** y Perf 82 → 88;
  - en `layout-shifts` desaparece el `main.mx-auto` de 0,1337 y los demás quedan igual. El 0,2344 del listado queda para H2.
- **El FCP sube de 0,6 a 0,9 s en los dos casos por las condiciones de la medición, no por H1:**
  - las dos ejecuciones tienen 3 extensiones de Chrome activas (`eppiocem…`, `gighmmpi…`, `npclhjbd…`); `eppiocem…` inyecta 5 scripts (20 624 B) antes del FCP, más un `ad-blocker/content.js` de unos 115 ms de CPU;
  - el FCP observado pasa de 93 a 188 ms y de 60 a 178 ms;
  - en el antes no había ninguna extensión (0 peticiones `chrome-extension://` en los 12 JSON);
  - la caché, el TTFB y el *throttling* son iguales. H1 añade 1794 B al HTML (`resourceSize`), pero el `transferSize` del documento es el mismo (373 B);
  - repetir las 2 ejecuciones sin extensiones lo decide el usuario. La guía de `audit/after/runs.md` exige ahora incógnito sin extensiones y comprobarlo en el JSON.
- **Accessibility de DevTools:** **no verificado**. El usuario aún no lo ha confirmado (sus mensajes dejaban el marcador sin rellenar).
- **Build siempre desde PowerShell**, en la guía de `audit/after/runs.md` §1: Git Bash convirtió `/backend` en `C:/Program Files/Git/backend`.
- **Cuenta de prueba de la TinyDB de desarrollo** (creada para verificar H1, con credenciales solo en el scratchpad de la sesión): **se mantiene hasta la medición final y se borra al cerrar el ticket, con la confirmación del usuario.**
- **Cierre:** 3003 parado, `npm run build` sin variables (rewrites vacíos en el `routes-manifest`) y `docker compose start ui` (website 200; `/backend/health` OK en el 3001).

## 2026-10-27 — Auditoría de rendimiento: H1 (espacio reservado de la navegación)

**Estado: hecho** (código en `4e23d91`; medición intermedia y cierre en la entrada de arriba). Rama `feature/perf-audit`. ~~Sin push.~~ *Corregido el 2026-11-18: integrada en `main` con la PR #25 (merge `d987a06`, 2026-10-28).*

- **Código (`uis/backoffice`):**
  - **`lib/auth-routes.ts`:** función pura `headerNavMode(pathname, status)` → `session` | `reserved` | `access` | `none`. Es `reserved` en `initializing`/`checking` solo si `routeAccess(...) === 'wait'`.
  - **`components/ui/nav-link.tsx`:** `NavLinkPlaceholders` (contexto). Dentro, cada `NavLink` se pinta como `<span>` con las mismas clases y el mismo texto, sin `href`.
  - **`components/auth/account-nav.tsx`:** la pieza `SessionLinks({ placeholder })` tiene la única lista de enlaces. La rama `reserved` es un `<div aria-hidden="true" inert className="invisible …">` con `SessionLinks placeholder`, un hueco `w-40` en el lugar del email y el mismo `Button` deshabilitado con `tabIndex={-1}`.
  - **Sin tocar:** el guard, `use-auth-session.ts` y la estrategia de sesión (D10, AUTH-02).
  - **Por qué un contexto y no una prop en cada `NavLink`:** el test del único enlace «Inventario» exige el literal `<NavLink href={INVENTORY_PRODUCTS_PATH} activePrefix={INVENTORY_PATH}>`, sin otros props.
- **Tests:**
  - Jest, en `__tests__/auth/auth-routes.test.ts`: los casos de `headerNavMode` (`auth-routes.ts` sigue al 100 %);
  - `tests/production-source.test.mjs`: una regla nueva, «la navegación reservada es invisible, inerte y sin enlaces». La hacen fallar 4 mutaciones: sin `placeholder`, sin `inert`, un `NavLink` en la rama y el `NavLink` sin `span`.
- **Validación:**
  - `tsc` y `lint` limpios;
  - `build` correcto;
  - Jest, 239/239;
  - `node:test`, 496/499.

  Los 3 fallos de `node:test` son de `tests/inventory-contract.test.mjs` (categorías, oficinas y tipos de salida) y **ocurren igual sin H1** (comprobado con `git stash`). La regex del test esperaba `\n` tras `class X(StrEnum):`, y en esta copia de trabajo `services/api/app/modules/inventory/vocabulary.py` tiene finales CRLF (`core.autocrlf=true`; el índice está en LF).

  **Corregido en un commit propio, aprobado por el usuario** (`test(backoffice): el contrato del inventario tolera finales de línea CRLF`): `\r?\n` en la regex de `backendEnum`. Solo cambia el test; no toca código de producción ni invalida el build de H1 del 3003.
  - el contrato pasa 7/7 con `vocabulary.py` en CRLF y en LF;
  - la mutación de control (`'hardware'` alterado en `types/inventory.ts`) hace fallar 1 test;
  - `node:test` completo vuelve a 499/499.
- **Medición intermedia:** pendiente. El usuario avisa cuando los 5 JSON estén en `audit/after/steps/H1/`. La comprobación de la vista Accessibility de DevTools también está pendiente: no se anota nada hasta que el usuario la confirme.
- **Verificación con el build de producción en el 3003** (variables desde PowerShell; desde Git Bash, MSYS convirtió `NEXT_PUBLIC_API_URL=/backend` en `C:/Program Files/Git/backend` dentro del bundle, así que el build se repitió desde PowerShell):
  - `curl.exe` sin token: el HTML de `/suppliers` ya trae la navegación reservada (6 `span`, el hueco y el botón deshabilitado), sin más `href` en la cabecera que el de la marca (`/`), que ya estaba. `/login` no cambia;
  - Network: con token, en `/suppliers`, ninguna precarga `_rsc` antes de `/backend/auth/me`; las de las rutas protegidas solo aparecen después, con los enlaces reales. Sin token, las únicas precargas son `/login`, `/register`, `/forgot-password` y `/`, esta última del enlace de la marca y anterior a H1;
  - foco: con el HTML del servidor sin scripts, el botón reservado no recibe el foco (`inert`) y el enlace de la marca sí. La vista Accessibility de DevTools no se pudo comprobar desde las herramientas del agente (su árbol no aplica `aria-hidden`, comprobado con un control); queda para el usuario;
  - altura de la cabecera reservada frente a la final: 134,4 frente a 134,4 px a 1024 px de ancho, y 170,4 frente a 170,4 px a 375 y 412 px;
  - AUTH-02: login incorrecto (aviso, sin token), login correcto, logout (token borrado, `/login`, cabecera pública de 52,8 px), sin token → `/login`, token manipulado → 401 en `/auth/me`, token borrado y `/login`;
  - a 375 px, sin scroll horizontal en las tres vistas;
  - para la verificación se creó una cuenta de prueba en la TinyDB de desarrollo, con credenciales generadas en el scratchpad de la sesión, fuera de la repo.

## 2026-10-27 — Auditoría de rendimiento: revisión de F2 y F3 (`AUDIT.md`)

**Estado: F3 hecha.** Rama `feature/perf-audit`. ~~Sin push.~~ *Corregido el 2026-11-18: integrada en `main` con la PR #25 (merge `d987a06`, 2026-10-28).* Solo documentación: no se ha tocado código de las apps. **Siguiente: H1.**

- **Revisión de F2 (decisiones del usuario, ya en `audit/skills-findings.md` §3, §7 y §8):**
  - **§8.1:** H4 sigue como requerida, en último lugar. En `REPORT.md` se dirá que su impacto es en bytes, no en la puntuación.
  - **§8.2:** S2 sigue como sugerencia.
  - **§8.3, H1 aprobado con una condición:** la navegación reservada se pinta con `<span>`, con las mismas clases y el mismo texto, `invisible`, `aria-hidden` e `inert`, sin `Link` ni `href`. Así Next no precarga rutas protegidas y no hay enlaces protegidos en el HTML sin sesión. La pieza compartida de `account-nav.tsx` elige con una prop entre enlace y `span`; el test del único enlace «Inventario» debe seguir pasando. Se verifica en Network, con el build de producción: ninguna precarga de esas rutas antes de que `/auth/me` responda.
  - **H3:** el comando del CSS se documenta en un `uis/website/README.md` nuevo, que se crea en el commit de H3. Motivos: la regla pide un README por app y el sitio no lo tenía, y el paso de generación es solo de esta app. `uis/README.md` sigue como índice y se corrige su fila del sitio («Play CDN, no build step»).
  - **S1:** se aplica tras H3, en su propio commit, si sigue teniendo sentido.
  - **Orden final:** H1 → H2 → H3 → H4 → S1 → R1 → R2 → medición final.
  - **Mediciones:**
    - tras cada paso, 1 ejecución por caso afectado; solo el JSON, en `audit/after/steps/<paso>/`, sin capturas;
    - la medición final, completa (12 casos, 3 ejecuciones, capturas y JSON en `audit/after/<app>/<página>/`);
    - la fila `audit/` de `.agents/rules/monorepo-structure.md` lo recoge.
- **F3 — `AUDIT.md` (raíz, nuevo):**
  - **Contenido:**
    - §1, alcance y método, con por qué esas páginas (`/` y `/incidents` del backoffice no se miden), el criterio y las limitaciones;
    - §2, los 12 casos con enlace a cada captura;
    - §3, H1–H4 con su causa raíz (en H1, la cuenta de la geometría: la víctima es `main` y la causa es la cabecera) y, en breve, S1–S5, N1–N2 y X1–X4;
    - §4, la refactorización;
    - §5, el plan.
  - **Refactorización, verificada en el código:**
    - **R1 (`components/ui/table-scroll.tsx`):** 4 tablas con el mismo armazón y `px-3 py-2 font-semibold` repetido 25 veces. A `supplier-table.tsx` le falta `relative`, que la lista de excepciones del test (`production-source.test.mjs:413-418`) lleva como pendiente. Las 3 tablas de `/incidents` quedan fuera (otro estilo). Hay que ajustar el test de `:354`;
    - **R2 (`hooks/use-inventory-list.ts`):** `use-inventory-assets.ts` y `use-inventory-orders.ts`, de 159 líneas cada uno, solo difieren en nombres. Los envoltorios conservan su API: los 6 componentes de activos y el del historial no cambian;
    - **R3 (de F0, candidato, no se aplica):** la lista de errores por campo de los avisos se repite en `supplier-error.tsx:73-77`, `incident-error.tsx:78-84` y también en `auth-error.tsx:91-95`. Sería `components/ui/field-error-list.tsx`, genérico en el tipo de campo, con su `Record` de etiquetas. No se aplica porque no toca ninguna métrica y amplía el riesgo de AUTH-02. El R3 de F0 no constaba en la repo (era otra sesión); el usuario lo recuperó al revisar F3 y se añadió en un commit propio de documentación;
    - **R4 (candidato, no se aplica):** el bloque «Cargando…» es idéntico en 4 vistas. Se identificó en F3;
    - **R5 (descartado):** la cabecera (87 líneas) y el pie (25) se repiten en los 3 HTML del sitio. Solo se compartirían inyectándolos con JS (empeora el SEO y añade CLS) o con un build (reestructura).
- **Sin impacto técnico:** no cambia código de las apps; `techContext.md` no se toca.

## 2026-10-27 — Auditoría de rendimiento: F2 (skills)

**Estado: hecha y revisada por el usuario** (decisiones en la entrada de arriba). Instalación comiteada en `8871787` y hallazgos en `audit/skills-findings.md`. Rama `feature/perf-audit`. ~~Sin push.~~ *Corregido el 2026-11-18: integrada en `main` con la PR #25 (merge `d987a06`, 2026-10-28).* La sesión de la instalación no detectaba skills nuevas en `.claude/skills/` (`Unknown skill: core-web-vitals`); los pasos 3–5 se hicieron tras reiniciarla.

- **D4, decidida tras F1:** la imagen sobredimensionada (`uis/website/src/img/ambiente-trabajo-nexova.jpg`) se corrige solo si la skill la señala como causa de una auditoría fallida (criterio de «requerida»). En ese caso, en una fase de corrección posterior, con `npx sharp-cli@<versión fija>` puntual y sin añadir dependencias.
- **Paso 1 — ensayo en el scratchpad, fuera del repo:**
  - **CLI:** `skills` 1.7.4 con `DISABLE_TELEMETRY=1`. El CLI lo respeta: `dist/cli.mjs` desactiva la telemetría con `DISABLE_TELEMETRY` o `DO_NOT_TRACK`.
  - **Flags reales:** existen `-a/--agent`, `--copy`, `-s/--skill`, `-y` y `-l/--list`.
  - **Qué crea:** con `-a claude-code --copy`, solo `.claude/skills/<skill>/` (`SKILL.md` y `references/`), sin enlaces simbólicos y sin `.agents/`, más un `skills-lock.json` en la raíz.
  - **Revisión del contenido:** 7 archivos Markdown, unos 48 KB. No hay scripts ni nada que se ejecute, y ninguna instrucción pide acciones fuera del análisis de rendimiento. Solo contienen enlaces a documentación y fragmentos de ejemplo (un service worker, `sendBeacon` para RUM, `PerformanceObserver`). RUM.md pide autorización antes de añadir telemetría.
  - **Conflicto con nuestras reglas:** MEASUREMENT.md propone el CLI de Lighthouse o PageSpeed como alternativa. Aquí no se usan.
  - **Origen:** `addyosmani/web-quality-skills` en `afa8da942115f2961fdbfa80807ea0b232ff6c00` (merge de la PR #19, «web-quality-skills-v2», 2026-08-24). Los 7 archivos son idénticos a los de ese commit en GitHub, salvo los finales de línea (CRLF en la copia).
- **Paso 2 — instalación en el repo:**
  - **Ubicación:** `.claude/skills/core-web-vitals/` y `.claude/skills/performance/`, como copias. `.agents/skills/` y los `package.json` siguen sin cambios (comprobado con md5), y `.gitignore` no excluye `.claude/`.
  - **`skills-lock.json` no se versiona:**
    - solo guarda el repositorio, la ruta y un `computedHash` del contenido, sin SHA ni ref, así que no documenta la versión;
    - restaurar con él (`experimental_install`) descargaría el `main` de ese momento;
    - además, sería un archivo nuevo en la raíz fuera de la convención de carpetas.

    La evidencia del origen es el SHA del cuerpo del commit, junto con los dos `computedHash`.
- **Paso 3 — ejecución de las skills:**
  - `core-web-vitals` y después `performance`, invocadas con la herramienta de skills, leyendo también `CLS.md` y `LCP.md`. `INP.md` no aplica: TBT máximo de 80 ms y ninguna interacción lenta;
  - evidencia: solo los 12 JSON de `audit/before/`, sin volver a medir y sin CLI de Lighthouse ni PageSpeed;
  - desviaciones del flujo de las skills, documentadas en `skills-findings.md` §1: sin CrUX (local) y sin traza nueva; las causas que no confirma el JSON van como «causa probable».
- **Paso 4 — `audit/skills-findings.md`** (nuevo):
  - **Requeridas:**
    - **H1**, la cabecera del backoffice crece al validarse la sesión. `AccountNav` devuelve `null` en `initializing`/`checking` y después pinta 8 elementos: 53 → 170 px en mobile (0,936 × 117/823 ≈ 0,133, la cifra medida) y 53 → 134 px en desktop (el 0,032). La corrección reserva la navegación invisible e inerte en las rutas protegidas; no toca el guard (D10);
    - **H2**, el resumen de `/incident-manager` pasa de una fila «Cargando resumen…» a 4 listas apiladas en mobile (0,2344). La corrección reserva las filas desde el vocabulario, porque `readCounts` garantiza una por valor;
    - **H3**, el Play CDN de Tailwind (D3);
    - **H4**, la foto (D4), como caso límite.
  - **Sugerencias:**
    - S1, `logo.svg` sin dimensiones o sin `fetchpriority`; se decide tras H3;
    - S2, el CSS bloqueante del login (caso límite: la skill exige un *render delay* largo y hay 71 ms; `inlineCss` es experimental);
    - S3, los polyfills: el chunk `0zutzion2550z.js` empieza con el `polyfill-module` de Next, no con código de la app. No es accionable;
    - S4, `validations.js` sin minificar;
    - S5, los desplazamientos residuales de los filtros.
  - **Documentados sin corrección:** N1, el *render delay* por el guard (D10), y N2, el hueco FCP→LCP del login, que es un artefacto de la simulación (observado FCP = LCP = 78 ms).
  - **Descartados:** X1–X4, los artefactos del servidor local.
  - **Orden propuesto (§7):** H1 → H2 → H3 → H4, con las URLs y los modos que se vuelven a medir tras cada uno. Tres decisiones abiertas para el usuario (§8).
- **Regla:** `.agents/rules/monorepo-structure.md` (fila `audit/`) admite ahora `skills-findings.md` en la raíz de `audit/`.
- **Sin impacto técnico:** no cambia código de las apps; `techContext.md` no se toca.

## 2026-10-27 — Auditoría de rendimiento de los dos frontends: F0–F1

**Estado: hecha (F0–F1); integrada en `main` con la PR #25 (merge `d987a06`, 2026-10-28)**, en `feature/perf-audit`, creada desde `main` en `6877599`. *Corregido el 2026-11-18: antes decía «en curso (F1 hecha) … Sin push».*

- **F0 — análisis y decisiones del usuario:**
  - **Ubicación:** `AUDIT.md`, `REPORT.md` y `audit/` en la raíz. `audit/` queda como carpeta de evidencias en `.agents/rules/monorepo-structure.md`.
  - **Medición:** solo en local, sin Netlify ni URLs públicas, con el panel Lighthouse de Chrome DevTools, que ejecuta el usuario (nunca el CLI de Lighthouse).
  - **Correcciones y refactorizaciones aprobadas:**
    - **D3:** Tailwind precompilado con su CLI en lugar del Play CDN. El CLI escanea también `src/js/*.js`, la versión va fijada y el antes/después se compara en desktop y a 375 px.
    - **R1:** `components/ui/table-scroll.tsx`.
    - **R2:** un hook genérico de carga de listados bajo `use-inventory-assets` y `use-inventory-orders`.
  - **D10:** la cascada del guard de autenticación se documenta como causa, pero no se corrige.
  - **Pendiente de instalar:** las skills core-web-vitals y performance, en F2.
- **F1 — medición inicial**, registro completo en `audit/before/runs.md`:
  - **Entorno:**
    - el sitio con `node uis/serve-website.mjs` en el 3000;
    - el backoffice con `npm run build` + `npm run start -- -p 3003`; `API_INTERNAL_URL` y las `NEXT_PUBLIC_*` solo en la sesión de PowerShell;
    - el contenedor `ui` parado durante la medición;
    - commit medido `fb3cb15`.
  - **Herramientas:** Lighthouse 13.4.1 y Chrome 155; `@tailwindcss/browser@4` resuelve a la 4.3.3.
  - **Alcance:** 12 casos en `audit/before/<app>/<página>/<página>-<modo>.{png,json}`. Son los 8 previstos más el login en frío y suppliers e inventory/products en mobile. `audit/after/` mantiene la misma estructura.
  - **Comprobado en los 12 JSON:**
    - `finalDisplayedUrl` es la URL pedida, sin redirección a `/login`;
    - el `formFactor` es el esperado;
    - el `benchmarkIndex` va de 3569,5 a 3892,5;
    - la Performance no varía más de 1 punto entre ejecuciones.
  - **Discrepancia sin efecto:** el JSON de suppliers desktop es de las 23:52:20 y no de la ejecución anotada a las 23:51:14; sus cifras son idénticas.
  - **Fuera de umbral:**
    - incident-manager mobile: Perf 82 y CLS 0,373;
    - suppliers mobile: CLS 0,136;
    - inventory/products mobile: CLS 0,135.

    El sitio no incumple ningún umbral (LCP mobile máximo 2,1 s). La parte del criterio que depende de la skill queda para F2–F3.
  - **Material para F3** («Observado, sin causa raíz todavía»):
    - el script del CDN bloquea el render (hasta 1150 ms estimados en mobile);
    - la foto de 1920×1156 se muestra a 576×347;
    - en index desktop, el LCP es `logo.svg`, sin `width`/`height`;
    - en mobile, las tres vistas del backoffice repiten el mismo desplazamiento de `main` (0,1337);
    - en incident-manager, la sección del listado añade 0,234 más;
    - en desktop, 0,032, con `main` en incident-manager y el header en las otras dos vistas;
    - en el login mobile, el hueco FCP→LCP de 900 ms solo aparece en la simulación.
  - **Artefactos del servidor local**, documentados y no corregidos: compresión, `no-store`, HTTP/1.1 y TTFB.
  - **Cierre:**
    - servidores parados;
    - `uis/backoffice/.next` reconstruido sin variables (rewrites vacíos en el `routes-manifest`);
    - `docker compose start ui` (website 200; `/backend/health` OK).
  - **Siguiente:** F2 (skills), F3 (`AUDIT.md`) y después una corrección por commit, volviendo a medir la misma URL.
- **Memory-bank:** se corrige la entrada de #infra-40, que seguía como «pendiente de PR».

## 2026-10-22 — #infra-40 (Docker para desarrollo; el despliegue en el VPS quedó fuera): F0–F7

**Estado: integrado en `main` con la PR #24 (merge `6877599`, 2026-10-25).** Historial: F0 y F1 en `6a49d6f`, F2 en `daede5e`, F3 en `0883f3d`, F4 en `cbeac39`, el tracker en `fe56224`, F5 en `f498ef5` y F7 en el commit `docs(infra-40)`; sin F6; sin push de F7), en `feature/docker-dev-env`, creada desde `origin/main` y actualizada con fast-forward a `db76772` (merge de la PR #23, el memory-bank del inventario). Al traer ese merge, `git stash pop` dio conflicto en esta entrada; se resolvió dejándola encima de la del 2026-10-21 (después, el stash ya aplicado se borró con `git stash drop`).

- **F0 — análisis, aprobado por el usuario con cambios:**
  - equivalencias del ticket: `uis/website` es HTML estático, no Next.js; `/services` es `services/api`;
  - comprobado: Docker 29.7.2 y Compose v5.5.0 (`additional_contexts` desde 2.17); `node:24-alpine` y `python:3.14-slim` existen (amd64 y arm64); las 28 dependencias de `uv.lock` sin el grupo dev se resuelven solo con wheels para Linux x86_64 y CPython 3.14 (también `psycopg2-binary` 2.9.13); en Next 16.3 los rewrites de `next.config` se cargan al arrancar `next dev` y, con `next start`, salen del `routes-manifest.json` de `next build`; recarga en Docker con `watchOptions.pollIntervalMs` (Turbopack) y `WATCHPACK_POLLING` (vigilante de Next);
  - decisiones del usuario: D1 con un script `http` de Node para el website (la `busybox` de Alpine se compila sin `httpd`), D2 sin tocar CORS (`localhost:3001` sigue para el tracker fuera de Docker), D3 con build args en producción, D4–D7 como las propuso, y las fases F1–F7 del plan;
  - pendiente: el motor de Docker Desktop no arranca en la máquina del usuario (el backend falla al crear `sailor-ingest.sock`), que lo arregla él; sin motor no se ha ejecutado `busybox --list` ni verificado el polling.
- **F1 — base:**
  - **Fin de línea:** el índice está entero en LF (449 `i/lf`, 22 `i/none`, 2 `i/-text`, 0 CRLF); el CRLF solo está en la copia de trabajo (258 `w/crlf`) por `core.autocrlf=true`. `.gitattributes` nuevo, solo con `*.sh text eol=lf` y `Dockerfile text eol=lf`; no hacía falta renormalizar (no existía ninguno). `.dockerignore` no entra: Docker quita el `\r` de cada patrón (`TrimSpace` en `moby/patternmatcher`). El `.env` con CRLF queda por verificar en F4.
  - **`.env.example` en la raíz** (sin secretos): las 12 variables que lee la API, agrupadas como en `services/api/.env.example`, más `API_INTERNAL_URL=http://api:8000` (variable solo de servidor para el rewrite; sin `NEXT_PUBLIC_` para no incorporarse al JavaScript del navegador), `NEXT_PUBLIC_API_URL=/backend`, `NEXT_PUBLIC_INVENTORY_API_URL=/backend` y, comentada como el resto del trío de Resend, `PASSWORD_RESET_URL=http://localhost:3001/reset-password`. El aviso sobre los valores con `$` queda pendiente de verificar en F4. Comprobado: `.env` de la raíz ignorado (`.gitignore:6`), `.env.example` no (`.gitignore:11`), y ningún `.env` en el historial (`git log --all -- .env '**/.env'`: 0 commits).
  - **`services/api/requirements.txt`:** `uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt` desde `services/api` (la cabecera de `uv` recoge el comando); 28 paquetes con hashes; sin `nexova-incident-analyzer` ni `nexova-shared` (no están en `uv.lock`). `uv.lock` y `pyproject.toml` sin cambios.
  - **Corrección tras la revisión del usuario:** `PASSWORD_RESET_URL` estaba activa y `RESEND_API_KEY` y `EMAIL_FROM` comentadas; `config.py` exige las tres juntas o ninguna (`ConfigError`), así que con solo `JWT_SECRET_KEY` y `DATABASE_URL` la API no habría arrancado. Ahora va comentada, con el mismo valor. Comprobado cargando las variables activas del archivo en `Settings.from_env` (con valores ficticios en las dos obligatorias) más `require_auth()` y `require_database()`: sin error.
  - **Para F2:** `requirements.txt` lleva hashes, así que `uv pip install -r` exige hash en cada requisito; los dos paquetes locales (`packages/shared` y `packages/incident-analyzer`) se instalan en un comando aparte, sin dependencias.
  - **Para F4:** comprobar que, con el bind mount, las `NEXT_PUBLIC_*` del entorno de Compose ganan al `uis/backoffice/.env.local` del host; si ganara `.env.local`, el navegador iría a `localhost:8000`.
  - **Para F5:** comprobar que `requirements.txt` sigue a `uv.lock` exportando al scratchpad y comparando con `diff`.
- **F2 — imagen de la API (2026-10-23), con Docker Desktop ya en marcha:**
  - **D1 confirmado:** `docker run --rm node:24-alpine busybox --list` sale con 0 (304 applets) y `grep httpd` con 1 (Alpine 3.24.1, Node v24.20.0).
  - **`services/Dockerfile`:** `python:3.14.6-slim` (Debian 13, glibc 2.41; la misma versión del venv); `uv` 0.12.21 con `COPY --from=ghcr.io/astral-sh/uv:0.12.21` (la versión que generó `requirements.txt`; binario estático, sin pip ni red en esa capa); `uv pip install --system --no-cache --require-hashes -r requirements.txt`; los paquetes del monorepo por **`PYTHONPATH`** (`/packages/shared:/packages/incident-analyzer`), sin instalarlos, porque instalarlos pediría `setuptools` a PyPI (la imagen no lo trae) y en F4 una copia instalada taparía el bind mount de `packages/` (precedente: `pythonpath` de pytest en `pyproject.toml`); capas en orden de caché (dependencias, paquetes, código); `CMD` uvicorn con `--factory`, `--host 0.0.0.0`, `--port 8000`, `--workers 1` y `--reload`; `EXPOSE 8000`; sin ENV ni ARG con secretos.
  - **El `.dockerignore` del contexto principal no se aplica al contexto adicional `packages`:** la primera imagen llevaba `__pycache__` y `.pyc` del host (también de CPython 3.10). Se corrige con una etapa `monorepo-packages` que copia los dos paquetes y borra la caché de bytecode; la imagen final solo copia el resultado.
  - **`services/.dockerignore`:** lo del brief con `**/` (`__pycache__`, `*.pyc`, `.env*`, `tests`, `*.log`) más `api/.venv`, `api/data`, `.coverage*`, `.pytest_cache`, `htmlcov` y `*.egg-info`.
  - **Verificado:** build correcto (28 paquetes con hashes); en `/app` y `/packages` no hay `.env*`, `tests`, `.venv`, `data`, `*.egg-info` ni `__pycache__`, y en toda la imagen ningún `.env*` ni `*.egg-info`; `nexova_shared`, `incident_analyzer` y `app.main` importables; `docker history --no-trunc` sin `secret`, `password`, `DATABASE_URL` ni `JWT`; con `--env-file .env`: `/health` 200, `/docs` 200, y los logs sin la URL, el usuario, la contraseña ni el host de la base, sin `JWT_SECRET_KEY` ni `RESEND_API_KEY`. Imagen de 337 MB.
  - **Sin `.env`:** el `ConfigError` de `JWT_SECRET_KEY`, sin secretos en el traceback. **Con `--reload` el contenedor no termina:** el reloader (PID 1) sigue vivo esperando cambios y el contenedor queda en `running` con la API caída. Sin `--reload` sale con código 1.
  - **Para F4:** un `healthcheck` sobre `/health` para que un arranque fallido se vea (`unhealthy`) aunque el reloader siga vivo; `--reload-dir /packages` además de `/app/api`, porque uvicorn solo vigila el directorio de trabajo. Ojo: `--reload-dir` **sustituye** al directorio vigilado por defecto, así que hay que pasar los dos (`--reload-dir /app/api --reload-dir /packages`) y comprobarlo en la línea «Will watch for changes in these directories» del log.
- **F3 — imagen de interfaces (2026-10-23):**
  - **`uis/Dockerfile`:** `node:24.20.0-alpine` fijada; `npm ci` del backoffice desde su `package-lock.json` (con las dependencias de desarrollo, que `next dev` necesita); `uis/website` no tiene `package.json` y no instala nada (lo dice un comentario); copia las dos apps, `serve-website.mjs` y `start.sh`; `CMD ["sh", "./start.sh"]`; `EXPOSE 3000 3001`; solo `NEXT_TELEMETRY_DISABLED` como ENV. El lockfile ya traía las variantes musl de `@next/swc`, `lightningcss` y `@tailwindcss/oxide`: `npm ci` las instala sin tocarlo (md5 igual) y cargan de verdad (`@next/swc` nativo, no WASM). npm 11 no ejecuta los scripts de instalación de `@parcel/watcher` y `unrs-resolver` (no están en `allowScripts`); no hacen falta, porque sus binarios musl vienen precompilados.
  - **`uis/serve-website.mjs`:** solo `http`, `fs` y `path`; `/` → `index.html`; archivos tal cual con su `content-type`; inexistente → `404.html` con 404; rechaza `..`, `%2e%2e`, `%5c` y `%00` (siete intentos, todos 404); solo GET y HEAD (405 con `Allow`); lee el archivo en cada petición.
  - **`uis/start.sh`:** en BusyBox 1.37, **`wait -n` espera a todos y devuelve 0**, así que se vigila con `kill -0`. **Primer intento con un fallo:** al matar `next dev` con KILL, su `next-server` quedaba huérfano (hijo del PID 1) y el contenedor seguía `running`. Se corrige arrancando cada app en su propio grupo con `setsid` y enviando las señales al grupo, con KILL a los 10 s si algo no termina.
  - **`uis/.dockerignore`:** `**/node_modules`, `**/.next`, `**/.env*`, `**/*.log`, `talent-pipeline-tracker`, `**/coverage` y `**/*.tsbuildinfo` (contexto de 1,57 MB).
  - **`uis/backoffice/next.config.ts`:** `rewrites()` de `/backend/:path*` a `API_INTERNAL_URL` (sin barra final) solo si está definida; si no, `[]`. Polling activado por `WATCHPACK_POLLING`, la variable que ya lee el vigilante propio de Next, reflejada en `watchOptions.pollIntervalMs` para Turbopack (un solo interruptor para los dos vigilantes); sin ella, no hay `watchOptions`.
  - **Verificado:** build en 16 s con 591 paquetes; imagen de 884 MB sin `.env*`, `.next`, `coverage`, `talent-pipeline-tracker` ni binarios glibc o de Windows; `docker history` sin secretos. En una red temporal (`nexova-f3`, sin Compose): website 200/404 como se espera; backoffice `/login` 200; `/backend/health` 200 `{"status":"ok"}`, con la query string conservada y el 401 de la API intacto; `wget http://api:8000/health` desde la ui, y `api` resuelto por la DNS de Docker. `docker stop` en 1,2 s (código 0); TERM a `next dev`: sale con 1 en 2 s; KILL a `next dev` o al website: sale con 137 en 1–2 s. Contenedores y red de prueba borrados (las imágenes se quedan).
  - **Validación del backoffice en el host** sin `API_INTERNAL_URL`: `tsc` y `lint` sin errores, `build` correcto (rewrites vacíos en el `routes-manifest`), `node:test` 491/491 y Jest 222/222. Con `API_INTERNAL_URL=http://api:8000`, el build sale con 0 y el manifest lleva el rewrite; después se reconstruyó el `.next` del host sin la variable. El aviso de Turbopack «multiple lockfiles» es anterior: lo provoca el `package-lock.json` de la raíz (Hito 2).
  - **Para F4:** el contenedor `ui` no debe recibir el `.env` entero (en la prueba de F3 lo recibió, con los secretos de la API): solo `API_INTERNAL_URL`, las `NEXT_PUBLIC_*` y `WATCHPACK_POLLING`.
- **F4 — `docker-compose.yml` (2026-10-24):**
  - **Decisiones del usuario (2026-10-24):** Docker es el **único** modo de arrancar la plataforma en desarrollo: un solo `.env` (el de la raíz) y un solo juego de puertos (3000 website, 3001 backoffice, 8000 API). `services/api/.env` y `uis/backoffice/.env.local` dejan de usarse para arrancar; son del usuario y no se borran ni se editan. `services/api/data` del host se monta en la API (en producción, un volumen con nombre). El tracker queda fuera de Docker y pasará al 3002, pendiente del ok del usuario a la lista de cambios.
  - **Servicios:**
    - `api`: contexto `./services` con `additional_contexts: packages`; bind mounts de `app/` y de los dos paquetes; `data/` del host; `--reload-dir /app/api --reload-dir /packages`, confirmado en el log («Will watch for changes in these directories: ['/app/api', '/packages']»); healthcheck con `urllib` a `localhost:8000/health` dentro de su contenedor (la imagen no trae curl ni wget); puerto 8000.
    - `ui`: contexto `./uis`; bind mounts de `website/` y `backoffice/`; `node_modules` y `.next` en volúmenes anónimos; puertos 3000 y 3001; `depends_on: api: service_healthy`.
    - Red `nexova-net` y proyecto `name: nexova`.
  - **Variables:** `api` con `env_file: .env` obligatorio. `ui` solo con `API_INTERNAL_URL`, `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_INVENTORY_API_URL` y `WATCHPACK_POLLING`, interpoladas con `${VAR:?…}`. **Efecto:** sin `WATCHPACK_POLLING` en el `.env` falla cualquier comando `docker compose` (también `exec` y `ps`). El usuario añadió `WATCHPACK_POLLING=true` a su `.env` (presente; también está en `.env.example`).
  - **Incidencia:** el primer `up` dejó la API `unhealthy` (y la ui sin arrancar, por el `depends_on`) porque el `.env` de la raíz se había vuelto a copiar desde `.env.example` (idéntico, sin secretos). El usuario lo restauró; los tres `$` que contiene están en comentarios.
  - **Verificado:**
    - `config --quiet` sale con 0 y `up --build -d` también, con la API `healthy`;
    - los dos contenedores están en `nexova-net`;
    - por nombre de servicio: `wget http://api:8000/health` desde la ui y `localhost:3001/backend/health` (en el log de la API, origen 172.19.0.3, la ui);
    - en la ui solo están `API_INTERNAL_URL` y las `NEXT_PUBLIC_*`, sin ningún secreto ni otra variable de la API;
    - la API ve los 8 usuarios del `auth.json` del host, y los JSON de `data/` no han cambiado durante las pruebas (SHA-256 iguales).
  - **f) `.env.local` del host:** está montado en el contenedor y Next lo carga (`Environments: .env.local`), pero el JavaScript que se sirve al navegador lleva `"/backend"` y ninguna `localhost:8000` (la única aparición es un comentario de `lib/inventory-api-client.ts`). Gana el entorno de Compose, como documenta `environment-variables.md` («Environment Variable Load Order»: `process.env` antes que `.env.local`). Riesgo: una variable que Compose no defina sí se tomaría de ese `.env.local`.
  - **g) Recarga en caliente:**
    - website en 0,2 s (lee cada archivo en cada petición);
    - API (`app/main.py`) en 1,1 s y `packages/shared` en ~1 s (`StatReload`, que ya sondea);
    - **backoffice: no recarga con Turbopack** (el bundler por defecto de `next dev`), ni sin polling ni con `watchOptions.pollIntervalMs`, ni siquiera con un cambio hecho dentro del contenedor. En el host, sin Docker, sí (~2 s). En un contenedor de prueba, **`next dev --webpack` con `WATCHPACK_POLLING=true` recarga en ~2 s**, y sin polling no.
    - **Decisión del usuario (2026-10-24):** `next dev --webpack` en `uis/start.sh`, y se quita `watchOptions` de `next.config.ts`, porque Watchpack lee `WATCHPACK_POLLING` por su cuenta. Comentarios de `start.sh`, `next.config.ts` y `docker-compose.yml` actualizados con lo comprobado. Con la ui reconstruida (`▲ Next.js 16.3.2 (webpack)`), el backoffice recarga en 2,4 s (0,5 s en una segunda pasada) y el website sigue al instante. Validación de `uis/backoffice` en el host tras el cambio de `next.config.ts`: `tsc` y `lint` sin errores, `build` correcto (rewrites vacíos sin `API_INTERNAL_URL`), `node:test` 491/491 y Jest 222/222.
    - Los archivos de prueba se restauraron byte a byte (`git diff` vacío).
  - **h) Desde cero:** `down --rmi local --volumes` y `up -d` sin `--build` salen con 0, y la plataforma responde a los 17 s gracias a la caché de BuildKit. Con `build --no-cache`: 31 s de build y 46 s hasta responder, sin contar la descarga de las imágenes base.
  - **i) Auditoría:** en `docker-compose.yml` y los dos Dockerfile, el `grep` de `secret|password|key|postgresql://|eyJ` solo encuentra comentarios, y ningún valor del `.env`; `.env` ignorado y sin commits.
  - **Tests y `.env`:** ningún test de los subproyectos lee `services/api/.env` ni `uis/backoffice/.env.local`. node:test y Jest solo tocan `process.env` dentro del test y lo restauran; la API no carga `.env` (`config.py:3-4`).
  - **Comandos dentro de la API** (la imagen no instala el proyecto: no existen `seed`, `create-admin` ni `seed-inventory`):
    - `docker compose exec api python -m app.seed`
    - `docker compose exec api python -m app.auth.create_admin --email … --name …`
    - `docker compose exec api python -m app.modules.inventory.seed --email …`
    - `docker compose run --rm -v ./scripts:/app/scripts:ro -v ./data/raw:/app/data/raw:ro -e PYTHONPATH=/app/api:/packages/shared:/packages/incident-analyzer api python /app/scripts/seed_incidents.py`
    - Comprobados solo con `--help`; `app.seed`, que no usa argparse, solo importándolo.
  - **Para F7:** la documentación (`docs/local-development.md`, los README, `AGENTS.md` §4 y `uis/backoffice/CLAUDE.md`) debe presentar Docker como el único modo de arranque, con los comandos de arriba.
- **Tracker al puerto 3002 (2026-10-24, commit aparte de F4, aprobado por el usuario):** el 3001 es del backoffice en Docker y el tracker queda fuera de Docker.
  - Cambiado: `uis/talent-pipeline-tracker/package.json` (`dev` y `start`), su README y su `SPECS.md` (con nota del cambio), `uis/README.md` y `README.es.md`, el texto de un test (`tests/auth.test.mjs`); `CORS_ALLOWED_ORIGINS` = solo `http://localhost:3002` en el `.env.example` de la raíz (el website no llama a la API y el backoffice va por su mismo origen) y `http://localhost:3000,http://localhost:3002` en `services/api/.env.example` y su README; `docs/local-development.md`, `docs/auth-password-reset.md` y `memory-bank/techContext.md`; en `docs/auth-frontend.md` se conservan P-1 y P-5 con una nota.
  - Validación del tracker: `tsc` sin errores; `lint` con los 4 errores conocidos (`react-hooks/set-state-in-effect` en `use-notes`, `use-record-detail` y `use-records`); `node:test` 55/55. No se arrancó.
  - **Resuelto en F7** (se escaparon de la lista; el usuario las pasó a F7): menciones del tracker en el 3001 en `AGENTS.md:51`, `memory-bank/techContext.md:36`, `:177` y `:188`, `uis/backoffice/README.md:103` y `docs/auth-password-reset.md:265`.
- **Prueba del usuario en el navegador, con la plataforma en Docker (2026-10-24), todo correcto:** login con `Authorization` por `/backend`, inventario, `/incidents` con subida y exportación, `/suppliers`, `/incident-manager`, recuperación de contraseña con el enlace al 3001, ninguna petición a `:8000` y recarga del backoffice. El error de hidratación de la consola lo provoca una extensión de su navegador (atributos `bis_*`), no el código.
- **Un solo `.env` (2026-10-25):** el usuario borró `services/api/.env` y `uis/backoffice/.env.local`. Comprobado con `ls`: ya no existen (solo quedan los `.env.example`), y la plataforma sigue respondiendo; el login, según el usuario, también.
- **Decisión del usuario (2026-10-25): el despliegue en el VPS queda fuera de esta entrega. No hay F6.**
- **F5 — tests (2026-10-25):**
  - `uis/backoffice/tests/next-config.test.mjs` (node:test, 6 tests): sin `API_INTERNAL_URL` (o con una cadena vacía o espacios) `rewrites()` devuelve `[]`; con `http://api:8000`, `/backend/:path*` → `http://api:8000/:path*`; las barras finales y los espacios se normalizan; la config no tiene `watchOptions` (a petición del usuario, sin exigir que `rewrites` sea la única clave, para no romper con opciones futuras ajenas a Docker); `process.env` queda como estaba. Cada caso importa el módulo con una query distinta y restaura la variable en un `finally`. Primer intento con un error de lint en el propio test (`@next/next/no-assign-module-variable` por una variable llamada `module`), corregido.
  - `services/api/tests/test_requirements_lock.py` (unittest, 6 tests, con `tomllib`, sin llamar a uv): cada paquete de `requirements.txt` tiene la misma versión en `uv.lock`; cada dependencia de `[project.dependencies]` está fijada; no aparecen `nexova-incident-analyzer` ni `nexova-shared`, ni el grupo dev; cada requisito lleva hashes en su línea lógica (con las continuaciones `\` unidas) y no hay hashes huérfanos. El mensaje de fallo dice cómo regenerarlo.
  - **Mutaciones (9, todas detectadas y deshechas, md5 iguales):** sin quitar la barra final; sin recortar espacios; `watchOptions` de vuelta; destino sin `:path*`; otra versión de fastapi; falta una dependencia del proyecto; `pytest` en `requirements.txt`; `nexova-shared` en `requirements.txt`; un requisito sin hashes. **La última sobrevivió al primer intento** (el test partía el archivo por líneas que empiezan por letra y seguía viendo los hashes de debajo); se corrigió para leer líneas lógicas.
  - **`uis/serve-website.mjs`** (aprobado por el usuario): exporta `resolveRequestPath` y solo escucha si es el programa principal (`node serve-website.mjs` desde `start.sh`). Test en `uis/tests/serve-website.test.mjs` (node:test, 8 tests; comando `node --test "uis/tests/*.test.mjs"` desde la raíz): `/`, archivos con extensión, query y fragmento ignorados; las siete variantes de `..` de F3, `..` aunque quede dentro (`/src/../index.html`, porque la comprobación final `startsWith(ROOT)` tapaba la mutación), barra invertida, byte nulo y decodificación inválida → `null`. Mutaciones detectadas: aceptar `..`, aceptar `\` y aceptar `%00`. Con la ui reconstruida (Compose no monta ese archivo): `/` 200 con el index, `/no-existe` 404 con `404.html`, y las siete variantes de `..` dan 404.
  - **Validación** (antes → después): `uis/backoffice` `tsc` y `lint` sin errores, `build` correcto, `node:test` 491 → 497, Jest 222 (sin cambios); `uis/` (nuevo) 8 tests; `services/api` `unittest` 409 → 415 y pytest (`uv run --no-sync python -m pytest`) 612 → 618, con 3164 subtests.
- **F7 — documentación (2026-10-25), solo documentación, sin tocar código:**
  - Docker como único modo de arranque en `docs/local-development.md` (reescrito), `AGENTS.md` §4 (filas de `uis/` y Docker, bloque «Docker (ticket #infra-40)» y un solo comando oficial de pytest, `uv run --no-sync python -m pytest`, con el porqué), `uis/backoffice/CLAUDE.md` (sección «Docker»: rewrite, `API_INTERNAL_URL`, `--webpack`, `WATCHPACK_POLLING`), `uis/backoffice/README.md`, `uis/README(.es).md`, `services/README(.es).md` y `services/api/README.md` (sección «Docker» con cómo regenerar `requirements.txt` desde `services/api` y por qué no aparecen los paquetes del monorepo; seeds y `create-admin` con `docker compose exec`). Las 6 menciones del tracker en el 3001 pasan al 3002. El `README.md` raíz no se toca.
  - `docs/infra-40-review.md` nuevo: qué se construyó, arranque, totales, trazabilidad de los criterios, decisiones y lo no verificado.
  - `techContext.md`: fila «Entorno de desarrollo (Docker)», sección «Docker (#infra-40)» y las líneas del tracker, `/backend`, pytest y el `.env` de la raíz. `projectbrief.md` sin cambios: ticket técnico, sin capacidad de negocio ni interlocutor nuevos.
  - **Decisiones del usuario tras el primer commit de F7 (2026-10-25), en un segundo commit:**
    - **`/incidents` y el rewrite:** se acepta como excepción documentada, pendiente de revisión del tech lead. Verificado antes de escribirla: `POST localhost:3001/backend/api/incidents/analyze` con `incidents-acceptance-synthetic.csv` (100 `customer_email` distintos) y un token firmado en local dentro del contenedor `api` (nunca impreso) → 200, y la exportación → 200. Después, con recuentos y sin mostrar valores: 0 emails en `docker compose logs ui` y en los de `api`; ningún archivo del contenedor `ui` tocado en esos minutos (`find -mmin -15`: solo el temporal de la propia comprobación); 0 archivos con algún email en todo el contenedor, montajes incluidos. **Dos falsos negativos evitados:** la `find` de BusyBox no tiene `-newermt` y su `grep` no tiene `--exclude-dir` (los dos fallaban en silencio con `2>/dev/null`); se rehízo con `-mmin` y la lista explícita de carpetas, con un control positivo (`NEXT_PUBLIC_API_URL`, 17 archivos). Regla reescrita en `uis/backoffice/CLAUDE.md` (sin Server Actions ni Route Handlers; único proxy, el rewrite), decisión en `docs/infra-40-review.md` y `techContext.md`.
    - **Regla nueva** en `uis/backoffice/tests/production-source.test.mjs` («sin Route Handlers ni Server Actions»; no existía): falla con un `route.*` en `app/` o un `'use server'` en el código de producción. Las dos mutaciones (un `app/zz-probe/route.ts` y un `actions.ts` con `'use server'`) la hacen fallar; deshechas.
    - **`.env.example`:** `uis/backoffice/.env.example` borrado (con la excepción `!.env.example` de su `.gitignore` y las referencias de su README); `services/api/.env.example` se queda con una cabecera que dice que no se usa para arrancar y remite al de la raíz.
    - **Guías antiguas** (`docs/auth-api.md`, `docs/auth-frontend.md`, `docs/centralized-incident-manager-review.md`, `docs/inventory-review.md` y `docs/inventory-frontend-review.md`): sin reescribir, con una línea al principio que remite a `docs/local-development.md`. Sus comandos `Copy-Item .env.example .env.local` del backoffice quedan como los de su fecha.
  - **Verificación final** (con la plataforma en Docker: `nexova-api-1` healthy, website 200, backoffice `/login` 200, `/backend/health` 200):

    | Subproyecto | Resultado |
    |---|---|
    | `uis/backoffice` | `tsc` y `lint` sin errores, `build` correcto, `node:test` 497/497 (498/498 tras la regla nueva del segundo commit), Jest 222/222 |
    | `uis/` | `node:test` 8/8 |
    | `uis/talent-pipeline-tracker` | `tsc` sin errores, `lint` con los 4 errores conocidos, `node:test` 55/55 |
    | `services/api` | `unittest` 415 OK; pytest 618 passed (3164 subtests) |

    `docker compose config --quiet` sale con 0; 196 enlaces relativos de los documentos tocados sin problemas; sin secretos ni archivos prohibidos en los commits de la rama.
- Impacto técnico: `.gitattributes`, `.env.example`, `requirements.txt`, `services/Dockerfile` y `services/.dockerignore`, `uis/Dockerfile`, `uis/.dockerignore`, `uis/start.sh` y `uis/serve-website.mjs` nuevos; `docker-compose.yml` nuevo; `uis/backoffice/next.config.ts` con el rewrite; `techContext.md` actualizado en F7.
---

## 2026-10-21 — Memory-bank: estado del frontend del inventario

**Estado: hecho.** Sin impacto técnico: solo `memory-bank/`, para reflejar el merge de la PR #22.

- **Verificado** (`git fetch origin`): `origin/main` en `410da71`, el merge de la PR #22 (`feature/inventory-frontend`, 2026-10-21, padres `8e5448e` y `0199caf`); `0199caf` está en `origin/main`.
- **Corregido:**
  - `techContext.md`: la fila «Inventario de equipos y materiales (UI)» (ya no «F6 pendiente de commit; sin PR todavía», sino F6 en `09e53ef`, limpieza en `0199caf` y merge `410da71`); la sección «Inventario: frontend del backoffice» (añade F6 y el merge); «Estado real en `main`» (cabecera verificada el 2026-10-21 en `410da71` y una línea de actualización con lo que integra la PR #22).
  - `projectbrief.md`: la fila del inventario, de «sin PR todavía» a integrada con la PR #22 (sin cambiar datos de negocio).
  - `progress.md`: la entrada de F6 (la subida y la PR estaban en futuro) y la de F1 («sin comitear»), corregidas en sitio; punto «Inventario (Hito 5)» en «Próximos pasos conocidos»; y, en esa misma sección, la línea de `uis/backoffice` («tiene `/incidents` y `/suppliers`»), que ahora lista las piezas de «Alcance actual» de su `CLAUDE.md`: `/`, `/incidents`, `/suppliers`, `/incident-manager` (PR #17), `/inventory/*` (PR #22) y la autenticación (AUTH-02/AUTH-03).

---

## 2026-10-21 — Frontend del inventario, F6: documentación y verificación final

**Estado: hecho.** Documentación comiteada en `09e53ef`, sobre F5 (`0fa0da3`), en `feature/inventory-frontend`. Después, con la confirmación del usuario, se restauró la demo y se borró la cuenta de prueba (ver «Limpieza» abajo). ~~La rama se sube y se abre la PR contra `main`.~~ *Corregido el 2026-10-21: la rama se subió y se integró en `main` con la PR #22 (merge `410da71`, 2026-10-21), con F1–F6 y la limpieza (`0199caf`).*

- **Documentación:**
  - `docs/inventory-frontend-review.md` (nuevo), con el estilo de `docs/inventory-review.md`: qué se construyó, arranque en PowerShell (API, `.env.local` con las dos variables, reinicio de `npm run dev`), suites y totales, recorrido manual de las 4 páginas, trazabilidad «Qué vamos a evaluar» → implementación → test → navegador, decisiones D1–D10 con sus ajustes y lo que no está verificado;
  - `uis/backoffice/README.md`: sección `/inventory/*`, `NEXT_PUBLIC_INVENTORY_API_URL`, estructura, validación y enlace a la guía;
  - `uis/backoffice/CLAUDE.md`: versión final de la sección «Inventario» (selector compartido, `ReadOnlyField`, `formInitialAssetId`, orden de los campos de la salida, stock reactivo, historial, arquitectura por página, `next typegen` y tests);
  - `AGENTS.md` §4: bloque «Inventario — frontend»;
  - `memory-bank/techContext.md`: la fila de la UI del inventario pasa a hecha, sección «Inventario: frontend del backoffice» con las decisiones permanentes y la nota de la demo corregida (ya no está en el neto del seed); `memory-bank/projectbrief.md`: el inventario con su interfaz.
- **Base de comparación:** `origin/main` en `8e5448e` (no hay rama `main` local). Commits de la rama: `0e0f133` (F1), `2dccef0` (`style(api)`), `72bd839` (F2), `064a569` (F3), `a591686` (F4) y `0fa0da3` (F5).
- **Verificación final (2026-10-21):**

  | Comprobación | Resultado |
  |---|---|
  | `uis/backoffice`: `tsc` / `lint` | sin errores |
  | `uis/backoffice`: `build` | correcto: `○ /inventory`, `○ /inventory/products`, `○ /inventory/orders`, `ƒ /inventory/orders/inbound`, `ƒ /inventory/orders/outbound` |
  | `uis/backoffice`: `node:test` | 491/491 (344 antes del frontend del inventario) |
  | `uis/backoffice`: Jest | 222/222, 13 suites (161 antes) |
  | `services/api`: `unittest` | 409 OK |
  | `services/api`: `pytest` | 612 passed, 3023 subtests; 1 aviso de dependencias (Starlette: `httpx` con `TestClient`), ajeno a la rama |
  | `git diff origin/main..HEAD --stat` | 60 archivos, +5172 / −19; idéntico con y sin `--ignore-cr-at-eol` |
  | Secretos (`git log -p origin/main..HEAD` y `git diff origin/main` con la guía nueva) | no encontrados: project-ref, usuario, contraseña, host del pooler, `DATABASE_URL`, `JWT_SECRET_KEY`, `*.pooler.supabase.com`, `postgresql://` con credenciales (0) y tokens `eyJ…` |
  | Archivos prohibidos en los commits de la rama | ninguno (`.env`, `.env.local`, `.vscode/`, `coverage/`, `data/`, `node_modules/`, `.next/`); solo `uis/backoffice/.env.example`, documentación sin secretos (`http://localhost:8000`) |
  | Enlaces relativos y anclas de los documentos tocados | 84 comprobados, 0 problemas |
  | Finales de línea | LF en todos los archivos tocados |

- **Demo de Supabase antes de la limpieza (lectura, 2026-10-21):** 6 activos, 5 entradas y 5 salidas (10 órdenes); stock 13/0/1/7/15/0. NXV-PER-001 tenía una entrada de 3 y dos salidas de 1, todas registradas por el usuario en sus pruebas (la segunda salida, después de verificar F5).
- **Limpieza (2026-10-21, autorizada por el usuario):**
  - **Demo de Supabase restaurada al neto del seed:** `TRUNCATE assets, asset_entries, asset_exits RESTART IDENTITY CASCADE` (antes 6/5/5, después 0/0/0) y `uv run --env-file .env seed-inventory --email diegoreynoso746@gmail.com` (código 0: 6 activos, 4 entradas y 3 salidas insertadas, a nombre de `45e456e9-…`). Comprobado en solo lectura: ids 1–6, stock 13/0/0/7/15/0, 4 entradas y 3 salidas (7 órdenes). *Corrige la nota de `techContext.md` de que la demo no estaba en el neto del seed.*
  - **Cuenta de prueba `ui-check-3533b06b@example.invalid` borrada** (variante B del usuario): `DELETE /users/03418547-…` con un token propio de esa cuenta, firmado en local con `JWT_SECRET_KEY` y de 2 minutos (nunca impreso), contra la API local → 204; repetido → 401. En `services/api/data/auth.json` ya no están ni el email, ni el id, ni su perfil (8 usuarios). El JSON no se editó a mano.

---

## 2026-10-20 — Frontend del inventario, F5: Historial (`/inventory/orders`)

**Estado: hecho, verificado por el usuario y comiteado**, en `feature/inventory-frontend`, sobre F4 (`a591686`). El agente no ha escrito en Supabase ni ha creado cuentas.

- **Verificación del usuario en el navegador, con Supabase real (2026-10-20), todo correcta:**
  - 9 órdenes: las 7 del seed más su entrada de 3 y su salida de 1 de NXV-PER-001, arriba del todo;
  - insignias Entrada/Salida distintas; activo con nombre y SKU; cantidad, oficina y detalle (proveedor / «Asignación → …» / «Consumo»); fecha legible en español y el `user_uuid` completo en todas;
  - sin botones de editar ni borrar;
  - con la API parada, error con «Reintentar»; al arrancarla, la tabla carga;
  - sin sesión, `/inventory/orders` lleva a `/login`.

- **Arquitectura:** `app/inventory/orders/page.tsx` (Server Component con metadata) → `components/inventory/order-history-view.tsx` (`'use client'`) → `hooks/use-inventory-orders.ts` (mismo patrón que `use-inventory-assets`: reducer, `ordersView`, sesión con abort y contador, y hook) → `listOrders`.
- **Tabla (`order-table.tsx`), de solo lectura y en el orden de la API** (la más reciente primero). Las columnas:
  - Tipo: `order-type-badge.tsx`, con icono, texto y color distintos (↓ Entrada en verde, ↑ Salida en azul);
  - Activo: nombre y SKU;
  - Cantidad y Oficina;
  - Detalle: «Proveedor: …» en una entrada; «Asignación → …» o «Consumo» en una salida;
  - Fecha: `Intl.DateTimeFormat('es-ES', { dateStyle: 'medium', timeStyle: 'short' })` en la zona del navegador, dentro de `<time dateTime>` con el ISO completo;
  - Usuario: el `user_uuid` completo, en monoespaciada y con `break-all`.
  - La clave de cada fila lleva el tipo, porque entradas y salidas tienen ids independientes.
- **`lib/order-format.ts`:** `ORDER_TYPE_BADGES`, `formatOrderDate` (una fecha que no se puede interpretar se muestra tal cual) y `orderDetail`.
- **Estados:** cargando; vacío («Todavía no hay entradas ni salidas.»); error con el `detail` de la API y «Reintentar»; datos, con el contador de órdenes (solo con datos: en el estado vacío no se muestra «0 órdenes»). Sin ninguna acción de editar ni borrar.
- **Tests:**
  - Jest: `__tests__/utils/order-format.test.ts`, en la cobertura (insignias distintas, fecha en `Europe/Madrid` y `America/New_York`, cambio de día, fecha no válida, los tres textos de Detalle);
  - `node:test`: `tests/use-inventory-orders.test.mjs` (los cuatro estados, con el 503 a través del servicio y el cliente reales; reintento; un fallo tras datos; recarga con abort; servicio que ignora la cancelación; desmontaje);
  - `production-source`: piezas; la vista solo usa su hook y nadie hace `fetch` (el hook solo toma `ApiAbortError` de `lib/api-client.ts`, como los de F2–F4); columnas del brief; `<time dateTime>`; `user_uuid` en monoespaciada con `break-all`; `relative overflow-x-auto`; colores distintos por tipo; ningún botón, enlace, formulario ni texto de editar o borrar en la tabla.
- **Mutaciones (7, todas detectadas y deshechas):** sin `user_uuid`; la misma insignia (texto e icono, y color); la fecha en ISO bruto (tabla y formato); un botón «Borrar»; sin descartar la respuesta tardía.
- **Comprobado en el navegador integrado** con un `fetch` falso dentro de la página (sin API real, sin Supabase y sin cuentas; el token falso se borró al terminar):
  - tres órdenes en el orden recibido, con los tres tipos de Detalle y fechas locales (`Europe/Madrid`: 23:30Z → «20 oct 2026, 1:30»);
  - estado vacío, error 503 con su `detail` y «Reintentar», que recupera los datos;
  - a 375 px no hay scroll horizontal en la página (375 = 375) y la tabla se desplaza en su contenedor (896 frente a 342).
- **Validación** (F4 → F5): `build` correcto, con `○ /inventory/orders`; `tsc` y `lint` sin errores; `node:test` 473 → 491; Jest 214 → 222.

---

## 2026-10-20 — Frontend del inventario, F4: Salida de activos (`/inventory/orders/outbound`)

**Estado: hecho, revisado por el usuario y comiteado**, en `feature/inventory-frontend`, sobre F3 (`064a569`). El agente no ha registrado salidas en Supabase ni ha creado cuentas.

- **Prueba del usuario en el navegador, con Supabase real (2026-10-20), todo correcta**, desde «Registrar salida» de la fila de Ratón ergonómico (`?asset_id=3`):
  - activo preseleccionado; Stock actual «3 · Bajo» visible antes de la cantidad; Oficina «Valencia» en solo lectura (el ajuste de F3);
  - al cambiar a NXV-IT-001 el stock pasa a 13 y al volver, a 3;
  - una asignación sin «Asignado a» da el error en ese campo, sin envío;
  - un consumo de 5: advertencia visible; al enviar, el 400 «Insufficient stock for asset 'Ratón ergonómico'. Available: 3, requested: 5.» bajo Cantidad;
  - un consumo de 1: «Salida registrada: 1 × Ratón ergonómico (NXV-PER-001)»; el ratón sigue elegido y el stock pasa a 2.
  - **Conclusión sobre F3:** el activo que se perdía tras la entrada no era un fallo; aquella página no llevaba `?asset_id=`.
  - La demo de Supabase sigue fuera del neto del seed (ahora con esta salida); se restaura en F6.

- **Página:** `app/inventory/orders/outbound/page.tsx`, Server Component asíncrono que lee `?asset_id=` como la entrada; `next typegen` regenera la ruta tipada nueva.
- **Hook (`hooks/use-outbound-form.ts`):**
  - el reducer guarda el activo elegido y el stock (`idle` / `loading` con el valor anterior / `known` / `error`), además del envío y `formKey`;
  - `selectAsset` lee `GET /inventory/products/{id}`, aborta la lectura anterior y descarta las respuestas tardías (contador; vale también con A → B → A y con un servicio que ignora la cancelación);
  - `submit(values, nextAssetId)`: un envío a la vez; tras el éxito el formulario se monta limpio con el activo de la URL (`formInitialAssetId`) y se vuelve a leer su stock; tras un 400 `insufficient_stock` se vuelve a leer el del activo elegido, sin vaciar el valor que se muestra;
  - funciones puras: `knownStock`, `quantityEnabled`, `outboundFormValues` («Asignado a» vacío salvo con `allocation`) y `outboundConfirmation` («Salida registrada: N × nombre (SKU)»).
- **Formulario (`components/inventory/outbound-form.tsx`), en este orden:**
  1. Activo (`AssetSelect` compartido);
  2. Stock actual (`ReadOnlyField`: «Consultando stock…» con spinner, o el número con `StockLevelBadge`; si falla, «No disponible» y el aviso «No se pudo consultar el stock…»);
  3. Oficina (`ReadOnlyField`);
  4. Tipo de salida (radios «Asignación» / «Consumo», que envían `allocation` / `consumption`);
  5. Asignado a (solo con una asignación);
  6. Cantidad: deshabilitada hasta conocer el stock (o hasta que falle su lectura); la advertencia de cantidad mayor que el stock va en un contenedor `aria-live="polite"` y no bloquea el envío; el 400 de stock va debajo con el `detail` de la API y `role="alert"` (prop nueva `alert` de `FieldMessages`).
  - Con un consumo, los errores de `assigned_to` (que no se ve) van al aviso general.
- **`lib/stock-check.ts`:** `exceedsStock(quantity, stock)`, probado con Jest (`__tests__/utils/stock-check.test.ts`, en la cobertura de `jest.config.mjs`).
- **Tests:**
  - `tests/inventory-outbound.test.mjs` (19): Cantidad y stock; lectura al elegir; A → B con abort; servicio que ignora la cancelación (A → B y A → B → A); fallo de la lectura; sin activo; advertencia sin bloqueo; «Asignado a» en los valores y en el body (`null` en un consumo); validación sin petición; 400 junto a Cantidad y nueva lectura; 422 de `assigned_to`; 404 en el aviso general; éxito con y sin activo en la URL; doble envío; desmontaje;
  - `production-source`: piezas, la vista solo usa hooks y elige el activo de la URL también tras el éxito, selector compartido sin `<option>` propios, orden de los campos, Stock y Oficina en solo lectura, Cantidad ligada a `quantityEnabled`, `aria-live`, `role="alert"` en el 400, la advertencia fuera de `handleSubmit` y «Asignado a» solo con `allocation`.
- **Mutaciones (13, todas detectadas y deshechas):** sin abortar la lectura anterior; sin descartar la respuesta tardía (detectada tras añadir el test A → B → A, porque la guarda del reducer la tapaba con A ≠ B); la advertencia bloquea el envío; el 400 fuera de Cantidad (servicio) y sin `role="alert"`; `assigned_to` en un consumo (body y valores); sin volver a leer el stock tras el éxito y tras el 400; Cantidad habilitada sin stock (regla y formulario); sin el activo de la URL tras el éxito.
- **Comprobado en el navegador integrado** con un `fetch` falso dentro de la página (sesión, activos, stock y salidas simulados; sin API real, sin Supabase y sin cuentas; el token falso se borró al terminar):
  - preselección y stock (8, «Suficiente»); al cambiar de activo, «Consultando stock…» con Cantidad deshabilitada;
  - stock 0 con cantidad 3: advertencia visible y envío permitido; el 400 aparece bajo Cantidad con `role="alert"` y sin aviso general, y el stock se vuelve a leer («Actualizando…»);
  - salida correcta con asignación: confirmación, formulario limpio con el activo de la URL y stock leído de nuevo (8 → 6);
  - lectura fallida: «No disponible», el aviso y Cantidad habilitada;
  - a 375 px no hay scroll horizontal (375 = 375).
- **Validación** (F3 → F4): `build` correcto, con `ƒ /inventory/orders/outbound`; `tsc` y `lint` sin errores; `node:test` 445 → 473; Jest 201 → 214.

---

## 2026-10-20 — Frontend del inventario, F3: Entrada de activos (`/inventory/orders/inbound`)

**Estado: hecho, revisado por el usuario y comiteado**, en `feature/inventory-frontend`, sobre F2 (`72bd839`). El agente no ha registrado ninguna entrada en Supabase ni ha creado cuentas.

- **Demo de Supabase fuera del neto del seed:** la prueba real del usuario dejó una entrada de 3 × NXV-PER-001. Se restaura en F6 (TRUNCATE + `seed-inventory`, con confirmación del usuario).
- **Verificación en el navegador del usuario (2026-10-20):**
  - sin enviar: el selector muestra las 6 opciones «nombre — SKU (oficina)», sin ids; la Oficina cambia con el activo; la preselección funciona desde la fila de Activos; con `?asset_id=999` aparece el aviso, sin preselección; el formulario vacío da errores por campo y ninguna petición;
  - entrada real «Entrada registrada: 3 × Ratón ergonómico (NXV-PER-001)»: en Activos, 3 y «Bajo». Cantidad y Proveedor se vaciaron, pero el activo volvió a «Elige un activo…».
- **Investigación del activo perdido:**
  - el enlace de la fila es correcto (`inboundOrderHref(asset.id)` → `?asset_id=N`; comprobado en los `href`);
  - en el navegador integrado, con un `fetch` falso dentro de la página (sin API, sin Supabase y sin cuentas): desde «Registrar entrada» de la fila (`?asset_id=2`), el activo **se mantiene** tras la entrada; desde la subnavegación (sin parámetro), vuelve a «Elige un activo…», que es el síntoma observado;
  - el agente no pudo ver la URL del navegador del usuario (el log de Next no guarda las URLs), y la causa más probable es que la página no llevaba `?asset_id=`;
  - aun así, el comportamiento queda fijado: `formInitialAssetId(preselección)` en `lib/asset-preselection.ts` (también la usará F4), un test que lo comprueba tras una entrada correcta, una regla estática en la vista y dos mutaciones detectadas.
- **Oficina de solo lectura:** `components/inventory/read-only-field.tsx` es un `<output>` asociado a la etiqueta, con fondo atenuado y sin borde de campo. Se mantienen la ayuda y «Se toma del activo elegido» cuando no hay activo, y lo usará F4 (Stock actual y Oficina). La regla estática exige `ReadOnlyField` y ni `<input>` ni borde; detecta las mutaciones «otra vez input» y «con borde».

- **Página:** `app/inventory/orders/inbound/page.tsx`, Server Component asíncrono (`PageProps<'/inventory/orders/inbound'>` de Next 16: `searchParams` es una promesa, así que la ruta es dinámica). Lee `?asset_id=` con `parseAssetIdParam` y renderiza `inbound-form-view.tsx`.
- **Piezas:**
  - `lib/asset-preselection.ts`: lectura de `?asset_id=` (solo un entero positivo en dígitos; cualquier otra cosa cuenta como pedido inválido), `resolvePreselection` (none / pending / found / missing) y `assetOptionLabel` («nombre — SKU (oficina)», sin id);
  - `lib/inventory-form-errors.ts`: reparto de un error entre los campos y el aviso general (422 y validación en cliente por campo, con el `msg` de la API debajo; `api_error` con campo del formulario solo junto al campo; el resto, aviso general). Lo reutilizará la salida (F4);
  - `hooks/use-inbound-form.ts`: reducer (`formKey + 1` tras el éxito), sesión sin React (un envío a la vez; el segundo se ignora; abort al desmontar) y hook; `inboundConfirmation` → «Entrada registrada: N × nombre (SKU)»;
  - `components/inventory/asset-select.tsx` (cargando, error con «Reintentar», vacío y datos; aviso visible si el activo del enlace no existe), `field-messages.tsx` e `inbound-form.tsx` (oficina del activo en solo lectura, `inputMode="numeric"`, botón con spinner y deshabilitado durante el envío, foco al aviso general tras un fallo).
- **Tests:** `tests/inventory-inbound.test.mjs` (14: parámetro, preselección, opción sin id, reparto de errores, éxito y `formKey`, body con números y la oficina del activo, validación sin petición, 400/404/500/503 con `detail`, 422 con `apiMessage`, red/timeout/respuesta ilegible, doble envío y desmontaje). `production-source`, 4 reglas F3: piezas presentes; el selector nunca muestra el id; la vista solo usa sus hooks y ninguna pieza del inventario hace `fetch` ni importa un cliente HTTP; oficina en solo lectura, botón con `isLoading` y `key` con `formKey`.
- **Regla estática ajustada:** «el inventario usa su propio cliente» prohibía cualquier literal `/inventory/(products|orders)` fuera del servicio y fallaba con `PageProps<'/inventory/orders/inbound'>`, el tipo de ruta que genera Next para las props de la página (no una URL de la API). Ahora ignora solo el argumento de `PageProps<'…'>`/`LayoutProps<'…'>`; una URL de la API en una página se sigue detectando (mutación 7).
- **Mutaciones (12, todas detectadas y deshechas):** el selector muestra el id (opción y etiqueta); oficina editable y oficina enviada que no es la del activo; `quantity` como texto; sin limpiar tras el éxito (reducer y `key`); error sin su `detail` (servicio y texto); doble envío (sesión y botón sin `isLoading`); una URL de la API en la página.
- **Validación** (F2 → F3, con los ajustes): `build` correcto, con `ƒ /inventory/orders/inbound`; `tsc` y `lint` sin errores; `node:test` 416 → 445; Jest 201 (sin cambios).

---

## 2026-10-20 — Frontend del inventario, F2: Activos (`/inventory/products`) y navegación

**Estado: hecho y validado; comiteado tras la revisión del usuario**, en `feature/inventory-frontend`, sobre F1 (`0e0f133`) y el `style(api)` (`2dccef0`). Sin pruebas que escriban en Supabase: el usuario hace las del navegador.

- **Antes, ya comiteado:**
  - F1, commit `0e0f133`;
  - la unión de los imports de `typing` en `services/api/app/modules/inventory/router.py`, commit `2dccef0`. Las suites de `services/api` dan 409 y 612 antes y después; pytest cuenta un subtest menos, porque `test_no_session_is_created_at_module_level` abre uno por sentencia de nivel de módulo.
- **Navegación:**
  - `app/inventory/layout.tsx` con `components/inventory/inventory-nav.tsx` (Activos · Entrada de activos · Salida de activos · Historial, con `aria-current` vía `NavLink`);
  - un solo enlace «Inventario» en la cabecera, marcado en todo `/inventory` (prop nueva `activePrefix` de `NavLink`);
  - `app/inventory/page.tsx` redirige a `/inventory/products` con `redirect()` de Next 16 (Server Component).
- **`/inventory/products`:**
  - página Server Component → `asset-list-view.tsx` → `hooks/use-inventory-assets.ts` (reducer, sesión y hook);
  - tabla Nombre / SKU / Categoría / Oficina / Stock actual (número + `StockLevelBadge` con color, icono y texto) y, en cada fila, «Registrar entrada» y «Registrar salida» con `?asset_id=`;
  - cuatro estados (cargando, error con «Reintentar», vacío sin tabla, datos); `relative overflow-x-auto`.
- **Errores:** los textos se movieron a `lib/inventory-error-copy.ts` (módulo puro y probado). Un `api_error` muestra el `detail` de la API bajo un título en español; el resto, textos fijos.
- **`lib/stock-level.ts`:** 0 = Agotado; de 1 a 5 = Bajo; más de 5 = Suficiente (D6), documentado.
- **Tests:**
  - Jest: `stock-level` (0, 1, 5, 6…) y las rutas `/inventory/*` en `auth-routes`;
  - `node:test`: `use-inventory.test.mjs` (los cuatro estados, reintento, carrera con abort y con un servicio que ignora la cancelación, desmontaje y los textos de error);
  - `production-source`: estructura, Server/Client Components, redirección, subnavegación, un solo enlace en la cabecera, las acciones de cada fila y nada de «productos» en la UI.
- **Mutaciones:**
  - detectadas: umbrales de `stockLevel` (`<` y `0`); no descartar respuestas antiguas; no abortar la carga anterior; las dos acciones de la fila a la entrada; «Inventario» sin `activePrefix`; el error sin su `detail`; la vista sin `'use client'`;
  - **no detectada, equivalente:** quitar la guarda `active` de `emit` (todos los que llaman ya comprueban `active`).
- **Ajustes de la revisión visual del usuario:**
  - el SKU nunca se parte (`whitespace-nowrap`);
  - el número y el indicador del stock van en una línea en todas las filas;
  - un solo título: el `h1` de la página, que pasa su id a la sección (`aria-labelledby`) como prop, porque una constante importada de un módulo `'use client'` en un Server Component no es el texto.
- **Comprobado en el navegador** (con una cuenta de prueba local `ui-check-…@example.invalid`, creada en `/register` y guardada en `services/api/data/auth.json`; solo lecturas de Supabase):
  - a 1280 px y a 375 px no hay scroll horizontal en la página (1265 = 1265 y 375 = 375);
  - a 375 px la tabla se desplaza dentro de su contenedor (704 frente a 342) y la subnavegación cabe;
  - el SKU ocupa una línea y la celda del stock mide lo mismo en las 6 filas;
  - sin sesión, `/inventory/products` lleva a `/login`.
- **422, opción 3 del usuario:** `InventoryFieldError.apiMessage` lleva el `msg` de la API (sin prefijo, texto no vacío de hasta 300 caracteres) para mostrarlo debajo del texto propio. Lo cubren 3 tests nuevos; las mutaciones (sin `apiMessage`, sin quitar el prefijo, sin límite) se detectan.
- **Validación** (F1 → F2): `build` correcto, con `/inventory` y `/inventory/products`; `tsc` y `lint` sin errores; `node:test` 386 → 416; Jest 187 → 201.

---

## 2026-10-19 — Frontend del inventario (`uis/backoffice`), F1: memory-bank, contrato, cliente y servicio

**Estado: hecho y validado** (el usuario revisa cada fase). ~~Sin comitear.~~ *Corregido el 2026-10-21: comiteado en `0e0f133` e integrado en `main` con la PR #22 (merge `410da71`).* En `feature/inventory-frontend`, creada desde `origin/main` en `8e5448e` (merge de la PR #21). Plan aprobado por el usuario: F1 (integración, sin UI), F2 (Activos, subnavegación y `/inventory` → `/inventory/products`), F3 (Entrada), F4 (Salida), F5 (Historial) y F6 (cierre y restauración de la demo).

- **Memory-bank:** sincronizado con el merge de la PR #21 (`8e5448e`, 2026-10-19). El inventario ya no figura como «pendiente de PR» ni en una rama sin integrar; `origin/main` se verificó en `8e5448e` (también la PR #20, `ef1e083`).
- **`uis/backoffice/CLAUDE.md`:** quinta pieza (`/inventory/*`, autorizada por el usuario) y su sección:
  - páginas y navegación (un enlace «Inventario» en la cabecera y una subnavegación en `app/inventory/layout.tsx`);
  - `NEXT_PUBLIC_INVENTORY_API_URL` sin reserva;
  - vocabulario y etiquetas del CONTEXT;
  - formularios (oficina del activo, números, `?asset_id=`, cantidad bloqueada hasta conocer el stock, advertencia que no bloquea);
  - la excepción de errores acotada a `/inventory`: el `detail` de texto de los 4xx/5xx se muestra; sin cuerpo legible, textos fijos; 422 con texto propio por campo; 401 como siempre.
- **Código** (sin UI todavía):
  - `types/inventory.ts`: contrato y vocabulario.
  - `services/normalizers.ts`: activos, órdenes discriminadas por `type`, campos de los 422.
  - `lib/inventory-api-client.ts`: el mismo `createApiClient` con la base URL de `NEXT_PUBLIC_INVENTORY_API_URL`.
  - `lib/api-client.ts`: `ApiConfigError` nombra la variable del cliente (mensaje que la UI no muestra).
  - `services/inventory.service.ts` y `lib/inventory-routes.ts`.
  - `.env.example` con la variable nueva.
- **Tests:**
  - `node:test`: `inventory-contract` (vocabulario igual al CONTEXT y a `vocabulary.py`, límites, las 4 rutas protegidas) y `inventory.service` (Bearer en las 5 operaciones, variable sin reserva, números, oficina del activo, `assigned_to: null` en un consumo, y todos los errores, incluidos 500/503 con `detail` y el `detail` que no es texto); dos reglas nuevas en `production-source`.
  - Jest: `__tests__/utils/inventory.service.test.ts` (`parseQuantity` y validadores).
- **Mutaciones**, todas detectadas y deshechas: sin Bearer; `quantity` como texto; `office` del formulario en vez del activo (en la entrada y, tras reforzar el test con un activo de Miami, en la salida); `insufficient_stock` sin `field`; reserva a `NEXT_PUBLIC_API_URL`.
- **Validación** (línea base → F1): `build` correcto; `tsc` y `lint` sin errores; `node:test` 344 → 386; Jest 161 → 187.
- **422 (corregido el 2026-10-20, opción 3 del usuario):** junto a cada campo, un texto propio en español y, debajo, el `msg` de la API si es utilizable. Así se cumple también el «extrae el mensaje del cuerpo» del brief.

---

## 2026-10-18 — Hito 5, F5: documentación de cierre y verificación final (hito hecho)

**Estado: hecho y verificado, sin comitear** (el usuario revisa antes del commit), en `feature/inventory-orm`, sobre F4 (`f004944`). **El Hito 5 (F1–F5) está hecho.** ~~Pendiente: commit de F5, push y PR, que hace el usuario.~~ *Corregido el 2026-10-19: comiteado, PR #21 integrada en `main` (merge `8e5448e`).*

- **Documentación:**
  - `services/api/SPECS.md`: Parte F (§34–§40) con requisitos, decisiones D1–D11 y F2–F4, equivalencia con los nombres del enunciado, contrato, errores y esquema; referencias en la cabecera, §4 y §7.
  - `services/api/README.md`: sección «Inventario (Hito 5)» (Supabase y Transaction pooler, `DATABASE_URL`, arranque, seed con su salida y endpoints); también la tabla general de endpoints, la configuración, los tests y la estructura.
  - `services/api/TESTING.md`: §13 (qué cubre, cómo ejecutarlo y las mutaciones); el título pasa a cubrir todas las baterías.
  - `docs/local-development.md`: `DATABASE_URL` en el arranque y en las variables.
  - `AGENTS.md` §4: bloque «Inventario (Hito 5)».
  - **Nuevo:** `docs/inventory-review.md`, guía de revisión con trazabilidad, comandos de PowerShell, recorrido en `/docs`, RLS en Supabase y lo no verificado.
  - **Memory-bank:** `techContext.md` (fila del inventario y decisión «Inventario: doble base de datos»; el recuento de la suite `unittest` pasa a 406) y `projectbrief.md` (fila de Tecnología, Sergio Molina, NXV-0201, solo con datos del CONTEXT).
- **Errores en OpenAPI** (pedido en la revisión de F5):
  - `router.py` documenta con `responses=` los errores reales de cada ruta, con el schema `ErrorResponse` (`{detail, code}`, en `schemas.py`), una descripción y ejemplos construidos con los errores de `core/errors.py`;
  - el 400 de la salida lleva dos ejemplos, `office_mismatch` e `insufficient_stock` (mensaje literal);
  - el comportamiento no cambia;
  - 3 tests nuevos (`OpenApiErrorsTests`) leen `/openapi.json`; dos mutaciones (sin el 503 común, sin el ejemplo de stock) detectadas y deshechas;
  - mencionado en `SPECS.md` §38 y en la guía.
- **Arreglo menor:** `services/api/app/core/errors.py` había perdido el salto de línea final en F2. Por eso `git diff main..HEAD --stat` daba una línea más sin `--ignore-cr-at-eol`. Se restaura.
- **Verificación final** (2026-10-18):

| Comprobación | Resultado |
|---|---|
| `services/api`: `unittest` (`AGENTS.md` §4) | 409 OK (312 + 97 del inventario), sin `ResourceWarning` |
| `services/api`: `uv run --no-sync python -m pytest` | 612 OK (515 + 97) |
| `packages/shared` | 81 OK (sin cambios en la rama) |
| `packages/incident-analyzer` | 121 OK, 7 omitidos (sin cambios en la rama) |
| `git diff main --stat`, con y sin `--ignore-cr-at-eol` | idéntico (34 archivos con F5) |
| Secretos en `git log -p main..HEAD` y en `git diff main` | no encontrados: ni el project-ref de Supabase, ni el usuario, la contraseña o el host del pooler, ni la `DATABASE_URL`, ni `JWT_SECRET_KEY`, ni ningún `*.pooler.supabase.com`. Las URL `postgresql://usuario:contraseña@` que aparecen son placeholders o fixtures ficticios |
| `.env`, `.vscode/`, `.coverage` o `data/` en algún commit de la rama | ninguno |
| Enlaces relativos (y anclas) de los 9 documentos tocados | 103 comprobados, 0 rotos |

- **Verificación manual del usuario (2026-10-18):** recorrido en `/docs` contra Supabase, con un login real (*Authorize* con su cuenta; `user_uuid` `45e456e9-…`).
  - `GET /inventory/products` → 200, ids 1–6 y stock 13/0/0/7/15/0;
  - salida de 20 de `asset_id` 1 → 400 `insufficient_stock` con `Available: 13, requested: 20.`;
  - `allocation` sin `assigned_to` → 422 con `loc` `["body", "assigned_to"]`;
  - `GET /inventory/orders` → 200, 7 órdenes con su `user_uuid`;
  - tras reiniciar, `/docs` muestra documentados los errores de las rutas (400/404/401).
  - No registró ninguna orden válida: el neto del seed sigue intacto.
  - En `docs/inventory-review.md` quedan fuera de «lo no verificado» el recorrido en Swagger y el login real.
- **Datos de la demo en Supabase:** cargados con el seed en F4 y no se tocan.
- **Problema conocido:** `docs/context-nexova-gestion-inventario-hito-5.md` no termina en salto de línea; se dejó tal cual porque es el CONTEXT original.

---

## 2026-10-18 — Hito 5, F4: seed `uv run seed-inventory --email …` y `dispose()` del motor

**Estado: hecho y validado, sin comitear** (el usuario revisa cada fase), en `feature/inventory-orm`, sobre F3b (`a9a3fdb`). Siguiente: F5 (documentación de cierre).

- **`app/modules/inventory/seed.py`**, entry point `seed-inventory` en `pyproject.toml`, añadido a `PRINT_ALLOWED` en `test_architecture.py` (mismo motivo que `app/seed.py`).
  - **Datos:** los 6 activos literales del CONTEXT. Las entradas (10 y 5 de `NXV-IT-001`, 8 de `NXV-PER-002`, 20 de `NXV-OFF-001`) y las salidas (2 + 5 + 1) las aprobó el usuario.
  - **Empleados:** `EMPLEADO-FICTICIO-01` y `-02` están documentados en el código como identificadores ficticios, porque el CONTEXT no da empleados.
  - **Neto:** 13/0/0/7/15/0.
  - **Usuario:** se busca por `--email` en TinyDB, normalizado como en el login. El `user_uuid` de las órdenes es su `id`.
  - **Una sola transacción:**
    - activos idempotentes por `sku`;
    - las órdenes de un activo solo se insertan si no tiene ninguna;
    - las órdenes pasan por los schemas de la API y por `service.add_inbound_order` / `add_outbound_order` (sin commit por orden), así que la regla del stock no se reimplementa.
    - Un dato que la API rechazaría → código 1 y no se escribe nada.
  - **Códigos de salida:**
    - 1: configuración (sin `DATABASE_URL`, esquema inválido o falta `--email`, que argparse terminaría con 2), usuario inexistente o inactivo (sin repetir el email), o datos semilla rechazados;
    - 2: base no disponible (Supabase o el TinyDB de usuarios), solo con la clase del error y sin traceback.
- **`service.py`:** la lógica de las órdenes se separa del commit: `add_inbound_order` y `add_outbound_order` hacen `flush` sin commit. `create_*_order` las usan y confirman. Las rutas no cambian.
- **`dispose()`:** el lifespan libera el motor al cerrar, también tras un arranque fallido. Los tests de F2 que usan una app sin lifespan lo liberan con `addCleanup`. Ya no queda ningún `ResourceWarning: unclosed database` en la suite.
- **Tests:** 14 nuevos (13 en `tests/test_inventory_seed.py` y 1 del `dispose`).
  - dos ejecuciones (6/4/3 y luego 0);
  - activo existente con órdenes;
  - datos que rompen el stock → nada escrito;
  - email inexistente, inválido o inactivo → 1;
  - sin `DATABASE_URL` o con otro esquema → 1;
  - base caída → 2, también lanzando el comando en un subproceso;
  - `auth.json` ilegible → 2;
  - `GET /inventory/products` exacto tras el seed (caso del evaluador) y 7 órdenes con el `user_uuid` del usuario.
  - El test de F2 que vigila dónde se abren sesiones admite ahora `seed.py:_seed_database`.
- **Mutaciones**, todas detectadas y deshechas: seed sin buscar el SKU; salidas sin la regla del stock; órdenes duplicadas en la segunda ejecución; lifespan sin `dispose()`.
- **Supabase real** (datos de la demo, **no se borran**):
  - `uv run --env-file .env seed-inventory --email <usuario>` dos veces: 6/0/4/3 y después 0/6/0/0.
  - `uv run` reconstruyó el paquete para crear el entry point; `pip list` no cambió.
  - Con la API arrancada y un JWT del mismo usuario: `GET /inventory/products` → ids 1..6 y stock 13/0/0/7/15/0; `GET /inventory/orders` → 7 órdenes, todas con su `user_uuid`.
  - `data/auth.json` se usó solo para leer (el sha256 no cambió).
- **Validación:**
  - `unittest`: 406 OK (392 + 14).
  - `uv run --no-sync python -m pytest`: 609 OK (595 + 14).

---

## 2026-10-18 — Hito 5, F3b: órdenes de entrada y salida, regla del stock y `GET /inventory/orders`

**Estado: hecho y validado, sin comitear** (el usuario revisa cada fase), en `feature/inventory-orm`, sobre F3a (`c3fc7bf`). Siguiente: F4 (seed).

- **Antes, en F3a (ya comiteada):** la ruta por id se publica como `/inventory/products/{id}`, con un test sobre `/openapi.json`.
- **Base de Supabase:** reiniciada una vez con `TRUNCATE assets, asset_entries, asset_exits RESTART IDENTITY CASCADE`, con autorización del usuario y las tablas ya vacías. Se hizo con un script fuera del repo.
- **Schemas** (`schemas.py`):
  - `InboundOrderCreate` y `OutboundOrderCreate`: `extra="forbid"`, así que `user_uuid` en el body da 422.
  - `quantity`: entero estricto entre 1 y 2147483647. `asset_id`: entero estricto.
  - La coherencia de `assigned_to` es un `field_validator` que lee `exit_type` de `info.data`, con `validate_default=True`: el 422 sale con `loc` `["body", "assigned_to"]`, también cuando el campo falta.
  - Respuestas: `InboundOrderRead` y `OutboundOrderRead` (`type` literal, activo embebido `AssetSummary`, `created_at` con zona) y `OrderRead`, la unión discriminada por `type`.
  - `QUANTITY_MAX` va en `vocabulary.py`.
- **Service** (`service.py`):
  - `user_uuid` es el `id` del usuario de `get_current_user`, declarado en la ruta (FastAPI lo resuelve una sola vez por petición).
  - **Entrada:** 404 `asset_not_found` → 400 `office_mismatch` → insertar.
  - **Salida:** `locked_asset_query` (`SELECT … FOR UPDATE`) → 404 → oficina → stock → 400 `insufficient_stock` con el mensaje literal del CONTEXT → insertar y commit, todo en la misma transacción. Si algo falla no se hace commit y `get_db` cierra la sesión.
  - **`GET /orders`:** dos consultas con JOIN a `assets`, ordenadas por `created_at` descendente; a igual fecha, salidas antes que entradas y, dentro de cada tipo, `id` descendente. `created_at` sale siempre en UTC, también desde SQLite.
  - Errores nuevos `OfficeMismatchError` e `InsufficientStockError`, en `core/errors.py`.
- **Tests:**
  - 24 nuevos, en `tests/test_inventory_orders.py`.
  - `InventoryTestCase` pasa a `tests/inventory_support.py`, compartido con `test_inventory_products.py`.
  - El test de «ningún ORM» cubre ahora las 6 rutas y despliega `list[...]`, uniones y `Annotated`.
- **Mutaciones**, todas detectadas y deshechas:
  - sin `FOR UPDATE`;
  - el stock comprobado después de insertar;
  - `>=` en vez de `>` (salida igual al stock rechazada);
  - sin comprobar la oficina, en la salida y en la entrada;
  - `user_uuid` tomado del body;
  - N+1 en `GET /orders`;
  - el validador de `assigned_to` sobre el body.
- **Supabase real** (usuario temporal en una TinyDB temporal):
  - entrada de 5; salida de 7 → 400 con el mensaje exacto; `allocation` de 3 → 201;
  - stock 2 y `GET /orders` con 2 órdenes;
  - **concurrencia:** dos salidas de 5 a la vez sobre un stock de 5 → una 201 y una 400 `Available: 0`. La segunda esperó al bloqueo y vio el stock que dejó la primera.
  - Después se borró todo lo creado y se volvió a hacer `TRUNCATE … RESTART IDENTITY`: la base queda vacía, con los ids desde 1 para el seed.
- **Validación:**
  - `unittest`: 392 OK (368 + 24).
  - `uv run --no-sync python -m pytest`: 595 OK (571 + 24).

---

## 2026-10-18 — Hito 5, F3a: schemas, `service.py` y rutas de productos

**Estado: hecho y validado, sin comitear** (el usuario revisa cada fase), en `feature/inventory-orm`, sobre F2 (`d68d93e`). Quedan las órdenes para F3b.

- **`vocabulary.py`:** `AssetCategory`, `Office`, `ExitType`, `TEXT_MAX_LENGTH` y `USER_UUID_LENGTH`, importados por `models.py` y por `schemas.py`. Así `schemas.py` no importa `models.py`, y un test lo vigila.
- **`schemas.py`:** Pydantic puro.
  - `AssetCreate`: `extra="forbid"`; textos sin espacios en los extremos, no vacíos y de 200 caracteres como máximo; vocabulario cerrado.
  - `AssetRead`: añade `current_stock`.
- **`service.py`:**
  - el stock se calcula en la misma consulta que lee los activos: subconsultas agregadas por `asset_id`, `LEFT JOIN` y `COALESCE`, ordenado por `id`;
  - activo inexistente → 404 `asset_not_found`;
  - el alta comprueba antes el SKU y, si el `UNIQUE` lanza `IntegrityError` en el commit, hace rollback, vuelve a comprobar y responde 409 `sku_already_exists`. Cualquier otro `IntegrityError` sigue siendo el 500 opaco.
  - Los errores nuevos están en `core/errors.py` con mensajes fijos (no repiten el SKU).
- **`router.py`:**
  - `APIRouter(prefix="/inventory", tags=["inventory"])` con `GET` y `POST /inventory/products` y `GET /inventory/products/{id}` (el parámetro se llama `id`, como en el enunciado, también en OpenAPI; un test lo comprueba);
  - `response_model` en todas, sesión por `Depends(get_db)`;
  - registrado en `main.py` con `dependencies=authenticated`.
- **Tests:** 20, en `tests/test_inventory_products.py`, con `with TestClient`.
  - Casos felices, 401 en las 3 rutas, 404, 409 (también la carrera simulada) y 422 (vocabulario, extras, `current_stock`, textos).
  - Stock: 10 + 5 − 2 − 1 = 12. Un JOIN sin agregar daría 24.
  - Consultas: una sola, igual con 1 y con 20 activos con órdenes.
  - Ningún `response_model` hereda de SQLModel.
  - FastAPI 0.141 guarda los routers incluidos como `_IncludedRouter` en `app.routes`, así que el test recorre `inventory_router.routes` y comprueba las rutas publicadas en `/openapi.json`, que deben ser exactamente `/inventory/products/{id}`.
- **Mutaciones**, todas detectadas y deshechas: JOIN sin agregar antes; N+1 (stock por activo en un bucle); sin capturar el `IntegrityError`; sin `extra="forbid"`; ruta que devuelve el ORM; sin `COALESCE`; router sin JWT.
- **Supabase real:**
  - `POST` de un activo de prueba → 201 con `current_stock: 0`;
  - `GET` por id y el listado → stock 0;
  - el `POST` repetido → 409 y sin token → 401;
  - después se borró con SQL: 0 activos y 0 órdenes en la base.
  - **Problema conocido:** la secuencia de `assets.id` ya avanzó, así que el primer activo del seed no tendrá `id = 1`.
- **Validación:**
  - `unittest`: 368 OK (348 + 20).
  - `uv run --no-sync python -m pytest`: 571 OK (551 + 20).

---

## 2026-10-18 — Hito 5, F2: configuración, motor, `get_db`, modelos ORM, lifespan (tablas + RLS) y 503

**Estado: hecho y validado, sin comitear** (el usuario revisa cada fase), en `feature/inventory-orm`, sobre F1 (`6b977af`). Todavía no hay rutas `/inventory` (F3a y F3b).

- **Configuración** (`app/core/config.py`):
  - `DATABASE_URL` obligatoria al arrancar: `require_database()`, que `create_app` llama después de `require_auth()`.
  - `repr=False` y `ConfigError` sin repetir la URL.
  - El esquema se valida solo en `from_env` (`postgresql://` y `postgresql+psycopg2://`), así que los tests inyectan `Settings(database_url="sqlite://")`.
- **`app/modules/inventory/database.py`:**
  - `build_engine`, un motor por app en `app.state.inventory_engine`, sin motor ni sesión a nivel de módulo.
    - **Postgres:** `NullPool`, `connect_timeout=5`, `hide_parameters=True`.
    - **Driver:** `postgresql://` pasa a `postgresql+psycopg2` con `make_url`, porque SQLAlchemy 2.1 usa psycopg v3 por defecto.
    - **SQLite:** `StaticPool` y `PRAGMA foreign_keys=ON`.
    - **URL ilegible:** `ConfigError` sin la URL y sin encadenar la excepción.
  - `init_db`: `create_all` y luego `ALTER TABLE … ENABLE ROW LEVEL SECURITY` en las tres tablas, solo en Postgres, en una transacción. Es idempotente.
  - `inventory_lifespan` lo ejecuta al arrancar. Si falla, `init_db` lanza `InventoryStartupError` con un mensaje fijo (`inventory database is unavailable at startup: <Clase>`). Se lanza fuera del `except`, sin `__cause__` ni `__context__`, con el mismo patrón que `GuardedJSONStorage` (A2).
  - uvicorn imprime la traza de esa excepción, sin la original, y termina con código 3 (`STARTUP_FAILURE`).
  - *Una primera versión usaba `os._exit(1)`; el usuario la rechazó en la revisión porque mata cualquier proceso que ejecute el lifespan, como pytest o `with TestClient`.*
  - `get_db`: una `Session` por petición.
- **`models.py`:**
  - `Asset`, `AssetEntry` y `AssetExit` (tablas `assets`, `asset_entries` y `asset_exits`).
  - FK con índice en `asset_id`, `UNIQUE` global en `sku`, `TIMESTAMPTZ` y vocabulario en VARCHAR (sin ENUM nativos).
  - `CHECK` de `quantity > 0`, del vocabulario y de la coherencia de `assigned_to`.
  - Sin tabla de usuarios.
- **503** (`app/core/errors.py`):
  - `OperationalError`, `InterfaceError` y `TimeoutError` de SQLAlchemy → 503 `storage_unavailable`;
  - el log solo lleva `storage inventory is unavailable: <Clase>`;
  - el resto de errores de la base siguen siendo el 500 opaco.
- **Soporte de tests, cambio mínimo:** `TEST_DATABASE_URL = "sqlite://"` en `tests/support.py`, en `with_test_auth`, en `AuthTestCase` y en `AuthConfigTests.valid()`. Los clientes existentes no usan `with TestClient`: no ejecutan el lifespan ni tocan la base.
- **Tests nuevos:** 36, en `tests/test_inventory_database.py` y `tests/test_inventory_startup.py`.
  - **En proceso:** `with TestClient(app)` con la base caída lanza `InventoryStartupError` sin encadenar, y después otra app arranca en el mismo proceso.
  - **Con uvicorn real** contra un puerto local cerrado: código 3, y la salida no lleva usuario, contraseña, host, base, `postgresql://`, `psycopg2` ni la excepción original.
  - **Mutaciones**, todas detectadas y deshechas: sin `PRAGMA`; sin la llamada a RLS en `init_db`; sin el `ALTER`; con una sesión a nivel de módulo; con una sesión cacheada en `get_db`; sin forzar psycopg2; `InventoryStartupError` lanzada dentro del `except` (uvicorn imprime entonces `localhost` y `psycopg2`).
- **Supabase real:**
  - antes del arranque, las tres tablas no existían;
  - tras `uv run --env-file .env uvicorn app.main:create_app --factory`, existen con `relrowsecurity=True`, `relforcerowsecurity=False` y 0 políticas;
  - un segundo arranque también termina bien (idempotente).
- **Sin `DATABASE_URL`:** `ConfigError: DATABASE_URL is required (see services/api/.env.example)`, con la traza de uvicorn al cargar la factory. Es el mismo comportamiento que ya tenía la falta de `JWT_SECRET_KEY` y no muestra ningún secreto.
- **Validación:**
  - `unittest`: 348 OK (312 + 36).
  - `uv run --no-sync python -m pytest`: 551 OK (515 + 36).

---

## 2026-10-17 — Hito 5 (inventario con SQLModel y Supabase), F1: rama, CONTEXT y dependencias

**Estado: hecho y validado, sin comitear** (el usuario revisa cada fase antes del commit), en `feature/inventory-orm`, creada desde `main` en `ef1e083` (merge de la PR #20). Primera fase del plan aprobado por el usuario (F1, F2, F3a, F3b, F4 y F5). Todavía no hay código de inventario.

- **CONTEXT del hito versionado:** `docs/context-nexova-gestion-inventario-hito-5.md`, sin cambios de contenido (solo finales de línea a LF).
- **Dependencias directas nuevas (autorizadas por el enunciado):**
  - `sqlmodel>=0.0.48,<0.0.49` (instalada 0.0.48);
  - `psycopg2-binary>=2.9.13,<2.10` (instalada 2.9.13; tiene wheel `cp314-win_amd64`).
  - Única transitiva nueva: SQLAlchemy 2.1.5.
  - Añadidas con `uv add --no-sync` e instaladas con `uv run`, que sincroniza de forma inexacta.
  - `pip list` antes y después: solo aparecen esos tres paquetes; `nexova-shared` y `nexova-incident-analyzer` siguen instalados.
- **`.env.example`:** `DATABASE_URL=` vacía, con un comentario sobre el Transaction pooler (puerto 6543) y los esquemas aceptados. Será obligatoria a partir de F2. `.env` no se ha tocado.
- **Conexión real:** un `SELECT 1` contra Supabase con un script fuera del repo responde `ok`. Solo imprime `ok` o la clase del error.
- **Hallazgo para F2:** SQLAlchemy 2.1 resuelve `postgresql://` con psycopg (v3), que no está instalado; con la URL tal cual, `create_engine` falla con `ModuleNotFoundError`. El motor tendrá que fijar `postgresql+psycopg2` al construirse.
- **Validación:**
  - `unittest`: 312 OK.
  - `uv run pytest`: 515 OK, con 1 aviso de Starlette sobre httpx que no viene de las dependencias nuevas.
  - Lanzada como `uv run --no-sync python -m pytest`, porque el Control de aplicaciones de Windows bloquea hoy `.venv/Scripts/pytest.exe` (os error 4551). Ese ejecutable es del 2026-10-10 y F1 no lo ha cambiado.

---

## 2026-10-13 — Memory-bank: AUTH-088 integrada en `main`

**Estado: hecho** en `chore/memory-bank-auth088-merged`, creada desde `main` en `a56e346`. Solo documentación; sin impacto técnico.

- **Hechos comprobados con git** (`git fetch` + `git log --merges main`): `main` está en `a56e346`, el merge de la PR #19 (`feature/auth-088-test-suite`, 2026-10-13). Antes, la PR #18 (`feature/error-handling-audit`, merge `843ae26`, 2026-10-10) y la PR #17 (`feature/centralized-incident-manager`, merge `6dfa013`, 2026-10-08).
- **`progress.md`:** la entrada de cierre de AUTH-088 decía «sin subir»; corregida.
- **`techContext.md`:** el estado verificado de `origin/main` pasa de `6dfa013` a `a56e346`, con las PRs #18 y #19.
- **`AGENTS.md` §4:** el gestor centralizado de incidencias deja de figurar «pendiente de PR».

---

## 2026-10-13 — AUTH-088: cierre de la rama (verificación final)

**Estado: rama `feature/auth-088-test-suite` completa y verificada.** ~~Sin subir; push y PR los hace el usuario.~~ *Corregido el 2026-10-13: integrada en `main` con la PR #19 (merge `a56e346`).* 13 commits sobre `main` (`843ae26`): F1 a F8, tres `fix` (`65cfb36` tope de minutos, `988ff96` byte NUL, `1ddaaf8` título con emojis) y los `docs`.

**Verificación final** (HEAD frente a `main`; los totales de `main` se midieron sobre una copia extraída con `git archive` y los `node_modules` del repo enlazados con una unión de directorio, ya eliminada):

| Suite | `main` (`843ae26`) | HEAD |
|---|---|---|
| `services/api`: `uv run pytest` | — (sin pytest) | 515 OK |
| `services/api`: `unittest` (`AGENTS.md`) | 312 OK | 312 OK |
| Cobertura global de `app/` | 97 % | 98 % |
| Cobertura de auth (`--fail-under=70`) | 96 % | 99 % |
| Cobertura de los módulos de API-042 | 99 % | 99 % |
| `uis/backoffice`: `node:test` | 344 OK | 344 OK |
| `uis/backoffice`: `npm run test:jest` | — (sin Jest) | 161 OK |
| `uis/backoffice`: `tsc`, `lint` y `build` | no se reejecutaron | limpios |
| `packages/shared` | 81 OK (sin cambios en la rama) | 81 OK |
| `packages/incident-analyzer` | 121 OK, 7 omitidos (sin cambios) | 121 OK, 7 omitidos |
| `src/`: `npm run check` | 97 OK (sin cambios) | 97 OK |

- **`git diff main..HEAD --stat`:** idéntico con y sin `--ignore-cr-at-eol` (44 archivos).
- **Sin archivos que no deban subir:** ni `.vscode/`, ni `.env` (solo `.env.example`), ni `.coverage`, `coverage/`, `htmlcov/` o bases de datos.
- **Dependencias directas nuevas:** solo pytest, pytest-cov y httpx (grupo `dev` de uv), y jest, ts-jest y @types/jest. El resto de `uv.lock` y `package-lock.json` son transitivas; no se elimina ni cambia ninguna existente.
- **Huella de `services/api/data/*.json`:** idéntica.
- **Relectura de `TESTING.md` como evaluador:**
  - quitada la jerga «RP1»/«RP3» de §4;
  - el tiempo de la suite completa pasa a «~1–2 min» (hoy, 109 s);
  - aclarado que los 112 tests de Jest de auth son parte de los 161;
  - el título y las filas mencionan también los extras.
  - Enlaces comprobados con un script.
- **Incidencias de la verificación:** un worktree de `main` en el scratchpad falló al poblarse (probablemente por la longitud de la ruta en Windows). No quedó registrado y el repo no se vio afectado. Se usó `git archive` en su lugar.

---

## 2026-10-13 — AUTH-088, F8 (extra FE-019): utilidades del frontend con Jest (y el bug del título con emojis)

**Estado: hecho, validado y comiteado** en `feature/auth-088-test-suite`: el fix en `1ddaaf8` (`fix(backoffice)`, con sus tests), los tests en `1c9ed4a` (`test(backoffice)`) y la documentación en el commit `docs` siguiente.

**Qué se hizo:**
- **`uis/backoffice/__tests__/utils/`:** 49 tests en 4 archivos. `node:test` ya cubría los casos generales, así que aquí van los límites que faltaban:
  - `supplier-renewal.test.ts` (`daysUntil`, `renewalInfo`): hoy, día 59 (29-02-2028), día 60 y día 61 alrededor de un año bisiesto; la hora del día y los cambios de horario de 2026 no alteran la cuenta; 2026-02-30, 2027-02-29, 2026-2-3, mes 13 o 0, 2026-04-31 y espacios → `null`; `null` y fecha pasada;
  - `suppliers.service.test.ts` (`parseRate`, `validateSupplierForm`): coma decimal; `0,00`, separador de miles, signos, símbolo de moneda, `Infinity` y `NaN` → `null`; las fechas y el email opcionales no se validan en el cliente;
  - `incident-manager.service.test.ts` (`countCharacters`, `validateIncidentForm`, `messageForApiError`): el límite del título (los tests llegaron con el fix), la descripción en blanco, la sede obligatoria para cualquier origen y los textos por código;
  - `api-error-body.test.ts` (`normalizeApiErrorBody`): un `detail` de texto se conserva y uno estructurado se descarta.
- **`jest.config.mjs`:** `collectCoverageFrom` añade `lib/supplier-renewal.ts`, `services/suppliers.service.ts` y `services/incident-manager.service.ts`.
- **README del backoffice:** el párrafo de Jest incluye las utilidades.

**Bug encontrado y corregido** (entrada en `TESTING.md` §5, tercera columna):
- **Qué lo destapó:** un caso límite de esta batería: ¿el cliente cuenta los caracteres del título como la API?
- **Síntoma:** con 61 emojis, el formulario de alta de incidencias decía «no puede superar los 120 caracteres» y el contador marcaba 122 / 120. La API acepta ese título (61 caracteres).
- **Causa:** `validateIncidentForm` y el contador de `incident-form.tsx` medían con `.length` (unidades UTF-16: un emoji vale 2), y la API con `len()` de Python (caracteres).
- **Corrección (opción a del usuario):** `countCharacters` (`[...value].length`) en `services/incident-manager.service.ts`, usada por la validación y por el contador.
- **Mismo patrón en el resto del backoffice:** revisado, no hay más. Era el único límite de longitud que comprobaba el cliente; el perfil (200), el email (254) y la contraseña (8 y 72 bytes) solo los valida la API.
- **Commit:** `1ddaaf8`.
- **Tests:** `61 emojis are accepted` y el resto del límite del título (120 / 121 ASCII, 60, 120 y 121 emojis).

**Validación:**
- `npm run test:jest`: 161 OK (112 de auth y 49 de utilidades) en ~1 s.
- `tsc`, `lint` y `build` limpios; `node:test`: 344 de 344 OK.
- **Cobertura (líneas):**
  - `supplier-renewal.ts`: 100 %;
  - `suppliers.service.ts`: 35,2 %;
  - `incident-manager.service.ts`: 44,3 %;
  - `normalizers.ts`: 58,5 %.
  - Las cinco funciones probadas quedan al 100 %; lo no cubierto son los `build*Payload`, las clases de error y la parte HTTP, que cubre `node:test`.
- **Mutaciones**, todas detectadas y deshechas, con `git diff` de `lib/`, `services/` y `hooks/` vacío:
  - ventana sin el día 60;
  - sin la comprobación de calendario (6 tests);
  - `parseRate` sin coma decimal (3);
  - `status`/`invalid_choice` con el texto genérico;
  - descripción sin recortar;
  - volver a `.length` (3).

---

## 2026-10-13 — AUTH-088, F7 (extra API-042): proveedores y gestor de incidencias con pytest

**Estado: hecho, validado y comiteado** en `feature/auth-088-test-suite`: los tests en `63ef418` (`test(api)`) y la documentación en el commit `docs` siguiente.

**Qué se hizo:**
- **Antes de escribir:** revisados `test_suppliers_api.py` y `test_incident_manager_*.py`. Cubrían el contrato HTTP y el repositorio del gestor por dentro (transiciones, filtros, orden con fechas distintas y seed). Esta batería fija lo que solo se probaba por HTTP o no se probaba:
  - las funciones de ruta de los dos grupos;
  - `updated_at` con el reloj controlado;
  - el desempate por `id` con la misma fecha;
  - una transición inválida deja el archivo intacto byte a byte.
- **`conftest.py`:** fixtures `supplier_repo` e `incident_repo` (base temporal y reloj del test); el docstring menciona las dos baterías.
- **`test_suppliers_logic.py`:** 30 tests:
  - alta con id y hora;
  - límites de tarifa y fecha (0,01, entera, 29-02-2028, 2026-02-29, 2026-3-1);
  - reglas del CONTEXT (moneda/país, enumeraciones, tarifa de texto o infinita, `id`/`updated_at` del cliente);
  - filtros (categoría entre varias, AND, vacío);
  - 404 en lectura, tarifa, estado y borrado sin escribir;
  - la tarifa registra la hora y el estado no;
  - borrado y doble borrado;
  - seed idempotente por `name` sin pisar.
- **`test_incident_manager_logic.py`:** 30 tests:
  - alta `open` con texto recortado y fechas del reloj;
  - título de 120 / 121;
  - 400 sin escribir;
  - filtros AND (cada incidencia descartada difiere en un solo campo);
  - orden y desempate por `id`;
  - filtro fuera del vocabulario → 400;
  - resumen con datos y vacío;
  - `get` y 404;
  - transición válida (solo `status` y `updated_at`), `open → discarded` y `discarded` final;
  - transición inválida sin tocar el archivo;
  - 404 y cuerpo mal formado;
  - seed idempotente por clave de origen, con la fecha y el estado del histórico.

**Hallazgo documentado, no corregido** (decisión del usuario): TinyDB reutiliza el `id` del último proveedor borrado (se borra el 2, se crea otro y recibe el 2). Ningún documento lo prohíbe (D-SUP-4, D-AUTH-2). Está en `TESTING.md` §7, sin test que lo fije.

**Validación:**
- `uv run pytest`: 515 OK (455 + 60). Huella de `data/` idéntica.
- Cobertura de `app/routes/suppliers.py`, `app/database.py`, `app/models.py` y `app/modules/incident_manager/`: **92,6 %** con la batería sola (menos de 1 s) y **99,0 %** con la suite completa.
- Global de `app/`: 98 %; auth: 99 %.
- **Mutaciones**, todas detectadas y deshechas, con `git diff -- app` vacío:
  - el estado del proveedor toca `updated_at`;
  - la tarifa no registra `updated_at`;
  - sin el filtro de categoría;
  - el seed no comprueba el `name`;
  - aceptar una transición inválida;
  - invertir el orden;
  - sin el filtro de origen, de sede o de categoría del gestor;
  - el seed del gestor no comprueba la clave.
  - La del filtro de origen sobrevivió a la primera versión del test de filtros y se reforzó.
- **`TESTING.md`:** §11 (este extra), §12 (FE-019), el tercer bug en §5, el riesgo del id en §7 y los totales de §9.

---

## 2026-10-12 — AUTH-088, F6: Jest para la lógica TypeScript de autenticación (`uis/backoffice`)

**Estado: hecho, validado y comiteado** en `feature/auth-088-test-suite`, después de F5 (`f482e02`). No ha destapado ningún bug.

**Dependencias** (autorizadas por el ticket; solo `devDependencies`):
- **Versiones:** `jest ^30.5.2`, `ts-jest ^29.4.14` y `@types/jest ^30.0.0`.
- **Compatibilidad comprobada con `npm view`:** ts-jest 29.4.14 declara `jest ^29 || ^30` y `typescript >=4.3 <7`; el TypeScript instalado es la 5.9.3. @types/jest 30 corresponde a Jest 30.
- **`package-lock.json`:** solo altas (243 paquetes). Ninguna versión existente cambia ni se elimina; solo cambian las `devDependencies` de la entrada raíz. Con el algoritmo `histogram`, el diff son 3578 inserciones y 0 borrados; el diff por defecto de git aparenta 2306 borrados por cómo alinea.
- **`@parcel/watcher` 2.6.0:** transitiva de `jest-haste-map`. npm no ejecutó su install script (política `allowScripts`) y no se ha aprobado; Jest funciona sin él.

**Qué se hizo:**
- **`jest.config.mjs`:** entorno `node`; `roots` y `testMatch` limitados a `__tests__/**/*.test.ts`, así que `tests/*.test.mjs` sigue con `node:test`; `@/` → `<rootDir>/`; ts-jest en CommonJS; `.next/` ignorado; `collectCoverageFrom` con los cinco archivos de auth.
- **`package.json`:** script `"test:jest": "jest --coverage"`.
- **`coverage/`:** `/coverage` ya estaba en el `.gitignore` del backoffice (plantilla de Next). Se añade `coverage/**` a los ignorados de `eslint.config.mjs`, porque si no ESLint analiza el informe que genera Jest (daba un aviso).
- **`__tests__/support/`:**
  - `fake-browser.ts`: Storage en memoria y `window` con `addEventListener` y `removeEventListener`;
  - `fake-api-client.ts`: cumple la interfaz `ApiClient`.
  - `__tests__/` queda preparado para las utilidades de FE-019.
- **`__tests__/auth/`:** 112 tests en 5 archivos:
  - `auth-token`: con `jest.isolateModules` y `jest.requireActual` por el estado del módulo;
  - `auth-routes`;
  - `auth.service`: los `validate*`, los `build*`, `buildLoginForm` y `createAuthService` con el cliente falso;
  - `normalizers` (parte de auth);
  - `use-auth-session`: reducer, estado derivado, textos y, además de lo pedido, `createAuthSessionController`.
- **Añadidos durante la fase** (para cubrir lógica de auth que la cobertura dejó ver): `getCurrentUser` (401 → `session_expired`), `updateProfile`, `requestPasswordReset`, el 422 del registro por campo y `registered_login_failed`.

**Verificado:**
- `npx jest --coverage` y `npm run test:jest`: 112 OK y código de salida 0.
- Cobertura de líneas (Jest):
  - `auth-routes` y `auth-token`: 100 %;
  - `auth.service`: 93,4 %;
  - `use-auth-session`: 80,3 % (sin el hook de React);
  - `normalizers`: 58,5 % (lo no cubierto no es de auth);
  - total de los cinco archivos: 80,2 %.
- `npx tsc --noEmit`, `npm run lint` y `npm run build`: limpios.
- `node:test` con el comando de `AGENTS.md`: 344 de 344 OK.
- **Mutaciones**, todas detectadas y deshechas, con `git diff -- uis/backoffice/lib uis/backoffice/services uis/backoffice/hooks` vacío:
  - `readAuthToken` sin `trim` → falla `a token made only of spaces…`;
  - `/reset-password` tratada como solo pública → falla `/reset-password renders with session authenticated…`;
  - guardar el token aunque la normalización falle → fallan 2 tests del login;
  - `normalizeAccessToken` acepta un `expires_in` no entero → fallan 3 tests.
- **Sin lógica de tokens ni de hash en TypeScript:** buscados `atob`, `jwt-decode`, `bcrypt`, `crypto.subtle` y `createHash` en el código de producción, sin coincidencias. Documentado en `TESTING.md` §10.

**Documentación:**
- `TESTING.md` §10 (Jest);
- `uis/backoffice/README.md` («Validación»), con el enlace a `TESTING.md`;
- `uis/backoffice/CLAUDE.md`: la excepción de dependencias y dónde va cada tipo de test;
- `AGENTS.md` §4: `npm run test:jest` en la fila del backoffice;
- `techContext.md`: las dependencias del backoffice.

---

## 2026-10-12 — AUTH-088, F5: `services/api/TESTING.md` y documentación

**Estado: hecho, validado y comiteado** en `feature/auth-088-test-suite`, después de F4 (`9a47153`). A petición del usuario, §6 de `TESTING.md` explica también cómo se usó la IA (propuso el plan y los casos; el desarrollador decidió qué entraba y revisó cada test y corrección). Antes de F5, el test de concurrencia de F4 se ajustó: `join(timeout=10)`, `assert not thread.is_alive()` e hilos `daemon` (va en el commit de F4).

**Qué se hizo:**
- **`services/api/TESTING.md` (nuevo, breve):**
  - qué cubre y por qué;
  - cómo ejecutar, con los comandos comprobados en PowerShell (la cobertura de auth en un solo comando con `--cov=app.auth … --cov-fail-under=70`, más la alternativa `uv run python -m coverage report …`), la nota sobre `coverage.exe` y el aviso de `uv sync` con la reinstalación;
  - huecos marcados para Jest (F6) y para los extras (F7 y F8);
  - el plan por endpoint (12 más JWT y configuración: feliz, límite, fallo y archivo);
  - por qué estos casos y la tabla de mutaciones;
  - los dos bugs (`65cfb36` y `988ff96`);
  - los casos de la IA, aceptados y solo documentados;
  - los riesgos M-1…M-3, L-1…L-6 y el H-1 residual;
  - los límites de la batería y los resultados.
- **Enlaces a `TESTING.md`:** desde `AGENTS.md` §4 (fila de `services/api`, con `uv run pytest` como alternativa válida y «no usar `uv sync`») y desde `services/api/README.md` («Tests»). El README aclara además que el comando `unittest` no recoge la batería de AUTH-088. El README raíz no se toca (decisión del usuario).
- **Byte NUL documentado:** en la línea de contraseñas de `services/api/README.md` y en la fila «Validación de entrada» de `docs/auth-password-reset.md` §11.
- **`docs/auth-password-reset.md` §14:** L-4, resuelto por A1 (`24f0e0d`).
- **`techContext.md`:** la fila de la API ya no dice que pytest «ejecuta la misma suite».

**Verificado durante F5:**
- **Comandos literales en PowerShell desde `services/api`:**
  - `uv run pytest` → 455 OK en ~51 s;
  - `uv run pytest --cov` → cobertura global de `app/` del 98 %;
  - la cobertura de auth en un solo comando → 98,93 % («Required test coverage of 70% reached»);
  - `uv run python -m coverage report --include=… --fail-under=70` → 99 % y código de salida 0;
  - solo la batería nueva con la cobertura de auth → 143 OK, 85,63 %, en ~10 s;
  - el comando `unittest` de `AGENTS.md` desde la raíz → 312 OK en ~41 s.
- **`coverage.exe`:** hoy arranca (en F1 lo bloqueó el Control de aplicaciones); la nota lo dice así.
- **Detección de mutaciones de F2:** vueltas a ejecutar para saber qué test detecta cada una:
  - `*60` → `*1`: 8 casos de 4 tests;
  - sin `require_exp`: el caso `[sin exp]`;
  - aceptar HS512: el caso `[HS512 …]`;
  - sin el burn de la ruta: 4 casos del test del email mal formado;
  - sin el tope: los 2 casos del test estricto.
  - `app/` queda intacto.
- **Comportamientos de los casos solo documentados:**
  - una contraseña de 8 espacios se acepta;
  - un email Unicode se acepta y se pasa a minúsculas;
  - un `iat` en el futuro se acepta, pero un `nbf` en el futuro lo rechaza python-jose;
  - un perfil `"   "` se guarda como `""`.
- **Enlaces relativos y anclas** de `TESTING.md`, `AGENTS.md`, `services/api/README.md` y `docs/auth-password-reset.md`: todos resuelven (script de comprobación).

**Pendiente para F6:**
- el enlace a `TESTING.md` desde `uis/backoffice/README.md`, cuando exista la sección de Jest;
- rellenar el hueco de Jest en `TESTING.md`;
- `coverage/` en el `.gitignore` del backoffice;
- la excepción de dependencias en `uis/backoffice/CLAUDE.md`.

---

## 2026-10-12 — AUTH-088, F4: tests de recuperación y cambio de contraseña

**Estado: hecho, validado y comiteado** en `feature/auth-088-test-suite`, después de F3 (`d7565a6`). No ha destapado ningún bug.

**Qué se hizo** (sin TestClient: rutas, servicio y repositorio llamados directamente):
- **`conftest.py`:**
  - `fake_request()`: un `Request` mínimo con IP de TEST-NET-3, para la auditoría;
  - `read_table`: lee una tabla de la base temporal;
  - `bcrypt_verify_calls`: el espía de bcrypt, movido aquí desde `test_login.py` porque ahora lo usan dos archivos.
- **`test_forgot_password.py`:** 8 tests (FP1–FP4). La ruta se llama con un `BackgroundTasks` real y se inspeccionan las tareas encoladas:
  - email registrado: en la base solo el SHA-256 (el token en claro no aparece en el archivo), `expires_at` según el reloj, auditoría `reset_requested` con IP, y la tarea encolada envía el enlace con ese token;
  - email desconocido o usuario inactivo: la misma respuesta, sin fila de token, sin tarea y con la auditoría `unknown_email` sin `user_id`;
  - email normalizado; un único pendiente tras dos peticiones (el primero da `UNKNOWN`); purga de los caducados de otros usuarios;
  - el sender que falla y `DisabledEmailSender`: no lanzan, y el log de `nexova.api` es exactamente «… could not be delivered: <Clase>», sin traza, sin email y sin token (con `tests/support.capture_logs`).
- **`test_reset_password.py`:** 14 tests (RP1–RP4 y la concurrencia):
  - la contraseña nueva vale y la antigua no; `used_at` y la auditoría `reset_completed`;
  - 1 s antes de `expires_at` es válido; justo en `expires_at`, `EXPIRED`;
  - tras un reset correcto, los demás pendientes dejan de valer. El segundo pendiente se fabrica a mano, porque hoy `replace_reset_token` deja uno solo: es defensa en profundidad;
  - usado, caducado, anulado por un enlace nuevo o por change-password, usuario borrado o inactivo, y desconocido → el mismo `InvalidResetTokenError`, sin cambiar el usuario, y la auditoría `reset_rejected` con el motivo real. El `user_id` es `None` cuando la fila del token ya no existe;
  - token `""` o de 513 caracteres → validación (512 se acepta).
- **Concurrencia (caso de la IA):** dos `consume_reset_token` con el mismo token, `threading.Barrier(2)` y `sys.setswitchinterval(1e-6)`, sin sleeps, 25 rondas: siempre `[used, valid]`. Los errores de los hilos se anotan en el resultado para que el assert diga qué pasó. Determinista: 20 de 20 ejecuciones en verde.
  - **Bloqueos:** `join(timeout=10)` y `assert not thread.is_alive()` («posible bloqueo en consume_reset_token»), con los hilos `daemon`. Comprobado con un deadlock provocado (adquirir dos veces el lock no reentrante): sin `daemon`, el test fallaba pero pytest no terminaba nunca; con `daemon`, falla a los 10 s y el proceso termina.
  - **Medido con un script desechable** (subclase sin lock, 200 rondas): con lock, 200/200 correctas. Sin lock y con `switchinterval` 1e-6, ninguna ronda correcta: 31 con dos `VALID`, 167 con el archivo TinyDB corrupto (503) y 2 mixtas. Con el intervalo por defecto, 197 corruptas y 2 con doble `VALID`.
  - Conclusión: el lock evita también que la base se corrompa, no solo el doble uso.
- **`test_change_password.py`:** 6 tests (CP1–CP3):
  - cambia la contraseña, la auditoría `password_changed` lleva la IP y se purgan los enlaces de reset;
  - la nueva igual a la actual se acepta (D-PWD-10);
  - una actual de más de 72 bytes, o con NUL (cierra el caso del fix `988ff96`), es incorrecta sin llegar a bcrypt;
  - una actual incorrecta da 400 (no 401), sin cambios y con la auditoría `password_change_rejected`;
  - usuario borrado tras autenticarse → `UserNotFoundError`, sin recrearlo ni auditar el cambio.

**Validación:**
- Suite completa: de 427 a **455 OK**. Los tres archivos nuevos solos: 28 OK.
- `uv run pytest --durations=10` antes de F4: ~1:15 en total. Los 10 tests más lentos son de la suite antigua (TestClient y bcrypt), ninguno de F2/F3; los 5:54 de una ejecución de F3 fueron carga de la máquina.
- Cobertura de auth: **86 %** solo con F2+F3+F4 y **99 %** con la suite completa. Sin cubrir con los nuevos: el cableado de FastAPI en `dependencies.py`, el sender de Resend y `create-admin`, que cubre la suite antigua.
- Mutaciones, todas detectadas y deshechas, con `app/` intacto según `git diff`:
  - `<=` → `<` en la caducidad de `consume_reset_token` → falla el test de `expires_at` exacto;
  - no invalidar los pendientes al pedir un enlace nuevo → fallan el del pendiente único y el de «anulado por un enlace nuevo»;
  - no purgar los resets en change-password → fallan el CP1 y el de «anulado por change-password»;
  - no marcar `used_at` → fallan 4 tests: RP1, la purga, «ya usado» y la concurrencia;
  - quitar el lock de `consume` → falla la concurrencia 10 de 10 veces (8 por archivo corrupto, 1 mixta y 1 por dos `VALID`);
  - que forgot-password encole también para desconocidos → fallan los 2 casos de FP2;
  - extra: el reset no purga los otros pendientes → falla el test de la purga.
- `services/api/data/*.json`: huella idéntica.

---

## 2026-10-12 — AUTH-088, F3: tests de registro, usuarios y perfiles (y el bug del byte NUL)

**Estado: hecho, validado y comiteado** en `feature/auth-088-test-suite`: el fix en `988ff96` (`fix(api)`) y los tests en el commit siguiente (`test(api)`).

**Qué se hizo** (todo sin TestClient: rutas, servicio, repositorio y modelos llamados directamente, con las fixtures de `conftest.py`):
- **`test_register.py`:** 27 tests (R1–R9 y el NUL):
  - el usuario se crea con `role=user`, activo, con hash verificable y con perfil, y la respuesta va sin hash;
  - el email se guarda normalizado; el duplicado exacto, en mayúsculas o con espacios da 409 y no crea un segundo perfil;
  - contraseña de 7/8 caracteres y de 72/73 bytes; multibyte (ñ×36 OK, ñ×37 error, 😀×18 OK, 😀×19 error, ñ×7 error);
  - email o contraseña vacíos; campos prohibidos (`role`, incluso `user`; `hashed_password`, `id`, `is_active`, `user_id`) → `extra_forbidden`;
  - email de 254/255 caracteres; perfil recortado y de 200/201 caracteres;
  - el NUL en cada modelo de contraseña nueva (`UserCreate`, `UserUpdate`, `ResetPasswordRequest`, `ChangePasswordRequest`) → error de validación y bcrypt no se llama (espía de `hash` y `verify`).
- **`test_users.py`:** 25 tests (U1–U11):
  - el admin lista sin hashes; `require_admin` con `user` y `manager` → 403;
  - GET: uno mismo y el admin OK; el admin sobre un inexistente → 404; un no-admin sobre otro → 403, exista o no;
  - PUT: email propio normalizado; cuerpo vacío, `password: null` y `role: null` sin cambios y sin 403; el email propio en mayúsculas no da 409; el email de otro (también en mayúsculas) → 409 sin cambios;
  - H-1: `password` de `user`/`manager` → 403 y no se aplica nada (tampoco el email de la misma petición); `role` de un no-admin → 403; con `role` y `password` a la vez gana la regla del rol;
  - el admin fija la contraseña y el rol de otro; el admin sobre un inexistente (vacío o con email) → 404 y no lo crea;
  - DELETE propio: borra el perfil y el token antiguo da 401; un no-admin sobre otro → 403; el admin sobre un inexistente y el doble borrado → 404.
- **`test_profiles.py`:** 10 tests (P1–P4): GET y PUT parcial; `null` borra, el cuerpo vacío no cambia nada, `strip` y 200/201; campos extra (`user_id`, `id`, `email`) → `extra_forbidden`; un usuario sin perfil → `ProfileNotFoundError` en GET y PUT, y el PUT no lo crea.
- **`test_login.py`** (en el commit del fix): un NUL con email existente o desconocido → el mismo `InvalidCredentialsError`, sin llegar a bcrypt (espía con control positivo).

**Bug encontrado y corregido** (la entrada para «Bugs encontrados» de `services/api/TESTING.md`, F5):
- **Qué lo destapó:** el caso propuesto por la IA y aprobado por el usuario «byte NUL en la contraseña: ¿error de validación o excepción de bcrypt que sería un 500?». Se comprobó llamando a la lógica y con un diagnóstico HTTP desechable sobre una TinyDB temporal, fuera del repo.
- **Síntoma:** `500 internal_error` en `POST /users`, en `POST /auth/login` (con el email existente o desconocido), en `POST /auth/reset-password`, en `POST /auth/change-password` (la contraseña nueva y la actual) y en el `PUT /users/{id}` del admin con `password` (este último, por el mismo `hash_password`; no se probó por HTTP).
- **Causa:** bcrypt no admite el byte NUL y passlib lanza `PasswordValueError` al hashear o comparar. Ni `_check_password` (`app/auth/models.py`) ni `verify_password` (`app/auth/security.py`) lo tenían en cuenta; `burn_password_check` pasa por `verify_password` y también lanzaba la excepción.
- **Corrección (opción a del usuario):** se trata igual que el límite de 72 bytes.
  - `_check_password` rechaza el NUL: 422 en las cuatro entradas de contraseña nueva.
  - `verify_password` devuelve `False` sin llamar a bcrypt, porque ninguna contraseña registrada puede contenerlo.
  - `burn_password_check` no lleva una comprobación propia: hereda la de `verify_password`, igual que con los 72 bytes. Así, el login con un NUL da el mismo 401 exista o no el email, y por los dos caminos sin bcrypt. Una contraseña actual con NUL da el 400 `incorrect_password`.
  - Una frase en `SPECS.md` D-AUTH-7.
  - Verificado al leer el código: las cuatro contraseñas nuevas usan `Password` (`_check_password`). `ChangePasswordRequest.current_password` no lo usa, y es correcto que no: se compara, no se hashea; lo cubre `verify_password`.
- **Commit:** `988ff96` (`fix(api)`).
- **Tests que lo fijan:**
  - `test_login.py::test_password_with_nul_byte_fails_like_bad_credentials_without_reaching_bcrypt`;
  - `test_register.py::test_new_password_with_nul_byte_is_rejected_before_reaching_bcrypt` (4 casos);
  - el de la contraseña actual queda para `test_change_password.py` (F4).

**Validación:**
- Suite completa (`uv run pytest`): de 365 (364 de F2 + el test de login del fix) a **427 OK**. Los tres archivos nuevos solos: 62 OK en unos 4 s. El comando `unittest` de `AGENTS.md`: 312 OK (no descubre los tests de estilo pytest).
- Cobertura del módulo de auth (`app/auth/*` y `app/routes/{auth,users,profiles}.py`): **71 %** solo con los tests de F2+F3; **98 %** con la suite completa.
- Mutaciones, todas detectadas y deshechas, con `app/` intacto según `git diff`:
  - quitar H-1 en `update_user` → fallan los 2 casos (user/manager) del test de H-1;
  - invertir el orden role/password → falla `test_role_rule_is_checked_before_the_password_rule`;
  - quitar `normalize_email` → fallan 8 tests de registro y usuarios;
  - 72 bytes → 72 caracteres → fallan ñ×37 y 😀×19;
  - no borrar el perfil en `delete_user` → falla el test del borrado propio;
  - quitar el NUL de `_check_password` → fallan los 4 casos de los modelos;
  - quitar el NUL de `verify_password`, o un burn que llame a bcrypt directamente → falla el test de login con NUL.
- `services/api/data/*.json`: huella idéntica.

**Pendiente:** `services/api/README.md` (línea de contraseñas) y la fila «Validación de entrada» de `docs/auth-password-reset.md` §11 todavía no mencionan el NUL; se revisan en F5 junto con `TESTING.md`.

---

## 2026-10-11 — AUTH-088, F2: tests de token, configuración y login (y el bug que destaparon)

**Estado: hecho, validado y comiteado** en `feature/auth-088-test-suite`: el fix en `65cfb36` (`fix(api)`) y los tests en el commit siguiente (`test(api)`), después de F1 (`42c4529`).

**Qué se hizo:**
- **`services/api/tests/conftest.py`:** fixtures de estilo pytest:
  - `clock` (fijo y avanzable), `settings` (bases en `tmp_path` y clave generada), `auth_repo`, `service` y `fake_sender`;
  - `make_user`, que reutiliza un hash bcrypt calculado una vez por sesión, y `drop_profile`;
  - la fixture `autouse` de sesión que compara la huella SHA-256 de `services/api/data/*.json` antes y después. Se aplica también a los tests `unittest`.
- **`test_token.py`:** 41 tests (incluido el tope técnico de minutos, ver el bug abajo) sobre la lógica de `security`, `get_current_user`, `read_current_user` y `Settings`, sin HTTP:
  - `exp == iat + N*60` para N = 1, 30 y 1440 (la regresión del ticket), y token justo antes y justo después de caducar (calculado desde la configuración, no desde `expires_in_seconds`);
  - otra clave, HS512, `alg: none`, sin `sub`, `sub` vacío o numérico, sin `exp`, y tokens malformados;
  - usuario borrado o inactivo, y sin token;
  - `/auth/me` con y sin perfil;
  - configuración: minutos ausentes, 0, −1, `abc`, `1.5`, `1e3` y `"   "`; clave de 31 y 32 caracteres y medida tras el `strip`.
- **`test_login.py`:** 11 tests; la ruta `login` se llama directamente con `OAuth2PasswordRequestForm(username=…, password=…)` construido a mano (verificado):
  - el token y `expires_in` correctos; el email normalizado;
  - el mismo error para contraseña incorrecta y email desconocido;
  - email mal formado → 401 y burn (espía con monkeypatch);
  - más de 72 bytes nunca llegan a bcrypt (espía de `bcrypt.verify` con un control positivo);
  - usuario inactivo y contraseña vacía.

**Bug encontrado y corregido.** Es la entrada para la sección «Bugs encontrados» de `services/api/TESTING.md` (F5):
- **Qué lo destapó:** un caso propuesto por la IA y aprobado por el usuario. La primera versión del test, `test_absurd_expiration_is_rejected_at_startup_not_at_every_login`, aceptaba las dos salidas válidas (rechazo al arrancar o token emitido) y falló.
- **Síntoma:** con `ACCESS_TOKEN_EXPIRE_MINUTES = 10**10`, la API arrancaba con normalidad, pero cada login respondía 500 (`OverflowError: date value out of range` en `create_access_token`, `app/auth/security.py`). 10**9 todavía funcionaba.
- **Causa:** `Settings.__post_init__` solo rechazaba 0 y negativos. `iat + timedelta(minutes)` se sale del rango de `datetime` (año 9999).
- **Corrección (decisión del usuario, opción b):** `MAX_ACCESS_TOKEN_EXPIRE_MINUTES = 525_600` (1 año) en `app/core/config.py`, con `ConfigError` «must be between 1 and 525600», también por `from_env`. Es un **tope técnico, no una política de sesión**: ningún documento fija la duración máxima, que queda pendiente del CTO. Documentado en `SPECS.md` (§7) y en `.env.example`. Ningún test existente usaba más de 45 minutos.
- **Commit:** `65cfb36` (`fix(api)`).
- **Tests que lo fijan ahora (estrictos):**
  - `test_expiration_at_the_technical_cap_is_accepted_and_signs_tokens` (525600 se acepta y firma);
  - `test_expiration_beyond_the_technical_cap_is_rejected_at_startup` (525601 y 10**10 → `ConfigError` al construir `Settings` y por `from_env`).

**Validación:**
- Suite completa: de 312 a **364 OK**. Los nuevos solos: **52 OK** en unos 2 s.
- Cobertura del módulo de auth con los tests nuevos solos: 48 % (F3 y F4 cubren el resto).
- Mutaciones, todas detectadas y deshechas, con `app/` intacto según `git diff`: `*60 → *3600`, `*60 → *1`, quitar `require_exp`, quitar el burn de la ruta, quitar el burn de `authenticate`, aceptar HS512 y quitar el tope de minutos.
- `services/api/data/*.json`: huella idéntica.

---

## 2026-10-10 — AUTH-088, F1: pytest y pytest-cov en `services/api`

**Estado: hecho y validado, sin comitear** (el usuario revisa cada fase antes del commit), en `feature/auth-088-test-suite`, que sale de `main` en `843ae26` (merge de la PR #18). Primera de las fases del plan de AUTH-088 (batería de pruebas unitarias de la API de autenticación), aprobado por el usuario; las siguientes (F2–F8) escriben los tests, `services/api/TESTING.md` y Jest en el backoffice.

**Qué se hizo:**
- **`pyproject.toml`:**
  - `uv add --dev --no-sync --bounds minor pytest pytest-cov httpx` → `[dependency-groups] dev`, con los rangos ajustados a mano al estilo del proyecto: `httpx>=0.28,<0.29`, `pytest>=9.1,<9.2` y `pytest-cov>=7.1,<7.2` (`--bounds minor` dejaba httpx en `<0.28.2`). Se conserva el extra `dev` (httpx) para la instalación con pip.
  - `[tool.pytest.ini_options]`: `testpaths`, `pythonpath` hacia `packages/shared` y `packages/incident-analyzer` (siguen sin declararse) y `addopts = -p no:logging`.
  - `[tool.coverage]`: `source = ["app"]`, `branch = true` y `show_missing = true`.
  - Comentarios corregidos: la orden de pip incluye `packages/shared`; ya no dice «sin pytest».
- **`uv.lock`:** solo añade `pytest` 9.1.1, `pytest-cov` 7.1.0 y sus transitivas (`coverage` 7.16.2, `pluggy`, `iniconfig`, `packaging`, `pygments`, `colorama`, `tomli`). Ninguna versión existente cambia.
- **`services/api/.gitignore` (nuevo):** `.coverage`, `.coverage.*` y `htmlcov/`.
- **Docs:** `SPECS.md` D-API-3 y el README de `services/api` (dependencias y tests con uv) ya no dicen que no hay pytest.

**Hallazgos verificados:**
- **uv 0.12.21:** `uv run` sincroniza de forma inexacta y conserva los paquetes instalados con pip; `uv sync` es exacto y los desinstala. Probado en un venv desechable con `UV_PROJECT_ENVIRONMENT` y después en el real.
- **`pythonpath`:** con los dos paquetes desinstalados por `uv sync`, la suite pasó igual con pytest (312) en el venv desechable.
- **Plugin de logging de pytest:** añade un handler al logger raíz, así que `logging.lastResort` deja de escribir en stderr. Con él fallaban 4 tests de scripts (base corrupta en `create-admin`, el seed de proveedores y el seed del gestor), que esperan la línea `storage … is unavailable` en stderr. No es un bug del producto. Se desactiva con `-p no:logging`, sin tocar los tests.
- **Control de aplicaciones de Windows (error 4551):** bloquea algunos lanzadores `.exe` de uv sin firmar (`pytest.exe` en `%TEMP%` y `coverage.exe` en el venv real; `pytest.exe` del venv real sí arranca). Se usa `python -m coverage`. No se tocó la política.

**Validación ejecutada:**
- `pip list` del venv real antes y después: solo altas (los 8 paquetes nuevos), y `nexova-shared` y `nexova-incident-analyzer` siguen instalados.
- `uv run pytest`: 312 OK (1904 subtests), con un único aviso, el `StarletteDeprecationWarning` conocido.
- Comando `unittest` de `AGENTS.md` §4: 312 OK. `packages/shared`: 81 OK. `packages/incident-analyzer`: 121 OK (7 omitidos).
- **Cobertura de partida** (suite existente): global 97 %; módulo de autenticación (`app/auth/*` y `app/routes/{auth,users,profiles}.py`) **96 %**, con `uv run python -m coverage report --include=… --fail-under=70`.
- `services/api/data/*.json` sin cambios (huella antes y después). Venvs desechables borrados.

---

## 2026-10-10 — Auditoría de gestión de errores: cierre (W1, verificación final de la rama)

**Estado: hecho, validado y comiteado** en `feature/error-handling-audit`, que sale de `main` en `6dfa013` (merge de la PR #17). ~~Pendiente: push y PR, que hace el usuario.~~ *Corregido el 2026-10-10: integrada en `main` con la PR #18 (merge `843ae26`).*

**Origen:** auditoría de solo lectura del 2026-10-09 sobre todo el código de producción. Encontró 2 hallazgos ALTO, 6 MEDIO y 10 BAJO, ninguno crítico; el informe se entregó en la conversación y no está versionado. El usuario pidió corregirlos por fases.

**Commits de la rama:**

| Commit | Fase | Qué |
|---|---|---|
| `24f0e0d` | `fix(api)` | A1: `http.client.HTTPException` → `EmailDeliveryError`. A2: almacenamiento TinyDB ilegible o corrupto → 503 `storage_unavailable` (`GuardedJSONStorage`) |
| `a6f3722` | `fix(scripts)` | S1–S4: el seed del gestor, `uv run seed`, `create-admin` y `analyze.py` terminan con mensaje en stderr y código de salida, sin traceback; `describe_os_error` |
| `2454dcd` | `fix(backoffice)` | B1–B4: `app/error.tsx`, `global-error.tsx` y `not-found.tsx`; textos sin detalles técnicos; reintento del guard con carga; `blob()` con el mismo tratamiento que `json()` |
| `dc91918` | `fix(tracker)` | T1–T4 y T6: límites de error; textos fijos por tipo (`describeApiError`); timeout que cubre el cuerpo; `classifySubmitError` y bloqueo del reenvío; reintento del guard con carga |
| `899ce1e` | `fix(website)` | W1: `uis/website/404.html` con navegación, enlace a inicio y al formulario, y rutas absolutas |
| este | `docs(memory-bank)` | Cierre y sincronización |

**Verificación final de `main..HEAD`:**
- **Validaciones de AGENTS.md §4, de `main` a `HEAD`:**
  - `services/api`: 289 → 312;
  - `packages/incident-analyzer`: 118 → 121 (7 omitidos);
  - `packages/shared`: 81 → 81;
  - `src/`: 97 → 97;
  - backoffice: tests 332 → 344; `tsc` y `lint` limpios; `build` OK (12 rutas en los dos);
  - tracker: tests 35 → 55; `tsc` limpio; `lint` con los mismos 4 errores anteriores; `build` OK (9 rutas).
- **Cómo se midió `main`:** en un worktree temporal de `6dfa013`. El `build` de las apps no pudo ejecutarse allí, porque Turbopack rechaza el enlace de `node_modules` que apunta fuera del proyecto. El de referencia es el del propio repo al empezar las fases 3 y 4, con el código de cada app idéntico a `main` (`git diff --quiet` lo confirma). En un checkout recién hecho, `tsc` de las apps necesita antes los tipos que Next genera en `.next/types`.
- **Diff limpio:** `git diff main..HEAD --stat` es idéntico con y sin `--ignore-cr-at-eol`. No hay `.vscode/`, `.env`, `*.tsbuildinfo`, `.next/` ni bases de datos, ni cambios en `package.json`, `pyproject.toml` o lockfiles.
- **Búsquedas en las líneas añadidas de producción:** sin `console.*`, `except Exception`, `except: pass` ni `error.message` en JSX. «código» y «traceback» solo aparecen en comentarios y docstrings.
- **Búsquedas en todo el código de las dos apps:** `NEXT_PUBLIC_` solo aparece en la lectura de `process.env`, en comentarios JSDoc, en el mensaje interno de `ApiConfigError` del backoffice (nunca se muestra: la UI lo traduce) y en el fail-fast del tracker (SPECS §3.2, solo en build y dev).

**Lo que NO se hizo y por qué:**
- **B5, contacto de soporte en los errores:** el contexto no define ningún contacto y no se inventa. Los errores ofrecen «Reintentar» y un enlace a inicio.
- **T5, señal de cancelación externa en `request()` del tracker:** se acerca más a un refactor que a gestión de errores.
- **`BrokenPipeError` de `analyze.py`:** en Windows, escribir en una tubería cerrada da `OSError` con `EINVAL` y no `BrokenPipeError`, así que no hay un test fiable y pequeño.
- **Riesgo de duplicación de `IncidentRepository.seed`:** dos escrituras no atómicas. Queda registrado y sin corregir, porque es consistencia de datos y no gestión de errores (ver "Decisiones y problemas conocidos").
- **Consola del navegador en los límites de error:** React registra en la consola, con su mensaje y su traza, los errores que capturan `error.tsx` y `global-error.tsx`. El código propio no los registra. La regla para que no expongan datos (ningún error lanzado en producción lleva datos de la API o del usuario en su mensaje) está en el `CLAUDE.md` del backoffice.

**Smoke test manual de los caminos normales:** lo verificó **el usuario a mano el 2026-10-10**, con bases temporales y siguiendo la guía (`docs/error-handling-audit.md` §7.5). Todo funcionó:
- registro, login, perfil y logout;
- `/incidents` con el fixture de aceptación (100/96/4) y exportación de `results.csv`;
- `/suppliers`: alta con error de campo sin «(422)», alta correcta, cambio de tarifa y suspensión;
- `/incident-manager`: validación en cliente, resalte de `branch`, alta y `open → in_progress` con el resumen actualizado;
- not-found del backoffice y del tracker, y `404.html` de la web en escritorio y a 375 px;
- tracker: listado, filtros, detalle, y una nota añadida y borrada;
- con la API parada, mensaje sin detalles técnicos y recuperación con «Reintentar».

**No se probaron a mano** la creación ni la edición de candidaturas: escriben en la API de 4Geeks y el tracker no permite borrarlas. Lo cubren los tests automáticos (`errors.test.mjs` y `production-source.test.mjs` del tracker).

**Informe y guía de revisión:** [`docs/error-handling-audit.md`](../docs/error-handling-audit.md). Incluye el informe completo de hallazgos (A1–W1), lo revisado como correcto por diseño, el antes y el ahora para el usuario, la trazabilidad de los 8 criterios del ticket y las guías de verificación manual. Se añadió después del cierre, con un commit `docs` propio.

**Pendientes:** ~~el push y la PR (los hace el usuario)~~ (hecho: PR #18, merge `843ae26`) y la revisión de las decisiones de la auditoría: el 503 nuevo en el contrato de la API, `retry()` de Next 16 y el bloqueo del reenvío en el tracker.

---

## 2026-10-10 — Auditoría de gestión de errores: T1–T4 y T6 en `uis/talent-pipeline-tracker`

**Estado: hecho, validado y comiteado** (`dc91918`, `fix(tracker)`), en `feature/error-handling-audit`, después de `2454dcd`. Es la cuarta fase pedida por el usuario.

**T5 no se hace** (señal de cancelación externa): se acerca más a un refactor que a gestión de errores.

**Qué se hizo:**
- **T1, límites de error:** se crean `app/error.tsx`, `app/global-error.tsx` y `app/not-found.tsx`, y se conserva `app/candidates/[id]/not-found.tsx`.
  - **Documentación:** la de Next 16.3.2 del tracker es idéntica a la del backoffice (mismo `error.md` y mismo `ErrorInfo` con `retry` y `reset`).
  - **Comportamiento:** textos fijos, «Reintentar» con `retry()` y enlace a `/`. El error no se lee. `global-error` tiene su propio `<html>`/`<body>` y no usa sesión, guard ni avisos.
- **Fail-fast de §3.2 (sin cambios):** con `NEXT_PUBLIC_API_URL` vacía, `npm run build` falla igual con y sin los límites («Error occurred prerendering page "/"… NEXT_PUBLIC_API_URL no está definida»).
  - **En `next dev`, antes:** se veía la página por defecto de Next, en inglés («This page couldn’t load — Reload to try again, or go back»).
  - **En `next dev`, ahora:** se ve `global-error.tsx` («Algo ha fallado / No se pudo cargar el tracker», con «Reintentar» y enlace a inicio).
  - **Igual en los dos casos:** el overlay de desarrollo de Next muestra el mensaje con la variable que falta (solo en dev).
- **T2, ningún texto técnico en la UI:**
  - `describeApiError` da un texto fijo por tipo (`classifyApiError` + `API_ERROR_MESSAGES`: red, timeout, 401, 404, 4xx, 5xx, respuesta ilegible y desconocido). El 422 sigue con los `msg`.
  - El `ApiError` genérico ya no lleva «La API respondió con el código N». Hay clases nuevas: `UnreadableResponseError` (con `status`), `UnknownClientError` y `asError`.
  - Los normalizadores lanzan `ResponseShapeError` (`lib/response-shape-error.ts`, sin efectos al importarse) en vez de `Error`. El mensaje sigue siendo descriptivo, pero no se muestra.
  - `candidate-list`, `candidate-detail` y `notes-list` usan `describeApiError` en vez de `error.message`. Los hooks usan `asError` en vez de `new Error(String(error))`.
  - `profile-view` sigue mostrando `load.message`, que ya sale de `describeApiError`. `auth-guard` pasa a usar el tipo de error (T6). `candidate-status-controls` y `note-form` ya usaban `describeApiError`.
- **T3, `request()`:** el temporizador cubre la petición y la lectura del cuerpo (`readJson`). El `finally` exterior lo limpia en todos los caminos.
- **T4, `lib/submit-error.ts` (`classifySubmitError`, función pura):**
  - `validation` (422 por campo);
  - `saved_unreadable` (2xx ilegible o fuera de contrato): «Se guardó, pero no se pudo leer la respuesta; recarga el listado.»;
  - `uncertain` (timeout);
  - `not_saved` (red, 4xx o 5xx).

  `candidate-form` bloquea el reenvío en `saved_unreadable` y `uncertain`. El `<dialog>` de `components/ui/modal.tsx` no desmonta su contenido al cerrarse, así que `candidate-list` y `candidate-detail` montan un formulario nuevo en cada apertura (`key` renovada en `openCreate` y `openEdit`). Así el bloqueo y los errores no pasan al siguiente intento. Efecto visible: «Nueva candidatura» se abre siempre vacía; antes conservaba lo escrito, también después de crear una.
- **T6, guard:** estado `retrying` (se emite solo en el reintento forzado del mismo token) y `sessionErrorCopy(kind)` con un texto por tipo de error. «Reintentar» muestra «Reintentando…» con el spinner y queda deshabilitado.
- **Optional chaining (sin cambios):** los campos anulables (`linkedin_url`, `cv_url`, `profile` y sus campos, `errors.form`) ya tienen fallback.
- **Docs:** `CLAUDE.md` (nueva sección «Errores»), `SPECS.md` §5.4 (mensaje legible) y `README.md` (tests).

**Validación ejecutada:**
- **Tracker:**
  - `tsc` limpio;
  - `lint` con los mismos 4 errores `set-state-in-effect` anteriores (antes `use-notes:63`, `use-record-detail:58` y `use-records:75` y `:112`; ahora 64, 58, 76 y 113, por un `import` más) y ninguno nuevo;
  - `build` OK;
  - tests: de 35 a **55 OK** (+15 en `errors.test.mjs` y +5 en `production-source.test.mjs`). Se actualizó la aserción del texto de red en `auth.test.mjs`.
- **Mutaciones:** cada arreglo deshecho hace fallar su test. Los casos probados: sin `app/error.tsx`; `global-error` con `useToast`; `error.message` en `candidate-list`; `new Error(String(error))`; `describeApiError` devolviendo `error.message`; el código en el mensaje HTTP; normalizadores con `Error`; temporizador limpiado antes del cuerpo; sin el caso «se guardó»; `candidate-form` con `.message`; reintento sin `retrying`; y `candidate-list`/`candidate-detail` sin la `key` del formulario.
- **Navegador:**
  - **Montaje:** `next start` en el 3011, con un build cuya autenticación apunta a una API temporal en el 8011, bases temporales fuera del repo y un usuario desechable. La API de 4Geeks solo se leyó (listado y un detalle). Sus fallos se simularon sobrescribiendo `fetch` en la página, y el único POST lo respondió el simulador sin llegar a 4Geeks.
  - **(1) Rutas:** una ruta inexistente muestra el not-found raíz; un id inexistente, el de `candidates/[id]`.
  - **(2) Error de render** (con una ruta temporal, ya borrada): se ve `error.tsx` dentro del layout y «Reintentar» recupera la vista.
  - **(3) Listado, detalle y notas:** con un 500, con la red caída y con el cuerpo colgado (timeout real de 20 s) se ven el texto del servidor, el de conexión y el de «tardó demasiado», con «Reintentar» y sin ningún código.
  - **(4) T4:** se ve el mensaje «Se guardó…» en el formulario y en el aviso, y el botón de enviar queda deshabilitado.
  - **(5) `auth.json` corrupto:** el guard muestra «El servidor tuvo un problema al comprobar tu sesión…». Al reintentar se ve «Reintentando…» con el spinner y el botón deshabilitado. Al restaurar el archivo, la vista se recupera.
  - **(6) Consola:** sin datos sensibles.
- **Sin tocar:** no se usaron los puertos 3000, 3001 ni 8000, ni `services/api/data/`.

---

## 2026-10-10 — Auditoría de gestión de errores: B1–B4 en `uis/backoffice`

**Estado: hecho, validado y comiteado** (`2454dcd`, `fix(backoffice)`), en `feature/error-handling-audit`, después de `a6f3722`. Es la tercera fase pedida por el usuario: solo B1–B4.

**B5 no se hace** (contacto de soporte en los errores): el contexto no define ningún contacto y no se inventa. Los errores ofrecen «Reintentar» y un enlace a inicio.

**Qué se hizo:**
- **B1, límites de error (Next 16.3.2):** se crean `app/error.tsx`, `app/global-error.tsx` y `app/not-found.tsx`.
  - **Firma de props:** según `node_modules/next/dist/docs/01-app/03-api-reference/03-file-conventions/error.md` y `dist/client/components/error-boundary.d.ts`, es `{ error: Error & { digest?: string }; retry: () => void }`, y también existe `reset`.
  - **Comportamiento:** textos fijos en español, «Reintentar» con `retry()` y enlace a `/`. El error no se lee: ni `console.*`, ni `message`, `digest` o `stack`.
  - **`global-error.tsx`:** tiene su propio `<html>`/`<body>`, importa `globals.css` y no usa ni la sesión ni el guard.
- **B2, textos de error:** se quitan `«(422)»`, `«services/api»` y `«NEXT_PUBLIC_API_URL»` de `supplier-error`, `incident-error`, `auth-error` y `analysis-error`, y también del estado vacío de `supplier-directory-view`, que mostraba `«uv run seed» en services/api`. Las menciones a «la API» pasan a «el servidor». Se mantienen el tipo de error y su acción.
- **B3, reintento del guard:** nueva acción `validation_started` y nuevo estado `retrying` en `hooks/use-auth-session.ts`.
  - **Cuándo se emite:** solo en el reintento forzado. La primera validación de un token ya se ve como `checking`, y un 401 sigue sin despachar nada.
  - **Ruta:** `routeAccess` trata `retrying` como `error`, así que el aviso se mantiene y el botón muestra «Reintentando…» con spinner y `aria-busy`.
  - **Textos:** `sessionErrorCopy` da uno por tipo de error (red, timeout, servidor, configuración, respuesta inesperada y un genérico).
- **B4, `lib/api-client.ts`:** `blob()` trata los errores como `json()`. Los aborts se relanzan y `send` los convierte en abort o timeout; cualquier otro fallo de lectura pasa a ser `ApiNetworkError`.
- **Optional chaining (sin cambios):** todos los campos anulables de los tipos que producen los normalizadores ya tienen fallback al mostrarse. Son `percentage`, `average_score`, `contract_renewal_date`, `contact_email`, `notes`, `profile` y sus campos, y `field`.
- **Docs:** `uis/backoffice/CLAUDE.md` (reglas de límites de error, textos sin detalles técnicos y reintento del guard) y `README.md` (revisión estática).

**Validación ejecutada:**
- **Backoffice:**
  - `tsc` y `lint` limpios;
  - `build` OK (12 rutas, las mismas que en `main`: `app/not-found.tsx` sustituye a la página `/_not-found` por defecto). *Corregido en el cierre: decía «13 rutas»;*
  - tests: de 332 a **344 OK** (+2 `production-source`, +2 `api-client`, +5 `use-auth` y los tests por archivo de los 3 archivos nuevos).
- **Mutaciones:** cada arreglo deshecho hace fallar su test. Los casos probados: sin `app/error.tsx`; `global-error` usando la sesión; `supplier-error` original; `use-auth-session` y `auth-routes` originales; reintento sin `validation_started`; y `api-client` original.
- **Navegador:**
  - **Montaje:** `next start` en el 3010, con un build que apunta a una API temporal en el 8011, bases temporales fuera del repo y CORS para el 3010. Un usuario de prueba desechable.
  - **(1) Ruta inexistente:** se ve «Página no encontrada» con el enlace a `/`.
  - **(2) Error de render:** se provocó con una ruta temporal, ya borrada. Se ve «Algo ha fallado / No se pudo mostrar esta página» dentro del layout, y «Reintentar» recupera la vista.
  - **(3) API parada:** `/suppliers`, `/incident-manager` (resumen y listado) e `/incidents` muestran «No se pudo conectar con el servidor. Comprueba tu conexión e inténtalo de nuevo. Si el problema continúa, avisa al equipo técnico.».
  - **(4) `auth.json` corrupto:** el guard muestra «No se pudo comprobar la sesión. El servidor tuvo un problema al comprobar tu sesión. Inténtalo de nuevo en unos minutos.», con «Reintentar» y «Cerrar sesión». La API registró `storage auth is unavailable: JSONDecodeError`.
  - **(5) Reintento:** con `fetch` retrasado, «Reintentar» pasa a «Reintentando…», deshabilitado, con `aria-busy` y spinner, y el aviso se mantiene. Al restaurar `auth.json`, el reintento recupera la vista.
  - **Consola:** solo errores de red del navegador (códigos 401, 404 y 503 y conexiones rechazadas, sin cuerpos ni tokens) y el error provocado a propósito, que React registra con su mensaje y su traza.
  - **Después:** sin ruta temporal, build final con la configuración normal y puertos 3010 y 8011 libres.
- **Sin tocar:** no se usaron los puertos 3000 ni 8000, ni `services/api/data/`.

---

## 2026-10-10 — Auditoría de gestión de errores: S1–S4 (scripts y CLIs sin traceback)

**Estado: hecho, validado y comiteado** (`a6f3722`, `fix(scripts)`), en `feature/error-handling-audit`, después de `24f0e0d` (A1 y A2). Es la segunda fase pedida por el usuario: solo S1–S4.

**Qué se hizo:**
- **S1, `scripts/seed_incidents.py`:**
  - Solo se protege la llamada `IncidentRepository(db_path).seed(...)`, y solo contra `StorageUnavailableError`, que es la forma en que llega un fallo de TinyDB desde A2.
  - Mensaje en stderr con el nombre del archivo, nunca la ruta completa ni `str(exc)`.
  - Código `2` ("entorno"). El docstring, el README de `services/api` y la guía de revisión del gestor ya lo dicen.
- **S2, `services/api/app/seed.py` (`uv run seed`):** `main()` captura `ConfigError` de `Settings.from_env()` y `StorageUnavailableError` del repositorio, cada uno en su `try`. Ambos dan mensaje en stderr y `sys.exit(1)`. Los mensajes de `ConfigError` nombran la variable, nunca su valor.
- **S3, `services/api/app/auth/create_admin.py`:** `run()` devuelve 1, sin traceback y sin crear nada, en tres casos tratados por separado:
  - `ConfigError`;
  - `EOFError` o `KeyboardInterrupt` de `input()` y `getpass` («Operación cancelada. No se ha creado ningún usuario.»);
  - `StorageUnavailableError`.

  La contraseña no aparece en ninguna salida.
- **S4, `scripts/analyze.py`:**
  - Ctrl+C en la pregunta de exportar equivale a «no exportar» (código `0`).
  - `describe_os_error` sustituye `error.strerror` (que puede ser `None`) por el nombre de la clase.
  - `scripts/seed_incidents.py` usa también su propia copia de `describe_os_error` al leer el CSV, para que los scripts no se importen entre sí.
  - **No hecho:** el `BrokenPipeError` al redirigir la salida a `head`. En Windows, escribir en una tubería cerrada da `OSError` con `EINVAL` y no `BrokenPipeError`, así que no hay un test fiable y pequeño. Queda documentado.
- **Registro en stderr:** en los scripts, el logger `nexova.api` no tiene handler, así que `log_storage_failure` sale por el handler de último recurso de `logging` (`storage <almacén> is unavailable: <Clase>`), justo antes del mensaje del script.
  - **Se acepta:** no es un duplicado. Aporta la clase del error (`JSONDecodeError` frente a `PermissionError`), que el script no conoce porque `StorageUnavailableError` no arrastra la excepción original.
  - **Sin datos sensibles:** no lleva ruta ni contenido.
- **Tests:**
  - `test_incident_manager_seed.py` +3 (`--db` como directorio, base corrupta y `OSError` sin `strerror` al leer el CSV);
  - `test_suppliers_seed.py` +2 (configuración de email incompleta y base corrupta);
  - `test_create_admin.py` +4 (EOF, Ctrl+C, base corrupta y `ConfigError`); la base común se extrajo a `CreateAdminTestCase`;
  - `packages/incident-analyzer/tests/test_cli_errors.py` nuevo, con 3 tests;
  - los tests de `KeyboardInterrupt` convierten una regresión en un `fail` normal, para no abortar la suite.

**Validación ejecutada:**
- **Suites:** `services/api` pasa de 303 a **312 OK**; `packages/incident-analyzer` de 118 a **121 OK** (7 omitidos).
- **Mutaciones:** devolviendo cada archivo a `24f0e0d`, fallan los 12 tests nuevos (3 + 2 + 4 + 3).
- **Seed del gestor:** dos ejecuciones sobre una base temporal con el fixture de aceptación dan 96 insertadas y luego 0.
- **`uv run seed`:** dos ejecuciones con `SUPPLIERS_DB_PATH` temporal dan 15 y luego 0. uv reconstruyó el paquete editable de la API; el núcleo y `nexova_shared` siguieron instalados.
- **Bases de prueba:** siempre fuera del repo, sin tocar `services/api/data/`.

**Observación, sin corregir:** riesgo de duplicación en `IncidentRepository.seed`, registrado en "Decisiones y problemas conocidos". Por eso el mensaje de S1 no promete «no se ha insertado nada».

---

## 2026-10-10 — Auditoría de gestión de errores: A1 (respuestas cortadas de Resend) y A2 (TinyDB no disponible → 503) en `services/api`

**Estado: hecho, validado y comiteado** (`24f0e0d`, `fix(api)`), en la rama `feature/error-handling-audit`, creada desde `main` en `6dfa013` (merge de la PR #17). Origen: auditoría de solo lectura del 2026-10-09 sobre todo el código de producción (backend, scripts, backoffice, tracker y web). Encontró 2 hallazgos ALTO, 6 MEDIO y 10 BAJO, ninguno crítico. El informe se entregó en la conversación y no está versionado. El usuario pidió implementar solo A1 y A2. El resto sigue pendiente (ver "Próximos pasos").

**Qué se hizo:**
- **A1 (era L-4 de AUTH-03):** `app/auth/email.py` añade `http.client.HTTPException` a los errores que `ResendEmailSender.send` convierte en `EmailDeliveryError` (con `from None`). `IncompleteRead`, `BadStatusLine` y `LineTooLong` no son `OSError`. Hasta ahora escapaban de la tarea en segundo plano y las registraba el middleware del 500 ("unhandled error"), no `log_email_delivery_failure`.
- **A2:** nuevo `app/core/storage.py` con `GuardedJSONStorage`, el storage de TinyDB que usan los tres repositorios (`database.py`, `auth/repository.py`, `modules/incident_manager/repository.py`).
  - **Qué captura:** solo los fallos del archivo. Es decir, `OSError` en la apertura, `read`, `write` y `close`; `JSONDecodeError` y `UnicodeDecodeError` en `read`; y JSON que no tiene la forma `{tabla: {id: documento}}`.
  - **Qué responde:** 503 `storage_unavailable` con el `detail` fijo `storage is temporarily unavailable`.
  - **Qué registra:** la nueva `log_storage_failure` de `core/errors.py` solo anota el almacén (`suppliers`, `auth`, `incidents`) y la clase de la excepción.
  - **Ámbito de la captura:** no envuelve el `yield` de los context managers. Si lo hiciera, el `ValidationError` de Pydantic y `InvalidStatusTransitionError` (ambos `ValueError` lanzados dentro del `with`) acabarían en un 503 falso.
  - **Sin la excepción original:** el error se lanza fuera del `except`, así que no arrastra ni `__cause__` ni `__context__`. Importa porque `JSONDecodeError.doc` guarda el archivo entero.
- **Docs:**
  - `services/api/SPECS.md`: 503 en §4, §5, §12, §18, §31 y §33.
  - `services/api/README.md`: endpoints, códigos de proveedores, tabla de tests y estructura.
- **Memory-bank:** se corrige que el gestor centralizado de incidencias figuraba "pendiente de PR". Se integró en `main` con la PR #17 (merge `6dfa013`, 2026-10-08).

**Validación ejecutada:**
- **Suite de `services/api`:** 289 → **303 OK**. Son +2 en `test_password_reset.py` (con 3 subtests cada uno) y +12 en el nuevo `test_storage.py`.
- **Mutaciones:**
  - con el `email.py` anterior fallan los 6 subtests de A1;
  - sin la traducción del storage fallan los 6 tests de corrupción;
  - con la captura "ingenua" alrededor del `yield` fallan los 2 tests de regresión del ámbito.
- **Paquetes Python sin ejecutar:** no se tocaron `packages/` ni `scripts/`, así que no se ejecutaron sus suites.
- **Prueba manual:**
  - **Montaje:** uvicorn en el puerto 8011 con tres bases temporales en el scratchpad, fuera del repo, y una clave JWT generada al momento. No se tocaron `services/api/data/` ni la API del usuario.
  - **Bases sanas:** 200; el 422 de proveedores y el 400 del gestor se mantienen.
  - **Bases corruptas:** `suppliers.json` corrupto, `incidents.json` no UTF-8 y `auth.json` corrupto responden 503 en `/suppliers`, `/api/incidents/summary`, `/auth/login`, `/auth/me` y en una ruta protegida.
  - **Recuperación:** al restaurar `auth.json`, el login vuelve a responder (401 con un email inexistente).
  - **Log:** solo `storage <almacén> is unavailable: <Clase>`, sin rutas ni emails.

**Efectos colaterales conocidos:**
- `scripts/seed_incidents.py`, `uv run seed` y `create-admin` también usan estos repositorios. Con una base corrupta ahora reciben `StorageUnavailableError` (antes, `JSONDecodeError`) y seguían terminando con traceback (S1–S3). *(Resuelto el 2026-10-10 en la entrada de arriba.)*
- **Frontends sin cambios:**
  - **Backoffice:** el 503 es «Error del servidor». En el guard de sesión es «No se pudo comprobar la sesión», con «Reintentar».
  - **Tracker:** las rutas de auth muestran «La API respondió con el código 503» (hallazgo T2).

---

## 2026-10-07 — Gestor centralizado de incidencias: scroll horizontal en móvil (`/incident-manager`)

**Estado: hecho, validado y comiteado** (commit aparte, después de F6 `ca0bf00`), en `feature/centralized-incident-manager`. *(Corregido el 2026-10-10: integrado en `main` con la PR #17, merge `6dfa013`, 2026-10-08.)*

**Fallo, encontrado y diagnosticado por el usuario en el navegador:**
- A 375 px, `/incident-manager` tenía scroll horizontal en toda la página (scrollWidth 673 frente a clientWidth 375).
- Causa: las etiquetas `<label className="sr-only">` de la columna Estado de `components/incident-manager/incident-table.tsx` son `position: absolute`, y el contenedor `overflow-x-auto` no era su bloque contenedor.

**Qué se hizo:**
- `relative` en ese contenedor. Sin cambiar el `min-w` de la tabla ni quitar las etiquetas accesibles.
- Test estático nuevo en `tests/production-source.test.mjs`: todo `overflow-x-auto` de `components/` debe llevar `relative`. Lleva una lista explícita de excepciones pendientes y falla si una se corrige sin retirarla de la lista. Una mutación (quitar `relative`) lo hace fallar.
- Docs: regla en `uis/backoffice/CLAUDE.md` (Arquitectura). La guía de revisión pasa el viewport móvil a "verificado por el usuario", citando el fallo y su arreglo.

**Mismo patrón detectado (solo lectura, sin corregir):**
- `components/suppliers/supplier-table.tsx`: `<caption className="sr-only">` y la etiqueta `sr-only` del editor de tarifa, que solo existe con el editor abierto.
- `components/incidents/distribution-table.tsx`, `invalid-breakdown-table.tsx` y `satisfaction-panel.tsx` (`/incidents`): `<caption className="sr-only">`.
- No se ha medido si llegan a ensanchar la página.

**Validación ejecutada:**
- Backoffice: `tsc`, `lint` y `build` limpios; tests 332 OK (331 + 1).
- Navegador, sobre los servidores de desarrollo del usuario (backoffice en el 3000 y API en el 8000):

  | Ruta | 375 px | 1280 px |
  |---|---|---|
  | `/incident-manager` | 375 = 375 | 1265 = 1265 |
  | `/incident-manager/new` | 375 = 375 | 1265 = 1265 |

  - A 375 px, la tabla conserva su scroll propio (768 frente a 341).
  - Sin `relative` (desde la consola), scrollWidth vuelve a 672.

**Incidencia de la sesión:**
- Los puertos 3000 y 8000 los ocupaban los servidores del usuario, así que la API temporal no arrancó.
- El usuario de prueba `qa-mobile@example.test` se creó por error en la API del usuario. Se usó solo para esta verificación de solo lectura y después se borró (`DELETE /users/{id}` → 204; el login posterior da 401).

---

## 2026-10-07 — Gestor centralizado de incidencias, F6: documentación de cierre (proyecto hecho; integrado en `main` con la PR #17)

**Estado: hecho y comiteado** (commit de F6 `ca0bf00`, solo documentación) en `feature/centralized-incident-manager`, después de F5 (`7ce4101`). **El proyecto completo (F1–F6) está hecho.** *(Corregido el 2026-10-10: entonces estaba sin push ni PR. Se integró en `main` con la PR #17, merge `6dfa013`, 2026-10-08.)*

**Decisiones:** P4-1…P4-13 (ver la entrada de F1 y `services/api/SPECS.md` §29) son **decisiones del usuario** tomadas al aprobar el plan, incluido el cambio de P4-5 en F2 (SHA-256 en `seed_keys`). **No las han revisado ni aprobado el tech lead ni la CTO.**

**Qué se hizo:**
- **`docs/centralized-incident-manager-review.md` (nuevo), guía de revisión** con:
  - comandos exactos de Windows PowerShell: venv con los tres paquetes editables, seed con el fixture sintético y su salida esperada (96 insertadas / 4 inválidas; la segunda vez, 0), API, backoffice, comprobación de `/api/incidents/summary` y comandos de las suites con sus totales;
  - tabla de trazabilidad "Qué evaluaremos" → implementación → test, indicando qué puntos no tienen test automático (el resalte de `branch`, el spinner y el `disabled` en el DOM, la llamada del componente a la validación y la estructura de carpetas);
  - lista de lo no verificado.
- **Comandos de la guía comprobados en PowerShell:**
  - seed dos veces con `INCIDENTS_DB_PATH` (96 y luego 0);
  - `Invoke-RestMethod` de login y `/summary` contra una API sobre bases temporales, que devolvió exactamente la tabla documentada.
- **`services/api/SPECS.md`:** §33 enlaza la UI y la guía (se quita "Pendiente: la UI (F5)"); §29 aclara que las decisiones son del usuario.
- **Enlaces a la guía** desde el README de `services/api`, `uis/backoffice/README.md`, `packages/shared/README.md` y `AGENTS.md` §4 (el gestor ya no figura "en curso").
- Sin cambios de código de producción ni de tests.

**Validación ejecutada (última pasada):** `packages/shared` 81 OK; analizador 118 OK (7 skipped); `services/api` 289 OK; `src/` 97 OK; backoffice `tsc` y `lint` limpios, `build` OK y 331 tests OK.

**Pendiente / no verificado** (detalle en la guía de revisión):
- CSV real ausente: la aceptación (96; 27/56/13; 49/35/12) solo se comprobó con el fixture sintético.
- Verificación visual, móvil y con lector de pantalla pendiente.
- Con un filtro activo, una incidencia que cambia de estado sigue en el listado hasta la siguiente carga (decisión de implementación, no fijada por ninguna fuente).
- Un 400 con `field` no se puede provocar desde la UI real (solo cubierto por tests).
- No se hizo el recorrido manual en `/docs`.
- No hay soporte bilingüe (no existía en hitos anteriores).
- Revisión de P4-1…P4-13 por el tech lead o la CTO.
- ~~Push y PR~~: hecho, PR #17, merge `6dfa013` (2026-10-08).

---

## 2026-10-07 — Gestor centralizado de incidencias, F5: UI en `uis/backoffice` (`/incident-manager`, `/incident-manager/new`)

**Estado: hecho, validado y comiteado** (commit de F5), en `feature/centralized-incident-manager`, después de F4 (`d7ce215`). Sin tocar `services/` ni `packages/`; sin dependencias nuevas. El usuario autorizó ampliar el "Alcance actual" de `uis/backoffice/CLAUDE.md` con una cuarta pieza.

**Qué se hizo:**
- **Rutas y menú:**
  - `/incident-manager` (resumen arriba y listado debajo; menú «Incidencias»);
  - `/incident-manager/new` (formulario; menú «Registrar incidencia»);
  - `/incidents` (el analizador) sin cambios.
- **Capas:** páginas Server Component → vistas cliente (`components/incident-manager/`) → `hooks/use-incident-board.ts`, `use-incident-summary.ts` y `use-incident-form.ts` (reducer puro + sesión sin React + hook) → `services/incident-manager.service.ts` → `lib/api-client.ts`. `unknown` solo en `services/normalizers.ts`.
- **Vocabulario** en `types/incident-manager.ts` (excepción documentada, como `/suppliers`): enums, `BRANCH_LABELS`, `INCIDENT_TRANSITIONS` y `TITLE_MAX_LENGTH`. Valores literales; etiquetas solo en `branch`.
- **Formulario:**
  - campos `title` (con contador), `description`, `category`, `origin`, `branch` (siempre visible y obligatorio) y `status` en solo lectura (`open`, que se envía en el body);
  - validación en cliente antes de enviar (obligatorios y título ≤ 120), sin petición de red si no pasa;
  - con `origin = branch`, `branch` se resalta con borde, fondo y texto de ayuda;
  - spinner y botón deshabilitado durante el envío;
  - tras el éxito, confirmación y formulario limpio (`formKey` como `key`).
- **Errores:** el normalizador descarta el `message` del servidor y el servicio elige un texto en español por `code`, `field` y `error`; el error se muestra junto a su campo.
- **Listado:**
  - filtros `status`/`origin`/`branch` enviados a la API;
  - cuatro estados (`boardView`): cargando, error con «Reintentar», vacío sin tabla y con datos;
  - cambio de estado por fila solo con transiciones válidas (los finales muestran «Estado final»), optimista con reversión y aviso si falla;
  - tras un cambio correcto se recarga el resumen.
- **Resumen:** hook propio, con carga y error propios. El normalizador convierte cada diccionario de la API en una lista `{value, count}` en el orden del CONTEXT, para no usar aserciones de tipo, prohibidas por el test estático.
- **Tests** (runner nativo de Node 24): `incident-manager-contract`, `incident-manager.service` y `use-incident-manager` (nuevos), `production-source` (ampliado) y `support/incident-fakes.mjs`.
- **Docs:** `uis/backoffice/CLAUDE.md` (cuarta pieza y sección propia), `uis/backoffice/README.md`, `uis/README.md`, `uis/README.es.md` y `AGENTS.md` §4 (verificación en el navegador del gestor).

**Validación ejecutada:**
- Backoffice: `npx tsc --noEmit` y `npm run lint` limpios; `npm run build` OK (rutas estáticas `/incident-manager` y `/incident-manager/new`); tests 331 OK frente a la línea base de 263 (+68).
- Navegador (API real en el puerto 8000 con bases TinyDB temporales fuera del repo, seed del fixture de aceptación, usuario de prueba desechable; backoffice `npm run dev` en el 3000):
  - resumen con 96 / 27-56-13 / 49-35-12 / customer 96 / central 96;
  - cambio `open → in_progress` con el resumen recargado;
  - transición rechazada por la API (estado cambiado por fuera con curl) → la fila vuelve a `in_progress` con el aviso en español;
  - filtros `status` y `status + origin`, y estado vacío sin tabla;
  - formulario vacío → 5 errores junto a su campo y ningún `POST` en el log de la API;
  - título de 121 caracteres → error y sin `POST`;
  - resalte de `branch` (fondo, borde de 4 px y texto) que desaparece con `internal`;
  - envío con `fetch` retrasado: botón deshabilitado, «Registrando…», spinner y `aria-busy`; después, confirmación y formulario limpio;
  - fallo simulado de `/summary` → error y «Reintentar resumen» mientras el listado sigue operativo; fallo simulado del listado → error y «Reintentar» sin tabla, y recuperación;
  - menú con los dos enlaces nuevos; `/incidents` intacto;
  - consola: solo el 400 provocado a propósito.

**Pendiente / no verificado:**
- Un 400 de la API con `field` no se pudo provocar desde la UI real, porque la validación en cliente y los selectores lo impiden; lo cubren los tests del servicio.
- No se probó con lector de pantalla ni en viewport móvil.
- `services/api/SPECS.md` §33 sigue diciendo "Pendiente: la UI (F5)": corregirlo en F6 (en esta fase no se tocaba `services/`).
- F6 (docs y memory-bank finales).

---

## 2026-10-07 — Gestor centralizado de incidencias, F4: API `/api/incidents` (`services/api`)

**Estado: hecho, validado y comiteado** (commit de F4), en `feature/centralized-incident-manager`, después de F3 (`ef040f5`). Sin tocar `uis/` (F5).

**Qué se hizo:**
- **`app/modules/incident_manager/router.py`:** router propio con prefijo `/api/incidents` y JWT obligatorio (dependencia del router en `app/main.py`, incluido después del del analizador). Rutas:
  - `POST` (201, nace `open`);
  - `GET` con filtros `status`/`origin`/`branch`/`category` (AND);
  - `GET /summary`;
  - `GET /{incident_id:uuid}`;
  - `PATCH /{incident_id:uuid}/status`.
- **Ninguna regla en la API:** usa `validate_incident_fields`, `validate_filters` y `validate_status_change` (nuevas en `nexova_shared`) y `check_transition` vía el repositorio.
- **Errores solo de este router:**
  - `IncidentManagerRoute` convierte `RequestValidationError` (body no JSON, no objeto o ausente) en 400 `validation_error` con `field = "body"` y `error = "invalid_body"`. Solo usa la ubicación del error, nunca `input` ni `msg`;
  - el resto de 400 vienen de los `FieldError` de `nexova_shared`;
  - transición no permitida → 400 `invalid_status_transition`;
  - 404 `incident_not_found`; id no UUID → 404 `not_found` (convertidor `uuid`);
  - 500 opaco del middleware existente.
  - El handler global del 422 no se tocó: proveedores y auth siguen en 422.
- **Errores nuevos en `app/core/errors.py`:** `IncidentFieldsError`, `InvalidStatusTransitionApiError`, `IncidentNotFoundError`.
- **`nexova_shared`:**
  - `IncidentFilters`, `validate_filters`, `validate_status_change`, `FILTER_FIELDS`, `STATUS_CHANGE_FIELDS` y el código `invalid_body`;
  - el mensaje de campo desconocido ya no repite la clave recibida ("this field is not accepted");
  - +9 tests en `test_rules.py`.
- **Tests:** `services/api/tests/test_incident_manager_api.py`, 43 tests:
  - cada ruta con su caso feliz y cada 400 de la lista del usuario;
  - las 16 transiciones por HTTP;
  - base vacía; totales tras el seed del fixture;
  - 401 en las 5 rutas; 404;
  - 500 forzado sin traza ni mensaje, también en los logs;
  - OpenAPI;
  - no regresión: 405 de `/analyze` y `/results/export`, 404 de `/api/incidents/unknown`, 422 de `/suppliers`, `/users` y `/profiles/me`.
- **Docs:**
  - `services/api/SPECS.md`: **Parte E** (§28–§33: requisitos, decisiones P4-1…P4-13, endpoints, errores, resumen, persistencia) y referencias en §4, §7 y §20;
  - `services/api/README.md`: endpoints, sección del gestor, tests y estructura;
  - `packages/shared/README.md`;
  - `AGENTS.md` §4: verificar en `/docs`.

**Validación ejecutada:** `services/api` 289 OK (246 + 43); `packages/shared` 81 OK; analizador 118 OK (7 skipped); `src/` 97 OK. En `/openapi.json` aparecen las 5 rutas nuevas, con los filtros como `enum`.

---

## 2026-10-07 — Gestor centralizado de incidencias, F3: seed de datos históricos (`scripts/seed_incidents.py`)

**Estado: hecho, validado y comiteado** (commit de F3), en `feature/centralized-incident-manager`, después de F2 (`959a65b`). Sin rutas HTTP (F4) y sin tocar `uis/`.

**Qué se hizo:**
- **`scripts/seed_incidents.py`**, capa fina:
  - `nexova_shared.incidents.prepare_seed_batch` lee el CSV con el lector y el esquema del analizador, aplica las 7 reglas y el mapeo;
  - `IncidentRepository.seed` inserta solo lo nuevo (idempotente por el SHA-256 de la clave de origen).
- **Argumentos:**
  - el CSV es opcional; por defecto `data/raw/incidents/incidents-nexova.csv`;
  - `--db`, opcional; por defecto `INCIDENTS_DB_PATH` o `services/api/data/incidents.json`.
- **Informe final en español**, como el seeder de proveedores: filas leídas, insertadas, ya existentes, inválidas (fila + códigos de regla), no mapeables (fila + motivo), duplicadas en el archivo (fila) y total en la base. Nunca contenido de las filas.
- **Códigos de salida:** `1` si el CSV no existe, no es UTF-8 o su cabecera no tiene las columnas del analizador (no se crea la base); `2` si fallan los argumentos, la configuración o el entorno (sin el venv).
- **Entorno:** se ejecuta con el venv de `services/api`. Si `nexova_shared` o `app` no están instalados, añade sus carpetas del monorepo a `sys.path`, como `scripts/analyze.py`.
- **Tests:** `services/api/tests/test_incident_manager_seed.py` (14 tests).
- **Docs:**
  - `services/api/README.md`: sección del gestor, con el comando exacto del seed con el fixture sintético (Windows y Linux/macOS, verificado en PowerShell), tabla de tests y estructura;
  - `scripts/README.md` y `README.es.md`: tabla de scripts;
  - `AGENTS.md` §4: párrafo del gestor (el seed se verifica ejecutándolo dos veces sobre una base temporal).

**Validación ejecutada (base temporal fuera del repo, en el scratchpad de la sesión):**
- 1.ª ejecución con el fixture de aceptación: 100 filas; 96 insertadas; 4 inválidas (filas 18 `missing_client_company`, 45 `invalid_category`, 71 `invalid_email`, 93 `closed_without_score`); 0 no mapeables; 0 duplicadas; total 96; exit 0.
- 2.ª ejecución: 0 insertadas, 96 ya existentes, total 96; exit 0.
- Resumen del repositorio: open 27 / in_progress 0 / resolved 56 / discarded 13; technical_failure 49 / process_error 35 / client_complaint 12 y el resto de categorías 0; customer 96 (branch e internal 0); central 96 (resto de sedes 0).
- En el archivo de la base hay 0 apariciones de `@`, `ticket_id`, `NXV-`, `example.invalid` y `AGT-`.
- CSV inexistente → exit 1; cabecera de otro esquema → exit 1 (`missing required columns`).
- Suites: `services/api` 246 OK (232 + 14); `packages/shared` 72; analizador 118 (7 skipped); `src/` 97.

**Aviso:** en Git Bash, con la salida redirigida, las tildes del informe se ven mal, porque Python escribe en cp1252 y la terminal lee UTF-8. En PowerShell se ven bien. No se cambió la codificación de salida.

---

## 2026-10-07 — Gestor centralizado de incidencias, F2: modelo y repositorio TinyDB (`services/api`)

**Estado: hecho, validado y comiteado** (commit de F2), en `feature/centralized-incident-manager`, después del commit de F1 (`164a183`). Sin rutas HTTP todavía (F4) y sin tocar `uis/`.

**Cambio de decisión del usuario sobre P4-5 (2026-10-07):** `seed_keys` guarda el **SHA-256** de la clave de origen, no el `ticket_id` en claro, porque el CONTEXT dice que `ticket_id` no se almacena. Se aplica en `nexova_shared.incidents.source_key`, que ahora devuelve directamente el SHA-256 en hexadecimal de `ticket_id:<id>` o, si falta, de `title_created_at:<title>\n<created_at ISO>`. Así ningún objeto en memoria lleva la clave en claro. Cubierto con 3 tests nuevos en `packages/shared/tests/test_csv_mapping.py` y con uno del repositorio que busca `NXV-`, `ticket_id` y `@` en el archivo de la base.

**Qué se hizo:**
- **`app/modules/incident_manager/`:**
  - `models.py`: `Incident` (id UUID, enums de `nexova_shared`, fechas `AwareDatetime`) e `IncidentSummary` (`total` + `by_status`/`by_category`/`by_origin`/`by_branch` con todas las claves);
  - `repository.py` (`IncidentRepository`), con el mismo patrón que proveedores (lock, abrir y cerrar por operación, un worker):
    - `find` con filtros combinables (AND), de la más reciente a la más antigua (desempate por `id`);
    - `get`;
    - `create`, a partir de un `IncidentDraft` ya validado; `id` UUID v4 y `created_at` = `updated_at` en UTC;
    - `change_status`, que aplica solo transiciones válidas (`check_transition`; si no, `InvalidStatusTransitionError` sin escribir nada) y actualiza `updated_at`;
    - `summary`;
    - `seed`, idempotente por `seed_keys` (`key_sha256` + `incident_id`), con `updated_at` = `created_at` del CSV y todo en una sola operación.
  - Las lecturas **no crean el archivo**: sin base o con la base vacía devuelven `[]` y totales a cero.
- **Configuración:** `INCIDENTS_DB_PATH` (por defecto `services/api/data/incidents.json`, ignorado por git) en `app/core/config.py`, `.env.example`, README y SPECS §7. `app.modules.incident_manager` añadido a `[tool.setuptools] packages`.
- **`tests/test_architecture.py`:** nueva regla que prohíbe en `app/` cualquier literal del vocabulario del gestor (estados, orígenes, categorías, sedes y etiquetas de sede), salvo `"branch"`, que también es nombre de campo.
- **`tests/test_incident_manager_repository.py`** (26 tests): base inexistente o vacía, creación, filtros, resumen, transiciones (válidas, inválidas, finales), seed idempotente, totales del CONTEXT, privacidad del archivo y configuración.

**Validación ejecutada:** `services/api` 232 OK (205 + 26 del repositorio + 1 de arquitectura); `packages/shared` 72 OK (70 + 2 netos del cambio de P4-5); analizador 118 OK (7 skipped); `src/` 97 OK.

---

## 2026-10-07 — Gestor centralizado de incidencias, F1: validación compartida en `packages/shared`

**Estado: hecho, validado y comiteado** (commit de F1, tras el visto bueno del usuario), en la rama `feature/centralized-incident-manager` (creada desde `main` en `677e735`, merge de la PR #16). Contexto: [`docs/centralized-incident-manager.md`](../docs/centralized-incident-manager.md) (CONTEXT del proyecto, versionado en esta fase) + enunciado del proyecto (pegado por el usuario; exige `scripts/seed_incidents.py`, `packages/shared/`, endpoints `/api/incidents…` y UI de registro, listado y resumen).

**Decisiones del usuario sobre el plan (2026-10-07):**
- P4-1 (a): mover la validación a `packages/shared` y dejar el analizador como fachada.
- P4-2: 400 solo en las rutas nuevas, con una lista de errores `{field, error, message}`; un JSON mal formado también devuelve 400.
- P4-3: router aparte con id UUID (convertidor `{incident_id:uuid}`), para conservar el 405 de `GET /api/incidents/analyze`.
- P4-4: TinyDB + Pydantic.
- P4-5 (a): tabla `seed_keys` (clave `ticket_id` o `title + created_at`), fuera del modelo.
- P4-6: CSV por argumento, por defecto `data/raw/incidents/incidents-nexova.csv`, ejecutado con el venv de `services/api`; el README tendrá el comando exacto con el fixture sintético.
- P4-7: `/incident-manager` y `/incident-manager/new` en `uis/backoffice`, reutilizando `services/api`; autorizado ampliar el alcance de `uis/backoffice/CLAUDE.md`.
- P4-8: estado en solo lectura como `open`; `title` ≤ 120; `description` sin máximo.
- P4-9: JWT sin roles. P4-10: solo transiciones válidas en el listado. P4-11: valores literales, con etiquetas solo para `branch`. P4-12 y P4-13 aceptadas.

**Qué se hizo:**
- **`packages/shared/` (nuevo paquete Python `nexova_shared`, solo librería estándar):**
  - `incident_csv/`: `schema.py`, `reader.py` y `validation.py` movidos desde el analizador sin cambios de comportamiento (`SCORE_LABELS` se queda en el analizador);
  - `incidents/vocabulary.py`: enums y etiquetas de sede del CONTEXT, `TITLE_MAX_LENGTH` = 120;
  - `incidents/rules.py`: `validate_incident_fields` y ciclo de vida;
  - `incidents/csv_mapping.py`: mapeos, título, fecha a medianoche UTC, `customer`/`central`, clave de idempotencia y `prepare_seed_batch` (cargable / inválida / no mapeable / duplicada);
  - `pyproject.toml` y `README.md` propios.
- **`packages/incident-analyzer`:** `schema.py`, `reader.py` y `validation.py` pasan a reexportar desde `nexova_shared`; `__init__.py` añade `packages/shared` a `sys.path` si no está instalado. **Ningún test del analizador se modificó.**
- **Docs:** `AGENTS.md` §4 (fila nueva de `packages/shared`), README del analizador y de `services/api` (instalación con tres paquetes), `services/api/SPECS.md` §1 (dónde viven esquema y reglas), `techContext.md` (inventario, decisión nueva, comando del venv) y `projectbrief.md` (proyecto nuevo, en curso).
- **Corrección del memory-bank:** las menciones de "PR #16 abierta / sin merge" pasan a "integrada en `main`, merge `677e735` (2026-10-07)", y el estado verificado de `origin/main` pasa de `98c8ad2` a `677e735`.
- Sin dependencias nuevas; `services/api/app` y `uis/` no se tocaron.

**Validación ejecutada:**
- Línea base antes del cambio: analizador 118 tests OK (7 skipped: aceptación con el CSV real, ausente); `services/api` 205 OK; `src/` (`npm run check`) 97 OK.
- Después del cambio: analizador 118 OK (7 skipped), igual; `packages/shared` 70 OK (nuevos); `services/api` 205 OK con `nexova_shared` instalado en el venv; `src/` no se tocó.
- Salida de `scripts/analyze.py` idéntica byte a byte antes y después (reporte del fixture de aceptación y del de 13 filas, y `results.csv` exportado).
- `test_contract.py` lee las tablas del CONTEXT; una mutación de prueba (cambiar una etiqueta de sede) lo hace fallar.
- Con el fixture sintético de aceptación: 96 válidas → open 27 / resolved 56 / discarded 13 y technical_failure 49 / process_error 35 / client_complaint 12, como el CONTEXT.

**Pendiente / no verificado:**
- El CSV real (`incidents-nexova.csv`) no está en el checkout: las cifras se verifican con el fixture sintético.
- El fixture no tiene descripciones de más de 120 caracteres; el recorte se cubre con tests unitarios.
- F2–F6 sin empezar en el momento del commit de F1.

---

## 2026-10-06 — AUTH-03: documentación para revisión (guía para el profesor)

**Estado: hecho** (solo documental, sin impacto técnico en el código), sin commit todavía, en la rama `feature/password-reset` (después del commit `cb9d0d5`). Se comiteó en `2a1926a` dentro de la PR #16, integrada en `main` (merge `677e735`, 2026-10-07).

- **`docs/auth-password-reset.md` es ahora el documento principal de AUTH-03.** Se amplía con:
  - endpoints (propósito, autenticación, request, respuesta, errores y seguridad);
  - funcionamiento técnico;
  - sección propia de **H-1** con prueba manual en PowerShell (datos ficticios);
  - puesta en marcha (API con `uv run --env-file .env uvicorn app.main:create_app --factory`, backoffice en 3000 y tracker en 3001);
  - variables de entorno, sin valores;
  - guía de validación manual paso a paso;
  - Resend sin dominio propio (`onboarding@resend.dev` y el destinatario de pruebas `delivered@resend.dev`);
  - resumen de la auditoría de seguridad;
  - comandos exactos de los tests, verificados;
  - estado de la validación manual y deuda técnica.
- **Enlaces añadidos** desde el README de `services/api` y desde `docs/local-development.md`.
- **Referencias corregidas:** "D-PWD-1…11" pasa a "D-PWD-1…12" en el README de la API, `docs/auth-password-reset.md` y `techContext.md`.
- **Validación manual informada por el usuario,** además de la de la entrada de abajo:
  - integración con Resend usando el destinatario de pruebas;
  - H-1 probado a mano: `PUT /users/{id}` con `password` → 403 y la contraseña no cambió;
  - frontend del backoffice;
  - frontend del tracker: `/forgot-password`, envío a Resend, mensaje genérico, botón desactivado tras enviar y `/reset-password`.
- **Comandos de test comprobados al documentarlos:**
  - `test_password_reset.py`: 33 OK;
  - H-1 con `-k`: 6 OK;
  - `password.service.test.mjs` del backoffice: 15 OK;
  - `password.test.mjs` del tracker: 15 OK.

---

## 2026-10-06 — AUTH-03: validación manual con email real, auditoría de seguridad y corrección H-1

**Estado: hecho** en la rama `feature/password-reset`; se comiteó después en `cb9d0d5` (PR #16). Continúa la entrada del 2026-10-05 de abajo.

- **Validación manual del usuario, de extremo a extremo:**
  - `forgot-password` devuelve 200 sin revelar si el usuario existe;
  - el email real llega por Resend;
  - `reset-password` funciona y el token caduca y es de un solo uso (reutilizarlo da error);
  - `change-password` rechaza una contraseña actual incorrecta y funciona con la correcta.
- **Diagnóstico previo:** un `forgot-password` sin email era correcto, porque el email probado no estaba registrado en `services/api/data/auth.json`. La auditoría lo registró como `reset_requested` / `unknown_email` y por diseño no se llama a Resend.
- **Auditoría de seguridad de AUTH-03 (solo lectura):** sin hallazgos CRITICAL y con un HIGH (**H-1**).
  - H-1: `PUT /users/{id}` permitía a un usuario normal cambiar su `password` sin la contraseña actual, esquivando `POST /auth/change-password`. Venía de AUTH-01 (D-AUTH-13).
  - Hallazgos no bloqueantes, **sin corregir**:
    - M-1: restablecer o cambiar la contraseña no cierra las sesiones JWT abiertas;
    - M-2: diferencia de tiempo en `forgot-password` entre email existente y desconocido;
    - M-3: escrituras sin autenticación ni rate limiting en `auth.json`;
    - L-1…L-6: ver la sección "Decisiones y problemas conocidos".
- **H-1 corregido:**
  - `app/routes/users.py`, `update_user`: si quien no es admin envía `password`, responde 403 `forbidden` y no aplica ningún campo de la petición, igual que con `role`;
  - el cambio de contraseña de los usuarios normales va exclusivamente por `POST /auth/change-password`;
  - un admin conserva la capacidad de AUTH-01 de fijar contraseñas con `PUT /users/{id}`.
- **Tests de `tests/test_auth.py`:**
  - el antiguo [18] (`test_user_updates_own_email_and_password`) pasa a ser `test_user_updates_own_email`, porque exigía justo el comportamiento eliminado;
  - 5 tests nuevos: usuario y manager rechazados, cambio de otro usuario rechazado, admin conserva la capacidad, y `change-password` sigue siendo el camino (400 con la actual incorrecta, 200 con la correcta).
- **Resultado:** `services/api` pasa 205 tests (200 + 5).
- **Docs:** D-AUTH-13, §18 y §21 de `services/api/SPECS.md` actualizados; D-PWD-12 y el riesgo residual en §27 nuevos; tabla de endpoints y sección AUTH-03 del README de la API.

**Pendiente:**
- Revisión de P3-1…P3-6 por el tech lead o la CTO.
- Decisión sobre M-1, M-2 y M-3.
- Riesgo residual de H-1 (SPECS §27): un admin puede fijar contraseñas con `PUT /users/{id}` sin la actual, también la suya; ese cambio no invalida enlaces de reset pendientes ni queda en `password_audit`.
- ~~Commit y PR~~: hecho, commit `cb9d0d5` y PR #16, integrada en `main` (merge `677e735`, 2026-10-07).

---

## 2026-10-05 — AUTH-03: recuperación y cambio de contraseña (`services/api`, `uis/backoffice`, `uis/talent-pipeline-tracker`)

**Estado: hecho y validado automáticamente; validación manual con email real completada el 2026-10-06 (entrada de arriba).** Rama `feature/password-reset` (creada desde `main` en `87a7047`, merge de la PR #15), sin commit todavía. Contexto: ticket AUTH-03 ([`docs/auth-password-reset.md`](../docs/auth-password-reset.md)); contrato en `services/api/SPECS.md` Parte D.

**Decisiones del usuario:** Resend como proveedor, llamado por HTTP con la librería estándar (sin dependencias nuevas); flujos en backoffice y tracker; de los opcionales, solo la auditoría. Las decisiones técnicas son D-PWD-1…11 (SPECS §24); las decisiones de implementación que el ticket no fija son **propuestas pendientes de revisión** P3-1…P3-6 (`docs/auth-password-reset.md` §4).

**Qué se hizo:**
- **`services/api`:** `POST /auth/forgot-password` (siempre 200 con el mismo cuerpo; email en segundo plano), `POST /auth/reset-password` (400 `invalid_reset_token`), `POST /auth/change-password` (protegido; 400 `incorrect_password`). Token opaco de 256 bits guardado solo como SHA-256 en la tabla `password_reset_tokens` de `auth.json`, vigencia 15–60 min (30 por defecto), un solo uso. Auditoría en `password_audit` (evento, `user_id`, IP, motivo, fecha; sin email ni token). Envío con `app/auth/email.py` (Resend por `urllib`). Nuevas variables `RESEND_API_KEY`, `EMAIL_FROM`, `PASSWORD_RESET_URL` (todas o ninguna) y `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES`; `.env.example` y README actualizados.
- **Backoffice y tracker:** `/forgot-password` (pública), `/reset-password` (abierta, con o sin sesión), `/account/change-password` (protegida), enlace "¿Olvidaste tu contraseña?" en `/login`, aviso tras `?reset=success` y enlace a cambiar contraseña desde el perfil. Sin dependencias nuevas.
- **Docs:** `docs/auth-password-reset.md` (nuevo); `services/api/SPECS.md` Parte D; READMEs de API, backoffice y tracker; `SPECS.md` §9.4, `CLAUDE.md` de las dos apps; `docs/local-development.md`; `AGENTS.md` §4; `uis/README*.md`; `.agents/rules/app-specific-overrides.md`; `techContext.md`.

**Validación ejecutada:**
- `services/api`: 200 tests OK (167 anteriores + 33 nuevos en `tests/test_password_reset.py`; ninguno llama a Resend). Prueba de humo contra un uvicorn real (puerto 8010, base temporal fuera del repo): 18/18, incluido el preflight CORS desde 3000 y 3001 de las tres rutas.
- `uis/backoffice`: `tsc`, `lint` y `build` OK (rutas nuevas estáticas); 263 tests OK (240 + 23 nuevos en `tests/password.service.test.mjs`; ajustados los tests de rutas y el estático de producción).
- `uis/talent-pipeline-tracker`: `tsc` y `build` OK; 35 tests OK (20 + 15 en `tests/password.test.mjs`); `lint` solo con los 4 errores preexistentes.
- Navegador (servidores de desarrollo del usuario, sin enviar formularios): enlace en `/login` de las dos apps, `/forgot-password`, `/reset-password` sin token (error y enlace) y con token (formulario; el token desaparece de la URL; `referrer: no-referrer`), aviso en `/login?reset=success`. Sin errores de consola.

**Pendiente / no verificado:**
- ~~Email real con Resend~~ y ~~flujo completo en el navegador contra la API nueva~~: **hechos el 2026-10-06** (entrada de arriba).
- Revisión de P3-1…P3-6 por el tech lead o la CTO.
- Fuera de alcance (SPECS §27): cerrar sesiones abiertas al cambiar la contraseña, rate limiting, plantilla HTML, retención de la auditoría.

---

## 2026-10-05 — Validación manual de la exportación autenticada de `/incidents` y deuda de `LastResultStore`

**Estado: hecho** (solo documental, sin impacto técnico en el código). Se registra la validación manual del usuario en el navegador (backoffice en `http://localhost:3000`, API en `http://localhost:8000`): la exportación de `/incidents` con token funciona y una sesión inválida durante la exportación lleva a `/login` (detalle en la entrada de AUTH-02, "Validación ejecutada"). Se retira ese pendiente de AUTH-02. Se registra también como deuda pendiente, **sin corregir**, que `LastResultStore` es global al proceso y no por usuario (ver "Decisiones y problemas conocidos"). Rama `docs/auth02-export-validation`, creada desde `main` en `98c8ad2` (merge de la PR #14).

---

## 2026-10-05 — Memory-bank tras el merge de AUTH-02 (PR #13)

**Estado: hecho** (solo documental, sin impacto técnico en el código). AUTH-02 se integró en `main` con la PR #13 (commit `e2d4cbd`, merge `a4b6369`, 2026-10-05; `git diff e2d4cbd a4b6369` vacío). Se corrigen las menciones de "PR abierto" / "no está en `main`" en `techContext.md` y en la entrada de AUTH-02 de abajo, se retira el pendiente "merge del PR" y se actualiza el próximo paso de AUTH-01 (enviar el token desde el backoffice ya lo resolvió AUTH-02). `docs/auth-frontend.md` §3 deja constancia de que el merge **no** aprueba P-1…P-7: siguen pendientes de revisión del tech lead o la CTO. Rama `chore/memory-bank-auth-frontend-merged`, creada desde `main` en `a4b6369`.

---

## 2026-10-02 / 2026-10-05 — AUTH-02: autenticación en el frontend (`uis/backoffice`, `uis/talent-pipeline-tracker`, CORS de `services/api`)

**Estado: hecho, validado (automático y manual) e integrado en `main`** con la PR #13 (rama `feature/auth-frontend`, creada desde `main` en `7815e26`; commit `e2d4cbd`, merge `a4b6369`, 2026-10-05). Pendiente: revisión de P-1…P-7 por el tech lead o la CTO (el merge no las aprueba). `docs/auth-frontend.md` separa requisitos del ticket, hechos comprobados y **propuestas pendientes de revisión** (P-1…P-7: puerto 3001, `NEXT_PUBLIC_AUTH_API_URL`, validación con `GET /auth/me`, `null` en el perfil, CORS, destino tras login y email en cabecera, sin refresh tokens); ninguna está aprobada por el tech lead ni por la CTO.

**Estado real tras AUTH-02 (hechos comprobados):**
- AUTH-01 (backend) ya existía: `services/api` emite el JWT y lo exige en incidentes, proveedores, `/users`, `/auth/me` y `/profiles/me`.
- Backoffice y tracker integran login, registro, perfil y logout; todas sus vistas salvo `/login` y `/register` exigen sesión mediante un guard en cliente en el layout raíz (sin middleware de Next.js y sin cookies).
- JWT en `localStorage` (`nexova.backoffice.access_token` / `nexova.tracker.access_token`); `Authorization: Bearer` solo en `lib/api-client.ts` de cada app. Un 401 borra el token y lleva a `/login`. Sin refresh tokens.
- Contrato usado: `POST /auth/login` con `application/x-www-form-urlencoded` (`username` = email); `POST /users` sin `role`; `GET /auth/me` valida la sesión (una vez por token); `PUT /profiles/me` edita nombre, teléfono y dirección (`null` borra el dato).
- Tracker: `NEXT_PUBLIC_AUTH_API_URL` apunta a `services/api`; `NEXT_PUBLIC_API_URL` sigue siendo la API de 4Geeks, que **nunca** recibe el JWT. Puerto 3001.
- CORS: la API permite `PUT`; en desarrollo `CORS_ALLOWED_ORIGINS` debe incluir `http://localhost:3001` (documentado en `services/api/.env.example`); el `.env` local con los valores reales **no se versiona**.
- `uis/website` sigue público, sin cambios y fuera del sistema de autenticación.
- Guía de arranque del sistema completo: [`docs/local-development.md`](../docs/local-development.md) (nueva, 2026-10-05).

Contexto: ticket AUTH-02 ([`docs/auth-frontend.md`](../docs/auth-frontend.md)): la API ya exige JWT (AUTH-01) y el frontend debe hacer login/registro, guardar el token en `localStorage`, enviarlo como `Authorization: Bearer`, tener página de perfil y proteger todas las vistas de las apps del monorepo salvo el website público. Termina la rotura temporal de `/incidents` y `/suppliers` (401) de AUTH-01.

**Qué se hizo:**
- **Backoffice:** `/login`, `/register` (`POST /users` + `POST /auth/login`), `/account/profile` (`GET /auth/me` + `PUT /profiles/me`); guard global y sesión en el layout raíz; cabecera con perfil, email y "Cerrar sesión"; cliente HTTP con Bearer y 401 centralizados; `session_expired` en los errores de incidentes y proveedores.
- **Tracker:** mismos flujos contra `services/api` (`authApiClient`); la API de 4Geeks no recibe el token; cabecera nueva; puerto 3001; variable `NEXT_PUBLIC_AUTH_API_URL`.
- **`services/api`:** CORS permite `PUT`; `.env.example` añade el origen `http://localhost:3001`; test de CORS actualizado (+1 test de preflight `PUT /profiles/me`).
- **Docs:** `docs/auth-frontend.md` y `docs/local-development.md` (nuevos); `uis/README.md`/`README.es.md` (estado de las apps y enlace a la guía); `CLAUDE.md`/`README.md` del backoffice; `SPECS.md` §9, `CLAUDE.md` y `README.md` del tracker; `SPECS.md` (D-AUTH-12, §22), `README.md` y `.env.example` de `services/api`; `AGENTS.md` §4; `.agents/rules/app-specific-overrides.md`; `techContext.md`.

**Validación ejecutada:**
- `uis/backoffice`: `tsc`, `lint` y `build` OK (rutas nuevas `/login`, `/register`, `/account/profile`); 240 tests OK (172 anteriores + 68 nuevos). Dos tests existentes ajustados porque el contrato cambió a propósito: el 401 de una petición protegida ya no llega al servicio (se mantiene la comprobación de que no se filtra el cuerpo).
- `uis/talent-pipeline-tracker`: `tsc` y `build` OK; 20 tests nuevos OK (3 de ellos, 2026-10-05, cubren el flujo login → token → `/auth/me` y el caso de respuesta bloqueada por CORS); `lint` con 4 errores `react-hooks/set-state-in-effect` **anteriores** a AUTH-02 (`use-notes`, `use-record-detail`, `use-records`, sin cambios en esta rama).
- `services/api`: 167 tests OK (166 anteriores + 1 nuevo de preflight `PUT`).
- `src/` 97 tests OK y `packages/incident-analyzer` 118 OK (7 omitidos), sin cambios en esta rama.
- Validación manual del usuario (2026-10-05): backoffice (login correcto e incorrecto, registro, perfil GET/PUT, logout, protección de rutas, botón atrás tras logout, token inválido/401); tracker (protección de `/`, login, JWT en `localStorage`, acceso autenticado, candidaturas de 4Geeks); website como HTML estático público.
- Navegador, con la API real (uvicorn, TinyDB temporal fuera del repo, orígenes 3000 y 3001): sin token → `/login`; registro con 422 por campo y después correcto (token + `/`); `/suppliers` (15 filas) e `/incidents` (análisis del CSV sintético) con Bearer; perfil leído y editado con `PUT /profiles/me`; token inválido → 401 → token borrado y `/login`; login incorrecto → mensaje y sin token; `/login` con sesión → `/`; logout → `/login` y vistas protegidas inaccesibles. Tracker: `/` sin sesión → `/login` sin llamar a 4Geeks, login incorrecto/correcto, listado de candidaturas, perfil (borrar teléfono → `null`), logout y `/candidates/[id]` protegido.
- Exportación autenticada de `/incidents` (validación manual del usuario, 2026-10-05, tras el merge): con sesión válida, análisis de `packages/incident-analyzer/tests/fixtures/incidents-acceptance-synthetic.csv` → "Exportar" → `GET /api/incidents/results/export` 200 → descarga de `results.csv` con `total_records,100`, `valid_records,96`, `invalid_records,4` y `satisfaction_average_score,3.84` (las cifras de `docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md`, que el fixture sintético reproduce; no es una verificación con el CSV real). Con `nexova.backoffice.access_token` sustituido por un valor inválido, la exportación detecta la sesión inválida y la app cierra la sesión y redirige a `/login`.

**Pendiente / no verificado / problemas preexistentes:**
- Revisión de las propuestas P-1…P-7 por el tech lead o la CTO: siguen pendientes después del merge.
- Preexistente (también en `main`): 4 errores de lint `react-hooks/set-state-in-effect` en el tracker (`use-notes.ts:63`, `use-record-detail.ts:58`, `use-records.ts:75` y `:112`); AUTH-02 no los introduce ni los corrige.
- Preexistente: `npx tsc --noEmit` en las apps Next.js falla sin `.next/` (`LayoutProps`/`PageProps` los genera Next); ejecutar antes `npm run build`.
- Registro desde la UI del tracker (mismo servicio y flujo probados en tests y en el backoffice).
- Quien tenga un `services/api/.env` anterior debe añadir `http://localhost:3001` a `CORS_ALLOWED_ORIGINS` para usar el tracker, y el `.env.local` del tracker necesita `NEXT_PUBLIC_AUTH_API_URL`.
  *Confirmado el 2026-10-05:* con el `.env` local solo en `http://localhost:3000`, el login del tracker devolvía 200 en la red pero el navegador bloqueaba la respuesta (petición CORS simple, sin preflight): `fetch` fallaba, el tracker mostraba "No se pudo conectar con el servidor" y no se guardaba el token. Corregido en el `.env` local (no versionado); `tests/auth.test.mjs` del tracker cubre ahora ese caso y el flujo login → token → `/auth/me` → vista autenticada.
- Sin refresh tokens: al expirar el JWT se vuelve a `/login` (fuera de alcance, igual que en AUTH-01).

---

## 2026-09-30 — README de `services/api`: tests con uv y sincronización del venv

**Estado: hecho** (solo documental, sin impacto en el código). El README decía que `uv run` conserva siempre el núcleo `incident-analyzer` instalado con pip, pero `uv run --extra dev …` lo desinstaló al sincronizar el `.venv`. Se corrige la sección del seeder (qué comandos lo conservaron, `--no-sync` y cómo reinstalarlo) y se añade a la sección de tests el comando con uv (`uv run --no-sync python -m unittest discover -s tests -t .`) y la aclaración de que no hay pytest (D-API-3). Mismo ajuste en `techContext.md`. Rama `docs/api-readme-uv-tests`, creada desde `chore/memory-bank-auth-merged` (PR #11) para no chocar en `progress.md`.

---

## 2026-09-30 — Repositorio renombrado a `nexova-platform` y memory-bank tras el merge de AUTH-01

**Estado: hecho** (solo documental, sin impacto técnico en el código). El repositorio de GitHub pasa de `Milestone-0-Elige-tu-empresa` a `nexova-platform` (detalle en `techContext.md`, "Estado real en `main`"); ningún archivo versionado citaba el nombre antiguo. Se actualizan las menciones de AUTH-01 de "pendiente de merge" a integrado con el PR #10. Rama `chore/memory-bank-auth-merged`, creada desde `main` en `09b86f1`.

---

## 2026-09-30 — AUTH-01: autenticación JWT y protección de rutas (`services/api`)

**Estado: hecho — validado por el tech lead (pruebas en `/docs` y desde el origen del backoffice) y commiteado en la rama `feature/auth-api`** (creada desde `api-con-almacenamiento-ligero` en `9988355`, mismo árbol que el merge del PR #9 en `main`). Integrado en `main` con el PR #10 (mergeado el 2026-09-30 21:50 UTC, merge `09b86f1`). El frontend queda fuera de alcance por el propio ticket (se actualizará para enviar el token en una fase posterior).

Contexto: ticket AUTH-01 (`docs/auth-api.md`): la CTO exige que ninguna ruta que modifique o exponga datos sensibles sea accesible sin sesión válida. Decisiones D-AUTH-1…13 en `services/api/SPECS.md` Parte C (§15–§22), fijadas por el tech lead el 2026-09-30.

**Qué se hizo:** paquete `app/auth/` (modelos `User`/`Profile`, `AuthRepository` TinyDB en `AUTH_DB_PATH` con ids UUID, bcrypt con libpass, JWT HS256 con python-jose, `UserService`, `get_current_user`/`require_admin`/`ensure_self_or_admin`, comando `uv run create-admin`); rutas `app/routes/{auth,users,profiles}.py`; las 8 rutas existentes (6 de `/suppliers`, 2 de `/api/incidents`) protegidas a nivel de router; `JWT_SECRET_KEY` (≥ 32 caracteres) y `ACCESS_TOKEN_EXPIRE_MINUTES` obligatorias al arrancar (sin valor por defecto); CORS `allow_headers=["Authorization"]`.
**Archivos añadidos:** `docs/auth-api.md`; `services/api/app/auth/{__init__,models,repository,security,service,dependencies,create_admin}.py`; `services/api/app/routes/{auth,users,profiles}.py`; `services/api/tests/{auth_support,test_auth,test_auth_protection,test_create_admin}.py`.
**Archivos modificados:** `services/api/{app/main.py,app/core/config.py,app/core/errors.py,pyproject.toml,uv.lock,.env.example,README.md,SPECS.md}`; `services/api/tests/{support,suppliers_support,test_architecture}.py` (clientes de test con JWT válido; excepción documentada de `"@"` y `print`); `.gitignore` (`.env.*` salvo `.env.example`); `AGENTS.md` §4; `services/README*.md`; `memory-bank/{progress,techContext}.md`.
**Dependencias:** `libpass[bcrypt]>=1.9.3,<1.10` (bcrypt 5.0.0) y `python-jose[cryptography]>=3.5,<3.6` (3.5.0; arrastra ecdsa, rsa, pyasn1, six y, por el extra, cryptography 50.0.2, cffi, pycparser), autorizadas por el ticket.

**Validación ejecutada:**
- Revisión final (tech lead): `POST /users` ya no acepta `role` (`UserCreate` = `email`, `password`, `name`, `phone`, `address`; `role` → 422) y el backend fija siempre `user`; antes aceptaba `role` y respondía 403 a `admin`/`manager` (no lo exigía ningún contrato). CORS, refresh/revocación de tokens: sin cambios, documentados como fuera de alcance (`SPECS.md` §22).
- `services/api`: 166 tests OK (109 anteriores + 57 de AUTH-01). Mutaciones detectadas: quitar la protección de `/suppliers` (20 fallos) y quitar el control de `role` en `PUT /users/{id}` (4 fallos).
- `packages/incident-analyzer`: sin cambios; ver la validación en el resumen de la tarea.
- Manual con uvicorn real y TinyDB temporal: sin `JWT_SECRET_KEY` la app no arranca (`ConfigError`); flujo registro → login → 401 sin token / token inválido → 200 con token en proveedores e incidentes → `/auth/me` y `/profiles/me` → 403 de A sobre B y al autoelevarse → `create-admin` → admin lista, cambia rol y borra (perfil borrado): 24/24. En `/docs`, el botón *Authorize* hace login en `/auth/login` y `GET /auth/me` responde 200; Swagger marca 15 operaciones protegidas.
- Incidencia durante la validación manual: un `.env` con rutas Windows con `\` no lo interpretó `uv`, y la API usó `services/api/data/` (se añadió un proveedor de prueba y se creó `data/auth.json`); ambos se revirtieron y `.env.example` documenta usar `/` en rutas.

**Pendiente:**
- ~~Revisión del tech lead, commit, PR contra `main` y merge~~ — hecho (PR #10).
- Para ejecutar los tests con uv, desde `services/api`: `uv run --no-sync python -m unittest discover -s tests -t .` (no hay pytest: D-API-3). Sin `--no-sync`, `uv run --extra dev` sincroniza el `.venv` y desinstala el núcleo `incident-analyzer` instalado con pip (se reinstala con `pip install --no-deps -e packages/incident-analyzer`). ~~El README de `services/api` aún dice que `uv run` lo conserva~~ — corregido (entrada "README de `services/api`: tests con uv", 2026-09-30).
- ~~CORS no incluye `PUT`~~ — añadido en AUTH-02 (entrada 2026-10-02).
- ~~El backoffice (`/suppliers`, `/incidents`) responde 401 hasta que envíe el token~~ — resuelto en AUTH-02 (entrada 2026-10-02).
- Sin revocación/refresh de tokens ni forma de desactivar usuarios por API; nada impide que el último admin se degrade o se borre (se recupera con `create-admin`).

---

## 2026-09-29 — Directorio de proveedores: API TinyDB (`services/api`) + vista `/suppliers` (`uis/backoffice`)

**Estado: hecho — revisado por el tech lead y commiteado en la rama `api-con-almacenamiento-ligero` (creada desde `main` tras el PR #7, con `main` fusionado después para incorporar el PR #8). Integrado en `main` con el PR #9 (mergeado el 2026-09-28 23:53 UTC).**

Contexto: `docs/ligthweight-storage-api.md` (Patricia Solís, HR Manager; tech lead Sergio Molina). Sustituir la hoja de cálculo de proveedores por una API con fuente de verdad única. Decisiones D-SUP-1…12 en `services/api/SPECS.md` Parte B (incluida la tensión `DELETE` ↔ suspensión controlada, §10).

**Archivos añadidos:** `docs/ligthweight-storage-api.md` (contexto; solo se actualizaron las 2 líneas de cabecera que citaban el nombre y la ruta antiguos); `services/api/app/{models,database,seed}.py`, `services/api/app/routes/{__init__,suppliers}.py`, `services/api/tests/{suppliers_support,test_suppliers_api,test_suppliers_seed}.py`, `services/api/uv.lock`; `uis/backoffice/app/suppliers/page.tsx`, `components/suppliers/*`, `hooks/use-supplier-directory.ts`, `services/suppliers.service.ts`, `lib/supplier-renewal.ts`, `types/suppliers.ts`, `tests/{suppliers-contract,suppliers.service,use-supplier-directory}.test.mjs`, `tests/support/supplier-fakes.mjs`.
**Archivos modificados:** `services/api/{app/main.py,app/core/config.py,app/core/errors.py,pyproject.toml,README.md,SPECS.md,.env.example,tests/test_architecture.py,tests/test_errors.py}`; `uis/backoffice/{app/layout.tsx,lib/api-client.ts,services/normalizers.ts,tests/production-source.test.mjs,CLAUDE.md,README.md}`; `.gitignore` (`services/api/data/`); `AGENTS.md` §4; `.agents/rules/app-specific-overrides.md`; `services/README*.md`, `uis/README*.md`; `memory-bank/*`.
**Dependencias:** solo `tinydb` (autorizada). Herramienta: uv (instalada en la máquina, no es dependencia del proyecto).

**Validación ejecutada:**
- `services/api`: 109 tests OK (70 de incidentes + 39 de proveedores). `uv run seed` → 15 insertados; segunda ejecución → 0 (también en una copia limpia sin venv).
- `uis/backoffice`: `tsc`, `lint`, `build` (rutas `/`, `/incidents`, `/suppliers`) y 172 tests Node 24 OK. Mutaciones detectadas por los tests (recarga tras cambio de tarifa, 422 por campo).
- Manual en navegador con la API y TinyDB reales: filtros combinados, tarifa 0 bloqueada y 900 guardada con `updated_at` nuevo, suspender sin tocar `updated_at`, alta vacía sin petición, 422 de moneda incoherente, alta con renovación a 20 días destacada, 375 px sin desbordamiento.

**Pendiente:**
- Adjuntar al PR #9 las 3 capturas que pide el brief (`uv run seed`, un filtro en Swagger y el listado filtrado en la UI) — el checklist del PR seguía sin marcar al mergearse. ~~Hacer el merge~~ — hecho el 2026-09-28.
- Desde AUTH-01 (entrada 2026-09-30), `/suppliers` exige JWT; ~~la vista del backoffice recibe 401~~ — resuelto en AUTH-02 (entrada 2026-10-02).
- Ningún proveedor del seed cae en la ventana de 60 días (todas sus fechas ya pasaron): para la demo hay que registrar uno con fecha próxima.
- El 422 de moneda incoherente es un error del proveedor completo (`loc` = `["body"]`): se muestra en el resumen, no marcado en el campo Moneda.

---

## 2026-09-28 — Revisión del memory-bank y de las reglas de agente (sin impacto técnico)

**Estado: hecho** (solo documental: `memory-bank/`, `AGENTS.md`, `CLAUDE.md`, `.agents/`). Se corrigieron afirmaciones desfasadas tras los PRs #4–#7:
- `projectbrief.md`: ya no dice ser el único contexto de negocio versionado (el `README.md` raíz contiene el briefing desde `6807f5e`); la regla de trazabilidad admite también el `README.md` raíz y los documentos de contexto versionados en `docs/`.
- `techContext.md`: "Estado real en `main`" actualizado a PRs #1–#7; origen del backoffice con fecha/PR en vez de "este cambio"; nota del 2026-09-20 marcada como histórica; inventario de `skills/` y `agents/` completado.
- Este archivo: la entrada del fixture sintético indica su merge (PR #7).
- `AGENTS.md` §3 y `.agents/skills/memory-bank-sync/SKILL.md`: la sincronización del memory-bank ya no depende de que haya commit — se aplica al cerrar cualquier tarea que modifique archivos (`progress.md` siempre, `techContext.md`/`projectbrief.md` solo si procede); las tareas de solo lectura no la disparan. Corregida la referencia "`AGENTS.md` (§5)" de la skill (es §4, paso 4). Motivo: una sesión que editaba archivos sin comitear dejaba el memory-bank desfasado.
- `CLAUDE.md` raíz nuevo, con solo `@AGENTS.md`: garantiza que Claude Code cargue `AGENTS.md` en cada sesión sin depender de que lo detecte por su cuenta, y sin duplicar su contenido (mismo patrón que `uis/talent-pipeline-tracker/CLAUDE.md`).

**Verificado al revisar:** núcleo 118 tests OK (7 skipped), API 70 OK, 97 tests en `src/`, versiones de Next/React en ambos `package.json`.

- Resuelto el "Pendiente derivado" de la entrada 2026-09-27: `AGENTS.md` (§1, §3 y §4.3), `.agents/rules/monorepo-structure.md`, `.agents/rules/nexova-context.md` y la skill `memory-bank-sync` ya no remiten a la guía de carpetas del `README.md` raíz ni tratan `projectbrief.md` como única referencia versionada. La convención de carpetas vigente es la tabla de `monorepo-structure.md` (la guía original sigue en `git show fda5125:README.es.md`); las fuentes de negocio son `contexts/CONTEXT.md`, su copia en el `README.md` raíz, los `contexts/hitoN/*.md`, los documentos de contexto de `docs/` y `projectbrief.md`.

---

## 2026-09-27 — Procesador de incidentes: fixture sintético de aceptación

**Estado: hecho, integrado en `main` con el PR #7.** `packages/incident-analyzer/tests/fixtures/incidents-acceptance-synthetic.csv` (100 filas sintéticas, emails `example.invalid`) reproduce exactamente las cifras de `docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md` (100/96/4, categorías, estados, satisfacción, media 3.84); lo verifica `tests/test_acceptance_synthetic.py`, que se ejecuta siempre. Documentado en `tests/fixtures/README.md` y en el `README.md` del paquete. **No sustituye** al test con el CSV real (`test_acceptance.py`), que sigue omitido.

**Validación:** `python -m unittest discover -s packages/incident-analyzer/tests -t packages/incident-analyzer` → 118 tests OK (7 skipped: aceptación con el CSV real).

---

## 2026-09-27 — `README.md` raíz sustituido por el briefing de Nexova

**Estado: hecho** (cambio del usuario, solo documental). El `README.md` raíz deja de ser la guía de la plantilla de 4Geeks y pasa a ser el briefing de empresa de Nexova (contenido idéntico a `contexts/CONTEXT.md`); se elimina `README.es.md`. Consecuencia: el briefing general ya viaja con el repositorio; `contexts/` sigue ignorado.

**~~Pendiente derivado~~ — resuelto el 2026-09-28 (ver entrada de arriba):** `AGENTS.md` §3 y `.agents/rules/monorepo-structure.md` / `nexova-context.md` aún citan la convención de carpetas o el `CONTEXT.md` "descrito en `README.md` raíz"; la convención sigue en `.agents/rules/monorepo-structure.md` y en el historial (`git show fda5125:README.es.md`).

---

## 2026-09-23 — Procesador de reportes de incidentes, Fase 3: UI `/incidents` en `uis/backoffice`

**Estado: hecha — implementada, validada (pasos 1–6) y aprobada por el tech lead; commiteada en la rama `feature/incident-analyzer` con el mensaje `feat(backoffice): implementa la vista /incidents para el análisis de incidentes Nexova`, sobre la Fase 2 (`4120de5`). Integrada en `main` con el PR #6 (mergeado el 2026-09-23).** Fase 4 (integración) no iniciada.

Contexto: vista web para que Atención al Cliente suba el CSV, vea las métricas y descargue `results.csv`, consumiendo la API de la Fase 2. La UI es decisión del tech lead (H1–H12): el documento de contexto de Nexova describe un script, no una interfaz.

**Pasos:**
1. Preparación: `uis/backoffice/CLAUDE.md` y `README.md` autorizan `/incidents`; `.gitignore` con `!.env.example`; `.env.example` (`NEXT_PUBLIC_API_URL`); tokens semánticos en `globals.css`.
2. Tipos (`types/incidents.ts`) y normalizador (`services/normalizers.ts`, única frontera con `unknown`, whitelist).
3. Cliente HTTP genérico (`lib/api-client.ts`, sin `unknown`: JSON tipado como `JsonValue`) y servicio (`services/incidents.service.ts`).
4. Hook `hooks/use-incident-analysis.ts` (reducer + sesión: cancelación, carreras, exportación ligada al `analysis_id` mostrado).
5. UI: `app/incidents/page.tsx` (Server Component) + `components/incidents/*` + primitivas `components/ui/*` (incl. `nav-link.tsx`) + enlace en la cabecera de `app/layout.tsx`. La portada `app/page.tsx` no cambia.
6. Validación manual en navegador, documentación (`uis/backoffice/README.md`, `CLAUDE.md`, `AGENTS.md` §4, `uis/README*.md`) y este Memory Bank.

**Validación ejecutada:**
- `uis/backoffice`: `npx tsc --noEmit`, `npm run lint`, `npm run build` (rutas `/`, `/_not-found`, `/incidents`, sin `.env.local`) y tests Node 24 (`node --disable-warning=MODULE_TYPELESS_PACKAGE_JSON --import ./tests/support/resolve-alias.mjs --test --test-timeout=10000 "tests/*.test.mjs"`) → 115 tests OK. Mutaciones sobre copias en scratchpad detectadas por los tests (privacidad de errores, `unknown`/`any`, carreras del hook, Blob en estado…).
- Manual en navegador, con API local propia y fixture sintético (`example.invalid`), instrumentando `fetch` y `<a>.click()` solo en la página de prueba (sin tocar producción): (A) la descarga se inicia como `results.csv`, contenido `metric,value` que coincide con el análisis mostrado (13 registros, media 3.75), sin `@`, `customer_email` ni datos de filas — el panel del navegador integrado no guarda el archivo en disco, así que el contenido se verificó leyendo el Blob desde el instrumental; (B1) export de A pendiente + análisis B correcto → export abortado, ninguna descarga, se muestra B; (B2) export de A pendiente + B falla → A sigue visible y su export termina y descarga A; (C) salir de `/incidents` con un análisis pendiente → petición abortada antes de enviarse, sin error visible ni descarga. 360 px sin desbordamiento; peticiones solo a `localhost`.
- Hallazgos corregidos durante la validación: botón secundario sin borde visible (clases de color de borde en conflicto) y un segundo landmark `banner` en `/incidents`.

**Pendiente:**
- ~~Push de la rama y PR contra `main`~~ — hecho: PR #6, mergeado el 2026-09-23.
- Fase 4 (integración) no iniciada.
- Test de aceptación con el CSV real (las cifras 100/96/4 siguen sin verificar con datos reales).
- `UiError` no tiene un caso "sin archivo": `analyze()` sin archivo usa `request_invalid` (la UI deshabilita el botón, así que no se alcanza).
- El texto "aproximadamente 1 MiB" de la UI es copy de UX: si se cambia `MAX_UPLOAD_BYTES` en el servidor, hay que actualizarlo (el 413 sigue siendo la fuente de verdad).

---

## 2026-09-23 — Procesador de reportes de incidentes, Fase 2: API HTTP (`services/api/`)

**Estado: hecha — implementada, validada y aprobada por el tech lead tras la code review (veredicto `APROBABLE SIN CAMBIOS`); commiteada en la rama `feature/incident-analyzer` con el mensaje `feat(api): implementa API FastAPI para análisis de incidentes Nexova`, sobre la Fase 1 (`0203023`). Integrada en `main` con el PR #6 (mergeado el 2026-09-23).** Estado de la Fase 3: ver la entrada de arriba.

Contexto: exponer por HTTP el mismo análisis que la CLI para que el backoffice (Fase 3) pueda subir el CSV y descargar la exportación. Diseño aprobado por el tech lead con las decisiones D-API-1…11 (registradas en `services/api/SPECS.md` §2 y en `techContext.md`).

**Contrato:** `POST /api/incidents/analyze` (multipart, campo `file`, `.csv`) → JSON con `analysis_id`, `analyzed_at`, totales, 7 reglas, 5 categorías, 3 estados, satisfacción (decimales como string) e info de exportación; `GET /api/incidents/results/export` → `results.csv` (`metric,value`) del último análisis que terminó correctamente, con `X-Analysis-Id`, 404 `no_analysis` si no hay; ambas respuestas 200 con `Cache-Control: no-store`; `GET /health`. **Procedencia:** las rutas son decisión del tech lead, no del documento de contexto de Nexova (que no define ninguna API).

**Correcciones tras la code review (2026-09-23):**
- El núcleo local ya **no** se declara como dependencia en `services/api/pyproject.toml` (nombre libre en PyPI → riesgo de *dependency confusion*); se instala junto al servicio con `pip install -e packages/incident-analyzer -e "services/api[dev]"` (verificado con un venv recreado desde cero).
- Rangos acotados a lo probado: `fastapi>=0.141,<0.142`, `python-multipart>=0.0.32,<0.1`, `uvicorn>=0.53,<0.54`, `httpx>=0.28,<0.29` (sin lockfile).
- `MAX_UPLOAD_BYTES` (1 MiB) documentado como límite del **body HTTP completo**, no del CSV.
- El handler genérico de `HTTPException` conserva las cabeceras de la excepción: el 405 incluye `Allow`.
- `Cache-Control: no-store` en análisis y exportación.
- Semántica documentada: se guarda "el último análisis que termina correctamente" (sin cambiar la implementación).
- Comando de la suite de la API explícito con el Python del venv (`AGENTS.md` §4 y README); `.agents/rules/app-specific-overrides.md` lista la documentación local de `services/api` y `packages/incident-analyzer`.
- 9 tests nuevos: frontera exacta del body (`MAX` → 200, `MAX+1` → 413, con y sin `Content-Length`), ausencia de volcado a disco (espía de `SpooledTemporaryFile.rollover` + control positivo), A correcto + B fallido por 413 y por 500 → el export sigue siendo A, `Allow` en 405, `Cache-Control` en POST y export.

**Archivos añadidos:** `services/api/` (`README.md`, `SPECS.md`, `.env.example`, `pyproject.toml`, `app/{main,core/{config,errors,limits},modules/incidents/{router,schemas,service,store}}.py` + `__init__.py`, `tests/` con 5 módulos + `support.py`); `packages/incident-analyzer/tests/test_binary_stream.py`.
**Archivos modificados:** `packages/incident-analyzer/incident_analyzer/{analyze,__init__}.py` (nueva `analyze_binary_stream`, D-API-9) y su `README.md`; `.gitignore` (`.venv/`, `*.egg-info/`); `AGENTS.md` §4 (comando de la API con el venv, se mantiene el de la Fase 1); `.agents/rules/app-specific-overrides.md` (tabla de documentación local); `services/README.md` + `README.es.md` (catálogo de servicios); `memory-bank/{progress,techContext,projectbrief}.md`.
**Sin cambios:** `uis/*`, `src/`, `scripts/analyze.py`. Dependencias nuevas solo en `services/api` (las autorizadas: fastapi, python-multipart, uvicorn, httpx).

**Validación ejecutada:**
- Núcleo: `python -m unittest discover -s packages/incident-analyzer/tests -t packages/incident-analyzer` → 106 tests, 99 OK + 7 skipped (aceptación con CSV real, sigue PENDIENTE).
- API: `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` → 70 tests OK.
- `pip check` en el venv: sin requisitos rotos. `git diff --check`: limpio.
- Comprobaciones manuales: arranque real con `uvicorn app.main:create_app --factory --workers 1` (health, analyze, export; 413 con 2 MiB, 20 MiB y chunked; el access log no contiene emails); los tests clave detectan fallos si se revierte la corrección (literal de categoría → `test_architecture`; sin middleware de 500 → tests de excepción; sin cabeceras → test de `Allow`; sin `no-store` → tests de caché).

**Pendiente:**
- ~~Push de la rama y PR contra `main`~~ — hecho: PR #6, mergeado el 2026-09-23.
- Fuera de alcance por decisión del tech lead (no corregidos): códigos HTTP no estándar en el handler genérico, `filename=""` (responde 422), nombre de paquete genérico `app`, migración a `httpx2`, lockfile, `/api/v1`.
- ~~Fase 3 (frontend en `uis/backoffice`) y Fase 4 (integración): no iniciadas~~ — corregido: la Fase 3 se implementó, validó y commiteó el 2026-09-23 (entrada de arriba); la Fase 4 sigue sin iniciar.
- Test de aceptación con el CSV real (igual que en la Fase 1).
- `docs/ARCHITECTURE_PROPOSAL.md` sigue pendiente del CTO; esta API no la aprueba implícitamente.

---

## 2026-09-22 — Procesador de reportes de incidentes, Fase 1: núcleo + CLI

**Estado: Fase 1 hecha y commiteada (`0203023`) — aceptación contra el dataset real PENDIENTE (el CSV no está disponible).** Rama de trabajo de todo el proyecto (Fases 1–3): `feature/incident-analyzer`.

Contexto: Roberto Díaz (Customer Support Lead) necesita analizar un mes de tickets del helpdesk legado sin enviar los datos a herramientas de IA externas (el CSV contiene emails reales). Fuente de verdad: `docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md`. Plan en 4 fases: 1) núcleo + CLI, 2) API, 3) frontend en backoffice, 4) integración. Estado de las siguientes fases: ver entradas posteriores.

**Decisiones fijadas por el tech lead antes de implementar (D1–D9):** `invalid_records` cuenta filas distintas y el desglose cuenta activaciones de regla (D1); la consola muestra las 7 reglas aunque valgan 0 (D2); solo las 7 reglas del contexto invalidan — `ticket_id`/`date`/`status` fuera de formato no, y sin sección de warnings (D3); score presente no entero 1–5 → "fuera de rango", score válido en OPEN/DISCARDED permitido pero fuera del índice (D4); `strip()` + valores exactos, `agent_id` `^AGT-\d{2}$`, email = no vacío y con `@` (D5); `results.csv` en formato `metric,value` sin datos de registros (D6); tests solo con `unittest` (D7); núcleo en `packages/incident-analyzer/`, CLI fina en `scripts/analyze.py` (D8); el documento de contexto se queda en `docs/` (D9).

**Archivos añadidos:** `packages/incident-analyzer/` (`pyproject.toml`, `README.md`, `incident_analyzer/{__init__,schema,reader,validation,metrics,analyze,report,export}.py`, `tests/` con 8 módulos de test + `fixtures/incidents-synthetic.csv`); `scripts/analyze.py`.
**Archivos modificados:** `.gitignore` (Python + `data/raw/incidents/` + `results.csv`); `AGENTS.md` (§4: comando de validación del subproyecto); `memory-bank/{progress,techContext,projectbrief}.md`. Se versiona también `docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md` (fuente funcional, sin PII).
**Sin cambios:** `services/` (no se creó), `uis/*`, `src/`. Ninguna dependencia añadida.

**Validación ejecutada:** `python -m unittest discover -s packages/incident-analyzer/tests -t packages/incident-analyzer` → 99 tests, 92 OK + 7 skipped (el test de aceptación `tests/test_acceptance.py`, marcado "PENDING" porque falta el dataset real). CLI ejecutada contra el fixture en modo interactivo (`y` → `results.csv`), `--export`, `--no-export` y con consola cp1252 (variante ASCII). **Los números 100/96/4 del contexto NO están verificados contra datos reales**: solo se comprobó, con un CSV simulado fuera del repo, que el test de aceptación y la aritmética del documento (media 215/56 = 3.84, porcentajes) son coherentes.

**Pendiente:**
- Obtener `incidents-nexova.csv`, colocarlo en `data/raw/incidents/` (ignorado por git) y ejecutar el test de aceptación.
- Criterios derivados de D4/D5 que API y frontend deben heredar sin reimplementar (reutilizando `incident_analyzer`): `+4`/`4.0` → score fuera de rango; `closed` en minúsculas no es `CLOSED` (fila válida, sin regla 6); un status desconocido deja el desglose por estado por debajo del total de válidos.
- ~~Fases 2–4 no iniciadas~~ — corregido: la Fase 2 se implementó el 2026-09-23 y la Fase 3 también (ver entradas de arriba); la Fase 4 sigue sin iniciar.

---

## 2026-09-20 — Propuesta de arquitectura del backend (`docs/ARCHITECTURE_PROPOSAL.md`)

**Estado: hecho (documento redactado y revisado) — pendiente de aprobación del CTO (Sergio Molina).**

Contexto: el CTO pidió una propuesta razonada de arquitectura para el primer backend propio de Nexova **antes** de implementarlo. Entregable exclusivamente documental.

**Archivos añadidos:** `docs/ARCHITECTURE_PROPOSAL.md` (patrón arquitectónico, dominios, estructura de carpetas, capas, routers, versionado, frontend/backend, CORS, persistencia, configuración, testing, riesgos, decisiones propuestas vs pendientes; referencias a documentación oficial de FastAPI, Next.js y MDN).
**Archivos modificados:** `memory-bank/progress.md` (esta entrada) y `memory-bank/techContext.md` (una nota de referencia bajo la decisión "`/services` no se crea", que sigue vigente).
**Sin cambios:** ningún archivo de implementación; `services/api/` **no** se creó; ninguna dependencia añadida; FastAPI **no** instalado; `uis/*` y `src/` intactos. **Sin impacto técnico.**

**Qué contiene la propuesta (resumen, no decisiones aprobadas):** un único servicio FastAPI en `services/api/` como monolito modular por dominios con capas internas (router → service → domain → repository); módulos MVP `candidates`, `vacancies`, `pipeline` (con notas) y `matching` como capacidad interna; versionado `/api/v1`; CORS con orígenes explícitos por entorno; PostgreSQL como motor recomendado; los 97 tests de `src/` como especificación del módulo `matching`. Todo lo anterior es **[PROPUESTA]** hasta que el CTO lo apruebe; las decisiones abiertas (autenticación, ORM, hosting, vocabulario de etapas del pipeline, exposición HTTP de `matching`, revisión de privacidad, integración del website estático) están listadas en la §19 del documento y **no** deben tratarse como resueltas.

**Validación ejecutada:** `docs/` no tiene comando de validación en la tabla de `AGENTS.md` §4 (cambio solo documental). Se verificó manualmente: (a) que todas las rutas del repositorio citadas en el documento y en `memory-bank/` existen; (b) `git status --short` / `git diff --stat` muestran únicamente los archivos listados arriba; (c) fidelidad al contexto: todos los datos de Nexova citados proceden de `contexts/CONTEXT.md` / `memory-bank/projectbrief.md`.

**Siguiente paso si se aprueba:** redactar el contrato de los dominios propuestos (`candidates` y `vacancies` primero) antes de implementarlos, añadiendo su comando de validación a la tabla de `AGENTS.md` §4 en el mismo cambio. *(Corrección 2026-09-23: esta entrada decía "redactar `services/api/SPECS.md`"; ese archivo ya existe y pertenece a la API del procesador de incidentes de Nexova. Si la propuesta se aprueba, habrá que decidir si sus dominios se añaden a ese mismo servicio y documento o van a uno nuevo.)* Ver "Próximos pasos conocidos" abajo.

---

## 2026-09-14 — Monorepo AI Setup: memory-bank, AGENTS.md, .agents/, uis/backoffice

**Estado: hecho.**

Contexto: el tech lead detectó que el repo no tenía contexto persistente para agentes. Se añadió banco de memoria (`memory-bank/`), flujo de entrega obligatorio (`AGENTS.md`), reglas y skill (`.agents/`), y un scaffold real (no solo placeholder) para `uis/backoffice`.

**Archivos añadidos:** `memory-bank/{projectbrief,techContext,progress}.md`; `AGENTS.md` (raíz); `.agents/rules/{monorepo-structure,nexova-context,app-specific-overrides}.md`; `.agents/skills/memory-bank-sync/SKILL.md`; `uis/backoffice/` completo (Next.js 16 + React 19 + TS, `lib/company.ts` con datos reales de Nexova, `app/layout.tsx`, `app/page.tsx`, `app/globals.css`, config estándar, `README.md`, `CLAUDE.md`).
**Archivos modificados:** `uis/README.md` y `uis/README.es.md` (catálogo de apps existentes, incluyendo `backoffice`).
**Sin cambios:** `uis/website/` (cero diff, confirmado); `/services` (no se creó, decisión documentada en `techContext.md`); ninguna rama existente tocada.

**Validación ejecutada:** `npm install`, `npx tsc --noEmit` (limpio), `npm run lint` (limpio), `npm run build` (compila y genera `/` estático) y `npm run dev` + verificación visual en el navegador — la ficha de `NEXOVA_COMPANY` (fundación 2011, CEO Laura Mendoza, sede Valencia + oficina Miami, 120 empleados, ~8.000.000 US$, tres líneas de negocio) se renderiza correctamente, todas dentro de `uis/backoffice/`.

**Hallazgo relevante durante la implementación:** `contexts/` está en `.gitignore` (raíz, línea 8) — nunca ha estado en git (`git ls-files contexts/` vacío). No viaja con el repositorio; solo existe en checkouts locales que ya la tenían. Se ajustó toda la documentación nueva para que `memory-bank/projectbrief.md` sea la referencia de negocio válida para quien clone el repo sin esa carpeta, y para que `contexts/CONTEXT.md` se cite como fuente ampliada "si está disponible localmente", nunca como algo garantizado.

**Desviación respecto a la rama planeada inicialmente:** el plan original (antes de corrección) proponía ramificar desde `feature/talent-pipeline-tracker` y abrir el PR contra esa misma rama, asumiendo que `main` no tenía Hitos 2/3. La inspección real mostró que el `main` **local** estaba desactualizado: `origin/main` ya tenía Hitos 2 y 3 mergeados (PRs #1, #2, #3). Corregido a petición del tech lead: rama `feature/agent-memory-bank` creada desde `origin/main`, PR con base `main` — sin tocar ninguna rama existente.

---

## Hito 3 — Talent Pipeline Tracker (`uis/talent-pipeline-tracker/`)

**Estado: hecho, mergeado a `main`** (PR #2 `Inicializar proyecto...`, PR #3 `feat: completar Talent Pipeline Tracker`).

Panel interno de gestión de candidaturas para Operaciones de Selección (Javier Almeida) / encargo urgente de Elena Vargas (L&D), con copia a Sergio Molina (CTO). Next.js 16 + React 19 + TS estricto, consume directo la API mock externa (`playground.4geeks.com/tracker/api/v1`, CORS verificado, sin proxy). Cinco incógnitas de contrato (`SPECS.md` §0, V-1 a V-5) resueltas empíricamente antes de implementar. Fuera de alcance deliberado: eliminar candidaturas (endpoint existe en la API pero no se expone en la UI).

## Hito 2 — Modelos de dominio y scoring (`src/`)

**Estado: hecho, mergeado a `main`** (PR #1 `feature/domain-models`).

Utilidades TypeScript para el motor de scoring de candidatos y matching de vacantes de Javier Almeida (Operaciones de Selección): `Candidate`, `Vacancy`, `SelectionProcess`, funciones de filtrado/búsqueda/scoring/validación. 97 tests con el runner nativo de Node (`node:test`), sin dependencias de terceros. `npm run check` = typecheck + tests.

## Hito 1 — Sitio web público (`uis/website/`)

**Estado: hecho, desplegado en Netlify.**

Landing corporativa + formulario de registro de talento para Carmen Ruiz (Marketing y Comunicación). HTML estático + Tailwind CSS v4 (Play CDN), Schema.org `Organization` JSON-LD, accesible (skip link, foco visible).

## Hito 0 — Elección de empresa

**Estado: hecho.**

Empresa elegida: **Nexova**. Justificación en `contexts/COMPANY-CHOICE.md` (local, no versionado — ver nota sobre `contexts/` en `techContext.md`); resumen de por qué en `memory-bank/projectbrief.md`.

---

## Decisiones y problemas conocidos

- ~~**`README.md` raíz desactualizado**~~ — resuelto el 2026-09-27: el `README.md` raíz ahora es el briefing de Nexova (ver entrada de arriba).
- **`main` local puede desactualizarse silenciosamente:** al iniciar este cambio, el `main` local estaba 7 commits detrás de `origin/main` (incluía Hitos 2 y 3, ya mergeados vía PR). Cualquier agente debe `git fetch` antes de asumir en qué estado está `main`.
- **`/services` ya no está vacío (2026-09-23):** contiene `services/api/`, la API del procesador de incidentes, creada por decisión del tech lead con contrato propio (`services/api/SPECS.md`). La decisión "`/services` no se crea" está marcada como superada en `techContext.md`. `docs/ARCHITECTURE_PROPOSAL.md` (backend general de Nexova: candidatos, vacantes, pipeline…) **sigue pendiente de aprobación del CTO**; `services/api/` no la adopta (p. ej. no usa `/api/v1`).
- **AUTH-03, auditoría de seguridad (2026-10-06):**
  - **H-1 corregido:** un usuario que no es admin ya no cambia `password` con `PUT /users/{id}`; solo puede hacerlo con `POST /auth/change-password`.
  - **Riesgo residual aceptado (SPECS §27):** un admin sigue pudiendo fijar contraseñas con `PUT /users/{id}`, también la suya, sin la contraseña actual. Ese cambio no invalida enlaces de reset pendientes ni se audita.
  - **No bloqueantes y sin corregir:**
    - M-1: no se cierran las sesiones al cambiar o restablecer la contraseña;
    - M-2: diferencia de tiempo en `forgot-password` según exista el email;
    - M-3: escrituras sin rate limiting en `auth.json`;
    - L-1: bcrypt antes de validar el token;
    - L-2: `PASSWORD_RESET_URL` admite `http://`;
    - L-3: el token aparece en la URL de la primera carga;
    - ~~L-4: `http.client.HTTPException` no se captura en el sender~~ — corregido el 2026-10-10 (A1 de la auditoría de gestión de errores, rama `feature/error-handling-audit`);
    - L-5: retención de las IP de la auditoría;
    - L-6: aviso de éxito oculto si hay otra sesión abierta.
- **Deuda pendiente — `LastResultStore` global al proceso, no por usuario (registrada el 2026-10-05, sin corregir):** `services/api` guarda en memoria un único "último análisis" de incidentes para todo el proceso (`services/api/SPECS.md` §6, D-API-5). Desde AUTH-01/AUTH-02 hay varios usuarios autenticados, así que un usuario puede exportar el último resultado generado por otro. Hoy el resultado solo contiene métricas agregadas (sin filas ni emails) y el frontend descarta una exportación cuyo `X-Analysis-Id` no coincide con el análisis que muestra, pero la API no lo impide. **No se corrige ahora:** es una decisión de arquitectura pendiente del tech lead, a revisar antes de llevar el módulo de incidentes a un uso multiusuario real o a la Fase 4.

- **Almacenamiento TinyDB no disponible o corrupto → 503 `storage_unavailable` (2026-10-10, A2):** antes era un 500 genérico. El caso más grave: un `auth.json` corrupto tumbaba el login y todas las rutas protegidas. Sigue sin haber escritura atómica: TinyDB reescribe el archivo entero y un corte a mitad lo deja corrupto. Ahora eso da 503 y un registro claro, pero recuperarse exige restaurar una copia o borrar el archivo (README de `services/api`). El seed del gestor, `uv run seed` y `create-admin` lo tratan desde el 2026-10-10 (S1–S3): mensaje en stderr y código de salida, sin traceback.
- **Errores capturados por los límites de error de Next (2026-10-10, por diseño):** React registra en la consola del navegador, con su mensaje y su traza, los errores que capturan `app/error.tsx` y `app/global-error.tsx` (backoffice y tracker). El código propio no los registra ni los muestra. Por eso ningún error lanzado en el código de producción puede llevar datos de la API o del usuario en su mensaje.
- **Riesgo de duplicación en `IncidentRepository.seed` (detectado el 2026-10-10, sin corregir):**
  - **Causa:** `services/api/app/modules/incident_manager/repository.py` (`seed`) hace dos escrituras no atómicas en `incidents.json`: primero `incidents_table.insert_multiple` y después `keys_table.insert_multiple` (`seed_keys`).
  - **Consecuencia:** si la segunda falla (disco lleno, permisos, el proceso muere a mitad), quedan incidencias sin su clave de origen. La siguiente ejecución del seed las vuelve a insertar, rompiendo la idempotencia. Si el fallo es de E/S, desde A2 el seed lo comunica (código 2), pero no deshace la primera escritura.
  - **Alcance:** es un problema de consistencia de datos, no de gestión de errores, así que quedó fuera de la auditoría.
  - **Arreglo posible, sin decidir:** una única escritura con las dos tablas, o reconciliar las incidencias huérfanas antes de insertar.
- **Gestor centralizado de incidencias — límites conocidos (2026-10-07, sin corregir):**
  - aceptación solo con el fixture sintético (el CSV real no está en el repo);
  - con un filtro activo, una incidencia que cambia de estado sigue en el listado hasta la siguiente carga;
  - el `seed` y la API no deben escribir a la vez en `incidents.json` (mismo criterio que D-SUP-10).
  - `/suppliers` e `/incidents` tienen el mismo patrón que causó el scroll horizontal en móvil de `/incident-manager` (elementos `sr-only` dentro de un `overflow-x-auto` sin `relative`): sin medir ni corregir; figuran como excepciones pendientes en `tests/production-source.test.mjs`.
  - Detalle en `docs/centralized-incident-manager-review.md`.

## Próximos pasos conocidos (no implementados aquí)

- **Auditoría de gestión de errores (2026-10-09):**
  - Hecha y comiteada en `feature/error-handling-audit`: `24f0e0d`, `a6f3722`, `2454dcd`, `dc91918`, `899ce1e` y el cierre del memory-bank (entradas del 2026-10-10).
  - ~~Pendiente: push y PR, que hace el usuario.~~ Integrada en `main` con la PR #18 (merge `843ae26`).
  - No se hace, con su motivo en la entrada de cierre:
    - B5: no hay contacto de soporte definido;
    - T5: se acerca más a un refactor;
    - el `BrokenPipeError` de `analyze.py`: sin test fiable en Windows;
    - el riesgo de duplicación del seed: es consistencia de datos.
- **Inventario (Hito 5):**
  - API integrada en `main` con la PR #21 (merge `8e5448e`, 2026-10-19); guía en `docs/inventory-review.md`.
  - Frontend (`uis/backoffice` → `/inventory/*`) integrado en `main` con la PR #22 (merge `410da71`, 2026-10-21); guía en `docs/inventory-frontend-review.md`. La demo de Supabase está en el neto del seed (restaurada el 2026-10-21).
  - Pendientes: la revisión por el tech lead o la CTO de D1–D11 y de las decisiones de F2–F4 de la API (`services/api/SPECS.md` §35) y de D1–D10 y sus ajustes del frontend (`docs/inventory-frontend-review.md`, «Decisiones y ajustes»); y lo que recogen las secciones «Lo que no está verificado» de `docs/inventory-review.md` y de `docs/inventory-frontend-review.md`.
- **Gestor centralizado de incidencias:** hecho en F1–F6 en `feature/centralized-incident-manager` (commits `164a183`, `959a65b`, `ef040f5`, `d7ce215`, `7ce4101`, `ca0bf00` y el arreglo móvil `ee944ae`). Integrado en `main` con la PR #17 (merge `6dfa013`, 2026-10-08). Guía de revisión: `docs/centralized-incident-manager-review.md`. Pendientes: la revisión de P4-1…P4-13 (decisiones del usuario) por el tech lead o la CTO, la aceptación con el CSV real y la verificación visual en móvil y con lector de pantalla.
- **Backend general de Nexova:** `docs/ARCHITECTURE_PROPOSAL.md` está pendiente de revisión por el CTO. Si se aprueba, sus dominios (candidatos, vacantes, pipeline, matching) tendrán que decidir cómo convivir con el `services/api/` ya existente del procesador de incidentes (mismo servicio o no, prefijo `/api/v1` o no). Nada de eso se ha iniciado.
- **Procesador de incidentes:** Fases 1, 2 y 3 (`/incidents` en `uis/backoffice`) hechas e integradas en `main` (PR #6). Existe un fixture sintético de aceptación que reproduce las cifras del contexto (entrada 2026-09-27, PR #7). Pendientes: el test de aceptación con el CSV real (las cifras 100/96/4 no están verificadas con datos reales) y la Fase 4 (integración). Antes de la Fase 4 o de un uso multiusuario real, revisar la deuda de `LastResultStore` (ver "Decisiones y problemas conocidos").
- `uis/backoffice` es un punto de entrada — tiene, según «Alcance actual» de `uis/backoffice/CLAUDE.md`, la vista de entrada (`/`), `/incidents`, `/suppliers`, `/incident-manager` (PR #17), `/inventory/*` (PR #22) y el reporte técnico `/telemetry`, todas protegidas por la autenticación (AUTH-02, con las vistas de contraseña de AUTH-03); el resto de capacidades (portal de RRHH, ventas, dirección ejecutiva) requieren su propio contexto de hito antes de implementarse.
- **Directorio de proveedores:** hecho e integrado en `main` con el PR #9 (entrada 2026-09-29). Migración futura de TinyDB a Postgres cuando exista el ORM (decisión del tech lead) — `User`/`Profile` de AUTH-01 **no** migran: se quedan en TinyDB y Postgres solo guardará `user_uuid`.
- **AUTH-01:** hecho e integrado en `main` con el PR #10 (entrada 2026-09-30). Su siguiente fase (que el frontend envíe el token y `PUT` en CORS) la cubrió AUTH-02.
- **AUTH-03:** implementado en `feature/password-reset` (entradas 2026-10-05 y 2026-10-06), validado de extremo a extremo con email real y con H-1 de la auditoría corregido. Commits `cb9d0d5` y `2a1926a`, integrados en `main` con la PR #16 (merge `677e735`, 2026-10-07). La guía para revisarlo está en `docs/auth-password-reset.md`. El merge no aprueba las propuestas P3-1…P3-6 ni decide sobre M-1, M-2 y M-3, que siguen pendientes.
- **AUTH-02:** hecho e integrado en `main` con la PR #13 (merge `a4b6369`, entrada 2026-10-02 / 2026-10-05). Pendientes: revisión de las propuestas P-1…P-7 (`docs/auth-frontend.md` §3.3), registro desde la UI del tracker y refresh tokens (fuera de alcance). Los 4 errores de lint `react-hooks/set-state-in-effect` del tracker son anteriores a AUTH-02.
