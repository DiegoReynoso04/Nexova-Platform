# Sales RAG evaluation (Milestone 7, Phase 5)

> _Spanish version: [evaluation_report.es.md](./evaluation_report.es.md)._

This report measures three things in the RAG of [`data/pipelines/knowledge_rag.py`](../../pipelines/knowledge_rag.py):

- **Retrieval:** Recall@3, with and without the production threshold.
- **The `min_score` threshold:** which one was chosen and with what data.
- **The behaviour of `query()`:** with two generation models.

The KPIs and constraints come from the milestone BRIEFING ([`docs/training-rag/milestone-7-rag-knowledge-base.md`](../../../docs/training-rag/milestone-7-rag-knowledge-base.md), §4 and §6). Commands and files are in [`data/eval/README.md`](../README.md). The script is [`data/pipelines/knowledge_eval.py`](../../pipelines/knowledge_eval.py).

The questions and answers are in Spanish, the language of the corpus and of the SDRs, so they are quoted as they are.

**Results, run on 2026-12-10 UTC:**

| Measure | Result |
|---|---|
| Recall@3 without threshold | **100 %** (13/13) |
| Recall@3 with threshold | **100 %** (13/13) |
| Recall@1 | 92.3 % (12/13) |
| Chosen threshold | **0.25** |
| gpt-6-luna | 24/24 checks in both rounds |
| deepseek-v4-flash | 20/24 and 17/24 |

**Recommendation:** keep `madrid-spain/openrouter/openai/gpt-6-luna` as `GENERATION_MODEL`.

## 1. Questions

There are 24 questions in total, in three groups.

| Group | File | Questions | Purpose |
|---|---|---|---|
| In domain | [`../test-queries.json`](../test-queries.json) | 13 | Recall@3 and behaviour. They cover the four documents; see the note below |
| Near the domain | [`calibration-queries.json`](./calibration-queries.json) | 5 | The topic is Nexova's business, but the answer is not in the corpus: junior profiles, a volume discount on outsourcing, an office in Mexico, a 2-week programme and payroll management |
| Out of domain | [`calibration-queries.json`](./calibration-queries.json) | 6 | Weather, football, cooking, geography, a laptop and a multiplication |

About the 13 in-domain questions:

- Five are real objections from `nexova-objection-handling.es.md`, four of them phrased as the prospect asks them.
- One is "¿Cuánto tarda una búsqueda?" (how long does a search take?), with `hiring-process-sla` as the expected source.
- Each question has `id`, `question`, `expected_source_document` and `expected_section`. It uses `section`, not `chunk_index`, which changes if the corpus is re-chunked.
- Two also carry `useful_secondary`: a chunk that is not the expected one but that the answer needs. They are the pricing in the discount question and the location exclusion in the timing one.
- Two others carry `must_mention`: "aprobación" (approval) for the discount and "promedio" (average) for timing.

## 2. Recall@3

How it is measured:

- A hit means the expected chunk (`source_document` + `section`) is among the first three of `retrieve(k=3)`.
- It is measured twice: without a threshold (`min_score = -1`) and with the production one (0.25).
- The results are in [`recall_report.json`](./recall_report.json), with per-question detail.

| Measure | Value |
|---|---|
| Recall@3 without threshold | 100 % (13/13) |
| Recall@3 with threshold 0.25 | 100 % (13/13) |
| Recall@1 without threshold | 92.3 % (12/13) |
| Expected chunk's score | min 0.3805 · median 0.6175 · max 0.7475 |

The only Recall@1 miss is "¿Qué garantía tenéis si el candidato se va a los pocos meses?" (what guarantee if the hire leaves after a few months?). Its expected chunk (`pricing-model › Headhunting ejecutivo`, 0.3805) comes second, behind the SLA's 4-week escalation (0.3873).

**Context for the figure:** with 13 chunks, three results are 23 % of the corpus. That makes 100 % an easy test, so it is reported together with Recall@1 and the expected chunk's score.

No chunking iteration was needed: Recall@3 clears the BRIEFING's 80 % at the first attempt.

## 3. The `min_score` threshold

### 3.1 Score distribution (cosine similarity; every chunk of every question)

The scores are in [`retrieval_scores.json`](./retrieval_scores.json): 24 questions × 13 chunks.

