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
| Two `rag.py` would collide in `tests/pipelines` | **Verified** | `conftest.py:32-35` puts `packages/shared`, `data/process` and `data/pipelines` at `sys.path[0]`, in that order: an `import rag` would always resolve the one in `data/pipelines`. Hence `knowledge_index.py` and `knowledge_rag.py` (decision B) |
| The API gets every variable in `.env`; `ui`, `worker` and `flower` get only an allowlist | **Verified** | `docker-compose.yml`: `api` uses `env_file: .env`; `ui`, `worker` and `flower` use an explicit `environment:`. A new `.env` variable reaches `api` and no other service without touching Compose |
| The API tests pin **exactly** what reaches the image and Compose from `data/` | **Verified** | `test_reporting_architecture.py:94-109`: exact equality with the list of `COPY --from=pipelines` lines and with the set of `./data/` lines of the `api` service. Adding the RAG modules means changing those two tests on purpose (§4, C) |
| Only `core/errors.py`, `core/timing.py` and `core/telemetry.py` in `app/` may log | **Verified** | `test_architecture.py:112-120` (`test_only_core_errors_and_timing_modules_log`) |
| `app/` may not contain `print`, `round`, `re`, `csv`, the literal `"@"` or literals with `\d` | **Verified** | `test_architecture.py:28-29, 68-98` |
| Every subpackage of `app/` is listed in `[tool.setuptools] packages` | **Verified** | `services/api/pyproject.toml`; `app.modules.knowledge` has to be added |
| The API tests see `data/pipelines` on the host | **Verified** | `services/api/tests/__init__.py:8-11`; `data/process` is not there and has to be added (§4, C) |
| `qdrant-client` and `openai` have wheels for Python 3.14 | **Verified** | `uv pip compile --python-version 3.14 --only-binary :all:` for `x86_64-manylinux_2_28` and `x86_64-pc-windows-msvc`: 26 packages resolved from wheels only (`qdrant-client==1.20.0`, `openai==3.66.0`, `grpcio==1.86.0`, `numpy==2.5.5`, `jiter==0.19.0`…). Without the constraints of `services/api`: the final versions come from `uv add` in Phase 1 |
| The 4Geeks provider is OpenAI-compatible | **Stated by the user** (2026-12-09) | Answer in this session. Checked with a real call in Phase 1 |
| IDs of the embedding and generation models | **Pending: blocks Phase 1** | The user does not have them yet. Phase 0 closes without them |
| Vector dimension | **Assumed: not fixed** | Comes from a real `embed()` call in `setup()` (assignment, Phase 2.4) |
| `uv run --env-file` does not override a variable already set in the shell | **To verify in Phase 1** | Decides how `setup()` and the eval run from the host without reading `.env` (§5) |
| The Qdrant image ships neither `curl` nor `wget` | **To verify in Phase 1** | Decides the healthcheck (§4, D) |

## 3. The real corpus (summary; the detailed analysis is done in Phase 2)

The four documents are **very short** (0.9 to 1.3 KB) and **only have the `#` title heading**: there is no `##`. The semantic structure is in other Markdown and text markers:

| Document | Real semantic units |
|---|---|
| `service-lines` | An opening sentence, a numbered list of three service lines (each item shaped "Name: body") and a closing sentence common to all three |
| `pricing-model` | Three blocks with a label ending in ":" ("Headhunting ejecutivo:", "Outsourcing de soporte al cliente:", "Formación corporativa:") followed by a list of conditions |
| `hiring-process-sla` | A list of turnaround times per profile type, introduced by a line ending in ":", the paragraph saying **those** times are averages, the paragraph on escalation at 4 weeks and the paragraph on the geographic exclusion |
| `objection-handling` | Four pairs of a quoted objection + "Respuesta…" |

Consequences for the assignment:

- **"`section` = heading path" is not enough:** with a single `#`, every chunk of a document would get the same `section`. Proposal for Phase 2: the path starts at the `#` and continues with the unit's **literal title** (the label before ":", the name of the numbered item or the quoted objection). Example: `Modelo de Tarifas > Headhunting ejecutivo`. For an untitled paragraph (the SLA's escalation and geographic exclusion), the paragraph's first literal words, cut at a word boundary. Never an invented title.
- **"At least 3 chunks per document" and "merge short sections" pull in opposite directions** with documents of about 1000 characters. The units above give an expected count of 3 + 3 + 3 + 4 = 13 chunks: the opening and closing of `service-lines` are merged into their neighbouring item, and in the SLA the list of times stays with the "these times are averages" paragraph, because that is the rule with its exception.
- **Rules that cannot be separated from their conditions:** the 22 % together with the 30/30/40 billing and the 6-month guarantee (same `pricing-model` block); the SLA times together with their average nature; each objection together with its answer and its condition (specific feedback, 2 years of relationship, approval by Marcos Ibáñez or Finance).
- **Recall@3 over 13 chunks** is an easy test: 3 out of 13 is 23 % of the corpus. The eval report will say so instead of presenting the figure without context, and the `min_score` threshold is calibrated with out-of-domain questions (Phase 5).

## 4. How decisions A–H are applied

