# Carpeta `data/pipelines`

Esta carpeta agrupa **todos los pipelines de datos del monorepo** relacionados con la compañía: procesos de ingesta, ETL/ELT, limpieza, transformación y carga hacia sistemas analíticos o de producción.

Cada subcarpeta o archivo dentro de `data/pipelines/` debe representar **un pipeline o conjunto de jobs** (por ejemplo `sales-etl`, `telemetry-stream`, `customer-segmentation`) e incluir la configuración necesaria (scripts, orquestación, conectores, esquemas, etc.).

- **Propósito principal**: unificar en un único lugar la lógica de movimiento y transformación de datos que soporta las aplicaciones y analíticas de la compañía.
- **Recomendación**: documenta aquí los pipelines que vayas añadiendo, describiendo su objetivo, orígenes/destinos de datos, dependencias y cómo ejecutarlos en desarrollo, pruebas y producción.

## Pipeline de desempeño de negocio (`pipeline.py`)

«Reporte Semanal de Desempeño por Oficina y Programa»: un flow de Prefect 3 que consolida, por semana, oficina y programa, los 4 KPI del BRIEFING en `reporting.weekly_office_program_performance` y deja cada corrida en `reporting.pipeline_runs`. Diseño: [`PIPELINE_DESIGN.md`](./PIPELINE_DESIGN.md) (frecuencia y ejecución en §4.5); decisiones: [`docs/reporting/implementation-analysis.md`](../../docs/reporting/implementation-analysis.md); verificación: [`docs/reporting/implementation-review.md`](../../docs/reporting/implementation-review.md).

| Archivo | Qué es |
|---|---|
| `pipeline.py` | El flow, sus 4 subflows y sus tasks, el backfill y el script |
| `business_performance/` | Soporte: configuración, SQL, migración, worker (`serve.py`), block (`secret.py`), consultas de solo lectura (`readonly.py`: `SET TRANSACTION READ ONLY` + `ROLLBACK`, para las fotos de la demo) y disparo manual (`trigger.py`, librería estándar, el único que importa la API) |
| `pyproject.toml`, `uv.lock`, `requirements.txt`, `requirements-dev.txt` | El entorno propio, con Prefect (`>=3.9.2,<3.10`): la API no lo instala. `requirements-dev.txt` (con hashes) solo lleva pytest, y no entra en la imagen |
| `tests/` | Los tests (`prefect_test_harness`; la integración con Postgres, solo con `PIPELINE_TEST_DATABASE_URL` local) |

**Entorno** (una vez, desde `data/pipelines`; sin `uv sync`):

```bash
uv venv .venv --python 3.14
uv pip install --python .venv --require-hashes -r requirements.txt
```

Tras cambiar una dependencia: `uv lock` y `uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt`.

**Ejecutar**, desde la raíz:

| | Windows (PowerShell) | Linux/macOS |
|---|---|---|
| Migración (una vez por base; antes, `--dry-run`) | `cd data\pipelines; .\.venv\Scripts\python -m business_performance.migrate` | `cd data/pipelines && .venv/bin/python -m business_performance.migrate` |
| La última semana cerrada | `data\pipelines\.venv\Scripts\python data\pipelines\pipeline.py` | `data/pipelines/.venv/bin/python data/pipelines/pipeline.py` |
| Una semana concreta | `… pipeline.py --week-start 2026-11-02` | ídem |
| Backfill | `… pipeline.py --from 2026-11-02 [--to 2026-11-09]` | ídem |
| Tests | `data\pipelines\.venv\Scripts\python -m unittest discover -s data/pipelines/tests -t data/pipelines` | `data/pipelines/.venv/bin/python -m unittest discover -s data/pipelines/tests -t data/pipelines` |


**Programación (cambio DEV-53, 2026-11-16).** El pipeline ya **no** tiene cron en Prefect: el deployment `weekly` (lunes 06:00 `Europe/Madrid`) se quitó de `business_performance/serve.py` y el worker solo sirve `manual` (`POST /reporting/pipeline-runs`). La programación pasó al job nocturno `scripts/nightly_export.py` (perfil `nightly` de Compose, `0 2 * * *` UTC), que lanza `python data/pipelines/pipeline.py --week-start <lunes>` cada noche y es el único disparador programado. Motivo: recalcula la misma semana con datos más frescos, cuando el perfil `nightly` esté activo, mantiene al día la franja de frescura de `/reporting` sin el perfil `pipelines` (hoy los dos perfiles están apagados) y evita dos disparadores del mismo cálculo. Detalle: [`docs/telemetry/nightly-export-analysis.md`](../../docs/telemetry/nightly-export-analysis.md).

