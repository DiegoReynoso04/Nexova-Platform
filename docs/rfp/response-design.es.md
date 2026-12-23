# Generación y evaluación de respuestas a RFP (Hito 9, Parte 2): diseño

> _English version: [response-design.md](./response-design.md)._

Cómo está hecho el ciclo que escribe y evalúa la sección de cada departamento. Decisiones y alternativas en [`response-analysis.es.md`](./response-analysis.es.md); cómo probarlo, en [`response-review.es.md`](./response-review.es.md); lo que recibe la Parte 3, en [`handoff-p3-contract.es.md`](./handoff-p3-contract.es.md); las rutas, en [`SPECS.md`](../../services/api/SPECS.md) Parte N.

## 1. Recorrido

1. La Parte 1 guarda el análisis y, en la misma transacción, deja el ticket en cola para la respuesta. Después publica `task_queue.rfp_response`, que lleva solo el `ticket_id`.
2. El worker reclama el ticket en una transacción: exige `analisis_completo` y `handoff_status = pending`, y lo pasa a `consumed` y `generando_borrador`. Si no puede, no hace nada.
3. El grafo [`rfp_response`](../../data/pipelines/rfp_response/) lee el handoff y lanza un ciclo por departamento activo, en paralelo.
4. Cada ciclo escribe un borrador, lo evalúa y lo corrige, con tres iteraciones como máximo.
5. Con todas las secciones terminadas, se guarda el paso a la Parte 3.

La entrada es solo el handoff. Ningún agente lee el PDF ni su Markdown (lo vigila [`test_rfp_architecture.py`](../../services/api/tests/test_rfp_architecture.py)).

## 2. Los grafos

Los dos diagramas salen de `draw_mermaid()` (`mermaid()` en [`graph.py`](../../data/pipelines/rfp_response/graph.py)).

**Grafo principal.** `assign` lanza con `Send` solo los departamentos activos.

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

**Ciclo de un departamento** (aquí, soporte; los otros dos tienen la misma forma con su propio generador). [`section_graph.py`](../../data/pipelines/rfp_response/section_graph.py)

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

`merge_evaluation` termina con `passed` o con `needs_human_review`: son dos salidas al mismo final y `draw_mermaid()` dibuja solo una.

| Nodo | Qué hace | Modelo |
|---|---|---|
| `load_handoff` | Lee el handoff, lo valida con su contrato y rechaza una versión desconocida. Carga las secciones ya empezadas | No |
| `assign` | Un encargo por departamento activo que no haya terminado | No |
| `retrieve_policies` | Busca en la base de conocimiento del Hito 7. Es una ayuda: si falla, se sigue sin ella | Solo embeddings |
| `generate_<dept>` | Escribe la sección. Uno por departamento: [`seleccion.py`](../../data/pipelines/rfp_response/generators/seleccion.py), [`capacitacion.py`](../../data/pipelines/rfp_response/generators/capacitacion.py), [`soporte.py`](../../data/pipelines/rfp_response/generators/soporte.py) | Sí |
| `readability`, `compliance` | Evaluadores en código | No |
| `relevance` | Evaluador con modelo, comprobado por código | Sí |
| `merge_evaluation` | Junta los tres, escribe el feedback, guarda la iteración y decide | No |
| `synthesize_p3` | Arma el paso a la Parte 3 | No |

**Paralelismo.** Los tres evaluadores escriben claves distintas del estado del subgrafo. `merge_evaluation` los espera y es el único que construye el `EvaluationResult`. Cada departamento es un subgrafo dentro de un nodo que captura su fallo: si uno falla, los demás terminan.

## 3. El generador

Recibe el encargo de su departamento (`key_aspects` y `open_questions` del handoff), el cliente, la moneda, las reglas del BRIEFING que le tocan y hasta tres apartados de la base de conocimiento. En una corrección recibe además su borrador anterior y el feedback.

- **Las preguntas abiertas las añade el código** al final («Pendiente de confirmar:»), así ninguna se pierde. Las que propone el modelo se filtran: no pueden traer cifras, otra moneda ni nombres de clientes.
- **El BRIEFING del Hito 9 manda sobre la base de conocimiento.** Antes de llegar al generador se quitan los párrafos con otra moneda y los que hablan de otras garantías ([`policies.py`](../../data/pipelines/rfp_response/policies.py)). Las tarifas de la base están en USD: a un cliente en EUR no se le da ningún importe ni se convierte nada.
- **El generador dice qué apartados ha usado.** Solo esos respaldan sus cifras.

## 4. Los evaluadores

Los tres ven solo el cuerpo de la sección, sin la lista de pendientes.

### Forma del resultado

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

`overall_pass` exige los tres. `rule_ids` son las reglas incumplidas; `checked_rule_ids`, todas las comprobadas. El feedback lo escribe el código ([`merge.py`](../../data/pipelines/rfp_response/merge.py)): una línea por problema, con la regla, lo que falta o la frase que sobra.

### Cumplimiento: reglas del BRIEFING §5

En código, sin modelo ([`compliance.py`](../../data/pipelines/rfp_response/compliance.py)). Ante la duda, la regla falla: es mejor que una persona mire un borrador correcto.

