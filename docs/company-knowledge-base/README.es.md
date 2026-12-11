# Base de conocimiento de Nexova (corpus del RAG, Hito 7)

> _English version: [README.md](./README.md)._

Los cuatro documentos fuente que indexa `setup()` en la colección de Qdrant `nexova_knowledge`, tal como los pide el BRIEFING del hito ([`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md), §2). Son la única fuente de las respuestas del asistente de ventas: lo que no esté aquí, el asistente no lo sabe.

| Archivo | Contenido (BRIEFING §2) | `source_document` en Qdrant |
|---|---|---|
| [`nexova-service-lines.es.md`](./nexova-service-lines.es.md) | Líneas de Servicio | `service-lines` |
| [`nexova-pricing-model.es.md`](./nexova-pricing-model.es.md) | Modelo de Tarifas | `pricing-model` |
| [`nexova-hiring-process-sla.es.md`](./nexova-hiring-process-sla.es.md) | SLA del Proceso de Contratación | `hiring-process-sla` |
| [`nexova-objection-handling.es.md`](./nexova-objection-handling.es.md) | Manejo de Objeciones Comunes de Prospectos | `objection-handling` |

## Origen

- **Repositorio:** [`4GeeksAcademy/ai-engineering-syllabus`](https://github.com/4GeeksAcademy/ai-engineering-syllabus), carpeta [`content/contexts/00-general-contexts/nexova/`](https://github.com/4GeeksAcademy/ai-engineering-syllabus/tree/48e21bb4c45a4101abb09cff8e6e0ad941c87847/content/contexts/00-general-contexts/nexova).
- **Commit:** `48e21bb4c45a4101abb09cff8e6e0ad941c87847` (2026-08-11), el último que toca esa carpeta. El 2026-12-09 la cabeza de `main` del syllabus era `97e860a0bce239087ad26d065eaf3696c2d5bded`, con los mismos cuatro archivos.
- **Fecha de copia:** 2026-12-09.
- **Solo las versiones `.es.md`:** el BRIEFING lista solo esas y el payload fija `language = "es"`. Las `.en.md` del syllabus no se copian.

## Copia sin editar

Los archivos son copias exactas: no se corrige ni se reformatea nada, aunque una frase parezca mejorable. Comprobado al copiarlos: el SHA de blob de git de cada archivo coincide con el del syllabus.

| Archivo | Blob SHA (git) |
|---|---|
| `nexova-service-lines.es.md` | `dc8ec46fc7e2d98fcdbaee262d948d9302086a56` |
| `nexova-pricing-model.es.md` | `b879219f6b65c2a668b95390106966feed7d8c58` |
| `nexova-hiring-process-sla.es.md` | `513da147e14ddc33e30280f989e694c969bf8be8` |
| `nexova-objection-handling.es.md` | `ca8e50f0b9d9642ea9ad3b4112f46e98cdad449f` |

Para comprobarlo de nuevo, desde la raíz:

```powershell
git ls-files -s docs/company-knowledge-base
```

La columna del SHA tiene que coincidir con la tabla. `git ls-files -s` lee el índice, así que el CRLF que Windows pone en la copia de trabajo (`core.autocrlf`) no la cambia. Si el syllabus cambia, se copia de nuevo, se actualizan este README y su tabla y se vuelve a ejecutar `setup()`.

## Qué no va aquí

Ni este README ni ningún otro archivo que no sea uno de los cuatro de la tabla se indexa. `setup()` carga solo los cuatro nombres del BRIEFING, no un patrón de la carpeta.