- **Qué base:** `DATABASE_URL` de la terminal (`$env:DATABASE_URL = "postgresql://…"` / `export DATABASE_URL=…`) o, si falta, solo esa clave del `.env` de la raíz (**la demo**). La primera línea dice de dónde salió y el host; nunca la URL.
- **Guarda:** la migración se niega con una base que no es local salvo con `--allow-demo` (solo con la confirmación del usuario). La corrida no tiene guarda: solo escribe en `reporting` y es idempotente. Sin el esquema, sale con 2 y dice qué migración ejecutar.
- **Salida:** 0 completada; 1 alguna corrida falló; 2 configuración, argumentos o esquema ausente.
- **Qué deja:** sin servidor, Prefect arranca uno temporal con su estado en `~/.prefect` (fuera del repo); la caché de las tasks `compute_*` va a `data/raw/business_performance/` y los snapshots a `data/eval/business_performance/` (ignorados por git). La analítica de Prefect está desactivada (servidor y cliente).
- **Con Docker:** `docker compose --profile pipelines up -d` (servidor de Prefect en `http://localhost:4200` y worker); una vez, el block: `docker compose --profile pipelines exec -e DATABASE_URL pipeline-worker python -m business_performance.secret`. Contra la demo, solo con la confirmación del usuario.

**Subflows (Parte 3).** El flow `weekly_office_program_performance` llama a 4 subflows, con entradas y salidas explícitas, que también se pueden llamar solos desde Python con el Python del entorno de `data/pipelines` (o la imagen `nexova-pipeline`), nunca con el de `services/api`:

| Subflow | Firma | ¿Necesita base? |
|---|---|---|
| `extract_telemetry_events` | `(week_from, week_to) -> ExtractionResult` | Sí (o un repositorio en memoria en los tests) |
| `transform_weekly_kpis` | `(events: EventBatch, quality, week_from, week_to) -> TransformResult` | No: solo Prefect |
| `load_weekly_office_program_performance` | `(result, week_from, week_to, run_id) -> LoadOutcome` | Sí, y un `run_id` que exista en `reporting.pipeline_runs` |
| `snapshot_weekly_performance` (opcional) | `(output_dir, run_id, week_from, week_to, result, outcome) -> str` | No: solo disco |

```python
# Desde data/pipelines. La transformación no necesita base de datos:
import pipeline
from weekly_performance import QualityCounts
result = pipeline.transform_weekly_kpis(pipeline.EventBatch(events), QualityCounts(), week_from, week_to)
```

Los eventos van dentro de un `EventBatch` para que Prefect no guarde sus `event_id` ni `order_id` ni choque con su tope de 512 KiB de parámetros (`PIPELINE_DESIGN.md` §4.3); el límite de volumen conocido, en §4.6.

**Tests de las tasks por KPI** (`tests/pipelines/test_pipeline.py`, en la raíz del monorepo): llaman a las tasks con `.fn`, sin servidor de Prefect, sin base de datos y con datos ficticios con la forma de `telemetry_events`. Hace falta pytest, una dependencia **solo de desarrollo** (`requirements-dev.txt`, con hashes; el grupo `dev` de `pyproject.toml`). Siempre con el Python del entorno de `data/pipelines`, desde la raíz:

| | Comando |
|---|---|
| Instalar pytest en el venv (sin `uv sync`) | `uv pip install --python data/pipelines/.venv --require-hashes -r data/pipelines/requirements-dev.txt` |
| Tests, en el venv (Windows) | `data\pipelines\.venv\Scripts\python -m pytest tests/pipelines/test_pipeline.py` |
| Tests, en el venv (Linux/macOS) | `data/pipelines/.venv/bin/python -m pytest tests/pipelines/test_pipeline.py` |
| Tests, en la imagen (sin `.env`: solo `data/`, `packages/` y `tests/`), PowerShell | `docker run --rm -v "${PWD}/data:/repo/data" -v "${PWD}/packages:/repo/packages" -v "${PWD}/tests:/repo/tests" -w /repo nexova-pipeline:dev sh -c "uv pip install --system --no-cache --require-hashes -q -r data/pipelines/requirements-dev.txt && python -m pytest tests/pipelines/test_pipeline.py"` |

La suite `unittest` de `data/pipelines` se ejecuta con el Python del entorno (en la imagen necesitaría montar también `docs/` y `docker-compose.yml`, que algunos de sus tests leen). En Git Bash, `MSYS_NO_PATHCONV=1` delante y `$(pwd -W)` en lugar de `${PWD}`. Sin `__init__.py` en `tests/` ni en `tests/pipelines/`: con él chocaría con `data/pipelines/tests`. Tras cambiar la dependencia de desarrollo: `uv lock` y `uv export --frozen --only-group dev --no-emit-project --format requirements-txt -o requirements-dev.txt`.

