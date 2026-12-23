# RFP intake and routing: design

> _Spanish version: [design.es.md](./design.es.md)._

Sales uploads the PDF of a request for proposal. The system decides whether it really is one, extracts the client's data and says what to ask of each department and whom to ask. How these decisions were reached: [`analysis.md`](./analysis.md). How to try it: [`review.md`](./review.md).

## 1. Journey

```mermaid
sequenceDiagram
    participant V as Sales (backoffice /rfp)
    participant A as API (services/api)
    participant D as PostgreSQL
    participant Q as Redis
    participant W as Worker (Celery)
    participant G as rfp_intake graph
    V->>A: POST /rfp/tickets (PDF)
    A->>A: validates and stores data/raw/rfp/<id>.pdf
    A->>D: ticket in analizando, pipeline queued
    A->>Q: message with ticket_id
    A-->>V: 202 + ticket_id
    Q->>W: task_queue.rfp_intake
    W->>D: claims the ticket (running + run_id)
    W->>G: analyses
    G->>D: descartado, or analisis_completo + handoff
    W->>D: trace of the run
    loop every 3 s while under analysis
        V->>A: GET /rfp/tickets
    end
```

| Piece | Where | What it does |
|---|---|---|
| Interface | `uis/backoffice` → `/rfp` | Uploads, lists and shows. It only talks to the API |
| Routes | `services/api/app/modules/rfp/` | Store, enqueue and read. They do not import the graph |
| Queue | `services/task_queue/rfp.py` | Runs the task in the existing worker (DEV-55), with its retries |
| Graph | `data/pipelines/rfp_intake/` | The agents. Unrelated to the support agent's graph and to the RAG |
| Vocabulary | `packages/shared/nexova_shared/rfp/` | Departments, owners, statuses and currency, defined once |
| Maintenance | `scripts/rfp_tickets.py` | List, show the trace, reprocess and recover |

## 2. The `rfp_intake` graph

Generated with `draw_mermaid()` from the compiled graph:

