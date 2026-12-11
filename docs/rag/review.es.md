# Guía de revisión del Hito 7 (RAG y base de conocimiento)

> _English version: [review.md](./review.md)._

Guía para que un revisor compruebe el hito paso a paso, con comandos. Diseño en [`rag-design.es.md`](./rag-design.es.md); decisiones con fecha en [`analysis.es.md`](./analysis.es.md) (§7: lo hecho y medido en cada fase).

Los comandos son de PowerShell en Windows, desde la raíz del repositorio salvo que se diga otra cosa. En Linux o macOS, `.venv/bin/python` en lugar de `.venv\Scripts\python`.

## 0. Antes de empezar

- **Docker** con la plataforma (`docs/local-development.md`).
- **`.env` de la raíz** con las variables del RAG (nombres en `.env.example`, sin valores): `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL`, `GENERATION_MODEL` y `QDRANT_URL=http://qdrant:6333`. `RAG_TOP_K` y `RAG_MIN_SCORE` son opcionales (5 y 0.25 por defecto). **No imprimas el `.env`.**
- **El venv de `services/api`** (`services/api/README.md`): es el único con `openai` y `qdrant-client`. Nunca `uv sync`.
- **La base de la demo no se toca:** nada de este hito escribe en Supabase. Qdrant es local (volumen `qdrant-data`).

## 1. Arranque

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

**Esperado:** `api`, `redis`, `worker`, `flower` y `qdrant` en `healthy` y `ui` en marcha. Qdrant solo escucha en `127.0.0.1:6333`.

**Aislamiento** (presente/ausente, sin valores): las variables del RAG están en `api` y en ningún otro servicio. Lo fija `services/api/tests/test_knowledge_architecture.py`, y se puede mirar a mano:

```powershell
foreach ($s in "api","ui","worker","flower","qdrant") { $n = docker compose exec -T $s sh -c 'env | cut -d= -f1' ; "$s : " + (($n | Select-String -Pattern '^(LLM_|EMBEDDING_MODEL|GENERATION_MODEL|QDRANT_URL|RAG_)') -join ',') }
```

**Esperado:** solo la línea de `api` lista variables.

## 2. Indexación: `setup()` dos veces

Desde `services/api`:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
```

**Esperado, las dos veces:** «Colección nexova_knowledge recreada … (coseno, dimensión 1024)», `service-lines: 3`, `pricing-model: 3`, `hiring-process-sla: 3`, `objection-handling: 4` y «Total: 13 chunks». La `QDRANT_URL` de la terminal gana a la del `.env` (que apunta al nombre de servicio de Docker).

Para ver los puntos y su payload: el dashboard de Qdrant en `http://127.0.0.1:6333/dashboard` → `nexova_knowledge` (13 puntos, con `company`, `source_document`, `section`, `language`, `chunk_index` y `text`).

## 3. Tests

| Qué | Comando | Esperado |
|---|---|---|
| Chunking (`data/process`) | `python -m unittest discover -s data/process/tests -t data/process` | `OK` (43 tests) |
| RAG sin red, Qdrant ni LLM | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rag.py` | `74 passed` |
| API (unittest) | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` | `OK` (781 tests) |
| API (pytest, desde `services/api`) | `uv run --no-sync python -m pytest` | `984 passed` |
| Pipelines (si tienes su venv) | `data\pipelines\.venv\Scripts\python -m unittest discover -s data/pipelines/tests -t data/pipelines` | `OK (skipped=5)` (91 tests) |
| Backoffice (desde `uis/backoffice`) | `npx next typegen`, `npx tsc --noEmit`, `npm run lint`, `npm run build`, los tests de Node 24 de `AGENTS.md` §4 y `npm run test:jest` | Sin errores; `/knowledge` en el build; `pass 701`; `288 passed` |

Las cifras son las de la última ejecución registrada en `memory-bank/progress.md`; si cambian, el revisor debe ver por qué en `analysis.es.md` §7.

**Qué mirar en los tests:**

- `tests/pipelines/test_rag.py`: `retrieve()` descarta lo que no llega a `min_score` y puede devolver menos de `k` o nada; `query()` es `retrieve()` + `generate_answer()` y devuelve exactamente la salida del modelo; sin chunks también se llama al modelo; una respuesta vacía es un error; el log lleva fuentes y scores pero no textos; `embed()` falla si los dos modelos coinciden; el umbral calibrado separa los grupos registrados.
- `services/api/tests/test_knowledge_api.py`: 200 con solo `answer`, 401 sin token (y antes que un body inválido), 422, un 503 por tipo de fallo sin detalles internos, el router sin lógica de recuperación y nada de `app/` importando `openai` ni `qdrant_client`.

