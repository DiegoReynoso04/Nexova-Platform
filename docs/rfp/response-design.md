# RFP response generation and evaluation (Milestone 9, Part 2): design

> _Versión en español: [response-design.es.md](./response-design.es.md)._

How the cycle that writes and evaluates each department's section is built. Decisions and alternatives in [`response-analysis.md`](./response-analysis.md); how to try it in [`response-review.md`](./response-review.md); what Part 3 receives in [`handoff-p3-contract.md`](./handoff-p3-contract.md); the routes in [`SPECS.md`](../../services/api/SPECS.md) Part N.

## 1. Walkthrough

1. Part 1 saves the analysis and, in the same transaction, leaves the ticket queued for the response. Then it publishes `task_queue.rfp_response`, which carries only the `ticket_id`.
2. The worker claims the ticket in one transaction: it requires `analisis_completo` and `handoff_status = pending`, and moves it to `consumed` and `generando_borrador`. If it cannot, it does nothing.
3. The [`rfp_response`](../../data/pipelines/rfp_response/) graph reads the handoff and starts one cycle per active department, in parallel.
4. Each cycle writes a draft, evaluates it and corrects it, with at most three iterations.
5. Once every section has ended, the handoff to Part 3 is saved.

The handoff is the only input. No agent reads the PDF or its Markdown ([`test_rfp_architecture.py`](../../services/api/tests/test_rfp_architecture.py) watches it).

## 2. The graphs

Both diagrams come from `draw_mermaid()` (`mermaid()` in [`graph.py`](../../data/pipelines/rfp_response/graph.py)).

**Main graph.** `assign` uses `Send` to start only the active departments.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	load_handoff(load_handoff)
	assign(assign)
	section_seleccion(section_seleccion)
	section_capacitacion(section_capacitacion)
	section_soporte(section_soporte)
	synthesize_p3(synthesize_p3)
	__end__([<p>__end__</p>]):::last
	__start__ --> load_handoff;
	assign -.-> section_capacitacion;
	assign -.-> section_seleccion;
	assign -.-> section_soporte;
	assign -.-> synthesize_p3;
	load_handoff --> assign;
	section_capacitacion --> synthesize_p3;
	section_seleccion --> synthesize_p3;
	section_soporte --> synthesize_p3;
	synthesize_p3 --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

**One department's cycle** (support here; the other two have the same shape with their own generator). [`section_graph.py`](../../data/pipelines/rfp_response/section_graph.py)

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	retrieve_policies(retrieve_policies)
	generate_soporte(generate_soporte)
	readability(readability)
	relevance(relevance)
	compliance(compliance)
	merge_evaluation(merge_evaluation)
	__end__([<p>__end__</p>]):::last
	__start__ --> retrieve_policies;
	compliance --> merge_evaluation;
	generate_soporte --> compliance;
	generate_soporte --> readability;
	generate_soporte --> relevance;
	merge_evaluation -. &nbsp;needs_human_review&nbsp; .-> __end__;
	merge_evaluation -. &nbsp;generating&nbsp; .-> generate_soporte;
	readability --> merge_evaluation;
	relevance --> merge_evaluation;
	retrieve_policies --> generate_soporte;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

`merge_evaluation` ends with `passed` or with `needs_human_review`: they are two exits to the same end and `draw_mermaid()` draws only one.

| Node | What it does | Model |
|---|---|---|
| `load_handoff` | Reads the handoff, validates it against its contract and rejects an unknown version. Loads the sections already started | No |
| `assign` | One order per active department that has not finished | No |
| `retrieve_policies` | Searches the Milestone 7 knowledge base. It is an aid: if it fails, the cycle goes on without it | Embeddings only |
| `generate_<dept>` | Writes the section. One per department: [`seleccion.py`](../../data/pipelines/rfp_response/generators/seleccion.py), [`capacitacion.py`](../../data/pipelines/rfp_response/generators/capacitacion.py), [`soporte.py`](../../data/pipelines/rfp_response/generators/soporte.py) | Yes |
| `readability`, `compliance` | Evaluators written in code | No |
| `relevance` | Evaluator with a model, checked by code | Yes |
| `merge_evaluation` | Joins the three, writes the feedback, saves the iteration and decides | No |
| `synthesize_p3` | Builds the handoff to Part 3 | No |

**Parallelism.** The three evaluators write different keys of the subgraph state. `merge_evaluation` waits for them and is the only one that builds the `EvaluationResult`. Each department is a subgraph inside a node that catches its failure: if one fails, the others finish.

## 3. The generator

It receives its department's order (`key_aspects` and `open_questions` from the handoff), the client, the currency, the BRIEFING rules that apply and up to three knowledge-base sections. In a correction it also receives its previous draft and the feedback.

- **Code appends the open questions** at the end («Pendiente de confirmar:»), so none is lost. The ones the model proposes are filtered: they cannot carry figures, another currency or client names.
- **The Milestone 9 BRIEFING prevails over the knowledge base.** Paragraphs with another currency and those about other guarantees are removed before they reach the generator ([`policies.py`](../../data/pipelines/rfp_response/policies.py)). The knowledge-base rates are in USD: a EUR client gets no amount and nothing is converted.
- **The generator says which sections it used.** Only those support its figures.

## 4. The evaluators

All three see only the body of the section, without the pending list.

### Shape of the result

[`evaluation.py`](../../services/api/app/modules/rfp/evaluation.py):

