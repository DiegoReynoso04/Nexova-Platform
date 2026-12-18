# Recepción y enrutamiento de RFPs: guía de revisión

> _English version: [review.md](./review.md)._

Para probar la Parte 1 del Hito 9 de principio a fin. Diseño en [`design.es.md`](./design.es.md); contrato con la Parte 2 en [`handoff-contract.es.md`](./handoff-contract.es.md).

## 1. Preparación

1. En el `.env` de la raíz: `DATABASE_URL`, `REDIS_URL` y las cuatro variables del modelo (`LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL`, `GENERATION_MODEL`). Son las que ya usan el inventario, la cola y el RAG: no hay ninguna nueva obligatoria.
2. `docker compose up -d --build` y `docker compose ps`: `api`, `worker`, `redis`, `qdrant` y `flower` en `healthy`, y `ui` en marcha.
3. Las tablas. En la base de la demo **ya están creadas**. En otra base:

```powershell
docker compose exec api python -m app.modules.rfp.migrate --dry-run
```

```powershell
docker compose exec api python -m app.modules.rfp.migrate
```

Con una base que no es local, el script se niega si no se añade `--allow-demo`. Es idempotente y solo crea las cuatro tablas `rfp_*`.

## 2. Recorrido en el navegador

Entra en `http://localhost:3001/rfp` (por `localhost`, no por `127.0.0.1`) y sube las tres RFP de muestra del BRIEFING, juntas. Mientras se analizan, la lista cambia sola.

| PDF | Resultado esperado | Qué mirar en el detalle |
|---|---|---|
| `nexova-request-1` (formal) | **Análisis completo**, EUR | *Talent Selection Operations* (Javier Almeida): 5 posiciones de mandos medios, shortlist en 3 semanas. *Corporate Training* (Elena Vargas): liderazgo, 40 participantes, formato trimestral. El presupuesto, como pregunta abierta |
| `nexova-request-2` (correo informal) | **Análisis completo**, USD | Solo *Customer Support* (Roberto Díaz): unos 12 agentes, 24/7. El SLA y el presupuesto, como preguntas abiertas |
| `nexova-request-3` (no es una RFP) | **Descartado** | El motivo: es un proveedor que quiere vender un software a Nexova |

El texto cambia un poco de una corrida a otra; los departamentos, los responsables, la moneda y las cifras, no.

Otros casos:

- **Un PDF sin texto** (escaneado) → «Error en el análisis», el motivo en lenguaje corriente y «queda pendiente de que el equipo técnico la vuelva a analizar». No sale como descartado.
- **Un archivo que no es PDF** → se rechaza sin subirlo.
- **Parar la API** → aviso con «Reintentar» y la última lista a la vista.
- **375 px de ancho** → sin scroll horizontal.

## 3. Por dentro

```powershell
docker compose exec worker python /scripts/rfp_tickets.py list
```

```powershell
docker compose exec worker python /scripts/rfp_tickets.py show <ticket_id>
```

```powershell
docker compose exec worker python /scripts/rfp_tickets.py reprocess <ticket_id>
```

`show` enseña los nodos de cada intento. En `nexova-request-1`, los dos workers empiezan a la vez (real, 2026-12-18):

```text
corrida 60b8aba9-…  intento 1  completed  21474 ms  llamadas al modelo: 6  departamentos: seleccion, capacitacion
  +    21 ms  convert                1814 ms  ok
  +  1836 ms  classify               2202 ms  ok
  +  4039 ms  extract_metadata       4328 ms  ok
  +  8368 ms  readability             625 ms  ok
  +  8993 ms  orchestrate            2112 ms  ok
  + 11106 ms  worker_seleccion       2629 ms  ok
  + 11107 ms  worker_capacitacion    5219 ms  ok
  + 16327 ms  synthesize             4564 ms  ok
  + 20892 ms  persist_and_handoff     581 ms  ok
```

`reprocess` solo acepta tickets en `failed`. Desde Git Bash, anteponer `MSYS_NO_PATHCONV=1`.

