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
| Dos `rag.py` chocarían en `tests/pipelines` | **Verificado** | `conftest.py:32-35` mete `packages/shared`, `data/process` y `data/pipelines` en `sys.path[0]`, en ese orden: un `import rag` siempre resolvería el de `data/pipelines`. De ahí `knowledge_index.py` y `knowledge_rag.py` (decisión B) |
| La API recibe todas las variables del `.env` y `ui`, `worker` y `flower` solo una lista blanca | **Verificado** | `docker-compose.yml`: `api` usa `env_file: .env`; `ui`, `worker` y `flower` usan `environment:` explícito. Una variable nueva del `.env` llega a `api` y a ningún otro servicio sin tocar Compose |
| Los tests de la API fijan **exactamente** qué llega de `data/` a la imagen y a Compose | **Verificado** | `test_reporting_architecture.py:94-109`: igualdad exacta con la lista de `COPY --from=pipelines` y con el conjunto de líneas `./data/` del servicio `api`. Añadir los módulos del RAG obliga a cambiar esos dos tests a propósito (§4, C) |
| Solo `core/errors.py`, `core/timing.py` y `core/telemetry.py` de `app/` pueden registrar en el log | **Verificado** | `test_architecture.py:112-120` (`test_only_core_errors_and_timing_modules_log`) |
| `app/` no puede contener `print`, `round`, `re`, `csv`, el literal `"@"` ni literales con `\d` | **Verificado** | `test_architecture.py:28-29, 68-98` |
| Cada subpaquete de `app/` aparece en `[tool.setuptools] packages` | **Verificado** | `services/api/pyproject.toml`; `app.modules.knowledge` hay que añadirlo |
| Los tests de la API ven `data/pipelines` en el host | **Verificado** | `services/api/tests/__init__.py:8-11`; `data/process` no está y habrá que añadirlo (§4, C) |
| `qdrant-client` y `openai` tienen wheels para Python 3.14 | **Verificado** | `uv pip compile --python-version 3.14 --only-binary :all:` para `x86_64-manylinux_2_28` y `x86_64-pc-windows-msvc`: 26 paquetes resueltos solo con wheels (`qdrant-client==1.20.0`, `openai==3.66.0`, `grpcio==1.86.0`, `numpy==2.5.5`, `jiter==0.19.0`…). Sin las restricciones de `services/api`: las versiones finales salen de `uv add` en la Fase 1 |
| El proveedor de 4Geeks es compatible con la API de OpenAI | **Lo afirma el usuario** (2026-12-09) | Respuesta en esta sesión. Se comprobará con una llamada real en la Fase 1 |
| IDs de los modelos de embeddings y de generación | **Pendiente: bloquea la Fase 1** | El usuario todavía no los tiene. La Fase 0 se cierra sin ellos |
| Dimensión del vector | **Supuesto: no se fija** | Sale de una llamada real a `embed()` en `setup()` (encargo, Fase 2.4) |
| `uv run --env-file` no sustituye una variable que ya existe en la terminal | **Por verificar en la Fase 1** | Determina cómo se ejecutan `setup()` y la eval desde el host sin leer el `.env` (§5) |
| La imagen de Qdrant no trae `curl` ni `wget` | **Por verificar en la Fase 1** | Determina el healthcheck (§4, D) |

## 3. El corpus real (resumen; el análisis detallado se hace en la Fase 2)

Los cuatro documentos son **muy cortos** (de 0,9 a 1,3 KB) y **solo tienen el encabezado `#` del título**: no hay `##`. La estructura semántica está en otras marcas de Markdown y de texto:

| Documento | Unidades semánticas reales |
|---|---|
| `service-lines` | Una frase de entrada, una lista numerada de tres líneas de servicio (cada ítem con la forma «Nombre: cuerpo») y una frase final común a las tres |
| `pricing-model` | Tres bloques con una etiqueta que termina en «:» («Headhunting ejecutivo:», «Outsourcing de soporte al cliente:», «Formación corporativa:») seguida de una lista de condiciones |
| `hiring-process-sla` | Una lista de plazos por tipo de perfil, introducida por una línea con «:», el párrafo que dice que **esos** plazos son promedios, el párrafo de la escalada a las 4 semanas y el párrafo de la exclusión geográfica |
| `objection-handling` | Cuatro pares de objeción entre comillas + «Respuesta…» |