```json
{
  "department_id": "soporte",
  "readability": { "pass": true, "score": 80.9, "details": "Fernández Huerta 80,9 (mínimo 50,0); 11,4 palabras por frase." },
  "relevance": { "pass": true, "missing_aspects": [] },
  "compliance": { "pass": false, "rule_ids": ["no-invented-figures"], "violations": ["La cifra 21600 no está en…"], "checked_rule_ids": ["guarantee-90-days", "…"] },
  "overall_pass": false,
  "feedback_for_generator": "- La cifra 21600 no está en…"
}
```

`overall_pass` requires all three. `rule_ids` are the broken rules; `checked_rule_ids`, every rule checked. Code writes the feedback ([`merge.py`](../../data/pipelines/rfp_response/merge.py)): one line per problem, with the rule, what is missing or the sentence to remove.

### Compliance: BRIEFING §5 rules

In code, without a model ([`compliance.py`](../../data/pipelines/rfp_response/compliance.py)). When in doubt, the rule fails: better that a person looks at a correct draft.

| `rule_id` | Departments | What it checks |
|---|---|---|
| `guarantee-90-days` | All | The 90-day satisfaction guarantee is there |
| `currency-by-hq` | All | The quote is in EUR (Spanish HQ) or USD (Miami), and no other currency appears. Without a confirmed HQ, none |
| `executive-search-min-15-days` | Selection | No closing under 15 business days. An intermediate milestone (shortlist, first candidates) may be shorter |
| `support-sla-24h` | Support | The 24-hour response SLA is there. «24/7» or «24 hours a day» do not count |
| `no-client-names` | All | No other client is named as a reference |
| `no-invented-figures` | All | Every figure is in the handoff, in the BRIEFING with that same meaning, or in a section the generator cited |

### Relevance

A model says, for each aspect the client asks for, whether the section covers it and with which sentence ([`relevance.py`](../../data/pipelines/rfp_response/relevance.py)). Code accepts it only if **every sentence** of the quote is in the draft, verbatim, and the draft has the aspect's figures. An aspect the model does not mention counts as not covered.

### Readability

The Fernández Huerta index, the Spanish adaptation of Flesch, from `py-readability-metrics` data ([`readability_check.py`](../../data/pipelines/rfp_response/readability_check.py)). It passes at 50 or more, the limit of its "difficult" band, and needs at least 100 words. The advice depends on the cause: long sentences or long words.

## 5. Statuses

**Ticket.** `rfp_tickets.status` is the only source, in Parts 1 and 2. The Part 2 statuses follow on from those of Part 1 and `validate_transition` rejects any other jump ([`rules.py`](../../packages/shared/nexova_shared/rfp/rules.py)); a `CHECK` closes the values in the database.

```mermaid
stateDiagram-v2
    analisis_completo --> generando_borrador: the worker claims the ticket
    generando_borrador --> en_evaluacion: the first draft reaches the evaluators
    en_evaluacion --> en_evaluacion: all pass (handoff_p3_status = ready)
    en_evaluacion --> needs_human_review: one runs out of iterations (handoff_p3_status = ready)
```

- `en_evaluacion` is stored **without the accent**, like `analisis_completo`. The interface writes «En evaluación» and, once the Part 3 handoff is ready, «Evaluación completa».
- The ticket does not go back between iterations: the detail is in each section.
- The Part 3 statuses do not exist yet.

**Section** (`section_status`): `generating` → `evaluating` → `passed`, or back to `generating`, or `needs_human_review`.

**Technical** (`pipeline_state`): `queued`, `running` or `failed`, with the Part 1 mechanism. A failure halfway does not change the business status.

## 6. Data

With `python -m app.modules.rfp.migrate` (idempotent). The only change to what already existed is the `CHECK` on `rfp_tickets.status`, which now accepts the Part 2 statuses:

| Table | What is added |
|---|---|
| `rfp_tickets` | `handoff_p3_status`, `handoff_p3_payload` |
| `rfp_department_sections` | `iteration`, `section_status`, `updated_at`. `draft_content` and `evaluation_results` already existed and are now used |
| `rfp_pipeline_runs` | `pipeline` (`rfp_intake` or `rfp_response`) |
| `rfp_section_iterations` (new) | One row per ticket, department and iteration: draft, sources, evaluation, duration and model calls |

The section always holds the latest; the new table, the history. `approval_status`, `approver` and `approved_at` stay `NULL`.

## 7. Failures and retries

- **A technical failure spends no iterations.** The other sections finish and then the task fails. If the cause is transient (429, timeout), the queue repeats it.
- **A repeat resumes**, it does not start over: finished sections are left alone and the others go on from their last saved iteration, with its feedback.
- **Qdrant down** is not a failure: the draft is written without the knowledge base.
- **Task limits:** 360 s soft and 420 s hard. The worker waits 430 s before closing.
- **If the task cannot be published** when the analysis ends, the ticket is left `failed`, in plain sight, and is relaunched with `rfp_tickets.py respond`.

## 8. Trace

Each run saves its nodes in order in `rfp_pipeline_runs`, with duration, department, iteration and result. Never prompts, drafts or error messages. Read it with `rfp_tickets.py show <ticket_id>`.

## 9. Known limits

- **There is no list of current clients.** No source names them and they are not invented: `CURRENT_CLIENT_NAMES` is empty and Sales has to fill it in. Meanwhile, reference phrases are detected («clientes como X», «hemos trabajado con X»).
- **The rules are regular expressions.** An unusual text can fail by mistake, and then a person reviews it.
- **`no-invented-figures` accepts no calculations,** not even correct ones: 12 agents times the minimum rate is a new figure and a person has to give it.
- **Relevance depends on a model:** the verbatim quote stops it from accepting what is not there, not from missing a nuance.
