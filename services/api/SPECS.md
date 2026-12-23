# SPECS — API de Nexova (`services/api`)

Contrato HTTP de `services/api`. Si el código y este documento discrepan, el documento se actualiza en el mismo cambio que el código.

Una sola aplicación FastAPI (`app/main.py`) con estos dominios:

- **Parte A (§1–§7): analizador de incidentes** — `/api/incidents/*`.
- **Parte B (§8–§14): directorio de proveedores** — `/suppliers*`, persistido en TinyDB.
- **Parte C (§15–§22): autenticación (AUTH-01)** — `/auth`, `/users`, `/profiles`; JWT obligatorio en las rutas de las Partes A y B.
- **Parte D (§23–§27): recuperación y cambio de contraseña (AUTH-03)** — `POST /auth/forgot-password`, `/auth/reset-password`, `/auth/change-password`; envío con Resend.
- **Parte E (§28–§33): gestor centralizado de incidencias** — `POST`/`GET /api/incidents`, `GET /api/incidents/summary`, `GET /api/incidents/{id}`, `PATCH /api/incidents/{id}/status`; validación con 400 propio (no 422).
- **Parte F (§34–§40): inventario de equipos y materiales (Hito 5)** — `/inventory/products*` y `/inventory/orders*`; activos y órdenes en PostgreSQL (Supabase) con SQLModel, mientras la autenticación sigue en TinyDB.
- **Parte G (§41–§44): caché de lecturas y timing por petición** — caché en memoria con TTL para `GET /inventory/products`, `/inventory/products/{id}`, `GET /api/incidents` y `/api/incidents/summary`; sin cambios en el contrato de ninguna ruta.
- **Parte H (§45–§48): telemetría** — `POST /telemetry/events` (colector), `direct_stock_edit_rejected`, la tabla `telemetry_events` y `GET /telemetry/report`.
- **Parte I (§49–§53): reporte de desempeño de negocio** — `GET /reporting/weekly-office-program-performance`, `GET /reporting/pipeline-runs/latest` y `POST /reporting/pipeline-runs` (`services/reporting`); lee el esquema `reporting` que escribe el pipeline de `data/pipelines` y dispara corridas por la REST de Prefect.
- **Parte J (§54–§58): cola de tareas asíncronas (DEV-55)** — `GET /telemetry/report` encola y responde `202`; `GET /tasks/{task_id}` da el estado y el resultado. Redis y el worker de `services/task_queue`.
- **Parte K (§59–§62): base de conocimiento de ventas (Hito 7, RAG)** — `POST /knowledge/query`: una pregunta comercial y su respuesta generada con los documentos de `docs/company-knowledge-base/` (Qdrant y un proveedor compatible con OpenAI, desde `data/pipelines/knowledge_rag.py`).
- **Parte L: agente LangGraph (Hito 8)** — `POST /agent/query`: la base de conocimiento de ventas y, desde su Parte 2, herramientas de solo lectura sobre el gestor de incidencias y el inventario.
- **Parte M (§68–§71): recepción y enrutamiento de RFPs (Hito 9)** — `POST /rfp/tickets` (202), `GET /rfp/tickets` y `GET /rfp/tickets/{ticket_id}`; el análisis lo hace el worker de la Parte J con el grafo de `data/pipelines/rfp_intake/`.

Este documento distingue **dos orígenes** de requisitos. Mezclarlos sería atribuir al cliente decisiones que no tomó.

---

## 1. Requisitos funcionales heredados (contexto de Nexova)

Fuente: [`docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md`](../../docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md). La API **no** los reimplementa: los aplica el núcleo [`packages/incident-analyzer`](../../packages/incident-analyzer/README.md), el mismo que usa la CLI `scripts/analyze.py`.

| Requisito | Dónde se cumple |
|---|---|
| Estructura del CSV (9 campos, UTF-8, cabecera, coma) | `incident_analyzer` (`schema.py`, `reader.py`, reexportados de `packages/shared` → `nexova_shared.incident_csv`) |
| Las 7 reglas de registros inválidos y su recuento por regla | `incident_analyzer` (`validation.py`, reexportado de `nexova_shared.incident_csv`; `metrics.py`) |
| Métricas: totales, desglose por categoría y por estado sobre válidos, índice de satisfacción de CLOSED | `incident_analyzer` (`metrics.py`) |
| Exportación "una métrica por fila" | `incident_analyzer` (`export.py`, formato `metric,value`) |
| Privacidad: `customer_email` nunca en ninguna salida, "ni siquiera en errores"; nada de enviar datos a herramientas de IA externas | núcleo (solo conteos) + API (§5 de este documento) |

Las decisiones de interpretación del contexto (D1–D9: conteo por regla, `strip()`, `AGT-\d{2}`, scores no enteros, etc.) están documentadas en el README del núcleo y rigen igual para la API.

---

## 2. Decisiones de API (de esta implementación, no del contexto)

El documento de contexto de Nexova **no define ninguna API HTTP**: describe un script de consola. Todo lo de esta sección son decisiones del tech lead para la Fase 2 del proyecto (rama `feature/incident-analyzer`), registradas también en `memory-bank/`.

| ID | Decisión |
|---|---|
| D-API-1 | Rutas `POST /api/incidents/analyze` y `GET /api/incidents/results/export`. **Sin** prefijo `/api/v1` (a diferencia de `docs/ARCHITECTURE_PROPOSAL.md`, que sigue siendo una propuesta pendiente) |
| D-API-2 | Porcentajes y media de satisfacción como **string decimal** (`"29.2"`, `"3.84"`), `null` si no son calculables. El redondeo lo hace solo el núcleo |
| D-API-3 | Tests con `unittest` + `fastapi.testclient.TestClient` (sin pytest). *Actualizado en AUTH-088 (2026-10-10): pytest y pytest-cov, autorizados por el ticket, están en el grupo `dev` de uv; `uv run pytest` ejecuta también la suite `unittest`, que sigue pasando con el comando de `AGENTS.md` §4* |
| D-API-4 | Límite técnico `MAX_UPLOAD_BYTES`, por defecto **1 MiB (1048576 bytes)**, aplicado al **body HTTP completo** (cabeceras y delimitadores multipart incluidos), **no al CSV**. No es un requisito del cliente. Ver §3.1 "Límite de tamaño" |
| D-API-5 | El último resultado es **el último análisis que termina correctamente**; un POST fallido no lo modifica |
| D-API-11 | `Cache-Control: no-store` en las respuestas 200 de `POST /api/incidents/analyze` y `GET /api/incidents/results/export` |
| D-API-6 | `analysis_id` y `analyzed_at` en la respuesta del POST; `X-Analysis-Id` en el GET de exportación. Son metadatos de la API: no forman parte de `AnalysisResult` |
| D-API-7 | CORS con orígenes explícitos (`CORS_ALLOWED_ORIGINS`, por defecto `http://localhost:3000`), sin credenciales, nunca `*`. Métodos: `GET`/`POST` (y, desde el directorio de proveedores, `PATCH`/`DELETE`: ver §13) |
| D-API-8 | `GET /health` fuera de `/api` |
| D-API-9 | El núcleo expone `analyze_binary_stream(stream)`; la API le pasa `UploadFile.file` |
| D-API-10 | ~~**Sin autenticación.**~~ **Superada por AUTH-01 (Parte C):** las dos rutas de incidentes exigen un JWT válido (401 sin él). Sigue siendo un servicio pensado para uso local (un worker, estado en memoria) |

---

## 3. Endpoints

### 3.1 `POST /api/incidents/analyze`

**Petición:** `multipart/form-data` con un único campo obligatorio **`file`**.

- Se acepta si el nombre del archivo termina en `.csv` (sin distinguir mayúsculas). El `Content-Type` de la parte **no** se usa para decidir (Windows envía `application/vnd.ms-excel`, otros navegadores `text/plain`).
- La validez del contenido la decide el núcleo: UTF-8 con BOM opcional, CRLF o LF, cabecera con las 9 columnas.
- Un archivo con solo la cabecera es un análisis válido: 200 con todos los conteos a 0 y porcentajes/media `null`.

**Límite de tamaño (D-API-4) — body HTTP, no CSV:**

- Se limita el **body HTTP completo** de la petición: el CSV **más** las cabeceras de la parte multipart (`Content-Disposition`, `Content-Type`) y los delimitadores (`--boundary`). Un body de exactamente `MAX_UPLOAD_BYTES` se acepta; uno de `MAX_UPLOAD_BYTES + 1` recibe 413.
- Por tanto el CSV máximo es **algo menor** que `MAX_UPLOAD_BYTES`: con 1 MiB, un CSV de exactamente 1 048 576 bytes se rechaza. La sobrecarga multipart depende del cliente (nombre del archivo, boundary): ~150 bytes en los tests, algo más en navegadores. Un frontend que quiera avisar antes de subir debe dejar margen (p. ej. rechazar CSV > 1 MiB − 4 KiB) y, en cualquier caso, tratar el 413 del servidor.
- Se aplica con y sin `Content-Length`: si la cabecera declara más del límite → 413 inmediato sin leer el body; si no la hay → se cuentan los bytes recibidos y se corta al superar el límite.
- Motivo: con el body ≤ 1 MiB, la parte del archivo nunca supera el umbral (1 MiB) a partir del cual Starlette la vuelca a un temporal en disco. Así un CSV con emails reales no toca disco (lo verifica un test).

**Respuesta 200** (`application/json`, `Cache-Control: no-store`):

```json
{
  "analysis_id": "7d3e0c2a-5b1f-4a57-9d0e-2f4c1b8a6e10",
  "analyzed_at": "2026-09-23T10:15:00Z",
  "totals": { "total_records": 13, "valid_records": 8, "invalid_records": 5 },
  "invalid_breakdown": [
    { "code": "missing_client_company", "label": "Missing client_company", "count": 2 },
    { "code": "invalid_category", "label": "Invalid or missing category", "count": 1 },
    { "code": "invalid_description", "label": "Invalid or missing description", "count": 1 },
    { "code": "invalid_agent_id", "label": "Invalid or missing agent_id", "count": 1 },
    { "code": "invalid_email", "label": "Invalid or missing email", "count": 2 },
    { "code": "closed_without_score", "label": "Closed ticket, no score", "count": 1 },
    { "code": "score_out_of_range", "label": "Score out of range", "count": 1 }
  ],
  "categories": [
    { "code": "TECHNICAL", "count": 2, "percentage": "25.0" },
    { "code": "BILLING", "count": 2, "percentage": "25.0" },
    { "code": "ACCESS", "count": 1, "percentage": "12.5" },
    { "code": "HR_QUERY", "count": 1, "percentage": "12.5" },
    { "code": "COMPLAINT", "count": 2, "percentage": "25.0" }
  ],
  "statuses": [
    { "code": "OPEN", "count": 2, "percentage": "25.0" },
    { "code": "CLOSED", "count": 4, "percentage": "50.0" },
    { "code": "DISCARDED", "count": 1, "percentage": "12.5" }
  ],
  "satisfaction": {
    "closed_tickets": 4,
    "scored_tickets": 4,
    "average_score": "3.75",
    "distribution": [
      { "score": 1, "label": "Very dissatisfied", "count": 0 },
      { "score": 2, "label": "Dissatisfied", "count": 1 },
      { "score": 3, "label": "Neutral", "count": 0 },
      { "score": 4, "label": "Satisfied", "count": 2 },
      { "score": 5, "label": "Very satisfied", "count": 1 }
    ]
  },
  "export": {
    "available": true,
    "url": "/api/incidents/results/export",
    "filename": "results.csv",
    "format": "metric,value"
  }
}
```

(Valores del fixture sintético `packages/incident-analyzer/tests/fixtures/incidents-synthetic.csv`.)

Garantías del contrato:

- Siempre las **7 reglas, 5 categorías, 3 estados y puntuaciones 1–5**, en el orden del núcleo (el del documento de contexto), aunque valgan 0.
- `invalid_records` cuenta filas; `invalid_breakdown` cuenta activaciones de regla (una fila puede activar varias), así que la suma del desglose puede ser mayor que `invalid_records`.
- Los conteos de `statuses` pueden sumar menos que `valid_records`: un válido con un status fuera de `OPEN`/`CLOSED`/`DISCARDED` no invalida la fila (D3) ni aparece en el desglose.
- Etiquetas (`label`) y códigos vienen del núcleo: el frontend no debe duplicarlos.
- **Nunca** contiene filas ni valores de registros: ni `customer_email`, ni `description`, `ticket_id`, `agent_id` o `client_company`. Tampoco el nombre del archivo subido.

### 3.2 `GET /api/incidents/results/export`

Devuelve el último análisis correcto del proceso como CSV.

| | |
|---|---|
| Estado | `200` |
| `Content-Type` | `text/csv; charset=utf-8` |
| `Content-Disposition` | `attachment; filename="results.csv"` |
| `X-Analysis-Id` | `analysis_id` del análisis exportado (expuesto por CORS para que el frontend lo lea) |
| `Cache-Control` | `no-store` (la URL es fija y el contenido cambia con cada análisis) |
| Cuerpo | `render_results_csv(AnalysisResult)` del núcleo: **byte a byte** lo mismo que escribe la CLI en `results.csv` (`metric,value`, una métrica por fila, CRLF) |

Sin análisis previo: `404` `{"detail": "no analysis available yet", "code": "no_analysis"}`.

Sin cuerpo JSON: la ruta declara `response_model=None` y documenta en OpenAPI (`responses=`) el `200 text/csv` y sus tres cabeceras (auditoría de serialización, [`docs/serialization-audit.md`](../../docs/serialization-audit.md), D7).

### 3.3 `GET /health`

`200` `{"status": "ok"}` (`HealthResponse`, `status: Literal["ok"]`). Técnico, fuera de `/api`, sin datos. Lo usa el healthcheck de Docker (`docker-compose.yml`).

---

## 4. Errores

Formato único: `{"detail": ..., "code": "..."}`.

| HTTP | `code` | Cuándo | `detail` |
|---|---|---|---|
| 400 | `invalid_csv` | archivo vacío, sin cabecera, faltan columnas, no es UTF-8, CSV ilegible | mensaje del núcleo (solo nombres de columna o números de fila) |
| 401 | `not_authenticated` | ruta protegida sin token, con token mal formado, firma inválida, expirado o de un usuario inexistente (Parte C). Cabecera `WWW-Authenticate: Bearer` | `could not validate credentials` |
| 401 | `invalid_credentials` | `POST /auth/login` con email o contraseña incorrectos (Parte C) | `incorrect email or password` |
| 403 | `forbidden` | autenticado sin permiso: otro usuario sin ser admin, cambio de `role` sin ser admin, `GET /users` sin ser admin (Parte C) | texto fijo |
| 404 | `no_analysis` | export sin análisis previo | `no analysis available yet` |
| 404 | `supplier_not_found` | `/suppliers/{id}` con un id que no existe (Parte B) | `supplier not found` |
| 404 | `user_not_found` / `profile_not_found` | usuario o perfil inexistente, solo visible para quien tiene permiso (Parte C) | `user not found` / `profile not found` |
| 400 | `validation_error` / `invalid_status_transition` | solo rutas del gestor de incidencias (Parte E, §31): lista `{field, error, message}` | ver §31 |
| 404 | `incident_not_found` | `/api/incidents/{id}` con un UUID que no existe (Parte E) | `incident not found` |
| 400 | `insufficient_stock` / `office_mismatch` | inventario: salida mayor que el stock, u orden con otra oficina que la del activo (Parte F, §38) | mensaje literal del CONTEXT / texto fijo |
| 404 | `asset_not_found` | inventario: activo inexistente (Parte F) | `asset not found` |
| 409 | `sku_already_exists` | inventario: SKU ya registrado (Parte F) | `an asset with this sku already exists` (no repite el SKU) |
| 409 | `email_already_registered` | alta o cambio a un email ya registrado (Parte C) | `email already registered` (no repite el email) |
| 404 | `week_not_computed` / `pipeline_run_not_found` | reporte de negocio: ninguna corrida completada cubre la semana / el pipeline aún no ha corrido (Parte I, §52) | `no completed pipeline run covers this week` / `the pipeline has not run yet` |
| 409 | `pipeline_run_in_progress` | `POST /reporting/pipeline-runs` con una corrida en marcha o programada (Parte I) | `a pipeline run is already in progress` |
| 503 | `pipeline_unavailable` | `POST /reporting/pipeline-runs` sin `PIPELINE_PREFECT_API_URL` o con el servidor de Prefect caído (Parte I) | `the pipeline orchestrator is not available` — nunca la URL |
| 404 | `task_not_found` | `GET /tasks/{id}` con un id que no existe, caducó, no es un UUID o es de otro usuario (Parte J, §56) | `task not found` |
| 503 | `task_queue_unavailable` | `GET /telemetry/report` o `GET /tasks/{id}` sin `REDIS_URL` o con Redis o el broker caídos (Parte J) | `the task queue is not available` — nunca la URL |
| 503 | `knowledge_not_configured` / `knowledge_rate_limited` / `knowledge_timeout` / `knowledge_unavailable` / `knowledge_generation_failed` | `POST /knowledge/query`: falta configuración del RAG, el proveedor limita la frecuencia (con `Retry-After: 60`), no responde a tiempo, el proveedor o Qdrant no están disponibles, o el modelo no genera una respuesta válida (Parte K, §61) | mensaje fijo **en español** (lo lee la persona de ventas) — nunca la URL, el modelo, la clase ni el mensaje de la excepción |
| 404 | `not_found` | ruta inexistente | `Not Found` |
| 405 | `method_not_allowed` | método no soportado; incluye la cabecera `Allow` con los métodos permitidos | `Method Not Allowed` |
| 413 | `file_too_large` | **body HTTP** mayor que `MAX_UPLOAD_BYTES` (por `Content-Length` o contando bytes en streaming si no hay `Content-Length`) | `request body exceeds the <N> bytes limit` |
| 415 | `unsupported_file_type` | el nombre no termina en `.csv` | `only .csv files are accepted` (no repite el nombre) |
| 422 | `validation_error` | falta el campo `file`, otro nombre de campo, cuerpo JSON, `file` enviado como texto | lista de `{loc, msg, type}`. Se eliminan `input`, `ctx` y `url` del formato nativo de FastAPI |
| 400 | `bad_request` | multipart ilegible (error del parser de Starlette) | `Bad Request` |
| 503 | `storage_unavailable` | un archivo TinyDB (`SUPPLIERS_DB_PATH`, `AUTH_DB_PATH` o `INCIDENTS_DB_PATH`) no se puede abrir, leer o escribir, o no es una base válida (JSON inválido, no UTF-8, forma distinta de `{tabla: {id: documento}}`). Afecta a las Partes B, C, D y E; con `auth.json` dañado falla también toda ruta protegida, porque el token se valida contra esa base. Hallazgo A2 de la auditoría de gestión de errores (2026-10-09), implementado el 2026-10-10 a petición del usuario. **Parte F:** también cuando la base PostgreSQL del inventario no responde (`OperationalError`, `InterfaceError` o `TimeoutError` de SQLAlchemy; log `storage inventory is unavailable: <Clase>`, §38) | `storage is temporarily unavailable` — nunca la ruta del archivo ni el mensaje de la excepción |
| 500 | `internal_error` | cualquier excepción no prevista | `internal server error` — sin mensaje, tipo ni traza |