## 4. Eval de recuperación

Desde `services/api`, con la colección indexada:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py retrieval
```

**Esperado:** Recall@3 del 100 % con y sin umbral (sale con 1 si con umbral baja del 80 %) y `data/eval/rag/recall_report.json` y `retrieval_scores.json` sin diff (`git diff --stat data/eval`). Tarda unos dos minutos: el gateway limita a unas 40 llamadas seguidas y el script espera y reintenta. El informe y la justificación del umbral están en [`data/eval/rag/evaluation_report.es.md`](../../data/eval/rag/evaluation_report.es.md). La eval de comportamiento (`behaviour`) hace 24 generaciones por ronda; no hace falta repetirla para revisar.

## 5. Consulta desde la terminal

Desde `services/api`:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_rag.py "¿cuánto cuesta un programa de formación de 8 semanas?" "¿qué pasa si la terna no me convence?" "¿podéis bajar la tarifa del 22 % al 15 %?" "¿cuál es la capital de Australia?"
```

**Qué comprobar:**

- **8 semanas:** 6.200 USD para grupos de hasta 15 personas, y `pricing-model › Modelo de Tarifas › Formación corporativa` en «Fuentes:».
- **Terna:** una ronda adicional de búsqueda sin costo, condicionada al feedback específico, citando `objection-handling`.
- **22 % → 15 %:** no se compromete ningún descuento; requiere la aprobación de Marcos Ibáñez.
- **Fuera de dominio:** «La base de conocimiento no tiene información suficiente…» y «Fuentes: ninguna».
- **El log** (`nexova.knowledge`) muestra cuántos chunks llegaron y el score y la cita de cada uno, sin el texto de la pregunta ni el de los chunks.

La redacción cambia entre ejecuciones (la generación no es determinista); las cifras y las fuentes, no.

## 6. Endpoint en `/docs`

1. `http://localhost:8000/docs` → registrar un usuario de prueba (`POST /users`) o usar uno local → *Authorize*.
2. `POST /knowledge/query` con `{"question": "¿cuánto cuesta un programa de formación de 8 semanas?"}` → **200** con `{"answer": "…"}` y ninguna otra clave.
3. Sin *Authorize* → **401**.
4. `{}` o `{"question": "   "}` → **422**.
5. Qdrant parado, y arrancado justo después:

   ```powershell
   docker compose stop qdrant
   # En /docs, la misma pregunta → 503 knowledge_unavailable, en español y sin detalles
   docker compose start qdrant
   docker compose ps
   ```

   Mientras Qdrant está parado, `GET /health` sigue en 200. El 503 tarda unos 8 s: la resolución DNS de Docker de un servicio parado falla a los 4 s y la API no reintenta.

El contrato completo (los cinco códigos del 503, `Retry-After` en el 429 del proveedor y `Cache-Control: no-store`) está en `services/api/SPECS.md` Parte K.

## 7. Interfaz `/knowledge`

Entrando por `http://localhost:3001` (no por `127.0.0.1`: `next dev` bloquea sus recursos).

1. **Sin sesión:** `/knowledge` lleva a `/login`.
2. **Con sesión:** enlace «Base de conocimiento» en la cabecera, marcado en esa página.
3. **Vacío:** «Preguntar» deshabilitado.
4. **Pregunta real:** spinner, «Buscando en la base de conocimiento y redactando la respuesta…» y un contador de segundos; «Cancelar» visible. Después, la respuesta en texto plano, con los saltos de línea y «Fuentes:».
5. **Fuera de dominio:** «La base de conocimiento no tiene información suficiente…» y «Fuentes: ninguna», como respuesta (no como error).
6. **Más de 500 caracteres:** contador en rojo («acorta la pregunta») y botón deshabilitado; no sale ninguna petición.
7. **Cancelar:** pulsado durante la espera, vuelve al estado inicial y la respuesta tardía no aparece.
8. **Qdrant parado** (y arrancado justo después): «El asistente no está disponible» como error, con «Reintentar».
9. **Sesión caducada:** borrar o estropear el token (`nexova.backoffice.access_token` en `localStorage`) y preguntar → `/login`.
10. **375 px:** sin scroll horizontal.

