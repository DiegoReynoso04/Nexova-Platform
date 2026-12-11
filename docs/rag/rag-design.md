# Design of Nexova's sales RAG (Milestone 7)

> _Versión en español: [rag-design.es.md](./rag-design.es.md)._

This document explains the sales knowledge base without having to read the code: where the data comes from, how it is split, how it is searched and how the answer is written.

- **Requirements:** the milestone BRIEFING ([`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md)).
- **Dated decisions:** [`analysis.md`](./analysis.md) (§4 decisions A–H and §7 log per phase).
- **Step-by-step guide to review the milestone:** [`review.md`](./review.md).

**What it is for.** Nexova's SDRs and account managers ask before or during a call («¿cuánto cuesta un programa de formación de 8 semanas?», «¿qué pasa si la terna no me convence?»). The system answers with the service lines, the rates, the process and timelines, and objection handling. Every answer says which fragment it comes from.

**Pieces:**

| Piece | File | Single responsibility |
|---|---|---|
| Corpus | [`docs/company-knowledge-base/`](../company-knowledge-base/) | The four source documents (`nexova-*.es.md`) |
| Chunking | [`data/process/knowledge_chunking.py`](../../data/process/knowledge_chunking.py) | Markdown text → chunks with `section`. Pure: standard library, no I/O |
| `embed()` and `setup()` | [`data/pipelines/knowledge_index.py`](../../data/pipelines/knowledge_index.py) | `embed()`: text → vector. `setup()`: corpus → `nexova_knowledge` collection |
| `retrieve()`, `generate_answer()` and `query()` | [`data/pipelines/knowledge_rag.py`](../../data/pipelines/knowledge_rag.py) | Search; write; compose the two |
| Endpoint | [`services/api/app/modules/knowledge/`](../../services/api/app/modules/knowledge/) | `POST /knowledge/query` only calls `query()` (contract in [`services/api/SPECS.md`](../../services/api/SPECS.md) Part K) |
| Interface | [`uis/backoffice`](../../uis/backoffice/) → `/knowledge` | Question and plain-text answer (rules in [`uis/backoffice/CLAUDE.md`](../../uis/backoffice/CLAUDE.md)) |
| Eval | [`data/pipelines/knowledge_eval.py`](../../data/pipelines/knowledge_eval.py) + [`data/eval/`](../../data/eval/) | Recall@3, threshold calibration and behaviour |

## 1. End-to-end process

**Indexing** (once, and again after changing the corpus, the chunking or `EMBEDDING_MODEL`):

1. `setup()` reads the four `nexova-*.es.md` files in `docs/company-knowledge-base/` (a fixed list; the `README*` files are not read).
2. `knowledge_chunking` splits each document into semantic units (§2): 13 chunks.
3. For each chunk, `embed(section + blank line + text)` with `EMBEDDING_MODEL`. **All** of them are computed before touching Qdrant: if the provider fails, the previous collection stays intact.
4. The `nexova_knowledge` collection is dropped and created (cosine, with the dimension of the real vectors: 1024).
5. 13 points are written with deterministic `uuid5` IDs and the payload `company`, `source_document`, `section`, `language`, `chunk_index` and `text` (§4).

**Query** (`POST /knowledge/query` → `query(question)`):

1. The API checks the token and the body (`question` of 1 to 500 characters after trimming; otherwise 422).
2. `retrieve()` computes `embed(question)` with the **same** `embed()` and `EMBEDDING_MODEL` as indexing.
3. Qdrant returns up to `k` = 5 points with `company = nexova` and score ≥ `min_score` = 0.25. It may be fewer than 5, or none.
4. `query()` logs on the server how many chunks arrived and each one's score and citation (never the text of the question or of the chunks).
5. `generate_answer()` builds the messages: the system prompt (§5) and, in the user message, the CONTEXT (each chunk with its `[Fuente: source_document › section]` label) and the question. With no chunks, the CONTEXT says it is empty and **the model is still called**, answering in "no information" mode.
6. `GENERATION_MODEL` (temperature 0.1, up to 900 tokens) writes the answer and ends it with «Fuentes:». An empty or truncated answer is an error, never a 200.
7. The API returns `{"answer": "…"}`, only that key, with `Cache-Control: no-store`. If Qdrant, the provider or generation fails: 503 with a Spanish message without details, and the error in the log (`core/errors.py`).
8. The `/knowledge` interface shows the answer as plain text, keeping line breaks.

```mermaid
flowchart TD
    subgraph Indexing["Indexing: setup()"]
        A["docs/company-knowledge-base/<br/>4 documents nexova-*.es.md"] --> B["knowledge_chunking<br/>13 chunks with section"]
        B --> C["embed(section + text)<br/>EMBEDDING_MODEL, 1024 dims"]
        C --> D[("Qdrant · nexova_knowledge<br/>cosine · uuid5 IDs · payload")]
    end
    subgraph Query["Query: query()"]
        U["SDR on /knowledge"] -->|"POST /knowledge/query<br/>(token)"| R["API router<br/>only calls query()"]
        R --> E["retrieve(): embed(question)<br/>same embed() and model"]
        E -->|"k=5 · score ≥ 0.25<br/>company = nexova"| D
        D -->|"0 to 5 chunks + score"| G["generate_answer()<br/>system prompt + CONTEXT"]
        G -->|"GENERATION_MODEL<br/>temperature 0.1"| L["answer + «Fuentes:»"]
        L -->|"200 {answer}"| U
        E -. "Qdrant or provider error" .-> X["503 in Spanish<br/>+ server log"]
        G -. "empty, truncated or timeout" .-> X
    end
```

**Timing.** Each call has its own limit: connect 2 s, embedding 4 s, Qdrant 3 s and generation 12 s. A query's worst case is ≈ 23 s and the interface waits 30 s. The API does not retry: the gateway answers 429 with `Retry-After: 60` after about 40 calls in a row, and the SDK would sit waiting for that minute. Batch scripts (`setup()`, the eval) do retry twice. Measurement in [`analysis.md`](./analysis.md) §7 (Phase 6).

## 2. Chunking

**The corpus.** The four documents are very short (0.9 to 1.3 KB) and only have the title's `#` heading, no `##`. Their structure lies in other marks: a numbered list (`service-lines`), blocks with a label ending in ":" (`pricing-model`), a list of timelines followed by paragraphs (`hiring-process-sla`) and objection–answer pairs (`objection-handling`).

**The strategy: one chunk per semantic unit, with its rule and its conditions.** No fixed size or overlap: with documents of about 1000 characters, a size-based cut would separate a figure from its condition. `knowledge_chunking` recognises the units by the **shape** of the block (numbered item, label with ":", quoted objection, paragraph), not by the document's name.

- **Rules that are not split:**
  - the 22 % goes with the 30/30/40 invoicing and the 6-month replacement guarantee;
  - the SLA timelines go with the paragraph saying they are averages;
  - each objection goes with its answer and its condition (specific feedback, 2 years of relationship, approval by Marcos Ibáñez or by Finance).
- **Shared context is repeated:** the opening sentence and the closing sentence of `service-lines` ("each line is contracted independently") are joined to **each** of the three items. Joined only to the last one, a question about hiring only headhunting would not retrieve it.
- **`section` = path of literal titles:** the document's `#`, " › " and the unit's literal title (the label before ":", the item's name or the objection). A paragraph without a title uses its first literal words. Never a made-up title. Example: `Modelo de Tarifas › Formación corporativa`.
- **What gets embedded** is `section` + blank line + text: the path brings the topic to a text that sometimes does not name it. The payload keeps the literal text, without the path.

**Real result** (`setup()` on the versioned corpus; characters of each chunk's text, without the path):

| `source_document` | Chunks | Characters per chunk | Units |
|---|---|---|---|
| `service-lines` | 3 | 426 · 438 · 363 | Headhunting ejecutivo y de mandos medios · Outsourcing de equipos de soporte al cliente · Formación corporativa en habilidades blandas y liderazgo |
| `pricing-model` | 3 | 350 · 381 · 374 | Headhunting ejecutivo · Outsourcing de soporte al cliente · Formación corporativa |
| `hiring-process-sla` | 3 | 458 · 242 · 180 | Timelines per search type with "they are averages" · Escalation at 4 weeks · Geographic exclusion |
| `objection-handling` | 4 | 305 · 302 · 268 · 329 | The four objections, each with its answer |
| **Total** | **13** | 180 to 458 | |

The table with what each chunk keeps together is in [`analysis.md`](./analysis.md) §3.1. `data/process/tests/test_knowledge_chunking.py` checks it: counts, literal titles, no line lost or rewritten, and every rule with its condition.

## 3. Embeddings

| | Value |
|---|---|
| Embedding model (`EMBEDDING_MODEL`) | `madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` |
| Generation model (`GENERATION_MODEL`) | `madrid-spain/openrouter/openai/gpt-6-luna` |
| Provider | The 4Geeks model gateway for AI Engineering students, OpenAI-compatible: `LLM_BASE_URL=https://llm.4geeks.ai` and `LLM_API_KEY` (the key, only in `.env`). Both IDs come from the 4Geeks student panel, with the cohort's `madrid-spain` prefix. `openai` SDK |
| Dimension | 1024, measured with a real call. The code does not hard-code it: `setup()` takes it from the real vectors |
| Distance in Qdrant | Cosine (`Distance.COSINE`) |
| `top_k` / `min_score` | 5 / 0.25 (`RAG_TOP_K`, `RAG_MIN_SCORE`) |

- **Two different models, enforced in code:** `embed()` fails if `EMBEDDING_MODEL` and `GENERATION_MODEL` are equal, and `generate_answer()` never uses `EMBEDDING_MODEL` (tests in `tests/pipelines/test_rag.py`).
- **Consistent use of `embed()`:** a single function for indexing and querying, with the same model and the same client. The shape of the text differs on purpose: when indexing, `section` + text (topic and content); when querying, the question as is. No other preprocessing: no lowercasing, no accent stripping, no translation. The corpus and the questions are in Spanish.
- **Normalisation:** the code does not normalise. The provider returns unnormalised vectors (norm 5.37 in a measurement on 2026-12-11), and Qdrant, with cosine distance, normalises them on storage: the 13 stored points have norm 1.0. The score `retrieve()` returns is the cosine similarity.
- **`min_score` = 0.25, calibrated** with 24 questions: 13 in-domain, 5 near-domain and 6 out-of-domain ([`data/eval/rag/evaluation_report.md`](../../data/eval/rag/evaluation_report.md) §3):
  - the highest chunk of an out-of-domain question scores 0.1886, and the lowest useful in-domain chunk, 0.3129 (the geographic exclusion for «¿cuánto tarda una búsqueda?»);
  - 0.25 is the midpoint of that gap, 0.061 from each side. 0.20 was 0.011 from the noise and 0.30, 0.013 from a useful chunk;
  - with 0.25, the six out-of-domain questions reach the model with no context and Recall@3 does not change.
  - **What the threshold does not separate:** three of the five near-domain questions arrive with context, because they share vocabulary (the "2-week programme" scores 0.6196 against the training rates). Whether they answer "not enough information" is decided by the prompt, not the threshold.
  - If the corpus, the chunking or `EMBEDDING_MODEL` change, the calibration must be repeated. `test_the_calibrated_threshold_separates_the_recorded_groups` guards it.

## 4. Idempotency of `setup()`

- **The collection is recreated** on every run: no point from an earlier chunking remains.
- **IDs are deterministic:** `uuid5(uuid5(NAMESPACE_URL, "nexova-platform/nexova_knowledge"), "<source_document>:<chunk_index>")`. Two runs write the same points.
- **Embeddings before touching Qdrant:** a provider failure leaves the previous collection intact.
- **Checked:** two runs in a row against the Compose Qdrant give 13 chunks and 13 points ([`analysis.md`](./analysis.md) §7, Phase 2; repeated in Phase 9). The tests check it with doubles, without network.

## 5. Generation prompt

It is `SYSTEM_PROMPT` in [`knowledge_rag.py`](../../data/pipelines/knowledge_rag.py).

- **Audience:** the Sales SDRs and account managers, before or during a call with a prospect.
- **Voice:** a Nexova salesperson's: confident, closing-oriented and brief, so the SDR can pass the answer on to the prospect; when it makes sense, it suggests the next commercial step.
- **Rules** (summarised; they come from BRIEFING §1, §4 and §6):
  1. Only the information in the CONTEXT. No figure, timeline or condition different from the CONTEXT.
  2. If there are different figures for different cases, say which case each one belongs to and do not combine them. Added because several answers mixed the SLA timelines with the "6 to 8 weeks" of `service-lines`.
  3. Write in its own words, without pasting whole fragments.
  4. Never offer or hint at a discount on the 22 %. Anything not in the CONTEXT (going down to 15 %) needs approval from a human.
  5. Timelines are averages, never guarantees; the only contractual guarantee is the 6-month replacement.
  6. Transparency about clients who are competitors.
  7. With no context, or a context that does not answer: «La base de conocimiento no tiene información suficiente sobre …», inventing nothing.
  8. End with «Fuentes:» and one line per fragment used (`source_document › section`), or «Fuentes: ninguna».
  9. Spanish and plain text, no Markdown.
- **Temperature 0.1, fixed:** the gateway is not deterministic even at 0.0 (three different answers in three calls). A low temperature reduces the variation; faithfulness rests on the rules and the eval.
- **Citations:** a title of more than 12 words is shortened in the citation to its first 8 + "…" (today, the two untitled SLA paragraphs). The payload does not change.

## 6. Eval results

Run on 2026-12-10 UTC; detail in [`data/eval/rag/evaluation_report.md`](../../data/eval/rag/evaluation_report.md) and commands in [`data/eval/README.md`](../../data/eval/README.md).

| Measure | Result |
|---|---|
| In-domain questions ([`data/eval/test-queries.json`](../../data/eval/test-queries.json)) | 13, covering the four documents |
| Recall@3 without threshold / with 0.25 | **100 %** (13/13) / **100 %** (13/13). The BRIEFING asks for ≥ 80 % |
| Recall@1 | 92.3 % (12/13) |
| Score of the expected chunk | min 0.3805 · median 0.6175 · max 0.7475 |
| Behaviour with gpt-6-luna (24 questions, two rounds) | 24/24 and 24/24 |
| Behaviour with deepseek-v4-flash | 20/24 and 17/24 |

- **Context for the figure:** with 13 chunks, three results are 23 % of the corpus, so 100 % is an easy test. That is why Recall@1 and the expected chunk's score are reported too. The chunking did not need iterating.
- **Behaviour:** in-domain questions answer and cite the expected document; the discount one mentions approval and the timeline one, the average. Near-domain ones say there is no information or that approval is needed, and out-of-domain ones, "not enough information" and «Fuentes: ninguna». Also, every figure in the answer is in the retrieved chunks (heuristic faithfulness on figures).

**gpt-6-luna versus deepseek-v4-flash** (at the user's request; the second model only for that run, without touching `.env`):

| | gpt-6-luna | deepseek-v4-flash |
|---|---|---|
| Checks (two rounds) | 48/48 | 37/48 |
| Empty answers | 0 | 6 of 48, intermittent (a 503 for the SDR) |
| Reading near-domain answers by hand | No inventions | Invented a volume discount on outsourcing and denied payroll management without support |
| Generation median | 1.0–1.1 s | 1.0–1.1 s (maxima of 3.8 and 4.8 s) |

**gpt-6-luna is kept.** If the gateway withdraws it (it already happened with another model on its list), switching needs another `behaviour` round and the reading by hand.

## 7. Limits and what is not verified

- **Tiny corpus:** 13 chunks. Recall@3 is easy, the threshold was calibrated with 24 questions, and the 0.061 margin per side is the measure of confidence.
- **Generation is not deterministic** even at temperature 0: two rounds per model are a sample, not a guarantee.
- **Faithfulness is a heuristic on figures:** it does not read figures written in words or catch a false statement without figures. The answers were also read by hand.
- **Near-domain questions** pass the threshold: whether they say "not enough information" depends on the prompt and the model.
- **Provider:** the gateway's rate limit (429 after about 40 calls in a row) reaches the API as a "wait a minute" 503. If it withdraws a model, the API answers 503 until `GENERATION_MODEL` is changed in `.env` and `api` is recreated.
- **Not verified:**
  - other embedding models, a larger corpus or real concurrent load;
  - a dark theme for `/knowledge`: the backoffice has none.

## 8. How the LangGraph agent will reuse it

`query()` is just `retrieve()` + `generate_answer()`, so a later agent can call each step separately as graph nodes, without going through the API:

```python
from knowledge_rag import retrieve, generate_answer

def retrieve_node(state):          # retrieval node
    return {"chunks": retrieve(state["question"], k=5)}

def answer_node(state):            # writing node
    return {"answer": generate_answer(state["question"], state["chunks"])}
```

- **`retrieve(query, *, k, min_score)`** returns dicts with the payload (`source_document`, `section`, `chunk_index`, `text`…) and the `score`, highest first. An agent can decide with that: ask again with another wording if the list is empty, filter by `source_document` or mix the context with other tools.
- **`generate_answer(question, context)`** accepts any list of chunks with that shape, also an empty one (it answers in "no information" mode).
- **Errors:** both propagate the provider's and Qdrant's exceptions; `failure_reason(error)` classifies them (`config`, `rate_limited`, `timeout`, `unavailable`, `generation`) to decide whether to retry.
- **Retries:** by default the client does not retry (designed for the API). A batch process can call `knowledge_index.use_batch_retries()`.
- **No new dependencies:** the code above is illustrative. LangGraph is not installed in this milestone, and adding it needs authorisation.
