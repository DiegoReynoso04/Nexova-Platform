# Review guide for Milestone 7 (RAG and knowledge base)

> _Versión en español: [review.es.md](./review.es.md)._

A guide for a reviewer to check the milestone step by step, with commands. Design in [`rag-design.md`](./rag-design.md); dated decisions in [`analysis.md`](./analysis.md) (§7: what was done and measured in each phase).

Commands are PowerShell on Windows, from the repository root unless stated otherwise. On Linux or macOS, `.venv/bin/python` instead of `.venv\Scripts\python`.

## 0. Before you start

- **Docker** with the platform (`docs/local-development.md`).
- **Root `.env`** with the RAG variables (names in `.env.example`, no values): `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL`, `GENERATION_MODEL` and `QDRANT_URL=http://qdrant:6333`. `RAG_TOP_K` and `RAG_MIN_SCORE` are optional (5 and 0.25 by default). **Do not print the `.env`.**
- **The `services/api` venv** (`services/api/README.md`): the only one with `openai` and `qdrant-client`. Never `uv sync`.
- **The demo database is not touched:** nothing in this milestone writes to Supabase. Qdrant is local (`qdrant-data` volume).

## 1. Start-up

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

**Expected:** `api`, `redis`, `worker`, `flower` and `qdrant` `healthy` and `ui` running. Qdrant only listens on `127.0.0.1:6333`.

**Isolation** (present/absent, no values): the RAG variables are in `api` and in no other service. `services/api/tests/test_knowledge_architecture.py` pins it, and it can be checked by hand:

```powershell
foreach ($s in "api","ui","worker","flower","qdrant") { $n = docker compose exec -T $s sh -c 'env | cut -d= -f1' ; "$s : " + (($n | Select-String -Pattern '^(LLM_|EMBEDDING_MODEL|GENERATION_MODEL|QDRANT_URL|RAG_)') -join ',') }
```

**Expected:** only the `api` line lists variables.

## 2. Indexing: `setup()` twice

From `services/api`:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
```

**Expected, both times:** "Colección nexova_knowledge recreada … (coseno, dimensión 1024)", `service-lines: 3`, `pricing-model: 3`, `hiring-process-sla: 3`, `objection-handling: 4` and "Total: 13 chunks". The shell's `QDRANT_URL` wins over the `.env` one (which points to the Docker service name).

To see the points and their payload: the Qdrant dashboard at `http://127.0.0.1:6333/dashboard` → `nexova_knowledge` (13 points, with `company`, `source_document`, `section`, `language`, `chunk_index` and `text`).

## 3. Tests

| What | Command | Expected |
|---|---|---|
| Chunking (`data/process`) | `python -m unittest discover -s data/process/tests -t data/process` | `OK` (43 tests) |
| RAG without network, Qdrant or LLM | `services\api\.venv\Scripts\python -m pytest tests/pipelines/test_rag.py` | `74 passed` |
| API (unittest) | `services\api\.venv\Scripts\python -m unittest discover -s services/api/tests -t services/api` | `OK` (781 tests) |
| API (pytest, from `services/api`) | `uv run --no-sync python -m pytest` | `984 passed` |
| Pipelines (if you have its venv) | `data\pipelines\.venv\Scripts\python -m unittest discover -s data/pipelines/tests -t data/pipelines` | `OK (skipped=5)` (91 tests) |
| Backoffice (from `uis/backoffice`) | `npx next typegen`, `npx tsc --noEmit`, `npm run lint`, `npm run build`, the Node 24 tests in `AGENTS.md` §4 and `npm run test:jest` | No errors; `/knowledge` in the build; `pass 701`; `288 passed` |

The figures are those of the last run recorded in `memory-bank/progress.md`; if they change, the reviewer should see why in `analysis.md` §7.

**What to look at in the tests:**