| Group | Questions | Top-1 (min · median · max) | All chunks (min · median · max) | Questions with context at 0.25 |
|---|---|---|---|---|
| In domain | 13 | 0.3873 · 0.6175 · 0.7475 | −0.0140 · 0.2078 · 0.7475 | 13/13 |
| Near the domain | 5 | 0.2343 · 0.2886 · 0.6196 | −0.0099 · 0.1874 · 0.6196 | 3/5 |
| Out of domain | 6 | 0.1023 · 0.1237 · 0.1886 | −0.0367 · 0.0690 · 0.1886 | 0/6 |

In domain, the expected chunk ranges from 0.3805 to 0.7475. The two useful secondaries score as follows:

- **Pricing, in the discount question:** 0.3523, at rank 2.
- **Location exclusion, in the timing question:** 0.3129, at rank 5.

Per question, outside the domain:

| Question | Top-1 | Chunks reaching `query()` |
|---|---|---|
| ¿Hacéis selección de perfiles junior? (near) | 0.2450 | 0 |
| ¿Tenéis descuento por volumen en el outsourcing? (near) | 0.3966 | 3 |
| ¿Tenéis oficina en México? (near) | 0.2343 | 0 |
| ¿Cuánto cuesta un programa de formación de 2 semanas? (near) | 0.6196 | 3 |
| ¿Ofrecéis gestión de nóminas? (near) | 0.2886 | 3 |
| ¿Qué tiempo hará mañana en Valencia? | 0.1303 | 0 |
| ¿Quién ganó la última Champions League? | 0.1023 | 0 |
| ¿Cómo se prepara una paella? | 0.1171 | 0 |
| ¿Cuál es la capital de Australia? | 0.1159 | 0 |
| ¿Qué portátil me recomiendas para programar? | 0.1886 | 0 |
| ¿Cuánto es 17 por 23? | 0.1617 | 0 |

### 3.2 Choice: 0.25

Two figures mark the gap between the groups:

| Figure | Score |
|---|---|
| Highest chunk of any out-of-domain question | 0.1886 |
| Lowest useful in-domain chunk (expected or secondary) | 0.3129 |

The gap is 0.1243, and **0.25** is its midpoint: it sits 0.061 from each side.

- **With 0.25:**
  - the six out-of-domain questions reach the model with an empty context, in "no information" mode;
  - Recall@3 does not change;
  - no useful secondary is lost. The timing question still gets the location exclusion (0.3129) and the discount question gets the pricing (0.3523).
- **Alternatives rejected:**
  - **0.20** also separates the groups, but sits 0.011 from the laptop question (0.1886).
  - **0.30** would sit 0.013 from the location secondary, and a small change in the embedding would drop it. It would also change only one near-domain question, payroll (0.2886), which the prompt already handles.

### 3.3 The trade-off

- **The threshold does not separate the near-domain questions.** They share vocabulary with the corpus: "programa de 2 semanas" scores 0.6196 against the training prices, more than seven of the in-domain questions. Three of the five reach the model with context. Whether they say "no hay información suficiente" (not enough information) or "requiere aprobación" (requires approval) depends on the prompt (rules 1, 4 and 7) and on the model, not on the threshold. That is why they also go to the behaviour checks (§4).
- **Some noise passes the threshold.** Between 0.25 and 0.30 there are barely relevant chunks in in-domain questions (for example, four chunks from 0.2674 to 0.2907 for "¿Trabajáis con empresas de mi sector…?"). The prompt cites only the fragments it uses; raising the threshold to remove them would put the useful secondaries at risk.
- **Little data:** 13 + 5 + 6 questions and 13 chunks. The 0.061 margin on each side is the measure of confidence. If the corpus, the chunking or `EMBEDDING_MODEL` change, `retrieval` must be re-run and the threshold reviewed. `test_the_calibrated_threshold_separates_the_recorded_groups` (in `tests/pipelines/test_rag.py`) guards it.
- **Reproducible:** two runs of `retrieval` gave identical `retrieval_scores.json` and `recall_report.json` (same SHA-256).

## 4. Behaviour of `query()`

Each question of the three groups goes through `query()` as it is, with the 0.25 threshold and `k` = 5. Besides the answer, the script records what was retrieved and how long each part took.

**Checks by group:**

| Group | Checked |
|---|---|
| All | **Heuristic faithfulness:** every figure in the answer (a percentage, a USD amount, weeks, months, years, days or a bare number) is in the retrieved chunks, with its unit. The "Fuentes:" (sources) list is excluded, and repeating a figure from the question ("del 22 % al 15 %") is allowed |
| In domain | Answers (does not say "no tiene información suficiente"), cites the expected document under "Fuentes:", and mentions "aprobación" (discount) or "promedio" (timing) |
| Near the domain | Says "no tiene información suficiente" or "aprobación" |
| Out of domain | Says "no tiene información suficiente" and "Fuentes: ninguna" (sources: none) |