```mermaid
graph TD;
	__start__([<p>__start__</p>]):::first
	convert(convert)
	classify(classify)
	discard(discard)
	extract_metadata(extract_metadata)
	readability(readability)
	orchestrate(orchestrate)
	worker_seleccion(worker_seleccion)
	worker_capacitacion(worker_capacitacion)
	worker_soporte(worker_soporte)
	synthesize(synthesize)
	persist_and_handoff(persist_and_handoff)
	__end__([<p>__end__</p>]):::last
	__start__ --> convert;
	classify -.-> discard;
	classify -.-> extract_metadata;
	convert --> classify;
	extract_metadata --> readability;
	orchestrate -.-> synthesize;
	orchestrate -.-> worker_capacitacion;
	orchestrate -.-> worker_seleccion;
	orchestrate -.-> worker_soporte;
	readability --> orchestrate;
	synthesize --> persist_and_handoff;
	worker_capacitacion --> synthesize;
	worker_seleccion --> synthesize;
	worker_soporte --> synthesize;
	discard --> __end__;
	persist_and_handoff --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| Node | Model | What it does | What the code checks |
|---|---|---|---|
| `convert` | — | PDF → Markdown with MarkItDown; stores it and splits it into fragments (`F1`, `F2`…) | An unreadable or textless PDF is a failure, not a discard |
| `classify` | 1 call | Is this a client asking for a proposal? | Discards only with confidence ≥ 0.7; below that, it goes on with an open question |
| `discard` | — | Stores the reason and closes the ticket | |
| `extract_metadata` | 1 call | Client, headquarters, services, scope, deadline, budget and reference | Every value must be in the document. The code sets the currency from the headquarters |
| `readability` | — | Flesch-Kincaid, Gunning Fog and Flesch | Under 100 words → `null` with the reason |
| `orchestrate` | 1 call | Which departments are needed and with which fragments | Only the BRIEFING's three, and only with a service and a fragment that asks for it |
| `worker_*` | 1 per department, in parallel | Key aspects and open questions of its department | Every figure is in the fragments it cites; otherwise it becomes an open question that does not repeat it |
| `synthesize` | 1 call | Summary and what to ask of whom | No new figures; the code sets the owner; unusable text is replaced by a fixed one |
| `persist_and_handoff` | — | Saves everything in one transaction and leaves the handoff ready | |

**Orchestrator-worker-synthesizer:** `orchestrate` uses `Send` to start one worker per active department. Each has its own prompt and receives its own state (`WorkerState`) with the shared metadata and **its** fragments: it sees neither the document nor the others' part. `synthesize` waits for all of them. If no department covers the request, the graph goes straight to the synthesizer and the summary says so.

**Contradictions:** workers also return the shared facts they read (start date, deadline and budget). `conflicts.py` compares them with each other and with the metadata, and lists the differences. It does not decide who is right.

**The document is data, not instructions:** it is delimited in the prompt, the output is validated against a closed schema and no agent has tools. An invalid output is requested once more with the error; the second time, the analysis fails with `invalid_agent_output`.

## 3. Data

In PostgreSQL (the `DATABASE_URL` database). Created by `python -m app.modules.rfp.migrate`, never at startup.

```mermaid
erDiagram
    rfp_tickets ||--o| rfp_metadata : "1:1"
    rfp_tickets ||--o{ rfp_department_sections : "one per department"
    rfp_tickets ||--o{ rfp_pipeline_runs : "one per run"
    rfp_tickets {
        uuid ticket_id PK
        string rfp_id "the document's reference"
        string status "business status"
        string pipeline_state "technical state"
        int pipeline_attempts
        uuid pipeline_run_id "owner of the ticket"
        string last_error_cause
        string handoff_status
        jsonb handoff_payload
    }
    rfp_metadata {
        uuid ticket_id PK
        bool is_rfp
        float classification_confidence
        string client_hq
        string currency "CHECK: follows the headquarters"
        jsonb readability
        int markdown_tokens_estimated
    }
    rfp_department_sections {
        uuid ticket_id PK
        string department_id PK
        jsonb key_aspects
        jsonb open_questions
        jsonb source_excerpts
        text draft_content "Parts 2 and 3, NULL today"
    }
    rfp_pipeline_runs {
        uuid run_id PK
        uuid ticket_id FK
        string outcome
        jsonb trace
    }
```

The PDF and its Markdown are in `data/raw/rfp/<ticket_id>.pdf` and `.md`, outside git. The contract with Part 2 is in [`handoff-contract.md`](./handoff-contract.md), and its design in [`response-design.md`](./response-design.md).

## 4. Two states, not one

```mermaid
stateDiagram-v2
    [*] --> analizando : upload
    analizando --> descartado : not an RFP
    analizando --> analisis_completo : the synthesizer finishes
    state analizando {
        [*] --> queued
        queued --> running : the worker claims it
        running --> queued : transient failure, retried
        running --> failed : definitive failure
        failed --> queued : reprocess
    }
```

- **`status`** is what Sales understands, with Part 1's three values; Part 2 continues it in the same column.
- **`pipeline_state`** says how the work is going. A technical failure leaves `analizando` + `failed`: it is neither disguised as a discard nor lost.
- **Retries:** 429, timeouts, provider and database errors, up to four attempts in total. After a 429 it waits as long as the provider asks (60 s).
- **Overlapping runs:** each one writes only if `pipeline_run_id` is still its own. A repeated message for a finished ticket does nothing.
- **A dead process** leaves the ticket in `running`. After 15 minutes, the next task or the worker's startup moves it to `failed` with cause `stale`.
- **Limits:** 240 s soft and 300 s hard per task. An RFP takes about 20 s.

## 5. Traceability

Every run leaves a row in `rfp_pipeline_runs`: nodes in order, when each started, how long it took, departments, model calls per agent and errors (class and cause). Never document content. Read it with `scripts/rfp_tickets.py show <ticket_id>` or, summarised, in the ticket detail. LangSmith is switched off in code.

## 6. Cost

`rfp_metadata` stores characters, words, estimated tokens (characters ÷ 4) and readability for each document. Readability indicates how dense a text is; its formulas are for English, so on Spanish text it is only useful for comparison. An RFP costs between five and seven model calls, depending on its departments; a discard costs one.

## 7. Known limits

- A scanned PDF has no text and fails with `empty_document`: there is no OCR.
- Agents read the first 60,000 characters. A longer document leaves an open question that says so.
- The maximum upload size is the API's (`MAX_UPLOAD_BYTES`, 1 MiB by default).
- The same PDF uploaded twice is two tickets.
- Reprocessing is a terminal command, not a button.