Tras un merge que cambie `data/pipelines` o `data/process`, hay que **reconstruir la imagen** `nexova-pipeline` (el worker monta el código del host, pero la imagen lleva una copia que usan los `docker run` de arriba y el arranque sin montajes): `docker compose --profile pipelines build`, que solo construye la imagen y **no arranca nada**. **Arrancar el perfil `pipelines` contra la demo es una decisión aparte** (con `up` arrancaría Prefect y el worker con el cron activo): ese perfil sigue apagado a propósito, y solo se arranca con la confirmación del usuario.

## Recepción de RFPs (Hito 9): `rfp_intake/`

El grafo LangGraph que analiza una solicitud de propuesta: PDF → Markdown, clasificador, metadatos, legibilidad, orquestador, un agente por departamento en paralelo y sintetizador. Guarda el resultado en PostgreSQL con el handoff de la Parte 2. Diseño en [`docs/rfp/design.es.md`](../../docs/rfp/design.es.md).

- **Quién lo ejecuta:** el worker de la cola (`task_queue.rfp_intake`), nunca la API. No es un flow de Prefect ni comparte nada con el grafo de `services/agent`. Del RAG usa solo el cliente del modelo (`knowledge_index.llm_client`).
- **Configuración:** `DATABASE_URL`, `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL` y `GENERATION_MODEL`. Tras cambiar el código, `docker compose restart worker`.
- **Mantenimiento:** `scripts/rfp_tickets.py` (listar, ver el trace, reprocesar y recuperar).
- **Tests:** `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_agents.py tests/pipelines/test_rfp_graph.py tests/pipelines/test_rfp_runner.py -W error` (Windows; `services/api/.venv/bin/python …` en Linux/macOS): sin red, modelo ni base externa.

## Base de conocimiento de ventas (Hito 7, RAG): `knowledge_index.py`

Indexa los cuatro documentos de [`docs/company-knowledge-base/`](../../docs/company-knowledge-base/) en la colección `nexova_knowledge` de Qdrant. No es un flow de Prefect ni corre en la imagen `nexova-pipeline` (está excluido en `data/.dockerignore`): necesita `openai` y `qdrant-client`, que solo tiene el venv de `services/api`. Diseño y decisiones en [`docs/rag/analysis.md`](../../docs/rag/analysis.md) (§4 B, C y F).

- **`embed(text)`:** vector con `EMBEDDING_MODEL` por el endpoint compatible con OpenAI (`LLM_BASE_URL`, `LLM_API_KEY`). Falla si falta una variable o si `EMBEDDING_MODEL` y `GENERATION_MODEL` coinciden; los errores del proveedor se propagan. La API lo usa a través de `knowledge_rag.query()` y recibe este archivo como `/pipelines/knowledge_index.py`.
- **`setup()`:** lee el corpus, lo parte con [`data/process/knowledge_chunking.py`](../process/knowledge_chunking.py), calcula un embedding por chunk (`section` + texto) **antes** de tocar Qdrant y recrea la colección (coseno, con la dimensión de los vectores reales: hoy 1024). Payload: `company`, `source_document`, `section`, `language`, `chunk_index` y `text`. IDs `uuid5` de `source_document:chunk_index`: dos ejecuciones escriben los mismos 13 puntos.
- **Cuándo ejecutarlo:** tras cambiar el corpus, el chunking o `EMBEDDING_MODEL`, y la primera vez en una máquina nueva (el volumen `qdrant-data` guarda la colección). Desde `services/api`, con Qdrant en marcha (`docker compose up -d qdrant`), en PowerShell:

  ```powershell
  $env:QDRANT_URL = "http://127.0.0.1:6333"
  uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
  ```

  `uv run --env-file` carga el `.env` de la raíz en el proceso sin imprimirlo y la `QDRANT_URL` de la terminal gana a la del archivo. Imprime los chunks por documento y el total; sale con 2 si falta configuración y con 1 si falla el proveedor o Qdrant (sin traza ni secretos).
- **Tests:** [`tests/pipelines/test_rag.py`](../../tests/pipelines/test_rag.py), sin red, Qdrant ni LLM, con el venv de `services/api`: `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rag.py` (Windows) o `services/api/.venv/bin/python -m pytest tests/pipelines/test_rag.py`. Con otro entorno, `conftest.py` no lo recoge y lo dice en la cabecera.

### Consulta: `knowledge_rag.py`

