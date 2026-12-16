# `data/eval` folder

This folder is for **evaluation and validation**: evaluation datasets, golden sets, experiment results, metrics, and artifacts used to measure quality for models, RAG, agents, or pipelines.

- **Main purpose**: centralize evaluation inputs and outputs so improvements stay measurable across project milestones.
- **Recommendation**: document each evaluation set (what it measures, how it was built, success criteria) and avoid sensitive data; use synthetic or anonymized data when needed.

## Sales RAG (Milestone 7)

Evaluation of retrieval, of the `min_score` threshold and of the behaviour of `query()` (`data/pipelines/knowledge_rag.py`). Results and the threshold's justification in [`rag/evaluation_report.md`](./rag/evaluation_report.md).

| File | What it is |
|---|---|
| `test-queries.json` | 13 in-domain questions: `id`, `question`, `expected_source_document`, `expected_section` (the payload's `section`, not the `chunk_index`). Optional: `useful_secondary` (chunks the answer needs besides the expected one) and `must_mention` (text the answer must contain) |
| `rag/calibration-queries.json` | 5 near-domain questions (no answer in the corpus) and 6 out-of-domain ones |
| `rag/retrieval_scores.json` | The score of **every** chunk for each question of the three groups. Deterministic: two runs give the same file |
| `rag/recall_report.json` | Recall@3 with `retrieve(k=3)` without a threshold and with the production one, Recall@1, useful secondaries, score distribution per group and margin |
| `rag/behaviour_<model>.json` | `query()` over the 24 questions: answer, retrieved chunks and scores, checks, unsupported figures and latencies. Not deterministic |
| `rag/first-run/` | The first `behaviour` round of both models (before recording why a `GenerationError` happened and the retrieval time) |
| `rag/model_comparison.json` | Summary of the `behaviour_*.json` files and the questions where the models disagree |

**Commands.** From `services/api`, with Qdrant indexed (`data/pipelines/README.md`, `knowledge_index.py`) and the `services/api` venv, in PowerShell:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
# Retrieval and threshold (embeddings and Qdrant only; exits 1 if Recall@3 with the threshold < 80 %):
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py retrieval
# Behaviour with the GENERATION_MODEL from .env:
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py behaviour
# Another model, for this run only (the shell variable wins over .env, which is not touched):
$env:GENERATION_MODEL = "madrid-spain/openrouter/deepseek/deepseek-v4-flash"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py behaviour
Remove-Item Env:GENERATION_MODEL
# Compare the behaviour_*.json files (no network):
uv run --no-sync python ../../data/pipelines/knowledge_eval.py compare
```

Any `LLM_*`, `EMBEDDING_MODEL`, `GENERATION_MODEL`, `RAG_TOP_K` or `RAG_MIN_SCORE` left in the shell from another test wins over `.env`: remove them first. When to re-run:

- `retrieval`: after changing the corpus, the chunking, `EMBEDDING_MODEL`, the threshold or the questions.
- `behaviour`: after changing the prompt, the temperature or `GENERATION_MODEL`.

The script's tests (no network) are in `tests/pipelines/test_rag.py`. One of them checks that the default threshold still sits between the groups recorded in `recall_report.json`.

## LangGraph agent (Milestone 8, Parts 1 and 2)

Evals of the agent (`services/agent/`) against **recorded real traces**, not live: the graph's order, its paths, its trace and grounding through it; since Part 2, also which source the router picks from the question alone and that a tool answer says only what the tool returned. Design in [`docs/agent/agent-design.md`](../../docs/agent/agent-design.md) §7 and §10.7.

| File | What it is |
|---|---|
| `agent/questions.json` | 13 cases (6 from Part 1, 7 from Part 2): `id`, `question`, `expected_path` (the nodes in order), `expected_sources` (in order) and `why`. `qdrant_url` (a closed port) makes `retrieve` really fail in one case; `"incidents_reader": "slow"` wraps the real reader in one that hangs, so the 3 s timeout is real and the service is never stopped |
| `agent/traces/<id>.json` | The real trace of each case, as the agent saved it, plus `case_id`. Without chunk text, URLs, keys or an incident's `description` (the recording script refuses to write the last three) |

**Record** (from `services/api`, with Qdrant indexed, the gateway answering and the inventory database reachable; does not print the `.env`; with case ids, only those):

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py [id ...]
```

The Part 2 cases read the local incident manager and the inventory of `DATABASE_URL` through the API's own read-only readers; the script fails if `incidents.json` changes. Re-record after changing the RAG's or the router's prompt, the threshold, the corpus, the generation model, the answer templates, the trace or the graph, and read the new answers before committing them.

**Evaluate** (from the root, no network, Qdrant or LLM):

```powershell
services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_evals.py -W error
```

> _Spanish version: [README.es.md](./README.es.md)._
