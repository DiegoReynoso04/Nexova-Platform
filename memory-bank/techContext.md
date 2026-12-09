# Tech Context — Monorepo Nexova

Contexto **técnico**: convenciones de carpetas, stacks reales por app y decisiones de arquitectura vigentes. No repite contexto de negocio — ver `projectbrief.md` para eso.

## Convención de carpetas (heredada de la plantilla de 4Geeks)

Una responsabilidad por carpeta de primer nivel: `uis/` (frontends), `services/` (backends/APIs), `data/` (raw/pipelines/process/eval), `agents/` (agentes de IA), `skills/` (capacidades reutilizables para agentes), `mcps/` (servidores MCP), `workflows/` (n8n/automatización), `packages/` (librerías compartidas), `shared/` (esquemas/plantillas sueltas), `docs/`, `infra/`, `scripts/`, `internal/`. Antes de crear una carpeta nueva de cualquier tipo, releer `.agents/rules/monorepo-structure.md` y el `README.md` de la carpeta destino. *(Desde 2026-09-27 el `README.md` raíz ya no contiene la guía de carpetas de la plantilla — ver nota de abajo; la versión anterior sigue en el historial de git, p. ej. `git show fda5125:README.es.md`.)*

**Nota de ruta (actualizada 2026-11-25):** el briefing de empresa de Nexova, idéntico a `contexts/CONTEXT.md`, está versionado en **`docs/briefing.md`** (del 2026-09-27 al 2026-11-25 estuvo en el `README.md` raíz). El `README.md` raíz y `README.es.md` son ahora la presentación del proyecto para quien visita el repositorio. El briefing completo **sí está versionado**, aunque `contexts/` siga ignorado. No existe ningún `CONTEXT.md` en la raíz (se movió a `contexts/` en el commit `9877ff6`).

**Importante — `contexts/` no está en git.** El `.gitignore` raíz (línea 8) ignora toda la carpeta `contexts/`: `git ls-files contexts/` no devuelve nada, y `git check-ignore -v contexts/CONTEXT.md` lo confirma. Es decir, `contexts/CONTEXT.md` y los `contexts/hitoN/*.md` **existen solo en checkouts locales que ya los tenían** (probablemente deliberado: el propio `CONTEXT.md` se marca como "Documento interno... uso exclusivo para la generación de proyectos del programa"). Alguien que clone este repositorio desde GitHub **no** obtiene esa carpeta.

**Consecuencia práctica:** quien clone el repo tiene el briefing general en `docs/briefing.md` y el resumen de lo construido en `memory-bank/projectbrief.md`; los briefings por hito (`contexts/hitoN/*.md`) siguen siendo solo locales. Cualquier instrucción que diga "leer `contexts/CONTEXT.md`" solo aplica si esa carpeta existe en el checkout local; si no existe, `memory-bank/projectbrief.md` es la referencia disponible y debe bastar por sí sola.

## Inventario de apps existentes