Consecuencias para el encargo:

- **«`section` = ruta de encabezados» no basta:** con solo un `#`, todos los chunks de un documento tendrían la misma `section`. Propuesta para la Fase 2: la ruta empieza en el `#` y sigue con el **título literal** de la unidad (la etiqueta antes de «:», el nombre del ítem numerado o la objeción entre comillas). Ejemplo: `Modelo de Tarifas > Headhunting ejecutivo`. Para un párrafo sin título (la escalada y la exclusión geográfica del SLA), las primeras palabras literales del párrafo, cortadas en una frontera de palabra. Nunca un título inventado.
- **«Al menos 3 chunks por documento» y «unir las secciones cortas» tiran en sentidos opuestos** con documentos de unos 1000 caracteres. Con las unidades de arriba sale un recuento previsto de 3 + 3 + 3 + 4 = 13 chunks: la entrada y el cierre de `service-lines` se unen a su ítem vecino, y en el SLA la lista de plazos va junto al párrafo de «estos tiempos son promedios», porque es la regla con su excepción.
- **Reglas que no se pueden separar de sus condiciones:** el 22 % junto con la facturación 30/30/40 y la garantía de 6 meses (mismo bloque de `pricing-model`); los plazos del SLA junto con su carácter de promedio; cada objeción junto con su respuesta y su condición (feedback específico, 2 años de relación, aprobación de Marcos Ibáñez o de Finanzas).
- **Recall@3 con 13 chunks** es una prueba fácil: 3 de 13 son el 23 % del corpus. El informe de la eval lo dirá en lugar de presentar la cifra sin contexto, y el umbral `min_score` se calibra con preguntas fuera de dominio (Fase 5).

## 4. Cómo se aplican las decisiones A–H

**A. Dependencias en `services/api`.** `uv add qdrant-client openai` desde `services/api` (nunca pip). Riesgo: el grupo `dev` fija `httpx>=0.28,<0.29` y la resolución libre de arriba elige `httpx==0.29.0`. Si `uv add` no encuentra un `openai` compatible con `httpx<0.29`, se para y se pregunta antes de tocar el rango. Después: `uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt` y también `requirements-flower.txt` (`tests/test_requirements_lock.py` exige que contenga `requirements.txt`).

**B. Módulos `data/process/knowledge_index.py` y `data/pipelines/knowledge_rag.py`.** Se mantienen los nombres y las carpetas: el ticket pone ahí la indexación y la recuperación, y los nombres evitan el choque de `conftest.py`. **Adaptación:** `.agents/rules/monorepo-structure.md` y `data/process/README.es.md` dicen que `data/process` es solo librería estándar y que entra entero en la imagen `nexova-pipeline`, que no tiene `qdrant-client` ni `openai`. Para no romper esa regla al importar:
- `knowledge_index.py` importa `openai` y `qdrant_client` **dentro** de las funciones que los usan (`embed()` y las de Qdrant). El módulo se importa con la librería estándar, y cargar y partir los documentos no necesita ningún SDK.
- Se documenta como excepción explícita en la regla y en el README de `data/process` (Fase 2).
- Los dos módulos se excluyen de la imagen `nexova-pipeline` en `data/.dockerignore` (Fase 1), porque nunca corren allí.

Si el revisor prefiere otra ubicación, el cambio afecta solo a las rutas.

**C. Los módulos en la imagen de la API, como `trigger.py`.**
- **Contexto adicional `process`:** `./data/process` en `services/Dockerfile` y en Compose, junto al `pipelines` que ya existe.
- **`COPY`:** `COPY --from=process knowledge_index.py /process/` y `COPY --from=pipelines knowledge_rag.py /pipelines/`. Hay que borrar el `__pycache__` en la etapa `monorepo-packages`, como hoy.
- **`PYTHONPATH`:** se añade `/process`.
- **Desarrollo:** bind mounts de los dos archivos y `--reload-dir /process`.
- **Tests de arquitectura:** `test_image_copies_only_the_trigger_from_the_pipeline` y `test_compose_mounts_only_the_trigger_in_the_api` se amplían para aceptar **exactamente** esas líneas nuevas, así que siguen impidiendo que entre cualquier otro archivo de `data/`.
- **Host:** `services/api/tests/__init__.py` añade `data/process` a `sys.path`.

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
- **Alcance del backoffice:** `uis/backoffice/CLAUDE.md` limita el backoffice a «seis piezas, y solo estas seis». La Fase 7 añade la séptima, citando el BRIEFING del Hito 7 como autorización.
- **Telemetría:** `/knowledge` no está en los enums del contrato de telemetría, así que no emite `page_viewed` (mismo criterio que `/reporting`).