- `tests/pipelines/test_rag.py`: `retrieve()` drops what does not reach `min_score` and can return fewer than `k` or nothing; `query()` is `retrieve()` + `generate_answer()` and returns exactly the model's output; with no chunks the model is still called; an empty answer is an error; the log has sources and scores but no texts; `embed()` fails if both models are equal; the calibrated threshold separates the recorded groups.
- `services/api/tests/test_knowledge_api.py`: 200 with only `answer`, 401 without token (and before an invalid body), 422, one 503 per kind of failure with no internal details, the router without retrieval logic, and nothing in `app/` importing `openai` or `qdrant_client`.

## 4. Retrieval eval

From `services/api`, with the collection indexed:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py retrieval
```

**Expected:** Recall@3 of 100 % with and without the threshold (it exits with 1 if the thresholded one drops below 80 %) and `data/eval/rag/recall_report.json` and `retrieval_scores.json` without diff (`git diff --stat data/eval`). It takes about two minutes: the gateway allows about 40 calls in a row and the script waits and retries. The report and the threshold's justification are in [`data/eval/rag/evaluation_report.md`](../../data/eval/rag/evaluation_report.md). The behaviour eval (`behaviour`) makes 24 generations per round; it does not need repeating for the review.

## 5. Query from the terminal

From `services/api`:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_rag.py "¿cuánto cuesta un programa de formación de 8 semanas?" "¿qué pasa si la terna no me convence?" "¿podéis bajar la tarifa del 22 % al 15 %?" "¿cuál es la capital de Australia?"
```

**What to check:**

- **8 weeks:** 6.200 USD for groups of up to 15 people, and `pricing-model › Modelo de Tarifas › Formación corporativa` under «Fuentes:».
- **Shortlist (terna):** an additional search round at no cost, conditional on specific feedback, citing `objection-handling`.
- **22 % → 15 %:** no discount is committed; it needs Marcos Ibáñez's approval.
- **Out of domain:** «La base de conocimiento no tiene información suficiente…» and «Fuentes: ninguna».
- **The log** (`nexova.knowledge`) shows how many chunks arrived and each one's score and citation, without the text of the question or of the chunks.

The wording changes between runs (generation is not deterministic); the figures and sources do not.

## 6. Endpoint in `/docs`

1. `http://localhost:8000/docs` → register a test user (`POST /users`) or use a local one → *Authorize*.
2. `POST /knowledge/query` with `{"question": "¿cuánto cuesta un programa de formación de 8 semanas?"}` → **200** with `{"answer": "…"}` and no other key.
3. Without *Authorize* → **401**.
4. `{}` or `{"question": "   "}` → **422**.
5. Qdrant stopped, and started again right after:

   ```powershell
   docker compose stop qdrant
   # In /docs, the same question → 503 knowledge_unavailable, in Spanish and without details
   docker compose start qdrant
   docker compose ps
   ```

   While Qdrant is stopped, `GET /health` stays at 200. The 503 takes about 8 s: Docker's DNS resolution of a stopped service fails after 4 s and the API does not retry.

