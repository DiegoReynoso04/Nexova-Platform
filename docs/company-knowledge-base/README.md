# Nexova knowledge base (RAG corpus, Milestone 7)

> _Versión en español: [README.es.md](./README.es.md)._

The four source documents that `setup()` indexes into the Qdrant collection `nexova_knowledge`, as the milestone BRIEFING asks ([`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md), §2). They are the only source of the sales assistant's answers: whatever is not here, the assistant does not know.

| File | Content (BRIEFING §2) | `source_document` in Qdrant |
|---|---|---|
| [`nexova-service-lines.es.md`](./nexova-service-lines.es.md) | Service lines | `service-lines` |
| [`nexova-pricing-model.es.md`](./nexova-pricing-model.es.md) | Pricing model | `pricing-model` |
| [`nexova-hiring-process-sla.es.md`](./nexova-hiring-process-sla.es.md) | Hiring process SLA | `hiring-process-sla` |
| [`nexova-objection-handling.es.md`](./nexova-objection-handling.es.md) | Handling common prospect objections | `objection-handling` |

## Origin

- **Repository:** [`4GeeksAcademy/ai-engineering-syllabus`](https://github.com/4GeeksAcademy/ai-engineering-syllabus), folder [`content/contexts/00-general-contexts/nexova/`](https://github.com/4GeeksAcademy/ai-engineering-syllabus/tree/48e21bb4c45a4101abb09cff8e6e0ad941c87847/content/contexts/00-general-contexts/nexova).
- **Commit:** `48e21bb4c45a4101abb09cff8e6e0ad941c87847` (2026-08-11), the last one touching that folder. On 2026-12-09 the syllabus `main` head was `97e860a0bce239087ad26d065eaf3696c2d5bded`, with the same four files.
- **Copy date:** 2026-12-09.
- **Only the `.es.md` versions:** the BRIEFING lists only those and the payload fixes `language = "es"`. The syllabus `.en.md` files are not copied.

## Unedited copy

The files are exact copies: nothing is corrected or reformatted, even where a sentence could be better. Checked when copying them: each file's git blob SHA matches the syllabus one.

| File | Blob SHA (git) |
|---|---|
| `nexova-service-lines.es.md` | `dc8ec46fc7e2d98fcdbaee262d948d9302086a56` |
| `nexova-pricing-model.es.md` | `b879219f6b65c2a668b95390106966feed7d8c58` |
| `nexova-hiring-process-sla.es.md` | `513da147e14ddc33e30280f989e694c969bf8be8` |
| `nexova-objection-handling.es.md` | `ca8e50f0b9d9642ea9ad3b4112f46e98cdad449f` |

To check it again, from the repository root:

```powershell
git ls-files -s docs/company-knowledge-base
```

The SHA column must match the table. `git ls-files -s` reads the index, so the CRLF that Windows puts in the working copy (`core.autocrlf`) does not change it. If the syllabus changes, copy the files again, update this README and its table and run `setup()` again.

## What does not go here

Neither this README nor any file other than the four in the table is indexed. `setup()` loads only the four names from the BRIEFING, not a folder pattern.
