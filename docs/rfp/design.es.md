# Recepción y enrutamiento de RFPs: diseño

> _English version: [design.md](./design.md)._

Ventas sube el PDF de una solicitud de propuesta. El sistema decide si lo es, saca los datos del cliente y dice qué hay que pedir a cada departamento y a quién. Cómo se llegó a estas decisiones: [`analysis.es.md`](./analysis.es.md). Cómo probarlo: [`review.es.md`](./review.es.md).

## 1. Recorrido

```mermaid
sequenceDiagram
    participant V as Ventas (backoffice /rfp)
    participant A as API (services/api)
    participant D as PostgreSQL
    participant Q as Redis
    participant W as Worker (Celery)
    participant G as Grafo rfp_intake
    V->>A: POST /rfp/tickets (PDF)
    A->>A: valida y guarda data/raw/rfp/<id>.pdf
    A->>D: ticket en analizando, pipeline queued
    A->>Q: mensaje con ticket_id
    A-->>V: 202 + ticket_id
    Q->>W: task_queue.rfp_intake
    W->>D: reclama el ticket (running + run_id)
    W->>G: analiza
    G->>D: descartado o analisis_completo + handoff
    W->>D: trace de la corrida
    loop cada 3 s mientras está en análisis
        V->>A: GET /rfp/tickets
    end
```

| Pieza | Dónde | Qué hace |
|---|---|---|
| Interfaz | `uis/backoffice` → `/rfp` | Sube, lista y muestra. Solo habla con la API |
| Rutas | `services/api/app/modules/rfp/` | Guardan, encolan y leen. No importan el grafo |
| Cola | `services/task_queue/rfp.py` | Ejecuta la tarea en el worker que ya existía (DEV-55), con sus reintentos |
| Grafo | `data/pipelines/rfp_intake/` | Los agentes. Sin relación con el grafo del agente de soporte ni con el RAG |
| Vocabulario | `packages/shared/nexova_shared/rfp/` | Departamentos, responsables, estados y moneda, una sola vez |
| Mantenimiento | `scripts/rfp_tickets.py` | Listar, ver el trace, reprocesar y recuperar |

## 2. El grafo `rfp_intake`

Generado con `draw_mermaid()` sobre el grafo compilado:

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

| Nodo | Modelo | Qué hace | Qué comprueba el código |
|---|---|---|---|
| `convert` | — | PDF → Markdown con MarkItDown; lo guarda y lo parte en fragmentos (`F1`, `F2`…) | Un PDF ilegible o sin texto es un fallo, no un descarte |
| `classify` | 1 llamada | ¿Es un cliente que pide una propuesta? | Solo descarta con una confianza ≥ 0,7; por debajo, sigue con una pregunta abierta |
| `discard` | — | Guarda el motivo y cierra el ticket | |
| `extract_metadata` | 1 llamada | Cliente, sede, servicios, alcance, plazo, presupuesto y referencia | Cada dato tiene que estar en el documento. La moneda la pone el código según la sede |
| `readability` | — | Flesch-Kincaid, Gunning Fog y Flesch | Menos de 100 palabras → `null` con el motivo |
| `orchestrate` | 1 llamada | Qué departamentos hacen falta y con qué fragmentos | Solo los tres del BRIEFING, y solo con un servicio y un fragmento que lo pida |
| `worker_*` | 1 por departamento, en paralelo | Aspectos clave y preguntas abiertas de su departamento | Cada cifra está en los fragmentos que cita; si no, pasa a pregunta abierta sin repetirla |
| `synthesize` | 1 llamada | Resumen y qué pedir a quién | Sin cifras nuevas; el responsable lo pone el código; si el texto no vale, uno fijo |
| `persist_and_handoff` | — | Guarda todo en una transacción y deja el handoff listo | |

**Orchestrator-worker-synthesizer:** `orchestrate` lanza con `Send` un worker por departamento activo. Cada uno tiene su propio prompt y recibe un estado propio (`WorkerState`) con los metadatos comunes y **sus** fragmentos: no ve el documento ni lo de los demás. `synthesize` espera a todos. Si ningún departamento cubre lo que se pide, el grafo salta directamente al sintetizador y el resumen lo dice.

**Contradicciones:** los workers devuelven también los hechos comunes que leen (fecha de inicio, plazo y presupuesto). `conflicts.py` los compara entre sí y con los metadatos, y lista las diferencias. No decide quién tiene razón.