## 5. Dónde corren `setup()` y la eval

En el **host**, con el venv de `services/api`, que tendrá `qdrant-client` y `openai`. Qdrant se alcanza en `127.0.0.1:6333`, el puerto que publica Compose. El corpus está en `docs/`, que no entra en la imagen de la API, y la API solo consulta, nunca indexa.

El `.env` de la raíz dice `QDRANT_URL=http://qdrant:6333`, que no resuelve desde el host. La forma prevista, desde `services/api`, carga el `.env` en el proceso sin leerlo ni imprimirlo y sustituye solo la URL de Qdrant:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/process/knowledge_index.py
```

Está **por verificar** en la Fase 1 (§2): si `--env-file` sobrescribe la variable de la terminal, el script aceptará la URL de Qdrant por argumento y el comando definitivo irá en `rag-design` y en la guía de revisión.

## 6. Riesgos

| Riesgo | Mitigación |
|---|---|
| Faltan los IDs de los modelos | Bloquea las Fases 1–9. Se para aquí y se pregunta |
| El proveedor no responde o limita la frecuencia de peticiones | `setup()` hace una llamada por chunk (unos 13) y la eval unas 20. Timeout y pocos reintentos en el cliente, error claro (no traza) y parada si falla, como pide el encargo |
| Las versiones de `openai`/`qdrant-client` chocan con los rangos de `services/api` (`httpx<0.29`) | Se para y se pregunta antes de mover un rango |
| Corpus mínimo: ≥ 3 chunks frente a unir las secciones cortas | Unidades de §3; el recuento real va en la tabla de `rag-design` |
| Sin subencabezados: `section` ambigua | Ruta con el título literal de cada unidad (§3) |
| Faithfulness con formatos de número («6.200 USD», «22%» frente a «22 %») | El chequeo heurístico normaliza separadores y espacios antes de comparar, y lo documenta |
| Matiz del SLA: «no una garantía contractual estricta, **salvo que el contrato lo especifique explícitamente**» frente al BRIEFING §6 («la única garantía contractual es la de reemplazo de 6 meses») | No se contradicen: el BRIEFING dice cómo **presentar** los plazos (como promedios). El prompt no promete plazos y, si el prospecto pide un plazo contractual, remite a un humano. Si el revisor lo lee de otra forma, es una frase del prompt |
| Calibrar `min_score` con pocos datos (≈ 10 aciertos y ≥ 5 fuera de dominio) | Se guardan todos los scores y el informe dice el margen entre los dos grupos, no solo el umbral |
| Recall@3 poco exigente con 13 chunks | Se informa junto con Recall@1 y el rango de cada acierto |
| El log de los chunks llena el log o expone datos | Se registran `source_document`, `section`, `chunk_index` y `score`, no el texto completo. El corpus no tiene datos personales |
| La imagen de Qdrant sin cliente HTTP para el healthcheck | Se verifica en la Fase 1 |
| Windows App Control bloquea un binario del venv (ya pasó con `data/pipelines`) | Se usa `python -m …` y, si bloquea `grpcio` o `numpy`, se para y se avisa |
| Que la respuesta del modelo exponga chunks literales | El prompt pide una respuesta de vendedor, no citas. El test de `query()` comprueba que devuelve la salida del modelo y no el texto de los chunks |

## 7. Registro de cambios de este análisis

- **2026-12-09 (Fase 0):** primera versión. El usuario confirma que el endpoint es compatible con OpenAI y deja elegir los nombres `LLM_BASE_URL`/`LLM_API_KEY`. Los IDs de los modelos están pendientes.