---

## 5. Privacidad (obligatoria)

- **Datos de registros:** la API solo maneja `AnalysisResult`, que contiene conteos, enums y etiquetas fijas. No hay forma de que un valor de una fila llegue a una respuesta.
- **Errores:** los `detail` son textos fijos o mensajes del núcleo que solo citan columnas y números de fila. El 422 no reproduce lo enviado (`input`/`ctx`/`url` eliminados). El 415 no repite el nombre del archivo.
- **500:** un middleware propio captura la excepción y responde el cuerpo fijo. **No** se usa `exception_handler(Exception)`, porque Starlette relanza la excepción tras ejecutarlo y el servidor registraría la traza con su mensaje. Solo se registra el **nombre de la clase** de la excepción.
- **503 de almacenamiento:** lo produce `GuardedJSONStorage` (`app/core/storage.py`), el storage de TinyDB de los tres repositorios. Captura solo los fallos del archivo (`OSError` al abrir, leer, escribir o cerrar; `JSONDecodeError` y `UnicodeDecodeError` al leer; JSON con otra forma) y lanza el error **fuera** del `except`, sin `__cause__` ni `__context__`: un `JSONDecodeError` guarda en `.doc` el archivo entero (emails, hashes). Registra solo el nombre del almacén (`suppliers`, `auth`, `incidents`) y la clase de la excepción (`log_storage_failure` en `core/errors.py`). Los errores del resto de la operación (Pydantic, reglas de nexova_shared, transiciones) no pasan por el storage y siguen siendo 422, 400 o 500.
- **Logs:** no se registran bodies, filas ni mensajes de excepción. El access log de uvicorn registra método, ruta y estado.
- **Disco:** con el límite por defecto (1 MiB) el upload nunca pasa a un archivo temporal. Si se sube `MAX_UPLOAD_BYTES` por encima de 1 MiB, Starlette puede volcar a disco temporal el archivo durante la petición.
- **Estado:** el último resultado guarda solo `AnalysisResult` + `analysis_id` + `analyzed_at`. Ni el CSV ni sus bytes.

---

## 6. Estado del último análisis

`LastResultStore` (en memoria, `threading.Lock`), creado por `create_app()` en `app.state`.

- **Qué guarda:** **el último análisis que termina correctamente.** Un POST que falla (400, 413, 415, 422, 500) no lo modifica. Con peticiones concurrentes gana la que *termina* después, no la que empezó después (no se ordena por hora de inicio).
- **No es persistencia:** se pierde al reiniciar el proceso.
- **Global al proceso**, no por usuario: cualquier análisis correcto posterior (de cualquiera) reemplaza al anterior. `X-Analysis-Id` permite comprobar qué análisis se descarga.
- **Un único worker:** con varios workers cada proceso tendría su propio "último análisis".
- Sustituible por persistencia sin tocar el router: el servicio solo usa `save()` y `latest()`.

---

## 7. Configuración

Variables de entorno del proceso (la API no carga archivos `.env` por sí sola; se pasan con `uv run --env-file .env …`, ver `.env.example`):

| Variable | Por defecto | Validación |
|---|---|---|
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000` | lista separada por comas; `*` se rechaza al arrancar |
| `MAX_UPLOAD_BYTES` | `1048576` | entero > 0; se valida al arrancar. Límite del **body HTTP completo**, no del CSV (§3.1) |
| `SUPPLIERS_DB_PATH` | `services/api/data/suppliers.json` | ruta del archivo TinyDB del directorio de proveedores (Parte B). La usan la API y el seeder |
| `JWT_SECRET_KEY` | **ninguno (obligatoria)** | clave HS256, ≥ 32 caracteres; sin ella la API no arranca (Parte C) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | **ninguno (obligatoria)** | entero entre 1 y 525600; sin ella o fuera de rango la API no arranca (Parte C). El máximo (1 año) es un **tope técnico**: por encima, la fecha de expiración se sale del rango de `datetime` y cada login fallaba. **No es una política de sesión**: ningún documento fija la duración máxima, que decide el CTO |
| `AUTH_DB_PATH` | `services/api/data/auth.json` | archivo TinyDB de `User` y `Profile` (Parte C). La usan la API y `create-admin` |
| `DATABASE_URL` | **ninguno (obligatoria)** | base PostgreSQL (Supabase) del inventario (Parte F). Desde el entorno solo se aceptan `postgresql://` y `postgresql+psycopg2://`; sin ella o con otro esquema, la API no arranca. El mensaje nunca repite la URL, y `repr(Settings)` no la muestra. La usan la API y `seed-inventory` |
| `INCIDENTS_DB_PATH` | `services/api/data/incidents.json` | archivo TinyDB del gestor centralizado de incidencias (tablas `incidents` y `seed_keys`). Lo usan el repositorio `app/modules/incident_manager/` y `scripts/seed_incidents.py`. Rutas en la Parte E |
| `REQUEST_TIMING_LOG` | `true` | `true`/`1`/`yes`/`on` o `false`/`0`/`no`/`off` (sin distinguir mayúsculas); otro valor no arranca. Con `false`, sin middleware de timing (Parte G, §44) |
| `TELEMETRY_ENDPOINT` | vacío | opcional; URL absoluta http(s) o path que empieza por `/`. Declarada para fijar el patrón del ticket de captura: **hoy no se usa** (el colector está siempre en `POST /telemetry/events`, Parte H) |
| `INVENTORY_DEFAULT_MIN_STOCK` | `5` | entero ≥ 0. Mínimo de stock con el que se calcula el cruce de `stock_threshold_triggered`, igual para todos los activos hasta que exista un mínimo por activo (P2 del plan de telemetría). Va en la respuesta 201 de las salidas (Parte F, §37) |
| `TELEMETRY_SUPPLIER_KEY` | vacío | opcional; ≥ 32 caracteres. Clave del HMAC-SHA256 del proveedor (`supplier_key`, P9). Es un secreto: nunca en `repr` ni en un log. Sin ella, `supplier_key` es `null` |
| `TELEMETRY_COST_VARIANCE_THRESHOLD_PCT` | `10` | número > 0 y ≤ 1000. Umbral de la variación del coste unitario (P10, D3 del plan) |
| `TELEMETRY_COST_VARIANCE_WINDOW` | `3` | entero de 1 a 100. Entradas anteriores con coste del mismo activo y proveedor con las que se calcula la referencia (P10) |
| `REDIS_URL` | vacío | opcional; `redis://` o `rediss://` con host, puerto y base 0–14, o la API no arranca (el mensaje nunca repite la URL; `repr(Settings)` no la muestra). Redis de la cola de tareas (Parte J): broker en esa base y resultados y metadatos en la siguiente. Sin ella, `GET /telemetry/report` y `GET /tasks/{id}` responden 503 `task_queue_unavailable` |
| `PIPELINE_PREFECT_API_URL` | vacío | opcional; `http://` o `https://`, o la API no arranca. API REST del servidor de Prefect del perfil `pipelines` (con Docker, `http://prefect-server:4200/api`). Sin ella, `POST /reporting/pipeline-runs` responde 503 `pipeline_unavailable`; las lecturas de `/reporting` funcionan igual (Parte I) |
| `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL`, `GENERATION_MODEL`, `QDRANT_URL`, `RAG_TOP_K`, `RAG_MIN_SCORE` | vacío (`RAG_TOP_K` 5, `RAG_MIN_SCORE` 0.25) | opcionales para arrancar: **no las lee `Settings`** sino `data/pipelines/knowledge_index.py` y `knowledge_rag.py`, en la primera consulta. Sin ellas (o con un valor inválido), la API arranca y solo `POST /knowledge/query` y `POST /agent/query` responden 503 `knowledge_not_configured` (Partes K y L). Declaradas en `.env.example`; con Docker, solo en `api` |
| `AGENT_TRACES_DIR` | `services/api/data/agent_traces` | carpeta del trace JSON de cada corrida de `POST /agent/query` (Parte L, §65). Ignorada por git; en Docker, dentro del montaje de `services/api/data`. Se crea al guardar el primer trace |

---

# Parte B — Directorio de proveedores

## 8. Requisitos heredados (contexto de Nexova)

Fuente: [`docs/ligthweight-storage-api.md`](../../docs/ligthweight-storage-api.md) (solicitado por Patricia Solís, HR Manager; tech lead Sergio Molina). Los nombres de campos, categorías y estados son **exactamente** los del documento.

| Requisito | Dónde se cumple |
|---|---|
| Modelo de proveedor (10 campos) | `app/models.py` (`SupplierCreate` entrada, `Supplier` documento, `SupplierRead` respuesta) |
| 9 categorías válidas (`VALID_CATEGORIES`) y 2 estados (`VALID_STATUSES`) | `app/models.py` (`SupplierCategory`, `SupplierStatus`) |
| Moneda por país: Spain → EUR, USA → USD; la API rechaza combinaciones inconsistentes | validador de modelo de `SupplierCreate` → 422 |
| Trazabilidad de tarifas: cada cambio de `monthly_rate` registra `updated_at` | `app/database.py` (`update_rate`) |
| Seeder con los 15 proveedores de `SUPPLIERS_SEED` | `app/seed.py` (`uv run seed`) |
| Renovaciones en los próximos 60 días destacadas | frontend (`uis/backoffice`), no la API |
| Suspensión controlada: los suspendidos no se eliminan | `PATCH /suppliers/{id}/status`; ver la tensión con `DELETE` en §10 |

## 9. Decisiones de implementación (tech lead, 2026-09-29; no vienen del contexto)

| ID | Decisión |
|---|---|
| D-SUP-1 | **FastAPI + TinyDB + Pydantic** (decisión del tech lead; se migrará a Postgres cuando exista el ORM). Dependencia nueva autorizada: `tinydb>=4.9,<4.10` |
| D-SUP-2 | Rutas `/suppliers…` **sin** prefijo `/api`, tal como las define el brief del proyecto. Conviven con `/api/incidents/*` en la misma app |
| D-SUP-3 | Archivos con los nombres del brief dentro del paquete existente `app/` (no se duplica la aplicación): `app/main.py`, `app/models.py`, `app/database.py`, `app/routes/suppliers.py`, `app/seed.py` |
| D-SUP-4 | `id` = `doc_id` de TinyDB (entero) |
| D-SUP-5 | `updated_at` lo genera el sistema en **UTC** al crear y en cada `PATCH …/rate`. Cambiar el estado **no** lo modifica. El cliente no puede enviarlo (422) |
| D-SUP-6 | Entrada estricta: campos desconocidos, `id` o `updated_at` en el body → 422. `monthly_rate` debe ser un número JSON (`"100"` → 422), finito y > 0 |
| D-SUP-7 | Campos obligatorios de texto (`name`): se recortan espacios y no pueden quedar vacíos |
| D-SUP-8 | Filtros `country` y `category` combinables (AND); `category` coincide si está entre las `categories` del proveedor. Un valor fuera de la lista → 422 |
| D-SUP-9 | Seeder **explícito** (`uv run seed`), nunca automático al arrancar la API. Idempotente por `name`: solo inserta los que no existen y no modifica los existentes |
| D-SUP-10 | TinyDB se abre y cierra en cada operación bajo un `threading.Lock`: cada escritura queda en disco y la API se ejecuta con **un único worker**. No ejecutar el seeder mientras la API escribe |
| D-SUP-11 | Sin validación de formato de `contact_email` ni de `notes`: el contexto solo los define como string opcional |
| D-SUP-12 | `uv.lock` versionado (preferencia del tech lead, 2026-09-29): versiones exactas reproducibles para `uv run`. Los rangos de `pyproject.toml` se mantienen para el flujo con pip |

## 10. Tensión `DELETE` ↔ "suspensión controlada"

El contexto de Nexova dice que **los proveedores suspendidos no se eliminan** (se conservan para mantener el historial). El brief del proyecto **exige** `DELETE /suppliers/{id}` y lo evalúa.

Decisión del tech lead: el endpoint existe y funciona (204 / 404), pero **el frontend no lo expone**: Patricia solo puede activar o suspender. Así el historial se conserva en el uso normal y el requisito del brief se cumple. Cualquier uso de `DELETE` es una acción técnica fuera de la UI.

## 11. Modelo

| Campo | Tipo | Entrada (`POST`) | Validación |
|---|---|---|---|
| `id` | int | no se envía (422) | lo asigna TinyDB |
| `name` | string | obligatorio | no vacío tras recortar espacios |
| `country` | string | obligatorio | `"Spain"` o `"USA"` (exacto) |
| `categories` | lista de strings | obligatorio | mínimo 1; cada una de `VALID_CATEGORIES` |
| `monthly_rate` | number | obligatorio | > 0, finito, número JSON |
| `currency` | string | obligatorio | `"EUR"` o `"USD"`, coherente con `country` |
| `updated_at` | datetime ISO 8601 UTC | no se envía (422) | lo genera el sistema |
| `status` | string | obligatorio | `"active"` o `"suspended"` |
| `contract_renewal_date` | string o null | opcional | fecha real en formato `YYYY-MM-DD` |
| `contact_email` | string o null | opcional | — |
| `notes` | string o null | opcional | — |

Las respuestas incluyen siempre los 11 campos; los opcionales ausentes van como `null`. El esquema de respuesta es `SupplierRead`, distinto del de entrada (`SupplierCreate`) y del documento de TinyDB (`Supplier`): las reglas de entrada (moneda por país, formato de fecha, `strict`) no se vuelven a ejecutar al leer, así que un documento antiguo que no las cumpla se sigue listando en lugar de dar un 500. El listado usa el mismo esquema que el detalle porque la tabla del backoffice muestra los 11 campos (auditoría de serialización, [`docs/serialization-audit.md`](../../docs/serialization-audit.md), D4–D5).

## 12. Endpoints

| Método y ruta | Body | Éxito | Errores |
|---|---|---|---|
| `POST /suppliers` | `SupplierCreate` | **201** + `SupplierRead` | 422 |
| `GET /suppliers?country=&category=` | — | **200** + lista (todos si no hay filtros) | 422 (valor de filtro inválido) |
| `GET /suppliers/{id}` | — | **200** + proveedor | 404 `supplier_not_found`, 422 (id no numérico) |
| `PATCH /suppliers/{id}/rate` | `{"monthly_rate": number}` | **200** + proveedor con `updated_at` nuevo | 404, 422 (≤ 0, no numérico, campos extra) |
| `PATCH /suppliers/{id}/status` | `{"status": "active"}` o `{"status": "suspended"}` | **200** + proveedor (`updated_at` sin cambios) | 404, 422 |
| `DELETE /suppliers/{id}` | — | **204** sin cuerpo (`response_model=None`, 204 documentado) | 404 |

Errores con el formato común `{detail, code}` (§4); el 422 devuelve la lista `{loc, msg, type}` sin `input`. Cualquier ruta responde **503** `storage_unavailable` si `suppliers.json` no se puede leer o escribir o está corrupto (§4, §5).

## 13. Persistencia y CORS

- Archivo TinyDB `SUPPLIERS_DB_PATH` (por defecto `services/api/data/suppliers.json`, **ignorado por git**), tabla `suppliers`. Los datos sobreviven a reinicios de la API.
- CORS añade `PATCH` y `DELETE` a los métodos permitidos (el backoffice cambia tarifa y estado desde el navegador). Mismos orígenes explícitos que la Parte A.

## 14. Seeder

`cd services/api && uv run seed` (entry point `seed = "app.seed:main"` en `[project.scripts]`). Sin uv, con el venv del servicio: `python -m app.seed` o el ejecutable `seed` del venv.

Salida en consola: ruta de la base, **proveedores insertados**, ya existentes (omitidos) y total. Una segunda ejecución inserta 0.

---

# Parte C — Autenticación y protección de rutas (AUTH-01)

## 15. Requisitos heredados (ticket AUTH-01)

Fuente: [`docs/auth-api.md`](../../docs/auth-api.md) (ticket del tech lead; la CTO exige que ninguna ruta que modifique o exponga datos sensibles sea accesible sin sesión válida).

| Requisito | Dónde se cumple |
|---|---|
| `User` solo con credenciales (`id`, `email`, `hashed_password`, `is_active`, `role`, `created_at`) | `app/auth/models.py`, `app/auth/repository.py` |
| `Profile` uno a uno con `User` (`id`, `user_id`, `name`, `phone`, `address`) | ídem; se crea con el usuario y se borra con él |
| `role` ∈ `admin`/`manager`/`user` (`Enum`), por defecto `user` | `UserRole`; otro valor → 422 |
| Capa de servicios: crear, obtener por id, obtener por email, actualizar, eliminar | `app/auth/service.py` (`UserService`) |
| Contraseñas con `libpass[bcrypt]` (`from passlib.hash import bcrypt`), nunca en texto plano | `app/auth/security.py` |
| JWT firmado con `python-jose`, con `sub` = id de `User` y `exp` configurable | `app/auth/security.py` |
| `OAuth2PasswordBearer` + dependencia `get_current_user` (401 si algo falla) | `app/auth/dependencies.py` |
| Rutas bajo `/auth`, `/users` y `/profiles` | `app/routes/{auth,users,profiles}.py` |
| ≥ 5 rutas existentes protegidas | las 8 de las Partes A y B (§20) |
| 401 sin autenticación válida, 403 con recurso ajeno | §21 |
| `User`/`Profile` solo en TinyDB, también tras introducir Supabase/PostgreSQL | §17 |

## 16. Decisiones de implementación (tech lead, 2026-09-30)