**A. Dependencies in `services/api`.** `uv add qdrant-client openai` from `services/api` (never pip). Risk: the `dev` group pins `httpx>=0.28,<0.29`, and the free resolution above picks `httpx==0.29.0`. If `uv add` cannot find an `openai` compatible with `httpx<0.29`, I stop and ask before touching the range. Then: `uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.txt`, and `requirements-flower.txt` too (`tests/test_requirements_lock.py` requires it to contain `requirements.txt`).

**B. Modules `data/process/knowledge_index.py` and `data/pipelines/knowledge_rag.py`.** The names and folders stay: the ticket puts indexing and retrieval there, and the names avoid the `conftest.py` collision. **Adaptation:** `.agents/rules/monorepo-structure.md` and `data/process/README.es.md` say that `data/process` is standard library only and is copied whole into the `nexova-pipeline` image, which has neither `qdrant-client` nor `openai`. To keep that rule at import time:
- `knowledge_index.py` imports `openai` and `qdrant_client` **inside** the functions that use them (`embed()` and the Qdrant ones). The module imports with the standard library, and loading and splitting the documents needs no SDK.
- This is documented as an explicit exception in the rule and in the `data/process` README (Phase 2).
- Both modules are excluded from the `nexova-pipeline` image in `data/.dockerignore` (Phase 1), because they never run there.

If the reviewer prefers another location, the change only affects paths.

**C. The modules in the API image, like `trigger.py`.**
- **Additional context `process`:** `./data/process` in `services/Dockerfile` and in Compose, next to the existing `pipelines` one.
- **`COPY`:** `COPY --from=process knowledge_index.py /process/` and `COPY --from=pipelines knowledge_rag.py /pipelines/`. The `__pycache__` has to be removed in the `monorepo-packages` stage, as today.
- **`PYTHONPATH`:** `/process` is added.
- **Development:** bind mounts of the two files and `--reload-dir /process`.
- **Architecture tests:** `test_image_copies_only_the_trigger_from_the_pipeline` and `test_compose_mounts_only_the_trigger_in_the_api` are extended to accept **exactly** those new lines, so they still stop any other file of `data/` from getting in.
- **Host:** `services/api/tests/__init__.py` adds `data/process` to `sys.path`.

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
- **Backoffice scope:** `uis/backoffice/CLAUDE.md` limits the backoffice to "six pieces, and only these six". Phase 7 adds the seventh, citing the Milestone 7 BRIEFING as the authorisation.
- **Telemetry:** `/knowledge` is not in the telemetry contract's enums, so it does not emit `page_viewed` (same criterion as `/reporting`).

## 5. Where `setup()` and the eval run

On the **host**, with the `services/api` venv, which will have `qdrant-client` and `openai`. Qdrant is reached at `127.0.0.1:6333`, the port Compose publishes. The corpus lives in `docs/`, which is not in the API image, and the API only queries, it never indexes.

The root `.env` says `QDRANT_URL=http://qdrant:6333`, which does not resolve from the host. The planned form, from `services/api`, loads `.env` into the process without reading or printing it and only overrides the Qdrant URL:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../data/process/knowledge_index.py
```

This is **to be verified** in Phase 1 (§2): if `--env-file` overrides the shell variable, the script will take the Qdrant URL as an argument and the final command will go into `rag-design` and the review guide.

## 6. Risks

| Risk | Mitigation |
|---|---|
| The model IDs are missing | Blocks Phases 1–9. I stop here and ask |
| The provider does not respond or rate-limits | `setup()` makes one call per chunk (about 13) and the eval about 20. Timeout and few retries in the client, a clear error (no traceback) and a stop if it fails, as the assignment asks |
| The `openai`/`qdrant-client` versions clash with the `services/api` ranges (`httpx<0.29`) | Stop and ask before moving a range |
| Tiny corpus: ≥ 3 chunks versus merging short sections | Units of §3; the real count goes in the `rag-design` table |
| No subheadings: ambiguous `section` | Path with the literal title of each unit (§3) |
| Faithfulness with number formats ("6.200 USD", "22%" versus "22 %") | The heuristic check normalises separators and spaces before comparing, and documents it |
| SLA nuance: "not a strict contractual guarantee, **unless the contract explicitly says so**" versus BRIEFING §6 ("the only contractual guarantee is the 6-month replacement") | They do not contradict each other: the BRIEFING says how to **present** times (as averages). The prompt does not promise times and, if the prospect asks for a contractual time, it hands over to a human. If the reviewer reads it otherwise, it is one sentence of the prompt |
| Calibrating `min_score` with little data (≈ 10 hits and ≥ 5 out-of-domain) | All scores are saved and the report states the gap between the two groups, not only the threshold |
| Recall@3 is undemanding with 13 chunks | Reported together with Recall@1 and the rank of each hit |
| Logging the chunks floods the log or exposes data | `source_document`, `section`, `chunk_index` and `score` are logged, not the full text. The corpus has no personal data |
| The Qdrant image has no HTTP client for the healthcheck | Verified in Phase 1 |
| Windows App Control blocks a binary in the venv (it already happened with `data/pipelines`) | Use `python -m …` and, if it blocks `grpcio` or `numpy`, stop and report |
| The model's answer exposes literal chunks | The prompt asks for a salesperson's answer, not quotes. The `query()` test checks it returns the model's output and not the chunks' text |

## 7. Change log of this analysis

- **2026-12-09 (Phase 0):** first version. The user confirms the endpoint is OpenAI-compatible and lets me choose the names `LLM_BASE_URL`/`LLM_API_KEY`. The model IDs are pending.
