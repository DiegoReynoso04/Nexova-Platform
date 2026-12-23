# Generación y evaluación de respuestas a RFP: guía de revisión

> _English version: [response-review.md](./response-review.md)._

Para probar la Parte 2 del Hito 9 de principio a fin. Diseño en [`response-design.es.md`](./response-design.es.md). La Parte 1 tiene su propia guía: [`review.es.md`](./review.es.md).

## 1. Preparación

1. El `.env` de la Parte 1. `QDRANT_URL` es opcional: sin ella, los borradores se escriben sin la base de conocimiento.
2. `docker compose up -d --build` y `docker compose ps`: `api`, `worker`, `redis`, `qdrant` y `flower` en `healthy`, y `ui` en marcha. El worker no recarga solo: tras cambiar el pipeline, `docker compose restart worker`.
3. Las tablas, las columnas nuevas y los estados. En la base de la demo **ya están**. En otra:

```powershell
docker compose exec api python -m app.modules.rfp.migrate --dry-run
```

```powershell
docker compose exec api python -m app.modules.rfp.migrate
```

## 2. Recorrido en el navegador

En `http://localhost:3001/rfp` (por `localhost`), sube las dos primeras RFP de muestra del BRIEFING. La lista cambia sola: «Analizando» → «Análisis completo» → «Generando borradores» → «En evaluación» → «Evaluación completa». En las pruebas, menos de un minuto cada una.

| PDF | Qué mirar en el detalle |
|---|---|
| `nexova-request-1` (EUR) | Dos borradores. *Selección*: 5 posiciones, shortlist en 3 semanas como hito distinto del cierre, cierre no inferior a 15 días hábiles. *Formación*: 40 participantes, trimestral. Garantía de 90 días en los dos y **ningún importe**: las tarifas de la base de conocimiento están en USD |
| `nexova-request-2` (USD) | Un borrador de *soporte*: unos 12 agentes, 24/7, SLA de respuesta de 24 horas, garantía de 90 días y la tarifa por agente de la base de conocimiento |

El texto y el número de iteraciones cambian de una corrida a otra. Las reglas, la moneda y las cifras, no.

**Tickets anteriores a la Parte 2.** Siguen en «Análisis completo» y solo entran con el script:

```powershell
docker compose exec worker python /scripts/rfp_tickets.py respond <ticket_id>
```

**Una revisión humana.** Con una sola iteración, cualquier fallo la provoca:

```powershell
docker compose exec worker python /scripts/rfp_tickets.py respond <ticket_id> --inline --max-iterations 1
```

Si pasa a la primera, no la habrá. Para forzarla hay que endurecer una regla **solo en ese proceso**; así se hizo en esta rama, con el umbral de legibilidad en 95:

```powershell
docker compose exec worker python -c "import sys; sys.path.insert(0, '/scripts'); from uuid import UUID; from rfp_response import readability_check; readability_check.MIN_SCORE = 95.0; from rfp_response.runner import Responder; from rfp_response.store import ResponseStore; from task_queue.database import get_engine; import rfp_tickets; s = ResponseStore(get_engine()); rfp_tickets.respond(s, UUID('<ticket_id>'), responder=Responder(s))"
```

En el detalle, el aviso «Borrador provisional: necesita revisión humana» y el motivo van encima del texto.

## 3. Por dentro

```powershell
docker compose exec worker python /scripts/rfp_tickets.py show <ticket_id>
```

Una sección que agota el límite (real, 2026-12-23, ticket `17cc614e`). Los tres evaluadores empiezan a la vez:

```text
rfp_response  corrida 9151b03c-…  intento 1  completed  28246 ms  llamadas al modelo: 6  departamentos: soporte
  +    32 ms  load_handoff              598 ms  ok
  +   631 ms  assign                      0 ms  ok
  +   631 ms  section_soporte         26573 ms  ok
  +   632 ms  retrieve_policies        2178 ms  ok  soporte, extractos: 3
  +  2811 ms  generate_soporte         5714 ms  ok  soporte, iteración 1
  +  8525 ms  compliance                  2 ms  ok  soporte, iteración 1, pasa
  +  8528 ms  readability               733 ms  ok  soporte, iteración 1, no pasa
  +  8528 ms  relevance                1346 ms  ok  soporte, iteración 1, pasa
  +  9875 ms  merge_evaluation          617 ms  ok  soporte, iteración 1, no pasa, sección generating
  …
  + 26558 ms  merge_evaluation          646 ms  ok  soporte, iteración 3, no pasa, sección needs_human_review
  + 27205 ms  synthesize_p3            1041 ms  ok
```

Por la API, `GET /rfp/tickets/{ticket_id}/iterations` devuelve cada borrador con su evaluación.

## 4. Tests

| Qué | Comando (desde la raíz) |
|---|---|
| Evaluadores, generadores, ciclo y corridas (sin red, modelo ni base externa) | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rfp_evaluators.py tests/pipelines/test_rfp_generators.py tests/pipelines/test_rfp_response_graph.py tests/pipelines/test_rfp_response_runner.py -W error` |
| Rutas, tablas, migración y arquitectura | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` |
| Tareas de la cola | `services\api\.venv\Scripts\python -m unittest discover -s services/task_queue/tests -t services` |
| Vocabulario y transiciones | `python -m unittest discover -s packages/shared/tests -t packages/shared` |
| Interfaz | la fila de `uis/backoffice` de [`AGENTS.md`](../../AGENTS.md) §4 |

## 5. Criterios del ticket

| Criterio | Dónde |
|---|---|
| Un generador por departamento | [`generators/`](../../data/pipelines/rfp_response/generators/) |
| Consume el handoff; no vuelve a leer el PDF | [`handoff.py`](../../data/pipelines/rfp_response/handoff.py); lo vigila `test_rfp_architecture.py` |
| Evaluadores en paralelo, sin bloquear a otros departamentos | [`section_graph.py`](../../data/pipelines/rfp_response/section_graph.py), [`graph.py`](../../data/pipelines/rfp_response/graph.py) |
| Ciclo con límite y paso a revisión humana | `MAX_ITERATIONS` en [`vocabulary.py`](../../packages/shared/nexova_shared/rfp/vocabulary.py), [`section_graph.py`](../../data/pipelines/rfp_response/section_graph.py) |
| El ticket refleja el progreso | [`store.py`](../../data/pipelines/rfp_response/store.py), [`rfp-format.ts`](../../uis/backoffice/lib/rfp-format.ts) |
| `EvaluationResult` | [`evaluation.py`](../../services/api/app/modules/rfp/evaluation.py) |
| Borradores y evaluaciones en PostgreSQL, un solo API | [`models.py`](../../services/api/app/modules/rfp/models.py), [`router.py`](../../services/api/app/modules/rfp/router.py) |
| Pruebas de éxito, fallo genérico y fallo de cumplimiento | [`test_rfp_evaluators.py`](../../tests/pipelines/test_rfp_evaluators.py), [`test_rfp_response_graph.py`](../../tests/pipelines/test_rfp_response_graph.py) |
| Lineamientos del BRIEFING | [`compliance.py`](../../data/pipelines/rfp_response/compliance.py) |

## 6. Lo no verificado

- Un 429 o un timeout reales del proveedor a mitad de un ciclo: los reintentos y la reanudación están probados con dobles.
- Una RFP real con los tres departamentos a la vez: con dobles, sí; las de muestra activan dos como máximo.
- La regla de nombres de clientes con una lista real, que hoy está vacía.

## 7. Datos que deja una prueba

Cada subida crea filas en la base de `DATABASE_URL` (la demo) y dos archivos en `data/raw/rfp/`. Esta rama dejó cuatro tickets nuevos y respondió a otros siete que ya existían. No se borró nada.