| ID | Decisión |
|---|---|
| D-AUTH-1 | Dependencias nuevas autorizadas por el ticket: `libpass[bcrypt]>=1.9.3,<1.10` (instala `bcrypt` 5) y `python-jose[cryptography]>=3.5,<3.6` (el extra lo pide la especificación; instala `cryptography` como backend aunque HS256 no lo necesita). Sin `python-dotenv` ni `email-validator` |
| D-AUTH-2 | `User.id` y `Profile.id` son **UUID v4** generados por el sistema y guardados como campo del documento (string). **No** se usa el `doc_id` entero de TinyDB (a diferencia de los proveedores, D-SUP-4): el id es estable, viaja en el JWT como `sub` y otros módulos lo guardarán como `user_uuid`. No afecta a ningún contrato existente: ningún dato de proveedores ni de incidentes referencia usuarios |
| D-AUTH-3 | Login con `OAuth2PasswordRequestForm` (formulario `application/x-www-form-urlencoded`): el campo `username` es el **email**. Así funciona el botón *Authorize* de `/docs`. No hay variante JSON |
| D-AUTH-4 | `JWT_SECRET_KEY` (≥ 32 caracteres) y `ACCESS_TOKEN_EXPIRE_MINUTES` **sin valor por defecto**: `create_app()` lanza `ConfigError` si faltan, así que la API no arranca. El seeder y `create-admin` no las necesitan |
| D-AUTH-5 | Algoritmo `HS256`. Claims: `sub`, `sid`, `iat`, `exp`. Al decodificar se exigen firma válida, algoritmo `HS256` (se rechaza `alg: none`), `sub` y `exp` no vencido. `sid` (UUID v4, nuevo en cada login) lo añadió el ticket de captura de telemetría (P4, D7 del plan): es el `sessionId` de los eventos y **no se usa para autenticar**; un token anterior no lo tiene y sigue siendo válido |
| D-AUTH-6 | Email normalizado (recortado y en minúsculas) y validado sin regex ni dependencias: una sola `@`, parte local y dominio no vacíos, dominio con punto interior y sin espacios. Máximo 254 caracteres |
| D-AUTH-7 | Contraseña: mínimo 8 caracteres y **máximo 72 bytes UTF-8** (límite de bcrypt), validado antes del hash (422). No se trunca en silencio. Sin bytes NUL (bcrypt los rechaza): 422 al validar, y en el login o como contraseña actual no se comparan (misma respuesta que una contraseña incorrecta: 401 y 400) |
| D-AUTH-8 | `POST /users` es público y **no acepta `role`**: `UserCreate` = `email`, `password`, `name`, `phone`, `address`; enviar `role` (con cualquier valor) → 422. El backend fija siempre `role=user`. Los roles los asigna un admin con `PUT /users/{id}` (valor fuera del `Enum` → 422); el primer admin se crea con `create-admin` |
| D-AUTH-9 | Primer admin con el comando explícito `uv run create-admin` (patrón de `uv run seed`); contraseña interactiva y oculta (`getpass`), nunca por argumento |
| D-AUTH-10 | TinyDB propio en `AUTH_DB_PATH` (por defecto `services/api/data/auth.json`, ignorado por git), tablas `users` y `profiles`. Mismo patrón que D-SUP-10 (lock + abrir/cerrar por operación, un worker) |
| D-AUTH-11 | Las 8 rutas existentes se protegen a nivel de router (`include_router(..., dependencies=[Depends(get_current_user)])`): cualquier ruta nueva de esos routers queda protegida por defecto. Sin permisos por rol en ellas (basta un token válido) |
| D-AUTH-12 | CORS añade solo la cabecera `Authorization` a `allow_headers`. **No** se añade `PUT` a los métodos en AUTH-01 (ver §22). *Actualizado en AUTH-02 (2026-10-02): `PUT` ya está permitido para `PUT /profiles/me` desde el navegador* |
| D-AUTH-13 | `PUT /users/{id}` y `PUT /profiles/me` actualizan solo los campos enviados (semántica parcial). Cuerpo vacío → 200 sin cambios. *Actualizado en AUTH-03 (2026-10-06, hallazgo H-1 de la auditoría de seguridad): en `PUT /users/{id}`, `password` solo lo puede enviar un admin; un `user`/`manager` recibe 403 y no se aplica ningún campo de la petición. Los usuarios que no son admin cambian su contraseña con `POST /auth/change-password` (Parte D), que exige la actual* |

## 17. Modelo y almacenamiento

`User` (tabla `users`):

| Campo | Tipo | Entrada | Notas |
|---|---|---|---|
| `id` | UUID (string) | nunca (422) | lo genera el sistema; es el `sub` del JWT y el futuro `user_uuid` |
| `email` | string | `POST`/`PUT` | normalizado a minúsculas; único (409) |
| `hashed_password` | string bcrypt (`$2b$12$…`) | nunca (422) | se envía `password` y se guarda solo el hash. **Nunca sale en una respuesta** |
| `is_active` | bool | nunca (422) | `true` al crear; un usuario inactivo no puede hacer login ni usar su token |
| `role` | `admin` \| `manager` \| `user` | solo `PUT` de un admin (D-AUTH-8, §21) | `user` en todo registro público |
| `created_at` | datetime ISO 8601 UTC | nunca (422) | lo genera el sistema |

`Profile` (tabla `profiles`): `id` (UUID), `user_id` (= `User.id`), `name`, `phone`, `address` (strings opcionales, recortados, máx. 200 caracteres). Se crea en la misma operación que el usuario (con los campos opcionales de `POST /users` o vacío) y se borra con él: nunca hay un perfil sin usuario. `id` y `user_id` son internos: ninguna respuesta los incluye (`ProfileRead`, §18).

**User y Profile viven solo en TinyDB**, ahora y después de introducir Supabase/PostgreSQL: no existen ni se deben crear tablas de usuarios ni de perfiles en PostgreSQL. Las tablas PostgreSQL de otros módulos guardarán únicamente el `id` de TinyDB como `user_uuid`.

## 18. Endpoints

| Método y ruta | Auth | Body | Éxito | Errores |
|---|---|---|---|---|
| `POST /users` | pública | `{email, password, name?, phone?, address?}` (`role` → 422) | **201** + `RegisteredUser` `{id}` (se crea con `role=user`) | 409, 422 |
| `GET /users` | admin | — | **200** + lista de `UserRead` | 401, 403 |
| `GET /users/{id}` | propio o admin | — | **200** + `UserRead` | 401, 403, 404 (solo admin), 422 (id no UUID) |
| `PUT /users/{id}` | propio o admin | `{email?, password?, role?}` (`password` y `role` solo admin) | **200** + `UserRead` | 401, 403 (otro usuario, o `role`/`password` sin ser admin), 404, 409, 422 |
| `DELETE /users/{id}` | propio o admin | — | **204** sin cuerpo (borra también el `Profile`; `response_model=None`, 204 documentado) | 401, 403, 404 |
| `POST /auth/login` | pública | formulario OAuth2 `username` (= email), `password` | **200** `{access_token, token_type: "bearer", expires_in}` | 401 `invalid_credentials`, 422 |
| `GET /auth/me` | token | — | **200** `CurrentUser` `{id, email, role, created_at, profile}` (`profile`: `ProfileRead` o `null`) | 401 |
| `GET /profiles/me` | token | — | **200** `ProfileRead` `{name, phone, address}` | 401 |
| `PUT /profiles/me` | token | `{name?, phone?, address?}` (`user_id` → 422) | **200** `ProfileRead` | 401, 422 |

Esquemas de respuesta (auditoría de serialización, [`docs/serialization-audit.md`](../../docs/serialization-audit.md), D1–D4): cada campo nombrado en el esquema y ninguno es el documento de TinyDB (`UserInDB`, `Profile`).

- `RegisteredUser` = `{id}`. El registro no reenvía el `email` (flujo no autenticado) ni campos constantes al crear (`role=user`, `is_active=true`).
- `UserRead` = `{id, email, role, is_active, created_at}`, solo en `/users` y `/users/{id}` (el propio usuario o un admin).
- `CurrentUser` = `{id, email, role, created_at, profile}`: el `email` es el del propio llamante (lo muestra la vista de perfil); sin `is_active`, que aquí sería siempre `true` (un inactivo recibe 401).
- `ProfileRead` = `{name, phone, address}`, sin `id` ni `user_id`.

Ninguna respuesta contiene `password` ni `hashed_password`.

**503 `storage_unavailable`** (§4, §5): toda ruta que lee o escribe `auth.json` lo responde si el archivo no se puede leer o escribir o está corrupto. Incluye `POST /auth/login`, `POST /users`, las rutas de la Parte D y **cualquier ruta protegida de las Partes A, B y E**, porque `get_current_user` busca el usuario del token en esa base.

## 19. JWT y `get_current_user`

- Firma HS256 con `JWT_SECRET_KEY`; `exp` = emisión + `ACCESS_TOKEN_EXPIRE_MINUTES`.
- `get_current_user` (en `app/auth/dependencies.py`): lee `Authorization: Bearer <token>` con `OAuth2PasswordBearer(tokenUrl="/auth/login")`, decodifica y valida (firma, algoritmo, `sub`, `exp`), busca el usuario por `sub` en TinyDB y lo devuelve. Cualquier fallo (sin cabecera, esquema distinto de `Bearer`, token mal formado, firma de otra clave, expirado, sin `sub`/`exp`, usuario borrado o inactivo) → **401** `not_authenticated` con `WWW-Authenticate: Bearer`.
- Login fallido: mismo mensaje si el email no existe o la contraseña no coincide; si el email no existe se verifica igualmente contra un hash ficticio para no revelar qué emails están registrados por el tiempo de respuesta.
- Los tokens son sin estado: cambiar la contraseña o el rol **no** invalida los tokens ya emitidos hasta que expiran (sí lo hace borrar el usuario).

## 20. Rutas protegidas y públicas

Protegidas (JWT obligatorio, cualquier rol): `POST /suppliers`, `GET /suppliers`, `GET /suppliers/{id}`, `PATCH /suppliers/{id}/rate`, `PATCH /suppliers/{id}/status`, `DELETE /suppliers/{id}`, `POST /api/incidents/analyze`, `GET /api/incidents/results/export`, las 5 del gestor de incidencias (Parte E: `POST`/`GET /api/incidents`, `GET /api/incidents/summary`, `GET /api/incidents/{id}`, `PATCH /api/incidents/{id}/status`); además `GET /users`, `GET`/`PUT`/`DELETE /users/{id}`, `GET /auth/me`, `GET`/`PUT /profiles/me`.

Públicas: `GET /health`, `GET /docs` (y `/openapi.json`, `/redoc`), `POST /auth/login`, `POST /users`; desde AUTH-03, `POST /auth/forgot-password` y `POST /auth/reset-password` (`POST /auth/change-password` exige token, Parte D).

## 21. 401 frente a 403 y matriz de permisos

- **401**: no hay autenticación válida (ver §19). Nunca se usa para un usuario autenticado sin permiso.
- **403**: token válido, pero el recurso no es suyo o la acción exige admin. Un no-admin recibe 403 al pedir otro id **exista o no** (no se revela qué ids existen); un admin recibe 404 si no existe.

| Acción | `user` / `manager` | `admin` | Sin token |
|---|---|---|---|
| `POST /users` (crea siempre `role=user`; `role` en el body → 422) | ✓ | ✓ | ✓ |
| `GET /users` | 403 | ✓ | 401 |
| `GET /users/{id}` propio | ✓ | ✓ | 401 |
| `GET /users/{id}` ajeno | 403 | ✓ | 401 |
| `PUT /users/{id}` propio: `email` | ✓ | ✓ | 401 |
| `PUT /users/{id}` con `password` (propio o ajeno) | 403 → usar `POST /auth/change-password` | ✓ | 401 |
| `PUT /users/{id}` con `role` | 403 | ✓ | 401 |
| `PUT /users/{id}` ajeno | 403 | ✓ | 401 |
| `DELETE /users/{id}` propio | ✓ | ✓ | 401 |
| `DELETE /users/{id}` ajeno | 403 | ✓ | 401 |
| `GET /auth/me`, `GET`/`PUT /profiles/me` | ✓ (el suyo) | ✓ (el suyo) | 401 |
| 8 rutas de proveedores e incidentes | ✓ | ✓ | 401 |

`manager` tiene hoy los mismos permisos que `user`: el ticket no pide permisos distintos por rol.

Desde AUTH-03 (H-1), cambiar la propia contraseña sin ser admin solo es posible con `POST /auth/change-password` (contraseña actual obligatorio, §25). Un admin conserva la capacidad de AUTH-01 de fijar la contraseña de cualquier usuario con `PUT /users/{id}` (residual en §27).

## 22. Pendiente / fuera de alcance (no bloquea AUTH-01)

- ~~**CORS:** los métodos CORS siguen siendo `GET`/`POST`/`PATCH`/`DELETE`~~ — **resuelto en AUTH-02 (2026-10-02, [`docs/auth-frontend.md`](../../docs/auth-frontend.md))**: CORS permite `GET`/`POST`/`PATCH`/`PUT`/`DELETE` (cualquier otro método → preflight 400); `test_errors.py` comprueba `PUT` desde el origen del frontend y que un método no declarado (`TRACE`) se rechaza.
- ~~**Frontend:** `/suppliers` e `/incidents` del backoffice responden 401 hasta que envíe el token~~ — **resuelto en AUTH-02**: el backoffice y el tracker envían `Authorization: Bearer <token>` (token en `localStorage`) y redirigen a `/login` sin sesión o ante un 401.
- **Mejoras futuras de tokens (fuera de alcance):** refresh tokens, revocación/blacklist e invalidación de los tokens emitidos al cambiar la contraseña. Hoy un token sigue siendo válido hasta su `exp` aunque cambie la contraseña o el rol; no es un bloqueo para este ticket. *AUTH-03 (2026-10-05) tampoco lo cambia: restablecer o cambiar la contraseña no cierra las sesiones abiertas (§27).*
- Sin bloqueo por intentos fallidos ni forma de desactivar usuarios por API (`is_active` solo se puede cambiar en la base).
- Un admin puede quitarse su propio rol o borrarse aunque sea el último admin; se recupera con `uv run create-admin`.

---

# Parte D — Recuperación y cambio de contraseña (AUTH-03)

## 23. Requisitos heredados (ticket AUTH-03)

Fuente: [`docs/auth-password-reset.md`](../../docs/auth-password-reset.md) (ticket del tech lead).

| Requisito | Dónde se cumple |
|---|---|
| `POST /auth/forgot-password` acepta `{email}`, responde siempre 200 y, si el usuario existe, envía un enlace con un token de corta duración (15–60 min) | `app/routes/auth.py`, `UserService.request_password_reset`, `app/auth/email.py` |
| `POST /auth/reset-password` acepta `{token, new_password}`; valida firma/expiración/uso; hashea, actualiza e invalida el token; 400 si es inválido, expirado o usado | `UserService.reset_password`, `AuthRepository.consume_reset_token` |
| `POST /auth/change-password` con sesión, `{current_password, new_password}`; 400 si la actual es incorrecta | `UserService.change_password` |
| Email transaccional con Resend o SendGrid, con el enlace, legible en móvil | Resend (D-PWD-1), texto plano (§25) |
| API key solo en variables de entorno, documentada | `RESEND_API_KEY` en `.env.example` y README |
| Opcional elegido: registro de auditoría (timestamp, IP) | tabla `password_audit` (§26) |

## 24. Decisiones de implementación (2026-10-05)

| ID | Decisión |
|---|---|
| D-PWD-1 | Proveedor **Resend** (elegido por el usuario; el ticket permite Resend o SendGrid). Se llama a `POST https://api.resend.com/emails` con `urllib` de la librería estándar: **sin dependencias nuevas** (ni SDK de Resend ni `requests`). `User-Agent` propio (Cloudflare puede rechazar el de `urllib`) |
| D-PWD-2 | Token de restablecimiento **opaco**, no JWT: `secrets.token_urlsafe(32)` (256 bits). En TinyDB solo se guarda su **SHA-256** (tabla `password_reset_tokens`); el token en claro solo viaja en el enlace. Un JWT con `exp` no se puede invalidar tras usarlo (lo advierte el ticket) |
| D-PWD-3 | Vigencia `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES`, por defecto **30**, admitida entre **15 y 60** (rango del ticket); fuera de rango → `ConfigError` al arrancar |
| D-PWD-4 | Un solo uso: validar, cambiar la contraseña y marcar `used_at` ocurre en una única operación bajo el lock del repositorio. Un enlace nuevo invalida los pendientes del mismo usuario; un reset correcto o un cambio de contraseña también. Los tokens caducados se borran al emitir uno nuevo |
| D-PWD-5 | Un único error `400 invalid_reset_token` para token desconocido, caducado o ya usado (el motivo solo queda en la auditoría) |
| D-PWD-6 | `forgot-password` responde **200 con el mismo cuerpo** exista o no el email (también para usuarios inactivos, que no reciben email). El envío se hace en una **tarea en segundo plano** (después de responder): el tiempo de respuesta no depende de si hubo email y un fallo del proveedor no cambia la respuesta (solo se registra el nombre de la clase del error) |
| D-PWD-7 | `change-password` con contraseña actual incorrecta → **400** `incorrect_password`, no 401: la sesión es válida y un 401 haría que el frontend la cerrase |
| D-PWD-8 | Email opcional al arrancar: `RESEND_API_KEY`, `EMAIL_FROM` y `PASSWORD_RESET_URL` van juntas (todas o ninguna; si no → `ConfigError`). Sin ellas la API arranca, `forgot-password` sigue respondiendo 200 y el fallo de envío queda registrado como `EmailNotConfiguredError` |
| D-PWD-9 | El enlace se construye con `PASSWORD_RESET_URL` (URL absoluta del frontend, p. ej. `http://localhost:3000/reset-password`) + `?token=…`. **Nunca** se toma de la petición (evita enlaces manipulados). Una sola URL: en local apunta al backoffice |
| D-PWD-10 | La contraseña nueva sigue las reglas de AUTH-01 (8 caracteres mínimo, 72 bytes máximo; 422). No se exige que sea distinta de la actual |
| D-PWD-11 | Auditoría (opcional del ticket) en la tabla `password_audit` del mismo `auth.json`: evento, `user_id` (o `null`), IP del cliente directo (`request.client.host`, sin leer `X-Forwarded-For`), motivo y `created_at`. Nunca el email, el token ni contraseñas. Sin endpoint de lectura ni política de retención (§27) |
| D-PWD-12 | **Corrección H-1 (auditoría de seguridad, 2026-10-06):** `PUT /users/{id}` ya no acepta `password` de un usuario que no sea admin (403 `forbidden`, sin aplicar ningún campo), así que no se puede esquivar la contraseña actual que exige `POST /auth/change-password`. Admin sin cambios (D-AUTH-13, §21) |

## 25. Endpoints

