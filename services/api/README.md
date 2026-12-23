# services/api — API de Nexova

Una sola aplicación FastAPI con estos dominios:

- **Analizador de incidentes** (`/api/incidents/*`) — descrito a continuación.
- **Directorio de proveedores** (`/suppliers*`, FastAPI + TinyDB + Pydantic) — ver [Directorio de proveedores](#directorio-de-proveedores) y `SPECS.md` Parte B.
- **Autenticación (AUTH-01)** (`/auth`, `/users`, `/profiles`; JWT + bcrypt, `User`/`Profile` en TinyDB) — ver [Autenticación](#autenticación-auth-01), `SPECS.md` Parte C y [`docs/auth-api.md`](../../docs/auth-api.md). **Todas las rutas de incidentes y proveedores exigen un JWT válido.**
- **Gestor centralizado de incidencias** (`/api/incidents`, `/api/incidents/summary`, `/api/incidents/{id}`; TinyDB + seed del histórico; validación con **400**, no 422) — ver [Gestor centralizado de incidencias](#gestor-centralizado-de-incidencias) y `SPECS.md` Parte E.
- **Inventario (Hito 5)** (`/inventory/products*`, `/inventory/orders*`; activos y órdenes en PostgreSQL de Supabase con SQLModel, usuarios en TinyDB; **exige `DATABASE_URL`**) — ver [Inventario (Hito 5)](#inventario-hito-5) y `SPECS.md` Parte F.

## Analizador de incidentes

API HTTP (FastAPI) que expone el análisis del CSV de incidentes de soporte de Nexova (Atención al Cliente — Roberto Díaz). Es una **capa fina** sobre el núcleo [`packages/incident-analyzer`](../../packages/incident-analyzer/README.md): no contiene reglas, métricas, redondeo ni formato de exportación propios. La CLI [`scripts/analyze.py`](../../scripts/analyze.py) usa el mismo núcleo, así que el mismo CSV da los mismos números por ambas vías.

- Contrato HTTP, errores y decisiones: [`SPECS.md`](./SPECS.md).
- Requisitos funcionales: [`docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md`](../../docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md). Ese documento no define ninguna API: las rutas son una decisión de implementación (ver `SPECS.md` §2).

> ⚠️ **Uso local.** Las rutas con datos exigen JWT (AUTH-01), pero el servicio sigue pensado para un único proceso local (estado en memoria, TinyDB). No exponerlo públicamente con datos reales.

## Endpoints

Columna *Auth*: 🔓 pública · 🔒 JWT válido · 👤 propio usuario o admin · 🛡️ solo admin.

| Método | Ruta | Auth | Descripción |
|---|---|---|---|
| `POST` | `/api/incidents/analyze` | 🔒 | Analiza un CSV (`multipart/form-data`, campo `file`) y devuelve las métricas en JSON |
| `GET` | `/api/incidents/results/export` | 🔒 | Descarga `results.csv` (`metric,value`) del último análisis |
| `GET` | `/health` | 🔓 | Liveness |
| `POST` | `/suppliers` | 🔒 | Registra un proveedor (201) |
| `GET` | `/suppliers` | 🔒 | Lista proveedores; filtros opcionales `?country=` y `?category=` |
| `GET` | `/suppliers/{id}` | 🔒 | Detalle de un proveedor (404 si no existe) |
| `PATCH` | `/suppliers/{id}/rate` | 🔒 | Cambia `monthly_rate` y registra `updated_at` |
| `PATCH` | `/suppliers/{id}/status` | 🔒 | `active` / `suspended` |
| `DELETE` | `/suppliers/{id}` | 🔒 | Elimina un proveedor (204; la UI no lo expone) |
| `POST` | `/users` | 🔓 | Registro (`role=user`) + `Profile` inicial opcional (`name`, `phone`, `address`) |
| `GET` | `/users` | 🛡️ | Lista usuarios |
| `GET` | `/users/{id}` | 👤 | Detalle de un usuario |
| `PUT` | `/users/{id}` | 👤 | Cambia `email`; `password` y `role` solo un admin (los demás cambian su contraseña con `POST /auth/change-password`) |
| `DELETE` | `/users/{id}` | 👤 | Elimina el usuario y su `Profile` (204) |
| `POST` | `/auth/login` | 🔓 | Formulario OAuth2 (`username` = email, `password`) → JWT |
| `GET` | `/auth/me` | 🔒 | `email`, `role` y `Profile` del usuario autenticado |
| `GET` | `/profiles/me` | 🔒 | Perfil del usuario autenticado |
| `PUT` | `/profiles/me` | 🔒 | Actualiza `name`, `phone`, `address` del propio perfil |
| `POST` | `/auth/forgot-password` | 🔓 | `{email}` → envía un enlace de restablecimiento si el email existe; siempre 200 (AUTH-03) |
| `POST` | `/auth/reset-password` | 🔓 | `{token, new_password}` → cambia la contraseña; 400 si el token es inválido, caducó o ya se usó |
| `POST` | `/auth/change-password` | 🔒 | `{current_password, new_password}` → cambia la contraseña; 400 si la actual es incorrecta |
| `POST` | `/api/incidents` | 🔒 | Gestor de incidencias: registra una incidencia (201, nace `open`); 400 por campo |
| `GET` | `/api/incidents` | 🔒 | Lista incidencias (más recientes primero); filtros opcionales `status`, `origin`, `branch`, `category` (AND) |
| `GET` | `/api/incidents/summary` | 🔒 | Totales por estado, categoría, origen y sede (todas las claves, también a 0) |
| `GET` | `/api/incidents/{id}` | 🔒 | Detalle (id UUID; 404 si no existe o no es un UUID) |
| `PATCH` | `/api/incidents/{id}/status` | 🔒 | Cambia solo el estado; 400 `invalid_status_transition` si el ciclo de vida no lo permite |
| `GET` | `/inventory/products` | 🔒 | Inventario: activos con `current_stock` calculado |
| `POST` | `/inventory/products` | 🔒 | Registra un activo (201, stock 0); 409 si el SKU existe |
| `GET` | `/inventory/products/{id}` | 🔒 | Un activo con su stock (404 si no existe) |
| `POST` | `/inventory/orders/inbound` | 🔒 | Registra una entrada (201) |
| `POST` | `/inventory/orders/outbound` | 🔒 | Registra una asignación o un consumo (201); 400 `insufficient_stock` si supera el stock |
| `GET` | `/inventory/orders` | 🔒 | Entradas y salidas con el activo embebido, de la más reciente a la más antigua |
| `POST` | `/telemetry/events` | 🔓 | Colector de telemetría: valida cada evento por separado, guarda los válidos en `telemetry_events` con un solo insert y responde `200 {"received", "stored", "rejected"}` (`SPECS.md` Parte H) |
| `GET` | `/telemetry/report` | 🔒 | Métricas técnicas de la telemetría (Pandas), con `start_date` y `end_date` opcionales; 7 días por defecto. **Asíncrono desde DEV-55:** encola la tarea y responde `202 {"task_id"}` con `Location`; el reporte llega por `/tasks/{task_id}` (`SPECS.md` §48 y Parte J) |
| `GET` | `/tasks/{task_id}` | 🔒 | Estado (`pending`, `started`, `success`, `failure`) y resultado de una tarea de la cola; solo el propietario o un admin, 404 si no (`SPECS.md` Parte J) |
| `POST` | `/rfp/tickets` | 🔒 | Recepción de RFPs: guarda el PDF (`multipart/form-data`, campo `file`), crea el ticket y encola su análisis; **202** `{"ticket_id", "status"}` (`SPECS.md` Parte M) |
| `GET` | `/rfp/tickets` | 🔒 | Tickets, del más reciente al más antiguo, con su estado (`?limit=`, 50 por defecto) |
| `GET` | `/rfp/tickets/{ticket_id}` | 🔒 | El análisis de una RFP: metadatos, aspectos clave y responsable por departamento, preguntas abiertas y resumen |
| `GET` | `/rfp/tickets/{ticket_id}/iterations` | 🔒 | Cada borrador de la respuesta con su evaluación (`SPECS.md` Parte N) |

Sin token válido → **401**; token válido sobre un recurso ajeno o una acción de admin → **403** (`SPECS.md` §21). Ninguna respuesta incluye `password` ni `hashed_password`.

Si un archivo TinyDB (`suppliers.json`, `auth.json` o `incidents.json`) no se puede abrir, leer o escribir, o está corrupto, la ruta responde **503** `{"detail": "storage is temporarily unavailable", "code": "storage_unavailable"}`, sin la ruta del archivo. El registro dice solo el almacén y la clase del error: `storage auth is unavailable: JSONDecodeError`. Con `auth.json` dañado fallan el login y todas las rutas protegidas. Para recuperarlo, restaura el archivo desde una copia o bórralo: se perderán sus datos y, con `auth.json`, habrá que recrear el administrador con `create-admin`. Detalle: `SPECS.md` §4 y §5. Las rutas del inventario responden el mismo 503 cuando la base PostgreSQL de Supabase no responde (log `storage inventory is unavailable: <Clase>`).

Documentación interactiva de FastAPI en `http://localhost:8000/docs` con el servidor arrancado.

## Requisitos

Python 3.11 o superior (verificado con 3.14.6). Dependencias (`pyproject.toml`), acotadas a las versiones probadas (versiones exactas en [`uv.lock`](./uv.lock), versionado): `fastapi>=0.141,<0.142`, `python-multipart>=0.0.32,<0.1`, `uvicorn>=0.53,<0.54`, `tinydb>=4.9,<4.10`, `libpass[bcrypt]>=1.9.3,<1.10` y `python-jose[cryptography]>=3.5,<3.6` (AUTH-01), `sqlmodel>=0.0.48,<0.0.49` (instala SQLAlchemy 2.1) y `psycopg2-binary>=2.9.13,<2.10` (Hito 5, inventario), `celery[redis]>=5.7,<5.8` y `redis>=6.4,<9` (DEV-55, cola de tareas: la API encola y el worker de [`services/task_queue`](../task_queue/README.es.md) ejecuta; celery 5.7.0 fija `python-dateutil==2.9.0.post0`, ver `docs/async-tasks/analysis.md` A14), `flower>=2.2,<2.3` en su propio grupo de uv (`flower`, solo desarrollo, fuera de la imagen de la API) y, para tests, `httpx>=0.28,<0.29` (extra `dev`, para pip) más `pytest>=9.1,<9.2` y `pytest-cov>=7.1,<7.2` (grupo `dev` de uv, AUTH-088; repite httpx). Sin librerías de configuración.

## Instalación del venv (para los tests, desde la raíz del monorepo)

**Para arrancar la API no hace falta:** se arranca con Docker (ver [Docker](#docker)). El venv solo se usa para ejecutar los tests en el host ([Tests](#tests)) y para verificar los seeds sobre bases temporales.

```bash
python -m venv services/api/.venv
# Windows (PowerShell):  services\api\.venv\Scripts\Activate.ps1
# Linux/macOS:           source services/api/.venv/bin/activate
python -m pip install -e packages/shared -e packages/incident-analyzer -e "services/api[dev]"
```

**Instalar siempre los tres en la misma orden.** El núcleo (`packages/incident-analyzer`) y la validación compartida que usa (`packages/shared`, paquete `nexova_shared`) no están publicados y **no** figuran en las dependencias de `pyproject.toml` a propósito: sus nombres están libres en PyPI y declararlos haría que pip los buscase allí (*dependency confusion*). `pip install -e "services/api[dev]"` a solas instala el servicio pero no el núcleo, y la API fallará al importar `incident_analyzer`. (Si falta solo `nexova_shared`, el núcleo lo encuentra igualmente en el monorepo, pero el venv documentado lo instala.) `.venv/` y `*.egg-info/` están en `.gitignore`.

## Docker

**Desde el ticket #infra-40, la API se arranca con Docker**, junto con el website y el backoffice, desde la raíz del monorepo:

```bash
cp .env.example .env    # una sola vez, en la raíz: rellenar JWT_SECRET_KEY y DATABASE_URL
docker compose up -d    # API en http://localhost:8000 (Swagger en /docs)
```

Guía completa (requisitos, puertos, logs, cuándo reconstruir, problemas conocidos): [`docs/local-development.md`](../../docs/local-development.md). Revisión del ticket: [`docs/infra-40-review.md`](../../docs/infra-40-review.md).

- **Imagen** ([`services/Dockerfile`](../Dockerfile), contexto `services/`): `python:3.14.6-slim` (la versión del venv), `uv` 0.12.21 y las dependencias de [`requirements.txt`](./requirements.txt) con `uv pip install --system --require-hashes`. Arranca uvicorn con `--reload`, `--host 0.0.0.0`, `--port 8000` y `--workers 1`.
- **Paquetes del monorepo:** `nexova_shared` e `incident_analyzer` entran por `PYTHONPATH` desde el contexto adicional `packages` (Compose: `additional_contexts`), sin instalarlos: no están en PyPI (ver Instalación) e instalarlos pediría `setuptools` a PyPI. En desarrollo se montan desde el host, igual que `app/`, y la API se reinicia sola con cada cambio (`--reload-dir /app/api --reload-dir /packages`).
- **Datos:** `services/api/data/` (TinyDB) se monta desde el host. El inventario está en Supabase (`DATABASE_URL`).
- **Variables:** las lee del `.env` de la raíz (`env_file` de Compose). La API sigue sin cargar archivos `.env` por sí sola.
- **Siempre con un único worker:** el último análisis vive en memoria del proceso y TinyDB (proveedores y usuarios) solo se protege con un bloqueo dentro del proceso.

### `requirements.txt`

La imagen instala `requirements.txt`, no `uv.lock`. Se genera desde `uv.lock`, **desde `services/api`**, cada vez que cambian las dependencias:

```bash
uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt
```

- `--frozen`: no toca `uv.lock`; `--no-dev`: sin pytest ni pytest-cov; `--no-emit-project`: sin la propia API.
- **No aparecen `nexova-shared` ni `nexova-incident-analyzer`**, porque no están en `uv.lock`: `pyproject.toml` no los declara a propósito (no están publicados y declararlos invitaría a buscarlos en PyPI). En la imagen entran por `PYTHONPATH`.
- Lleva los hashes de cada paquete (`--require-hashes`). `tests/test_requirements_lock.py` falla si deja de coincidir con `uv.lock` o con `pyproject.toml`, y su mensaje dice este mismo comando.
- **Flower (DEV-55):** el target `flower` de `services/Dockerfile` instala además `requirements-flower.txt` (las dependencias principales más el grupo `flower`), que se regenera a la vez, también desde `services/api`:

  ```bash
  uv export --frozen --no-dev --group flower --no-emit-project --format requirements-txt -o requirements-flower.txt
  ```

  `tests/test_requirements_lock.py` comprueba que sigue a `uv.lock`, que contiene `requirements.txt` con las mismas versiones y que Flower nunca entra en `requirements.txt`.
- Después: `docker compose up -d --build`.

### Configuración

Variables de entorno (la API **no** carga archivos `.env` por sí sola, no usa `python-dotenv`: con Docker llegan del `.env` de la raíz, documentado en [`.env.example`](../../.env.example)):

| Variable | Por defecto | Uso |
|---|---|---|
| `JWT_SECRET_KEY` | — (**obligatoria**) | Clave de firma HS256 de los JWT, mínimo 32 caracteres. Nunca en el código ni en git |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | — (**obligatoria**) | Validez del token de acceso en minutos (entero > 0) |
| `DATABASE_URL` | — (**obligatoria**) | Base PostgreSQL de Supabase del inventario (Hito 5): la URI del **Transaction pooler** (puerto 6543). Solo `postgresql://` o `postgresql+psycopg2://`. Lleva la contraseña de la base: nunca en el código ni en git. Ver [Crear la base en Supabase](#crear-la-base-en-supabase) |
| `AUTH_DB_PATH` | `services/api/data/auth.json` | Archivo TinyDB de `User` y `Profile` (API y `create-admin`). `data/` está en `.gitignore` |
| `CORS_ALLOWED_ORIGINS` | `http://localhost:3000` | Orígenes permitidos, separados por comas. `*` se rechaza al arrancar. Con Docker, el backoffice llama a la API por su mismo origen (`/backend`) y no necesita CORS; el Talent Pipeline Tracker (fuera de Docker, puerto 3002 desde #infra-40) sí, para login, registro y perfil: `http://localhost:3002` (así viene en el `.env.example` de la raíz) |
| `SUPPLIERS_DB_PATH` | `services/api/data/suppliers.json` | Archivo TinyDB del directorio de proveedores (API y seeder). `data/` está en `.gitignore` |
| `INCIDENTS_DB_PATH` | `services/api/data/incidents.json` | Archivo TinyDB del gestor centralizado de incidencias: tabla `incidents` y tabla `seed_keys` (solo el SHA-256 de la clave de origen de cada registro histórico cargado; nunca el `ticket_id` en claro). Lo usan el repositorio de `app/modules/incident_manager/` y `scripts/seed_incidents.py`. `data/` está en `.gitignore` |
| `RESEND_API_KEY` | — (opcional) | API key de [Resend](https://resend.com/) para enviar el email de restablecimiento (AUTH-03). Nunca en el código ni en git. Sin ella (y sin las dos siguientes) la API arranca, pero no envía emails |
| `EMAIL_FROM` | — (con `RESEND_API_KEY`) | Remitente, p. ej. `Nexova <onboarding@resend.dev>` (remitente de pruebas de Resend: solo entrega a la dirección de tu cuenta de Resend) |
| `PASSWORD_RESET_URL` | — (con `RESEND_API_KEY`) | URL absoluta de la página de restablecimiento del frontend; el enlace añade `?token=…`. Con Docker: `http://localhost:3001/reset-password` |
| `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES` | `30` | Vigencia del enlace, entre 15 y 60 minutos |
| `REDIS_URL` | — (opcional) | Redis de la cola de tareas (DEV-55, [`services/task_queue`](../task_queue/README.es.md)): la API encola en él y lee el estado de las tareas. Con Docker, `redis://:${REDIS_PASSWORD}@redis:6379/0` (en el `.env` de la raíz). Lleva la contraseña: nunca en el código ni en git. Sin ella, `GET /telemetry/report` y `GET /tasks/{id}` responden 503 `task_queue_unavailable` |
| `REQUEST_TIMING_LOG` | `true` | Middleware de timing: una línea por petición en el log (`api.timing`) con método, path, status y ms, sin query string ni `GET /health`. `false` lo apaga. Ver `SPECS.md` §44 |
| `RFP_UPLOAD_DIR` | `data/raw/rfp` de la raíz | Carpeta de los PDF de RFPs y su Markdown (ignorada por git). Con Docker, la misma carpeta montada en `api` y en `worker` |
| `MAX_UPLOAD_BYTES` | `1048576` (1 MiB) | Límite técnico del **body HTTP completo** (CSV + cabeceras y delimitadores multipart), **no del CSV**: el CSV máximo es algo menor. Decisión de la API, no requisito del cliente. Detalle en `SPECS.md` §3.1 |

Con Docker no hace falta definir las rutas TinyDB: por defecto apuntan a `/app/api/data/`, que es `services/api/data/` del host montada. Tras cambiar el `.env`: `docker compose up -d api`.

## Directorio de proveedores

Registro oficial de proveedores de Nexova (Patricia Solís, HR Manager). Contexto: [`docs/ligthweight-storage-api.md`](../../docs/ligthweight-storage-api.md); contrato y decisiones: `SPECS.md` Parte B.

- **Persistencia:** TinyDB en `data/suppliers.json` (configurable con `SUPPLIERS_DB_PATH`). Los datos sobreviven a reinicios. La API **no** carga datos por sí sola: sin seeder, el directorio empieza vacío.
- **Validación:** Pydantic rechaza con 422 cualquier entrada que no cumpla el modelo (país, moneda coherente, categorías, tarifa > 0, estado, fecha `YYYY-MM-DD`) antes de tocar la base.
- **`updated_at`:** lo genera el sistema (UTC) al crear y en cada cambio de tarifa; el cambio de estado no lo modifica.
- **Estados:** `active` / `suspended`. Suspender es la forma prevista de dar de baja un proveedor (se conserva el historial); `DELETE` existe en la API pero el backoffice no lo usa (`SPECS.md` §10).
- **Arquitectura:** `routes/suppliers.py` (endpoints) → modelos Pydantic de `models.py` (validan la entrada; 422 si no cumple) → `SupplierRepository` de `database.py` (única capa que toca TinyDB). El seeder (`seed.py`) usa el mismo repositorio y la misma validación.
- **Códigos HTTP:** `201` alta · `200` consultas y `PATCH` · `204` borrado · `404` `supplier_not_found` (id inexistente) · `422` `validation_error` (cuerpo, filtro o id inválidos; lista `{loc, msg, type}`) · `503` `storage_unavailable` (`suppliers.json` ilegible o corrupto). Filtros de `GET /suppliers`: `country` (`Spain`/`USA`) y `category` (una de las 9 del contexto), combinables. Contrato completo: `SPECS.md` §11–§12.

**Puesta en marcha del directorio** (desde cero):

1. Arrancar la plataforma con Docker (sección [Docker](#docker)); Swagger en `http://localhost:8000/docs`.
2. Cargar los proveedores: `docker compose exec api python -m app.seed` (ver abajo).
3. Abrir `http://localhost:3001/suppliers` en el backoffice (ver [`uis/backoffice/README.md`](../../uis/backoffice/README.md)).

### Seeder

Carga los 15 proveedores del contexto. Idempotente: solo inserta los que no existen (por `name`) y confirma en consola cuántos insertó. Con una variable de entorno inválida (por ejemplo, la configuración de email incompleta) o una base `SUPPLIERS_DB_PATH` ilegible o corrupta, escribe el motivo en stderr y termina con código `1`, sin traceback.

Con la plataforma arrancada, desde la raíz:

```bash
docker compose exec api python -m app.seed
```

La imagen no instala el proyecto, así que el atajo `seed` de `[project.scripts]` no existe dentro del contenedor: se usa `python -m`. El seeder corre en el mismo contenedor que la API; ejecutarlo sin peticiones de escritura en curso (TinyDB no coordina procesos distintos).

> **Nota sobre `uv sync`** (venv de los tests): `uv sync` sincroniza el entorno de forma **exacta** con `uv.lock` y elimina los paquetes que no declara `pyproject.toml`; en este `.venv` eso incluye el núcleo `incident-analyzer` y `nexova-shared` (instalados aparte, ver Instalación), con lo que la API de incidentes y los tests dejarían de funcionar hasta reinstalarlos. No usarlo.

## Autenticación (AUTH-01)

Contexto y guía paso a paso (incluido el flujo en `/docs`): [`docs/auth-api.md`](../../docs/auth-api.md). Contrato, decisiones D-AUTH-1…13 y matriz de permisos: `SPECS.md` Parte C.

- **Almacenamiento:** `User` (solo credenciales) y `Profile` (`name`, `phone`, `address`) viven **solo en TinyDB**, en `data/auth.json` (`AUTH_DB_PATH`), separado de los proveedores. Ids UUID propios; `Profile.user_id` = `User.id`. Nunca en PostgreSQL/Supabase.
- **Contraseñas:** hash bcrypt con `libpass` (`from passlib.hash import bcrypt`); 8 caracteres mínimo, 72 bytes máximo y sin byte NUL, validado antes del hash.
- **JWT:** HS256 con `JWT_SECRET_KEY`; claims `sub` (= `User.id`), `iat`, `exp` (+`ACCESS_TOKEN_EXPIRE_MINUTES`). Login con formulario OAuth2 en `POST /auth/login` (`username` = email): el botón **Authorize** de `/docs` funciona directamente.
- **Protección:** `get_current_user` (`app/auth/dependencies.py`) se aplica a los routers de incidentes y proveedores y a las rutas privadas de `/users`, `/auth/me`, `/auth/change-password` y `/profiles`.

### Recuperación y cambio de contraseña (AUTH-03)

Contexto: [`docs/auth-password-reset.md`](../../docs/auth-password-reset.md). Contrato y decisiones D-PWD-1…12: `SPECS.md` Parte D. **Guía para revisar AUTH-03** (endpoints, arranque, variables, validación manual paso a paso, prueba de H-1, Resend sin dominio propio, tests y deuda técnica): ese mismo documento, §5–§14.

- **Envío con Resend** por HTTP (`urllib`, sin dependencias nuevas). Configurar `RESEND_API_KEY`, `EMAIL_FROM` y `PASSWORD_RESET_URL` en el `.env` de la raíz (ver su `.env.example`) y aplicar con `docker compose up -d api`. Con el remitente de pruebas `onboarding@resend.dev` y sin dominio verificado, Resend restringe los destinatarios: para una demo, registra en Nexova un usuario con el destinatario de pruebas `delivered@resend.dev` (detalle en `docs/auth-password-reset.md` §10).
- **Token de un solo uso:** aleatorio, guardado solo como SHA-256 en `auth.json` (`password_reset_tokens`), caduca a los `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES`. Un enlace nuevo, un reset correcto o un cambio de contraseña invalidan los pendientes.
- **Sin enumeración:** `forgot-password` responde 200 con el mismo cuerpo exista o no el email; el email se envía después de responder.
- **Auditoría:** cada evento queda en `password_audit` (`auth.json`) con IP y fecha, sin email ni token.
- **Un solo camino para cambiar la propia contraseña:** `PUT /users/{id}` con `password` responde 403 si no eres admin (hallazgo H-1 de la auditoría de seguridad); usa `POST /auth/change-password`, que exige la contraseña actual. Un admin puede seguir fijando contraseñas con `PUT /users/{id}`.

### Primer administrador

`POST /users` siempre crea usuarios `user`. El primer admin se crea con un comando explícito (la contraseña se pide oculta, dos veces; no se imprime ni se pasa por argumento). Termina con código `1`, sin traceback ni crear nada, si el email ya existe, la entrada no es válida, se cancela (Ctrl+C o fin de entrada), falla la configuración o `auth.json` no se puede abrir o está corrupto:

```bash
docker compose exec api python -m app.auth.create_admin --email admin@example.com --name "Administración"
```

`docker compose exec` asigna un terminal, así que la contraseña se pide oculta igual que en local. Si el email ya existe, termina con código 1 sin tocar nada. Como el seeder, ejecutarlo sin escrituras de la API en curso (TinyDB no coordina procesos distintos).

## Limitaciones conocidas (deliberadas en esta fase)

- **El último análisis se pierde al reiniciar** el proceso: no hay persistencia.
- Se guarda **el último análisis que termina correctamente**; un POST fallido no lo cambia. Es **global al proceso**, no por usuario, y con peticiones concurrentes gana la que termina después. `X-Analysis-Id` en la exportación identifica el análisis descargado.
- **Autenticación sin estado**: no hay revocación ni refresh de tokens; cambiar o restablecer la contraseña (AUTH-03) o el rol no invalida los tokens ya emitidos hasta que expiran. Sin permisos por rol en las rutas de incidentes y proveedores (basta un token válido).
- Con `MAX_UPLOAD_BYTES` > 1 MiB, Starlette puede volcar el archivo subido a un temporal en disco durante la petición.
- Las respuestas 200 de análisis y exportación llevan `Cache-Control: no-store`.
- **Caché de lecturas en memoria** (`SPECS.md` Parte G): `GET /inventory/products` y `/inventory/products/{id}` durante 60 s, y `GET /api/incidents` y `/api/incidents/summary` durante 30 s. Las escrituras por la API la limpian al momento; **los seeds y los cambios directos en la base no**: con la API en marcha, sus datos tardan hasta el TTL en verse (o reinicia el contenedor: `docker compose restart api`). Solo es válida con `--workers 1`.

## Gestor centralizado de incidencias

Registro estructurado de incidencias de Nexova (Sergio Molina, CTO; Roberto Díaz, Customer Support Lead). Contexto: [`docs/centralized-incident-manager.md`](../../docs/centralized-incident-manager.md). Vocabulario, reglas y mapeo del CSV: [`packages/shared`](../../packages/shared/README.md) (`nexova_shared.incidents`); aquí no se repite ningún valor. Contrato HTTP y decisiones (P4-1…P4-13, tomadas por el usuario): `SPECS.md` Parte E. Interfaz web: `uis/backoffice` → `/incident-manager` y `/incident-manager/new`. **Cómo revisarlo** (comandos de PowerShell, salidas esperadas y trazabilidad): [`docs/centralized-incident-manager-review.md`](../../docs/centralized-incident-manager-review.md).

- **Persistencia:** TinyDB en `data/incidents.json` (configurable con `INCIDENTS_DB_PATH`), tablas `incidents` (id UUID v4, `created_at`/`updated_at` en UTC generados por el repositorio) y `seed_keys` (solo el SHA-256 de la clave de origen de cada registro histórico y el `id` de la incidencia creada; el `ticket_id` nunca se guarda en claro).
- **API** (`app/modules/incident_manager/router.py`, router propio con prefijo `/api/incidents` y JWT): `POST` (201), `GET` con filtros, `GET /summary`, `GET /{id}` y `PATCH /{id}/status`. A diferencia del resto de la API, **la validación responde 400** con `{"code": "validation_error", "detail": [{"field", "error", "message"}]}` (también si el body no es JSON); una transición no permitida, 400 `invalid_status_transition`. Las rutas con id usan el convertidor `uuid`: `GET /api/incidents/analyze` sigue en 405 y un id que no es UUID da 404. Prueba manual en `/docs`: *Authorize* → `POST /api/incidents` → `PATCH …/status`.
- **Repositorio** (`app/modules/incident_manager/repository.py`): filtros combinables por `status`, `origin`, `branch` y `category`; cambio de estado solo por transición válida del ciclo de vida (actualiza `updated_at`); resumen con todas las claves de cada enumerado. Sin base o con la base vacía, las lecturas devuelven lista vacía y totales a cero, y no crean el archivo.

### Seed de datos históricos (`scripts/seed_incidents.py`)

Carga el CSV del helpdesk (el del analizador de incidentes) con `origin = customer` y `branch = central`. Cada fila pasa por las 7 reglas del analizador y por el mapeo del CONTEXT (estado, categoría, `description` → `title` de 120 caracteres, `date` → `created_at` a medianoche UTC); nunca se inserta una fila tal cual. Es **idempotente**: una segunda ejecución no duplica nada.

**Sobre los datos de la plataforma** (Docker), con el CSV real en `data/raw/incidents/incidents-nexova.csv`: el script no está en la imagen y se monta al ejecutarlo, desde la raíz:

```bash
docker compose run --rm -v ./scripts:/app/scripts:ro -v ./data/raw:/app/data/raw:ro -e PYTHONPATH=/app/api:/packages/shared:/packages/incident-analyzer api python /app/scripts/seed_incidents.py
```

**Para verificarlo sobre una base temporal**, con el intérprete del venv de `services/api` (necesita `tinydb` y `pydantic`), desde la raíz del monorepo, con el **fixture sintético de aceptación** (100 filas, 96 válidas; no son datos de Nexova):

```bash
# Windows (PowerShell)
services\api\.venv\Scripts\python scripts\seed_incidents.py packages\incident-analyzer\tests\fixtures\incidents-acceptance-synthetic.csv --db $env:TEMP\incidents-demo.json
# Linux/macOS
services/api/.venv/bin/python scripts/seed_incidents.py packages/incident-analyzer/tests/fixtures/incidents-acceptance-synthetic.csv --db /tmp/incidents-demo.json
```

- Sin ruta del CSV se lee `data/raw/incidents/incidents-nexova.csv` (el dataset real, ignorado por git). Sin `--db` se usa `INCIDENTS_DB_PATH` o, si no está definida, `services/api/data/incidents.json`.
- Informe final en consola: filas leídas, insertadas, ya existentes, inválidas (número de fila + código de regla), no mapeables (número de fila + motivo), duplicadas en el archivo y total en la base. **Nunca** muestra contenido de las filas (ni emails, ni descripciones, ni `ticket_id`).
- Códigos de salida: `0` correcto · `1` CSV inexistente, no UTF-8 o con una cabecera sin las columnas del analizador · `2` argumentos, configuración o entorno incorrectos (por ejemplo, ejecutarlo con un Python sin el venv, o una base `--db`/`INCIDENTS_DB_PATH` que no se puede abrir o escribir, o que está corrupta). Ningún error termina con traceback; ante una base dañada, stderr muestra la línea del registro (`storage incidents is unavailable: <Clase>`) y el mensaje del script con solo el nombre del archivo.
- Con el fixture de aceptación: 96 insertadas y 4 inválidas (filas 18, 45, 71 y 93); en la segunda ejecución, 0 insertadas y 96 ya existentes.
- Igual que el seeder de proveedores: ejecutarlo con la API parada o sin escrituras en curso.
- Con la API en marcha, el listado y el resumen del gestor tardan **hasta 30 s** en mostrar lo sembrado: el seed escribe en TinyDB sin pasar por la API y no limpia su caché (`SPECS.md` §43).

## Inventario (Hito 5)

API de inventario de equipos y materiales de Nexova (ticket NXV-0201, Sergio Molina, CTO). Contexto: [`docs/context-nexova-gestion-inventario-hito-5.md`](../../docs/context-nexova-gestion-inventario-hito-5.md). Contrato, decisiones y esquema de tablas: `SPECS.md` Parte F. **Cómo revisarlo** (PowerShell, recorrido en `/docs` y trazabilidad): [`docs/inventory-review.md`](../../docs/inventory-review.md).

- **Dos bases a propósito:**
  - los usuarios siguen en TinyDB (`AUTH_DB_PATH`) y el token se valida con `get_current_user`, como en el resto de la API;
  - los activos y las órdenes van a PostgreSQL en Supabase, con SQLModel (`DATABASE_URL`).
- **Stock calculado:** `current_stock = entradas − salidas`, nunca almacenado. Un activo nace con 0 y ninguna ruta lo cambia directamente.
- **Regla de las salidas:** una salida que dejaría el stock en negativo → 400 `insufficient_stock` con el mensaje del CONTEXT, sin escribir. `allocation` exige `assigned_to` y `consumption` lo exige nulo (422 en ese campo).
- **`user_uuid`:** cada orden lleva el `id` del usuario del token; nunca se acepta en el body.
- **Código:** `app/modules/inventory/` (`models.py`, `schemas.py`, `database.py`, `router.py`, `service.py`, `seed.py` y `vocabulary.py`). Equivalencia con los nombres del enunciado en `SPECS.md` §36.

### Crear la base en Supabase

1. Crea un proyecto en [Supabase](https://supabase.com/) y guarda la contraseña de la base que te pide.
2. En el panel del proyecto, pulsa **Connect** y elige la cadena del **Transaction pooler** (puerto **6543**). Tiene esta forma:

   ```text
   postgresql://<usuario>:<contraseña>@<host-del-pooler>:6543/postgres
   ```

3. Pégala en el `.env` de la raíz del repositorio como `DATABASE_URL=…`, sustituyendo `<contraseña>` por la tuya. `.env` está en `.gitignore`: **nunca** subas la cadena a git ni la pegues en el código.

No hace falta crear las tablas a mano: la API las crea al arrancar (`create_all`) y activa RLS sin políticas en las tres. Así la Data API pública de Supabase no puede leerlas ni escribirlas, y la API, que conecta como dueña de las tablas, sí.

- **Esquemas aceptados:** solo `postgresql://` y `postgresql+psycopg2://`. El motor usa siempre psycopg2, porque SQLAlchemy 2.1 usaría psycopg v3, que no está instalado.
- **Sin `DATABASE_URL`**, o con otro esquema, la API no arranca (`ConfigError`).
- **Si Supabase no responde al arrancar**, uvicorn no arranca: `InventoryStartupError: inventory database is unavailable at startup: OperationalError`, sin host, usuario ni contraseña. Con Docker, el contenedor `api` queda `unhealthy` y la `ui` no arranca.
- **Si deja de responder durante una petición**, la ruta responde 503 `storage_unavailable`.

### Arranque con el inventario

El mismo `docker compose up -d` de [Docker](#docker), con `DATABASE_URL` en el `.env` de la raíz. Al arrancar, la API crea las tablas que falten.

### Seed (`seed-inventory`)

Carga los datos semilla del CONTEXT:

- los 6 activos;
- 4 entradas (10 y 5 de `NXV-IT-001`, 8 de `NXV-PER-002` y 20 de `NXV-OFF-001`);
- 3 salidas (`allocation` de 2 de `NXV-IT-001`, `consumption` de 5 de `NXV-OFF-001` y `allocation` de 1 de `NXV-PER-002`).

Las órdenes van a nombre de un usuario que ya exista en TinyDB, por ejemplo uno creado con `/register` o con `create-admin`. Los `assigned_to` (`EMPLEADO-FICTICIO-01` y `-02`) son identificadores **ficticios**: el CONTEXT no da empleados.

```bash
docker compose exec api python -m app.modules.inventory.seed --email usuario@example.com
```

Usa la `DATABASE_URL` del `.env` de la raíz, es decir, la base de la demo. Para verificar un cambio del seed sobre **otra** base, ejecutarlo con el venv de los tests y la `DATABASE_URL` de esa base exportada solo en esa terminal: `python -m app.modules.inventory.seed --email …` desde `services/api`.

Salida de la primera ejecución:

```text
Órdenes a nombre del usuario <id del usuario>
Activos insertados: 6
Activos ya existentes (omitidos): 0
Entradas insertadas: 4
Salidas insertadas: 3
Stock por SKU:
  NXV-IT-001: 13
  NXV-IT-002: 0
  NXV-PER-001: 0
  NXV-PER-002: 7
  NXV-OFF-001: 15
  NXV-TRN-001: 0
```

- **Caché:** con la API en marcha, `GET /inventory/products` y el detalle tardan **hasta 60 s** en mostrar lo sembrado: el seed escribe en la base sin pasar por la API y no limpia su caché (`SPECS.md` §43).
- **Segunda ejecución:** inserta 0 (`Activos ya existentes (omitidos): 6`, `Activos que ya tenían órdenes (no se les añade ninguna): 3`) y el mismo stock.
- **Idempotencia:** los activos se buscan por `sku`; las órdenes de un activo solo se insertan si ese activo no tiene ninguna.
- **Una sola transacción:** o se carga todo o nada. Las órdenes pasan por las mismas reglas que la API, incluida la del stock.
- **Códigos de salida:**
  - `0` correcto;
  - `1` configuración (sin `DATABASE_URL`, esquema inválido o falta `--email`), usuario inexistente o inactivo (el mensaje no repite el email), o datos semilla que la API rechazaría;
  - `2` base no disponible (Supabase o el `auth.json` ilegible), con solo la clase del error.
  - Nunca hay traceback.

### Endpoints del inventario

Todos con 🔒 (JWT válido). Detalle de request, response y errores en `SPECS.md` §37–§38.

| Método | Ruta | Éxito | Errores |
|---|---|---|---|
| `GET` | `/inventory/products` | 200, activos con `current_stock` (ordenados por `id`) | — |
| `POST` | `/inventory/products` | 201, activo con `current_stock: 0` | 422 · 409 `sku_already_exists` |
| `GET` | `/inventory/products/{id}` | 200, activo con su stock | 404 `asset_not_found` |
| `POST` | `/inventory/orders/inbound` | 201, entrada (`AssetEntry`) con `unit_cost`, `currency`, `supplier_key` y `cost_variance` | 422 (también sin `unit_cost`) · 404 · 400 `office_mismatch` |
| `POST` | `/inventory/orders/outbound` | 201, salida (`AssetExit`) con `stock_before`, `stock_after`, `min_stock` y `currency` | 422 · 404 · 400 `office_mismatch` · 400 `insufficient_stock` |

**Migración del coste (ticket de captura de telemetría, P3).** Una base creada antes de P3 necesita las columnas `unit_cost` y `currency` de `asset_entries`: `create_all` no altera tablas existentes. Con la `DATABASE_URL` de esa base en el entorno:

```bash
python -m app.modules.inventory.migrate --dry-run
python -m app.modules.inventory.migrate
```

Es idempotente (una segunda ejecución dice «Nada que migrar»), aditiva y solo para PostgreSQL. **Sobre la base de la demo, solo con la confirmación del usuario.** Las comprobaciones de solo lectura, en [`docs/telemetry/capture-review.md`](../../docs/telemetry/capture-review.md).

**Tabla de telemetría (ticket de almacenamiento).** `telemetry_events` no se crea al arrancar: hay que migrar antes de que el colector reciba eventos. Sin la tabla, `POST /telemetry/events` responde 500 y el frontend descarta el lote tras los reintentos. Con la `DATABASE_URL` de esa base en el entorno:

```bash
python -m app.modules.telemetry.migrate --dry-run
python -m app.modules.telemetry.migrate
```

Crea la tabla, sus 3 índices y RLS, y revoca `UPDATE`, `DELETE` y `TRUNCATE`, en una transacción. Es idempotente y solo para PostgreSQL. Se niega con un rol superusuario, porque el `REVOKE` no le afectaría. **Sobre la base de la demo, solo con la confirmación del usuario.** Detalle en `SPECS.md` §47 y comprobaciones en [`docs/telemetry/storage-review.md`](../../docs/telemetry/storage-review.md).
| `GET` | `/inventory/orders` | 200, entradas y salidas con `type`, el activo embebido y `user_uuid`, de la más reciente a la más antigua | — |

## Tests

**Plan de pruebas de la API de autenticación (AUTH-088), comandos, cobertura y bugs encontrados: [`TESTING.md`](./TESTING.md).**

Los casos de error y su verificación manual (auditoría de gestión de errores) están en [`docs/error-handling-audit.md`](../../docs/error-handling-audit.md) §7.4.

La suite necesita las dependencias del venv de `services/api` (con el Python global falla al importar `fastapi`). Desde la raíz del monorepo, **sin necesidad de activar el venv**, usando su intérprete directamente:

```bash
# Windows
services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api
# Linux/macOS
services/api/.venv/bin/python -m unittest discover -s services/api/tests -t services/api
```

Equivalente con el venv activado: `python -m unittest discover -s services/api/tests -t services/api`.

Con uv, desde `services/api` y con el venv ya instalado:

```bash
uv run --no-sync python -m unittest discover -s tests -t .
```

Con pytest (AUTH-088), desde `services/api` (comando oficial, el mismo de `AGENTS.md` §4):

```bash
uv run --no-sync python -m pytest
```

Recoge también los tests `unittest`; `--cov` añade la cobertura. El comando `unittest` de arriba solo ejecuta la suite anterior: la batería de AUTH-088 está escrita al estilo pytest y solo la recoge pytest (detalle en [`TESTING.md`](./TESTING.md)). **Por qué así:** `--no-sync` usa el venv tal cual, sin sincronizarlo con `uv.lock` (una sincronización desinstaló una vez el núcleo, el 2026-09-30; `uv sync` es exacto y **sí** lo desinstala), y `python -m pytest` evita el `pytest.exe` que el Control de aplicaciones de Windows puede bloquear (os error 4551). Aunque falten, pytest los encuentra en el monorepo (`pythonpath` en `pyproject.toml`), pero el comando `unittest` de arriba los necesita instalados: reinstalarlos con `pip install --no-deps -e packages/shared -e packages/incident-analyzer` desde la raíz.

La suite del núcleo (Fase 1) no necesita el venv: `python -m unittest discover -s packages/incident-analyzer/tests -t packages/incident-analyzer` con cualquier Python ≥ 3.11.

| Archivo | Qué cubre |
|---|---|
| `test_analyze.py` | POST correcto, contrato JSON, orden de reglas/categorías/estados, paridad con el núcleo, `/health` |
| `test_export.py` | 404 sin análisis, cabeceras, cuerpo idéntico al `results.csv` de la CLI, sustitución A→B, B fallido (400/413/415/422/500) no borra A, `Cache-Control: no-store` |
| `test_errors.py` | 400/404/405 (con `Allow`)/413/415/422, límite con y sin `Content-Length` incluida la frontera exacta (`MAX` → 200, `MAX+1` → 413), ausencia de volcado a disco, configuración, CORS (métodos declarados, incluido `PUT` para `/profiles/me` desde AUTH-02) |
| `test_privacy.py` | Ningún email ni dato de registro en respuestas, errores, export ni logs; 500 opaco con excepción que contiene un email |
| `test_architecture.py` | La API no duplica reglas, categorías, estados, regex, lógica de score ni redondeo; solo usa la API pública del núcleo; el núcleo no importa FastAPI |
| `test_suppliers_api.py` | Proveedores: modelo = CONTEXT, 422 antes de tocar TinyDB (país, estado, tarifa ≤ 0, moneda, categorías, fecha, campos del sistema), 201/404/204, filtros país/categoría combinados, `updated_at` en cambio de tarifa y no en cambio de estado, CORS PATCH/DELETE |
| `test_suppliers_seed.py` | Seeder = `SUPPLIERS_SEED` del CONTEXT, idempotente, no sobrescribe, salida en consola; persistencia tras reiniciar la app; `main()` con configuración inválida o base corrupta → código 1 sin traceback |
| `test_auth.py` | AUTH-01: registro (hash bcrypt, sin texto plano, `Profile` automático, `role=user` fijado por el backend y `role` en el body → 422, 409), login (401 genérico, solo formulario), JWT (`sub`/`exp`, expirado, mal formado, otra clave, `alg: none`), `/users` (401/403/admin, propio vs ajeno, cambio de rol, borrado en cascada), `/profiles/me`, `/auth/me` sin credenciales |
| `test_auth_protection.py` | Las 8 rutas existentes: 401 sin token o con token inválido/expirado y funcionamiento con token válido; rutas públicas; esquema OAuth2 en OpenAPI; CORS `Authorization`; `JWT_SECRET_KEY`/`ACCESS_TOKEN_EXPIRE_MINUTES` obligatorias |
| `test_incident_manager_repository.py` | Gestor de incidencias: base inexistente o vacía (lista vacía, resumen a cero, sin crear el archivo), id UUID y fechas UTC, filtros combinados, resumen con todas las claves, transiciones válidas/inválidas/finales, seed idempotente, totales del CONTEXT y `seed_keys` sin `ticket_id` en claro |
| `test_incident_manager_api.py` | Gestor de incidencias por HTTP: caso feliz y cada 400 de cada ruta (ausente, vacío, valor no permitido, título > 120, campo desconocido, id/fechas del cliente, `status` ≠ `open` al crear, filtro inválido, body no JSON/no objeto, PATCH sin `status`), las 16 transiciones, base vacía, totales tras el seed, 401 en las 5 rutas, 404 (inexistente / no UUID), 500 opaco, OpenAPI y no regresión (405 de `/analyze`, 404 de rutas desconocidas, 422 de proveedores y auth) |
| `test_incident_manager_seed.py` | `scripts/seed_incidents.py`: informe exacto con el fixture de aceptación (96 insertadas, filas inválidas 18/45/71/93), segunda ejecución sin duplicados, resumen tras el seed, no mapeables y duplicadas por número de fila, ningún contenido de fila en consola ni emails/`ticket_id` en la base, códigos de salida (CSV inexistente, cabecera de otro esquema, vacío, no UTF-8; `--db` como directorio o corrupta → `2` sin traceback) e `INCIDENTS_DB_PATH` |
| `test_create_admin.py` | `create-admin`: admin + `Profile` + hash bcrypt, email existente, contraseñas distintas, entrada inválida, fin de entrada en `input`, Ctrl+C en `getpass`, `auth.json` corrupto y `ConfigError` (código 1, sin crear nada); nunca imprime la contraseña |
| `test_password_reset.py` | AUTH-03 (forgot/reset/change-password, auditoría, sender de Resend). Incluye las respuestas cortadas del proveedor (`IncompleteRead`, `BadStatusLine`, `LineTooLong`): son `EmailDeliveryError` y se registran como fallo de entrega, no como 500 |
| `test_inventory_database.py` | Inventario: `DATABASE_URL` (obligatoria, esquemas, sin repetir la URL), motor (psycopg2 forzado, `NullPool`, `connect_timeout`, SQLite con FK), DDL de PostgreSQL compilado sin conectar (FK reales, `UNIQUE`, `TIMESTAMPTZ`, sin ENUM, `CHECK`), restricciones aplicadas en SQLite, RLS, ninguna sesión global, `get_db` por petición, 503 sin filtrar datos, lifespan y `dispose()` |
| `test_inventory_startup.py` | Arranque con la base caída: `InventoryStartupError` sin encadenar y con el proceso vivo; uvicorn real sin datos de conexión en la salida (código 3) |
| `test_inventory_products.py` | Rutas de productos: alta, listado y detalle, 401, 404, 409 (también en carrera), 422, stock = entradas − salidas, una sola consulta con 1 y con 20 activos, ningún `response_model` ORM, `/inventory/products/{id}` en OpenAPI y los errores de cada ruta documentados (`ErrorResponse`) |
| `test_inventory_orders.py` | Órdenes: casos del evaluador (salida > stock → 400 literal sin escribir; `allocation` sin `assigned_to` → 422 en ese campo; stock neto), oficina, 404, `user_uuid` del token, límites de cantidad, salida igual al stock, `/orders` (forma, orden y desempate, mismo número de consultas), `FOR UPDATE`, 401 |
| `test_inventory_seed.py` | `seed-inventory`: 6/4/3 y luego 0, activos existentes con órdenes, datos que rompen el stock (nada escrito), códigos de salida 1 y 2 (también en subproceso), y `GET /inventory/products` exacto tras el seed |
| `test_storage.py` | 503 `storage_unavailable` en los tres almacenes: JSON inválido, no UTF-8, otra forma, ruta que no se puede abrir y fallo de escritura. Incluye el login con `auth.json` corrupto. Comprueba que ni el cuerpo ni el log llevan la ruta ni el contenido y que el error no arrastra la excepción original. Regresión del ámbito: el 422 de proveedores, el 400 del gestor (también la transición lanzada dentro de la operación), el 409 y un `ValidationError` de Pydantic dentro de la operación (500, no 503) |
| `test_rfp_tables.py`, `test_rfp_api.py`, `test_rfp_architecture.py` | Recepción de RFPs: tablas, `CHECK` y migración (solo añade, salvo el `CHECK` de `status`); subida, errores, limpieza si falla la cola o la base, listado y detalle; la API no importa el grafo ni lo ejecuta, y hay una sola aplicación HTTP |

Los tests reutilizan el fixture sintético del núcleo (`example.invalid`). Como las rutas de incidentes y proveedores exigen JWT, `tests/support.py` crea para cada cliente una base de usuarios temporal y un token válido (la clave JWT de test se genera al importar; no hay ninguna fija). Los tests de AUTH-01 hashean con bcrypt real, por eso la suite tarda alrededor de un minuto. El núcleo tiene su propia suite (ver su README).

**Aviso conocido:** Starlette 1.7 emite `StarletteDeprecationWarning` recomendando `httpx2` para `TestClient`. Se mantiene `httpx` (la dependencia autorizada); los tests pasan igual.

## Estructura

```text
app/
├── main.py                  # create_app(): middlewares, handlers, routers (+ protección JWT), /health
├── core/
│   ├── cache.py             # ResponseCache: caché en memoria con TTL, espacios de nombres y máximo de entradas (SPECS Parte G)
│   ├── config.py            # Settings desde variables de entorno (stdlib); exige la config JWT al arrancar
│   ├── errors.py            # formato {detail, code}, 401/403/409, 422 saneado, 503 de almacenamiento, middleware de 500 opaco
│   ├── limits.py            # límite del body (Content-Length + conteo en streaming)
│   ├── storage.py           # GuardedJSONStorage: fallos del archivo TinyDB → 503 storage_unavailable
│   └── timing.py            # middleware de timing (logger api.timing), sin query string ni /health
├── auth/                    # AUTH-01
│   ├── models.py            # User/Profile (Pydantic), UserRole, validación de email y contraseña
│   ├── repository.py        # AuthRepository: única capa que toca TinyDB de usuarios y perfiles
│   ├── security.py          # bcrypt (libpass) y JWT (python-jose)
│   ├── service.py           # UserService: crear, obtener por id/email, actualizar, eliminar, login, contraseñas
│   ├── email.py             # AUTH-03: envío con Resend (urllib) y texto del email de restablecimiento
│   ├── dependencies.py      # OAuth2PasswordBearer, get_current_user, require_admin, ensure_self_or_admin
│   └── create_admin.py      # create-admin (en Docker: `python -m app.auth.create_admin`)
├── routes/auth.py           # POST /auth/login, GET /auth/me; AUTH-03: forgot/reset/change-password
├── routes/users.py          # CRUD /users
├── routes/profiles.py       # GET/PUT /profiles/me
├── models.py                # Proveedores: modelos Pydantic, categorías y estados del contexto
├── database.py              # Proveedores: TinyDB (SupplierRepository, thread-safe, un archivo JSON)
├── seed.py                  # Proveedores: SUPPLIERS_SEED + seeder (en Docker: `python -m app.seed`)
├── routes/suppliers.py      # Proveedores: 6 endpoints /suppliers
├── modules/incident_manager/  # Gestor centralizado de incidencias (SPECS Parte E)
│   ├── router.py            # 5 endpoints /api/incidents, 400 propio (IncidentManagerRoute)
│   ├── models.py            # Incident, IncidentSummary (enums de nexova_shared)
│   └── repository.py        # IncidentRepository: TinyDB (incidents + seed_keys), filtros, transiciones, resumen, seed
├── modules/inventory/       # Inventario, Hito 5 (SPECS Parte F)
│   ├── models.py            # Asset, AssetEntry, AssetExit (SQLModel, table=True), CHECK e índices
│   ├── vocabulary.py        # categorías, oficinas, tipos de salida y límites (compartido por modelos y schemas)
│   ├── schemas.py           # requests y responses Pydantic (no importan models.py)
│   ├── database.py          # build_engine, init_db (create_all + RLS), lifespan, get_db
│   ├── service.py           # stock calculado, órdenes con FOR UPDATE, listado sin N+1
│   ├── router.py            # APIRouter(prefix="/inventory"): 6 endpoints
│   └── seed.py              # seed-inventory (en Docker: `python -m app.modules.inventory.seed`)
├── modules/rfp/             # Recepción de RFPs, Hito 9 (SPECS Parte M): guarda, encola y lee; el grafo está en data/pipelines/rfp_intake
│   ├── router.py            # 4 endpoints /rfp/tickets
│   ├── service.py, files.py # alta del ticket, listado y detalle; validación y guardado del PDF
│   ├── models.py            # 5 tablas rfp_* (SQLModel); las usa también el worker
│   ├── evaluation.py        # EvaluationResult (SPECS Parte N)
│   ├── response_handoff.py  # contrato del paso a la Parte 3
│   ├── handoff.py           # contrato versionado con la Parte 2
│   ├── schemas.py           # respuestas
│   └── migrate.py           # python -m app.modules.rfp.migrate [--dry-run] [--allow-demo]
└── modules/incidents/
    ├── router.py            # 2 endpoints: request → servicio → respuesta
    ├── schemas.py           # contrato JSON (traducción de AnalysisResult, sin cálculo)
    ├── service.py           # extensión .csv, llamada al núcleo, guardado del resultado
    └── store.py             # LastResultStore (memoria, thread-safe)
tests/
```