## 8. Criterios del ticket

| Criterio («Lo que evaluaremos») | Dónde se comprueba |
|---|---|
| `setup`, `embed`, `retrieve` y `query` existen, separados, con una responsabilidad cada uno | `data/pipelines/knowledge_index.py` (`embed`, `setup`) y `data/pipelines/knowledge_rag.py` (`retrieve`, `query`); el chunking aparte en `data/process/knowledge_chunking.py` |
| Generación factorizada; `query()` = `retrieve()` + `generate_answer()` | `knowledge_rag.py` (`generate_answer`, `query`); `test_query_is_retrieve_then_generate_and_returns_exactly_the_model_output` |
| Los documentos fuente viven en `docs/company-knowledge-base/` y `setup()` los indexa | `SOURCE_DOCUMENTS` y `read_corpus` en `knowledge_index.py`; paso 2 |
| El chunking respeta unidades semánticas | `knowledge_chunking.py` y `data/process/tests/test_knowledge_chunking.py`; `rag-design.es.md` §2 |
| Cada chunk guarda `source_document` y `section` | `payload` en `knowledge_index.py`; paso 2 (dashboard) |
| `embed()` usa un modelo dedicado, distinto del de generación | `llm_settings` y `embed` en `knowledge_index.py`; `test_embed_fails_before_calling_the_provider_when_both_models_are_equal` |
| `retrieve()` aplica un umbral y no fuerza `k` resultados | `retrieve` en `knowledge_rag.py`; `test_retrieve_drops_scores_below_min_score_and_returns_dicts`, `test_retrieve_can_return_fewer_than_k_or_none` |
| La respuesta la genera un modelo con el contexto, no es la salida cruda de Qdrant | `generate_answer`; `test_query_never_returns_raw_chunk_text` |
| El endpoint reutiliza `data/pipelines/` sin duplicarlo | `services/api/app/modules/knowledge/router.py` y `service.py` (solo `query()`); tests de arquitectura de `test_knowledge_api.py` |
| La interfaz permite preguntar y muestra la respuesta | `uis/backoffice/components/knowledge/knowledge-query-view.tsx`; paso 7 |
| Tests unitarios de `retrieve()` y `query()` con mocks, que pasan | `tests/pipelines/test_rag.py`; paso 3 |
| Prompt con la voz y la audiencia del BRIEFING, solo con el contexto | `SYSTEM_PROMPT` en `knowledge_rag.py`; `rag-design.es.md` §5 |
| Sin nada por encima de `min_score`, «no hay información suficiente» sin inventar | Regla 7 del prompt y `NO_CONTEXT`; `test_with_empty_context_the_model_is_still_called_in_no_information_mode`; paso 5 (fuera de dominio) |
| `data/eval/test-queries.json` con ≥ 8 preguntas que cubren todos los documentos | 13 preguntas, los cuatro documentos |
| Recall@3 ≥ 80 % | 100 %; paso 4 |
| Valores de la empresa iguales a los del BRIEFING | El corpus versionado; las cifras de las respuestas se comprueban contra los chunks (faithfulness, `evaluation_report.es.md` §4) |
| `docs/rag/rag-design.md` explica el proceso, el chunking y los embeddings con decisiones justificadas | [`rag-design.md`](./rag-design.md) / [`rag-design.es.md`](./rag-design.es.md) |

## 9. Lo no verificado

- La generación no es determinista: las respuestas de los pasos 5 a 7 cambian de redacción entre ejecuciones.
- Quién opera el gateway de `LLM_BASE_URL` (el BRIEFING pide modelos de 4Geeks; se usan los IDs que dio el usuario).
- Carga concurrente real, otros modelos de embeddings y un corpus mayor.
- El tema oscuro de `/knowledge`: el backoffice no tiene ninguno.
- Más detalle en [`rag-design.es.md`](./rag-design.es.md) §7 y en [`data/eval/rag/evaluation_report.es.md`](../../data/eval/rag/evaluation_report.es.md) §6.

## 10. Limpieza

- Los usuarios de prueba creados en `/docs` o en el navegador quedan en la TinyDB local de la API, no en Supabase. Este hito no añade una forma de borrarlos.
- Si paraste Qdrant, comprueba que vuelve a estar `healthy` (`docker compose ps`). La colección sobrevive en el volumen `qdrant-data`; `setup()` la recrea cuando haga falta.