**El documento es dato, no instrucción:** va delimitado en el prompt, la salida se valida contra un esquema cerrado y ningún agente tiene herramientas. Una salida no válida se pide una vez más con el error; a la segunda, el análisis falla con `invalid_agent_output`.

## 3. Datos

En PostgreSQL (la base de `DATABASE_URL`). Las crea `python -m app.modules.rfp.migrate`, nunca el arranque.

```mermaid
erDiagram
    rfp_tickets ||--o| rfp_metadata : "1:1"
    rfp_tickets ||--o{ rfp_department_sections : "una por departamento"
    rfp_tickets ||--o{ rfp_pipeline_runs : "una por corrida"
    rfp_tickets {
        uuid ticket_id PK
        string rfp_id "referencia del documento"
        string status "estado de negocio"
        string pipeline_state "estado técnico"
        int pipeline_attempts
        uuid pipeline_run_id "dueña del ticket"
        string last_error_cause
        string handoff_status
        jsonb handoff_payload
    }
    rfp_metadata {
        uuid ticket_id PK
        bool is_rfp
        float classification_confidence
        string client_hq
        string currency "CHECK: la de la sede"
        jsonb readability
        int markdown_tokens_estimated
    }
    rfp_department_sections {
        uuid ticket_id PK
        string department_id PK
        jsonb key_aspects
        jsonb open_questions
        jsonb source_excerpts
        text draft_content "Partes 2 y 3, hoy NULL"
    }
    rfp_pipeline_runs {
        uuid run_id PK
        uuid ticket_id FK
        string outcome
        jsonb trace
    }
```

El PDF y su Markdown están en `data/raw/rfp/<ticket_id>.pdf` y `.md`, fuera de git. El contrato con la Parte 2 está en [`handoff-contract.es.md`](./handoff-contract.es.md), y su diseño, en [`response-design.es.md`](./response-design.es.md).

## 4. Dos estados, no uno

```mermaid
stateDiagram-v2
    [*] --> analizando : subida
    analizando --> descartado : no es una RFP
    analizando --> analisis_completo : el sintetizador termina
    state analizando {
        [*] --> queued
        queued --> running : el worker reclama
        running --> queued : fallo transitorio, se reintenta
        running --> failed : fallo definitivo
        failed --> queued : reproceso
    }
```

- **`status`** es lo que entiende Ventas, con los tres valores de la Parte 1; la Parte 2 lo continúa en la misma columna.
- **`pipeline_state`** dice cómo va el trabajo. Un fallo técnico deja `analizando` + `failed`: no se disfraza de descarte ni se pierde.
- **Reintentos:** 429, timeouts, errores del proveedor y de la base, hasta cuatro intentos en total. Con un 429 se espera lo que pide el proveedor (60 s).
- **Corridas que se pisan:** cada una escribe solo si `pipeline_run_id` sigue siendo el suyo. Un mensaje repetido sobre un ticket terminado no hace nada.
- **Un proceso muerto** deja el ticket en `running`. Pasados 15 minutos, la siguiente tarea o el arranque del worker lo pasa a `failed` con la causa `stale`.
- **Límites:** 240 s de aviso y 300 s de corte por tarea. Una RFP tarda unos 20 s.

## 5. Trazabilidad

Cada corrida deja una fila en `rfp_pipeline_runs`: nodos en orden, cuándo empezó cada uno, cuánto duró, departamentos, llamadas al modelo por agente y errores (clase y causa). Nunca contenido del documento. Se lee con `scripts/rfp_tickets.py show <ticket_id>` y, resumida, en el detalle del ticket. LangSmith está apagado en el código.

## 6. Coste

`rfp_metadata` guarda caracteres, palabras, tokens estimados (caracteres ÷ 4) y legibilidad de cada documento. La legibilidad es un indicador de lo denso que es un texto; sus fórmulas son para inglés, así que en un texto en español solo sirve para comparar. Una RFP cuesta entre cinco y siete llamadas al modelo, según sus departamentos; un descarte, una.

## 7. Límites conocidos

- Un PDF escaneado no tiene texto y falla con `empty_document`: no hay OCR.
- Los agentes leen los primeros 60 000 caracteres. Si el documento es más largo, queda una pregunta abierta que lo dice.
- El tamaño máximo de la subida es el de la API (`MAX_UPLOAD_BYTES`, 1 MiB por defecto).
- El mismo PDF subido dos veces son dos tickets.
- Reprocesar es una orden de terminal, no un botón.
