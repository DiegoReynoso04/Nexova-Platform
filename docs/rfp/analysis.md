# RFP intake and routing (Milestone 9, Part 1): analysis (Phase 0)

> _Versión en español: [analysis.es.md](./analysis.es.md)._

Branch `feature/rfp-intake`, created from `main` at `ebbe027` (the merge of PR #45). This document records what was verified in the code versus what was assumed, how decisions A–J of the assignment are applied, the answers to the ticket's five design questions, and the risks. Anything that changes in later phases is noted in §8, with its date.

## 1. Sources

| Source | What it provides |
|---|---|
| The assignment (the user's master prompt, 2026-12-18) | Decisions A–J, phases, authorised dependencies, tests |
| Milestone 9 BRIEFING (`contexts/`, git-ignored: read, not copied) | `department_id`, owners, entities, statuses, the shape of an RFP and the expected result of each sample PDF |
| Part 1 ticket (`contexts/`, git-ignored) | Scope, design questions and evaluation criteria |
| `services/api` (inventory, telemetry, agent), `services/task_queue`, `services/agent`, `data/pipelines/knowledge_*.py`, `docker-compose.yml`, `services/Dockerfile` | The patterns that are reused |

## 2. Verified versus assumed

**Verified (2026-12-18):**

- **Database.** One SQLModel engine per app (`services/api/app/modules/inventory/database.py:58`), with `NullPool`, against Supabase's `DATABASE_URL`, and one session per request through `get_db` (`:146`). The inventory tables are created by `init_db` at startup (`:98`); the telemetry ones by **a script** that never runs on its own (`services/api/app/modules/telemetry/migrate.py`, `pending_statements` at `:86`). The assignment asks for a script, so the second pattern is the one followed.
- **Queue.** `TaskQueueClient.submit(name, kwargs, owner_id=…)` (`services/task_queue/client.py:138`) publishes references only. `ReliableTask` (`base.py`) retries 3 times whatever `errors.is_retryable` (`errors.py:40`) considers transient: today, **database errors only**. Soft limit 120 s, hard limit 150 s, `visibility_timeout` 600 s, 2 child processes. The countdown goes from 2 to 10 s.
- **The worker** (`docker-compose.yml`) has an environment allowlist (`REDIS_URL`, `DATABASE_URL`, `TZ`), runs as `nexova` (uid 10001) and mounts `app/`, `task_queue`, `job_runner` and `telemetry` read-only. `services/telemetry/analysis.py` already imports an SQLModel model from `app` inside the worker without loading FastAPI: that is the precedent for the pipeline using the `rfp_*` tables.
- **LLM.** `knowledge_index.llm_settings()`, `llm_client()` (no SDK retries) and `llm_timeout()`; it requires the four variables in `LLM_VARIABLES`. The gateway answers 429 with `Retry-After: 60` (`docs/rag/analysis.md` §7), much longer than the queue's current countdown.
- **Uploads.** `BodySizeLimitMiddleware` applies `MAX_UPLOAD_BYTES` (1 MiB by default) to the whole body and answers 413. `python-multipart` is already installed.
- **`data/raw/`.** `git check-ignore data/raw/rfp/x.pdf` returned nothing: it was **not** ignored. `data/raw/rfp/` is added to `.gitignore`.
- **Auth.** `authenticated = [Depends(get_current_user)]` when each router is included (`services/api/app/main.py:103`).
- **Dependencies** (Python 3.14, `uv pip compile --only-binary :all:`): `markitdown[pdf]` 0.1.10 and `py-readability-metrics` 1.4.5 resolve with wheels for `manylinux_2_28` and for Windows, including `onnxruntime` 1.32.0, `magika` 1.0.3, `pdfminer-six` and `nltk` 3.10.4. Installed in a throwaway venv, the three sample PDFs convert in 0.2 s or less (the import takes about 4 s). **MarkItDown is used; the pdfminer fallback is not needed.**
- **NLTK's data** does not ship with the library: `Readability(...)` fails with `LookupError: punkt_tab`.
- **The conversion** leaves bullets as `(cid:127)` and scrambles tables (one column first, then the other). The first is normalised in code; the second does not affect the extracted fields.

**Assumed (to be checked later):**

- That the generation model returns valid JSON with each agent's prompt (Phases 3 and 4, with the real gateway).
- That a whole pipeline fits in the 120 s soft limit (Phase 7).

## 3. How decisions A–J are applied

- **A.** `memory-bank/progress.md` and `techContext.md` say that Part 2 of the agent is in `main` with PR #45 (`ebbe027`).
- **B. Data.** Models in `services/api/app/modules/rfp/models.py`. The vocabulary (departments with their name and owner, statuses, transitions, headquarters and currency) lives once in `packages/shared/nexova_shared/rfp/`, which is where the repository keeps what the API and the pipelines share. Four tables: the three in the assignment and **`rfp_pipeline_runs`**, with the trace of each run (H). Migration with `python -m app.modules.rfp.migrate`: it refuses a non-local database unless `--allow-demo`.
- **C. Statuses.** A database `CHECK` with this part's three statuses, and `validate_transition` in `nexova_shared`. The technical state is a different column.
- **D. Upload.** `POST /rfp/tickets` validates, stores the PDF, creates the ticket, enqueues and answers 202 with `Location`. If the queue is down, 503 and the ticket and PDF just created are withdrawn: no ticket is left that nobody will process.
- **E. Async.** Task `task_queue.rfp_intake`, which receives only `ticket_id`. The ticket stores `pipeline_state`, attempts, `task_id`, `run_id`, start time and the last error (class and cause). `run_id` acts as a fencing token: a run only writes if the ticket is still its own.
- **F. Conversion.** MarkItDown, in the first node. The Markdown is stored next to the PDF.
- **G. Graph.** `data/pipelines/rfp_intake/`, with the assignment's nodes plus `discard`, which persists a rejection.
- **H. Trace.** In `rfp_pipeline_runs` (JSON), not in a file: the worker does not mount the API's folder, and this way the API reads it with the same session.
- **I. Handoff.** `rfp_tickets.handoff_status` and `handoff_payload`, version 1, with its schema in `docs/rfp/`.
- **J. UI.** `/rfp` (upload and list) and `/rfp/[ticketId]` (detail) in `uis/backoffice`.

## 4. The ticket's design questions

1. **What if the RFP mentions a department that is not in the BRIEFING?** The orchestrator can only return the three `department_id` values. Anything that matches none goes to `unmapped_requests`, with the text of what the client asks for, and Sales sees it in the summary. If the model returns an unknown identifier, the code turns it into an `unmapped_requests` entry; a department is never created.
2. **What does each worker need? What if a figure is missing?** The shared metadata and its department's fragments, nothing else: `Send` passes it a state of its own that does not contain the document. If a required figure is missing, an open question is recorded. A figure the model writes that is not in its fragments is not stored as a key aspect: it becomes an open question.
3. **How is "not an RFP" decided? What about a false negative?** The criterion is who asks for what: a prospective client asking for a proposal for Nexova's services, formal or informal. The two mistakes do not cost the same: a false positive is a few LLM calls; a false negative is a sale. So a document is only discarded with high confidence; when in doubt the flow goes on and leaves an open question for Sales. A rejection deletes nothing: the ticket keeps the reason, the confidence, the PDF and the Markdown, and Sales sees it in the list.
4. **What if two workers contradict each other?** Each worker also returns the shared facts it has seen (dates, budget, number of people) in a structured field. The code compares them across departments and with the metadata, and lists the differences in `conflicts` with who said what. They are not resolved here: that is Part 3's arbitration.
5. **Where does the work run, and how does the ticket stay true?** In the existing Celery worker. `BackgroundTasks` will not do: the API runs with `--reload` and a task in its process dies on reload. The business status and the technical state are different columns: a failure halfway leaves `status = analizando` and `pipeline_state = failed` with the class and cause, visible in the UI and reprocessable. A dead process that leaves the ticket in `running` is detected by time and becomes `failed`.

## 5. Decisions taken without asking

1. **A fourth table, `rfp_pipeline_runs`**, for the trace (see H).
2. **`rfp_id` is the document's own reference** (e.g. "RFP Reference No."), checked literally; `null` if it has none. The internal identifier is `ticket_id`.
3. **`original_filename`** in `rfp_tickets`: without it, Sales cannot tell two freshly uploaded tickets apart.
4. **Unavailable servers (5xx) and connection failures with the LLM are retried too**, besides 429 and timeouts: they are just as transient. An invalid model answer is not.
5. **A second attempt inside the same node** if the model returns invalid JSON, with the validation error. If it fails again, the pipeline fails with `invalid_agent_output`.
6. **`client_hq = Miami` covers any US headquarters**, as in BRIEFING §5 ("Miami/EE. UU.").
7. **The cost estimate is given in tokens, not in money:** no source documents the gateway's price.

## 6. Risks

| Risk | Mitigation |
|---|---|
| Gateway 429 with several RFPs at once | `Retry-After` wins over the queue's countdown |
| The model makes up a figure | Deterministic check against the fragments; numbers as digits and as words |
| Prompt injection inside a PDF | The document is delimited and marked as data; the output is validated against a closed schema; the agents have no tools |
| Readability formulas for English applied to Spanish | Used only as a cost indicator, as the ticket asks; documented in the UI and the design |
| Scanned PDF with no text | Controlled failure `empty_document`; it is not discarded as "not an RFP" |
| Personal data in the RFP (contacts) | Names and emails of people are not extracted; the PDF and the Markdown leave `data/raw/rfp/` (ignored) only towards the configured LLM |

## 7. Out of scope

Drafts, evaluations, approvals and arbitration (Parts 2 and 3). The `rfp_department_sections` columns for them exist and stay `NULL`.

## 8. Changes during the implementation

All dated 2026-12-18.

1. **Task limits: 240 s soft and 300 s hard**, instead of the queue's 120/150 s (§2, second assumption). An RFP takes about 20 s, but the worst case, with every agent repeating an invalid output and 20 s per call, did not fit. The worker waits up to 310 s when stopping.
2. **MarkItDown with its PDF converter only.** With all of them enabled, a corrupt PDF fell back to the plain-text one and its bytes reached the agents as if they were the document.
3. **The 429 overrides the queue:** the wait between attempts is the greater of the queue's and the provider's `Retry-After`.
4. **A second ownership check:** besides `pipeline_run_id`, a repeated task message for a finished ticket is ignored without an error.
5. **Price questions are not an uncovered service.** In the real run, the orchestrator put `nexova-request-2`'s "how much it would cost" in `unmapped_requests`, and Sales would have looked for an owner that is not missing. Fixed in its prompt, with a test.
6. **The interface accepts several PDFs at once**, one after another: rejecting one does not stop the others.
7. **Both assumptions in §2, verified:** the agents returned valid JSON in every real run, and the full analysis of the three sample RFPs, uploaded at once, took 28 s.
