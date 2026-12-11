# Hito 7 — RAG y base de conocimiento: análisis (Fase 0)

> _English version: [analysis.md](./analysis.md)._

Rama `feature/rag-knowledge-base`, creada desde `main` en `b14fce5` (merge de la PR #42). Este documento es la Fase 0: qué se ha comprobado en el código y en las fuentes, qué se supone todavía, cómo se aplican las decisiones A–H del encargo y qué riesgos hay. Todavía no hay código. Las fases siguientes lo amplían cuando una decisión cambia (§7).

## 1. Fuentes leídas

| Fuente | Qué aporta |
|---|---|
| [`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md) (BRIEFING del hito, versionado en esta rama) | Audiencia (los SDRs y account managers de Marcos Ibáñez), voz de vendedor, los cuatro documentos fuente, la colección `nexova_knowledge`, el payload, los KPI (Recall@3 ≥ 80 %, faithfulness, descuentos) y las restricciones de negocio |
| `contexts/hito7/milestone-7-ticket.md` (local, ignorado por git; no se copia ni se enlaza) | Fases, firmas de `setup`/`embed`/`retrieve`/`query`/`generate_answer`, criterios de «Lo que evaluaremos» y formato de entrega |
| `AGENTS.md`, `memory-bank/{projectbrief,techContext,progress}.md`, `.agents/rules/*.md`, skill `memory-bank-sync` | Flujo antes de commit, convención de carpetas, regla de no inventar datos |
| `services/README.md`, `uis/README.md`, `docs/README.md`, `data/process/README.es.md`, `data/eval/README.es.md` | Qué va en cada carpeta |
| `services/api/{main.py,pyproject.toml,SPECS.md,TESTING.md}`, `services/api/tests/{__init__,test_architecture,test_reporting_architecture,test_requirements_lock}.py` | Cómo se registran los routers, las reglas que vigilan los tests de arquitectura y cómo llega `business_performance/trigger.py` a la API |
| `docker-compose.yml`, `services/Dockerfile`, `services/.dockerignore`, `data/Dockerfile`, `data/.dockerignore`, `.env.example` | Contextos de build, listas blancas de variables y montajes |
| `tests/pipelines/conftest.py` | Cómo se reparte la carpeta entre entornos y qué rutas mete en `sys.path` |
| `uis/backoffice/CLAUDE.md` | Alcance autorizado del backoffice, capas, errores y Docker |
| Repositorio del syllabus (`4GeeksAcademy/ai-engineering-syllabus`, `content/contexts/00-general-contexts/nexova/`, commit `48e21bb4c45a4101abb09cff8e6e0ad941c87847`, solo lectura con `gh api`) | Existencia, tamaño y estructura real de los cuatro documentos fuente (se copian en la Fase 1) |

## 2. Verificado frente a supuesto

| Afirmación | Estado | Evidencia |
|---|---|---|
| Los cuatro documentos `.es.md` del BRIEFING §2 existen en el syllabus | **Verificado** | `gh api …/contents/content/contexts/00-general-contexts/nexova`: `nexova-service-lines.es.md` (977 B), `nexova-pricing-model.es.md` (1145 B), `nexova-hiring-process-sla.es.md` (933 B), `nexova-objection-handling.es.md` (1279 B), más sus versiones `.en.md`, que el BRIEFING no pide |
| Último commit que toca la carpeta del syllabus | **Verificado** | `48e21bb4c45a4101abb09cff8e6e0ad941c87847` (2026-08-11). La Fase 1 vuelve a fijar el SHA al copiar |
| Dos `rag.py` chocarían en `tests/pipelines` | **Verificado** | `conftest.py:32-35` mete `packages/shared`, `data/process` y `data/pipelines` en `sys.path[0]`, en ese orden: un `import rag` siempre resolvería el de `data/pipelines`. De ahí `knowledge_chunking.py`, `knowledge_index.py` y `knowledge_rag.py` (decisión B) |
| La API recibe todas las variables del `.env` y `ui`, `worker` y `flower` solo una lista blanca | **Verificado** | `docker-compose.yml`: `api` usa `env_file: .env`; `ui`, `worker` y `flower` usan `environment:` explícito. Una variable nueva del `.env` llega a `api` y a ningún otro servicio sin tocar Compose |
| Los tests de la API fijan **exactamente** qué llega de `data/` a la imagen y a Compose | **Verificado** | `test_reporting_architecture.py:94-109`: igualdad exacta con la lista de `COPY --from=pipelines` y con el conjunto de líneas `./data/` del servicio `api`. Añadir los módulos del RAG obliga a cambiar esos dos tests a propósito (§4, C) |
| Solo `core/errors.py`, `core/timing.py` y `core/telemetry.py` de `app/` pueden registrar en el log | **Verificado** | `test_architecture.py:112-120` (`test_only_core_errors_and_timing_modules_log`) |
| `app/` no puede contener `print`, `round`, `re`, `csv`, el literal `"@"` ni literales con `\d` | **Verificado** | `test_architecture.py:28-29, 68-98` |
| Cada subpaquete de `app/` aparece en `[tool.setuptools] packages` | **Verificado** | `services/api/pyproject.toml`; `app.modules.knowledge` hay que añadirlo |
| Los tests de la API ven `data/pipelines` en el host | **Verificado** | `services/api/tests/__init__.py:8-11`; `data/process` no hace falta: la API no importa `knowledge_chunking` (§4, C) |
| `qdrant-client` y `openai` tienen wheels para Python 3.14 | **Verificado** | `uv pip compile --python-version 3.14 --only-binary :all:` para `x86_64-manylinux_2_28` y `x86_64-pc-windows-msvc`: 26 paquetes resueltos solo con wheels (`qdrant-client==1.20.0`, `openai==3.66.0`, `grpcio==1.86.0`, `numpy==2.5.5`, `jiter==0.19.0`…). Sin las restricciones de `services/api`: las versiones finales salen de `uv add` en la Fase 1 |
| El proveedor de 4Geeks es compatible con la API de OpenAI | **Verificado (comprobaciones del proveedor)** | SDK `openai` 3.66 contra `LLM_BASE_URL`: `embeddings.create` y `chat.completions.create` responden. El gateway (LiteLLM) atiende las rutas con y sin `/v1`, y las dos formas de `base_url` funcionan con el SDK: el `.env` se queda como está, sin `/v1` |
| IDs de los modelos de embeddings y de generación | **Verificado (comprobaciones del proveedor)** | `EMBEDDING_MODEL=madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` y `GENERATION_MODEL=madrid-spain/openrouter/openai/gpt-6-luna`, dados por el usuario y distintos entre sí (del `.env` solo se imprimieron estos dos valores). Chat real con `GENERATION_MODEL`: responde en 559 ms desde el host y en 568 ms desde el contenedor `api` (una medición cada uno) |
| Dimensión del vector | **Verificado: 1024** | Llamada real a embeddings con `EMBEDDING_MODEL`, desde el host (con y sin `/v1`) y desde el contenedor `api`: 1024. El código no la fija: `setup()` la vuelve a sacar de una llamada real a `embed()` (encargo, Fase 2.4) |
| Hay modelos de la lista del gateway que no funcionan | **Verificado** | Salen en `/v1/models` pero fallan: `madrid-spain/openrouter/xiaomi/mimo-v2.5` (404 «no longer available on OpenRouter» sin `/v1`, 429 «deployments in cooldown» con `/v1`) y `glm-5.3-flash` (400 «Invalid model name» en la prueba del usuario, 403 en la mía con el SDK). Durante estas comprobaciones el `.env` tuvo mimo como `GENERATION_MODEL` y el chat fallaba con esos códigos hasta que el usuario lo cambió por gpt-6-luna |
| Un error del LLM llega como excepción, nunca como respuesta vacía | **Verificado en el SDK; el 503 se implementa en la Fase 6** | Con un modelo retirado o inválido el SDK lanza `NotFoundError`, `RateLimitError` o `PermissionDeniedError`, todas subclases de `openai.APIError`. `generate_answer()` y `query()` no la capturan: la propagan, y `POST /knowledge/query` responde 503, nunca 200 con `answer` vacía. Una respuesta del modelo sin texto se tratará también como fallo (Fase 3) |
| `uv run --env-file` no sustituye una variable que ya existe en la terminal | **Verificado (Fase 1)** | Con un archivo de prueba del scratchpad (nunca el `.env`), en Bash y en PowerShell: la variable de la terminal gana y las que solo están en el archivo se añaden. El comando del §5 vale tal cual |
| La imagen de Qdrant no trae `curl` ni `wget` | **Verificado (Fase 1)** | `qdrant/qdrant:v1.20.3-unprivileged`: sin `curl`, `wget` ni `nc`, con `bash`, uid 1000 y `/qdrant/storage` de ese usuario. El healthcheck pide `GET /readyz` con el `/dev/tcp` de bash y falla (salida 1) contra un puerto cerrado y contra una ruta 404 |
| El stack completo arranca con Qdrant | **Verificado (Fase 1)** | `docker compose up -d --build` sale con 0 (tras reactivar el usuario el proyecto de Supabase, que antes hacía fallar el lifespan del inventario con «tenant/user not found»): `api`, `redis`, `worker`, `flower` y `qdrant` `healthy` y `ui` en marcha. `/health` → `{"status":"ok"}` por `api:8000` desde `ui` y por `localhost:3001/backend`. La API llega a `qdrant:6333/readyz` (200) |
| Las variables del RAG no llegan a `ui`, `worker`, `flower` ni `qdrant` | **Verificado (Fase 1)** | `docker inspect`, solo nombres (presente/ausente): las siete, ausentes en los cuatro. `ui` solo tiene `API_INTERNAL_URL`, las tres `NEXT_PUBLIC_*` y `WATCHPACK_POLLING` |
| Las variables del RAG llegan a `api` | **Verificado (comprobaciones del proveedor)** | Tras `docker compose up -d --force-recreate api` (`healthy`), solo por nombre: `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL` y `GENERATION_MODEL` presentes en `api` y ausentes en `ui`, `worker`, `flower` y `qdrant`. `QDRANT_URL`, `RAG_TOP_K` y `RAG_MIN_SCORE` aún no están en el `.env` (ausentes en los cinco): `QDRANT_URL=http://qdrant:6333` hará falta en la API desde la Fase 6 y `RAG_MIN_SCORE` sale de la calibración de la Fase 5. Embeddings y chat reales también desde dentro de `api` |
| El error suelto de la primera pasada de `unittest` (712 tests, 1 error) | **Explicado: entorno, ajeno a la rama** | Sin la traza guardada. Un módulo que no se importa cuenta 1 error y pierde sus tests: 760 − 49 + 1 = 712, y el único módulo con 49 es `tests.test_telemetry_analysis`, el primero que carga `pandas`. El registro `Microsoft-Windows-CodeIntegrity/Operational` tiene a las 22:05:31 un bloqueo (3077/3033) de `pandas\_libs\writers.cp314-win_amd64.pyd`, que ya estaba en el venv antes de esta rama. Tres pasadas más: 760 OK, sin errores. Mismo patrón que los bloqueos puntuales de SQLAlchemy y el error intermitente de DEV-55 registrados en `progress.md` |
| `protobuf` (transitiva nueva de `qdrant-client`) y el Control de aplicaciones | **Riesgo de entorno, observado una vez** | El mismo registro muestra a las 22:02:36 un bloqueo de `google\_upb\_message.pyd`, en su primera carga tras instalarlo. Después carga la implementación `upb` en 3 de 3 intentos en el host y en la imagen (Linux, sin Control de aplicaciones). Si se repite en un test o en `setup()` desde el host, volver a ejecutar o usar el contenedor efímero de `services/api/TESTING.md` §14 |

## 3. El corpus real (el resultado del chunking de la Fase 2, en §3.1)

Los cuatro documentos son **muy cortos** (de 0,9 a 1,3 KB) y **solo tienen el encabezado `#` del título**: no hay `##`. La estructura semántica está en otras marcas de Markdown y de texto:

| Documento | Unidades semánticas reales |
|---|---|
| `service-lines` | Una frase de entrada, una lista numerada de tres líneas de servicio (cada ítem con la forma «Nombre: cuerpo») y una frase final común a las tres |
| `pricing-model` | Tres bloques con una etiqueta que termina en «:» («Headhunting ejecutivo:», «Outsourcing de soporte al cliente:», «Formación corporativa:») seguida de una lista de condiciones |
| `hiring-process-sla` | Una lista de plazos por tipo de perfil, introducida por una línea con «:», el párrafo que dice que **esos** plazos son promedios, el párrafo de la escalada a las 4 semanas y el párrafo de la exclusión geográfica |
| `objection-handling` | Cuatro pares de objeción entre comillas + «Respuesta…» |

Consecuencias para el encargo:

- **«`section` = ruta de encabezados» no basta:** con solo un `#`, todos los chunks de un documento tendrían la misma `section`. Propuesta para la Fase 2: la ruta empieza en el `#` y sigue con el **título literal** de la unidad (la etiqueta antes de «:», el nombre del ítem numerado o la objeción entre comillas). Ejemplo: `Modelo de Tarifas > Headhunting ejecutivo`. Para un párrafo sin título (la escalada y la exclusión geográfica del SLA), las primeras palabras literales del párrafo, cortadas en una frontera de palabra. Nunca un título inventado.
- **«Al menos 3 chunks por documento» y «unir las secciones cortas» tiran en sentidos opuestos** con documentos de unos 1000 caracteres. Con las unidades de arriba sale un recuento previsto de 3 + 3 + 3 + 4 = 13 chunks: la entrada y el cierre de `service-lines` se unen a su ítem vecino (*Fase 2: a cada ítem; §7*), y en el SLA la lista de plazos va junto al párrafo de «estos tiempos son promedios», porque es la regla con su excepción.
- **Reglas que no se pueden separar de sus condiciones:** el 22 % junto con la facturación 30/30/40 y la garantía de 6 meses (mismo bloque de `pricing-model`); los plazos del SLA junto con su carácter de promedio; cada objeción junto con su respuesta y su condición (feedback específico, 2 años de relación, aprobación de Marcos Ibáñez o de Finanzas).
- **Recall@3 con 13 chunks** es una prueba fácil: 3 de 13 son el 23 % del corpus. El informe de la eval lo dirá en lugar de presentar la cifra sin contexto, y el umbral `min_score` se calibra con preguntas fuera de dominio (Fase 5).

### 3.1 Resultado del chunking (Fase 2)

`data/process/knowledge_chunking.py` aplica las reglas de arriba de forma genérica (por la forma del bloque, no por el nombre del documento) y da **13 chunks**: 3 + 3 + 3 + 4, al menos 3 por documento. `setup()` los indexa dos veces con el mismo conteo (§7).

| `source_document` | `chunk_index` | Título literal (después de «título `#` › ») | Lo que mantiene junto |
|---|---|---|---|
| `service-lines` | 0 | Headhunting ejecutivo y de mandos medios | La frase de entrada, el ítem y el cierre («se contrata de forma independiente») |
| `service-lines` | 1 | Outsourcing de equipos de soporte al cliente | Ídem, con el mínimo de 5 agentes |
| `service-lines` | 2 | Formación corporativa en habilidades blandas y liderazgo | Ídem, con los programas de 4, 8 o 12 semanas |
| `pricing-model` | 0 | Headhunting ejecutivo | El 22 %, la facturación 30/30/40 y la garantía de reemplazo de 6 meses |
| `pricing-model` | 1 | Outsourcing de soporte al cliente | La tarifa por agente, el contrato mínimo con su penalidad y lo que incluye |
| `pricing-model` | 2 | Formación corporativa | Los tres programas y la cotización personalizada para más de 15 personas |
| `hiring-process-sla` | 0 | Tiempos de entrega comprometidos por tipo de búsqueda | La línea de entrada, los tres plazos y el párrafo «Estos tiempos son promedios… salvo que el contrato lo especifique» |
| `hiring-process-sla` | 1 | Si a las 4 semanas de una búsqueda ejecutiva no hay al menos un candidato calificado presentado | La escalada a Javier Almeida y el aviso al cliente |
| `hiring-process-sla` | 2 | Nexova no garantiza tiempos de entrega para búsquedas con requisitos de ubicación geográfica muy restrictivos | La exclusión y su ejemplo |
| `objection-handling` | 0 | 22% me parece caro comparado con otras firmas | La respuesta y la condición (sin aprobación de Marcos Ibáñez, ningún descuento) |
| `objection-handling` | 1 | ¿Puedo pagar todo al final, cuando el candidato empiece a trabajar? | La respuesta, los 2 años de relación y la aprobación de Finanzas |
| `objection-handling` | 2 | ¿Qué pasa si no estoy conforme con la terna presentada? | La ronda adicional y la condición del feedback específico |
| `objection-handling` | 3 | ¿Trabajan con empresas de mi mismo sector que sean competencia directa? | La regla del conflicto de interés y la transparencia |

- **Lo que se vectoriza** es `section` + línea en blanco + texto: la ruta de títulos aporta el tema («Modelo de Tarifas › Formación corporativa») a un texto que a veces no lo nombra. El payload guarda el texto literal, sin la ruta.
- **Lo comprueban** `data/process/tests/test_knowledge_chunking.py` (recuentos, títulos literales, ninguna línea perdida ni reescrita, cada regla con su condición y pureza: solo librería estándar y sin E/S) y `tests/pipelines/test_rag.py` (payload, IDs, dimensión e idempotencia de `setup()` con dobles). Cuatro de los cinco mutantes del chunking fallan; el quinto mostró que el tipo de bloque «etiquetado» era redundante con el de párrafo y se quitó.

## 4. Cómo se aplican las decisiones A–H

**A. Dependencias en `services/api`.** `uv add qdrant-client openai` desde `services/api` (nunca pip). Riesgo: el grupo `dev` fija `httpx>=0.28,<0.29` y la resolución libre de arriba elige `httpx==0.29.0`. Si `uv add` no encuentra un `openai` compatible con `httpx<0.29`, se para y se pregunta antes de tocar el rango. **Resultado (Fase 1):** `uv add --no-sync` resolvió sin conflicto `openai` 3.66.0 y `qdrant-client` 1.20.0 (15 paquetes nuevos) con `httpx` 0.28.1; los rangos se acotan a la minor (`>=3.66,<3.67` y `>=1.20,<1.21`). Después: `uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt` y también `requirements-flower.txt` (`tests/test_requirements_lock.py` exige que contenga `requirements.txt`).

**B. Tres módulos (decisión revisada por el usuario el 2026-12-09).**
- `data/process/knowledge_chunking.py`: solo el chunking puro (texto Markdown → chunks con `section`), con librería estándar y sin E/S, como exige `data/process/README.es.md` («solo librería estándar», «aquí no hay E/S»). Sus tests van con `unittest` en `data/process/tests/`.
- `data/pipelines/knowledge_index.py`: `embed()`, la lectura de `docs/company-knowledge-base/`, la colección y `setup()`, usando `knowledge_chunking`.
- `data/pipelines/knowledge_rag.py`: `retrieve()`, `generate_answer()` y `query()`.

Ninguno se llama `rag.py` (choque de `conftest.py`) y no hay excepción a la regla de `data/process`. Para que la API no necesite `knowledge_chunking` (C), `knowledge_index.py` lo importa dentro de la función que parte los documentos: `embed()`, lo único que usa la consulta, no lo carga. Los dos módulos de `data/pipelines` se excluyen de la imagen `nexova-pipeline` en `data/.dockerignore`, porque no tiene sus SDK y nunca corren allí. La exclusión entra con cada archivo.

*Primera versión (Fase 0, sustituida):* `knowledge_index.py` en `data/process`, con los SDK importados dentro de las funciones como excepción documentada a la regla de librería estándar.

**C. Los módulos en la imagen de la API, como `trigger.py`.** La API solo recibe archivos de `data/pipelines`, por el contexto adicional `pipelines` que ya existe: no hay contexto `process` nuevo.
- **`COPY`:** `COPY --from=pipelines knowledge_index.py knowledge_rag.py /pipelines/`. `/pipelines` ya está en `PYTHONPATH` y la etapa `monorepo-packages` ya borra el `__pycache__`.
- **Desarrollo:** bind mounts de los dos archivos sobre `/pipelines/`; el `--reload-dir /pipelines` ya existe.
- **Tests de arquitectura:** `test_image_copies_only_the_trigger_from_the_pipeline` y `test_compose_mounts_only_the_trigger_in_the_api` se amplían para aceptar **exactamente** esas líneas nuevas, así que siguen impidiendo que entre cualquier otro archivo de `data/`.
- **Cuándo:** un `COPY` de un archivo que no existe rompe el build. Por eso estas líneas y la ampliación de los dos tests entran con los archivos: `knowledge_index.py` en la Fase 2 y `knowledge_rag.py` en la Fase 3. La Fase 1 no añade ninguna línea de `data/` (§7).
- **Host:** `services/api/tests/__init__.py` ya añade `data/pipelines` a `sys.path`; `data/process` no hace falta.

**D. Qdrant en Compose.**
- **Imagen:** `qdrant/qdrant` fijada por versión **y digest**, como Redis, con la misma minor que el cliente que resuelva `uv add` (hoy 1.20). Con más de una minor de diferencia, el cliente avisa de incompatibilidad.
- **Datos:** volumen con nombre `qdrant-data`.
- **Puertos:** solo `127.0.0.1:6333:6333` (REST). El gRPC (6334) no se publica.
- **Healthcheck:** contra `/readyz`. Si la imagen no trae cliente HTTP (por verificar), se hace con lo que traiga.
- **Variables:** `QDRANT_URL` y las del LLM llegan a `api` por su `env_file` y nunca a `ui`, `worker` ni `flower`, cuyas listas blancas no cambian. Se comprueba como presente/ausente, sin imprimir valores.
- **Arranque:** la API **no** depende de Qdrant (sin `depends_on`). Con Qdrant parado, el resto de la API sigue sirviendo y `/knowledge/query` responde 503. Es el caso «qdrant parado» de la Fase 7.

**E. Variables nuevas en `.env.example`**, comentadas y sin valores reales:
- `LLM_BASE_URL` y `LLM_API_KEY`: nombres elegidos aquí por indicación del usuario.
- `EMBEDDING_MODEL` y `GENERATION_MODEL`.
- `QDRANT_URL=http://qdrant:6333`: el nombre del servicio en la red de Docker.
- `RAG_TOP_K`: 5 por defecto, el `k` del ticket.
- `RAG_MIN_SCORE`: su valor por defecto sale de la calibración de la Fase 5.

**F. Idempotencia de `setup()`.** La colección se recrea y los IDs son deterministas: `uuid5(<espacio de nombres fijo del proyecto>, f"{source_document}:{chunk_index}")`. Recrear garantiza que no quedan puntos de un chunking anterior. Los IDs deterministas garantizan que dos ejecuciones dan los mismos puntos. La Fase 2 lo demuestra con dos ejecuciones y el mismo conteo.

**G. `POST /knowledge/query`.**
- **Módulo:** `app/modules/knowledge/` (`router.py` y `schemas.py`), registrado en `main.py` con `dependencies=authenticated`, como el resto.
- **El router solo llama a `query()`:** la función le llega por `app.state.knowledge_query`, igual que `app.state.task_queue`, para que los tests la sustituyan sin red.
- **El 503 se registra en `core/errors.py`** (helper `log_knowledge_failure`, como `log_storage_failure`): la regla de `test_architecture.py` no permite registrar desde el router.
- **El log de los chunks y scores** lo hace `knowledge_rag.py`, fuera de `app/`.
- Respuesta con `Cache-Control: no-store`.

**H. UI en `uis/backoffice` → `/knowledge`.**
- **Capas:** `app/knowledge/page.tsx` (Server Component) → `components/knowledge/…` (`'use client'`) → `hooks/use-knowledge-query.ts` → `services/knowledge.service.ts` → `lib/api-client.ts`, con `unknown` solo en `services/normalizers.ts`.
- **Alcance del backoffice:** `uis/backoffice/CLAUDE.md` limitaba el backoffice a «seis piezas, y solo estas seis». La Fase 7 añade la séptima, citando el BRIEFING del Hito 7 como autorización (hecho: §7).
- **Telemetría:** `/knowledge` no está en los enums del contrato de telemetría, así que no emite `page_viewed` (mismo criterio que `/reporting`).

## 5. Dónde corren `setup()` y la eval

En el **host**, con el venv de `services/api`, que tendrá `qdrant-client` y `openai`. Qdrant se alcanza en `127.0.0.1:6333`, el puerto que publica Compose. El corpus está en `docs/`, que no entra en la imagen de la API, y la API solo consulta, nunca indexa.

El `.env` de la raíz dice `QDRANT_URL=http://qdrant:6333`, que no resuelve desde el host. La forma prevista, desde `services/api`, carga el `.env` en el proceso sin leerlo ni imprimirlo y sustituye solo la URL de Qdrant:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
```

Está **por verificar** en la Fase 1 (§2): si `--env-file` sobrescribe la variable de la terminal, el script aceptará la URL de Qdrant por argumento y el comando definitivo irá en `rag-design` y en la guía de revisión.

## 6. Riesgos

| Riesgo | Mitigación |
|---|---|
| ~~Faltan los IDs de los modelos~~ | Resuelto en las comprobaciones del proveedor (§2) |
| El gateway retira un modelo que sigue en su lista (ya pasó con mimo-v2.5) | El error se propaga y la API responde 503 con el mensaje de siempre; el arreglo es cambiar `GENERATION_MODEL` en el `.env` y recrear `api`. La Fase 5 compara gpt-6-luna con deepseek-v4-flash como alternativa |
| El proveedor no responde o limita la frecuencia de peticiones | `setup()` hace una llamada por chunk (unos 13) y la eval unas 20. Timeout y pocos reintentos en el cliente, error claro (no traza) y parada si falla, como pide el encargo |
| Las versiones de `openai`/`qdrant-client` chocan con los rangos de `services/api` (`httpx<0.29`) | Se para y se pregunta antes de mover un rango |
| Corpus mínimo: ≥ 3 chunks frente a unir las secciones cortas | Unidades de §3; el recuento real va en la tabla de `rag-design` |
| Sin subencabezados: `section` ambigua | Ruta con el título literal de cada unidad (§3) |
| Faithfulness con formatos de número («6.200 USD», «22%» frente a «22 %») | El chequeo heurístico normaliza separadores y espacios antes de comparar, y lo documenta |
| Matiz del SLA: «no una garantía contractual estricta, **salvo que el contrato lo especifique explícitamente**» frente al BRIEFING §6 («la única garantía contractual es la de reemplazo de 6 meses») | **Aprobado por el usuario (2026-12-09):** los plazos se presentan siempre como promedios y, si el prospecto pide un plazo contractual, el asistente remite a un humano |
| Calibrar `min_score` con pocos datos (≈ 10 aciertos y ≥ 5 fuera de dominio) | Se guardan todos los scores y el informe dice el margen entre los dos grupos, no solo el umbral |
| Recall@3 poco exigente con 13 chunks | Se informa junto con Recall@1 y el rango de cada acierto |
| El log de los chunks llena el log o expone datos | Se registran `source_document`, `section`, `chunk_index` y `score`, no el texto completo. El corpus no tiene datos personales |
| La imagen de Qdrant sin cliente HTTP para el healthcheck | Se verifica en la Fase 1 |
| Windows App Control bloquea un binario del venv (ya pasó con `data/pipelines`) | Se usa `python -m …` y, si bloquea `grpcio` o `numpy`, se para y se avisa |
| Que la respuesta del modelo exponga chunks literales | El prompt pide una respuesta de vendedor, no citas. El test de `query()` comprueba que devuelve la salida del modelo y no el texto de los chunks |

## 7. Registro de cambios de este análisis

- **2026-12-09 (Fase 0):** primera versión. El usuario confirma que el endpoint es compatible con OpenAI y deja elegir los nombres `LLM_BASE_URL`/`LLM_API_KEY`. Los IDs de los modelos están pendientes.
- **2026-12-09 (revisión de la Fase 0, usuario):** la decisión B pasa a tres módulos (`knowledge_chunking.py` puro en `data/process`, y `knowledge_index.py` y `knowledge_rag.py` en `data/pipelines`). Sin excepción a la regla de `data/process` y sin contexto `process` en Docker (C). El matiz del SLA se aprueba como se planteó.
- **2026-12-09 (Fase 1):**
  - Corpus copiado sin editar (mismos blob SHA que el syllabus).
  - Qdrant 1.20.3 `-unprivileged` en Compose, con la telemetría anónima desactivada (`QDRANT__TELEMETRY_DISABLED`).
  - `openai` y `qdrant-client` en `services/api` y variables en `.env.example`.
  - **Las líneas de `data/` de la imagen y de Compose (C) se aplazan** a la fase que crea cada módulo, porque un `COPY` de un archivo inexistente rompe el build. La Fase 1 añade en su lugar `tests/test_knowledge_architecture.py`, que fija exactamente lo nuevo: imagen y digest de Qdrant con la minor del cliente, solo `127.0.0.1:6333`, sin `env_file` en `qdrant`, la API sin `depends_on: qdrant`, variables del RAG fuera de `ui`/`worker`/`flower` y declaradas sin valores en `.env.example`.
  - **`tests/test_requirements_lock.py` cambia:** `qdrant-client` necesita `httpx[http2]` en tiempo de ejecución, así que `httpx`, del grupo `dev`, entra con razón en `requirements.txt`. El test permite un paquete del grupo `dev` solo si lo exige el cierre de dependencias de producción de `uv.lock` (que coincide exactamente con `requirements.txt`). `pytest` y `pytest-cov` siguen prohibidos.
- **2026-12-09 (comprobaciones del proveedor, commit aparte):** con los IDs que dio el usuario, embedding real (dimensión 1024), chat real con gpt-6-luna, `base_url` válida con y sin `/v1`, modelos de la lista que no funcionan (mimo-v2.5 y glm-5.3-flash) y variables del LLM presentes solo en `api`. La comprobación de que `embed()` falla si `EMBEDDING_MODEL` y `GENERATION_MODEL` coinciden entra con `embed()` en la Fase 2, con su test. A petición del usuario, la Fase 5 repetirá las comprobaciones de comportamiento con `madrid-spain/openrouter/deepseek/deepseek-v4-flash` como segundo modelo de generación (sin cambiar el `.env`) y comparará resultados y latencia.

- **2026-12-09 (Fase 2, indexación):**
  - **Cambio sobre el §3:** la frase de entrada y el cierre de `service-lines` no se unen solo a su ítem vecino, sino a **cada** ítem. El cierre («cada línea se contrata de forma independiente») habla de las tres líneas: unido solo a la tercera, una pregunta sobre contratar solo headhunting no lo recuperaría. El recuento previsto no cambia (13).
  - `knowledge_chunking.py` también queda fuera de la imagen `nexova-pipeline` (`data/.dockerignore` excluye `pipelines/knowledge_*.py` y `process/knowledge_*.py`): no lo usa ningún flow. Verificado construyendo la imagen: ningún archivo `knowledge_*`.
  - Los IDs son `uuid5(uuid5(NAMESPACE_URL, "nexova-platform/nexova_knowledge"), "<source_document>:<chunk_index>")`, como fija el §4 F.
  - **La API recibe solo `knowledge_index.py`** (C): `COPY --from=pipelines knowledge_index.py /pipelines/` y su bind mount; los dos tests de conjunto exacto aceptan exactamente esas líneas. `knowledge_rag.py` entra en la Fase 3. Dentro de `api`: `embed()` da 1024 y `knowledge_chunking` no se puede importar.
  - `setup()` calcula todos los embeddings antes de tocar Qdrant: si el proveedor falla, la colección anterior queda intacta.
  - `tests/pipelines/test_rag.py` empieza aquí (indexación) con la puerta `HAS_RAG_ENV` de `conftest.py` y su fila en `AGENTS.md`. La Fase 4 lo amplía con la consulta.

- **2026-12-10 (Fase 3, consulta):**
  - `data/pipelines/knowledge_rag.py` con `retrieve()`, `generate_answer()` y `query()`, y la línea `COPY --from=pipelines knowledge_index.py knowledge_rag.py /pipelines/` del §4 C (más su bind mount); los dos tests de conjunto exacto aceptan exactamente eso.
  - **Temperatura 0.1, fija.** Medido con «¿cuánto tarda una búsqueda?», tres llamadas con el mismo contexto: 3 respuestas distintas con 0.1 y también 3 con 0.0, así que el gateway no es determinista ni a 0. Las seis dicen que son promedios y solo usan cifras del contexto. La temperatura baja reduce la variación pero no la quita: la fidelidad la sostienen las reglas del prompt y las comprobaciones de la Fase 5.
  - **Citas:** la etiqueta es `source_document › section`. Un título de unidad de más de 12 palabras se acorta en la cita a sus 8 primeras + «…», lo que hoy afecta solo a los dos párrafos sin título del SLA; las objeciones (10–11 palabras) quedan enteras porque son la pregunta literal. El payload no cambia.
  - **Texto plano:** la primera prueba devolvió negritas de Markdown; el prompt pide texto plano (la interfaz de la Fase 7 lo muestra tal cual).
  - **`RAG_MIN_SCORE` provisional = 0.0** hasta la Fase 5. En la prueba manual, la pregunta fuera de dominio tuvo un score máximo de 0.1291 y las del dominio, el mejor chunk entre 0.4688 y 0.6675.
  - **Log del servidor:** logger `nexova.knowledge` con handler propio (como `core/timing.py`), fuera de `app/`: número de chunks y, por chunk, score y cita. Sin el texto de la pregunta ni de los chunks.

- **2026-12-10 (Fase 3, regla de cifras por caso, a petición del usuario):** en la prueba de temperatura, varias respuestas a «¿cuánto tarda una búsqueda?» juntaban los plazos por perfil del SLA con el «6 a 8 semanas» de `service-lines` («una búsqueda ejecutiva o gerencial toma entre 6 y 8 semanas»). El prompt lleva ahora la regla 2: «Si el CONTEXTO da cifras distintas para casos distintos (por ejemplo, plazos por tipo de perfil y un rango general de una línea de servicio), di a qué caso corresponde cada cifra y no combines cifras de fragmentos distintos en una sola». Las demás reglas pasan a 3–9. Con la regla, tres llamadas: las tres dan 8, 6 y 5 semanas promedio por perfil y atribuyen el rango de 6 a 8 semanas a la línea de servicio; una lo atribuye a «una búsqueda ejecutiva» en lugar de a «ejecutivo y de mandos medios», con la cifra correcta. Las tres dicen que son promedios.

- **2026-12-11 (Fase 4, tests):** los 12 casos de la lista de la Fase 4 ya estaban cubiertos por los tests escritos en las Fases 2 y 3 (`tests/pipelines/test_rag.py`, «43 passed»), así que la Fase 4 no añade ninguno: no se duplica. Relación caso → test:

| Función | Caso de la Fase 4 | Test que lo cubre |
|---|---|---|
| `retrieve()` | excluye resultados por debajo de `min_score` | `test_retrieve_drops_scores_below_min_score_and_returns_dicts` |
| `retrieve()` | devuelve menos de `k` | `test_retrieve_can_return_fewer_than_k_or_none` |
| `retrieve()` | devuelve `[]` si ninguno pasa | `test_retrieve_can_return_fewer_than_k_or_none` |
| `retrieve()` | devuelve dicts con `source_document` y `section` | `test_retrieve_drops_scores_below_min_score_and_returns_dicts` (tipo `dict`) y `test_retrieve_embeds_once_and_asks_qdrant_for_k_with_the_threshold` (claves) |
| `retrieve()` | llama a `embed` una sola vez | `test_retrieve_embeds_once_and_asks_qdrant_for_k_with_the_threshold` |
| `generate_answer()` | usa `GENERATION_MODEL` y nunca `EMBEDDING_MODEL` | `test_generate_answer_uses_the_generation_model_with_low_fixed_temperature` |
| `generate_answer()` | el prompt incluye el texto de los chunks y las reglas de negocio | `test_the_prompt_carries_the_chunk_text_its_citation_and_the_business_rules` |
| `query()` | devuelve exactamente la salida del modelo | `test_query_is_retrieve_then_generate_and_returns_exactly_the_model_output` |
| `query()` | nunca texto crudo de chunks | `test_query_never_returns_raw_chunk_text` |
| `query()` | con `retrieve()` vacío llama al modelo en modo «sin información» | `test_query_with_nothing_retrieved_still_asks_the_model` (y `test_with_empty_context_the_model_is_still_called_in_no_information_mode` para `generate_answer()`) |
| `query()` | llama a `retrieve` una sola vez | `test_query_is_retrieve_then_generate_and_returns_exactly_the_model_output` |
| `embed()` | falla si los dos modelos son el mismo | `test_embed_fails_before_calling_the_provider_when_both_models_are_equal` (y `test_llm_settings_rejects_the_same_model_for_embeddings_and_generation`) |

  - «Nunca `EMBEDDING_MODEL`» se comprueba con el `model` de la llamada (`!= EMBEDDING_MODEL`) y porque el doble del cliente de esa prueba solo tiene `chat.completions`: una llamada a `embeddings` fallaría.
  - **Puerta de entorno** (`HAS_RAG_ENV` en `conftest.py` y su docstring) y **fila del RAG en `AGENTS.md` §4**: hechas en la Fase 2. Comprobado ahora que cada archivo de `tests/pipelines` se recoge solo con su entorno: venv de `services/api` → «43 tests collected» (`test_rag.py`), venv de `data/pipelines` → «12 tests collected» (`test_pipeline.py`), entorno de la raíz con `uv run` → «112 tests collected» (`test_sales_forecast*.py`); en cada caso la cabecera nombra los archivos que no recoge y por qué. Ejecutados: «43 passed», «12 passed» y «112 passed». `test_rag.py` nombrado a mano con el venv de `data/pipelines` falla al importar (`ModuleNotFoundError: qdrant_client`), como los demás.

- **2026-12-11 (Fase 5, eval y umbral):** informe completo en [`data/eval/rag/evaluation_report.es.md`](../../data/eval/rag/evaluation_report.es.md); comandos en `data/eval/README.es.md`.
  - **Dónde vive la eval:** `data/pipelines/knowledge_eval.py`, no `scripts/`. Corre con el mismo entorno y el mismo comando que `knowledge_index.py` (venv de `services/api`, `uv run --env-file`), importa `knowledge_rag` sin tocar `sys.path` y ya queda fuera de las dos imágenes: `data/.dockerignore` excluye `pipelines/knowledge_*.py` de `nexova-pipeline`, y la API solo copia dos archivos con nombre. Subcomandos `retrieval` (solo embeddings y Qdrant), `behaviour` (`query()` real) y `compare`.
  - **Preguntas:** 13 del dominio en `data/eval/test-queries.json` (cuatro documentos, cinco objeciones reales y «¿Cuánto tarda una búsqueda?»). Además de los cuatro campos del encargo, dos opcionales: `useful_secondary` (el chunk de tarifas en la del descuento y la exclusión geográfica en la del plazo) y `must_mention` («aprobación», «promedio»). A petición del usuario, 5 cercanas al dominio, cuya respuesta no está en el corpus, además de 6 fuera de dominio (`data/eval/rag/calibration-queries.json`).
  - **Recall@3:** 100 % (13/13) sin umbral y con el umbral; Recall@1 92,3 %. No hizo falta iterar el chunking.
  - **`RAG_MIN_SCORE` = 0.25**, en el código (`DEFAULT_MIN_SCORE`) y en el comentario de `.env.example`. Es el punto medio entre el chunk más alto de las preguntas fuera de dominio (0.1886) y el chunk útil más bajo del dominio (0.3129, la exclusión geográfica, quinta en «¿Cuánto tarda una búsqueda?»). Con él, las 6 fuera de dominio llegan al modelo sin contexto y no se pierde ningún secundario. Las cercanas al dominio no se separan por score (hasta 0.6196): 3 de 5 llegan con contexto, y su respuesta depende del prompt. Lo vigila `test_the_calibrated_threshold_separates_the_recorded_groups`.
  - **Comportamiento** (24 preguntas por modelo, dos rondas): gpt-6-luna 24/24 y 24/24; deepseek-v4-flash 20/24 y 17/24. DeepSeek dio 6 respuestas vacías en 48, intermitentes (un diagnóstico aparte dio `stop` tres veces), inventó un «descuento por volumen» y negó la gestión de nóminas sin respaldo. **Se mantiene gpt-6-luna.** DeepSeek se pasó solo en la ejecución, con `$env:GENERATION_MODEL`; el hash del `.env` no cambió.
  - **Riesgo para la Fase 6:** 5 recuperaciones de 60,7–60,9 s en 96 consultas (las demás, mediana 0,30 s). Encaja con el timeout de 30 s del cliente de embeddings más un reintento (`max_retries` = 2). El endpoint puede tardar un minuto en responder bien; se decide en la Fase 6.
  - **Faithfulness heurística:** cifras con unidad (%, USD, semanas, meses, años, días) o sueltas, comparadas con los chunks recuperados. Se excluye «Fuentes:» y se admite repetir una cifra de la pregunta. Las afirmaciones sin cifras se revisaron leyendo las respuestas.
  - **Tests:** `test_rag.py` pasa de 43 a 65 (salida: «65 passed», `-W error`): 22 de la eval y el ajuste de dos de consulta al umbral nuevo (el default y un score de log por debajo de 0.25). 5 de 5 mutantes de `knowledge_eval.py` fallan.

- **2026-12-11 (Fase 6, endpoint `POST /knowledge/query`):** contrato en `services/api/SPECS.md` Parte K (§59–§62).
  - **Corrección de la Fase 5:** las recuperaciones de ~60,7 s no eran timeouts. El gateway limita la frecuencia: tras unas 40 llamadas seguidas responde **429 con `Retry-After: 60`** (sondeo sin reintentos: primer 429 en la llamada 41, a los 12,6 s), y el SDK de OpenAI duerme ese `Retry-After` antes de reintentar. Medición «antes» (30 s y 2 reintentos, 96 embeddings): todas bien, 2 reintentos, mediana 0,301 s, p95 0,473 s, máximo 60,81 s (dos de 60,74 y 60,81 s). Con 10 s y sin reintentos, justo después: 24 bien y 72 `RateLimitError` en ~0,11 s, ningún timeout (mediana 0,28 s, máximo 0,66 s).
  - **Tiempos acotados** (`knowledge_index.py`): la consulta interactiva no reintenta (`LLM_MAX_RETRIES = 0`) y cada llamada tiene su límite: conexión 2 s, embedding 4 s, Qdrant 3 s y generación 12 s. Peor caso ≈ 23 s (≤ 25 s). Los scripts por lotes (`setup()`, `knowledge_rag.py` y `knowledge_eval.py`) llaman a `use_batch_retries()` y conservan 2 reintentos, porque una eval hace ~50 llamadas seguidas y chocaría con el límite.
  - **Medición «después»** (cliente interactivo): 24 `retrieve()` seguidos, todos bien, mediana 0,314 s, máximo 2,026 s; ráfaga de embeddings: el primer 429 (llamada 17, el cupo venía gastado) falla en **0,113 s** como `rate_limited`, sin esperar 60 s; servidor local que acepta la conexión y no responde a los embeddings: `APITimeoutError` en **5,47 s**; embeddings bien y generación colgada: `APITimeoutError` en **13,54 s**.
  - **La eval de recuperación no cambia:** `knowledge_eval.py retrieval` tras el cambio da Recall@3 100 % sin y con el umbral, los mismos tops por grupo y `git status` sin cambios en `data/eval/` (archivos idénticos byte a byte a los de bbdb40e).
  - **El endpoint:** `app/modules/knowledge/` (`schemas.py`, `service.py`, `router.py`). El handler es `def` (threadpool) y solo llama a `app.state.knowledge_query` (`knowledge_rag.query`, importado en la primera consulta). Cualquier fallo → 503 con uno de cinco códigos y un mensaje fijo en español; el log, por `log_knowledge_failure` de `core/errors.py` (causa, clase y estado HTTP, nunca el mensaje ni la pregunta). La causa la decide `knowledge_rag.failure_reason()` por el tipo de la excepción, nunca por su texto.
  - **Docker** (por `localhost:3001/backend`, como el navegador): 200 con «¿Cuánto cuesta un programa de formación de 8 semanas?» en 3,93 s; 401 sin token; 422 con el body vacío y con la pregunta en blanco; con `docker compose stop qdrant`, 503 `knowledge_unavailable` en 8,50 s y `/health` 200 a la vez; `docker compose start qdrant` justo después y el stack otra vez `healthy`. Los 8,5 s son el DNS de Docker: con `qdrant` parado, resolver su nombre tarda 4,03 s (`gaierror`), como Redis en SPECS §56.
  - **Decisiones tomadas sin consultar** (modo desatendido; también en el informe final):
    1. Los valores de tiempo (2/4/3/12 s) y ningún reintento en la API; 2 reintentos solo en los scripts por lotes.
    2. Límite de la pregunta: 500 caracteres (la más larga de la eval tiene 91) y `extra="forbid"`.
    3. Cinco códigos de 503 en lugar de uno, para que la UI distinga «espera un minuto» (`Retry-After: 60` en el 429) de «avisa al equipo técnico».
    4. Mensajes de error en español, aunque el resto de la API los da en inglés: los lee la persona de ventas.
    5. Un fallo inesperado (no clasificado) también es 503 `knowledge_unavailable`, no 500: nunca un 200 vacío y nunca detalles.
    6. `knowledge_rag` se importa en la primera consulta, no al arrancar: la API arranca sin las variables del RAG.
    7. La prueba con Docker se hizo con peticiones HTTP equivalentes a las de `/docs` (la ruta está en el OpenAPI con 200, 401, 422 y 503), registrando un usuario de prueba en la TinyDB local del stack (`rag-check-…@example.com`). No se ha borrado (regla de no borrar datos).
  - **Tests:** `services/api/tests/test_knowledge_api.py` (21 tests) y el recuento de endpoints de `test_serialization.py` (38 → 39). `test_rag.py` pasa de 65 a 74 (tiempos, reintentos por lotes y `failure_reason`).

- **2026-12-11 (Fase 7, UI `/knowledge` en `uis/backoffice`):** reglas en `uis/backoffice/CLAUDE.md` («Base de conocimiento de ventas»), que pasa a siete piezas citando el BRIEFING §7 («Interfaz mínima de consulta»).
  - **Capas:** `app/knowledge/page.tsx` → `components/knowledge/knowledge-query-view.tsx` → `hooks/use-knowledge-query.ts` → `services/knowledge.service.ts` → `lib/api-client.ts`; `normalizeKnowledgeAnswer` solo lee `answer` y rechaza una vacía. Enlace «Base de conocimiento» en la cabecera. Sin `page_viewed` ni `client_request_failed` (fuera de los enums del contrato) y sin dependencias nuevas.
  - **Timeout y espera:** timeout de la UI de 30 s (peor caso de la API ≈ 23 s + proxy). La espera muestra spinner, un texto fijo para el lector de pantalla, un contador de segundos visible y, desde los 8 s, una nota de que responde o avisa en menos de 30 s; botón «Cancelar».
  - **En el navegador** (stack de Docker, usuario de prueba local `rag-ui-…@example.com`): sin sesión, `/knowledge` lleva a `/login`; botón deshabilitado con el campo vacío; «¿Cuánto cuesta un programa de formación de 8 semanas?» → contador «1 s» con «Cancelar» y respuesta en texto plano con «Fuentes: pricing-model › Modelo de Tarifas › Formación corporativa»; con `qdrant` parado, «El asistente no está disponible» con «Reintentar» (y `qdrant` arrancado justo después); una pregunta de más de 500 caracteres (el contador mostró «606 / 500 caracteres: acorta la pregunta») → contador en rojo y botón deshabilitado; 375 px sin scroll horizontal (`scrollWidth` 375 = `clientWidth`); «Cancelar» a los 0,4 s → vuelve al estado inicial y la respuesta tardía no aparece (8 s después).
  - **Validación:** `tsc` y `lint` sin errores, `build` con `/knowledge`, `node:test` «tests 701, pass 701» (18 de `tests/knowledge.test.mjs` y la regla nueva de `production-source`) y Jest «288 passed» (7 de `knowledge-format`).
  - **Decisiones tomadas sin consultar** (modo desatendido; también en el informe final):
    1. **Sin tema oscuro:** el master prompt pide claro/oscuro, pero el backoffice no tiene tema oscuro en ninguna página (`app/globals.css` solo define tokens claros). Añadir uno global cambia las demás piezas sin poder revisarlas; la página usa solo los tokens, así que seguirá el tema cuando exista.
    2. Contador de segundos y nota desde los 8 s en lugar de fases inventadas («buscando…», «redactando…»): la API no informa del progreso.
    3. Botón «Cancelar» (no lo pide el encargo): una espera de hasta 30 s sin salida sí parecería colgada.
    4. Ctrl/Cmd + Enter envía; Enter solo hace salto de línea.
    5. Los textos de error son propios por `code` (regla del backoffice), no el `detail` en español de la API, aunque digan lo mismo.

- **2026-12-11 (Fase 8, documentación):** [`rag-design.es.md`](./rag-design.es.md) / [`rag-design.md`](./rag-design.md) (proceso con diagrama Mermaid, chunking con la tabla real, embeddings, idempotencia, prompt, eval con la comparación gpt-6-luna frente a deepseek-v4-flash, límites y reutilización desde LangGraph) y [`review.es.md`](./review.es.md) / [`review.md`](./review.md) (guía paso a paso con comandos y la tabla de criterios del ticket).
  - **Normalización, medida para el documento:** el proveedor devuelve vectores sin normalizar (norma 5,37 de un embedding real) y Qdrant, con distancia coseno, los guarda normalizados (los 13 puntos con norma 1,0; colección `Cosine`, tamaño 1024, 13 puntos). El código no normaliza.
  - **Comando de aislamiento de la guía, ejecutado:** solo `api` tiene `LLM_*`, `EMBEDDING_MODEL`, `GENERATION_MODEL` y `QDRANT_URL` (`ui`, `worker`, `flower` y `qdrant`, ninguna).
  - **Navegador, completado para la Fase 7:** pregunta fuera de dominio → «La base de conocimiento no tiene información suficiente sobre el tiempo que hará mañana en Valencia.» y «Fuentes: ninguna», como respuesta; token estropeado en `localStorage` → la pregunta lleva a `/login` y el token se borra.
  - **Decisiones tomadas sin consultar** (modo desatendido):
    1. El ejemplo de LangGraph del §8 es ilustrativo y no se ejecuta: LangGraph no está autorizado como dependencia.
    2. «Confirma que usaste modelos proporcionados por 4Geeks» (ticket, Fase 6) no se puede confirmar desde el repositorio: se documenta el gateway y los IDs que dio el usuario y queda en «no verificado».

- **2026-12-11 (Fase 9, autoauditoría):**
  - **`setup()` desde cero:** se borró la colección local `nexova_knowledge` (Qdrant de Compose; datos derivados que `setup()` recrea en cada ejecución) y se ejecutó `knowledge_index.py` dos veces: las dos, «Total: 13 chunks» (3 + 3 + 3 + 4), dimensión 1024; después, colección `Cosine`, tamaño 1024 y `points_count` 13.
  - **Validación de la rama:** `test_rag.py` «74 passed»; `data/process` «Ran 43 tests … OK»; `data/pipelines` «Ran 91 tests … OK (skipped=5)»; `test_pipeline.py` «12 passed»; previsión de ventas «112 passed» (con `-W error`); `services/api` unittest «Ran 781 tests … OK» y pytest «984 passed, 8274 subtests passed»; `services/job_runner` (lee `docker-compose.yml`) «Ran 191 tests … OK (skipped=57)», los omitidos son la integración con PostgreSQL, que esta rama no toca; backoffice: `typegen`, `tsc` y `lint` sin errores, `build` con `○ /knowledge`, `node:test` «tests 701, pass 701, fail 0» y Jest «288 passed»; `docker compose config --quiet` 0.
  - **Docker:** `docker compose up -d --build` con salida 0; `api`, `redis`, `worker`, `flower` y `qdrant` `healthy` y `ui` en marcha; `ui` → `http://api:8000/health` y `localhost:3001/backend/health` → `{"status":"ok"}`; en la imagen de la API, `/pipelines` solo tiene `business_performance`, `knowledge_index.py` y `knowledge_rag.py`, sin `.env*` ni `tests`.
  - **Endpoint con las preguntas del informe** (por `localhost:3001/backend`, usuario de prueba local): las cuatro, 200 con solo `answer`, de 1,06 a 3,68 s; la de fuera de dominio, con 0 chunks en el log. El log del servidor lleva el número de chunks y el score y la cita de cada uno, sin textos.
  - **Auditoría:** ningún secreto en el diff de la rama (búsqueda de claves y tokens); `.env.example` solo con nombres comentados y sin valores; dependencias nuevas solo `openai` y `qdrant-client` en `services/api` (las autorizadas), sin cambios en ningún `package.json`; ningún archivo de `contexts/`, `.vscode/` ni `docs/telemetria-*.md` en la rama.
  - **Decisiones tomadas sin consultar** (modo desatendido):
    1. Borrar la colección local antes de `setup()` para que el «desde cero» lo sea de verdad: es un índice derivado del corpus, no un dato, y `setup()` lo borra igualmente.
    2. El borrador de la PR va en `contexts/hito7/pr-draft.md` (ignorado por git, permitido por el master prompt) y no en `docs/rag/pr-draft.md`, que quedaría como archivo sin seguimiento dentro de `docs/`.
    3. La respuesta de ejemplo de la PR es la literal del endpoint (por el proxy del backoffice), no la del CLI.

- **2026-12-11 (revisión del usuario de las Fases 6–9):** el usuario confirma el proveedor. `LLM_BASE_URL` es `https://llm.4geeks.ai`, el gateway de modelos que 4Geeks da a los alumnos de AI Engineering, y los dos IDs (`pplx-embed-v1-0.6b` y `gpt-6-luna`, con el prefijo `madrid-spain` de la cohorte) salen del panel de alumno de 4Geeks. Con eso se cumple el «modelos proporcionados por 4Geeks» del ticket y queda resuelta la decisión 2 de la Fase 8: `rag-design` (§3, fila del proveedor) lo dice así, y la línea «quién opera el gateway… no verificado» sale de `rag-design` §7 y de `review` §9.