- **`retrieve(query, *, k=RAG_TOP_K, min_score=RAG_MIN_SCORE)`:** `embed()` de la pregunta y `query_points` (la API vigente de qdrant-client) sobre `nexova_knowledge`, filtrando `company = nexova`. Devuelve dicts (payload + `score`) de mayor a menor score, descarta los que no llegan a `min_score` y puede devolver menos de `k` o ninguno. `RAG_TOP_K` (5 por defecto) y `RAG_MIN_SCORE` (0.25 por defecto, calibrado en la Fase 5: [`data/eval/rag/evaluation_report.es.md`](../eval/rag/evaluation_report.es.md)) se leen al importar `knowledge_rag`: un valor inválido falla ahí (en la API, que lo importa en la primera consulta, es un 503 `knowledge_not_configured`).
- **`generate_answer(question, context)`:** la única llamada a `GENERATION_MODEL`, con temperatura **0.1** fija y hasta 900 tokens. El prompt de sistema lleva las reglas del BRIEFING (§1, §4 y §6): voz de vendedor, solo el contexto, cada cifra con su caso (sin combinar cifras de fragmentos distintos), ningún descuento sobre el 22 %, plazos como promedios, transparencia con la competencia, texto plano y «Fuentes:» al final con las etiquetas `source_document › section` (un título de más de 12 palabras se acorta en la cita a sus 8 primeras + «…»: hoy, los dos párrafos del SLA). Con el contexto vacío también se llama al modelo, en modo «sin información». Una respuesta vacía o cortada es `GenerationError`.
- **`query(question)`:** `retrieve()` + `generate_answer()`. Registra en el logger `nexova.knowledge` el número de chunks y, por cada uno, su score y su cita; nunca el texto de la pregunta ni el de los chunks. Los errores del proveedor o de Qdrant se propagan; `failure_reason(error)` los clasifica por tipo (`config`, `rate_limited`, `timeout`, `unavailable`, `generation`) para el 503 de `POST /knowledge/query` (`services/api/SPECS.md` Parte K).
- **Tiempos y reintentos (Fase 6):** cada llamada tiene su límite (conexión 2 s, embedding 4 s, Qdrant 3 s, generación 12 s; peor caso ≈ 23 s) y el cliente **no reintenta**: el gateway responde 429 con `Retry-After: 60` tras unas 40 llamadas seguidas y el SDK esperaría ese minuto. Los scripts por lotes (`knowledge_index.py`, la prueba manual de abajo y `knowledge_eval.py`) llaman a `use_batch_retries()` y sí reintentan (2), respetando ese `Retry-After`. Medición en [`docs/rag/analysis.md`](../../docs/rag/analysis.md) §7.
- **Prueba manual** desde `services/api`, con la colección indexada:

  ```powershell
  $env:QDRANT_URL = "http://127.0.0.1:6333"
  uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_rag.py "¿cuánto tarda una búsqueda?"
  ```

  Para probar otro modelo de generación sin tocar el `.env`, `$env:GENERATION_MODEL = "…"` en esa terminal (gana al del archivo).

### Evaluación: `knowledge_eval.py`

Recall@3 con y sin umbral, calibración de `RAG_MIN_SCORE` con preguntas del dominio, cercanas al dominio y fuera de dominio, y comprobaciones de comportamiento de `query()` (descuento → aprobación, sin información, faithfulness heurística) por modelo de generación. Subcomandos `retrieval`, `behaviour` y `compare`; comandos, archivos y cuándo repetirlo en [`data/eval/README.es.md`](../eval/README.es.md). Como los otros `knowledge_*.py`, no entra en la imagen `nexova-pipeline` (`data/.dockerignore`) ni en la de la API (que solo copia `knowledge_index.py` y `knowledge_rag.py`).

## Respuestas a RFP (Hito 9, Parte 2): `rfp_response/`

El grafo que escribe la sección de cada departamento a partir del handoff de `rfp_intake`, la evalúa con tres evaluadores en paralelo y la corrige hasta tres veces. Diseño en [`docs/rfp/response-design.es.md`](../../docs/rfp/response-design.es.md); revisión en [`docs/rfp/response-review.es.md`](../../docs/rfp/response-review.es.md).

- **Quién lo ejecuta:** el worker (`task_queue.rfp_response`), solo, al terminar el análisis. Del RAG usa `knowledge_rag.retrieve()`, y sigue sin él si falla.
- **Mantenimiento:** `scripts/rfp_tickets.py respond <ticket_id>` lo lanza sobre un ticket ya analizado o fallido; `show` enseña su trace y sus iteraciones.
- **Tests:** `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_evaluators.py tests/pipelines/test_rfp_generators.py tests/pipelines/test_rfp_response_graph.py tests/pipelines/test_rfp_response_runner.py -W error` (Windows).