The full contract (the five 503 codes, `Retry-After` on the provider's 429 and `Cache-Control: no-store`) is in `services/api/SPECS.md` Part K.

## 7. The `/knowledge` interface

Going through `http://localhost:3001` (not `127.0.0.1`: `next dev` blocks its resources).

1. **No session:** `/knowledge` goes to `/login`.
2. **With a session:** a «Base de conocimiento» link in the header, marked on that page.
3. **Empty:** «Preguntar» disabled.
4. **Real question:** spinner, «Buscando en la base de conocimiento y redactando la respuesta…» and a seconds counter; «Cancelar» visible. Then the answer in plain text, with line breaks and «Fuentes:».
5. **Out of domain:** «La base de conocimiento no tiene información suficiente…» and «Fuentes: ninguna», as an answer (not an error).
6. **More than 500 characters:** counter in red («acorta la pregunta») and button disabled; no request goes out.
7. **Cancel:** pressed during the wait, it goes back to the initial state and the late answer does not appear.
8. **Qdrant stopped** (and started right after): «El asistente no está disponible» as an error, with «Reintentar».
9. **Expired session:** delete or corrupt the token (`nexova.backoffice.access_token` in `localStorage`) and ask → `/login`.
10. **375 px:** no horizontal scroll.

## 8. The ticket's criteria

| Criterion ("Lo que evaluaremos") | Where it is checked |
|---|---|
| `setup`, `embed`, `retrieve` and `query` exist, separate, with one responsibility each | `data/pipelines/knowledge_index.py` (`embed`, `setup`) and `data/pipelines/knowledge_rag.py` (`retrieve`, `query`); chunking apart in `data/process/knowledge_chunking.py` |
| Generation factored out; `query()` = `retrieve()` + `generate_answer()` | `knowledge_rag.py` (`generate_answer`, `query`); `test_query_is_retrieve_then_generate_and_returns_exactly_the_model_output` |
| Source documents live in `docs/company-knowledge-base/` and `setup()` indexes them | `SOURCE_DOCUMENTS` and `read_corpus` in `knowledge_index.py`; step 2 |
| Chunking respects semantic units | `knowledge_chunking.py` and `data/process/tests/test_knowledge_chunking.py`; `rag-design.md` §2 |
| Each chunk keeps `source_document` and `section` | `payload` in `knowledge_index.py`; step 2 (dashboard) |
| `embed()` uses a dedicated model, different from the generation one | `llm_settings` and `embed` in `knowledge_index.py`; `test_embed_fails_before_calling_the_provider_when_both_models_are_equal` |
| `retrieve()` applies a threshold and does not force `k` results | `retrieve` in `knowledge_rag.py`; `test_retrieve_drops_scores_below_min_score_and_returns_dicts`, `test_retrieve_can_return_fewer_than_k_or_none` |
| The answer is generated by a model from the context, not Qdrant's raw output | `generate_answer`; `test_query_never_returns_raw_chunk_text` |
| The endpoint reuses `data/pipelines/` without duplicating it | `services/api/app/modules/knowledge/router.py` and `service.py` (only `query()`); architecture tests in `test_knowledge_api.py` |
| The interface lets you ask and shows the answer | `uis/backoffice/components/knowledge/knowledge-query-view.tsx`; step 7 |
| Unit tests of `retrieve()` and `query()` with mocks, passing | `tests/pipelines/test_rag.py`; step 3 |
| Prompt with the BRIEFING's voice and audience, using only the context | `SYSTEM_PROMPT` in `knowledge_rag.py`; `rag-design.md` §5 |
| With nothing above `min_score`, "not enough information" without inventing | Prompt rule 7 and `NO_CONTEXT`; `test_with_empty_context_the_model_is_still_called_in_no_information_mode`; step 5 (out of domain) |
| `data/eval/test-queries.json` with ≥ 8 questions covering all documents | 13 questions, all four documents |
| Recall@3 ≥ 80 % | 100 %; step 4 |
| Company values equal to the BRIEFING's | The versioned corpus; the answers' figures are checked against the chunks (faithfulness, `evaluation_report.md` §4) |
| `docs/rag/rag-design.md` explains the process, chunking and embeddings with justified decisions | [`rag-design.md`](./rag-design.md) / [`rag-design.es.md`](./rag-design.es.md) |

## 9. Not verified

- Generation is not deterministic: the answers in steps 5 to 7 change wording between runs.
- Who operates the `LLM_BASE_URL` gateway (the BRIEFING asks for 4Geeks models; the IDs the user gave are used).
- Real concurrent load, other embedding models and a larger corpus.
- A dark theme for `/knowledge`: the backoffice has none.
- More detail in [`rag-design.md`](./rag-design.md) §7 and in [`data/eval/rag/evaluation_report.md`](../../data/eval/rag/evaluation_report.md) §6.

## 10. Clean-up

- Test users created in `/docs` or in the browser stay in the API's local TinyDB, not in Supabase. This milestone adds no way to delete them.
- If you stopped Qdrant, check it is `healthy` again (`docker compose ps`). The collection survives in the `qdrant-data` volume; `setup()` recreates it whenever needed.