Por la API (`http://localhost:8000/docs`, con *Authorize*): `POST /rfp/tickets` responde 202 en menos de un segundo; sin token, 401; con otro contenido, 400 `invalid_pdf`; con otra extensión, 415.

## 4. Tests

| Qué | Comando (desde la raíz) |
|---|---|
| Agentes, grafo y corridas (sin red, modelo ni base externa) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_agents.py tests/pipelines/test_rfp_graph.py tests/pipelines/test_rfp_runner.py -W error` |
| Rutas, tablas y arquitectura | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` |
| Tarea de la cola | `services\api\.venv\Scripts\python -m unittest discover -s services/task_queue/tests -t services` |
| Interfaz | la fila de `uis/backoffice` de [`AGENTS.md`](../../AGENTS.md) §4 |

Los datos de NLTK para la legibilidad van en la imagen. En el venv del host se instalan una vez: descargar `punkt_tab.zip` de la dirección fijada en [`services/Dockerfile`](../../services/Dockerfile), comprobar el SHA-256 que está en la misma línea y extraer `punkt_tab/english/` en `services/api/.venv/nltk_data/tokenizers/`. Sin ellos, la legibilidad es `null` con su motivo.

## 5. Criterios del ticket

| Criterio | Dónde |
|---|---|
| Un solo backend; el pipeline en `data/pipelines/` | [`main.py`](../../services/api/app/main.py), [`rfp_intake/`](../../data/pipelines/rfp_intake/); lo vigila `test_rfp_architecture.py` |
| Ticket, metadatos y aspectos clave en PostgreSQL | [`models.py`](../../services/api/app/modules/rfp/models.py), [`store.py`](../../data/pipelines/rfp_intake/store.py) |
| PDF en `data/raw/`, subido desde la interfaz | [`files.py`](../../services/api/app/modules/rfp/files.py), [`upload-form.tsx`](../../uis/backoffice/components/rfp/upload-form.tsx) |
| El estado refleja la realidad | §4 del diseño |
| Subida asíncrona y estado consultable | [`router.py`](../../services/api/app/modules/rfp/router.py), [`task_queue/rfp.py`](../../services/task_queue/rfp.py) |
| Rechaza lo que no es RFP sin parar a los demás | [`classify.py`](../../data/pipelines/rfp_intake/classify.py) y el §2 de esta guía |
| Metadatos y legibilidad por documento | [`metadata.py`](../../data/pipelines/rfp_intake/metadata.py), [`readability_metrics.py`](../../data/pipelines/rfp_intake/readability_metrics.py) |
| Orchestrator-worker-synthesizer en un grafo propio | [`graph.py`](../../data/pipelines/rfp_intake/graph.py) |
| Handoff con `ticket_id` y el análisis | [`handoff-contract.es.md`](./handoff-contract.es.md) |
| Aspectos clave y contacto por departamento | [`rfp-ticket-view.tsx`](../../uis/backoffice/components/rfp/rfp-ticket-view.tsx) |
| Tests del clasificador y de los workers | [`test_rfp_agents.py`](../../tests/pipelines/test_rfp_agents.py), [`test_rfp_graph.py`](../../tests/pipelines/test_rfp_graph.py) |
| Departamentos y formato del BRIEFING | [`vocabulary.py`](../../packages/shared/nexova_shared/rfp/vocabulary.py) |

## 6. Lo no verificado

- Un 429 real del proveedor: la espera de 60 s está probada con dobles.
- Un PDF real muy largo o escaneado. El caso sin texto se probó con un PDF vacío.
- El worker en un host Linux: allí corre con el uid 10001, que necesita permiso de escritura en `data/raw/rfp/`. En Windows y macOS, Docker Desktop lo resuelve.

## 7. Datos que deja una prueba

Cada subida crea filas en la base de `DATABASE_URL` (la demo) y dos archivos en `data/raw/rfp/`. Las pruebas de esta rama dejaron allí 13 tickets: no se borraron porque el encargo prohíbe borrar datos en esa base.