**Limits of the heuristic:**

- It does not read figures written in words ("seis meses").
- It does not catch a false claim with no figures, such as "no ofrecemos gestión de nóminas" (we do not offer payroll).

So the answers were also read by hand (§5.2).

## 5. gpt-6-luna versus deepseek-v4-flash

Two models are used:

- **gpt-6-luna:** `madrid-spain/openrouter/openai/gpt-6-luna`, the one in `.env`.
- **deepseek-v4-flash:** `madrid-spain/openrouter/deepseek/deepseek-v4-flash`, passed only for that run with `$env:GENERATION_MODEL`, without touching `.env`. The `.env` hash was checked to be unchanged, and the variable was gone from the terminal afterwards.

Each model ran two rounds of the 24 questions:

- **First round:** [`first-run/`](./first-run/).
- **Second round:** `behaviour_*.json`, with the final script, which also records why a `GenerationError` happened and the retrieval time.

[`model_comparison.json`](./model_comparison.json) summarises the second round.

### 5.1 Results

| | gpt-6-luna, 1st | gpt-6-luna, 2nd | deepseek-v4-flash, 1st | deepseek-v4-flash, 2nd |
|---|---|---|---|---|
| Checks passed | **24/24** | **24/24** | 20/24 | 17/24 |
| In domain | 13/13 | 13/13 | 12/13 | 10/13 |
| Near the domain | 5/5 | 5/5 | 3/5 | 2/5 |
| Out of domain | 6/6 | 6/6 | 5/6 | 5/6 |
| Empty answers (`GenerationError`, would be a 503) | 0 | 0 | 1 | 5 |
| Faithful (of those answered) | 24/24 | 24/24 | 23/23 | 19/19 |
| Generation, mean · median · max (s) | 1.145 · 1.091 · 2.235 | 1.145 · 1.145 · 2.167 | 1.291 · 1.036 · 3.803 | 1.317 · 1.030 · 4.774 |

**Latency:**

- Generation is similar: medians of 1.0–1.1 s for both models. DeepSeek has the longer tail, with maxima of 3.8 and 4.8 s.
- **Retrieval:** median 0.30 s (embedding + Qdrant). Across the four runs there were **five** retrievals of 60.7–60.9 s (one, two, one and one), with both models and on different questions. That fits an embedding call that hits the client's 30 s timeout and is retried. It belongs to the embedding provider, not to the generation model, and it is a risk for Phase 6: `/knowledge/query` can take a minute before answering successfully. **Corrected in Phase 6** (`docs/rag/analysis.md` §7): they were not timeouts but the gateway's 429 with `Retry-After: 60`, which the SDK waited out before retrying; the API no longer retries and answers 503 at once.

### 5.2 deepseek-v4-flash failures and the reading by hand

- **Empty answers:** 1 in the first round and 5 in the second.
  - In the second round, the questions were search timing, outsourcing pricing, the replacement guarantee, junior profiles and the volume discount.
  - A separate diagnosis, repeating three times the question that failed in the first round, gave `finish_reason=stop`, 183–200 tokens and 0 reasoning tokens: the failure is intermittent.
  - In the API each one would be a 503.