| Método y ruta | Auth | Body | Éxito | Errores |
|---|---|---|---|---|
| `POST /auth/forgot-password` | pública | `{email}` | **200** `{"detail": "if that email is registered, a reset link has been sent"}` (siempre el mismo) | 422 (email mal formado o campos extra) |
| `POST /auth/reset-password` | pública | `{token, new_password}` | **200** `{"detail": "password updated"}` | **400** `invalid_reset_token`, 422 |
| `POST /auth/change-password` | token | `{current_password, new_password}` | **200** `{"detail": "password updated"}` | **400** `incorrect_password`, 401, 422 |

Email enviado (texto plano, legible en móvil: líneas cortas y el enlace solo en su línea): asunto "Restablece tu contraseña de Nexova", el enlace `PASSWORD_RESET_URL?token=<token>`, la vigencia en minutos y el aviso de ignorarlo si no se pidió.

## 26. Almacenamiento

En `AUTH_DB_PATH` (el mismo archivo que `users` y `profiles`):

- `password_reset_tokens`: `id` (UUID), `user_id`, `token_hash` (SHA-256 hex), `created_at`, `expires_at`, `used_at` (`null` hasta usarse).
- `password_audit`: `id`, `event` (`reset_requested`, `reset_completed`, `reset_rejected`, `password_changed`, `password_change_rejected`), `user_id` (`null` si el email no existe), `ip`, `reason` (`unknown_email`; `unknown`/`expired`/`used` en `reset_rejected`; si no, `null`), `created_at`.

## 27. Pendiente / fuera de alcance (no bloquea AUTH-03)

- **Sesiones abiertas:** restablecer o cambiar la contraseña no invalida los JWT ya emitidos (igual que §19 y §22).
- **Contraseña fijada por un admin (`PUT /users/{id}` con `password`, capacidad de AUTH-01):** no exige la contraseña actual (tampoco para la del propio admin), no invalida los enlaces de restablecimiento pendientes del usuario afectado y no se registra en `password_audit`. Riesgo residual aceptado tras H-1; cambiarlo es una decisión aparte.
- **Rate limiting** de `forgot-password` (opcional del ticket, no elegido): hoy se puede pedir un enlace tantas veces como se quiera; cada petición invalida el anterior.
- **Plantilla HTML** del email (opcional del ticket, no elegido): solo texto plano.
- **Auditoría:** sin endpoint de consulta ni retención definida; las IP son datos personales.
- **Remitente de desarrollo:** con el remitente de onboarding de Resend (`onboarding@resend.dev`) solo se puede enviar a la dirección de la cuenta de Resend; para otros destinatarios hace falta verificar un dominio propio.

---

# Parte E — Gestor centralizado de incidencias

## 28. Requisitos heredados (enunciado del proyecto + CONTEXT)

Fuentes, por orden: el enunciado del proyecto (pegado por el usuario en la sesión del 2026-10-07; no está versionado) y [`docs/centralized-incident-manager.md`](../../docs/centralized-incident-manager.md) (CONTEXT: vocabulario, mapeos y conteos esperados). El vocabulario, las reglas de campos, el ciclo de vida y el mapeo del CSV viven en [`packages/shared`](../../packages/shared/README.md) (`nexova_shared.incidents`); la API no repite ningún valor (`tests/test_architecture.py`).

| Requisito | Dónde se cumple |
|---|---|
| Modelo `Incident` (`id`, `title`, `description`, `category`, `status`, `origin`, `branch`, `created_at`, `updated_at`) con obligatorios y valores permitidos | `nexova_shared.incidents` (reglas) + `app/modules/incident_manager/models.py` y `repository.py` |
| `POST /api/incidents`: valida todos los campos y responde 400 con un mensaje descriptivo | `router.py` → `validate_incident_fields` |
| `GET /api/incidents` con filtros opcionales `status`, `origin`, `branch`, `category` | `router.py` → `validate_filters` → `IncidentRepository.find` |
| `GET /api/incidents/{id}` con 404 si no existe | `router.py` |
| `PATCH /api/incidents/{id}/status`: solo el estado, con transiciones coherentes con el ciclo de vida; las no permitidas → 400 | `validate_status_change` + `check_transition` (en `IncidentRepository.change_status`) |
| `GET /api/incidents/summary`: totales por estado, categoría, origen y sede, también con la base vacía | `IncidentRepository.summary` |
| 500 genérico sin traza; validación → 400 con el campo identificado; lecturas sin fallo con la base vacía | `InternalErrorMiddleware` (§5) + `IncidentManagerRoute` (§31) + repositorio |
| Seed del CSV histórico con `origin = customer`, transformaciones del CONTEXT, inválidos reportados, idempotente | `scripts/seed_incidents.py` (README, sección del gestor) |

## 29. Decisiones de implementación (usuario, 2026-10-07; P4-1…P4-13)

Las tomó **el usuario** al aprobar el plan del proyecto. No han sido revisadas ni aprobadas por el tech lead ni por la CTO.

| ID | Decisión |
|---|---|
| P4-1 | La validación del CSV se movió de `packages/incident-analyzer` a `packages/shared` (`nexova_shared.incident_csv`); el analizador la reexporta sin cambios. El modelo del gestor también vive allí (`nexova_shared.incidents`). La API y el seed la reutilizan sin duplicarla |
| P4-2 | La validación de **este router** responde **400** con `{"code": "validation_error", "detail": [{"field", "error", "message"}]}` (un elemento por problema, todos a la vez). También un body que no es JSON o no es un objeto. El 422 del resto de la API (proveedores, auth, analizador) **no cambia** |
| P4-3 | Router propio (`app/modules/incident_manager/router.py`) con el mismo prefijo `/api/incidents` que el analizador, incluido después de él. Las rutas con id usan el convertidor `{incident_id:uuid}` de Starlette: un segmento que no es un UUID no coincide, así que `GET /api/incidents/analyze` sigue en 405 (`Allow: POST`) y cualquier otro id mal formado responde 404. `/summary` se declara antes que `/{incident_id}` |
| P4-4 | TinyDB + Pydantic, sin dependencias nuevas. Archivo `INCIDENTS_DB_PATH` (§7). `id` UUID v4 generado por el repositorio (como `User.id`, D-AUTH-2; no el `doc_id` entero de proveedores) |
| P4-5 | Idempotencia del seed en la tabla `seed_keys`, fuera del modelo. **Solo guarda el SHA-256** de la clave de origen (`ticket_id`, o `title + created_at` si falta) y el `id` de la incidencia: el CONTEXT dice que `ticket_id` no se almacena |
| P4-6 | El seed lee el CSV del argumento (por defecto `data/raw/incidents/incidents-nexova.csv`, ignorado por git) y se ejecuta con el venv de `services/api` |
| P4-7 | UI en `uis/backoffice` → `/incident-manager` y `/incident-manager/new` (fase F5); `/incidents` sigue siendo el analizador |
| P4-8 | Al crear, `status` es opcional y solo admite `open` (cualquier otro valor → 400 `invalid_choice`); la UI lo muestra en solo lectura. `title` ≤ 120 caracteres (el mismo recorte del seed); `description` sin máximo (el seed la copia literalmente; el límite técnico es el del body HTTP, `MAX_UPLOAD_BYTES`) |
| P4-9 | JWT obligatorio en las 5 rutas (dependencia del router, como D-AUTH-11), sin permisos por rol |
| P4-10 | El listado de la UI ofrece solo las transiciones válidas (F5); la API sigue siendo la autoridad |
| P4-11 | Valores literales en la UI; solo `branch` tiene etiquetas para mostrar (las del CONTEXT, `BRANCH_LABELS`) |
| P4-12 | `/summary` = `{total, by_status, by_category, by_origin, by_branch}` con todas las claves de cada enumerado, en el orden del CONTEXT, aunque valgan 0. El listado se ordena por `created_at` descendente (desempate por `id`) |
| P4-13 | El seed descarta y reporta aparte las filas válidas para el analizador que no se pueden mapear (`unmapped_status`, `unmapped_category`, `invalid_date`, `empty_title`) y las duplicadas dentro del archivo |

Detalles de esta implementación (no los fija ninguna fuente):

- Los textos se guardan sin espacios en los extremos; categorías, estados, orígenes y sedes se comparan exactos (sin recortar ni ignorar mayúsculas).
- `null` cuenta como campo ausente (`missing`).
- Los mensajes de error están en inglés, como el resto de la API, y **nunca repiten el valor recibido**. La UI debe elegir su propio texto por `error` y no mostrar `message`. Solo `field` puede repetir la clave enviada, si es un campo desconocido.
- Un filtro vacío (`?status=`) es un valor no permitido. Los parámetros de consulta que no son filtros se ignoran.

## 30. Endpoints

Todas exigen `Authorization: Bearer <token>` (401 `not_authenticated` sin token válido, §19). Cuerpos y respuestas en JSON.

| Método y ruta | Body | Éxito | Errores |
|---|---|---|---|
| `POST /api/incidents` | `{title, description, category, origin, branch, status?}` | **201** + `IncidentRead` (`status = open`) | 400 `validation_error` |
| `GET /api/incidents?status=&origin=&branch=&category=` | — | **200** + lista de `IncidentListItem` (sin `updated_at`; más reciente primero; `[]` si no hay) | 400 `validation_error` (valor de filtro no permitido) |
| `GET /api/incidents/summary` | — | **200** + resumen (§32) | — |
| `GET /api/incidents/{id}` | — | **200** + `IncidentRead` | 404 `incident_not_found` (UUID inexistente) · 404 `not_found` (no es un UUID) |
| `PATCH /api/incidents/{id}/status` | `{"status": "<estado>"}` (solo `status`) | **200** + incidencia con `status` y `updated_at` nuevos | 400 `validation_error` · 400 `invalid_status_transition` · 404 como el GET |

Incidencia (`IncidentRead`: detalle, alta y cambio de estado; una fila del listado, `IncidentListItem`, es lo mismo sin `updated_at`):

```json
{
  "id": "0c45f843-3f8c-4900-98a3-a3802dee688c",
  "title": "Example incident title",
  "description": "Example description of the incident.",
  "category": "technical_failure",
  "status": "open",
  "origin": "branch",
  "branch": "miami_office",
  "created_at": "2026-10-07T19:01:48.006704Z",
  "updated_at": "2026-10-07T19:01:48.006704Z"
}
```

`id`, `created_at` y `updated_at` los genera el sistema (UTC); enviarlos → 400 `unknown_field`. `updated_at` cambia con cada `PATCH …/status` correcto; `created_at` nunca.

**Esquemas (auditoría de serialización, [`docs/serialization-audit.md`](../../docs/serialization-audit.md), D4–D6 y D8):**

- **Salida:** `Incident` es el documento de TinyDB y ninguna ruta lo devuelve. Las rutas responden `IncidentRead` (los nueve campos) o, en el listado, `IncidentListItem` (sin `updated_at`, que la tabla del backoffice no usa).
- **Entrada, contrato publicado:** `IncidentCreateRequest` (`title` 1–120, `description`, `category`, `origin`, `branch`, `status` opcional y solo `open`) e `IncidentStatusChangeRequest` (`status`), ambos con `additionalProperties: false`, son lo que OpenAPI publica como cuerpo de `POST` y `PATCH …/status`.
- **Entrada, autoridad de validación:** `nexova_shared` (`validate_incident_fields`, `validate_status_change`). Esos modelos no validan: el handler sigue recibiendo el objeto JSON y lo valida `nexova_shared`, que da los códigos del 400 de §31 y es el mismo que usa el seed. Validar con Pydantic cambiaría los códigos (todo error de campo saldría como `invalid_body` en `field: "body"`, y un `null` no sería `missing`) y duplicaría reglas.
- **Coherencia:** `tests/test_incident_manager_contract.py` comprueba que el esquema publicado y `nexova_shared` aceptan los mismos campos, con el mismo vocabulario y los mismos obligatorios, y que un campo no previsto responde 400 `unknown_field`.

Ciclo de vida (CONTEXT): `open → in_progress | discarded`; `in_progress → resolved | discarded`; `resolved` y `discarded` son finales. Pedir el mismo estado también es una transición no permitida.

## 31. Errores de este router

`IncidentManagerRoute` (clase de ruta del router) convierte los `RequestValidationError` de FastAPI en el 400 del gestor antes de que lleguen al handler global del 422, que sigue igual para el resto de la API. Del error de FastAPI solo se usa la ubicación: nunca `input` ni `msg`.

| HTTP | `code` | `detail` |
|---|---|---|
| 400 | `validation_error` | lista de `{field, error, message}`; `error` ∈ `missing`, `blank`, `too_long`, `invalid_type`, `invalid_choice`, `unknown_field`, `invalid_body` (con `field = "body"`: el body no es JSON, no es un objeto o falta) |
| 400 | `invalid_status_transition` | `[{"field": "status", "error": "invalid_transition", "message": "status resolved is final and cannot change"}]` |
| 401 | `not_authenticated` | `could not validate credentials` (§19) |
| 404 | `incident_not_found` | `incident not found` |
| 404 | `not_found` | `Not Found` (id que no es un UUID, como cualquier ruta inexistente) |
| 503 | `storage_unavailable` | `storage is temporarily unavailable`: `incidents.json` (o `auth.json`, al validar el token) no se puede leer o escribir o está corrupto (§4, §5). Formato común `{detail, code}`, no la lista del 400 |
| 500 | `internal_error` | `internal server error`, sin traza ni mensaje (§5) |

**OpenAPI:** las cinco rutas documentan con `responses=` sus errores reales, con ejemplos construidos con los errores de `nexova_shared` y `app/core/errors.py`: 401 y 503 (`IncidentErrorResponse`, `{detail, code}`) en todas; 400 (`IncidentValidationErrorResponse`, la lista `{field, error, message}`) en el alta, el listado y el cambio de estado (este con `validation_error` e `invalid_status_transition`); 404 (`incident_not_found` y `not_found`) en el detalle y el cambio de estado. El 422 que FastAPI añade por defecto se quita de estas rutas (`drop_native_validation_responses`, en `create_app`), porque nunca lo responden. El resto de la API conserva su 422.

Ejemplo (alta sin `branch`):

```json
{"detail": [{"field": "branch", "error": "missing", "message": "branch is required"}], "code": "validation_error"}
```

## 32. Resumen

```json
{
  "total": 0,
  "by_status": {"open": 0, "in_progress": 0, "resolved": 0, "discarded": 0},
  "by_category": {"technical_failure": 0, "process_error": 0, "client_complaint": 0, "candidate_issue": 0, "staff_issue": 0, "sla_breach": 0, "data_quality": 0, "other": 0},
  "by_origin": {"customer": 0, "branch": 0, "internal": 0},
  "by_branch": {"central": 0, "valencia_operations": 0, "miami_office": 0, "remote": 0}
}
```

Tras el seed del fixture sintético de aceptación (o del CSV real): `total` 96; `by_status` open 27 / resolved 56 / discarded 13; `by_category` technical_failure 49 / process_error 35 / client_complaint 12; `by_origin.customer` 96; `by_branch.central` 96 (lo comprueba `tests/test_incident_manager_api.py`).

## 33. Persistencia, CORS y pendiente

- TinyDB en `INCIDENTS_DB_PATH` (§7): tablas `incidents` y `seed_keys`. Mismo patrón que D-SUP-10 (lock, un worker, no ejecutar el seed mientras la API escribe). Las lecturas no crean el archivo. Un archivo ilegible o corrupto responde 503 `storage_unavailable` (§31); el seed (`scripts/seed_incidents.py`) recibe el mismo `StorageUnavailableError` y termina con código `2`, sin traceback (S1 de la auditoría, 2026-10-10).
- CORS: sin cambios (`PATCH` ya estaba permitido; `Content-Type: application/json` es una cabecera que Starlette admite siempre en el preflight).
- UI: `uis/backoffice` → `/incident-manager` (resumen + listado con filtros y cambio de estado) y `/incident-manager/new` (formulario). Reglas en [`uis/backoffice/CLAUDE.md`](../../uis/backoffice/CLAUDE.md) ("Gestor centralizado de incidencias") y uso en [`uis/backoffice/README.md`](../../uis/backoffice/README.md).
- Guía de revisión (puesta en marcha en PowerShell, salidas esperadas, trazabilidad de los requisitos y lo no verificado): [`docs/centralized-incident-manager-review.md`](../../docs/centralized-incident-manager-review.md).
- Fuera de alcance del enunciado: alertas de `sla_breach` (el filtro `?category=sla_breach` ya existe), responsables, tiempos de resolución, borrado y edición de otros campos.

---

# Parte F — Inventario de equipos y materiales (Hito 5)

## 34. Requisitos heredados (enunciado del hito + CONTEXT)

Fuentes, por orden:

- el enunciado del Hito 5 de 4Geeks (resumido por el usuario en la sesión del 2026-10-17; no está versionado);
- [`docs/context-nexova-gestion-inventario-hito-5.md`](../../docs/context-nexova-gestion-inventario-hito-5.md) (CONTEXT; ticket NXV-0201 de Sergio Molina, CTO): nombres de entidades, campos, vocabulario, reglas de negocio, datos semilla y notas de evaluación.

| Requisito | Dónde se cumple |
|---|---|
| Dos bases usadas a propósito: TinyDB para la autenticación y las consultas de usuario, PostgreSQL (Supabase) con SQLModel para el inventario | `app/auth/` (sin cambios) y `app/modules/inventory/` |
| `DATABASE_URL` en `.env`, nunca en el código; `.env` en `.gitignore` | `app/core/config.py` (§7); `.gitignore` raíz |
| Una sola dependencia `get_db` que da una sesión SQLModel por petición vía `Depends()`; ninguna sesión global | `database.py` → `get_db` |
| `SQLModel.metadata.create_all(engine)` al iniciar la aplicación | `database.py` → `init_db`, en el lifespan |
| Modelos ORM (`table=True`) `Asset`, `AssetEntry` y `AssetExit` con los campos del CONTEXT; FK reales a `Asset`; `user_uuid` sin FK; sin modelo de usuario | `models.py` (§39) |
| Schemas de request y response en otro archivo y con otra forma; ningún endpoint devuelve un objeto ORM; `current_stock` calculado y nunca almacenado; `office` en modelos y respuestas | `schemas.py`; `response_model` en las 6 rutas |
| `APIRouter(prefix="/inventory")` con las 6 rutas | `router.py` (§37) |
| `current_stock = SUMA(entradas) − SUMA(salidas)`; nace en 0; ninguna ruta lo modifica directamente | `service.py` |
| Una salida que dejaría el stock negativo → 400 con el mensaje literal del CONTEXT, antes de escribir | `service.add_outbound_order` |
| `assigned_to` obligatorio con `allocation` y nulo con `consumption` (validación) | `OutboundOrderCreate` (422 en el campo) y `CHECK` en la base |
| Cada orden guarda el `user_uuid` del usuario autenticado (TinyDB) | `router.py` → `get_current_user` |
| Sin N+1: los datos relacionados en la misma consulta | `service.list_assets` (una consulta) y `service.list_orders` (dos consultas con JOIN) |
| Datos semilla del CONTEXT; `GET /inventory/products` refleja su neto | `seed.py` → `uv run seed-inventory` (§40) |