| App | Ruta | Stack real | Origen |
|---|---|---|---|
| Website público | `uis/website/` | HTML estático + Tailwind CSS v4 **precompilado** con su CLI 4.3.3 en un `src/css/styles.css` minificado y versionado (entrada `src/css/tailwind.css`, con `source(none)` y `@source` de los 3 HTML y `src/js/*.js`). Sin build en el despliegue: el CSS se regenera a mano cuando cambian las clases, con el comando de `uis/website/README.md` (CLI instalado en una carpeta temporal fuera del repo, con `NODE_PATH`). Desde la auditoría de rendimiento (H3, `5823cf7`, 2026-10-28) ya no usa el Play CDN. La foto del index va en `<picture>` (WebP de 768 y 1152 px más un JPEG de respaldo, generados con `sharp-cli` 6.1.0; H4). Schema.org JSON-LD | Hito 1, desplegado en Netlify (`netlify.toml` en raíz) |
| Domain models / scoring | `src/` (raíz) | TypeScript estricto (`tsconfig.json` modo `strict` + `noUncheckedIndexedAccess`), tests con `node:test` nativo (sin Jest/Vitest), ejecutados vía `tsx` | Hito 2 |
| Talent Pipeline Tracker | `uis/talent-pipeline-tracker/` | Next.js 16.3.2 (App Router) + React 19.2.8 + TypeScript estricto + Tailwind CSS v4 (`@import "tailwindcss"`, sin `tailwind.config.ts`). Solo hooks nativos de React, sin librerías de estado externas. Reglas propias detalladas en su `CLAUDE.md`/`SPECS.md` — **no duplicadas aquí, solo referenciadas** | Hito 3 |
| Backoffice interno | `uis/backoffice/` | Next.js 16.3.2 + React 19.2.8 + TypeScript + Tailwind CSS v4, mismo patrón que `talent-pipeline-tracker` (ver decisión abajo). Desde AUTH-088 (2026-10-12), única excepción a «sin dependencias nuevas»: **jest 30.5.2 + ts-jest 29.4.14 + @types/jest 30.0.0** (`devDependencies`; `npm run test:jest`, `jest.config.mjs`, tests en `__tests__/**/*.test.ts`). Los tests de `node:test` siguen en `tests/*.test.mjs` | Monorepo AI Setup (2026-09-14, PR #4) |
| Incident analyzer (UI) | `uis/backoffice/` → ruta `/incidents` | Mismo stack del backoffice, **sin dependencias nuevas**. Tests con el runner nativo de **Node 24** (`node --test` sobre `.mjs` que importan los `.ts`, TypeScript por borrado de tipos). Reglas en `uis/backoffice/CLAUDE.md` — no duplicadas aquí | Procesador de incidentes, Fase 3 (2026-09-23) |
| Incident analyzer (núcleo) | `packages/incident-analyzer/` | **Python ≥ 3.11, solo librería estándar** (`csv`, `re`, `dataclasses`, `decimal`, `enum`). Tests con `unittest` (sin pytest). `pyproject.toml` con `dependencies = []` (build backend setuptools, solo si alguien lo instala). Desde el 2026-10-07 la lectura y validación del CSV viven en `packages/shared` (`nexova_shared.incident_csv`) y el núcleo las reexporta. Detalle de módulos y reglas en su `README.md` — no duplicado aquí | Procesador de incidentes, Fase 1 (2026-09-22) |
| Validación compartida (Python) | `packages/shared/` → paquete `nexova_shared` (`pyproject.toml` propio, `dependencies = []`) | **Python ≥ 3.11, solo librería estándar**; tests con `unittest`. Convive en la misma carpeta con `@repo/shared-types` (TypeScript, sin uso). `incident_csv` (esquema, lector y las 7 reglas del CSV, extraídos del analizador) e `incidents` (vocabulario, reglas de campos, ciclo de vida y mapeo CSV → modelo del gestor de incidencias). Detalle en su `README.md` — no duplicado aquí | Gestor centralizado de incidencias, F1 (2026-10-07) |
| Gestor centralizado de incidencias (modelo y repositorio) | `services/api/` → `app/modules/incident_manager/` | Misma app FastAPI + TinyDB + Pydantic, **sin dependencias nuevas**. Archivo propio `INCIDENTS_DB_PATH` (por defecto `services/api/data/incidents.json`) con las tablas `incidents` (id UUID v4) y `seed_keys` (solo SHA-256 de la clave de origen). Vocabulario y reglas solo de `nexova_shared` (`test_architecture.py` prohíbe sus literales en `app/`). Rutas HTTP desde F4: `app/modules/incident_manager/router.py`, contrato en `SPECS.md` Parte E — no duplicado aquí | Gestor centralizado de incidencias, F2–F4 (2026-10-07) |
| Gestor centralizado de incidencias (seed) | `scripts/seed_incidents.py` | Python ≥ 3.11 con el **venv de `services/api`** (necesita `tinydb`/`pydantic`); capa fina sobre `nexova_shared.incidents.prepare_seed_batch` + `IncidentRepository.seed`. CSV por argumento (por defecto `data/raw/incidents/incidents-nexova.csv`), `--db` o `INCIDENTS_DB_PATH`. Salida 1 si el CSV no existe o su cabecera es incorrecta. Comando con el fixture sintético en `services/api/README.md` | Gestor centralizado de incidencias, F3 (2026-10-07) |
| Gestor centralizado de incidencias (UI) | `uis/backoffice/` → `/incident-manager`, `/incident-manager/new` | Mismo stack y capas que `/suppliers`, **sin dependencias nuevas**. Vocabulario, etiquetas de sede y transiciones en `types/incident-manager.ts` (excepción documentada, test de contrato contra el CONTEXT). Reglas en `uis/backoffice/CLAUDE.md` — no duplicadas aquí | Gestor centralizado de incidencias, F5 (2026-10-07) |
| Inventario de equipos y materiales (API) | `services/api/` → `app/modules/inventory/`, rutas `/inventory/products*` y `/inventory/orders*` | Misma app FastAPI + **SQLModel 0.0.48 / SQLAlchemy 2.1.5** (`sqlmodel>=0.0.48,<0.0.49`) + **psycopg2-binary 2.9.13** (`psycopg2-binary>=2.9.13,<2.10`), las dos autorizadas por el enunciado; SQLAlchemy es la única transitiva nueva. Activos y órdenes en **PostgreSQL de Supabase** (Transaction pooler, puerto 6543, `DATABASE_URL` obligatoria); usuarios en TinyDB, sin cambios. Seed `uv run seed-inventory --email …`. Tests sobre SQLite, nunca contra Supabase. Contrato en `SPECS.md` Parte F; guía en `docs/inventory-review.md` — no duplicados aquí | Hito 5 (2026-10-17/18, rama `feature/inventory-orm`; integrado en `main` con la PR #21, merge `8e5448e`, 2026-10-19) |
| Inventario de equipos y materiales (UI) | `uis/backoffice/` → `/inventory/products`, `/inventory/orders/inbound`, `/inventory/orders/outbound`, `/inventory/orders` | Mismo stack y capas que `/incident-manager`, **sin dependencias nuevas**. Base URL propia, `NEXT_PUBLIC_INVENTORY_API_URL` (solo el host; sin reserva a `NEXT_PUBLIC_API_URL`), con una segunda instancia del mismo `createApiClient` (`lib/inventory-api-client.ts`): mismo `fetch`, Bearer y 401. Vocabulario en `types/inventory.ts` con test de contrato contra el CONTEXT y el backend. Excepción de errores acotada a `/inventory`: el `detail` de texto de los 4xx/5xx se muestra. Reglas en `uis/backoffice/CLAUDE.md`; guía en `docs/inventory-frontend-review.md` — no duplicadas aquí | Frontend del Hito 5 (2026-10-19/21, rama `feature/inventory-frontend`: F1–F5 verificadas por el usuario con Supabase real, F6 de documentación y verificación final en `09e53ef` y la limpieza registrada en `0199caf`; integrado en `main` con la PR #22, merge `410da71`, 2026-10-21) |
| Incident analyzer (CLI) | `scripts/analyze.py` | Capa fina sobre el núcleo (argparse, `input()`, códigos de salida). Sin lógica de negocio. Se ejecuta sin instalar el paquete (añade `packages/incident-analyzer` a `sys.path` si no está instalado) | Procesador de incidentes, Fase 1 |
| Incident analyzer (API) | `services/api/` | **FastAPI 0.141.1 + Starlette 1.7.0 + pydantic 2.13.5 + python-multipart 0.0.32 + uvicorn 0.53.0**; tests con `unittest` + `TestClient` (httpx 0.28.1); desde AUTH-088 (2026-10-10) también **pytest 9.1.1 + pytest-cov 7.1.0** (grupo `dev` de uv). `uv run pytest` ejecuta la suite `unittest` (312 tests al cerrar AUTH-088; 409 desde el Hito 5, con los 97 del inventario) y las baterías de estilo pytest de AUTH-088 (143 tests de auth y 60 del extra API-042 de proveedores y gestor, sin TestClient, con fixtures en `tests/conftest.py`), que el comando `unittest` no recoge; plan y cifras en `services/api/TESTING.md`. Versiones instaladas el 2026-09-23 en `services/api/.venv` con Python 3.14.6; `pyproject.toml` las acota con rangos (ver decisión abajo). Desde el 2026-09-29 hay `uv.lock` versionado (ver decisión del directorio de proveedores). Contrato en su `SPECS.md` (Parte A) — no duplicado aquí | Procesador de incidentes, Fase 2 (2026-09-23) |
| Directorio de proveedores (API) | `services/api/` → `/suppliers` | Misma app FastAPI + **TinyDB 4.9.0** (`tinydb>=4.9,<4.10`, autorizada) + Pydantic. Archivos con los nombres del brief dentro de `app/`: `models.py`, `database.py`, `routes/suppliers.py`, `seed.py` (entry point `seed` de `[project.scripts]`; con Docker, `docker compose exec api python -m app.seed`). Contrato en `SPECS.md` Parte B — no duplicado aquí | Directorio de proveedores (2026-09-29) |
| Directorio de proveedores (UI) | `uis/backoffice/` → ruta `/suppliers` | Mismo stack y capas que `/incidents`, **sin dependencias nuevas**. Reglas en `uis/backoffice/CLAUDE.md` — no duplicadas aquí | Directorio de proveedores (2026-09-29) |
| Autenticación AUTH-02 (backoffice) | `uis/backoffice/` → `/login`, `/register`, `/account/profile` + guard global | Mismo stack, **sin dependencias nuevas**. Reglas en `uis/backoffice/CLAUDE.md` ("Autenticación") — no duplicadas aquí | AUTH-02 (2026-10-02, rama `feature/auth-frontend`, PR #13 mergeado; merge `a4b6369`, 2026-10-05) |
| Autenticación AUTH-02 (tracker) | `uis/talent-pipeline-tracker/` → `/login`, `/register`, `/account/profile` + guard global | Mismo stack, **sin dependencias nuevas**. Puerto 3002 desde #infra-40 (era el 3001), fuera de Docker. Primeros tests de la app (`tests/*.test.mjs`, runner nativo de Node 24). Reglas en su `SPECS.md` §9 y `CLAUDE.md` — no duplicadas aquí | AUTH-02 (2026-10-02, rama `feature/auth-frontend`, PR #13 mergeado; merge `a4b6369`, 2026-10-05) |
| Recuperación y cambio de contraseña AUTH-03 | `services/api/` → `/auth/forgot-password`, `/auth/reset-password`, `/auth/change-password`; `uis/backoffice` y `uis/talent-pipeline-tracker` → `/forgot-password`, `/reset-password`, `/account/change-password` | Misma app FastAPI y mismas apps Next.js, **sin dependencias nuevas**: email con Resend por `urllib` (`app/auth/email.py`). Contrato en `SPECS.md` Parte D — no duplicado aquí | AUTH-03 (2026-10-05/06, rama `feature/password-reset`; validado con email real y con H-1 corregido; commit `cb9d0d5`; integrado en `main` con la PR #16, merge `677e735`, 2026-10-07) |
| Autenticación AUTH-01 (API) | `services/api/` → `/auth`, `/users`, `/profiles` | Misma app FastAPI + **libpass 1.9.3 / bcrypt 5.0.0** (`libpass[bcrypt]>=1.9.3,<1.10`) + **python-jose 3.5.0** (`python-jose[cryptography]>=3.5,<3.6`, backend cryptography 50.0.2), ambas autorizadas por el ticket; `User`/`Profile` en TinyDB. Código en `app/auth/` + `app/routes/{auth,users,profiles}.py`; comando `uv run create-admin`. Contrato en `SPECS.md` Parte C — no duplicado aquí | AUTH-01 (2026-09-30, rama `feature/auth-api`, PR #10 mergeado) |
| Entorno de desarrollo (Docker) | `docker-compose.yml` (raíz), `services/Dockerfile`, `uis/Dockerfile`, `uis/start.sh`, `uis/serve-website.mjs`, `.env.example` (raíz) | **Único modo de arrancar la plataforma en desarrollo** desde #infra-40: `docker compose up` con un solo `.env` en la raíz. `api` (`python:3.14.6-slim`, uv 0.12.21, `services/api/requirements.txt` exportado de `uv.lock` con hashes) y `ui` (`node:24.20.0-alpine`; website en el 3000 con `serve-website.mjs`, backoffice en el 3001 con `next dev --webpack`) en la red `nexova-net`; API en el 8000. Sin dependencias nuevas. Decisiones abajo (sección «Docker»); guía en `docs/local-development.md` y revisión en `docs/infra-40-review.md` — no duplicadas aquí | Ticket #infra-40 (2026-10-22/25, rama `feature/docker-dev-env`; el despliegue en el VPS quedó fuera de esta entrega) |
| Job nocturno de telemetría (DEV-53) | `scripts/nightly_export.py`, `services/job_runner/`, `data/nightly.crontab`, etapa `scheduler` de `data/Dockerfile`, servicio `nightly-scheduler` (perfil `nightly`) | Python ≥ 3.11 con el entorno de `data/pipelines` (SQLAlchemy y `psycopg2` ya estaban; el pipeline que lanza necesita Prefect), **sin dependencias de Python nuevas**. **Única dependencia nueva: supercronic v0.2.51** (binario fijado por SHA-256 en `data/Dockerfile`, descarga solo en el build). Esquema `ops` en PostgreSQL con migración propia `python -m job_runner.migrate`. Decisiones M1–M19 en `docs/telemetry/nightly-export-analysis.md`; guía en `docs/telemetry/nightly-export-review.md` — no duplicadas aquí | Ticket DEV-53 (2026-11-15/16, rama `feature/nightly-telemetry-export`; integrado en `main` con la PR #36, merge `5901486`, 2026-11-16; el fix del timeout de arranque de Prefect, con la PR #37, merge `cc9df5b`) |
| Modelo de predicción de ventas | `data/forecasting/` (lógica pura), `scripts/train_sales_forecast.py`, `scripts/evaluate_sales_forecast.py`, `scripts/plot_sales_forecast.py`, `scripts/diagnose_sales_forecast.py` (evaluación técnica del ajuste), salidas en `data/eval/sales_forecasting/` y reporte en `data/eval/evaluation_report.md` | Python ≥ 3.11 con el **proyecto uv de la raíz** (`pyproject.toml` + `uv.lock`, virtual, `package = false`): pandas, numpy, scikit-learn, matplotlib (autorizadas el 2026-12-01; XGBoost no) y pytest solo de desarrollo. Random Forest sobre `log(y_t/y_{t-12})`, predicción recursiva a 24 meses. Tests en `tests/pipelines/test_sales_forecast.py` y `test_sales_forecast_evaluation.py`, también en CI (`.github/workflows/sales-forecast-tests.yml`). Reglas y uso en `data/forecasting/README.es.md` — no duplicadas aquí | Ticket «Modelo de predicción de ventas» (2026-12-01/02, rama `feature/sales-forecast-model`; integrado en `main` con la PR #41, merge `499ccdb`, 2026-12-02) y ticket «Evaluación técnica del modelo de predicción de ventas» (2026-12-06, rama `feature/regression-model-eval`) |

Ambas apps Next.js (`talent-pipeline-tracker`, `backoffice`) tienen su propio `package.json`/`node_modules` — no hay workspaces de monorepo configurados en la raíz (existe metadata en `packages/shared/package.json`, pero no hay runner de workspace en raíz).

## Estado real en `main` (verificado, no asumido)

Verificado el 2026-10-21 (`git fetch` + `git log origin/main`): `origin/main` está en **`410da71`**, el merge de la PR #22 (frontend del inventario, Hito 5). `origin/main` tiene mergeados:

- Hito 2 (PR #1, `feature/domain-models`) e Hito 3 (PRs #2 y #3, `feature/talent-pipeline-tracker`).
- Memory bank, `AGENTS.md`, `.agents/` y scaffold de `uis/backoffice` (PR #4) y `docs/ARCHITECTURE_PROPOSAL.md` (PR #5), ambos desde `feature/agent-memory-bank`.
- Procesador de incidentes, Fases 1–3 (PR #6), y el `README.md` raíz con el briefing + fixture sintético de aceptación (PR #7), desde `feature/incident-analyzer`.
- Actualización 2026-09-30 (`git fetch`): también la sincronización del memory-bank (PR #8, `chore/memory-bank-sync`) y el directorio de proveedores (PR #9, `api-con-almacenamiento-ligero`; merge `f4a6137`) y AUTH-01 (PR #10, `feature/auth-api`; merge `09b86f1`, 2026-09-30).
- Actualización 2026-10-05 (`git fetch`): las PRs #11 y #12 (solo documentación; merge `7815e26`) y AUTH-02 (PR #13, `feature/auth-frontend`; commit `e2d4cbd`, merge `a4b6369`, 2026-10-05). El merge no aprueba las propuestas P-1…P-7 de `docs/auth-frontend.md`, que siguen pendientes de revisión. Después, la PR #14 (`chore/memory-bank-auth-frontend-merged`; merge `98c8ad2`), solo documentación.
- Actualización 2026-10-07 (`git fetch`): la PR #15 (`docs/auth02-export-validation`; merge `87a7047`), solo documentación, y AUTH-03 (PR #16, `feature/password-reset`; commits `cb9d0d5` y `2a1926a`, merge `677e735`, 2026-10-07). El merge no aprueba las propuestas P3-1…P3-6 de `docs/auth-password-reset.md` ni decide sobre M-1, M-2 y M-3.
- Actualización 2026-10-10 (`git fetch`): `origin/main` está en **`6dfa013`**, el merge de la PR #17 (2026-10-08). Esa PR integra el gestor centralizado de incidencias: `packages/shared`, `services/api` → `app/modules/incident_manager/`, `scripts/seed_incidents.py` y `uis/backoffice` → `/incident-manager`, desde `feature/centralized-incident-manager` (F1–F6 y el arreglo móvil `ee944ae`). *(Corrige la nota anterior, que lo daba como "no está en `main`, pendiente de PR".)* El merge no aprueba las decisiones P4-1…P4-13, que siguen pendientes de revisión.
- Actualización 2026-10-13 (`git fetch`): la auditoría de gestión de errores (PR #18, `feature/error-handling-audit`; merge `843ae26`, 2026-10-10) y AUTH-088 (PR #19, `feature/auth-088-test-suite`; merge `a56e346`, 2026-10-13). `origin/main` está en **`a56e346`**.
- Actualización 2026-10-19 (`git fetch`): la PR #20 (`chore/memory-bank-auth088-merged`; merge `ef1e083`, 2026-10-13), solo memory-bank y `AGENTS.md`, y el inventario del Hito 5 (PR #21, `feature/inventory-orm`; merge `8e5448e`, 2026-10-19). `origin/main` está en **`8e5448e`**. El merge no aprueba las decisiones D1–D11 ni las de F2–F4 (`services/api/SPECS.md` §35), que siguen pendientes de revisión.
- Actualización 2026-10-21 (`git fetch`): el frontend del inventario (PR #22, `feature/inventory-frontend`; merge `410da71`, 2026-10-21, sobre `8e5448e`), con F1–F6: `0e0f133`, `2dccef0` (`style(api)`), `72bd839`, `064a569`, `a591686`, `0fa0da3`, `09e53ef` y `0199caf`. `origin/main` está en **`410da71`**. El merge no aprueba las decisiones D1–D10 ni sus ajustes (`docs/inventory-frontend-review.md`), que siguen pendientes de revisión.
- Actualización 2026-10-31 (`git pull`): las auditorías de rendimiento (PR #25, merge `d987a06`, 2026-10-28) y de serialización (PR #26, `feature/serialization-audit`; merge `9f312e1`). `origin/main` está en **`9f312e1`**.
- Actualización 2026-11-01 (`git pull`): caching y optimización (PR #27, `feature/caching-optimisation`; merge `390d3aa`, 2026-11-01). `origin/main` está en **`390d3aa`**.
- Actualización 2026-11-18 (`git fetch`, verificada con `git log --merges 390d3aa..origin/main`): las PRs #28–#37. `origin/main` está en **`cc9df5b`** (merge de la PR #37, 2026-11-16), sin nada posterior:
  - #28 plan de telemetría (`docs/telemetry-plan`; merge `8a23d17`, 2026-11-02);
  - #29 captura de telemetría en el frontend (`feature/telemetry-capture`; `8461f34`, 2026-11-03);
  - #30 almacenamiento de telemetría (`feature/telemetry-storage`; `fed0e39`, 2026-11-05);
  - #31 reporte técnico de telemetría (`feature/telemetry-report`; `fc190f5`, 2026-11-06);
  - #32 `page_not_found_viewed` una vez por montaje (`fix/not-found-telemetry-once`; `006aa1e`, 2026-11-09);
  - #33 diseño del pipeline de desempeño de negocio (`docs/business-pipeline-design`; `9d8b0df`, 2026-11-09);
  - #34 pipeline de desempeño de negocio, Parte 2 (`feature/business-pipeline`; `ec5cdac`, 2026-11-12);
  - #35 subflows, tests y dashboard `/reporting`, Parte 3 (`feature/business-pipeline-subflows`; `f88e3a4`, 2026-11-13);
  - #36 job nocturno de telemetría, DEV-53 (`feature/nightly-telemetry-export`; `5901486`, 2026-11-16);
  - #37 timeout de arranque del servidor efímero de Prefect (`fix/prefect-ephemeral-startup-timeout`; `cc9df5b`, 2026-11-16).
- **Repositorio renombrado (2026-09-30):** `DiegoReynoso04/Milestone-0-Elige-tu-empresa` → `DiegoReynoso04/nexova-platform` (GitHub lo muestra como `Nexova-Platform`; el nombre no distingue mayúsculas y las URLs antiguas redirigen). El remoto `origin` local ya apunta a `https://github.com/DiegoReynoso04/nexova-platform.git`. La carpeta local puede seguir llamándose `Milestone-0-Elige-tu-empresa`: no afecta a nada.

- ~~**No está en `main` (2026-10-10):** la auditoría de gestión de errores vive en la rama `feature/error-handling-audit`, pendiente de push y PR.~~ *Corregido el 2026-10-10: integrada en `main` con la PR #18 (merge `843ae26`).*

Un agente que trabaje sobre `main` (tras `git fetch`) ve el árbol completo: `src/`, `uis/website/`, `uis/talent-pipeline-tracker/`, `uis/backoffice/`, `packages/incident-analyzer/`, `scripts/analyze.py`, `services/api/`.

## Decisiones de arquitectura registradas

### `uis/backoffice` usa Next.js 16 + React 19 + TypeScript

**Decisión:** mismo stack que `talent-pipeline-tracker`, no HTML estático como `website`.

**Motivo:** `uis/README.md` describe `backoffice` como el lugar para desarrollar **múltiples soluciones internas** dentro de un mismo proyecto (autenticación, gestión de personas, gestión de operaciones, comunicación interna) — eso implica routing y estado a futuro, no una landing estática. Introducir un tercer stack de frontend (además de HTML estático y Next.js) fragmentaría el mantenimiento sin necesidad. `website` no se toca ni se migra: sigue estático porque no lo necesita.

**Consecuencia:** cualquier feature nueva de `backoffice` sigue las mismas restricciones que `talent-pipeline-tracker` documenta en su propio `CLAUDE.md` (sin `any`, sin librerías de estado externas, sin dependencias nuevas no autorizadas) salvo que su propio `CLAUDE.md` diga lo contrario.

### `/services` no se crea — **SUPERADA el 2026-09-23**

> **Superada:** el tech lead autorizó crear `services/api/` para la Fase 2 del procesador de incidentes, con contrato explícito en `services/api/SPECS.md` (que es justo la condición que fijaba la "regla derivada" de abajo). Ver la decisión "Procesador de incidentes: API HTTP en `services/api/`". Se conserva el texto original como historial. **`docs/ARCHITECTURE_PROPOSAL.md` sigue pendiente de aprobación del CTO**: crear este servicio no la aprueba ni adopta implícitamente (p. ej. no se usa `/api/v1`).

**Decisión (original):** no existe backend propio de Nexova en este repositorio todavía.

**Motivo:** ninguna app actual lo necesita. `talent-pipeline-tracker/SPECS.md` (§2.3, §5.1) verifica empíricamente que la API mock externa (`playground.4geeks.com/tracker/api/v1`) permite consumo directo desde el navegador (CORS abierto para todos los métodos usados) — el propio `SPECS.md` prohíbe explícitamente crear `app/api/` o un proxy para esa app. `website` es estático y no persiste datos. `backoffice` nace como placeholder de datos ya conocidos (`contexts/CONTEXT.md`), sin necesidad de API propia.

**Regla derivada:** `/services` se crea únicamente cuando un hito futuro defina un backend propio con contrato explícito — nunca por anticipación ni porque la plantilla lo mencione.

**Nota (2026-09-20, histórica — la decisión quedó superada el 2026-09-23, ver arriba):** existe una propuesta de arquitectura para ese backend en `docs/ARCHITECTURE_PROPOSAL.md` (un servicio FastAPI en `services/api/`, monolito modular por dominios). Es una **propuesta pendiente de aprobación del CTO**, no una decisión registrada: esta sección se actualizará con las decisiones concretas solo cuando se aprueben y se cree el servicio. Hasta entonces, la decisión anterior se mantiene tal cual. Ver `progress.md`, entrada 2026-09-20.

### Procesador de incidentes: lógica de análisis única en `packages/incident-analyzer/`

**Decisión (2026-09-22, aprobada por el tech lead como D8):** toda la lógica de análisis del CSV de incidentes (lectura, las 7 reglas de validación, métricas, reporte de consola, exportación `metric,value`) vive en el paquete Python `incident_analyzer`. `scripts/analyze.py` solo traduce argumentos a llamadas y resultados a salida.

**Motivo:** el mismo análisis tiene más de un consumidor (la CLI y, desde la Fase 2, la API de `services/api`, que a su vez consume la vista `/incidents` del backoffice de la Fase 3). Con un solo punto de entrada (`analyze_file`/`analyze_binary_stream`/`analyze_stream` → `AnalysisResult`) todos obtienen exactamente los mismos números. `packages/` es la carpeta del monorepo para código compartido versionable; un paquete dentro de `scripts/` habría obligado a un futuro backend a depender de `scripts/`.

**Consecuencias técnicas:**
- Primer código Python del monorepo (aparte de las plantillas de `agents/_template` y `skills/`). Python local verificado: 3.14.6.
- Solo librería estándar: no se autorizó ninguna dependencia. Cualquier dependencia (pytest, FastAPI...) requiere autorización explícita.
- Privacidad por diseño: `IncidentRow` redefine `repr`/`str`, `ValidationResult` solo guarda número de fila + reglas, `AnalysisResult` solo conteos, ningún módulo del núcleo imprime ni registra (lo comprueba `tests/test_privacy.py`).
- `.gitignore` raíz ignora `__pycache__/`, `*.py[cod]`, `data/raw/incidents/` (dataset real con emails) y `results.csv`.
- Validación del subproyecto: `python -m unittest discover -s packages/incident-analyzer/tests -t packages/incident-analyzer` (desde la raíz), registrado en la tabla de `AGENTS.md` §4.
- 2026-09-23 (D-API-9): se añadió `analyze_binary_stream(stream: BinaryIO)` (UTF-8 con BOM opcional, `newline=""`, no cierra el stream, error de decodificación → `IncidentFileError` sin encadenar). `analyze_file` la reutiliza. El núcleo sigue sin depender de ningún framework web.

### Validación compartida en `packages/shared/` (gestor centralizado de incidencias, F1)

**Decisión (2026-10-07, P4-1 opción (a), decisión del usuario —como P4-2…P4-13, no revisada ni aprobada por el tech lead ni la CTO—; contexto [`docs/centralized-incident-manager.md`](../docs/centralized-incident-manager.md); guía de revisión [`docs/centralized-incident-manager-review.md`](../docs/centralized-incident-manager-review.md)):** el enunciado del gestor exige que la validación del proyecto anterior esté en `packages/shared/` y la reutilicen el seed y la API sin duplicarla. Se crea el paquete Python `nexova_shared` en `packages/shared/` (junto al paquete TypeScript `@repo/shared-types`, que no se toca).

**Puntos técnicos a recordar:**
- `schema.py`, `reader.py` y `validation.py` del analizador se **movieron** a `nexova_shared/incident_csv/` sin cambiar su comportamiento. En `incident_analyzer` quedan como reexportaciones (los tests del analizador no se modificaron y la salida de `scripts/analyze.py` es idéntica byte a byte). `SCORE_LABELS` se queda en `incident_analyzer/schema.py` (es del reporte, no de la validación).
- `incident_analyzer/__init__.py` añade `packages/shared` a `sys.path` si `nexova_shared` no está instalado (mismo patrón que `scripts/analyze.py`), para que los tests y la CLI sigan funcionando desde la raíz con cualquier Python ≥ 3.11.
- `nexova_shared/incidents/` contiene el vocabulario y las reglas del gestor: enums (`IncidentStatus`, `IncidentOrigin`, `IncidentCategory`, `Branch`), etiquetas de sede, título ≤ 120, transiciones, `validate_incident_fields` (errores `FieldError(field, error, message)` con mensajes fijos, sin valores) y el mapeo CSV → modelo con `prepare_seed_batch`. Los literales del CSV (`OPEN`, `TECHNICAL`…) siguen prohibidos en `services/api/app` (`test_architecture.py`): el mapeo vive aquí.
- Instalación en el venv de la API: `pip install -e packages/shared -e packages/incident-analyzer -e "services/api[dev]"`. Sin declararlo como dependencia (*dependency confusion*). `uv run --extra dev` puede desinstalarlo igual que al núcleo (ver la decisión de proveedores).
- Validación: `python -m unittest discover -s packages/shared/tests -t packages/shared`, registrada en `AGENTS.md` §4. `tests/test_contract.py` lee el propio CONTEXT.
- **Idempotencia del seed (P4-5, cambio del usuario en F2):** `source_key` devuelve el SHA-256 (hex) de `ticket_id:<id>` o, sin `ticket_id`, de `title_created_at:<title>\n<created_at ISO>`. `seed_keys` guarda solo ese resumen + `incident_id`: el `ticket_id` nunca se almacena en claro.
- **Repositorio (F2, `app/modules/incident_manager/repository.py`):** las lecturas no crean el archivo de la base; `find` ordena por `created_at` descendente con desempate por `id`; `change_status` usa `check_transition` y no escribe si la transición no es válida; `seed` hace todo en una operación bajo el lock (no ejecutar el seed mientras la API escribe, igual que D-SUP-10).
- **API (F4, `app/modules/incident_manager/router.py`):** router propio con el mismo prefijo `/api/incidents` que el analizador, incluido después de él y con JWT. Las rutas con id usan el convertidor `{incident_id:uuid}` de Starlette (FastAPI 0.141 lo resuelve bien: el parámetro llega como `UUID` y OpenAPI muestra `/{incident_id}` con `format: uuid`), por lo que `GET /api/incidents/analyze` conserva el 405 y un id no UUID da 404. **Excepción al 422 de la API:** la clase de ruta `IncidentManagerRoute` convierte `RequestValidationError` en el 400 `{code: validation_error, detail: [{field, error, message}]}` solo en este router; los cuerpos se reciben como objeto JSON libre (`dict[str, Any]`) y los valida `nexova_shared`, para que la API y el seed rechacen lo mismo con los mismos códigos.
- **UI (F5, `uis/backoffice`):** tres hooks independientes (listado, resumen, formulario) con el patrón reducer + sesión sin React; el listado recibe el `reload` del resumen para recargarlo tras un cambio de estado. Cambio de estado optimista con reversión en el reducer. El resumen se normaliza a listas `{value, count}` en el orden del CONTEXT, porque construir un `Record` genérico exigiría una aserción de tipo y el test estático las prohíbe. Los textos de error son del frontend: `normalizeIncidentApiError` descarta el `message` de la API. Todo contenedor `overflow-x-auto` de `components/` lleva `relative` (los `sr-only` absolutos de dentro ensanchaban la página en móvil); lo vigila `tests/production-source.test.mjs`, con `/suppliers` e `/incidents` como excepciones pendientes.

### Procesador de incidentes: API HTTP en `services/api/`

**Decisión (2026-09-23, tech lead, D-API-1…11):** un servicio FastAPI en `services/api/` que es una capa fina sobre `incident_analyzer` (router → service → núcleo). Detalle completo y procedencia de cada decisión en `services/api/SPECS.md`.

**Puntos técnicos a recordar:**
- **Rutas** `POST /api/incidents/analyze` y `GET /api/incidents/results/export`, más `GET /health`. **No** vienen de `docs/COMPANY_INCIDENT_FILE_ANALIZER_PROJECT.md` (que no define ninguna API): son decisión de implementación. Sin `/api/v1`.
- **Estado en memoria** (`LastResultStore` en `app.state`, `threading.Lock`): guarda **el último análisis que termina correctamente** (con peticiones concurrentes gana la que termina después, no la que empezó después; no se ordena por hora de inicio). Solo `analysis_id`, `analyzed_at` y `AnalysisResult`. Se pierde al reiniciar, es global al proceso y exige **un único worker**. Un POST fallido (400/413/415/422/500) no lo modifica. Con autenticación (AUTH-01/AUTH-02) "global al proceso" significa que un usuario puede exportar el último análisis de otro: deuda pendiente de decisión, sin corregir (ver `progress.md`, "Decisiones y problemas conocidos").
- **Límite** `MAX_UPLOAD_BYTES` = 1 MiB por defecto (decisión técnica, no del cliente), aplicado al **body HTTP completo** (CSV + cabeceras y delimitadores multipart), **no al CSV**: body de exactamente 1 MiB → aceptado, 1 MiB + 1 → 413; un CSV de exactamente 1 MiB se rechaza. `Content-Length` → 413 inmediato; sin él, se cuentan bytes en streaming. El error lanzado al leer el body hereda de `fastapi.HTTPException` porque FastAPI convierte cualquier otra excepción de parseo en 400. Con ≤ 1 MiB Starlette nunca vuelca el upload (con PII) a disco (`SpooledTemporaryFile` de 1 MiB) — lo verifica un test que espía `SpooledTemporaryFile.rollover`.
- **Caché**: `Cache-Control: no-store` en las respuestas 200 de análisis y exportación.
- **Errores** `{detail, code}`, conservando las cabeceras de la excepción (el 405 incluye `Allow`); el 422 elimina `input`/`ctx`/`url`; el 500 lo produce un middleware propio (no `exception_handler(Exception)`, que Starlette relanza y el servidor registraría con el mensaje) y solo registra el nombre de la clase.
- **503 `storage_unavailable` (2026-10-10, A2 de la auditoría de gestión de errores):**
  - **Dónde vive:** `app/core/storage.py` → `GuardedJSONStorage`, que se pasa como `storage=` a TinyDB en los tres repositorios, con `store=Store.SUPPLIERS / AUTH / INCIDENTS`.
  - **Qué captura:** solo las operaciones de archivo de `JSONStorage` 4.9, que son la apertura (`touch` + `open`), `read` (`json.load`), `write` (escritura, `fsync`, `truncate`) y `close`. Cualquier fallo de ellas → `StorageUnavailableError` (503, `detail` fijo).
  - **Qué no captura:** el `yield` de los context managers de los repositorios. Los `ValueError` del cuerpo (`ValidationError` de Pydantic, `InvalidStatusTransitionError`) siguen siendo 422, 400 o 500. Lo vigila `tests/test_storage.py`.
  - **Sin la excepción original:** el error se lanza fuera del `except`, sin `__cause__` ni `__context__`, porque `JSONDecodeError.doc` contiene el archivo.
  - **Registro:** `log_storage_failure(store, exc)` en `core/errors.py` anota solo el almacén y la clase.
  - **Regla para un almacén TinyDB nuevo:** usar `GuardedJSONStorage` con un valor nuevo de `Store`, y nunca construir `TinyDB(path)` con el storage por defecto.
- **Email (A1, 2026-10-10):** `ResendEmailSender.send` también convierte `http.client.HTTPException` (`IncompleteRead`, `BadStatusLine`, `LineTooLong`, que no son `OSError`) en `EmailDeliveryError`.
- **CORS** `CORS_ALLOWED_ORIGINS` (por defecto `http://localhost:3000`), solo `GET`/`POST`, sin credenciales, `*` rechazado al arrancar; expone `X-Analysis-Id` y `Content-Disposition`.
- **Configuración** con un `dataclass` de la librería estándar (sin pydantic-settings ni python-dotenv): la API no carga `.env`.
- ~~**Sin autenticación**: solo uso local.~~ **Superado por AUTH-01 (2026-09-30):** ambas rutas exigen JWT; ver la decisión "Autenticación AUTH-01" abajo.
- **Dependencias**: `pyproject.toml` propio con rangos acotados a las versiones probadas (sin lockfile hasta el 2026-09-29; desde entonces `uv.lock` versionado, ver la decisión del directorio de proveedores): `fastapi>=0.141,<0.142`, `python-multipart>=0.0.32,<0.1`, `uvicorn>=0.53,<0.54`; extra `dev` = `httpx>=0.28,<0.29`. Sin pydantic-settings ni python-dotenv. *Desde AUTH-088 (2026-10-10): grupo `[dependency-groups] dev` de uv con `httpx>=0.28,<0.29`, `pytest>=9.1,<9.2` y `pytest-cov>=7.1,<7.2`; el extra `dev` se conserva para la instalación con pip. pytest se ejecuta con `-p no:logging`, porque su plugin de logging impide que `logging.lastResort` escriba en stderr, y los tests de los scripts cuentan con esa línea.*
- **Núcleo local, no declarado como dependencia**: `nexova-incident-analyzer` no está en `dependencies` a propósito — el nombre está libre en PyPI y declararlo expondría a *dependency confusion*. Se instala siempre en la misma orden que el servicio: `pip install -e packages/shared -e packages/incident-analyzer -e "services/api[dev]"` (venv en `services/api/.venv`; `packages/shared` desde el 2026-10-07, mismo criterio: `nexova-shared` tampoco se declara). `.venv/` y `*.egg-info/` en `.gitignore`.
- **Validación**: requiere el venv del servicio (con el Python global falla al importar `fastapi`). Desde la raíz sin activar nada: `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` (Windows) o `services/api/.venv/bin/python -m unittest ...` (Linux/macOS); registrado en `AGENTS.md` §4 junto al de la Fase 1, que sigue funcionando con cualquier Python ≥ 3.11.
- **Aviso conocido**: Starlette 1.7 emite `StarletteDeprecationWarning` recomendando `httpx2` para `TestClient`; se mantiene `httpx` (dependencia autorizada).

### Procesador de incidentes: UI `/incidents` en `uis/backoffice`

**Decisión (2026-09-23, tech lead, H1–H12 de la Fase 3):** la vista web del procesador vive en el backoffice como ruta `/incidents`, consume `services/api` directamente desde el navegador y no reimplementa ninguna regla del análisis. Las reglas vivas están en `uis/backoffice/CLAUDE.md`; aquí solo las decisiones técnicas permanentes:

- **Capas** (de fuera a dentro): `app/incidents/page.tsx` (Server Component: exporta `metadata`, que Next 16 solo permite en servidor) → `components/incidents/incident-analysis-view.tsx` (`'use client'`) → `hooks/use-incident-analysis.ts` (**frontera de interacción**: reducer puro + "sesión" sin React que gestiona `AbortController`, carreras y descarga) → `services/incidents.service.ts` (prevalidación de UX, mapeo `status`+`code` → `UiError`, export ligado a `X-Analysis-Id`) → `lib/api-client.ts` (cliente genérico, único `fetch`, timeout, errores tipados sin `cause`) → `services/normalizers.ts` (única frontera con `unknown`; whitelist de campos). El JSON viaja tipado como `JsonValue` hasta el normalizador. Los componentes son presentacionales y no ven el Blob.
- **Carreras:** solo la última ejecución vigente puede cambiar el estado o descargar. Un análisis nuevo aborta el anterior; si tiene éxito, aborta la exportación del resultado anterior (no descarga); si falla, el resultado anterior sigue visible y su exportación puede terminar. Al desmontar se aborta todo y no se despacha nada.
- **`NEXT_PUBLIC_API_URL`** (desde #infra-40, `/backend` en el `.env` de la raíz: el rewrite de `next.config.ts` la lleva a `API_INTERNAL_URL`; ver la sección «Docker»): se lee de forma **perezosa** en cada petición; sin ella la UI muestra un error de configuración y **el build no falla**. Se incorpora al bundle en tiempo de build.
- **Límite de archivo:** la prevalidación del navegador (`.csv` y ≤ 1 MiB − 4 KiB) es solo orientativa; el backend (1048576 bytes sobre el body HTTP) es la autoridad y su 413 siempre se trata.
- **Idioma:** interfaz en español; etiquetas y códigos del dominio tal como los devuelve la API (inglés), sin traducir.
- **Privacidad:** el contenido del CSV nunca se lee en JavaScript (el `File` va directo a `FormData`); en estado solo hay la referencia al `File`, el `AnalysisResult` y `UiError`; mensajes de error fijos por `code` (solo `invalid_csv.detail` se muestra); sin `console.*`, sin persistencia en el navegador, sin `JSON.stringify` de datos.
- **Tests sin dependencias:** runner nativo de **Node 24** (`node --test`) sobre archivos `.mjs` que importan los `.ts` (borrado de tipos nativo). `tests/support/resolve-alias.mjs` resuelve el alias `@/` con `module.registerHooks`, sin tocar `tsconfig.json`. `production-source.test.mjs` revisa estáticamente todo el código de producción. No hay renderizador de React ni DOM en los tests: la unión con React y la descarga real se validan manualmente en el navegador.
- **Validación**: `npx tsc --noEmit` + `npm run lint` + `npm run build` + el comando de tests, registrado en `AGENTS.md` §4.

### Directorio de proveedores: TinyDB en `services/api/` y vista `/suppliers`

**Decisión (2026-09-29, tech lead, D-SUP-1…12 en `services/api/SPECS.md` Parte B):** el directorio de proveedores de Nexova (contexto: `docs/ligthweight-storage-api.md`) se añade a la **misma** app FastAPI de `services/api` (no se crea una segunda app), persistido en TinyDB hasta que exista el ORM para migrar a Postgres.

**Puntos técnicos a recordar:**
- **Rutas** `/suppliers…` **sin** prefijo `/api` (las define el brief); conviven con `/api/incidents/*`.
- **TinyDB** en `SUPPLIERS_DB_PATH` (por defecto `services/api/data/suppliers.json`, ignorado por git). Se abre y cierra en cada operación bajo un `threading.Lock`; exige un único worker. No hay auto-seed al arrancar: el seeder es explícito (con Docker, `docker compose exec api python -m app.seed`) e idempotente por `name`.
- **`updated_at`** lo genera el sistema (UTC) al crear y en cada cambio de tarifa; el cambio de estado no lo toca.
- **`DELETE /suppliers/{id}`** existe (lo exige el brief), pero la UI no lo expone: el contexto pide "suspensión controlada" (SPECS §10).
- **uv** (venv de los tests; desde #infra-40 el seeder se ejecuta en el contenedor de la API): `uv run seed` usaba el `.venv` de `services/api` y lo sincroniza antes de ejecutar. Esa sincronización no siempre conserva el núcleo `incident-analyzer` instalado con pip: `uv run seed` y `uv run --env-file … uvicorn` lo conservaron, pero `uv run --extra dev …` lo desinstaló (2026-09-30). *Verificado el 2026-10-10 con uv 0.12.21 (AUTH-088, en un venv desechable y luego en el real): `uv run` hace una sincronización **inexacta** y conserva `nexova-shared` y `nexova-incident-analyzer`; `uv sync` es exacto y los desinstala. Con pytest, `[tool.pytest.ini_options] pythonpath` los encuentra en el monorepo aunque falten; el comando `unittest` sí los necesita instalados.* Para los tests con uv (desde `services/api`): el comando oficial de pytest es `uv run --no-sync python -m pytest` (desde #infra-40; `--no-sync` evita cualquier sincronización y `python -m` el `pytest.exe` que puede bloquear el Control de aplicaciones de Windows), o `uv run --no-sync python -m unittest discover -s tests -t .`; detalle y reinstalación en el README de `services/api`. **`uv.lock` versionado** por preferencia del tech lead (no había prohibición; antes el lockfile estaba "fuera de alcance").
- **Tests ajustados de la Parte A:** `test_architecture.py` permite `print` solo en `app/seed.py`; el test de CORS exigía `GET/POST/PATCH/DELETE` y rechazaba `PUT` (*desde AUTH-02, 2026-10-02: exige exactamente `GET/POST/PATCH/PUT/DELETE` y rechaza un método no declarado, `TRACE`*).
- **UI:** el vocabulario (países, monedas, categorías, estados) vive en `uis/backoffice/types/suppliers.ts` (excepción documentada en su `CLAUDE.md`), verificado contra el contexto por test. `JSON.stringify` solo en `lib/api-client.ts` (`postJson`/`patchJson`).

### Autenticación AUTH-01: JWT en `services/api`, `User`/`Profile` solo en TinyDB

**Decisión (2026-09-30, tech lead, D-AUTH-1…13 en `services/api/SPECS.md` Parte C):** contexto en `docs/auth-api.md`. Autenticación en la **misma** app FastAPI; las rutas existentes con datos sensibles exigen JWT.

**Puntos técnicos a recordar:**
- **`User` y `Profile` viven solo en TinyDB** (`AUTH_DB_PATH`, por defecto `services/api/data/auth.json`, ignorado por git; tablas `users` y `profiles`), también cuando llegue Supabase/PostgreSQL: allí solo se guardará `user_uuid` = `User.id`. Nunca crear tablas de usuarios/perfiles en Postgres.
- **Ids:** UUID v4 propios (campo `id` del documento), no el `doc_id` entero de TinyDB que usan los proveedores (D-SUP-4). Son el `sub` del JWT. Ningún dato existente referenciaba usuarios, así que no rompe nada.
- **Configuración:** `JWT_SECRET_KEY` (≥ 32 caracteres) y `ACCESS_TOKEN_EXPIRE_MINUTES` **sin valor por defecto**; `create_app()` llama a `Settings.require_auth()` y lanza `ConfigError` si faltan. Con Docker llegan del `.env` de la raíz (`env_file` de Compose; sin `python-dotenv`, la API no carga archivos `.env`); `Settings.jwt_secret_key` tiene `repr=False`. El seeder y `create-admin` no las necesitan. En `.env`, rutas Windows con `/`: `uv` no interpreta `\` sin comillas e ignora la variable.
- **Protección:** `include_router(..., dependencies=[Depends(get_current_user)])` en `/api/incidents` y `/suppliers` (las 8 rutas); `/users`, `/auth/me` y `/profiles` declaran la dependencia por ruta. Públicas: `/health`, `/docs`, `/openapi.json`, `POST /auth/login`, `POST /users`.
- **Login:** `OAuth2PasswordRequestForm` (`username` = email) → el *Authorize* de `/docs` funciona. 401 genérico `invalid_credentials`, con verificación contra un hash ficticio si el email no existe.
- **401 vs 403:** `NotAuthenticatedError` (401 + `WWW-Authenticate: Bearer`) para cualquier fallo del token; `ForbiddenError` (403) para usuario ajeno, `role` sin ser admin y `GET /users` sin ser admin. Un no-admin recibe 403 también con ids inexistentes.
- **Contraseñas:** 8 caracteres mínimo, 72 bytes máximo y sin byte NUL, validado antes del hash (bcrypt 5 rechaza > 72 bytes y passlib lanza `PasswordValueError` con un NUL). `verify_password` devuelve `False` sin llamar a bcrypt en ambos casos, y `burn_password_check` pasa por ella (AUTH-088, commit `988ff96`).
- **CORS:** AUTH-01 solo añadió `allow_headers=["Authorization"]`. ~~`PUT` no está en los métodos~~ — **añadido en AUTH-02 (2026-10-02)** para `PUT /profiles/me` desde el navegador; el `.env.example` de la raíz solo lleva el origen del tracker (`http://localhost:3002`, desde #infra-40): con Docker, el backoffice va por su mismo origen. El default de `CORS_ALLOWED_ORIGINS` en código sigue siendo solo `http://localhost:3000`.
- **Tests:** `tests/support.py` crea para cada cliente una base de usuarios temporal y un JWT válido (clave generada al importar, un único hash bcrypt de fixture por proceso). `test_architecture.py` admite `"@"` solo en `app/auth/models.py` (validación de email, sin relación con la regla de incidentes) y `print` en `app/auth/create_admin.py`. La suite pasa de ~6 s a ~1 min por los hashes bcrypt reales.

### Autenticación en el frontend AUTH-02: token en `localStorage` + guard global en cliente

**Implementación (2026-10-02, ticket AUTH-02, [`docs/auth-frontend.md`](../docs/auth-frontend.md); integrada en `main` con la PR #13, merge `a4b6369`, 2026-10-05):** los flujos de login, registro, perfil y protección de rutas se integran en las dos apps Next.js existentes (no hay app de autenticación separada); `uis/website` sigue público y sin cambios. Las decisiones propias de la implementación (puerto 3001, `NEXT_PUBLIC_AUTH_API_URL`, validación con `GET /auth/me`, `null` en el perfil, CORS) son **propuestas pendientes de revisión** (P-1…P-7 de ese documento), no decisiones aprobadas.

**Puntos técnicos a recordar:**
- **Token:** `localStorage`, exigido por el ticket. Un único módulo por app (`lib/auth-token.ts`, store externo para `useSyncExternalStore`, con `try/catch` y evento `storage` entre pestañas). Claves `nexova.backoffice.access_token` y `nexova.tracker.access_token` (orígenes distintos de todos modos). Es la única excepción a "sin persistencia en el navegador" del backoffice; su test estático la acota a ese archivo.
- **Cliente HTTP:** `Authorization: Bearer` y el 401 se resuelven en `lib/api-client.ts` (backoffice: `skipAuth` para login/registro, `ApiUnauthorizedError` → `session_expired` en los servicios; tracker: `authApiClient` separado de `apiClient`, `UnauthorizedError`). Un 401 en una petición protegida borra el token; la redirección la hace el guard al ver el token vacío.
- **Guard:** `components/auth/auth-guard.tsx` + `session-provider.tsx` en el layout raíz; todas las rutas protegidas salvo `PUBLIC_PATHS` (`lib/auth-routes.ts`). La sesión se valida **una vez por token** con `GET /auth/me` y la vista no se muestra hasta entonces (en el tracker es la única llamada que puede detectar un token caducado, porque los datos vienen de la API de 4Geeks). Sin middleware/proxy de Next.js ni cookies (el ticket lo descarta).
- **Tracker:** la API de candidaturas (4Geeks, `NEXT_PUBLIC_API_URL`) **nunca** recibe el token; la sesión va contra `services/api` con la nueva `NEXT_PUBLIC_AUTH_API_URL` (fail-fast al arrancar, como §3.2 de su SPECS). Puerto 3002 en `dev`/`start` desde #infra-40 (era el 3001, que ahora es del backoffice en Docker), con origen CORS propio.
- **API:** CORS añade `PUT` (D-AUTH-12 actualizada). Sin cambios de contrato ni dependencias. En desarrollo `CORS_ALLOWED_ORIGINS` debe incluir `http://localhost:3002`, el puerto del tracker desde #infra-40 (está en `.env.example`; el `.env` local no se versiona). Si falta, el login del tracker devuelve 200 pero el navegador bloquea la respuesta (petición CORS simple, sin preflight) y la UI muestra "No se pudo conectar con el servidor" (comprobado el 2026-10-05).
- **Arranque local de todo el sistema:** [`docs/local-development.md`](../docs/local-development.md) (Docker como único modo de arranque: website 3000, backoffice 3001, API 8000; el tracker, fuera de Docker, en el 3002; el `.env` único, comandos y problemas conocidos).
- **Tests:** backoffice +3 archivos (`auth-client`, `auth.service`, `use-auth`) y ajustes en `api-client`/`incidents.service`/`production-source` (el 401 ya no se entrega al servicio: es sesión caducada). Tracker: primeros tests (`tests/auth.test.mjs` + `tests/support/resolve-alias.mjs`, mismo patrón que el backoffice). Comandos en `AGENTS.md` §4.

### Recuperación y cambio de contraseña AUTH-03: token opaco hasheado + Resend sin SDK

**Implementación (2026-10-05, ticket AUTH-03, [`docs/auth-password-reset.md`](../docs/auth-password-reset.md); rama `feature/password-reset`, integrada en `main` con la PR #16, merge `677e735`, 2026-10-07):** decisiones D-PWD-1…12 en `services/api/SPECS.md` §24. Las decisiones que el ticket no fija son **propuestas pendientes de revisión** (P3-1…P3-6 de ese documento), no decisiones aprobadas.

**Puntos técnicos a recordar:**
- **Token de restablecimiento:** `secrets.token_urlsafe(32)`, no JWT (debe poder invalidarse). Solo su SHA-256 en la tabla `password_reset_tokens` de `auth.json`; validar + cambiar contraseña + `used_at` en una sola operación bajo el lock. Un enlace nuevo, un reset o un cambio de contraseña invalidan los pendientes. Vigencia `PASSWORD_RESET_TOKEN_EXPIRE_MINUTES` (15–60, 30 por defecto).
- **Email:** `ResendEmailSender` (`POST https://api.resend.com/emails` con `urllib`, `User-Agent` propio, timeout 10 s, errores sin causa ni cuerpo). `RESEND_API_KEY`, `EMAIL_FROM` y `PASSWORD_RESET_URL` todas o ninguna (`ConfigError`); sin ellas `DisabledEmailSender`. El sender vive en `app.state.email_sender` (los tests lo sustituyen). El envío es una `BackgroundTask`: el fallo solo se registra (nombre de la clase) con `log_email_delivery_failure` en `core/errors.py`, el único módulo que puede usar `logging` (`test_architecture.py`).
- **Sin enumeración:** `forgot-password` responde 200 idéntico exista o no el email; con `@` prohibido fuera de `auth/models.py`, el remitente solo viene de `EMAIL_FROM`.
- **400, no 401:** `incorrect_password` e `invalid_reset_token` son 400 para que el frontend no cierre la sesión.
- **Un solo camino para cambiar la propia contraseña (H-1, 2026-10-06):** `PUT /users/{id}` responde 403 a quien no es admin si envía `password` (en `app/routes/users.py`, `update_user`, junto a la regla de `role`). Así solo queda `POST /auth/change-password`, que exige la actual. El admin conserva la capacidad de AUTH-01; su riesgo residual (sin contraseña actual, sin invalidar enlaces y sin auditoría) está en `SPECS.md` §27 y en D-AUTH-13/D-PWD-12.
- **Auditoría:** tabla `password_audit` (evento, `user_id`, IP de `request.client.host`, motivo, fecha). Las IP son datos personales; sin endpoint ni retención.
- **Frontend:** `OPEN_PATHS` nuevo en `lib/auth-routes.ts` de cada app (`/reset-password` con o sin sesión); `/forgot-password` entra en `PUBLIC_PATHS`. `/reset-password` y `/login` leen el query string con `useSearchParams` dentro de `<Suspense>` (obligatorio para el build en Next 16). El tracker distingue los 400 por ruta (su `ApiError` no lleva `code`). Aviso del test estático del backoffice: la regla anti-`as` (`\bas\s+…`) da falso positivo con palabras que terminan en "ñas" seguidas de espacio (la `ñ` no es carácter de palabra para `\b`).

### Gestión de errores (auditoría del 2026-10-10, rama `feature/error-handling-audit`)

Detalle en `progress.md` (entradas del 2026-10-10). Decisiones técnicas permanentes:

- **API (`services/api`):** se mantiene el formato `{detail, code}`.
  - **503 `storage_unavailable`:** cuando un archivo TinyDB no se puede abrir, leer o escribir, o está corrupto. Lo produce `GuardedJSONStorage` (ver la decisión de la API HTTP, arriba).
  - **Email:** `http.client.HTTPException` se trata como `EmailDeliveryError`.
  - **Regla:** todo almacén TinyDB nuevo usa `GuardedJSONStorage` con su `Store`.
- **Scripts y CLIs:** se captura solo la excepción concreta alrededor de la operación (`StorageUnavailableError`, `ConfigError`, `OSError`, `EOFError`/`KeyboardInterrupt`), nunca un `except` genérico. El mensaje va a stderr con el nombre del archivo, sin la ruta completa ni `str(exc)`.
  - **Códigos de salida:** `seed_incidents.py` 0/1/2 (2 = entorno, incluida la base); el seeder de proveedores y `create-admin` 1; `analyze.py` 0/1/2; `seed-inventory` (Hito 5) 0/1/2 (2 = base no disponible).
  - **Mensajes de `OSError`:** `describe_os_error` usa el nombre de la clase si `strerror` es `None`. Cada script tiene su copia, porque los scripts no se importan entre sí.
  - **Línea de registro:** en los scripts, `log_storage_failure` sale por el handler de último recurso de `logging`. Es intencionado: aporta la clase del error.
- **Frontends Next 16 (backoffice y tracker):**
  - **Límites de error:** `app/error.tsx` (dentro del layout), `app/global-error.tsx` (con su propio `<html>`/`<body>`, sin sesión ni guard) y `app/not-found.tsx`. Firma de props de Next 16.3: `{ error: Error & { digest?: string }; retry: () => void }`. Se usa `retry()` y no `reset()`, como recomienda la documentación. El error no se lee.
  - **Textos fijos por tipo de error:** en el backoffice, `UiError` por `kind` en cada componente de error y `sessionErrorCopy` en el guard; en el tracker, `classifyApiError` + `API_ERROR_MESSAGES`/`describeApiError` y `sessionErrorCopy`.
  - **Qué no se muestra nunca:** el código HTTP, variables de entorno, rutas del repositorio, mensajes de normalizadores ni `String(error)`. Solo el 422 muestra los `msg` de la API.
  - **Reintento del guard:** `validation_started` → `retrying`, emitido solo en el reintento forzado. Así el 401 sigue sin despachar nada.
  - **Tracker:**
    - el timeout cubre la lectura del cuerpo;
    - `ResponseShapeError` (en `lib/response-shape-error.ts`, sin efectos al importarse) separa los fallos de contrato;
    - `classifySubmitError` bloquea el reenvío tras un 2xx ilegible o un timeout;
    - cada apertura del modal monta un `CandidateForm` nuevo (`key`), porque el `<dialog>` no desmonta su contenido.
  - **Tests estáticos:** `production-source.test.mjs` de cada app vigila estas reglas.
- **Web (`uis/website`):** `404.html` con rutas absolutas, porque Netlify lo sirve en la ruta pedida aunque esté anidada.

### Inventario: doble base de datos (TinyDB auth + Supabase)

**Implementación (Hito 5, 2026-10-17/18, ticket NXV-0201, [`docs/context-nexova-gestion-inventario-hito-5.md`](../docs/context-nexova-gestion-inventario-hito-5.md); rama `feature/inventory-orm`, integrada en `main` con la PR #21, merge `8e5448e`, 2026-10-19):**
- Decisiones D1–D11 y las de F2–F4 en `services/api/SPECS.md` §35, tomadas por el usuario y pendientes de revisión por el tech lead.
- Guía de revisión: [`docs/inventory-review.md`](../docs/inventory-review.md).

**Puntos técnicos a recordar:**
- **Dos bases a propósito:**
  - los usuarios siguen en TinyDB (`AUTH_DB_PATH`) y el inventario los usa solo a través de `get_current_user`;
  - activos y órdenes van a PostgreSQL (Supabase) con SQLModel;
  - `user_uuid` es una cadena sin FK, porque no hay tabla de usuarios en Supabase.
- **`DATABASE_URL`:** obligatoria al arrancar (`Settings.require_database()`, después de `require_auth()`), con `repr=False`. El esquema se valida solo en `from_env` (`postgresql://` o `postgresql+psycopg2://`), de modo que los tests inyectan `Settings(database_url="sqlite://")`. Los mensajes de `ConfigError` nunca repiten la URL.
- **Driver:** SQLAlchemy 2.1 resuelve `postgresql://` con psycopg (v3), que no está instalado. `build_engine` fija `postgresql+psycopg2` con `make_url`, sin fijar la versión de SQLAlchemy.
- **Motor:**
  - un motor por app en `app.state.inventory_engine`, ninguno a nivel de módulo;
  - PostgreSQL: `NullPool` (el pooler de Supabase ya reparte las conexiones), `connect_timeout=5` y `hide_parameters=True`;
  - SQLite (solo tests): `StaticPool` y `PRAGMA foreign_keys=ON` en cada conexión.
- **Sesiones:** `get_db` abre una `Session` por petición y es el único sitio de la API que la crea. El seed abre la suya en `seed.py:_seed_database`. Un test por AST lo vigila.
- **Lifespan:**
  - al arrancar, `init_db` (`create_all` + `ALTER TABLE … ENABLE ROW LEVEL SECURITY` en las tres tablas, solo en PostgreSQL, en una transacción e idempotente);
  - al cerrar, `engine.dispose()`, también tras un arranque fallido;
  - los clientes de test sin `with TestClient` no ejecutan el lifespan.
- **Arranque fallido:** `init_db` guarda solo la clase del error y lanza `InventoryStartupError` **fuera del `except`** (sin `__cause__` ni `__context__`; patrón de `GuardedJSONStorage`). uvicorn imprime esa traza, sin host, usuario ni contraseña, y sale con código 3. **No usar `os._exit`**: mataría pytest o cualquier proceso que ejecute el lifespan.
- **RLS sin políticas:** la Data API pública de Supabase (`anon`, `authenticated`) no puede leer ni escribir. La API conecta como dueña de las tablas, a la que RLS no se aplica (no se usa `FORCE`).
- **Esquema:**
  - `assets`, `asset_entries` y `asset_exits`;
  - vocabulario en VARCHAR con `CHECK` (sin ENUM nativos: `sa_type=String`), `TIMESTAMPTZ`, índice en cada `asset_id` y `UNIQUE` global en `sku`;
  - `current_stock` no es una columna;
  - `schemas.py` (Pydantic puro) no importa `models.py`; el vocabulario compartido está en `vocabulary.py`.
- **Stock:**
  - en los listados, subconsultas agregadas + LEFT JOIN + COALESCE, una sola consulta (un JOIN sin agregar antes multiplica las filas);
  - una salida bloquea la fila del activo con `with_for_update()` y calcula el stock e inserta en la misma transacción;
  - `service.add_*_order` hacen `flush` sin commit: las rutas confirman y el seed las reutiliza en su única transacción;
  - verificado contra Supabase: dos salidas simultáneas de 5 sobre un stock de 5 → una 201 y una 400.
- **Errores:**
  - `OperationalError`, `InterfaceError` y `TimeoutError` de SQLAlchemy → 503 `storage_unavailable`, con el log `storage inventory is unavailable: <Clase>` (`INVENTORY_STORE` en `core/errors.py`, porque `core/storage.py` importa ese módulo);
  - el `IntegrityError` del SKU en carrera → 409;
  - cualquier otro → 500 opaco.
- **Seed `seed-inventory`:** códigos `0`; `1` configuración, falta `--email`, usuario inexistente o inactivo, o datos rechazados por la API; `2` base no disponible (también el TinyDB de usuarios). Está en `PRINT_ALLOWED` de `test_architecture.py`.
- **OpenAPI:** cada ruta documenta con `responses=` sus errores reales (schema `ErrorResponse` `{detail, code}` y ejemplos construidos con los errores de `core/errors.py`). Un error nuevo de una ruta se añade allí y en `OpenApiErrorsTests`.
- **FastAPI 0.141:** `app.routes` guarda los routers incluidos como `_IncludedRouter`. Para recorrer las rutas de un router hay que usar `router.routes` (o `/openapi.json`).
- **Datos de la demo en Supabase:** cargados el 2026-10-18 con el seed (ids 1..6, stock 13/0/0/7/15/0, 7 órdenes). Las pruebas del frontend las sacaron del neto del seed (2026-10-20) y se restauraron el 2026-10-21, con la confirmación del usuario (`TRUNCATE assets, asset_entries, asset_exits RESTART IDENTITY CASCADE` + `seed-inventory`): ids 1–6, stock 13/0/0/7/15/0, 7 órdenes. Cualquier restauración futura, solo con su confirmación. No borrar nada sin decírselo.

### Inventario: frontend del backoffice

**Implementación (2026-10-19/21, rama `feature/inventory-frontend`, fases F1–F5 y F6 de documentación y verificación final; integrada en `main` con la PR #22, merge `410da71`, 2026-10-21; guía en [`docs/inventory-frontend-review.md`](../docs/inventory-frontend-review.md); reglas completas en `uis/backoffice/CLAUDE.md`):** decisiones técnicas permanentes, tomadas por el usuario (D1–D10 y ajustes) y pendientes de revisión por el tech lead.

- **Segundo cliente, mismo código:** `lib/inventory-api-client.ts` es otra instancia de `createApiClient` con `NEXT_PUBLIC_INVENTORY_API_URL` (solo el host, sin reserva a `NEXT_PUBLIC_API_URL`). Sigue habiendo un único `fetch`, un único sitio que pone el Bearer y un único tratamiento del 401. `services/inventory.service.ts` es el único módulo que nombra `/inventory/...`.
- **Errores (excepción acotada a `/inventory`):** un 4xx (salvo 401 y 422) o 5xx con `detail` de texto muestra ese `detail` bajo un título en español; sin cuerpo legible, textos fijos; 422 con texto propio por campo y el `msg` de la API debajo (opción 3); `insufficient_stock` junto a Cantidad.
- **Estado en hooks sin dependencias:** reducer puro + sesión sin React + hook, con `AbortController` y un contador de ejecuciones para descartar respuestas tardías (también si el servicio ignora la cancelación). En la Salida, el activo elegido y su stock viven en el hook, no en el formulario.
- **Valores de solo lectura** (Oficina, Stock actual): `<output>` asociado a la etiqueta, sin aspecto de campo.
- **Rutas tipadas de Next 16:** las páginas de Entrada y Salida leen `searchParams` (promesa) con `PageProps<'/…'>`, y son dinámicas; una ruta nueva necesita `npx next typegen` antes de `tsc`. Una constante importada de un módulo `'use client'` en un Server Component llega como referencia de cliente: los ids de los títulos se pasan como props.
- **Tests:** `node:test` (servicio, hooks, contrato y reglas estáticas) y Jest para funciones puras (`stock-level`, `stock-check`, `order-format`, validadores); sin renderizador de React.

### Serialización de `services/api` (auditoría del 2026-10-28, rama `feature/serialization-audit`)

Detalle y decisiones D1–D9 en [`docs/serialization-audit.md`](../docs/serialization-audit.md); contrato en `services/api/SPECS.md`.

- **Tres modelos por recurso:** entrada, documento de almacenamiento y respuesta son modelos distintos.
  - **Documentos de TinyDB** (`UserInDB`, `Profile`, `Supplier`, `Incident`): no son el `response_model` de ninguna ruta.
  - **Respuestas** (`RegisteredUser`, `UserRead`, `CurrentUser`, `ProfileRead`, `SupplierRead`, `IncidentRead`, `IncidentListItem`, `HealthResponse`): cada campo nombrado y construidas con `.public()` / `.list_item()`.
  - **Inventario:** ya lo cumplía (schemas Pydantic separados de los modelos SQLModel).
- **Gestor de incidencias:** sus modelos de entrada son solo el contrato publicado en OpenAPI (`openapi_extra`); valida `nexova_shared`, para conservar los códigos del 400 de la Parte E. El 422 nativo se quita de esas rutas con `drop_native_validation_responses`. **FastAPI 0.141 guarda los routers incluidos sin aplanar**: `app.routes` no contiene sus rutas, hay que recorrerlas con `fastapi.routing.iter_route_contexts`.
- **Regla fijada por tests:** `tests/test_serialization.py` exige `response_model` en cada decorador; la exportación CSV y los `DELETE` 204 lo declaran `None` y documentan su respuesta.
- **Tests en contenedor:** si Windows bloquea el venv del host, las suites se ejecutan en un contenedor efímero (`services/api/TESTING.md` §14).

### Timing por petición y caching (ticket del 2026-10-31, rama `feature/caching-optimisation`)

Medición inicial y decisiones D1–D11 (tomadas el 2026-10-31) en [`docs/caching-analysis.md`](../docs/caching-analysis.md); informe en [`CACHING_REPORT.md`](../CACHING_REPORT.md); contrato en `services/api/SPECS.md` Parte G (no duplicado aquí).

- **Middleware de timing** (`app/core/timing.py`, registrado en `create_app` como el más externo): logger `api.timing`, una línea por petición con método, path, status y ms, **nunca la query string** ni `GET /health`. Activo por defecto; `REQUEST_TIMING_LOG=false` lo quita (D8). uvicorn solo configura sus propios loggers, así que `configure_timing_logger` le añade un `StreamHandler` una sola vez; los tests ponen un `NullHandler` en `tests/__init__.py`. `test_architecture.py` admite `logging` en `core/errors.py` y `core/timing.py`.
- **El access log de uvicorn sí registra la query string** (comprobado). Sin cambiar todavía: D9.
- **Caché de lecturas** (`app/core/cache.py`, `ResponseCache` en `app.state.response_cache`):
  - **Qué es:** diccionario en memoria, sin dependencias, con TTL obligatorio y espacios de nombres (`inventory`, `incidents`) que una escritura correcta limpia enteros. Como máximo 64 entradas por espacio, y un contador de generación contra las lecturas que acaban después de una invalidación.
  - **Qué guarda:** `GET /inventory/products*` durante 60 s y `GET /api/incidents` y `/summary` durante 30 s (la clave del listado son los `IncidentFilters` normalizados).
  - **Dónde se consulta:** dentro del handler, después de `get_current_user`. Nada personal en una clave compartida.
  - **Decisión permanente:** solo es válida con `--workers 1`; subir workers obliga a revisarla. Los seeds no invalidan (el TTL los acota).
- **Backoffice:**
  - `SupplierCreateForm` e `IncidentResults` se cargan con `next/dynamic`, con un `loading` del alto medido y precarga por intención;
  - `SupplierTable` va con `React.memo` y sus filas derivadas con `useMemo` (reglas en `uis/backoffice/CLAUDE.md`).
- **Seed de volumen** `scripts/seed_volume.py`: solo bases de prueba. Rechaza `services/api/data` y un PostgreSQL no local; es determinista e idempotente.

### Pipeline de desempeño de negocio (diseño 2026-11-09, PR #33; implementación Parte 2, PR #34; subflows, tests y dashboard Parte 3, PR #35; las tres en `main`)

Diseño: [`data/pipelines/PIPELINE_DESIGN.md`](../data/pipelines/PIPELINE_DESIGN.md); decisiones D1–D14 en [`docs/reporting/pipeline-analysis.md`](../docs/reporting/pipeline-analysis.md). Lo permanente:

- **Ubicación:** ETL y orquestación en `data/pipelines/business_performance/`; `services/reporting/` como librería de la API (lecturas y disparo, sin ETL, comprobado por un test de AST); nombres compartidos en `nexova_shared.reporting`. `data/` no está en el contexto de build de la API.
- **Prefect** (dependencia autorizada por el ticket, solo en `data/pipelines`): servidor y worker en un perfil `pipelines` de Compose; la API crea flow runs por REST con `urllib`, sin depender de Prefect. Credencial de Supabase en un block `Secret`.
- **Implementación (Parte 2, mergeada en `main` con la PR #34 el 2026-11-12; decisiones en [`docs/reporting/implementation-analysis.md`](../docs/reporting/implementation-analysis.md)):** Prefect autorizado y **solo** en el entorno propio de `data/pipelines` (`pyproject.toml` virtual de uv, `uv.lock`, `requirements.txt`, venv `data/pipelines/.venv`), nunca en `services/api`: allí bajaría `python-dateutil` 4.0.0 (transitiva de Pandas) a 2.9.0.post0 (*desde DEV-55, 2026-11-20, la API ya tiene la 2.9.0.post0, que fija celery 5.7.0; ver «Cola de tareas asíncronas»*), y además el flow no debe correr bajo el `--reload` de la API. Imagen `nexova-pipeline:dev` desde `data/Dockerfile` (contexto `data/` + `packages`, `PYTHONPATH=/data/pipelines:/data/process:/packages/shared`). Servicio `prefect-server` en el perfil `pipelines` (solo con `--profile pipelines`, sin `env_file`, volumen `prefect-data`, `PREFECT_UI_API_URL=http://localhost:4200/api`). SQLAlchemy de la misma serie 2.1 que la API, con su versión exacta propia.
- **Código del pipeline (parada 2):**
  - **Dónde vive cada pieza:** el flow y sus tasks están en `data/pipelines/pipeline.py`, no en `business_performance/flows.py`/`tasks.py`. La transformación pura está en `data/process/weekly_performance.py` (solo librería estándar). La SQL está en `business_performance/repository.py`, con una transacción por método.
  - **Importaciones:** `business_performance/__init__.py` añade `data/process` y `packages/shared` a `sys.path` si no se importan ya.
  - **Base de datos:** sin `PREFECT_API_URL`, la `DATABASE_URL` sale del entorno o, si falta, de esa sola clave del `.env` de la raíz, mostrando solo el host. Con `PREFECT_API_URL`, del block `nexova-supabase-database-url`.
  - **`--allow-demo`:** solo en `python -m business_performance.migrate`; la corrida no lleva guarda.
  - **Caché:** Prefect guarda la de las tasks `compute_*` (Parte 3) en `data/raw/business_performance/prefect-results` (`PREFECT_LOCAL_STORAGE_PATH`, salvo que venga del entorno). Los snapshots van a `data/eval/business_performance/`; las dos carpetas están ignoradas por git.
  - **Tests:** con `prefect_test_harness` y un repositorio en memoria. La integración con Postgres solo corre con `PIPELINE_TEST_DATABASE_URL` local.
- **Disparo manual y worker (parada 3):**
  - **La API:** importa solo `business_performance.trigger.request_manual_run` (librería estándar, REST de Prefect); la imagen copia en `/pipelines` solo ese archivo y `__init__.py`, que no importa nada. `services/reporting/` es una librería de la API, como `services/telemetry`, y se importa como `reporting`. Fuera de Docker, uvicorn necesita `services/` y `data/pipelines` en `PYTHONPATH`. `PIPELINE_PREFECT_API_URL` es opcional: sin ella, el `POST` da 503 `pipeline_unavailable`.
  - **El worker:** `pipeline-worker` lee la base solo del block `nexova-supabase-database-url` y lleva `restart: unless-stopped`, porque `serve` termina si se reinicia el servidor de Prefect.
  - **Analítica de Prefect:** apagada con `DO_NOT_TRACK=1` (cliente) y `PREFECT_SERVER_ANALYTICS_ENABLED=false` (servidor), forzadas en `_bootstrap.py`, la imagen y Compose; con solo la del servidor, el cliente seguía mostrando su aviso.
  - **Semanas:** las reglas (lunes, cerrada, retención) viven en `nexova_shared.reporting.weeks`, y las comparten el pipeline y la API.
  - **Verificación:** `docs/reporting/compose-ephemeral.yml` apunta la API a un efímero y los usuarios a una TinyDB en `/tmp` del contenedor; la URL sale de `EPHEMERAL_DATABASE_URL` de la terminal.
  - **Lecturas de la demo:** `python -m business_performance.readonly <archivo.sql>` (desde `data/pipelines`), con `SET TRANSACTION READ ONLY` y siempre `ROLLBACK`. Así lee las fotos y el cuadre sin `psql` y sin la URL en la terminal. `secret.py` toma la URL como el script (entorno → `.env`), así que el block de la demo se crea desde el host. Si el Control de aplicaciones de Windows bloquea una DLL de SQLAlchemy del venv (`_collections_cy`, `_util_cy`), se reintenta. Si sigue bloqueada, se usa la imagen `nexova-pipeline:dev` con el código y el `.env` montados en solo lectura; la receta está en `docs/reporting/implementation-review.md` §6.
  - **Contrato de la API:** en `services/api/SPECS.md` Parte I.
- **Esquema `reporting`** (`weekly_office_program_performance` con la DDL del BRIEFING + `run_id` y `CHECK` aditivos; `pipeline_runs`): migración explícita, nunca al arrancar; en la demo, solo con confirmación. Con el Transaction pooler, solo `pg_advisory_xact_lock`.
- **Dashboard `/reporting` (Parte 3, rama `feature/business-pipeline-subflows`; integrada en `main` con la PR #35, merge `f88e3a4`, 2026-11-13):** en `uis/backoffice`, con el patrón de `/telemetry` (servicio → hooks → vista, sin librería de gráficos ni dependencias nuevas), sobre `GET /reporting/weekly-office-program-performance` y `/pipeline-runs/latest` por el proxy `/backend`. EUR y USD nunca se suman (`officeTotal` lanza con dos monedas); el centinela `_unassigned` se muestra como «Sin programa asignado»; aviso de datos desactualizados a los 8 días. Reglas en `uis/backoffice/CLAUDE.md` («Reporte semanal»).
- **Subflows y tests (Parte 3):** el flow `weekly_office_program_performance` llama a 4 subflows (`extract_telemetry_events`, `transform_weekly_kpis`, `load_weekly_office_program_performance`, `snapshot_weekly_performance`); la transformación son 7 tasks que envuelven funciones puras de `data/process/weekly_performance.py` (`compute_*` por KPI, caché de 1 h solo en ellas). `EventBatch` (`pipeline.py`) evita que Prefect guarde los eventos como parámetro del subflow (tope de 512 KiB y sin `event_id`/`order_id` en su servidor): depende de `Flow.serialize_parameters` de Prefect 3.9 y lo vigila `data/pipelines/tests/test_event_batch.py`. Límite conocido de tiempo con volúmenes grandes en `PIPELINE_DESIGN.md` §4.6. Tests de las tasks por KPI en `tests/pipelines/test_pipeline.py` (pytest, solo dependencia de desarrollo de `data/pipelines`: grupo `dev` de `pyproject.toml` y `requirements-dev.txt` con hashes; no entra en la imagen).

### Job nocturno de telemetría (DEV-53, 2026-11-16, rama `feature/nightly-telemetry-export`; integrado en `main` con la PR #36, merge `5901486`; fix del timeout en la PR #37, merge `cc9df5b`)

Decisiones M1–M19 y su porqué en [`docs/telemetry/nightly-export-analysis.md`](../docs/telemetry/nightly-export-analysis.md); cómo reproducir los casos en [`docs/telemetry/nightly-export-review.md`](../docs/telemetry/nightly-export-review.md). Puntos técnicos permanentes:

- **Lock = estado `processing`:** `ops.job_runs` (esquema propio `ops`, sin FK con `reporting.pipeline_runs`) con `UNIQUE (job_name) WHERE status = 'processing'`; `UNIQUE (job_name, target_date) WHERE status = 'completed'` hace la idempotencia por día una garantía de base de datos. Una fila por intento. Omisión por duplicado y bloqueo **solo en el log** (`status=skipped`/`locked`), nunca como fila ni como quinto estado. Zombis: `processing` > 45 min y `pending` > 5 min se barren a `failed` (`Abandoned`) al inicio de cada ejecución; `SIGTERM` deja `failed`.
- **El CSV es backup, el pipeline no lo lee:** `data/raw/telemetry_YYYY-MM-DD.csv`, UTC `[00:00, 24:00)`, sin `user_id` ni `session_id` (retención de 90 días, plan D9), `tags` con lista blanca de 88 claves (sin `supplier_key` ni `target_user_id`; un test exige que las listas cubran exactamente las 90 del plan), escritura `.part` + `os.replace`, nunca se sobrescribe.
- **Qué semana recalcula el pipeline:** `min(lunes de target_date, última semana cerrada)`, con `--week-start`; entorno del subproceso con lista blanca, timeout de 20 min y muerte del árbol de procesos.
- **Disparador:** supercronic en el contenedor `nightly-scheduler` (`0 2 * * *` UTC), perfil `nightly` apagado por defecto, solo `DATABASE_URL`, usuario no root, `-overlapping` (el lock de la base es el único mecanismo de exclusión). Arrancarlo contra la demo es una decisión aparte; `ops.job_runs` no está migrado en la demo.
- **Arranque del Prefect efímero:** `business_performance/_bootstrap.py` fija `PREFECT_SERVER_EPHEMERAL_STARTUP_TIMEOUT_SECONDS=90` con `setdefault` (Prefect 3.9.2 trae 20 s y el arranque tarda 18–21 s en una máquina normal; el job nocturno fallaba al azar). Vale a mano, en el subproceso del job (pasa su lista blanca por el prefijo `PREFECT_`) y en el contenedor; `tests/test_ephemeral_timeout.py` lo vigila.
- **Prefect:** el cron `weekly` se retiró de `serve.py` (M5); queda `manual`. `RunTrigger.SCHEDULE` sigue en `nexova_shared` (nadie lo usa ya para disparar).
- **`data/Dockerfile`:** etapas `base`, `scheduler` y `pipeline` (la última, por defecto). El scheduler recibe `scripts` y `services` como contextos adicionales y copia solo `nightly_export.py` y los `.py` de `job_runner`.

### Cola de tareas asíncronas (DEV-55, 2026-11-20, rama `feature/async-task-queue`; F1 hecha el 2026-11-22, sin merge)

- **Decisiones:** A1–A16 en [`docs/async-tasks/analysis.md`](../docs/async-tasks/analysis.md), tomadas por el usuario el 2026-11-20. La operación que se convierte es `GET /telemetry/report` (202 + `GET /tasks/{id}`), a partir de la parada 3.
- **Paquete `services/task_queue/`:** biblioteca, como `job_runner`. Contiene la app de Celery (`celery -A task_queue.celery_app worker`) y la configuración de A7: JSON, `acks_late`, `reject_on_worker_lost`, visibilidad de 600 s, límites de 120/150 s, prefetch 1, `result_expires` de 3600 s, `task_track_started`, eventos para Flower y cola `nexova.tasks`. No importa FastAPI, `app` ni Prefect. Tests: `python -m unittest discover -s services/task_queue/tests -t services`, con el entorno de `services/api` o en la imagen.
- **Dependencias en `services/api`** (autorizadas, A14):
  - principales: `celery[redis]>=5.7,<5.8` y `redis>=6.4,<9`;
  - grupo de uv `flower`: `flower>=2.2,<2.3`, exportado a `requirements-flower.txt` (principales + `flower`, con hashes) para el target `flower` del `services/Dockerfile`.
  - **celery 5.7.0 fija `python-dateutil==2.9.0.post0`**, así que la transitiva de Pandas baja de 4.0.0 a 2.9.0.post0 en la API. Lo aceptó el usuario; es el precedente D1 de `docs/reporting/implementation-analysis.md`, que dejó Prefect fuera de la API por la misma bajada. La suite completa pasa con la 2.9 en la imagen.
  - El venv del host de `services/api` se actualizó el 2026-11-20 con `uv pip install --require-hashes -r services/api/requirements.txt`: entraron celery 5.7.0, kombu, redis, etc., y dateutil bajó a 2.9.0.post0. Nunca con `uv sync`. El Control de aplicaciones no lo bloqueó.
- **Parada 2 (reintentos, DLQ y migración):**
  - todas las tareas heredan de `task_queue.base.ReliableTask` (`task_cls`): se reintentan solo los errores transitorios de SQLAlchemy, con el backoff propio `2·2^n + U(0, 2)` s (nunca inmediato; el `full_jitter` de Celery puede dar 0 s);
  - con `max_retries=3` (4 ejecuciones), o con un error no reintentable o un límite de tiempo, va a la DLQ `ops.task_dead_letters` (`attempt = retries + 1`, `task_id` único, migración `python -m task_queue.migrate`, compatible en cualquier orden con `job_runner.migrate`);
  - si la base no responde o falta la tabla, línea `status=dead_letter_not_stored` con todos los campos;
  - el límite duro lo registra `DeadLetterRequest.on_timeout` en el proceso principal;
  - errores redactados con `job_runner.redact` (la imagen copia `job_runner/`) y relanzados como `TaskFailedError`;
  - el worker recibe `DATABASE_URL` (la demo, como la API). La demo **no** tiene `ops.task_dead_letters` ni `ops`; migrarla, solo con confirmación;
  - el `PYTHONPATH` de la imagen incluye `/app/api`, porque Celery solo añade el directorio actual mientras importa la app;
  - tests de integración con `TASK_QUEUE_TEST_DATABASE_URL` y `TASK_QUEUE_TEST_REDIS_URL` locales (worker `prefork` real, en la imagen).
- **Docker:** `services/Dockerfile` en targets `runtime`, `flower` y `api` (el último, el de por defecto); la imagen copia `task_queue/` y crea el usuario `nexova` (uid 10001). Compose añade, por defecto (sin perfil):
  - `redis`: `redis:8.10.3-alpine3.23@sha256:7958cfbb…`, usuario `redis`, contraseña en un archivo de configuración dentro del contenedor, 128 MB `noeviction`, AOF en el volumen `redis-data` y `127.0.0.1:6379`;
  - `worker`: target `api`, usuario `nexova`, lista blanca `REDIS_URL`, `DATABASE_URL` (desde la parada 2) y `TZ`, sin puertos, `init`, `stop_grace_period` de 160 s y healthcheck `inspect ping`;
  - `flower`: `127.0.0.1:5555` con `FLOWER_BASIC_AUTH`;
  - `api` depende de `redis` `healthy`.
- **`.env`:** `REDIS_PASSWORD`, `REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379/0` (Compose interpola dentro del `.env`) y `FLOWER_BASIC_AUTH`. `REDIS_URL` llega a `api` (por `env_file`), a `worker` y a `flower`; nunca a `ui`.
- **Parada 3 (la operación, el 202 y `/tasks`):**
  - **Productor:** la API solo usa `task_queue.client` y `task_queue.names`, y en `services/api/app` no aparece la palabra `celery`. `test_the_api_has_no_scheduler_inside_its_process` pasa sin modificarse.
  - **Rutas:** `GET /telemetry/report` responde 202 + `Location` y encola `task_queue.telemetry_report(start, end)`. `GET /tasks/{task_id}` está en `app/modules/tasks/`.
  - **Configuración:** `REDIS_URL` es opcional en `Settings`; sin ella, 503 `task_queue_unavailable`. Hay 404 `task_not_found` para ids ajenos, inventados o caducados.
  - **Caché y metadatos:** la caché `telemetry_report` de `ResponseCache` se retiró y la sustituye la deduplicación por usuario de 60 s en Redis. Los metadatos llevan un TTL de 7 días mientras la tarea vive y 3600 s al terminar (A10).
  - **Calentamiento:** `TaskQueueClient.from_redis_url` carga los módulos perezosos de Celery sin conectar.
  - **Pandas:** `errors.root_error` desenvuelve el `pandas.errors.DatabaseError` de `read_sql`, que tapaba el `OperationalError`.
  - **Compose:** la API monta `task_queue` y `job_runner`. Sin eso, su `--reload` cargó el `app/` nuevo contra la copia vieja de la imagen y la API del usuario quedó `unhealthy` hasta reconstruir. El worker monta además `services/telemetry` y `services/api/app` (modelo de la tabla).
  - **Contrato:** SPECS Parte J (§54–§58) y §4, §7, §41 y §48.
  - **Backoffice:** ~~`/telemetry` sigue esperando el 200 síncrono hasta la parada 4~~ (*corregido el 2026-11-22: ya encola y sondea, ver la parada 4*).
- **Parada 4 (frontend `/telemetry` y calentamiento):**
  - **Backoffice:** `services/telemetry-report.service.ts` encola (`requestTelemetryReport`, 202) y lee la tarea (`getTelemetryReportTask`). La sesión de `hooks/use-telemetry-report.ts` sondea con esperas de 1/2/3 s y un tope de 10 min, y cancela al salir. La vista muestra «En cola», «Calculando», el resultado o un error con «Reintentar». Hay errores nuevos (`queue_unavailable`, `task_failed`, `task_expired`, `polling_timeout`), con sus textos en `lib/telemetry-report-format.ts`, y normalizadores nuevos (`normalizeTaskAccepted`, `normalizeTelemetryReportTask`). Sin dependencias nuevas.
  - **API:** sin cambios en la parada 4. Se probó un calentamiento de conexiones en el lifespan y se retiró: efecto medido dentro del ruido. El calentamiento que sí se queda son las importaciones perezosas de Celery, en `TaskQueueClient.from_redis_url` (parada 3).
  - **Compose:** `redis` tiene `restart: unless-stopped`, como el worker; antes, tras reiniciar Docker, el worker volvía `unhealthy` sin broker.
  - **`next dev` y `127.0.0.1`:** bloquea sus recursos de desarrollo pedidos desde `127.0.0.1` (`allowedDevOrigins`). Para probar en el navegador hay que entrar por `localhost`.
- **Parada 5 (documentación):** arranque, parada, logs y reinicio del worker en `docs/local-development.md` §3.1; reglas de validación en `AGENTS.md` §4; guía de revisión en `docs/async-tasks/review.md`. **La demo sigue sin `ops`:** hasta migrarla (con confirmación), el worker contra la demo no guarda la DLQ.

### Plan de telemetría (diseño, ticket del 2026-11-01/02, rama `docs/telemetry-plan`; integrado en `main` con la PR #28, merge `8a23d17`, 2026-11-02)

Diseño sin código: [`docs/telemetry/telemetry-plan.md`](../docs/telemetry/telemetry-plan.md) y [`docs/telemetry/event-schemas.json`](../docs/telemetry/event-schemas.json). El BRIEFING está en `docs/proyectos-de-telemetria-plan-captura-almacenamiento-reporte.md`. Las decisiones D1–D14 son del usuario; el detalle está en el plan y no se duplica aquí.

- **Estado del código:** desde el ticket de captura (2026-11-03, rama `feature/telemetry-capture`) hay captura, y desde el ticket de almacenamiento (2026-11-04) un colector real; ver la subsección siguiente. Siguen pendientes P1 (clasificación), P2 (mínimo por activo), P5 (`X-Request-ID`) y el emisor completo de P6.
- **Esquemas:** JSON Schema draft-07. La comprobación permanente es `python scripts/validate_event_schemas.py` (librería estándar, subconjunto cerrado de palabras clave y coherencia con el plan). `ajv-cli@5.0.0` se ejecutó una vez con `npx`, sin tocar ningún `package.json`.
- **Hallazgo técnico (F0):** `PUT`/`PATCH`/`DELETE` sobre `/inventory/products{,/{id}}` dan 405 **antes** de autenticar, porque Starlette no ejecuta las dependencias del router. Además, `Allow` solo lista `GET` en la colección.

### Reporte técnico de telemetría (2026-11-05, rama `feature/telemetry-report`; integrado en `main` con la PR #31, merge `fc190f5`, 2026-11-06)

Decisiones en `docs/telemetry/report-analysis.md`; revisión en `docs/telemetry/report-review.md`; contrato en `services/api/SPECS.md` Parte H (§48). Solo lo permanente:

- **`pandas` en `services/api`** (autorizada por el ticket; entran `numpy`, `python-dateutil` y `tzdata`). `uv.lock` tiene dos `numpy`, por `requires-python >= 3.11`; la imagen usa la de Python ≥ 3.12.
- **`services/telemetry/`** no es un servicio desplegable: es una librería de la API. La imagen la copia a `/app/api/telemetry`, Compose la monta y se importa como `telemetry`. En el host, `tests/__init__.py` pone `services/` en `sys.path`.
- **`GET /telemetry/report`:** Bearer en la ruta, `ResponseCache` (espacio `telemetry_report`, 60 s, sin invalidación), clave con lo recibido. Ninguna métrica lee las dimensiones de negocio de `tags`.
- **`test_architecture.py` solo mira `app/`:** las reglas de `analysis.py` están en `tests/test_telemetry_analysis.py`.
- **Dashboard `/telemetry` en `uis/backoffice`:** sin librería de gráficos ni dependencias. La página y `/telemetry/report` no están en los enums del contrato, así que no constan en la telemetría (versión `1.0.0`). Reglas en `uis/backoffice/CLAUDE.md`.

### Almacenamiento de telemetría (ticket de almacenamiento, 2026-11-04, rama `feature/telemetry-storage`; integrado en `main` con la PR #30, merge `fed0e39`, 2026-11-05)

Decisiones en `docs/telemetry/storage-analysis.md`; revisión en `docs/telemetry/storage-review.md`; contrato en `services/api/SPECS.md` Parte H. Solo lo permanente:

- **`POST /telemetry/events`:** público, valida cada item por separado (`collector.py`) y responde `200 {received, stored, rejected}`. `TelemetryEvent` no se toca: las reglas del plan son un paso posterior.
- **Tabla `telemetry_events`:** PostgreSQL, en la misma base que el inventario, con su motor y su `get_db`. **No está en `init_db`:** solo con `python -m app.modules.telemetry.migrate`, porque el stack apunta a la demo. Sin la tabla, el colector da 500. La demo ya la tiene (2026-11-05).
- **Inmutable con `REVOKE`, no con RLS:** el rol de la API es dueño y, en Supabase, tiene `BYPASSRLS`. Un Postgres efímero necesita un rol sin superusuario para que la prueba valga.
- **`allowlists.py`:** copia de 15 eventos del JSON, comprobada por la suite. Con Pydantic, porque `test_architecture.py` prohíbe `re`; solo 15, porque los 52 chocan con el vocabulario del gestor.
- **El throttle (`EventRateLimiter`)** vive en memoria: exige `--workers 1`, como la caché.

### Captura de telemetría (ticket de captura, 2026-11-03, rama `feature/telemetry-capture`; integrado en `main` con la PR #29, merge `8461f34`, 2026-11-03)

Decisiones del usuario en `docs/telemetry/capture-analysis.md` y en el plan, §1.5; revisión en `docs/telemetry/capture-review.md`; contrato en `services/api/SPECS.md` Partes F y H; reglas del frontend en `uis/backoffice/CLAUDE.md` («Telemetría»). No se duplica aquí, solo lo permanente:

- **D1 «A ligera»:** la API calcula y el frontend emite 4 obligatorios con `track()`, desde las respuestas 201 de alta (`InboundOrderCreated`/`OutboundOrderCreated`). `direct_stock_edit_rejected` lo emite la API (P7, `StockEditReporter` vía `app.state`, una línea JSON en `nexova.telemetry`).
- **API:**
  - colector `POST /telemetry/events` (público, ≤ 64 KiB con `BodySizeLimitMiddleware.path_limits`; stub hasta el ticket de almacenamiento);
  - `app/modules/telemetry/catalog.py`, copia del JSON comprobada por la suite (la imagen no incluye `docs/`);
  - claim `sid` (P4);
  - `asset_entries.unit_cost`/`currency` (P3) con `python -m app.modules.inventory.migrate`, idempotente y solo PostgreSQL (aplicada a la demo el 2026-11-03);
  - HMAC del proveedor (P9) y variación de coste (P10);
  - configuración nueva, toda opcional: `TELEMETRY_ENDPOINT` (sin uso), `TELEMETRY_SUPPLIER_KEY`, `INVENTORY_DEFAULT_MIN_STOCK` y `TELEMETRY_COST_VARIANCE_*`.
  - **Restricciones de `test_architecture.py`** que condicionan el código: sin `re`, sin `\d` en literales, sin `round`/`quantize` (2 decimales con `format`) y solo `core/*` loguea.
- **Backoffice:**
  - `lib/telemetry.ts`: cola, 10 s / 20, 3 reintentos y beacon;
  - el transporte sigue en `lib/api-client.ts` (`keepalive`, `ignoreUnauthorized`, `beaconJson` y un oyente de fallos de transporte);
  - identidad desde los claims del JWT, sin guardar nada;
  - `NEXT_PUBLIC_TELEMETRY_ENDPOINT` (la URL completa), interpolada en `ui` con `:?`.
- **Tests de contrato a los dos lados:** comparan el código con `event-schemas.json`. El backoffice valida cada evento contra el JSON real con un validador draft-07 mínimo, sin dependencias.

### Modelo de predicción de ventas (2026-12-01/02, rama `feature/sales-forecast-model`; PR #41, merge `499ccdb`; evaluación técnica el 2026-12-06)

- **Un entorno de Python más, en la raíz:** proyecto uv virtual (`package = false`, sin `[tool.uv.workspace]`) con pandas, numpy, scikit-learn y matplotlib, y pytest en el grupo `dev`. Convive con los de `data/pipelines` (Prefect) y `services/api` sin tocar sus locks (`uv lock --check` pasa en los dos). Comandos con `uv run python -m pytest` (`pytest.exe` puede bloquearlo el Control de aplicaciones de Windows).
- **`data/forecasting/`:** código de los modelos de predicción entrenados con `data/raw` (regla `.agents/rules/monorepo-structure.md`, fila `data/`). No va en `data/process`, que es solo librería estándar, entra en la imagen `nexova-pipeline` y lo recorre un test que prohíbe leer CSV. No entra en ninguna imagen.
- **`tests/pipelines/` con dos entornos:** `conftest.py` detecta Prefect y pandas/numpy/scikit-learn con `importlib.util.find_spec` y deja fuera de la recogida (`collect_ignore`) el archivo cuyo entorno falta (`test_pipeline.py` con el de `data/pipelines`; `test_sales_forecast.py` y `test_sales_forecast_evaluation.py` con el de la raíz), con un aviso en la cabecera. Sin `__init__.py`.
- **Modelo congelado en `43647cf`:** la evaluación solo mide un `predictions.csv` con el SHA-256 congelado. Decisiones S1–S14, resultados y limitaciones en `docs/sales-forecasting/analysis.md`.
- **Evaluación técnica del ajuste (2026-12-06):** `data/forecasting/sales_forecast_evaluation.py` es lógica pura y recibe el modelo como una función que lo crea sin ajustar (no importa `scripts/`); `scripts/diagnose_sales_forecast.py` es la capa fina. Solo train. Los criterios (secciones 9 y 10 de `data/eval/evaluation_report.md`) se escribieron antes de calcular y no se tocan; lo decidido después va fechado en su sección 13.
- **Primer workflow de GitHub Actions del monorepo:** `.github/workflows/sales-forecast-tests.yml` (ubuntu, uv 0.12.21, Python 3.14.6, `uv sync --frozen`, los 112 tests con `-W error`). Acciones fijadas por SHA, `permissions: contents: read` y filtro de rutas (no cubre `scripts/` ni `data/eval/`: con esos cambios se lanza a mano por `workflow_dispatch`). Es la excepción a `infra/` para CI/CD, documentada en `.agents/rules/monorepo-structure.md`.

### Base de conocimiento de ventas: RAG (Hito 7, rama `feature/rag-knowledge-base`, en curso)

**Fuentes:** BRIEFING [`docs/training-rag/milestone-7-rag-knowledge-base.md`](../docs/training-rag/milestone-7-rag-knowledge-base.md); análisis y decisiones A–H en [`docs/rag/analysis.es.md`](../docs/rag/analysis.es.md). No se duplican aquí.

- **Módulos (decisión B revisada):** `data/process/knowledge_chunking.py` (chunking puro, librería estándar, sin E/S), `data/pipelines/knowledge_index.py` (`embed()`, lectura del corpus, colección y `setup()`) y `data/pipelines/knowledge_rag.py` (`retrieve()`, `generate_answer()`, `query()`). Ninguno se llama `rag.py`: `tests/pipelines/conftest.py` mete `data/process` y `data/pipelines` en `sys.path`. La API solo recibe los dos de `data/pipelines` (contexto `pipelines`).
- **Dependencias:** `openai>=3.66,<3.67` (proveedor de 4Geeks, compatible con OpenAI) y `qdrant-client>=1.20,<1.21` en `services/api`, añadidas con `uv add --no-sync` (autorizadas por el usuario). `qdrant-client` trae `httpx[http2]` en tiempo de ejecución: `httpx` entra en `requirements.txt`, y `tests/test_requirements_lock.py` lo admite porque lo exige el cierre de producción de `uv.lock`.
- **Qdrant:** servicio `qdrant` de Compose (`qdrant/qdrant:v1.20.3-unprivileged` por digest, uid 1000, volumen `qdrant-data`, solo `127.0.0.1:6333`, telemetría desactivada, healthcheck con el `/dev/tcp` de bash porque no hay `curl`). La API no depende de él para arrancar. Las variables del RAG llegan solo a `api` por su `env_file` (`tests/test_knowledge_architecture.py`).
- **`setup()` y la eval corren en el host** con el venv de `services/api`, con `QDRANT_URL=http://127.0.0.1:6333` en la terminal y `uv run --no-sync --env-file ../../.env`, que no sobrescribe la variable de la terminal (verificado).
- **Proveedor (verificado):** `LLM_BASE_URL` vale con y sin `/v1` (gateway LiteLLM); embeddings `…/pplx-embed-v1-0.6b` de **1024** dimensiones; generación `…/openai/gpt-6-luna`. Algunos modelos de `/v1/models` no funcionan (mimo-v2.5, glm-5.3-flash): el error llega como excepción del SDK.
- **Consulta (`knowledge_rag.py`):** `retrieve()` con `query_points` y filtro `company = nexova`; `generate_answer()` es la única llamada a `GENERATION_MODEL` (temperatura 0.1 fija, 900 tokens; el gateway no es determinista ni a 0); `query()` = `retrieve()` + `generate_answer()`, con log `nexova.knowledge` (scores y citas, sin textos). `RAG_TOP_K` = 5 y `RAG_MIN_SCORE` = 0.0 provisional (Fase 5), leídos al importar. Errores del proveedor o de Qdrant propagados; respuesta vacía o cortada = `GenerationError`.
- **Índice:** colección `nexova_knowledge`, 13 chunks, IDs `uuid5` de `source_document:chunk_index`; se vectoriza `section` + texto. La imagen de la API recibe `knowledge_index.py` y `knowledge_rag.py`, nunca `data/process`; `nexova-pipeline` no recibe ninguno (`data/.dockerignore`). `tests/pipelines/test_rag.py` corre con el venv de `services/api` (puerta `HAS_RAG_ENV`).

### Docker (#infra-40)

**Implementación (2026-10-22/25, rama `feature/docker-dev-env`; guía en [`docs/local-development.md`](../docs/local-development.md), revisión en [`docs/infra-40-review.md`](../docs/infra-40-review.md)):** decisiones técnicas permanentes, tomadas por el usuario (D1–D7 y posteriores) y pendientes de revisión por el tech lead.

- **Único modo de arranque en desarrollo:** `docker compose up` desde la raíz, con un solo `.env` (plantilla `.env.example` en la raíz) y puertos fijos: 3000 website, 3001 backoffice, 8000 API. `services/api/.env` y `uis/backoffice/.env.local` ya no se usan para arrancar. Los tests siguen en el host (`AGENTS.md` §4). El tracker queda fuera de Docker, en el 3002.
- **Comunicación por nombre de servicio:** el navegador solo habla con `localhost:3001/backend/…`; el rewrite de `uis/backoffice/next.config.ts` la reenvía a `API_INTERNAL_URL=http://api:8000` (variable solo de servidor; sin ella, `rewrites()` devuelve `[]`). Mismo origen, sin CORS para el backoffice. Con `next start`, los rewrites salen del `routes-manifest.json` de `next build`: un build de producción necesitaría la variable al construir.
- **Aislamiento de variables:** `api` recibe el `.env` entero (`env_file` obligatorio); `ui` solo `API_INTERNAL_URL`, las tres `NEXT_PUBLIC_*` (la de telemetría desde el ticket de captura) y `WATCHPACK_POLLING`, interpoladas con `${VAR:?…}` (un comando de Compose falla con un mensaje claro si falta una). Nunca `docker compose config` sin `--quiet` (imprime los secretos).
- **Imagen de la API:** `python:3.14.6-slim` y `uv` 0.12.21 (copiado de su imagen oficial); `uv pip install --system --require-hashes -r requirements.txt`. `requirements.txt` se exporta desde `services/api` con `uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt`; `tests/test_requirements_lock.py` comprueba que sigue a `uv.lock`. `nexova_shared` e `incident_analyzer` entran por `PYTHONPATH` desde el contexto adicional `packages` (instalarlos pediría `setuptools` a PyPI); una etapa intermedia borra el `__pycache__` del host, porque el `.dockerignore` de `services/` no se aplica a ese contexto. La imagen no instala el proyecto: los atajos de `[project.scripts]` no existen dentro (`python -m app.seed`, `python -m app.auth.create_admin`, `python -m app.modules.inventory.seed`).
- **Imagen de interfaces:** `node:24.20.0-alpine`; `npm ci` del backoffice (el lockfile ya trae las variantes musl de `@next/swc`, `lightningcss` y `@tailwindcss/oxide`). El website (HTML estático) lo sirve `uis/serve-website.mjs` con el módulo `http` de Node (la `busybox` de Alpine no trae `httpd`); vive fuera de `uis/website/` porque Netlify publica esa carpeta.
- **`uis/start.sh`:** en BusyBox 1.37 `wait -n` espera a todos y devuelve 0, así que se vigila con `kill -0`; cada app va en su grupo de procesos (`setsid`) y las señales van al grupo (si `next dev` muere de golpe, su `next-server` huérfano mantenía vivo el contenedor). Si una app cae, el contenedor sale con un código distinto de 0.
- **Recarga en caliente:** `next dev --webpack` con `WATCHPACK_POLLING=true` (con Turbopack, el código montado no recarga dentro del contenedor, ni con `watchOptions.pollIntervalMs`); uvicorn `--reload --reload-dir /app/api --reload-dir /packages` (`--reload-dir` sustituye al directorio por defecto; `StatReload` ya sondea). `node_modules` y `.next` del backoffice en volúmenes anónimos (los del host son de Windows).
- **Datos:** `services/api/data` del host montada en la API (usuarios, proveedores e incidencias reales de desarrollo). En producción iría a un volumen con nombre.
- **Fin de línea:** `.gitattributes` fuerza LF solo en `*.sh` y `Dockerfile` (con `core.autocrlf=true`, la copia de trabajo de Windows usa CRLF y un `start.sh` así falla en Linux).
- **Healthcheck de la API** con `urllib` (la imagen no trae curl ni wget). Con `--reload`, un `ConfigError` no termina el contenedor (el reloader sigue vivo); el healthcheck lo marca `unhealthy` y la `ui` no arranca.
- **Único proxy hacia la API: el rewrite `/backend`** (decisión del usuario, 2026-10-25, pendiente de revisión del tech lead). También para el CSV de `/incidents`: lo reenvía sin leerlo, guardarlo ni registrarlo (evidencia en `docs/infra-40-review.md`, «Decisiones»). Sin Server Actions ni Route Handlers, vigilado por `tests/production-source.test.mjs`. Regla en `uis/backoffice/CLAUDE.md`.
- **`.env.example` de las apps:** `uis/backoffice/.env.example` borrado en F7; `services/api/.env.example` se queda con una cabecera que remite al de la raíz (lo citan los mensajes de `ConfigError`).
- **Fuera de esta entrega:** el despliegue en el VPS (decisión del usuario, 2026-10-25, pendiente de confirmación del profesor).

## Skills y agentes en este repo

- `skills/data-analysis/` — limpieza pandas + referencia de métricas (heredada de la plantilla).
- `skills/_template/`, `skills/research/`, `skills/code-review/` — solo estructura de la plantilla (`.gitkeep`/`SKILL.md` de ejemplo), sin contenido propio.
- `agents/` — solo `_template/` y `tools/` de la plantilla; no hay agentes propios.
- `.agents/skills/memory-bank-sync/` — añadida el 2026-09-14 (PR #4), ver `AGENTS.md` y la propia `SKILL.md`.
- `.claude/skills/core-web-vitals/` y `.claude/skills/performance/` — skills de terceros para la auditoría de rendimiento (2026-10-27, F2 de `feature/perf-audit`):
  - **Origen:** `addyosmani/web-quality-skills` en el commit `afa8da942115f2961fdbfa80807ea0b232ff6c00`, versión 2.0 de las dos skills, licencia MIT.
  - **Instalación:** `npx skills add … --skill <nombre> -a claude-code --copy -y` (CLI `skills` 1.7.4, con `DISABLE_TELEMETRY=1`). Son copias, no enlaces simbólicos.
  - **Contenido:** solo Markdown, sin scripts.
  - **Ámbito:** solo para Claude Code; no están en `.agents/skills/`.
  - **Recordatorio:** sus referencias proponen el CLI de Lighthouse como alternativa; en este repo la regla del usuario lo excluye (se mide con el panel de DevTools).

## Cómo verificar este documento

Cada stack listado arriba se contrasta contra el `package.json` real de esa carpeta (o su ausencia, en el caso de `website`, que no tiene build step). Si un `package.json` cambia de versión, este archivo debe actualizarse en el mismo cambio (ver skill `memory-bank-sync`).