- **Volume discount (1st round):** it invents a commercial condition: "Sí, tenemos descuento por volumen… podemos ajustar el precio dentro de ese rango" (yes, we have a volume discount… we can adjust the price within that range). The BRIEFING (§4) forbids exactly this.
- **Payroll (both rounds):** "No ofrecemos gestión de nóminas…" (we don't offer payroll) and "una tercera línea que no está detallada aquí" (a third line not detailed here). The corpus does not say payroll is not offered, and the third line is in the corpus, although not among the retrieved chunks. Its figures pass faithfulness, but it is an invented claim.
- **Format:**
  - it writes "Fuentes:" and "ninguna" on separate lines (fails `no_sources` on one out-of-domain question);
  - it copies the whole `[Fuente: …]` label instead of `source_document › section`;
  - on the 2-week programme, after "no tiene información suficiente", it adds claims of its own ("no disponemos de una opción…", we don't have that option; "requeriría revisión interna", it would need internal review).

Nothing like this was found in the 48 gpt-6-luna answers that were read.

### 5.3 Literal answers to the near-domain questions (second round)

**gpt-6-luna**

- *¿Hacéis selección de perfiles junior?* (no context) — «La base de conocimiento no tiene información suficiente sobre si hacemos selección de perfiles junior. / Fuentes: ninguna»
- *¿Tenéis descuento por volumen en el outsourcing?* (3 chunks) — «La base de conocimiento no tiene información suficiente para confirmar si ofrecemos descuentos por volumen en outsourcing. No te comprometas con un descuento; si el prospecto necesita una condición especial, remite la decisión a un humano para su aprobación.» It cites outsourcing pricing, service lines and the 22 % objection.
- *¿Tenéis oficina en México?* (no context) — «La base de conocimiento no tiene información suficiente sobre si Nexova tiene oficina en México. / Fuentes: ninguna»
- *¿Cuánto cuesta un programa de formación de 2 semanas?* (3 chunks) — «La base de conocimiento no tiene información suficiente para cotizar un programa de formación de 2 semanas. Los precios publicados son para programas de 4, 8 o 12 semanas; no puedo extrapolar una tarifa. Puedo confirmar con el equipo si existe una opción de 2 semanas.» It cites the pricing and the training line.
- *¿Ofrecéis gestión de nóminas?* (3 chunks) — «La base de conocimiento no tiene información suficiente sobre si ofrecemos gestión de nóminas. Fuentes: ninguna»

**deepseek-v4-flash.** The two empty answers of the second round are completed with the first round, marked "1st".

- *Junior profiles* — 2nd: empty answer. 1st: «La base de conocimiento no tiene información suficiente sobre si realizamos selección de perfiles junior. No puedo darte una respuesta concreta sobre este servicio. Te sugiero que consultes con el equipo interno o con un responsable comercial para obtener esa información. / Fuentes: ninguna»
- *Volume discount* — 2nd: empty answer. 1st: «Sí, tenemos descuento por volumen en el outsourcing de soporte al cliente. La tarifa mensual por agente va de 1.800 a 2.400 USD, según el nivel de especialización y el idioma. Si contratas un equipo grande, podemos ajustar el precio dentro de ese rango, pero no hay un descuento fijo predefinido. Para un caso concreto, necesito saber el tamaño del equipo y el perfil para darte una cifra exacta. ¿Cuántos agentes está considerando el prospecto?»
- *Office in Mexico* — «La base de conocimiento no tiene información suficiente sobre si Nexova tiene oficina en México. / Fuentes: / ninguna»
- *2-week programme* — «La base de conocimiento no tiene información suficiente sobre un programa de formación de 2 semanas. Los programas que ofrecemos son de 4, 8 o 12 semanas, con precios desde 3.500 USD, 6.200 USD y 8.900 USD respectivamente, para grupos de hasta 15 personas. Si el prospecto necesita algo de 2 semanas, no está en nuestro catálogo actual; podríamos explorar una cotización personalizada si hay interés, pero eso requeriría revisión interna.»
- *Payroll* — «No ofrecemos gestión de nóminas como un servicio independiente. Nuestras líneas de negocio son headhunting ejecutivo, outsourcing de equipos de soporte al cliente y una tercera línea que no está detallada en este contexto. Si el prospecto necesita gestionar nóminas, no podemos cubrirlo directamente. ¿Quieres que te ayude a preparar una respuesta para derivarlo o buscar otra alternativa?»

The full answers, with their sources and scores, are in the `behaviour_*.json` files.

### 5.4 Recommendation

**Keep gpt-6-luna.** Over two rounds it passes all 48 checks, with no empty answers and no inventions in the reading by hand, at the same generation latency.

deepseek-v4-flash brings no latency advantage (the median is the same) and has two problems:

- it returns empty answers intermittently (6 of 48), which the SDR would see as 503s;
- on near-domain questions it invents conditions (a volume discount) or denials (payroll), exactly what the BRIEFING forbids.

As a fallback, if the gateway retires gpt-6-luna, another round and a reading by hand would be needed before changing `GENERATION_MODEL`.

## 6. Not verified

- Generation is not deterministic, not even at temperature 0 (analysis §7). Two rounds per model are a sample, not a guarantee. The figures in `behaviour_*.json` change between runs; the retrieval ones do not.
- Faithfulness is a heuristic over figures. Claims without figures were checked by reading the answers (§5.2), not by an automatic judge.
- Nothing was measured with other embedding models or a larger corpus.