## 35. Decisiones de implementación (usuario, Hito 5; D1–D11 y las de F2–F4)

Las tomó **el usuario** al aprobar el plan (2026-10-17) y en la revisión de cada fase. No las han revisado el tech lead ni la CTO.

| ID | Decisión |
|---|---|
| D1 | Módulo `app/modules/inventory/` (mismo patrón que el gestor de incidencias), con equivalencia en el §36. El cliente TinyDB de auth no se mueve: el inventario lo usa a través de `get_current_user` |
| D2 | Dependencias autorizadas por el enunciado: `sqlmodel>=0.0.48,<0.0.49` y `psycopg2-binary>=2.9.13,<2.10`, añadidas con `uv add --no-sync`. Única transitiva nueva: SQLAlchemy 2.1.5. Nunca `uv sync` (desinstala `nexova-shared` y `nexova-incident-analyzer`) |
| D3 | `DATABASE_URL` obligatoria al arrancar (`require_database()`, después de `require_auth()`), con `repr=False`. El esquema se valida solo en `from_env`, así que los tests inyectan `Settings(database_url="sqlite://")`. Ningún test conecta con Supabase |
| D4 | El stock es por activo y cada activo es de una oficina: una orden con otra `office` → 400 `office_mismatch`, sin escribir. `UNIQUE` global en `sku`. `category`, `office` y `exit_type` son vocabulario cerrado (`vocabulary.py`) |
| D5 | Las 6 rutas exigen JWT. `user_uuid` = `id` del usuario de `get_current_user`; nunca se acepta en el body |
| D6 | Errores con el formato `{detail, code}` de la API (§38) |
| D7 | Una salida bloquea la fila del activo con `SELECT … FOR UPDATE` (`with_for_update`) y calcula el stock e inserta en la misma transacción. En SQLite (tests) `FOR UPDATE` no se emite: la regla se prueba de forma secuencial y el bloqueo, compilando la consulta con el dialecto de PostgreSQL |
| D8 | `GET /inventory/orders`: una lista con `type: "inbound" \| "outbound"`, el activo embebido (`id`, `name`, `sku`) y `user_uuid`, ordenada por `created_at` descendente |
| D9 | Seed `uv run seed-inventory --email <usuario>`, idempotente por `sku`; las órdenes de un activo solo si no tiene ninguna. `assigned_to` con identificadores ficticios (`EMPLEADO-FICTICIO-01`/`-02`), porque el CONTEXT no da empleados |
| D10 | Supabase por el **Transaction pooler** (puerto 6543). RLS activado sin políticas en las tres tablas |
| D11 | Rama `feature/inventory-orm`, una fase por commit revisado por el usuario |
| F2-1 | **psycopg2 forzado:** SQLAlchemy 2.1 resuelve `postgresql://` con psycopg (v3), que no está instalado. `build_engine` cambia el `drivername` a `postgresql+psycopg2` con `make_url`, sin tocar la cadena a mano. No se fija la versión de SQLAlchemy |
| F2-2 | **Motor:** `NullPool` (el pooler ya reparte las conexiones; un pool local guardaría conexiones que el pooler recicla), `connect_timeout=5` (con Supabase caído, 503 en vez de una petición colgada) y `hide_parameters=True`. En SQLite: `StaticPool` y `PRAGMA foreign_keys=ON` en cada conexión, para que las FK se apliquen de verdad. Un motor por app en `app.state.inventory_engine`; ninguno a nivel de módulo |
| F2-3 | **Lifespan:** `init_db` (`create_all` + RLS, en una transacción e idempotente) al arrancar y `engine.dispose()` al cerrar, también tras un arranque fallido. Los clientes de test sin `with TestClient` no ejecutan el lifespan ni tocan la base |
| F2-4 | **`InventoryStartupError`:** si `init_db` falla, se guarda solo la clase del error y se lanza, **fuera del `except`**, una excepción con el mensaje fijo `inventory database is unavailable at startup: <Clase>`, sin `__cause__` ni `__context__` (mismo patrón que `GuardedJSONStorage`, A2). uvicorn imprime su traza, que no lleva host, usuario, contraseña ni URL, y sale con código 3. No se usa `os._exit`, que mataría cualquier proceso que ejecute el lifespan (pytest, `TestClient`) |
| F2-5 | **RLS:** `ALTER TABLE … ENABLE ROW LEVEL SECURITY` en las tres tablas, solo en PostgreSQL, en cada arranque (es idempotente y cubre tablas creadas antes). Sin políticas: la Data API pública de Supabase (`anon`, `authenticated`) no puede leer ni escribir. La API conecta como dueña de las tablas, a la que RLS no se aplica (no se usa `FORCE`) |
| F2-6 | **Esquema:** `__tablename__` explícitos (`assets`, `asset_entries`, `asset_exits`); vocabulario en `VARCHAR` (`sa_type=String`, sin ENUM nativos); `TIMESTAMPTZ`; índice en cada `asset_id` (PostgreSQL no indexa las FK); `CHECK` de `quantity > 0`, del vocabulario y de la coherencia de `assigned_to`, como segunda barrera tras los schemas |
| F3-1 | **Textos:** sin espacios en los extremos, no vacíos y de 200 caracteres como máximo (`name`, `sku`, `supplier`, `assigned_to`). Límite técnico, no del CONTEXT |
| F3-2 | **Enteros estrictos:** `quantity` entre 1 y 2147483647 (máximo de `int4`) y `asset_id` entero; ni `"5"`, ni `true`, ni `1.5` (422) |
| F3-3 | **`assigned_to`:** `field_validator` que lee `exit_type` de `info.data`, con `validate_default=True`. El 422 sale con `loc` `["body", "assigned_to"]` (también cuando el campo falta), para que el frontend lo muestre junto al campo |
| F3-4 | **SKU repetido en una carrera:** además de la comprobación previa, el `IntegrityError` del `UNIQUE` hace rollback, se confirma que el SKU existe y se responde 409. Cualquier otro `IntegrityError` es el 500 opaco |
| F3-5 | **Desempate de `/orders`:** a igual `created_at`, salidas antes que entradas y, dentro de cada tipo, `id` descendente. `created_at` siempre en UTC, también leído de SQLite |
| F3-6 | **Ruta por id:** `/inventory/products/{id}`, con el parámetro `id` en OpenAPI, como en el enunciado |
| F4-1 | **Seed:** una sola transacción; las órdenes pasan por los schemas y por `service.add_inbound_order` / `add_outbound_order` (sin commit por orden), así que la regla del stock no se reimplementa. El email se normaliza como en el login |
| F4-2 | **Códigos de salida del seed:** `0` bien; `1` configuración (sin `DATABASE_URL`, esquema inválido o falta `--email`), usuario inexistente o inactivo, o datos semilla que la API rechazaría; `2` base no disponible (Supabase o el TinyDB de usuarios). Sin traceback ni datos de conexión |

## 36. Equivalencia con los nombres del enunciado

El enunciado (y el CONTEXT) describe una estructura plana dentro de `services/`. Esta API ya tenía otros dominios, así que el inventario vive en su propio módulo:

| Enunciado | Aquí |
|---|---|
| `database.py` (cliente TinyDB + motor SQLModel + `get_db`) | `app/modules/inventory/database.py` (motor, `init_db`, lifespan, `get_db`). El cliente TinyDB de usuarios es `app/auth/repository.py`, sin cambios |
| `models.py` (`Asset`, `AssetEntry`, `AssetExit`) | `app/modules/inventory/models.py`; el vocabulario, en `vocabulary.py` |
| `schemas.py` | `app/modules/inventory/schemas.py` |
| `routers/inventory.py` (`APIRouter(prefix="/inventory")`) | `app/modules/inventory/router.py` |
| `main.py` | `app/main.py` (registra el router con JWT y el lifespan) |
| — | `service.py` (stock y órdenes) y `seed.py` (`uv run seed-inventory`) |
| `Product` / `InboundOrder` / `OutboundOrder` del README del enunciado | `Asset` / `AssetEntry` / `AssetExit` (nombres del CONTEXT) |

## 37. Endpoints

Todas exigen `Authorization: Bearer <token>`: sin token válido, 401 `not_authenticated` (§19). Cuerpos y respuestas en JSON. La validación responde **422** con el formato saneado de la API (§4), no el 400 del gestor de incidencias.

| Método y ruta | Body | Éxito | Errores |
|---|---|---|---|
| `GET /inventory/products` | — | **200** + lista de activos ordenada por `id` (`[]` si no hay) | — |
| `POST /inventory/products` | `{name, sku, category, office}` | **201** + activo con `current_stock: 0` | 422 · 409 `sku_already_exists` |
| `GET /inventory/products/{id}` | — | **200** + activo | 404 `asset_not_found` · 422 (id no entero) |
| `POST /inventory/orders/inbound` | `{asset_id, quantity, supplier, office, unit_cost}` | **201** + entrada con los derivados de la telemetría | 422 · 404 `asset_not_found` · 400 `office_mismatch` |
| `POST /inventory/orders/outbound` | `{asset_id, quantity, exit_type, assigned_to, office}` | **201** + salida con el stock calculado | 422 · 404 `asset_not_found` · 400 `office_mismatch` · 400 `insufficient_stock` |
| `GET /inventory/orders` | — | **200** + entradas y salidas, de la más reciente a la más antigua | — |

- **Requests:** `extra="forbid"`: un campo desconocido, `current_stock`, `id`, `user_uuid` o `currency` en el body → 422.
- **Coste de una entrada (P3 del plan de telemetría, ticket de captura):** `unit_cost` es obligatorio, > 0, con 2 decimales como máximo y ≤ 9999999999.99 (`NUMERIC(12,2)`). La moneda (`currency`) la pone la API: la de la oficina (`Valencia` → `EUR`, `Miami` → `USD`, BRIEFING de telemetría §6), sin conversión.
- **Respuestas de alta (ticket de captura, D1 «A ligera»):** el 201 de una orden añade lo que solo sabe la API, para que el backoffice emita los eventos obligatorios con `track()` sin calcular nada. Son `InboundOrderCreated` y `OutboundOrderCreated`; `GET /inventory/orders` **no** los lleva, porque son del momento del alta:
  - **salida:** `stock_before` y `stock_after` (calculados bajo `FOR UPDATE`, en la misma transacción), `min_stock` (`INVENTORY_DEFAULT_MIN_STOCK`, §7) y `currency`;
  - **entrada:** `supplier_key` (HMAC-SHA256 del proveedor normalizado con `TELEMETRY_SUPPLIER_KEY`, o `null` sin la clave; P9) y `cost_variance`.
  - **`cost_variance` (P10):** `{reference_unit_cost, variance_pct, direction, threshold_pct, reference_window}` si el coste se desvía más del umbral de la media de las `N` entradas anteriores con coste del mismo activo y proveedor normalizado (NFKC, mayúsculas y espacios). Si no se desvía o no hay `N` entradas anteriores, `null`. Con 2 decimales.
- **Orden de comprobaciones de una salida:** 422 → 404 → `office_mismatch` → `insufficient_stock`. Si falla alguna, no se escribe nada.

Activo (respuesta):

```json
{"id": 1, "name": "Portátil 14\" Business", "sku": "NXV-IT-001", "category": "hardware", "office": "Valencia", "current_stock": 13}
```

Entrada y salida (en `GET /inventory/orders`, unión discriminada por `type`; `unit_cost` y `currency` son `null` en las entradas anteriores a P3 y en las del seed):

```json
{"type": "inbound", "id": 1, "asset": {"id": 1, "name": "Portátil 14\" Business", "sku": "NXV-IT-001"}, "quantity": 10, "supplier": "TechDistrib Valencia S.L.", "office": "Valencia", "created_at": "2026-10-18T20:55:11.366024Z", "user_uuid": "<id del usuario>", "unit_cost": 18.5, "currency": "EUR"}
{"type": "outbound", "id": 1, "asset": {"id": 1, "name": "Portátil 14\" Business", "sku": "NXV-IT-001"}, "quantity": 2, "exit_type": "allocation", "assigned_to": "EMPLEADO-FICTICIO-01", "office": "Valencia", "created_at": "2026-10-18T20:55:11.548019Z", "user_uuid": "<id del usuario>"}
```

Lo que añade el 201 de cada alta:

```json
{"type": "inbound", "...": "...", "unit_cost": 21.4, "currency": "EUR", "supplier_key": "<64 hex>", "cost_variance": {"reference_unit_cost": 18.5, "variance_pct": 15.68, "direction": "increase", "threshold_pct": 10.0, "reference_window": 3}}
{"type": "outbound", "...": "...", "stock_before": 8, "stock_after": 6, "min_stock": 5, "currency": "EUR"}
```

Vocabulario (CONTEXT): `category` ∈ `hardware`, `peripherals`, `office_supplies`, `training_materials`; `office` ∈ `Valencia`, `Miami`; `exit_type` ∈ `allocation`, `consumption`.

## 38. Errores de estas rutas

| HTTP | `code` | Cuándo | `detail` |
|---|---|---|---|
| 400 | `insufficient_stock` | salida mayor que el stock | `Insufficient stock for asset '{name}'. Available: {available}, requested: {quantity}.` (literal del CONTEXT) |
| 400 | `office_mismatch` | la `office` de la orden no es la del activo | `order office does not match the asset office` |
| 401 | `not_authenticated` | sin token válido (§19) | `could not validate credentials` |
| 404 | `asset_not_found` | activo inexistente (ruta por id u orden) | `asset not found` |
| 409 | `sku_already_exists` | SKU ya registrado, también en una carrera (F3-4) | `an asset with this sku already exists` (no repite el SKU) |
| 422 | `validation_error` | vocabulario, textos, cantidades, campos extra o `assigned_to` incoherente (`loc` en `assigned_to`) | lista `{loc, msg, type}` (§4) |
| 503 | `storage_unavailable` | la base del inventario no responde: `OperationalError`, `InterfaceError` o `TimeoutError` de SQLAlchemy | `storage is temporarily unavailable`. El log dice solo `storage inventory is unavailable: <Clase>`: ni la SQL, ni los parámetros, ni el host, ni el usuario |
| 500 | `internal_error` | cualquier otro error, incluido un `IntegrityError` que no sea del SKU | `internal server error` (§5) |

**OpenAPI:** cada ruta documenta con `responses=` sus errores reales, con el schema `ErrorResponse` (`{detail, code}`, en `schemas.py`), una descripción breve y ejemplos construidos con los errores de `app/core/errors.py`:

- **las 6 rutas:** 401 `not_authenticated` y 503 `storage_unavailable`;
- **`POST /products`:** 409;
- **`GET /products/{id}`:** 404;
- **`POST /orders/inbound`:** 404 y 400 `office_mismatch`;
- **`POST /orders/outbound`:** 404 y un solo 400 con dos ejemplos, `office_mismatch` e `insufficient_stock` (con el mensaje literal del CONTEXT).

Solo es documentación: el comportamiento no cambia. El 422 lo documenta FastAPI con su formato nativo, no con el saneado de §4. Lo comprueba `tests/test_inventory_products.py` → `OpenApiErrorsTests`.

## 39. Esquema de tablas (PostgreSQL)

Lo crea `init_db` al arrancar (`create_all` solo crea lo que falta). No hay columna `current_stock` ni tabla de usuarios.

| Tabla | Columna | Tipo | Restricciones |
|---|---|---|---|
| `assets` | `id` | `SERIAL` | PK |
| | `name` | `VARCHAR(200)` | NOT NULL |
| | `sku` | `VARCHAR(200)` | NOT NULL, `UNIQUE` |
| | `category` | `VARCHAR(32)` | NOT NULL, `CHECK` en el vocabulario |
| | `office` | `VARCHAR(32)` | NOT NULL, `CHECK` `Valencia`/`Miami` |
| `asset_entries` | `id` | `SERIAL` | PK |
| | `asset_id` | `INTEGER` | NOT NULL, FK → `assets.id`, índice |
| | `quantity` | `INTEGER` | NOT NULL, `CHECK > 0` |
| | `supplier` | `VARCHAR(200)` | NOT NULL |
| | `office` | `VARCHAR(32)` | NOT NULL, `CHECK` |
| | `created_at` | `TIMESTAMP WITH TIME ZONE` | NOT NULL, índice (lo pone la aplicación en UTC) |
| | `user_uuid` | `VARCHAR(36)` | NOT NULL, **sin FK** |
| | `unit_cost` | `NUMERIC(12,2)` | NULL (filas anteriores a P3 y seed); `CHECK (unit_cost > 0)` (`ck_asset_entries_unit_cost_positive`) |
| | `currency` | `VARCHAR(3)` | NULL; `CHECK` `EUR`/`USD` (`ck_asset_entries_currency`) |
| `asset_exits` | `id`, `asset_id`, `quantity`, `office`, `created_at`, `user_uuid` | como en `asset_entries` | como en `asset_entries` |
| | `exit_type` | `VARCHAR(32)` | NOT NULL, `CHECK` `allocation`/`consumption` |
| | `assigned_to` | `VARCHAR(200)` | NULL; `CHECK` de coherencia con `exit_type` |

## 40. Seed, persistencia y pendiente

