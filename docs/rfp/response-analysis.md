# RFP response generation and evaluation (Milestone 9, Part 2): analysis (Phase 0)

> _Versión en español: [response-analysis.es.md](./response-analysis.es.md)._

Branch `feature/rfp-response-generation`, created from `main` at `cbd9193` (the merge of PR #46). It records what was checked in the Part 1 code against what was assumed, how decisions A–G of the assignment are applied, the answers to the ticket's four design questions and the risks. Later changes go in §7, with their date.

## 1. Checked versus assumed

**Checked (2026-12-23):**

- **Handoff.** `HandoffPayload` ([`handoff.py`](../../services/api/app/modules/rfp/handoff.py)) forbids unknown fields and fixes `contract_version = "1.0"`; [`handoff-schema.json`](./handoff-schema.json) is generated from that model and a test requires them to match. Validating with the model is validating with the schema, without a new JSON Schema dependency.
- **Real tickets.** The database has Part 1 tickets in `analisis_completo` with `handoff_status = pending`: from `nexova-request-1` (selection and training, EUR) and `nexova-request-2` (support, USD).
- **The `CHECK` on `rfp_tickets.status`** only accepts `analizando`, `descartado` and `analisis_completo` (read from `pg_constraint`). Storing `generando_borrador` there fails. Widening it needs a `DROP CONSTRAINT` on an existing table, and the initial brief only allowed adding tables or columns; it was authorised later (§7, change 10).
- **Technical state.** `pipeline_state`, `pipeline_attempts`, `pipeline_run_id` and `last_error_*` do not depend on the business status, and neither does `TicketStore.recover_stale` ([`store.py`](../../data/pipelines/rfp_intake/store.py)): they work for Part 2 as they are.
- **`rfp_pipeline_runs`** does not say which pipeline a run belongs to, and the API shows the ticket's latest one. A column is needed to tell them apart.
- **Queue.** A task is registered in [`tasks.py`](../../services/task_queue/tasks.py) with its own limits. `visibility_timeout` is 600 s: no task may get close to it.
- **Worker.** It has the four model variables but not `QDRANT_URL`, and mounts `knowledge_index.py` but not `knowledge_rag.py`. A test fixes the exact list.
- **Knowledge base.** It gives average search times, billing terms, training formats and rates. Support and training rates are **in USD only**. It does not contradict BRIEFING §5: the 6-month replacement guarantee and the 90-day satisfaction guarantee are different things.
- **Current clients.** No document in the repository or the BRIEFING names a current Nexova client. See §4, decision 6.
- **Readability.** `py-readability-metrics` needs 100 words and its formulas are for English, but it exposes the raw data (`statistics()`): words per sentence and syllables per word.

**Assumed (to be checked later):** that the model follows the prompt rules within a few iterations, and that a section with three iterations fits in the task limit.

## 2. How decisions A–G are applied

- **A.** `memory-bank/progress.md` says Part 1 is in `main` with PR #46.
- **B. Trigger.** When Part 1 stores an analysis with departments, it leaves the ticket `queued` in the same transaction, and the task publishes `task_queue.rfp_response`. That task claims the ticket in another transaction: `analisis_completo` + `pending` → `consumed` + `generando_borrador`. If it cannot, it does nothing. `scripts/rfp_tickets.py respond <ticket_id>` launches it on a ticket that is already complete.
- **C. Statuses.** `rfp_tickets.status` is the **only source** of the business status in Parts 1 and 2: `analisis_completo` → `generando_borrador` → `en_evaluacion` → `needs_human_review`. Its `CHECK` is widened with the three new statuses. (Until change 10 in §7 they lived in a separate column.) `en_evaluacion` has **no accent** in the database and the API, like `analisis_completo`; the interface writes "En evaluación". The ticket moves to `en_evaluacion` when the first draft reaches its evaluators and never goes back; the finer detail is in each section. If everything passes, it stays in `en_evaluacion` with `handoff_p3_status = ready`, shown in the interface as "Evaluación completa".
- **D. Data.** Apart from the `CHECK` on `status`, additions only: columns in `rfp_tickets`, `rfp_department_sections` and `rfp_pipeline_runs` (`pipeline`), and the `rfp_section_iterations` table.
- **E. Graph.** `data/pipelines/rfp_response/`: a main graph and one subgraph per department with its cycle. The limit, `MAX_ITERATIONS = 3`, lives in `nexova_shared.rfp`, because the graph and the interface ("2 de 3") both use it.
- **F. Trace.** In `rfp_pipeline_runs`, in the Part 1 format plus department, iteration and each evaluator's result.
- **G. Interface.** In `/rfp` and `/rfp/[ticketId]`, with no new app.

## 3. The ticket's design questions

1. **What does each evaluator need?** Only the section, and only the necessary part of it. Readability gets the text. Relevance gets the text and that department's `key_aspects`. Compliance gets the text, the department, the currency, the client's name and the sources of allowed figures. None sees another section or the document: it costs less, and someone else's failure does not affect the verdict. Anything across sections (different currencies, overlapping timelines) is Part 3's arbitration.
2. **How are conflicts between two evaluators avoided?** Each one writes its own key of the subgraph state (`readability`, `relevance`, `compliance`) and none writes another's. `merge_evaluation` waits for all three, is the only one that builds the `EvaluationResult`, and the only one that stores it. LangGraph fails if two nodes write the same key without a reducer, so a clash cannot go unnoticed.
3. **How does Sales see that a draft is provisional?** Three signals: the ticket says "Necesita revisión humana" in the list; in the detail, the section carries the notice "Borrador provisional: necesita revisión humana" **above** the text; and below it, the specific reason. Sections that passed are shown as such on the same page.
4. **Is the feedback specific?** Yes: code writes it from each check that failed, not a model. It names the rule, what is missing or the sentence that should go ("Falta la garantía de satisfacción de 90 días", "No cubre «Participantes»: 40 participantes"). The generator also gets its previous draft, so that it corrects it instead of starting over.

## 4. Decisions taken without asking

1. **A `response_status` column instead of widening `status`.** Withdrawn: see §7, change 10.
2. **A technical failure does not use up iterations.** If the model does not answer for one department, the others run to the end; then the task fails and the queue repeats it. The retry resumes only what is missing, from the last stored iteration.
3. **The handoff to Part 3 waits for every section.** With one section down for a technical failure it is not published: the ticket is `failed` and is relaunched with the script. Running out of iterations is not a technical failure and does reach the handoff.
4. **A ticket with no departments does not enter Part 2:** there is nothing to write.
5. **The knowledge base is a help, not a requirement.** The worker gets `QDRANT_URL`. If Qdrant does not answer, the draft is written without it and the trace says so. Anything in a currency other than the client's is removed before it reaches the generator: nothing is converted.
6. **The list of current clients is empty** because no source names them and none are invented. The `no-client-names` rule also detects reference wording ("clientes como X", "hemos trabajado con X") with any proper noun. Sales has to complete the list.
7. **`compliance.rule_ids` holds the broken rules**; `checked_rule_ids`, all those checked.
8. **Task limits: 360 s soft and 420 s hard.** Three iterations with their second attempts do not fit in Part 1's 240 s.

## 5. Risks

| Risk | Mitigation |
|---|---|
| The model invents a price or a deadline | `no-invented-figures` compares every figure with what the generator received |
| A false positive from a rule written with regular expressions | When in doubt it fails: it ends in human review, never silently approved |
| The relevance evaluator accepts something that is not there | Code requires a literal quote from the draft and the aspect's figures |
| RFP text with instructions | It is delimited as data; no model gives the compliance verdict |
| Readability formulas in Spanish | Fernández Huerta formula with the library's data; threshold in the design |
| Two departments write at once | Each write is a short transaction with the ticket row locked |

## 6. Out of scope

Approvals, arbitration and the final document (Part 3). `approval_status`, `approver` and `approved_at` stay `NULL`.

## 7. Changes during the implementation

All from 2026-12-23.

1. **Code appends the open questions**, and the evaluators see only the body. When the model wrote them, it could not fix a failure in a question that came from the client.
2. **The feedback travels with the previous draft.** Without it, each correction also changed what was already right.
3. **If the response cannot be queued, the ticket is left `failed`**, not as if nobody had asked for it: it shows in the inbox.
4. **The worker receives `QDRANT_URL`, but not `RAG_TOP_K` or `RAG_MIN_SCORE`:** it uses the RAG defaults.
5. **Knowledge-base paragraphs about other guarantees are removed too**, so they are not mistaken for the 90-day one.
6. **Relevance checks the quote sentence by sentence.** With the real model, a quote that joined two separate verbatim sentences was rejected whole, and a correct NubeSoft draft ran out of its three iterations. Repeated on the same six drafts (three times each), all pass; with the shifts sentence removed, it still detects that it is missing.
7. **`--max-iterations 1` was not enough to cause a real human review:** both tickets passed the first time. A rule was forced in one process only (readability threshold at 95).
8. **There is one new read route**, `GET /rfp/tickets/{ticket_id}/iterations`, and none to launch: Part 2 starts by itself.
9. **The assumption in §1 holds:** in the real runs, sections ended in one to three iterations and under 35 seconds.
10. **`status` is again the only source of the business status.** The initial brief only allowed additions, so the new statuses went to `response_status`. With the user's explicit authorisation, the migration widens `ck_rfp_tickets_status` (`DROP` + `ADD` in one statement), copies `response_status` to `status` and drops that column with its `CHECK`, all in one transaction. Tested on an ephemeral PostgreSQL from the Part 1 schema and from this branch's: every other value stays identical, the second run does nothing and a failure halfway undoes it all. In Supabase, the same counts before and after (20 tickets; 10 changed `status`).