| `rule_id` | Departamentos | Qué comprueba |
|---|---|---|
| `guarantee-90-days` | Todos | Está la garantía de satisfacción de 90 días |
| `currency-by-hq` | Todos | Se cotiza en EUR (sede en España) o USD (Miami), y no aparece otra moneda. Sin sede confirmada, ninguna |
| `executive-search-min-15-days` | Selección | Ningún cierre de menos de 15 días hábiles. Un hito intermedio (shortlist, primeros candidatos) sí puede ser más corto |
| `support-sla-24h` | Soporte | Está el SLA de respuesta de 24 horas. «24/7» o «24 horas al día» no valen |
| `no-client-names` | Todos | No se nombra a otros clientes como referencia |
| `no-invented-figures` | Todos | Cada cifra está en el handoff, en el BRIEFING con ese mismo significado o en un apartado que el generador citó |

### Pertinencia

Un modelo dice, para cada aspecto que pide el cliente, si la sección lo cubre y con qué frase ([`relevance.py`](../../data/pipelines/rfp_response/relevance.py)). El código solo lo acepta si **cada frase** de la cita está en el borrador, tal cual, y si el borrador tiene las cifras del aspecto. Un aspecto que el modelo no menciona cuenta como no cubierto.

### Legibilidad

Índice de Fernández Huerta, la adaptación al español de Flesch, con los datos de `py-readability-metrics` ([`readability_check.py`](../../data/pipelines/rfp_response/readability_check.py)). Pasa con 50 o más, el límite de su banda «difícil», y hacen falta al menos 100 palabras. El consejo depende de la causa: frases largas o palabras largas.

## 5. Estados

**Del ticket.** `rfp_tickets.status` es la única fuente, en las Partes 1 y 2. Los estados de la Parte 2 continúan los de la Parte 1 y `validate_transition` rechaza cualquier otro salto ([`rules.py`](../../packages/shared/nexova_shared/rfp/rules.py)); un `CHECK` cierra los valores en la base.

```mermaid
stateDiagram-v2
    analisis_completo --> generando_borrador: el worker reclama el ticket
    generando_borrador --> en_evaluacion: llega el primer borrador a los evaluadores
    en_evaluacion --> en_evaluacion: todas pasan (handoff_p3_status = ready)
    en_evaluacion --> needs_human_review: alguna agota el límite (handoff_p3_status = ready)
```

- `en_evaluacion` se guarda **sin tilde**, como `analisis_completo`. La interfaz escribe «En evaluación» y, con el paso a la Parte 3 listo, «Evaluación completa».
- El ticket no vuelve atrás entre iteraciones: el detalle está en cada sección.
- Los estados de la Parte 3 no existen todavía.

**De cada sección** (`section_status`): `generating` → `evaluating` → `passed`, o vuelta a `generating`, o `needs_human_review`.

**Técnico** (`pipeline_state`): `queued`, `running` o `failed`, con el mecanismo de la Parte 1. Un fallo a mitad no cambia el estado de negocio.

## 6. Datos

Con `python -m app.modules.rfp.migrate` (idempotente). El único cambio sobre lo que ya existía es el `CHECK` de `rfp_tickets.status`, que ahora admite los estados de la Parte 2:

| Tabla | Qué se añade |
|---|---|
| `rfp_tickets` | `handoff_p3_status`, `handoff_p3_payload` |
| `rfp_department_sections` | `iteration`, `section_status`, `updated_at`. Ya existían y ahora se usan `draft_content` y `evaluation_results` |
| `rfp_pipeline_runs` | `pipeline` (`rfp_intake` o `rfp_response`) |
| `rfp_section_iterations` (nueva) | Una fila por ticket, departamento e iteración: borrador, fuentes, evaluación, duración y llamadas al modelo |

La sección guarda siempre lo último; la tabla nueva, el historial. `approval_status`, `approver` y `approved_at` siguen en `NULL`.

## 7. Fallos y reintentos

- **Un fallo técnico no gasta iteraciones.** Las demás secciones terminan y después la tarea falla. Si la causa es pasajera (429, timeout), la cola la repite.
- **Al repetir se retoma**, no se empieza: las secciones terminadas no se tocan y las demás siguen desde su última iteración guardada, con su feedback.
- **Qdrant caído** no es un fallo: se escribe sin la base de conocimiento.
- **Límites de la tarea:** 360 s de aviso y 420 s de corte. El worker espera 430 s antes de cerrarse.
- **Si no se puede publicar la tarea** al acabar el análisis, el ticket queda `failed`, a la vista, y se relanza con `rfp_tickets.py respond`.

## 8. Trace

Cada corrida guarda en `rfp_pipeline_runs` sus nodos en orden, con duración, departamento, iteración y resultado. Nunca prompts, borradores ni mensajes de error. Se lee con `rfp_tickets.py show <ticket_id>`.

## 9. Límites conocidos

- **No hay lista de clientes actuales.** Ninguna fuente los nombra y no se inventan: `CURRENT_CLIENT_NAMES` está vacía y Ventas tiene que completarla. Mientras tanto se detectan las fórmulas de referencia («clientes como X», «hemos trabajado con X»).
- **Las reglas son expresiones regulares.** Un texto raro puede dar un falso fallo, que acaba en revisión humana.
- **`no-invented-figures` no acepta cálculos,** ni los correctos: 12 agentes por la tarifa mínima es una cifra nueva y la tiene que dar una persona.
- **La pertinencia depende de un modelo:** la cita literal evita que dé por cubierto lo que no está, no que pase por alto un matiz.