- **Migración P3 (ticket de captura):** `create_all` no altera tablas existentes, así que una base ya creada necesita `python -m app.modules.inventory.migrate` (`--dry-run` imprime la SQL pendiente). Solo PostgreSQL, idempotente, aditiva y sin pérdida: añade `unit_cost` y `currency`, nullable, con sus `CHECK`, y no rellena ningún valor. Reversible con `DROP CONSTRAINT` + `DROP COLUMN`. **Nunca la ejecuta la API**, y sobre la base de la demo solo con la confirmación del usuario (aplicada allí el 2026-11-03). Probada dos veces en un Postgres efímero sobre el esquema anterior; comandos y comprobaciones de solo lectura en [`docs/telemetry/capture-review.md`](../../docs/telemetry/capture-review.md).
- **Seed:** `uv run --env-file .env seed-inventory --email <usuario>` (entry point `seed-inventory` en `[project.scripts]`). Carga los 6 activos del CONTEXT, 4 entradas y 3 salidas a nombre del usuario indicado. Las entradas van **sin coste** (`unit_cost` nulo): el CONTEXT no da costes y no se inventan. El neto es 13/0/0/7/15/0 (`NXV-IT-001`, `NXV-IT-002`, `NXV-PER-001`, `NXV-PER-002`, `NXV-OFF-001`, `NXV-TRN-001`). Una segunda ejecución inserta 0. Salida y códigos: [`README.md`](./README.md#inventario-hito-5).
- **Concurrencia:** verificada contra Supabase el 2026-10-18: dos salidas de 5 lanzadas a la vez sobre un stock de 5 dan una 201 y una 400 `Available: 0`.
- **CORS:** sin cambios (`GET` y `POST` ya estaban permitidos).
- **Guía de revisión** (comandos de PowerShell, recorrido en `/docs`, trazabilidad de los requisitos y lo no verificado): [`docs/inventory-review.md`](../../docs/inventory-review.md).
- **Fuera de alcance:** UI del inventario, filtro `?office=` (la regla 5 del CONTEXT dice «cuando sea necesario»), edición o borrado de activos y órdenes, paginación.

---

# Parte G — Caché de lecturas y timing por petición (ticket de caching)

Medición inicial y decisiones D1–D11 (tomadas por el usuario el 2026-10-31): [`docs/caching-analysis.md`](../../docs/caching-analysis.md). Informe final con las cifras de antes y después: [`CACHING_REPORT.md`](../../CACHING_REPORT.md). **Ninguna ruta cambia de contrato**: mismas respuestas, mismos códigos y mismos errores; solo cambia cuándo se leen de la base.

## 41. Qué se cachea

| Ruta | Espacio | Clave | TTL | Invalidan (solo si escriben) |
|---|---|---|---|---|
| `GET /inventory/products` | `inventory` | `"products"` | 60 s | `POST /inventory/products`, `POST /inventory/orders/inbound`, `POST /inventory/orders/outbound` |
| `GET /inventory/products/{id}` | `inventory` | `("product", id)` | 60 s | las mismas |
| `GET /api/incidents` | `incidents` | `("list", IncidentFilters)`, los filtros **ya normalizados** por `validate_filters` | 30 s | `POST /api/incidents`, `PATCH /api/incidents/{id}/status` |
| `GET /api/incidents/summary` | `incidents` | `"summary"` | 30 s | las mismas |
| ~~`GET /telemetry/report`~~ | ~~`telemetry_report`~~ | — | — | **Retirada en DEV-55** (Parte J): el reporte lo calcula el worker, que no ve esta caché. La sustituye la deduplicación por usuario de 60 s en Redis (§55) |

- **Implementación:** `app/core/cache.py` (`ResponseCache`), una instancia por app en `app.state.response_cache`. Diccionario en memoria, sin dependencias.
- **Expulsión:** como máximo 64 entradas por espacio; al pasarse, sale la más antigua.
- **Invalidación:** una escritura limpia su espacio entero, después de confirmar. Una escritura que falla (400, 404, 409, 422, 503) lanza antes de llegar a `invalidate` y no limpia nada.
- **Carreras:** un contador de generación por espacio impide que una lectura que empezó antes de una invalidación guarde su valor viejo después.
- **Qué no se guarda:** un error (404 del detalle, 400 de un filtro no válido, 503 de la base): se lanza dentro del cálculo y no se guarda.
- **Qué se guarda:** los modelos de respuesta (`AssetRead`, `IncidentListItem`, `IncidentSummary`), que se siguen serializando con `response_model` en cada petición.

## 42. Privacidad y autenticación

- Las cuatro rutas devuelven **lo mismo a cualquier usuario autenticado** (medido en F0: idénticas entre una cuenta `user` y una `admin`). Por eso la clave no lleva el usuario.
- **Nunca se cachea una respuesta personal, de sesión o sensible** (`/auth/*`, `/users*`, `/profiles/me`): una clave compartida sería una fuga de datos.
- La caché se consulta **dentro del handler**, después de `Depends(get_current_user)`: sin token o con uno no válido sigue habiendo 401, y un acierto nunca se salta la autenticación (lo comprueban los tests).

## 43. Limitaciones

- **Un solo proceso:** uvicorn arranca con `--workers 1`, como ya exigen los `threading.Lock` de TinyDB. Con más workers o réplicas, cada proceso tendría su propia caché y una escritura solo limpiaría la del que la recibe: los demás servirían datos viejos hasta el TTL. **Subir el número de workers obliga a revisar esta caché** (una compartida, como Redis, necesitaría autorización y un servicio nuevo).
- **Escrituras fuera de la API:** los seeds (`seed-inventory`, `scripts/seed_incidents.py`, `scripts/seed_volume.py`) y cualquier cambio directo en Supabase o en los archivos TinyDB no invalidan. Con la API en marcha, sus datos tardan hasta el TTL (60 s / 30 s) en verse.
- **La regla del stock no depende de la caché:** `POST /inventory/orders/outbound` la comprueba en la base con `FOR UPDATE`. Un stock desactualizado en pantalla, como mucho, lleva a un 400 `insufficient_stock`.
- `--reload` (desarrollo) vacía la caché en cada recarga.

## 44. Timing por petición

- `app/core/timing.py`, registrado en `create_app` como el middleware más externo: una línea por petición en el logger `api.timing` (`GET /inventory/products → 200 | 3.0ms`) con método, path, status y ms.
- **Nunca registra** la query string (puede llevar emails o filtros), ni cabeceras ni cuerpo, ni `GET /health` (el healthcheck de Docker lo llama cada 5 s).
- uvicorn solo configura sus propios loggers, así que `configure_timing_logger` le añade un `StreamHandler` una sola vez.
- `REQUEST_TIMING_LOG=false` lo quita (§7).
- **Pendiente (D9, fuera de este ticket):** el access log de uvicorn, que ya existía, sí registra la query string. Hoy ninguna ruta lleva datos personales en la query.

---

# Parte H — Telemetría: colector, `direct_stock_edit_rejected`, almacenamiento y reporte

Plan y esquemas (el contrato): [`docs/telemetry/telemetry-plan.md`](../../docs/telemetry/telemetry-plan.md) y [`docs/telemetry/event-schemas.json`](../../docs/telemetry/event-schemas.json). Análisis y decisiones del ticket (D1 «A ligera», D2–D9, C4–C9): [`docs/telemetry/capture-analysis.md`](../../docs/telemetry/capture-analysis.md). Guía de revisión: [`docs/telemetry/capture-review.md`](../../docs/telemetry/capture-review.md).

## 45. `POST /telemetry/events`

Decisiones del ticket de almacenamiento (D1–D12, C1–C16): [`docs/telemetry/storage-analysis.md`](../../docs/telemetry/storage-analysis.md). Guía de revisión: [`docs/telemetry/storage-review.md`](../../docs/telemetry/storage-review.md).

- **Qué hace:** valida cada item por separado y guarda los válidos en `telemetry_events` con un solo insert (§47). El frontend solo mira si la respuesta es 2xx.
- **Pública a propósito:** `navigator.sendBeacon` no puede llevar `Authorization`, y un 401 haría que el backoffice cerrase la sesión. Un token, si llega y es válido, da la identidad.
- **Body laxo:** `{"events": [...]}`, ≤ 64 KiB (`BodySizeLimitMiddleware` con `path_limits`; por encima, 413 `file_too_large`). `events` es un arreglo de valores JSON cualesquiera, nunca `list[TelemetryEvent]`.

  | Entrada | Respuesta |
  |---|---|
  | Body no JSON, sin `events`, `events` no es una lista, o claves extra junto a `events` | 422 `validation_error` |
  | `events: []` | `200 {"received": 0, "stored": 0, "rejected": 0}` |
  | Más de 50 items | 200: se procesan los 50 primeros y el resto cuenta en `rejected` (`received` = total) |
  | Item que no es objeto | 200: cuenta en `rejected` |
  | La base no responde | 503 `storage_unavailable`: el frontend reintenta y la deduplicación lo absorbe |

- **Respuesta:** `200 {"received": N, "stored": M, "rejected": R}`, siempre con `N = M + R`. `stored` cuenta los eventos que están en la tabla, también los que ya estaban: repetir un lote da la misma respuesta. **No es un 200 con todo en `rejected` si la base falla:** eso perdería el lote sin reintento.
- **Pasos por evento** (`app/modules/telemetry/collector.py`, por este orden):
  1. `TelemetryEvent.model_validate` (`schemas.py`, sin cambios): las 8 claves del envelope, `extra="forbid"`, los patrones del JSON y uno de los 52 del catálogo;
  2. solo emisor frontend (`FRONTEND_EVENT_TYPES`, 14);
  3. `requestId` no nulo y fecha real (`datetime.fromisoformat`): el patrón deja pasar `2026-13-45T99:99:99.000Z`;
  4. `userId` y `sessionId`: los del token si la petición trae uno válido y son UUID v4; si no, los declarados. Los 5 eventos autenticados exigen los dos no nulos;
  5. allowlist (`allowlists.py`, copia de 15 eventos del JSON comprobada por la suite, porque la imagen no incluye `docs/`): **una clave de más se quita y el evento se guarda; un valor inválido, una clave que falta o una oficina y moneda incoherentes rechazan el evento**. Cubre `NaN`, `Infinity` y `\u0000`, que harían fallar el insert de todo el lote;
  6. `timestamp`: el del cliente a ±5 min de la recepción; si no, el de recepción (nunca un rechazo);
  7. throttle: 120 eventos/min por token (`sub`) o en total para los anónimos, en memoria (`--workers 1`). Solo gastan cupo los válidos; el exceso cuenta en `rejected`.
- **Log:** una línea en `api.telemetry` por lote, con los contadores (también duplicados y claves quitadas) y los `event_type` guardados. Nunca `properties`, ids, nombres de clave ni el cuerpo.
- **Sin migrar:** en PostgreSQL, el insert falla con `ProgrammingError` → 500, y el frontend descarta el lote tras los reintentos.

## 46. `direct_stock_edit_rejected` (P7): el único evento que emite la API

La interfaz no tiene ninguna forma de intentar editar el stock: solo la API lo ve. Por eso, por excepción a D1 «A ligera», este obligatorio lo emite la API.

- **Cuándo** (definición D5):
  - un `PUT`, `PATCH` o `DELETE` sobre `/inventory/products` o `/inventory/products/{id}` → 405, con o sin token;
  - un `POST` de alta del inventario con `current_stock` en el body → 422 `extra_forbidden` (solo con token: sin él, 401 antes).
- **Dónde:** `app/modules/telemetry/stock_edit.py` (`StockEditReporter`, en `app.state`). Lo llaman los handlers de 405 y 422 de `app/core/errors.py`, que no importan ni el inventario ni la telemetría. **Nunca cambia la respuesta ni lanza.**
- **Datos:** identidad con `read_token_claims` (sin TinyDB); oficina del activo con una sesión propia (el 405 llega antes de `get_db`); `quantity` solo si el `input` de `current_stock` es un entero. Nunca el body, el `detail` ni el token.
- **Salida:** una línea JSON por evento en el logger `nexova.telemetry` (`app/core/telemetry.py`), con el envelope del plan, y una fila en `telemetry_events` con `service='api'`, por la misma validación y la misma función de guardado que el colector. Si falla, la respuesta no cambia y el evento queda solo en el log (`telemetry event not stored: <Clase>` en `api.telemetry`). `requestId` propio mientras no exista `X-Request-ID` (P5).
- **Throttle:** uno cada 60 s por (usuario o anónimo, plantilla, método), con `suppressed_count`; en memoria (`--workers 1`).

## 47. Tabla `telemetry_events`

El enunciado fija `event_type`, `timestamp`, `service`, `tags` y sus 3 índices. **El resto del esquema es decisión nuestra** (D1): el enunciado anuncia la estructura y no la incluye. Modelo: `app/modules/telemetry/models.py`.

| Columna | Tipo | NULL | Sale de |
|---|---|---|---|
| `event_id` | `UUID` PK | no | `eventId` |
| `event_type` | `VARCHAR(64)` | no | `event_type` |
| `timestamp` | `TIMESTAMPTZ` | no | `timestamp`, tras la regla de ±5 min |
| `service` | `VARCHAR(16)`, `CHECK` en `backoffice`, `api` | no | Lo pone el servidor: `backoffice` lo que entra por el colector, `api` lo que emite la API |
| `user_id` | `UUID` | sí | `userId`, o `sub` del token |
| `session_id` | `UUID` | sí | `sessionId`, o `sid` del token |
| `schema_version` | `VARCHAR(16)` | no | `schemaVersion` |
| `tags` | `JSONB` | no | `properties`, filtrado por la allowlist. Los `null` se conservan |

- **Sin guardar:** `requestId`, que hoy es un UUID aleatorio por evento (P5 pendiente).
- **Índices:** `event_type`, `timestamp` y GIN en `tags` (`jsonb_ops`). La PK es un cuarto índice, inevitable para deduplicar.
- **Insert:** una sola sentencia por lote (`INSERT … VALUES (…), (…) ON CONFLICT (event_id) DO NOTHING`).
- **Inmutable:** la API no tiene `UPDATE` ni `DELETE`. En la base, `REVOKE UPDATE, DELETE, TRUNCATE` a `PUBLIC`, al rol de la API y a `anon`, `authenticated` y `service_role`. RLS sin políticas cierra además la Data API, pero **no frena a la API**: conecta como dueña y, en Supabase, con `BYPASSRLS`. El rol de la demo no es superusuario ni miembro de `pg_write_all_data` (comprobado el 2026-11-04), así que el `REVOKE` sí le afecta.
- **Creación:** `python -m app.modules.telemetry.migrate [--dry-run]`, nunca al arrancar ni en `init_db` (D3): el stack apunta a la demo y crearía la tabla sin confirmación. Idempotente, en una transacción y solo PostgreSQL. Se niega con un superusuario y deshace todo si, tras el `REVOKE`, un rol conserva permisos de escritura.
- **Retención:** 90 días, como operación de administración (plan §8.3).

## 48. `GET /telemetry/report`

Decisiones del ticket del reporte técnico (D1–D14, C1–C17): [`docs/telemetry/report-analysis.md`](../../docs/telemetry/report-analysis.md). Guía de revisión: [`docs/telemetry/report-review.md`](../../docs/telemetry/report-review.md). Análisis: `services/telemetry/analysis.py`.

- **Qué hace:** métricas **técnicas** de `telemetry_events`, calculadas con Pandas. No es un reporte de negocio: ninguna métrica lee `office`, `product_id`, `quantity`, `currency` ni el resto de dimensiones de negocio de `tags`, ni carga `user_id`, `session_id` o `event_id`. Los eventos de negocio solo cuentan como filas en `events_per_day` y `dominant_event_types`, sin cargar sus `tags`.
- **Autenticación:** Bearer, cualquier rol, en la propia ruta: el router es público por el colector.
- **Parámetros:** `start_date` y `end_date`, opcionales, ISO 8601.

  | Entrada | Resultado |
  |---|---|
  | Ninguno | Los últimos 7 días |
  | Solo `start_date` | Hasta ahora |
  | Solo `end_date` | Los 7 días anteriores a esa fecha |
  | Sin zona (`2026-11-01`, `2026-11-01T10:00:00`) | Se toma como UTC |
  | Otra zona | Se convierte a UTC; en una URL, `+` se escribe `%2B`, o se usa `Z` |
  | `start_date` ≥ `end_date` | 422 `validation_error` |
  | Más de 90 días (la retención) | 422 `validation_error` |
  | Fecha no válida | 422 `validation_error` |

- **Periodo:** se resuelve una sola vez y se pasa a todas las métricas. Inicio inclusivo, fin exclusivo, en UTC y truncado a milisegundos.
- **Respuesta:** `200 {"period": {"from", "to"}, "metrics": {...}}`, con `from` y `to` en el formato de `timestamp` del envelope (`2026-11-05T12:00:00.000Z`). `to` es exclusivo.

  | Métrica | Registro | Sin datos |
  |---|---|---|
  | `events_per_day` | `day`, `service`, `events` | **Todos los días × `backoffice`/`api`, a 0** |
  | `error_rate_by_type` | `day`, `error_type`, `error_class`, `errors`, `total_events`, `error_rate` | `[]` |
  | `page_load_latency_by_route` | `day`, `route_template`, `outcome`, `loads`, `avg_ms`, `max_ms` | `[]` |
  | `dominant_event_types` | `event_type`, `service`, `events`, `share`, de mayor a menor | `[]` |
  | `auth_failure_rate` | `day`, `failed`, `succeeded`, `attempts`, `failure_rate` | `[]` |

- **`day`:** día UTC, `YYYY-MM-DD`.
- **`error_type`:** el `event_type`, con `:outcome` en `form_submitted` y `page_load_recorded`.
- **`error_class`:** `system` (falló la plataforma: `client_request_failed`, `frontend_error_captured`, `page_load_recorded:error`, `form_submitted:network_error` y `:server_error`) o `rejected` (el sistema funcionó y dijo que no: el resto de `form_submitted`, `form_validation_failed`, `page_not_found_viewed` y `direct_stock_edit_rejected`).
- **`error_rate`:** `errors / total_events`, donde `total_events` son los eventos técnicos del día (los 15 menos los 4 de negocio del frontend). **No es una tasa por petición:** las correctas no se emiten. Una fila con throttle cuenta `1 + suppressed_count`.
- **`page_load_latency_by_route`:** `duration_ms` de `page_load_recorded`, la espera en el navegador. **No es latencia de la API:** `api_latency_recorded` no se emite.
- **`auth_failure_rate`:** `form_submitted` con `form = login`. Fallo = `api_rejected`; intento = `success` + `api_rejected`. `login_failed` y `user_logged_in` no se emiten. Solo ve lo que pasa por el navegador.
- **Sin redondeo:** las tasas salen con todos sus decimales; formatea quien presenta (`test_architecture.py` prohíbe `round` en `app/`).
- **Asíncrono desde DEV-55 (Parte J):** la ruta valida y resuelve el periodo (las mismas reglas de arriba, 422 sin crear tarea) y responde **`202 {"task_id"}`** con `Location: /tasks/<id>` y `Cache-Control: no-store`. La respuesta de esta tabla (`period` y `metrics`) es el `result` de `GET /tasks/{id}` cuando la tarea termina en `success`. La ruta no toca la base.
- **Deduplicación (sustituye a la caché de §41):** la misma combinación recibida (en UTC; la ventana por defecto es `-|-`) del mismo usuario en 60 s devuelve la misma tarea, salvo que haya fallado. En la ventana por defecto, `period` puede tener hasta 60 s.
- **Errores:** 401 sin token; 422 como arriba; 503 `task_queue_unavailable` sin `REDIS_URL` o con Redis caído. Si la base no responde, **la tarea** se reintenta y, al agotar los reintentos, termina en `failure` (§57); el 503 `storage_unavailable` ya no sale de esta ruta.

---

# Parte I — Reporte de desempeño de negocio (pipeline de datos, Parte 2)

Diseño: [`data/pipelines/PIPELINE_DESIGN.md`](../../data/pipelines/PIPELINE_DESIGN.md) (Fase 5). Decisiones de la implementación (D1–D16, C1–C17): [`docs/reporting/implementation-analysis.md`](../../docs/reporting/implementation-analysis.md). Guía de revisión: [`docs/reporting/implementation-review.md`](../../docs/reporting/implementation-review.md). Código: [`services/reporting/`](../reporting/README.md), una librería de la API como `services/telemetry`.

## 49. Requisitos heredados (BRIEFING del pipeline)

Fuente: [`docs/proyectos-de-data-pipeline-diseno-implementacion-subflows-tests.md`](../../docs/proyectos-de-data-pipeline-diseno-implementacion-subflows-tests.md) («Reporte Semanal de Desempeño por Oficina y Programa»).

| Requisito | Dónde se cumple |
|---|---|
| `GET /reporting/weekly-office-program-performance` con `week_start` opcional (por defecto, la semana calculada más reciente) y todas las combinaciones oficina/programa de la semana | §51.1 |
| El cuerpo `{"week_start", "entries": [{office, programme_id, total_material_cost, kits_delivered_count, shortage_events_count, cost_variance_events_count, currency}]}` | `services/reporting/schemas.py` |
| `GET /reporting/pipeline-runs/latest`: estado y metadata de la última corrida | §51.2 |
| Disparar el pipeline desde la API importando de `data/pipelines/` | §51.3 (`request_manual_run`) |

## 50. Decisiones de implementación (usuario, 2026-11-10)

- **Sin ETL en la API (D1, D2):** la API no instala Prefect. Importa `business_performance.trigger.request_manual_run` (librería estándar), que solo pide el flow run al servidor de Prefect por REST; el flow lo ejecuta el `pipeline-worker`. Un flow dentro de la API moriría con cada recarga de `--reload` y ocuparía su único worker. La imagen solo copia `business_performance/__init__.py` y `trigger.py` (en `/pipelines`); lo comprueba `tests/test_reporting_architecture.py` (AST y archivos de build).
- **Solo lectura:** la API no escribe en el esquema `reporting`; lo escribe el pipeline. La migración del esquema es de `data/pipelines` (`python -m business_performance.migrate`), nunca de la API.
- **Auth (D13):** las tres rutas exigen Bearer (se registran con `get_current_user`); el `POST` exige además `admin`.
- **Sin caché (D12 del diseño):** la tabla la escribe otro proceso (el worker), que no puede invalidar la caché en memoria de la API.
- **Semanas:** las reglas (lunes, semana cerrada, guarda de retención de 84 días) son las de `nexova_shared.reporting.weeks`, las mismas que aplica el pipeline.

## 51. Endpoints

### 51.1 `GET /reporting/weekly-office-program-performance`

- **Parámetro:** `week_start` opcional, `YYYY-MM-DD`, lunes (si no, 422 `validation_error`). Sin él: la semana más reciente cubierta por una corrida `completed` (su `week_to`).
- **200:** `{"week_start": "2026-11-02", "entries": [...]}`, con `entries` ordenadas por `office` y `programme_id`. Cada oficina con su `currency`; nunca un total entre oficinas. `total_material_cost` es un número JSON, sin redondear en la API. Una semana calculada sin actividad devuelve `entries: []`.
- **404 `week_not_computed`:** ninguna corrida `completed` cubre la semana (una `failed` no cuenta).
- **401** sin token; **503 `storage_unavailable`** si la base no responde o falta el esquema `reporting`.

### 51.2 `GET /reporting/pipeline-runs/latest`

- **200:** la última fila de `reporting.pipeline_runs` del pipeline por `started_at`: `run_id`, `pipeline_name`, `trigger`, `prefect_flow_run_id`, `status`, `phase`, `week_from`, `week_to`, `started_at`, `finished_at`, `source_rows_read`, `rows_rejected`, `duplicates_collapsed`, `rows_upserted`, `rows_deleted`, `quality` (objeto JSON; incluye `optional_steps`), `error_class` y `schema_version`. **Nunca `requested_by`.**
- **Ojo, es asíncrono:** justo después de un `POST`, el flow run puede no haber empezado y `latest` devuelve la corrida anterior. Se espera a ver el flow run `Completed` (UI de Prefect o `GET /api/flow_runs/{id}`) antes de leerlo.
- **404 `pipeline_run_not_found`** sin corridas; **401**; **503**.

### 51.3 `POST /reporting/pipeline-runs`

- **Cuerpo opcional:** `{"week_start": "YYYY-MM-DD"}` (lunes, semana cerrada y dentro de la retención; si no, 422). Sin cuerpo, el flow calcula la última semana cerrada. Cualquier otro campo, 422 (`requested_by` nunca viene del cuerpo).
- **202:** `{"prefect_flow_run_id": "<uuid>", "status": "scheduled"}`. Crea un flow run del deployment `weekly_office_program_performance/manual` con `trigger = manual`, `week_start` y `requested_by` = el `id` del usuario del token.
- **409 `pipeline_run_in_progress`:** hay una fila `running` de menos de 30 min en `pipeline_runs`, o un flow run activo (`SCHEDULED`, `PENDING` o `RUNNING`) del deployment `manual` en Prefect. El flow lo comprueba otra vez en `start_run` (índice único parcial) y el deployment tiene concurrencia 1.
- **503 `pipeline_unavailable`:** sin `PIPELINE_PREFECT_API_URL`, o el servidor de Prefect no responde, no tiene el deployment o responde algo inesperado. El log (`api.reporting`) solo dice la clase del error.
- **401** sin token; **403 `forbidden`** si no es `admin`; **503 `storage_unavailable`** si la base no responde.

## 52. Errores de estas rutas

| Código | `code` | Cuándo |
|---|---|---|
| 401 | `not_authenticated` | sin token o con uno no válido (las tres rutas) |
| 403 | `forbidden` | `POST` sin rol `admin` |
| 404 | `week_not_computed` | `GET` de KPI de una semana que ninguna corrida `completed` cubre |
| 404 | `pipeline_run_not_found` | `GET latest` sin corridas |
| 409 | `pipeline_run_in_progress` | `POST` con una corrida en marcha o programada |
| 422 | `validation_error` | `week_start` no es una fecha, no es lunes, es la semana en curso o futura, o sale de la retención; campo desconocido en el cuerpo |
| 503 | `pipeline_unavailable` | `POST` sin Prefect configurado o disponible |
| 503 | `storage_unavailable` | la base no responde, o falta el esquema `reporting` (migración sin aplicar; log `reporting schema is unavailable: <Clase>`) |

## 53. Configuración, persistencia y pendiente

- **Configuración:** `PIPELINE_PREFECT_API_URL` (§7). Las lecturas usan la base de la API (`DATABASE_URL`), que es donde el pipeline escribe el esquema `reporting`.
- **Tablas:** `reporting.weekly_office_program_performance` (DDL del BRIEFING + `run_id` y `CHECK` aditivos) y `reporting.pipeline_runs`, con RLS sin políticas y sin privilegios para `PUBLIC` ni los roles de la Data API de Supabase (§2.7 y §3.3 del diseño). Las crea `python -m business_performance.migrate` (desde `data/pipelines`), nunca la API.
- **Tests:** `tests/test_reporting_api.py` (contrato y códigos, sobre SQLite con `ATTACH … AS reporting`) y `tests/test_reporting_architecture.py`. La SQL del pipeline contra PostgreSQL la prueba `data/pipelines/tests/test_repository_postgres.py`.
- **Pendiente:** P1 (clasificación de activos por programa): hasta entonces, todas las filas llevan `programme_id = _unassigned`.

---

# Parte J — Cola de tareas asíncronas (DEV-55)

Ticket #DEV-55 (enunciado solo local en `contexts/dev-55/`). Análisis y decisiones A1–A16: [`docs/async-tasks/analysis.md`](../../docs/async-tasks/analysis.md). Código de la cola: [`services/task_queue/`](../task_queue/README.es.md). La API solo usa `task_queue.client` y `task_queue.names` (productor); el cálculo lo hace el worker, un proceso aparte (servicio `worker` de Compose).

## 54. `GET /telemetry/report` → 202

- Ver §48: mismas validaciones (422) y autenticación; responde `202 {"task_id": "<uuid>"}` con `Location: /tasks/<uuid>` y `Cache-Control: no-store`.
- **Mensaje:** `task_queue.telemetry_report` con `{"start": "<ISO>", "end": "<ISO>"}` ya resueltos (formato del envelope, `2026-11-05T12:00:00.000Z`). Nunca datos: el worker lee `telemetry_events`.
- **Sin base:** la ruta no abre ninguna conexión (el 202 no espera a Supabase). Medido en el stack aislado con 500 049 eventos y dos reportes en curso: p95 de 32,9 ms en cliente y 30,0 ms en `api.timing` (`docs/async-tasks/analysis.md`, parada 3).

## 55. Deduplicación y metadatos (A4, A10)

- Al encolar, la API guarda en Redis (base de resultados) `nexova:task:<id>` → `{owner_id, task_name, enqueued_at}` **antes** de publicar (un `GET /tasks/{id}` inmediato nunca da 404) y `nexova:dedupe:<tarea>:<usuario>:<combinación>` → `<id>` con 60 s.
- **TTL de los metadatos:** 7 días mientras la tarea está en cola o en curso (un worker parado horas no convierte una tarea viva en 404); al terminar (éxito o fallo definitivo), el worker lo baja a 3600 s, el mismo con el que Celery guarda el resultado. Después, 404.
- Si publicar falla, se borran los metadatos y la deduplicación de esa tarea y la respuesta es 503.

## 56. `GET /tasks/{task_id}`

- Bearer, cualquier rol; `Cache-Control: no-store`.
- **200:** `{"task_id", "status", "result"}`. Solo el propietario o un `admin`.
- **404 `task_not_found`:** id inexistente o caducado, id que no es UUID, o tarea de otro usuario (mismo cuerpo: no se confirma que exista). Celery respondería `PENDING` a cualquier id; la clave de metadatos lo evita.
- **503 `task_queue_unavailable`:** sin `REDIS_URL` o con Redis caído. Con el servicio `redis` de Compose parado, el nombre tarda ~4 s en no resolverse (DNS de Docker), y eso es lo que tarda el 503.

| Estado de Celery | `status` |
|---|---|
| `PENDING`, `RECEIVED` | `pending` |
| `STARTED`, `RETRY` | `started` (monótono: no vuelve a `pending` entre reintentos) |
| `SUCCESS` | `success` |
| `FAILURE`, `REVOKED` | `failure` |

- **`result`:** `null` en `pending` y `started`; en `success`, el esquema de la tarea (`TelemetryReport` de §48); en `failure`, `{"code": "task_failed", "detail": "the task failed"}`, sin clase, mensaje ni traza.

## 57. Reintentos, DLQ y logs (A8, A9, A12)

- Se reintentan los errores transitorios de la base (`OperationalError`, `InterfaceError`, `TimeoutError` de SQLAlchemy, **también envueltos** por `pandas.read_sql`), con `max_retries=3` (4 ejecuciones) y cuenta atrás `2·2^n + U(0, 2)` s, nunca inmediata.
- Fallo definitivo → fila en `ops.task_dead_letters` (`attempt`, `retries`, motivo, clase y mensaje redactado) o, si la base no responde o la tabla no existe, una línea `status=dead_letter_not_stored` con todos los campos. Una línea de log por ejecución con `task_id`, intento, estado y duración.
- Cada consulta de la tarea lleva `SET LOCAL statement_timeout` (110 s; `TASK_QUEUE_STATEMENT_TIMEOUT_MS` lo baja en la demostración de A13).

## 58. Configuración, tests y pendiente

- **Configuración:** `REDIS_URL` (§7). En Compose, `REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379/0` en el `.env`; el worker recibe además `DATABASE_URL`.
- **Tests:** `tests/test_telemetry_report.py` (el contrato de §48 adaptado al 202: el resultado se lee de `/tasks`) y `tests/test_tasks_api.py`, con el cliente real de `task_queue` y dobles en memoria (`task_queue.memory`); los de la cola, en `services/task_queue/tests/`.
- **Frontend:** el backoffice (`/telemetry`) encola y sondea `GET /tasks/{id}` desde la parada 4 (A16; reglas en `uis/backoffice/CLAUDE.md`, «Reporte técnico»).

---

# Parte K — Base de conocimiento de ventas (Hito 7, RAG)

Briefing: [`docs/training-rag/milestone-7-rag-knowledge-base.md`](../../docs/training-rag/milestone-7-rag-knowledge-base.md). Análisis y decisiones: [`docs/rag/analysis.md`](../../docs/rag/analysis.md) (§4 G y §7). La recuperación y la generación viven en [`data/pipelines/knowledge_rag.py`](../../data/pipelines/knowledge_rag.py) (`query()`), que la imagen copia en `/pipelines`; la API no recupera ni genera: el router solo llama a `query()` (`app/modules/knowledge/`).

## 59. `POST /knowledge/query`

- Bearer, cualquier rol. Sin token o con uno no válido → 401 `not_authenticated` (antes de validar el body).
- **Body:** `{"question": str}`. Se quitan los espacios de los extremos; vacía, solo espacios o con más de **500 caracteres** → 422 `validation_error`. Un campo no previsto (p. ej. `top_k`) → 422 (`extra="forbid"`). El 422 nunca repite la pregunta (§5).
- **200:** `{"answer": str}` y ninguna otra clave: el texto plano de la respuesta, con la lista «Fuentes:» que escribe el modelo. **Nunca** chunks, scores ni payloads de Qdrant: solo van al log del servidor (`nexova.knowledge`: conteo, scores y citas, sin textos).
- **`Cache-Control: no-store`** en el 200 y en el 503: cada respuesta se genera para una pregunta.
- **Pregunta fuera del dominio:** 200. Ningún chunk supera `RAG_MIN_SCORE`, el modelo recibe el contexto vacío y responde que la base de conocimiento no tiene información suficiente (comprobado en la eval: `data/eval/rag/evaluation_report.md`). No es un error.

## 60. El handler no bloquea el bucle de eventos

`query()` es síncrona y tarda segundos (embedding, Qdrant y generación). El handler es `def`, así que FastAPI lo ejecuta en su threadpool y el bucle sigue atendiendo otras peticiones (`GET /health` responde mientras una consulta lenta está en curso; lo comprueba `tests/test_knowledge_api.py`).

## 61. Fallos → 503 (nunca un 200 vacío)

| Causa (`knowledge_rag.failure_reason`) | `code` | `detail` |
|---|---|---|
| Falta una variable del RAG o tiene un valor inválido | `knowledge_not_configured` | El asistente de conocimiento no está configurado. Avisa al equipo técnico. |
| El proveedor responde 429 (límite de frecuencia del gateway) | `knowledge_rate_limited` (+ `Retry-After: 60`) | El asistente está recibiendo demasiadas consultas. Vuelve a intentarlo en un minuto. |
| Timeout del proveedor (embedding o generación) o de Qdrant | `knowledge_timeout` | El asistente no ha respondido a tiempo. Vuelve a intentarlo en unos segundos. |
| Qdrant caído, error 5xx o de conexión del proveedor, o cualquier otro fallo | `knowledge_unavailable` | El asistente de conocimiento no está disponible en este momento. Vuelve a intentarlo más tarde. |
| El modelo devuelve una respuesta vacía o cortada (`GenerationError`) | `knowledge_generation_failed` | No se ha podido generar una respuesta. Vuelve a intentarlo o reformula la pregunta. |

- Cada 503 deja una línea en el log por `app/core/errors.py` (`log_knowledge_failure`): `knowledge query failed: reason=<causa> error=<clase>[ http_status=<n>]`. Nunca el mensaje de la excepción (puede llevar la URL, el modelo o el cuerpo de la respuesta del proveedor) ni la pregunta.
- **Tiempo acotado** (medición en `docs/rag/analysis.md` §7): la consulta interactiva no reintenta (`LLM_MAX_RETRIES = 0`: tras un 429 el SDK esperaría el `Retry-After: 60` del gateway) y cada llamada tiene su límite: conexión 2 s, embedding 4 s, Qdrant 3 s y generación 12 s. Peor caso ≈ 2 + 4 + 3 + 2 + 12 = 23 s. Con el servicio `qdrant` de Compose parado, el 503 tarda ~8,5 s (el nombre `qdrant` tarda ~4 s en no resolverse en el DNS de Docker, como Redis en §56). Los scripts por lotes (`setup()`, la eval) sí reintentan (`use_batch_retries()`).

## 62. Configuración y tests

- **Configuración:** las variables del RAG (§7) no las lee `Settings`: la API arranca sin ellas y `knowledge_rag` se importa en la primera consulta. Con Docker, solo `api` las recibe (por su `env_file`; lo fija `tests/test_knowledge_architecture.py`).
- **Tests:** `tests/test_knowledge_api.py`, con `app.state.knowledge_query` simulada y las excepciones reales del SDK de OpenAI, de qdrant-client y de `knowledge_*.py`: 200 con solo `answer`, 401, 422 (vacío, en blanco, demasiado largo, tipo, campo extra), un 503 por causa sin detalles internos, `Retry-After`, el log por `core/errors.py`, la API sin configuración del RAG, el handler que no es una corrutina y una consulta lenta que no bloquea `/health`. La recuperación y la generación se prueban en `tests/pipelines/test_rag.py` (venv de `services/api`).

---

# Parte L — Agente LangGraph de la base de conocimiento (Hito 8, Partes 1 y 2)

Análisis y decisiones: [`docs/agent/analysis.md`](../../docs/agent/analysis.md); diseño del grafo: [`docs/agent/agent-design.md`](../../docs/agent/agent-design.md). El grafo vive en [`services/agent/`](../agent/) (la imagen lo copia junto a `app/` y se importa como `agent`) y llama a `retrieve()` y `generate_answer()` de `knowledge_rag` como nodos separados. La API no recupera ni genera: el router solo ejecuta el runner que `create_app` deja en `app.state.agent_runner` (`app/modules/agent/`).

**Parte 2 (herramientas fuera del RAG, §67):** el agente decide, por el contenido de la pregunta, si responde la base de conocimiento, el gestor de incidencias (Parte E) o el inventario (Parte F), o una incidencia y la base de conocimiento a la vez. Análisis y decisiones: [`docs/agent/tools-analysis.md`](../../docs/agent/tools-analysis.md); diseño: [`docs/agent/agent-design.md`](../../docs/agent/agent-design.md) §10.

## 63. `POST /agent/query`

- Convive con `POST /knowledge/query` (Parte K), que no cambia.
- Bearer, cualquier rol. Sin token o con uno no válido → 401 `not_authenticated` (antes de validar el body).
- **Body:** el mismo esquema que `/knowledge/query` (`KnowledgeQuestion`, §59): `{"question": str}`, de 1 a 500 caracteres tras quitar los espacios de los extremos, sin campos de más. Lo inválido → 422 `validation_error` **antes de ejecutar el grafo** (sin corrida ni trace). El nodo `receive_question` repite la validación para quien llame al grafo directamente; si el runner devolviera una pregunta inválida, la ruta respondería 422 con el texto del nodo, nunca un 200 vacío (inalcanzable por HTTP).
- **200:** `{"answer": str, "run_id": str}` y ninguna otra clave. `run_id` es un UUID v4 que identifica la corrida y su trace (§65). **Nunca** chunks, scores ni la ruta del grafo.
- **`Cache-Control: no-store`** en el 200 y en el 503.
- **Pregunta de una tool (Parte 2):** 200 con una respuesta de plantilla, sin LLM, que termina en «Fuentes: gestor de incidencias» o «Fuentes: inventario»; si la tool falla, 200 con una respuesta fija y honesta (§67). El contrato no cambia: solo `answer` y `run_id`.
- **Pregunta fuera del dominio:** 200 con la respuesta fija «La base de conocimiento no tiene información suficiente para responder a esta pregunta.» y «Fuentes: ninguna». **Difiere a propósito de `/knowledge/query`:** cuando ningún chunk supera `RAG_MIN_SCORE`, el agente no llama al modelo (nodo `no_information`); `/knowledge/query` sí lo llama con el contexto vacío (§59).

## 64. Fallos → los mismos 503 de la Parte K

Cualquier excepción del grafo (de `retrieve()`, de `generate_answer()` o inesperada) pasa por `app.modules.knowledge.service.unavailable`: la misma clasificación (`knowledge_rag.failure_reason`), los mismos cinco `code` y mensajes de §61, el mismo `Retry-After: 60` en `knowledge_rate_limited` y la misma línea de log en `core/errors.py` (`knowledge query failed: reason=… error=…`). Nunca la URL, el modelo, el mensaje de la excepción ni el `run_id`. El handler es `def` (threadpool), como en §60.

**El fallo de una tool o del enrutador no es un 503** (Parte 2): el grafo lo resuelve dentro (respuesta fija de §67, o la ruta de conocimiento si falla el enrutador) y la petición responde 200. El 503 queda para el RAG: en una pregunta mixta, un fallo de `retrieve` o `generate` sigue siendo el 503 de esta sección.

## 65. Checkpointing y trace

- **Checkpoint:** el grafo se compila una vez en `create_app` con un `InMemorySaver`; cada corrida usa su `run_id` como `thread_id`. Antes de borrar el hilo, el runner lee su historial (`get_state_history`) y lo guarda en el trace (`checkpoints`); en cuanto el trace está guardado (haya ido bien o mal), borra el hilo (`delete_thread`): la memoria no crece con las peticiones. Exige `--workers 1`, como la caché (Parte G).
- **Trace:** un JSON por corrida en `AGENT_TRACES_DIR` (§7), escrito de forma atómica: `run_id`, fecha, pregunta (cortada a 500), modelo de generación, umbral y `top_k`, resultado (`answered`, `no_information`, `invalid_question` o `failed`), respuesta, error (`{"node", "class"}`, nunca el mensaje) y, por nodo en orden: nombre, inicio, duración, ruta elegida (el nodo que se ejecutó después, o `__end__`), resultado (número de chunks con `source_document`, `section` y `score`, **sin el texto**; longitud y texto de la respuesta) y error; y, desde la versión 2 (`trace_version`), `checkpoints`: los del hilo, del más antiguo al más reciente, con `checkpoint_id`, `step`, `source`, `written_by` y `next` (`null` sin checkpointer o si no se pueden leer). Desde la versión 3 (Parte 2): `sources_used` (las fuentes consultadas, en orden: `incidents`, `inventory`, `knowledge`), `route` (la decisión **validada** del enrutador: fuentes, argumentos, `unsupported_filters`, `router_fallback`, `fallback_reason`, `fallback_rule` y lo descartado; nunca el texto del modelo) y, en cada nodo de tool, `tool`: entrada, salida resumida (ids y estados; o id, SKU y stock; **nunca el título ni la `description`**), causa (`timeout`, `unavailable`, `not_found`, `no_reference`, `unsupported_filter`) y clase del error. Los traces de las versiones 1 y 2 se siguen leyendo (`list` deduce sus fuentes del camino). Retención: los 500 más recientes. Si no se puede escribir, la respuesta se entrega igual.
- **Consulta:** `docker compose exec api python -m agent.cli show <run_id>` (y `list`, con las fuentes de cada corrida en orden).
- **LangSmith:** nunca. `langsmith` llega como transitiva de `langgraph`, y `services/agent` fija sus banderas de trazado a `false` antes de importar `langgraph`.

## 66. Configuración y tests

- **Configuración:** `AGENT_TRACES_DIR` (opcional). Compilar el grafo no importa `knowledge_rag`: la API arranca sin las variables del RAG y solo las consultas responden 503 `knowledge_not_configured`.
- **Tests:** `tests/test_agent_api.py` (el grafo y el runner reales con un doble de `retrieve`/`generate_answer` y los traces en una carpeta temporal): 200 con `answer` y `run_id`, trace sin checkpoint residual, una recuperación y una generación, sin información sin modelo, 401, 422 antes del grafo, cada 503 desde cada nodo sin detalles internos, `Retry-After`, el log de `core/errors.py`, el trace del fallo, la compilación en `create_app`, `AGENT_TRACES_DIR` y el handler `def`. `tests/test_agent_architecture.py`: imagen, Compose, dependencias e importaciones. El grafo, en `tests/pipelines/test_agent_graph.py`, y los evals contra traces reales, en `tests/pipelines/test_agent_evals.py` (venv de `services/api`). Parte 2: en `test_agent_api.py`, que `create_app` entrega a las tools su propio repositorio y su propio motor, el estado de una incidencia creada por la propia API, el 200 de un UUID inexistente y de un gestor caído (con su causa en el trace) y el stock del motor de la app; `tests/test_agent_readers.py` (lectores: solo lecturas, sin `description`, archivo sin cambios, sesión de solo lectura en SQLite y, con `AGENT_READERS_TEST_DATABASE_URL`, en un PostgreSQL local); `ReadOnlyToolsTests` en `test_agent_architecture.py` (el código de las tools no llama a ningún método de escritura); y las tools y el enrutador con dobles en `tests/pipelines/test_agent_tools.py`.

## 67. Herramientas fuera del RAG (Parte 2)

- **Transporte y autenticación:** en proceso. `create_app` pasa a las tools `IncidentRepositoryReader` sobre `app.state.incident_repository` (la misma instancia que sirve `GET /api/incidents`) e `InventoryServiceReader` sobre `app.state.inventory_engine` (el motor de `GET /inventory/products`). No hay llamada HTTP ni token que reenviar: `POST /agent/query` ya exige el mismo Bearer, de cualquier rol, que esas dos rutas, así que nadie lee por el agente lo que no podría leer por ellas.
- **Solo lecturas:** los lectores exponen `get`/`find` (incidencias) y `get`/`all` (inventario) y nada más (`__slots__` con la instancia, sin otros métodos). La sesión del inventario hace `SET TRANSACTION READ ONLY` y `SET LOCAL statement_timeout = 3000` en PostgreSQL (`PRAGMA query_only` en SQLite) y siempre termina en `rollback`.
- **Enrutador (`route_question`):** `GENERATION_MODEL` con el cliente de `knowledge_index`, `temperature=0`, límite de 5 s y salida JSON validada con un esquema; después, validación determinista: fuentes conocidas, una tool por corrida y antes que `knowledge`; un id o prefijo (≥ 8 hexadecimales) solo si aparece literalmente en la pregunta (con o sin guiones) y, si lo hay, sin filtros, para no decir «no encuentro» de una incidencia que existe con otro estado; filtros solo del vocabulario de `nexova_shared`. Los criterios que el gestor no tiene (un valor fuera del vocabulario o algo que no es de ningún filtro, como «urgentes») quedan en `unsupported_filters`. Solo si el modelo falla, tarda o devuelve algo inválido decide una regla fija (`router_fallback: true`, con `fallback_reason` y `fallback_rule`): con una referencia de incidencia en la pregunta, `incidents` con ella (`incident_reference`); si no, la ruta de conocimiento (`knowledge`), como la Parte 1.
- **Tools:** `lookup_incidents` (por `incident_id`, por prefijo o por filtros `status`/`category`/`origin`/`branch`; `limit` ≤ 10; salida `found`, `total` y la lista con `id`, `title`, `category`, `status`, `origin`, `branch`, `created_at`, `updated_at`, **sin `description`**) y `lookup_inventory` (por id o por nombre/SKU; `limit` ≤ 10; `id`, `sku`, `name`, `category`, `office`, `current_stock`). Límite explícito: `TOOL_TIMEOUT_SECONDS = 3`.
- **Respuesta:** `compose_tool_answer` con una plantilla determinista (sin LLM): el estado o el stock son exactamente los que devolvió la tool. Un listado de incidencias dice qué filtros aplicó («Filtros aplicados: …») y, si algún criterio no se pudo aplicar, empieza por eso («No he podido filtrar por «Madrid»: …»), antes del recuento. En una pregunta mixta, la tool va primero y el RAG recibe solo la parte de conocimiento (`route.knowledge_question`); `combine_answers` une los dos textos y sus fuentes. Ningún dato de la incidencia llega al modelo.
- **Fallback (`tool_fallback`):** respuesta fija, sin LLM y sin ningún estado ni stock: timeout o servicio no disponible («No he podido confirmar el estado de esa incidencia ahora mismo…»), registro inexistente («No encuentro ninguna incidencia con ese identificador…») pregunta sin referencia utilizable, o pregunta que solo da criterios que el gestor no tiene («El gestor de incidencias no tiene la sucursal «Madrid». Las sucursales son: …»: sin leer, contar ni listar nada). El resultado de la corrida es `tool_fallback` y el trace guarda la causa y la clase del error.

---

# Parte M — Recepción y enrutamiento de RFPs (Hito 9, Parte 1)

Análisis y decisiones: [`docs/rfp/analysis.es.md`](../../docs/rfp/analysis.es.md); diseño: [`docs/rfp/design.es.md`](../../docs/rfp/design.es.md); contrato del paso a la Parte 2: [`docs/rfp/handoff-contract.es.md`](../../docs/rfp/handoff-contract.es.md). La API guarda el PDF, crea el ticket, lo encola y lee: el grafo de agentes vive en [`data/pipelines/rfp_intake/`](../../data/pipelines/rfp_intake/) y lo ejecuta el worker de la cola (Parte J). Ninguna ruta espera al análisis ni importa `langgraph` (`tests/test_rfp_architecture.py`).

## 68. Rutas

Las tres con Bearer, cualquier rol (la bandeja de Ventas es común: un ticket no es de quien lo subió), y `Cache-Control: no-store`.

| Ruta | Éxito | Errores propios |
|---|---|---|
| `POST /rfp/tickets` (multipart, campo `file`) | **202** `{ticket_id, status: "analizando"}` + `Location: /rfp/tickets/{ticket_id}` | 400 `invalid_pdf` (no empieza por `%PDF-` o está vacío); 413 `file_too_large` (el cuerpo supera `MAX_UPLOAD_BYTES`); 415 `unsupported_file_type` (extensión o tipo declarado); 503 `task_queue_unavailable` o `storage_unavailable` |
| `GET /rfp/tickets?limit=50` (1–200) | 200, lista con los más recientes primero | 422 |
| `GET /rfp/tickets/{ticket_id}` | 200, el detalle | 404 `rfp_ticket_not_found`; 422 si no es un UUID |

- **Orden del `POST`:** valida el PDF → escribe `data/raw/rfp/<ticket_id>.pdf` de forma atómica → inserta el ticket y confirma → publica el mensaje, que lleva **solo** `ticket_id`. Si la base falla, se borra el archivo; si falla la cola, también la fila: un 503 nunca deja un ticket a medias.
- **El nombre del archivo** del cliente se guarda limpio (`original_filename`) y nunca forma una ruta ni sale en un error.

## 69. Estados

- **De negocio (`status`):** `analizando` → `descartado` | `analisis_completo`, y nada más en la Parte 1 (`nexova_shared.rfp.validate_transition`, y un `CHECK` en la base).
- **Técnico (`pipeline.state`):** `queued`, `running` o `failed` mientras el ticket está en `analizando`; `null` al terminar. Un fallo deja `status = analizando` y `pipeline.state = failed`, con `error_cause` de un vocabulario cerrado (`rate_limited`, `timeout`, `llm_unavailable`, `invalid_agent_output`, `conversion`, `empty_document`, `config`, `storage`, `time_limit`, `stale`, `internal`). La clase de la excepción se guarda en la base y no sale por la API; su mensaje no se guarda en ningún sitio.

## 70. Detalle del ticket

`RfpTicketDetail` = los campos del listado (`ticket_id`, `original_filename`, `status`, `pipeline`, `client_name`, `departments`, `created_at`, `updated_at`) más:

- `classification` (`is_rfp`, `confidence`, `reason`): en un ticket descartado, el motivo.
- `document`: tamaño del Markdown y legibilidad, o `readability_note` con el motivo si no hay métricas.
- `metadata` (`null` si se descartó): cliente, sede, moneda (derivada de la sede), servicios, alcance, plazo (tal como lo escribe el documento) y presupuesto. Lo que la RFP no dice es `null`.
- `department_sections`: una por departamento activo, con su responsable (BRIEFING §2.1), `key_aspects` (cada uno con los fragmentos que lo sostienen), `open_questions` y `source_excerpts` (referencias a los fragmentos, no el documento).
- `summary`: `overview`, `workstreams` («qué pedir a quién»), `open_questions`, `conflicts` y `unmapped_requests`.
- `handoff_status` (`pending` al terminar; `consumed` lo pone la Parte 2, §72) y `last_run`: nodos en orden con su duración, departamentos y número de llamadas al modelo.

## 71. Tablas y configuración

- `rfp_tickets`, `rfp_metadata` (1:1), `rfp_department_sections` (PK ticket + departamento) y `rfp_pipeline_runs` (una fila por corrida, con su trace). En la base de `DATABASE_URL`, con RLS y sin permisos para los roles de la Data API. Solo las crea `python -m app.modules.rfp.migrate` (`--dry-run` primero; `--allow-demo` para una base que no es local): nunca el arranque.
- `RFP_UPLOAD_DIR` (opcional; por defecto `data/raw/rfp` de la raíz, ignorada por git). En Docker, la misma carpeta montada en `api` y `worker`.
- **Tests:** `tests/test_rfp_tables.py`, `tests/test_rfp_api.py` y `tests/test_rfp_architecture.py`. El grafo, en `tests/pipelines/test_rfp_*.py`.

---

# Parte N — Generación y evaluación de respuestas a RFP (Hito 9, Parte 2)

Análisis y decisiones: [`docs/rfp/response-analysis.es.md`](../../docs/rfp/response-analysis.es.md); diseño: [`docs/rfp/response-design.es.md`](../../docs/rfp/response-design.es.md); contrato del paso a la Parte 3: [`docs/rfp/handoff-p3-contract.es.md`](../../docs/rfp/handoff-p3-contract.es.md). La API solo lee: el worker lanza la respuesta al terminar el análisis (`task_queue.rfp_response`) y el grafo vive en [`data/pipelines/rfp_response/`](../../data/pipelines/rfp_response/). No hay ruta para lanzarla; un ticket anterior a la Parte 2 entra con `scripts/rfp_tickets.py respond`.

## 72. Lo que cambia en `/rfp/tickets`

Solo se añaden campos y valores; las rutas y los errores de la Parte M no cambian.

- **`status`** admite además `generando_borrador`, `en_evaluacion` (sin tilde) y `needs_human_review`. Es la columna `rfp_tickets.status`, la única fuente del estado de negocio en las Partes 1 y 2.
- **`handoff_p3_status`** (lista y detalle): `null`, `ready` (todas las secciones han terminado) o `consumed` (lo pondrá la Parte 3). `en_evaluacion` con `ready` significa que todas han pasado.
- **`pipeline.state`** describe también la respuesta: `queued` en cuanto termina el análisis de un ticket con departamentos, y `null` al acabar.
- **`department_sections[].draft`:** `null` hasta que se empieza; después, `section_status` (`generating`, `evaluating`, `passed`, `needs_human_review`), `iteration`, `max_iterations`, `content` (texto plano o `null`), `evaluation` (`EvaluationResult` de ese borrador, o `null` mientras se evalúa) y `updated_at`.
- **`last_response_run`:** la última corrida de la respuesta, con la forma de `last_run`, que sigue siendo la del análisis.

## 73. `GET /rfp/tickets/{ticket_id}/iterations`

Bearer, cualquier rol, `Cache-Control: no-store`. **200** con cada borrador evaluado, por departamento e iteración: borrador, fuentes, evaluación, duración y llamadas al modelo. Lista vacía si la respuesta no ha empezado. 404 `rfp_ticket_not_found`; 422 si no es un UUID.

## 74. `EvaluationResult`

`{department_id, readability: {pass, score, details}, relevance: {pass, missing_aspects}, compliance: {pass, rule_ids, violations, checked_rule_ids}, overall_pass, feedback_for_generator}`, en [`app/modules/rfp/evaluation.py`](./app/modules/rfp/evaluation.py). `rule_ids` son las reglas incumplidas. Reglas y umbrales en el diseño, §4.

## 75. Tablas y tests

- Se añaden columnas a `rfp_tickets`, `rfp_department_sections` y `rfp_pipeline_runs`, y la tabla `rfp_section_iterations`, con el mismo `python -m app.modules.rfp.migrate`. La única restricción existente que cambia es `ck_rfp_tickets_status`, que se amplía con los estados de la Parte 2.
- **Tests:** los tres `tests/test_rfp_*.py`. El ciclo, en `tests/pipelines/test_rfp_{evaluators,generators,response_graph,response_runner}.py`.
