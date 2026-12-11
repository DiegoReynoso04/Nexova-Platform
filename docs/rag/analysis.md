# Milestone 7 — RAG and knowledge base: analysis (Phase 0)

> _Versión en español: [analysis.es.md](./analysis.es.md)._

Branch `feature/rag-knowledge-base`, created from `main` at `b14fce5` (the merge of PR #42). This document is Phase 0: what has been checked in the code and in the sources, what is still assumed, how decisions A–H of the assignment are applied and what the risks are. There is no code yet. Later phases extend it when a decision changes (§7).

## 1. Sources read

| Source | What it gives |
|---|---|
| [`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md) (the milestone BRIEFING, versioned on this branch) | Audience (Marcos Ibáñez's SDRs and account managers), salesperson voice, the four source documents, the `nexova_knowledge` collection, the payload, the KPIs (Recall@3 ≥ 80 %, faithfulness, discounts) and the business constraints |
| `contexts/hito7/milestone-7-ticket.md` (local, git-ignored; not copied or linked) | Phases, signatures of `setup`/`embed`/`retrieve`/`query`/`generate_answer`, the "What we will evaluate" criteria and the delivery format |
| `AGENTS.md`, `memory-bank/{projectbrief,techContext,progress}.md`, `.agents/rules/*.md`, the `memory-bank-sync` skill | Pre-commit flow, folder convention, the no-invented-data rule |
| `services/README.md`, `uis/README.md`, `docs/README.md`, `data/process/README.es.md`, `data/eval/README.es.md` | What goes in each folder |
| `services/api/{main.py,pyproject.toml,SPECS.md,TESTING.md}`, `services/api/tests/{__init__,test_architecture,test_reporting_architecture,test_requirements_lock}.py` | How routers are registered, the rules the architecture tests enforce and how `business_performance/trigger.py` reaches the API |
| `docker-compose.yml`, `services/Dockerfile`, `services/.dockerignore`, `data/Dockerfile`, `data/.dockerignore`, `.env.example` | Build contexts, variable allowlists and mounts |
| `tests/pipelines/conftest.py` | How the folder is split between environments and which paths it puts on `sys.path` |
| `uis/backoffice/CLAUDE.md` | The backoffice's authorised scope, layers, errors and Docker |
| The syllabus repository (`4GeeksAcademy/ai-engineering-syllabus`, `content/contexts/00-general-contexts/nexova/`, commit `48e21bb4c45a4101abb09cff8e6e0ad941c87847`, read-only with `gh api`) | Existence, size and real structure of the four source documents (copied in Phase 1) |

## 2. Verified versus assumed

| Statement | Status | Evidence |
|---|---|---|
| The four `.es.md` documents of BRIEFING §2 exist in the syllabus | **Verified** | `gh api …/contents/content/contexts/00-general-contexts/nexova`: `nexova-service-lines.es.md` (977 B), `nexova-pricing-model.es.md` (1145 B), `nexova-hiring-process-sla.es.md` (933 B), `nexova-objection-handling.es.md` (1279 B), plus their `.en.md` versions, which the BRIEFING does not ask for |
| Last commit touching the syllabus folder | **Verified** | `48e21bb4c45a4101abb09cff8e6e0ad941c87847` (2026-08-11). Phase 1 pins the SHA again when copying |
| Two `rag.py` would collide in `tests/pipelines` | **Verified** | `conftest.py:32-35` puts `packages/shared`, `data/process` and `data/pipelines` at `sys.path[0]`, in that order: an `import rag` would always resolve the one in `data/pipelines`. Hence `knowledge_chunking.py`, `knowledge_index.py` and `knowledge_rag.py` (decision B) |
| The API gets every variable in `.env`; `ui`, `worker` and `flower` get only an allowlist | **Verified** | `docker-compose.yml`: `api` uses `env_file: .env`; `ui`, `worker` and `flower` use an explicit `environment:`. A new `.env` variable reaches `api` and no other service without touching Compose |
| The API tests pin **exactly** what reaches the image and Compose from `data/` | **Verified** | `test_reporting_architecture.py:94-109`: exact equality with the list of `COPY --from=pipelines` lines and with the set of `./data/` lines of the `api` service. Adding the RAG modules means changing those two tests on purpose (§4, C) |
| Only `core/errors.py`, `core/timing.py` and `core/telemetry.py` in `app/` may log | **Verified** | `test_architecture.py:112-120` (`test_only_core_errors_and_timing_modules_log`) |
| `app/` may not contain `print`, `round`, `re`, `csv`, the literal `"@"` or literals with `\d` | **Verified** | `test_architecture.py:28-29, 68-98` |
| Every subpackage of `app/` is listed in `[tool.setuptools] packages` | **Verified** | `services/api/pyproject.toml`; `app.modules.knowledge` has to be added |
| The API tests see `data/pipelines` on the host | **Verified** | `services/api/tests/__init__.py:8-11`; `data/process` is not needed: the API does not import `knowledge_chunking` (§4, C) |
| `qdrant-client` and `openai` have wheels for Python 3.14 | **Verified** | `uv pip compile --python-version 3.14 --only-binary :all:` for `x86_64-manylinux_2_28` and `x86_64-pc-windows-msvc`: 26 packages resolved from wheels only (`qdrant-client==1.20.0`, `openai==3.66.0`, `grpcio==1.86.0`, `numpy==2.5.5`, `jiter==0.19.0`…). Without the constraints of `services/api`: the final versions come from `uv add` in Phase 1 |
| The 4Geeks provider is OpenAI-compatible | **Verified (provider checks)** | `openai` SDK 3.66 against `LLM_BASE_URL`: `embeddings.create` and `chat.completions.create` respond. The gateway (LiteLLM) serves the routes with and without `/v1`, and both forms of `base_url` work with the SDK: `.env` stays as it is, without `/v1` |
| IDs of the embedding and generation models | **Verified (provider checks)** | `EMBEDDING_MODEL=madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` and `GENERATION_MODEL=madrid-spain/openrouter/openai/gpt-6-luna`, given by the user and different from each other (only these two `.env` values were printed). Real chat with `GENERATION_MODEL`: answers in 559 ms from the host and in 568 ms from the `api` container (one measurement each) |
| Vector dimension | **Verified: 1024** | Real embeddings call with `EMBEDDING_MODEL`, from the host (with and without `/v1`) and from the `api` container: 1024. The code does not hard-code it: `setup()` takes it again from a real `embed()` call (assignment, Phase 2.4) |
| Some models on the gateway's list do not work | **Verified** | They appear in `/v1/models` but fail: `madrid-spain/openrouter/xiaomi/mimo-v2.5` (404 "no longer available on OpenRouter" without `/v1`, 429 "deployments in cooldown" with `/v1`) and `glm-5.3-flash` (400 "Invalid model name" in the user's test, 403 in mine with the SDK). During these checks `.env` had mimo as `GENERATION_MODEL` and chat failed with those codes until the user changed it to gpt-6-luna |
| An LLM error arrives as an exception, never as an empty answer | **Verified in the SDK; the 503 is implemented in Phase 6** | With a retired or invalid model the SDK raises `NotFoundError`, `RateLimitError` or `PermissionDeniedError`, all subclasses of `openai.APIError`. `generate_answer()` and `query()` do not catch it: they propagate it, and `POST /knowledge/query` answers 503, never 200 with an empty `answer`. A model reply with no text will also be treated as a failure (Phase 3) |
| `uv run --env-file` does not override a variable already set in the shell | **Verified (Phase 1)** | With a test file in the scratchpad (never `.env`), in Bash and in PowerShell: the shell variable wins and the ones only in the file are added. The §5 command works as is |
| The Qdrant image ships neither `curl` nor `wget` | **Verified (Phase 1)** | `qdrant/qdrant:v1.20.3-unprivileged`: no `curl`, `wget` or `nc`, has `bash`, uid 1000 and `/qdrant/storage` owned by that user. The healthcheck sends `GET /readyz` with bash's `/dev/tcp` and fails (exit 1) against a closed port and against a 404 path |
| The whole stack starts with Qdrant | **Verified (Phase 1)** | `docker compose up -d --build` exits 0 (after the user reactivated the Supabase project, which had made the inventory lifespan fail with "tenant/user not found"): `api`, `redis`, `worker`, `flower` and `qdrant` `healthy` and `ui` running. `/health` → `{"status":"ok"}` through `api:8000` from `ui` and through `localhost:3001/backend`. The API reaches `qdrant:6333/readyz` (200) |
| The RAG variables do not reach `ui`, `worker`, `flower` or `qdrant` | **Verified (Phase 1)** | `docker inspect`, names only (present/absent): all seven absent in the four. `ui` only has `API_INTERNAL_URL`, the three `NEXT_PUBLIC_*` and `WATCHPACK_POLLING` |
| The RAG variables reach `api` | **Verified (provider checks)** | After `docker compose up -d --force-recreate api` (`healthy`), by name only: `LLM_BASE_URL`, `LLM_API_KEY`, `EMBEDDING_MODEL` and `GENERATION_MODEL` present in `api` and absent in `ui`, `worker`, `flower` and `qdrant`. `QDRANT_URL`, `RAG_TOP_K` and `RAG_MIN_SCORE` are not in `.env` yet (absent in all five): the API will need `QDRANT_URL=http://qdrant:6333` from Phase 6 and `RAG_MIN_SCORE` comes from the Phase 5 calibration. Real embeddings and chat also from inside `api` |
| The one-off error of the first `unittest` run (712 tests, 1 error) | **Explained: environment, unrelated to the branch** | No trace was saved. A module that fails to import counts 1 error and loses its tests: 760 − 49 + 1 = 712, and the only module with 49 is `tests.test_telemetry_analysis`, the first to load `pandas`. The `Microsoft-Windows-CodeIntegrity/Operational` log has at 22:05:31 a block (3077/3033) of `pandas\_libs\writers.cp314-win_amd64.pyd`, which was in the venv before this branch. Three more runs: 760 OK, no errors. Same pattern as the one-off SQLAlchemy blocks and the DEV-55 intermittent error recorded in `progress.md` |
| `protobuf` (new transitive of `qdrant-client`) and App Control | **Environment risk, seen once** | The same log shows at 22:02:36 a block of `google\_upb\_message.pyd`, on its first load after installing it. Afterwards it loads the `upb` implementation in 3 out of 3 attempts on the host and in the image (Linux, no App Control). If it happens again in a test or in `setup()` from the host, run it again or use the ephemeral container of `services/api/TESTING.md` §14 |

## 3. The real corpus (the Phase 2 chunking result is in §3.1)

The four documents are **very short** (0.9 to 1.3 KB) and **only have the `#` title heading**: there is no `##`. The semantic structure is in other Markdown and text markers:

| Document | Real semantic units |
|---|---|
| `service-lines` | An opening sentence, a numbered list of three service lines (each item shaped "Name: body") and a closing sentence common to all three |
| `pricing-model` | Three blocks with a label ending in ":" ("Headhunting ejecutivo:", "Outsourcing de soporte al cliente:", "Formación corporativa:") followed by a list of conditions |
| `hiring-process-sla` | A list of turnaround times per profile type, introduced by a line ending in ":", the paragraph saying **those** times are averages, the paragraph on escalation at 4 weeks and the paragraph on the geographic exclusion |
| `objection-handling` | Four pairs of a quoted objection + "Respuesta…" |

Consequences for the assignment:

- **"`section` = heading path" is not enough:** with a single `#`, every chunk of a document would get the same `section`. Proposal for Phase 2: the path starts at the `#` and continues with the unit's **literal title** (the label before ":", the name of the numbered item or the quoted objection). Example: `Modelo de Tarifas > Headhunting ejecutivo`. For an untitled paragraph (the SLA's escalation and geographic exclusion), the paragraph's first literal words, cut at a word boundary. Never an invented title.
- **"At least 3 chunks per document" and "merge short sections" pull in opposite directions** with documents of about 1000 characters. The units above give an expected count of 3 + 3 + 3 + 4 = 13 chunks: the opening and closing of `service-lines` are merged into their neighbouring item (*Phase 2: into each item; §7*), and in the SLA the list of times stays with the "these times are averages" paragraph, because that is the rule with its exception.
- **Rules that cannot be separated from their conditions:** the 22 % together with the 30/30/40 billing and the 6-month guarantee (same `pricing-model` block); the SLA times together with their average nature; each objection together with its answer and its condition (specific feedback, 2 years of relationship, approval by Marcos Ibáñez or Finance).
- **Recall@3 over 13 chunks** is an easy test: 3 out of 13 is 23 % of the corpus. The eval report will say so instead of presenting the figure without context, and the `min_score` threshold is calibrated with out-of-domain questions (Phase 5).

### 3.1 Chunking result (Phase 2)

`data/process/knowledge_chunking.py` applies the rules above generically (by the block's shape, not by the document's name) and gives **13 chunks**: 3 + 3 + 3 + 4, at least 3 per document. `setup()` indexes them twice with the same count (§7).

| `source_document` | `chunk_index` | Literal title (after "`#` title › ") | What it keeps together |
|---|---|---|---|
| `service-lines` | 0 | Headhunting ejecutivo y de mandos medios | The lead-in sentence, the item and the closing ("se contrata de forma independiente") |
| `service-lines` | 1 | Outsourcing de equipos de soporte al cliente | Same, with the 5-agent minimum |
| `service-lines` | 2 | Formación corporativa en habilidades blandas y liderazgo | Same, with the 4, 8 or 12-week programmes |
| `pricing-model` | 0 | Headhunting ejecutivo | The 22 %, the 30/30/40 billing and the 6-month replacement guarantee |
| `pricing-model` | 1 | Outsourcing de soporte al cliente | The per-agent fee, the minimum contract with its penalty and what it includes |
| `pricing-model` | 2 | Formación corporativa | The three programmes and the custom quote for more than 15 people |
| `hiring-process-sla` | 0 | Tiempos de entrega comprometidos por tipo de búsqueda | The lead-in line, the three turnaround times and the paragraph "Estos tiempos son promedios… salvo que el contrato lo especifique" |
| `hiring-process-sla` | 1 | Si a las 4 semanas de una búsqueda ejecutiva no hay al menos un candidato calificado presentado | The escalation to Javier Almeida and the notice to the client |
| `hiring-process-sla` | 2 | Nexova no garantiza tiempos de entrega para búsquedas con requisitos de ubicación geográfica muy restrictivos | The exclusion and its example |
| `objection-handling` | 0 | 22% me parece caro comparado con otras firmas | The answer and the condition (no discount without Marcos Ibáñez's approval) |
| `objection-handling` | 1 | ¿Puedo pagar todo al final, cuando el candidato empiece a trabajar? | The answer, the 2 years of relationship and Finance's approval |
| `objection-handling` | 2 | ¿Qué pasa si no estoy conforme con la terna presentada? | The extra round and the specific-feedback condition |
| `objection-handling` | 3 | ¿Trabajan con empresas de mi mismo sector que sean competencia directa? | The conflict-of-interest rule and transparency |

- **What gets embedded** is `section` + a blank line + the text: the title path gives the topic ("Modelo de Tarifas › Formación corporativa") to a text that sometimes does not name it. The payload stores the literal text, without the path.
- **Checked by** `data/process/tests/test_knowledge_chunking.py` (counts, literal titles, no line lost or rewritten, every rule with its condition, and purity: standard library only, no I/O) and `tests/pipelines/test_rag.py` (payload, IDs, dimension and `setup()` idempotence with test doubles). Four of the five chunking mutants fail; the fifth showed the "labelled" block type was redundant with the paragraph one, and it was removed.

## 4. How decisions A–H are applied

**A. Dependencies in `services/api`.** `uv add qdrant-client openai` from `services/api` (never pip). Risk: the `dev` group pins `httpx>=0.28,<0.29`, and the free resolution above picks `httpx==0.29.0`. If `uv add` cannot find an `openai` compatible with `httpx<0.29`, I stop and ask before touching the range. **Result (Phase 1):** `uv add --no-sync` resolved `openai` 3.66.0 and `qdrant-client` 1.20.0 (15 new packages) with `httpx` 0.28.1 and no conflict; the ranges are bounded to the minor (`>=3.66,<3.67` and `>=1.20,<1.21`). Then: `uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt`, and `requirements-flower.txt` too (`tests/test_requirements_lock.py` requires it to contain `requirements.txt`).

**B. Three modules (decision revised by the user on 2026-12-09).**
- `data/process/knowledge_chunking.py`: pure chunking only (Markdown text → chunks with `section`), standard library and no I/O, as `data/process/README.es.md` requires ("standard library only", "no I/O here"). Its tests use `unittest` in `data/process/tests/`.
- `data/pipelines/knowledge_index.py`: `embed()`, reading `docs/company-knowledge-base/`, the collection and `setup()`, using `knowledge_chunking`.
- `data/pipelines/knowledge_rag.py`: `retrieve()`, `generate_answer()` and `query()`.

None is called `rag.py` (the `conftest.py` collision) and there is no exception to the `data/process` rule. So that the API does not need `knowledge_chunking` (C), `knowledge_index.py` imports it inside the function that splits the documents: `embed()`, the only thing a query uses, does not load it. The two `data/pipelines` modules are excluded from the `nexova-pipeline` image in `data/.dockerignore`, because it lacks their SDKs and they never run there. The exclusion comes with each file.

*First version (Phase 0, replaced):* `knowledge_index.py` in `data/process`, with the SDKs imported inside the functions as a documented exception to the standard-library rule.

**C. The modules in the API image, like `trigger.py`.** The API only receives files from `data/pipelines`, through the existing `pipelines` additional context: there is no new `process` context.
- **`COPY`:** `COPY --from=pipelines knowledge_index.py knowledge_rag.py /pipelines/`. `/pipelines` is already on `PYTHONPATH` and the `monorepo-packages` stage already removes `__pycache__`.
- **Development:** bind mounts of the two files over `/pipelines/`; `--reload-dir /pipelines` already exists.
- **Architecture tests:** `test_image_copies_only_the_trigger_from_the_pipeline` and `test_compose_mounts_only_the_trigger_in_the_api` are extended to accept **exactly** those new lines, so they still stop any other file of `data/` from getting in.
- **When:** a `COPY` of a file that does not exist breaks the build. So these lines and the extension of the two tests come with the files: `knowledge_index.py` in Phase 2 and `knowledge_rag.py` in Phase 3. Phase 1 adds no `data/` line (§7).
- **Host:** `services/api/tests/__init__.py` already puts `data/pipelines` on `sys.path`; `data/process` is not needed.

**D. Qdrant in Compose.**
- **Image:** `qdrant/qdrant` pinned by version **and digest**, like Redis, with the same minor as the client that `uv add` resolves (1.20 today). With more than one minor of difference, the client warns about incompatibility.
- **Data:** named volume `qdrant-data`.
- **Ports:** only `127.0.0.1:6333:6333` (REST). gRPC (6334) is not published.
- **Healthcheck:** against `/readyz`. If the image has no HTTP client (to verify), it is done with whatever the image ships.
- **Variables:** `QDRANT_URL` and the LLM ones reach `api` through its `env_file` and never `ui`, `worker` or `flower`, whose allowlists do not change. Checked as present/absent, without printing values.
- **Start-up:** the API does **not** depend on Qdrant (no `depends_on`). With Qdrant stopped, the rest of the API keeps serving and `/knowledge/query` answers 503. This is the "Qdrant stopped" case of Phase 7.

**E. New variables in `.env.example`**, commented and without real values:
- `LLM_BASE_URL` and `LLM_API_KEY`: names chosen here, as the user asked.
- `EMBEDDING_MODEL` and `GENERATION_MODEL`.
- `QDRANT_URL=http://qdrant:6333`: the service name on the Docker network.
- `RAG_TOP_K`: 5 by default, the ticket's `k`.
- `RAG_MIN_SCORE`: its default comes from the Phase 5 calibration.

**F. Idempotent `setup()`.** The collection is recreated and the IDs are deterministic: `uuid5(<fixed project namespace>, f"{source_document}:{chunk_index}")`. Recreating guarantees that no points from an earlier chunking remain. Deterministic IDs guarantee that two runs give the same points. Phase 2 shows it with two runs and the same count.

**G. `POST /knowledge/query`.**
- **Module:** `app/modules/knowledge/` (`router.py` and `schemas.py`), registered in `main.py` with `dependencies=authenticated`, like the rest.
- **The router only calls `query()`:** the function reaches it through `app.state.knowledge_query`, like `app.state.task_queue`, so the tests replace it without network.
- **The 503 is logged in `core/errors.py`** (a `log_knowledge_failure` helper, like `log_storage_failure`): the `test_architecture.py` rule does not allow logging from the router.
- **Chunks and scores are logged** by `knowledge_rag.py`, outside `app/`.
- Response with `Cache-Control: no-store`.

**H. UI in `uis/backoffice` → `/knowledge`.**
- **Layers:** `app/knowledge/page.tsx` (Server Component) → `components/knowledge/…` (`'use client'`) → `hooks/use-knowledge-query.ts` → `services/knowledge.service.ts` → `lib/api-client.ts`, with `unknown` only in `services/normalizers.ts`.
- **Backoffice scope:** `uis/backoffice/CLAUDE.md` limited the backoffice to "six pieces, and only these six". Phase 7 adds the seventh, citing the Milestone 7 BRIEFING as the authorisation (done: §7).
- **Telemetry:** `/knowledge` is not in the telemetry contract's enums, so it does not emit `page_viewed` (same criterion as `/reporting`).

## 5. Where `setup()` and the eval run

On the **host**, with the `services/api` venv, which will have `qdrant-client` and `openai`. Qdrant is reached at `127.0.0.1:6333`, the port Compose publishes. The corpus lives in `docs/`, which is not in the API image, and the API only queries, it never indexes.

The root `.env` says `QDRANT_URL=http://qdrant:6333`, which does not resolve from the host. The planned form, from `services/api`, loads `.env` into the process without reading or printing it and only overrides the Qdrant URL:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py
```

This is **to be verified** in Phase 1 (§2): if `--env-file` overrides the shell variable, the script will take the Qdrant URL as an argument and the final command will go into `rag-design` and the review guide.

## 6. Risks

| Risk | Mitigation |
|---|---|
| ~~The model IDs are missing~~ | Solved in the provider checks (§2) |
| The gateway retires a model that is still on its list (already happened with mimo-v2.5) | The error propagates and the API answers 503 with its usual message; the fix is to change `GENERATION_MODEL` in `.env` and recreate `api`. Phase 5 compares gpt-6-luna with deepseek-v4-flash as an alternative |
| The provider does not respond or rate-limits | `setup()` makes one call per chunk (about 13) and the eval about 20. Timeout and few retries in the client, a clear error (no traceback) and a stop if it fails, as the assignment asks |
| The `openai`/`qdrant-client` versions clash with the `services/api` ranges (`httpx<0.29`) | Stop and ask before moving a range |
| Tiny corpus: ≥ 3 chunks versus merging short sections | Units of §3; the real count goes in the `rag-design` table |
| No subheadings: ambiguous `section` | Path with the literal title of each unit (§3) |
| Faithfulness with number formats ("6.200 USD", "22%" versus "22 %") | The heuristic check normalises separators and spaces before comparing, and documents it |
| SLA nuance: "not a strict contractual guarantee, **unless the contract explicitly says so**" versus BRIEFING §6 ("the only contractual guarantee is the 6-month replacement") | **Approved by the user (2026-12-09):** times are always presented as averages and, if the prospect asks for a contractual time, the assistant hands over to a human |
| Calibrating `min_score` with little data (≈ 10 hits and ≥ 5 out-of-domain) | All scores are saved and the report states the gap between the two groups, not only the threshold |
| Recall@3 is undemanding with 13 chunks | Reported together with Recall@1 and the rank of each hit |
| Logging the chunks floods the log or exposes data | `source_document`, `section`, `chunk_index` and `score` are logged, not the full text. The corpus has no personal data |
| The Qdrant image has no HTTP client for the healthcheck | Verified in Phase 1 |
| Windows App Control blocks a binary in the venv (it already happened with `data/pipelines`) | Use `python -m …` and, if it blocks `grpcio` or `numpy`, stop and report |
| The model's answer exposes literal chunks | The prompt asks for a salesperson's answer, not quotes. The `query()` test checks it returns the model's output and not the chunks' text |

## 7. Change log of this analysis

- **2026-12-09 (Phase 0):** first version. The user confirms the endpoint is OpenAI-compatible and lets me choose the names `LLM_BASE_URL`/`LLM_API_KEY`. The model IDs are pending.
- **2026-12-09 (Phase 0 review, user):** decision B becomes three modules (a pure `knowledge_chunking.py` in `data/process`, and `knowledge_index.py` and `knowledge_rag.py` in `data/pipelines`). No exception to the `data/process` rule and no `process` context in Docker (C). The SLA nuance is approved as proposed.
- **2026-12-09 (Phase 1):**
  - Corpus copied unedited (same blob SHAs as the syllabus).
  - Qdrant 1.20.3 `-unprivileged` in Compose, with anonymous telemetry disabled (`QDRANT__TELEMETRY_DISABLED`).
  - `openai` and `qdrant-client` in `services/api`, and variables in `.env.example`.
  - **The `data/` lines of the image and Compose (C) are postponed** to the phase that creates each module, because a `COPY` of a missing file breaks the build. Instead, Phase 1 adds `tests/test_knowledge_architecture.py`, which pins exactly what is new: Qdrant's image and digest with the client's minor, only `127.0.0.1:6333`, no `env_file` in `qdrant`, the API without `depends_on: qdrant`, the RAG variables kept out of `ui`/`worker`/`flower` and declared without values in `.env.example`.
  - **`tests/test_requirements_lock.py` changes:** `qdrant-client` needs `httpx[http2]` at runtime, so `httpx`, from the `dev` group, rightly enters `requirements.txt`. The test allows a `dev`-group package only if the production dependency closure of `uv.lock` requires it (that closure matches `requirements.txt` exactly). `pytest` and `pytest-cov` stay forbidden.
- **2026-12-09 (provider checks, separate commit):** with the IDs the user gave, a real embedding (dimension 1024), a real chat with gpt-6-luna, `base_url` valid with and without `/v1`, models on the list that do not work (mimo-v2.5 and glm-5.3-flash) and the LLM variables present only in `api`. The check that `embed()` fails if `EMBEDDING_MODEL` and `GENERATION_MODEL` are equal comes with `embed()` in Phase 2, with its test. At the user's request, Phase 5 will repeat the behaviour checks with `madrid-spain/openrouter/deepseek/deepseek-v4-flash` as a second generation model (without changing `.env`) and compare results and latency.

- **2026-12-09 (Phase 2, indexing):**
  - **Change to §3:** the lead-in sentence and the closing of `service-lines` do not join only their neighbouring item but **each** item. The closing ("each line is contracted independently") is about all three lines: joined only to the third, a question about contracting headhunting alone would not retrieve it. The expected count does not change (13).
  - `knowledge_chunking.py` is also kept out of the `nexova-pipeline` image (`data/.dockerignore` excludes `pipelines/knowledge_*.py` and `process/knowledge_*.py`): no flow uses it. Verified by building the image: no `knowledge_*` file.
  - The IDs are `uuid5(uuid5(NAMESPACE_URL, "nexova-platform/nexova_knowledge"), "<source_document>:<chunk_index>")`, as §4 F sets.
  - **The API gets only `knowledge_index.py`** (C): `COPY --from=pipelines knowledge_index.py /pipelines/` and its bind mount; the two exact-set tests accept exactly those lines. `knowledge_rag.py` comes in Phase 3. Inside `api`: `embed()` gives 1024 and `knowledge_chunking` cannot be imported.
  - `setup()` computes every embedding before touching Qdrant: if the provider fails, the previous collection stays intact.
  - `tests/pipelines/test_rag.py` starts here (indexing) with the `HAS_RAG_ENV` gate in `conftest.py` and its row in `AGENTS.md`. Phase 4 extends it with the query.

- **2026-12-10 (Phase 3, query):**
  - `data/pipelines/knowledge_rag.py` with `retrieve()`, `generate_answer()` and `query()`, and the §4 C line `COPY --from=pipelines knowledge_index.py knowledge_rag.py /pipelines/` (plus its bind mount); the two exact-set tests accept exactly that.
  - **Temperature 0.1, fixed.** Measured with "¿cuánto tarda una búsqueda?", three calls with the same context: 3 different answers at 0.1 and also 3 at 0.0, so the gateway is not deterministic even at 0. All six say the times are averages and only use figures from the context. A low temperature reduces the variation but does not remove it: fidelity rests on the prompt rules and the Phase 5 checks.
  - **Citations:** the label is `source_document › section`. A unit title longer than 12 words is shortened in the citation to its first 8 + "…", which today only affects the two untitled SLA paragraphs; the objections (10–11 words) stay whole because they are the literal question. The payload does not change.
  - **Plain text:** the first test returned Markdown bold; the prompt asks for plain text (the Phase 7 UI shows it as is).
  - **Provisional `RAG_MIN_SCORE` = 0.0** until Phase 5. In the manual test, the out-of-domain question had a top score of 0.1291 and the in-domain ones a best chunk between 0.4688 and 0.6675.
  - **Server log:** `nexova.knowledge` logger with its own handler (like `core/timing.py`), outside `app/`: number of chunks and, per chunk, score and citation. Neither the question's text nor the chunks'.

- **2026-12-10 (Phase 3, per-case figures rule, at the user's request):** in the temperature test, several answers to "¿cuánto tarda una búsqueda?" merged the SLA's per-profile times with the "6 a 8 semanas" of `service-lines` ("an executive or managerial search takes 6 to 8 weeks"). The prompt now carries rule 2: "Si el CONTEXTO da cifras distintas para casos distintos (por ejemplo, plazos por tipo de perfil y un rango general de una línea de servicio), di a qué caso corresponde cada cifra y no combines cifras de fragmentos distintos en una sola" (if the context gives different figures for different cases, say which case each figure belongs to and never combine figures from different fragments into one). The other rules become 3–9. With the rule, three calls: all three give 8, 6 and 5 weeks on average per profile and attribute the 6-to-8-week range to the service line; one attributes it to "an executive search" instead of "executive and middle management", with the right figure. All three say the times are averages.

- **2026-12-11 (Phase 4, tests):** the 12 cases in the Phase 4 list were already covered by the tests written in Phases 2 and 3 (`tests/pipelines/test_rag.py`, "43 passed"), so Phase 4 adds none: nothing is duplicated. Case → test:

| Function | Phase 4 case | Test that covers it |
|---|---|---|
| `retrieve()` | excludes results below `min_score` | `test_retrieve_drops_scores_below_min_score_and_returns_dicts` |
| `retrieve()` | returns fewer than `k` | `test_retrieve_can_return_fewer_than_k_or_none` |
| `retrieve()` | returns `[]` if none passes | `test_retrieve_can_return_fewer_than_k_or_none` |
| `retrieve()` | returns dicts with `source_document` and `section` | `test_retrieve_drops_scores_below_min_score_and_returns_dicts` (`dict` type) and `test_retrieve_embeds_once_and_asks_qdrant_for_k_with_the_threshold` (keys) |
| `retrieve()` | calls `embed` exactly once | `test_retrieve_embeds_once_and_asks_qdrant_for_k_with_the_threshold` |
| `generate_answer()` | uses `GENERATION_MODEL` and never `EMBEDDING_MODEL` | `test_generate_answer_uses_the_generation_model_with_low_fixed_temperature` |
| `generate_answer()` | the prompt includes the chunks' text and the business rules | `test_the_prompt_carries_the_chunk_text_its_citation_and_the_business_rules` |
| `query()` | returns exactly the model's output | `test_query_is_retrieve_then_generate_and_returns_exactly_the_model_output` |
| `query()` | never raw chunk text | `test_query_never_returns_raw_chunk_text` |
| `query()` | with an empty `retrieve()` it calls the model in "no information" mode | `test_query_with_nothing_retrieved_still_asks_the_model` (and `test_with_empty_context_the_model_is_still_called_in_no_information_mode` for `generate_answer()`) |
| `query()` | calls `retrieve` exactly once | `test_query_is_retrieve_then_generate_and_returns_exactly_the_model_output` |
| `embed()` | fails if both models are the same | `test_embed_fails_before_calling_the_provider_when_both_models_are_equal` (and `test_llm_settings_rejects_the_same_model_for_embeddings_and_generation`) |

  - "Never `EMBEDDING_MODEL`" is checked through the call's `model` (`!= EMBEDDING_MODEL`) and because that test's client double only has `chat.completions`: a call to `embeddings` would fail.
  - **Environment gate** (`HAS_RAG_ENV` in `conftest.py` and its docstring) and **the RAG row in `AGENTS.md` §4**: done in Phase 2. Checked now that each file in `tests/pipelines` is collected only with its environment: `services/api` venv → "43 tests collected" (`test_rag.py`), `data/pipelines` venv → "12 tests collected" (`test_pipeline.py`), root environment with `uv run` → "112 tests collected" (`test_sales_forecast*.py`); each time the header names the files it does not collect and why. Run: "43 passed", "12 passed" and "112 passed". `test_rag.py` named by hand with the `data/pipelines` venv fails to import (`ModuleNotFoundError: qdrant_client`), like the others.

- **2026-12-11 (Phase 5, eval and threshold):** full report in [`data/eval/rag/evaluation_report.md`](../../data/eval/rag/evaluation_report.md); commands in `data/eval/README.md`.
  - **Where the eval lives:** `data/pipelines/knowledge_eval.py`, not `scripts/`. It runs with the same environment and command as `knowledge_index.py` (`services/api` venv, `uv run --env-file`), imports `knowledge_rag` without touching `sys.path`, and is already kept out of both images: `data/.dockerignore` excludes `pipelines/knowledge_*.py` from `nexova-pipeline`, and the API only copies two named files. Subcommands `retrieval` (embeddings and Qdrant only), `behaviour` (real `query()`) and `compare`.
  - **Questions:** 13 in-domain ones in `data/eval/test-queries.json` (four documents, five real objections and "¿Cuánto tarda una búsqueda?"). Besides the four fields of the brief, two optional ones: `useful_secondary` (the pricing chunk in the discount question and the location exclusion in the timing one) and `must_mention` ("aprobación", "promedio"). At the user's request, 5 near-domain questions whose answer is not in the corpus, plus 6 out-of-domain ones (`data/eval/rag/calibration-queries.json`).
  - **Recall@3:** 100 % (13/13) without and with the threshold; Recall@1 92.3 %. No chunking iteration was needed.
  - **`RAG_MIN_SCORE` = 0.25**, in the code (`DEFAULT_MIN_SCORE`) and in the `.env.example` comment. It is the midpoint between the highest chunk of the out-of-domain questions (0.1886) and the lowest useful in-domain chunk (0.3129, the location exclusion, fifth for "¿Cuánto tarda una búsqueda?"). With it, the 6 out-of-domain questions reach the model with no context and no secondary is lost. The near-domain questions are not separated by score (up to 0.6196): 3 of 5 reach the model with context, and their answer depends on the prompt. `test_the_calibrated_threshold_separates_the_recorded_groups` guards it.
  - **Behaviour** (24 questions per model, two rounds): gpt-6-luna 24/24 and 24/24; deepseek-v4-flash 20/24 and 17/24. DeepSeek gave 6 empty answers out of 48, intermittently (a separate diagnosis gave `stop` three times), invented a "volume discount" and denied payroll management without support. **gpt-6-luna stays.** DeepSeek was passed only for the run, with `$env:GENERATION_MODEL`; the `.env` hash did not change.
  - **Risk for Phase 6:** 5 retrievals of 60.7–60.9 s out of 96 queries (the rest, median 0.30 s). That fits the embedding client's 30 s timeout plus one retry (`max_retries` = 2). The endpoint may take a minute to answer successfully; decided in Phase 6.
  - **Heuristic faithfulness:** figures with a unit (%, USD, weeks, months, years, days) or bare numbers, compared with the retrieved chunks. "Fuentes:" is excluded and repeating a figure from the question is allowed. Claims without figures were checked by reading the answers.
  - **Tests:** `test_rag.py` goes from 43 to 65 ("65 passed", `-W error`): 22 for the eval, and two query tests adjusted to the new threshold (the default, and a log score below 0.25). 5 of 5 mutants of `knowledge_eval.py` fail.

- **2026-12-11 (Phase 6, `POST /knowledge/query` endpoint):** contract in `services/api/SPECS.md` Part K (§59–§62).
  - **Phase 5 correction:** the ~60.7 s retrievals were not timeouts. The gateway rate-limits: after about 40 calls in a row it answers **429 with `Retry-After: 60`** (probe without retries: first 429 at call 41, after 12.6 s), and the OpenAI SDK sleeps that `Retry-After` before retrying. "Before" measurement (30 s and 2 retries, 96 embeddings): all fine, 2 retries, median 0.301 s, p95 0.473 s, max 60.81 s (two of 60.74 and 60.81 s). With 10 s and no retries, right after: 24 fine and 72 `RateLimitError` in ~0.11 s, no timeout (median 0.28 s, max 0.66 s).
  - **Bounded times** (`knowledge_index.py`): the interactive query does not retry (`LLM_MAX_RETRIES = 0`) and each call has its own limit: connect 2 s, embedding 4 s, Qdrant 3 s and generation 12 s. Worst case ≈ 23 s (≤ 25 s). The batch scripts (`setup()`, `knowledge_rag.py` and `knowledge_eval.py`) call `use_batch_retries()` and keep 2 retries, because an eval makes ~50 calls in a row and would hit the limit.
  - **"After" measurement** (interactive client): 24 `retrieve()` in a row, all fine, median 0.314 s, max 2.026 s; embedding burst: the first 429 (call 17, the quota was already spent) fails in **0.113 s** as `rate_limited`, without waiting 60 s; local server that accepts the connection and never answers the embeddings: `APITimeoutError` in **5.47 s**; embeddings fine and generation hanging: `APITimeoutError` in **13.54 s**.
  - **The retrieval eval does not change:** `knowledge_eval.py retrieval` after the change gives Recall@3 100 % without and with the threshold, the same tops per group, and `git status` shows no change in `data/eval/` (files byte-identical to bbdb40e).
  - **The endpoint:** `app/modules/knowledge/` (`schemas.py`, `service.py`, `router.py`). The handler is `def` (threadpool) and only calls `app.state.knowledge_query` (`knowledge_rag.query`, imported on the first query). Any failure → 503 with one of five codes and a fixed message in Spanish; logged by `log_knowledge_failure` in `core/errors.py` (reason, class and HTTP status, never the message or the question). The reason comes from `knowledge_rag.failure_reason()`, by exception type, never by its text.
  - **Docker** (through `localhost:3001/backend`, like the browser): 200 for «¿Cuánto cuesta un programa de formación de 8 semanas?» in 3.93 s; 401 without a token; 422 with an empty body and with a blank question; with `docker compose stop qdrant`, 503 `knowledge_unavailable` in 8.50 s and `/health` 200 meanwhile; `docker compose start qdrant` right after and the stack `healthy` again. The 8.5 s are Docker's DNS: with `qdrant` stopped, resolving its name takes 4.03 s (`gaierror`), like Redis in SPECS §56.
  - **Decisions taken without consulting** (unattended mode; also in the final report):
    1. The time values (2/4/3/12 s) and no retries in the API; 2 retries only in the batch scripts.
    2. Question limit: 500 characters (the longest eval question has 91) and `extra="forbid"`.
    3. Five 503 codes instead of one, so the UI can tell "wait a minute" (`Retry-After: 60` on the 429) from "tell the technical team".
    4. Error messages in Spanish, although the rest of the API uses English: the sales person reads them.
    5. An unexpected (unclassified) failure is also a 503 `knowledge_unavailable`, not a 500: never an empty 200 and never details.
    6. `knowledge_rag` is imported on the first query, not at startup: the API starts without the RAG variables.
    7. The Docker check used HTTP requests equivalent to `/docs` (the route is in the OpenAPI with 200, 401, 422 and 503), registering a test user in the stack's local TinyDB (`rag-check-…@example.com`). It was not deleted (no-deletion rule).
  - **Tests:** `services/api/tests/test_knowledge_api.py` (21 tests) and the endpoint count in `test_serialization.py` (38 → 39). `test_rag.py` goes from 65 to 74 (timeouts, batch retries and `failure_reason`).

- **2026-12-11 (Phase 7, `/knowledge` UI in `uis/backoffice`):** rules in `uis/backoffice/CLAUDE.md` ("Base de conocimiento de ventas"), which moves to seven pieces citing BRIEFING §7 ("Interfaz mínima de consulta").
  - **Layers:** `app/knowledge/page.tsx` → `components/knowledge/knowledge-query-view.tsx` → `hooks/use-knowledge-query.ts` → `services/knowledge.service.ts` → `lib/api-client.ts`; `normalizeKnowledgeAnswer` reads only `answer` and rejects an empty one. "Base de conocimiento" link in the header. No `page_viewed` or `client_request_failed` (outside the contract's enums) and no new dependencies.
  - **Timeout and waiting:** UI timeout of 30 s (API worst case ≈ 23 s + proxy). The wait shows a spinner, a fixed text for screen readers, a visible seconds counter and, from 8 s on, a note that it answers or warns within 30 s; a "Cancelar" button.
  - **In the browser** (Docker stack, local test user `rag-ui-…@example.com`): without a session, `/knowledge` goes to `/login`; button disabled with an empty field; «¿Cuánto cuesta un programa de formación de 8 semanas?» → counter "1 s" with "Cancelar" and a plain-text answer with «Fuentes: pricing-model › Modelo de Tarifas › Formación corporativa»; with `qdrant` stopped, «El asistente no está disponible» with "Reintentar" (and `qdrant` started right after); a question over 500 characters (the counter showed «606 / 500 caracteres: acorta la pregunta») → counter in red and button disabled; 375 px without horizontal scroll (`scrollWidth` 375 = `clientWidth`); "Cancelar" at 0.4 s → back to the initial state and the late answer does not appear (8 s later).
  - **Validation:** `tsc` and `lint` without errors, `build` with `/knowledge`, `node:test` "tests 701, pass 701" (18 from `tests/knowledge.test.mjs` and the new `production-source` rule) and Jest "288 passed" (7 from `knowledge-format`).
  - **Decisions taken without consulting** (unattended mode; also in the final report):
    1. **No dark theme:** the master prompt asks for light/dark, but the backoffice has no dark theme on any page (`app/globals.css` only defines light tokens). Adding a global one changes the other pieces without being able to review them; the page only uses the tokens, so it will follow the theme once it exists.
    2. A seconds counter and a note from 8 s instead of made-up phases ("searching…", "writing…"): the API does not report progress.
    3. A "Cancelar" button (not asked for): a wait of up to 30 s with no way out would look hung.
    4. Ctrl/Cmd + Enter submits; plain Enter adds a line break.
    5. Error texts are the backoffice's own, by `code` (backoffice rule), not the API's Spanish `detail`, even though they say the same.

- **2026-12-11 (Phase 8, documentation):** [`rag-design.md`](./rag-design.md) / [`rag-design.es.md`](./rag-design.es.md) (process with a Mermaid diagram, chunking with the real table, embeddings, idempotency, prompt, eval with the gpt-6-luna versus deepseek-v4-flash comparison, limits and reuse from LangGraph) and [`review.md`](./review.md) / [`review.es.md`](./review.es.md) (step-by-step guide with commands and the ticket's criteria table).
  - **Normalisation, measured for the document:** the provider returns unnormalised vectors (norm 5.37 for a real embedding) and Qdrant, with cosine distance, stores them normalised (the 13 points with norm 1.0; `Cosine` collection, size 1024, 13 points). The code does not normalise.
  - **The guide's isolation command, run:** only `api` has `LLM_*`, `EMBEDDING_MODEL`, `GENERATION_MODEL` and `QDRANT_URL` (`ui`, `worker`, `flower` and `qdrant`, none).
  - **Browser, completed for Phase 7:** out-of-domain question → «La base de conocimiento no tiene información suficiente sobre el tiempo que hará mañana en Valencia.» and «Fuentes: ninguna», as an answer; a corrupted token in `localStorage` → the question leads to `/login` and the token is removed.
  - **Decisions taken without consulting** (unattended mode):
    1. The LangGraph example in §8 is illustrative and is not run: LangGraph is not an authorised dependency.
    2. "Confirm you used models provided by 4Geeks" (ticket, Phase 6) cannot be confirmed from the repository: the gateway and the IDs the user gave are documented and it stays under "not verified".

- **2026-12-11 (Phase 9, self-audit):**
  - **`setup()` from zero:** the local `nexova_knowledge` collection was deleted (Compose Qdrant; derived data that `setup()` recreates on every run) and `knowledge_index.py` was run twice: both times "Total: 13 chunks" (3 + 3 + 3 + 4), dimension 1024; afterwards, `Cosine` collection, size 1024 and `points_count` 13.
  - **Branch validation:** `test_rag.py` "74 passed"; `data/process` "Ran 43 tests … OK"; `data/pipelines` "Ran 91 tests … OK (skipped=5)"; `test_pipeline.py` "12 passed"; sales forecast "112 passed" (with `-W error`); `services/api` unittest "Ran 781 tests … OK" and pytest "984 passed, 8274 subtests passed"; `services/job_runner` (reads `docker-compose.yml`) "Ran 191 tests … OK (skipped=57)", the skipped ones being the PostgreSQL integration, which this branch does not touch; backoffice: `typegen`, `tsc` and `lint` without errors, `build` with `○ /knowledge`, `node:test` "tests 701, pass 701, fail 0" and Jest "288 passed"; `docker compose config --quiet` 0.
  - **Docker:** `docker compose up -d --build` exiting 0; `api`, `redis`, `worker`, `flower` and `qdrant` `healthy` and `ui` running; `ui` → `http://api:8000/health` and `localhost:3001/backend/health` → `{"status":"ok"}`; in the API image, `/pipelines` only has `business_performance`, `knowledge_index.py` and `knowledge_rag.py`, with no `.env*` or `tests`.
  - **Endpoint with the report's questions** (through `localhost:3001/backend`, local test user): all four 200 with only `answer`, 1.06 to 3.68 s; the out-of-domain one with 0 chunks in the log. The server log has the number of chunks and each one's score and citation, without texts.
  - **Audit:** no secret in the branch diff (search for keys and tokens); `.env.example` only with commented names and no values; new dependencies only `openai` and `qdrant-client` in `services/api` (the authorised ones), no change to any `package.json`; no file from `contexts/`, `.vscode/` or `docs/telemetria-*.md` in the branch.
  - **Decisions taken without consulting** (unattended mode):
    1. Delete the local collection before `setup()` so that "from zero" really is: it is an index derived from the corpus, not data, and `setup()` drops it anyway.
    2. The PR draft goes in `contexts/hito7/pr-draft.md` (git-ignored, allowed by the master prompt) and not `docs/rag/pr-draft.md`, which would sit as an untracked file inside `docs/`.
    3. The PR's example answer is the endpoint's literal one (through the backoffice proxy), not the CLI's.

- **2026-12-11 (user review of Phases 6–9):** the user confirms the provider. `LLM_BASE_URL` is `https://llm.4geeks.ai`, the model gateway 4Geeks gives AI Engineering students, and both IDs (`pplx-embed-v1-0.6b` and `gpt-6-luna`, with the cohort's `madrid-spain` prefix) come from the 4Geeks student panel. That meets the ticket's "models provided by 4Geeks" and settles Phase 8 decision 2: `rag-design` (§3, provider row) says so, and the line "who operates the gateway… not verified" leaves `rag-design` §7 and `review` §9.
