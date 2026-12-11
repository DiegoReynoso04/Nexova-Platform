# Diseño del RAG de ventas de Nexova (Hito 7)

> _English version: [rag-design.md](./rag-design.md)._

Este documento explica la base de conocimiento de ventas sin necesidad de leer el código: de dónde salen los datos, cómo se parten, cómo se buscan y cómo se redacta la respuesta.

- **Requisitos:** el BRIEFING del hito ([`docs/training-rag/milestone-7-rag-knowledge-base.md`](../training-rag/milestone-7-rag-knowledge-base.md)).
- **Decisiones, con fecha:** [`analysis.es.md`](./analysis.es.md) (§4 decisiones A–H y §7 registro por fase).
- **Guía para revisar el hito paso a paso:** [`review.es.md`](./review.es.md).

**Para qué sirve.** Los SDRs y account managers de Nexova preguntan antes o durante una llamada («¿cuánto cuesta un programa de formación de 8 semanas?», «¿qué pasa si la terna no me convence?»). El sistema responde con las líneas de servicio, las tarifas, el proceso y los plazos, y el manejo de objeciones. Cada respuesta dice de qué fragmento sale.

**Piezas:**

| Pieza | Archivo | Responsabilidad única |
|---|---|---|
| Corpus | [`docs/company-knowledge-base/`](../company-knowledge-base/) | Los cuatro documentos fuente (`nexova-*.es.md`) |
| Chunking | [`data/process/knowledge_chunking.py`](../../data/process/knowledge_chunking.py) | Texto Markdown → chunks con `section`. Puro: librería estándar y sin E/S |
| `embed()` y `setup()` | [`data/pipelines/knowledge_index.py`](../../data/pipelines/knowledge_index.py) | `embed()`: texto → vector. `setup()`: corpus → colección `nexova_knowledge` |
| `retrieve()`, `generate_answer()` y `query()` | [`data/pipelines/knowledge_rag.py`](../../data/pipelines/knowledge_rag.py) | Buscar; redactar; componer las dos |
| Endpoint | [`services/api/app/modules/knowledge/`](../../services/api/app/modules/knowledge/) | `POST /knowledge/query` solo llama a `query()` (contrato en [`services/api/SPECS.md`](../../services/api/SPECS.md) Parte K) |
| Interfaz | [`uis/backoffice`](../../uis/backoffice/) → `/knowledge` | Pregunta y respuesta en texto plano (reglas en [`uis/backoffice/CLAUDE.md`](../../uis/backoffice/CLAUDE.md)) |
| Eval | [`data/pipelines/knowledge_eval.py`](../../data/pipelines/knowledge_eval.py) + [`data/eval/`](../../data/eval/) | Recall@3, calibración del umbral y comportamiento |

## 1. Proceso de extremo a extremo

**Indexación** (una vez, y de nuevo tras cambiar el corpus, el chunking o `EMBEDDING_MODEL`):

1. `setup()` lee los cuatro `nexova-*.es.md` de `docs/company-knowledge-base/` (los `README*` no).
2. `knowledge_chunking` parte cada documento en unidades semánticas (§2): 13 chunks.
3. Para cada chunk, `embed(section + línea en blanco + texto)` con `EMBEDDING_MODEL`. Se calculan **todos** antes de tocar Qdrant: si el proveedor falla, la colección anterior queda intacta.
4. Se borra y se crea la colección `nexova_knowledge` (coseno, con la dimensión de los vectores reales: 1024).
5. Se escriben 13 puntos con IDs `uuid5` deterministas y el payload `company`, `source_document`, `section`, `language`, `chunk_index` y `text` (§4).

**Consulta** (`POST /knowledge/query` → `query(question)`):

1. La API valida el token y el body (`question` de 1 a 500 caracteres tras quitar los espacios de los extremos; si no, 422).
2. `retrieve()` calcula `embed(question)` con el **mismo** `embed()` y `EMBEDDING_MODEL` que la indexación.
3. Qdrant devuelve hasta `k` = 5 puntos con `company = nexova` y score ≥ `min_score` = 0.25. Pueden ser menos de 5, o ninguno.
4. `query()` registra en el log del servidor cuántos chunks llegaron y el score y la cita de cada uno (nunca el texto de la pregunta ni el de los chunks).
5. `generate_answer()` arma el mensaje: el prompt de sistema (§5) y, en el mensaje del usuario, el CONTEXTO (cada chunk con su etiqueta `[Fuente: source_document › section]`) y la pregunta. Sin chunks, el CONTEXTO dice que está vacío y **también se llama al modelo**, que responde en modo «sin información».
6. `GENERATION_MODEL` (temperatura 0.1, hasta 900 tokens) redacta la respuesta y la termina con «Fuentes:». Una respuesta vacía o cortada es un error, nunca un 200.
7. La API devuelve `{"answer": "…"}`, solo esa clave, con `Cache-Control: no-store`. Si falla Qdrant, el proveedor o la generación, 503 con un mensaje en español sin detalles y el error en el log (`core/errors.py`).
8. La interfaz `/knowledge` muestra la respuesta como texto plano, respetando los saltos de línea.

```mermaid
flowchart TD
    subgraph Indexación["Indexación: setup()"]
        A["docs/company-knowledge-base/<br/>4 documentos nexova-*.es.md"] --> B["knowledge_chunking<br/>13 chunks con section"]
        B --> C["embed(section + texto)<br/>EMBEDDING_MODEL, 1024 dim."]
        C --> D[("Qdrant · nexova_knowledge<br/>coseno · IDs uuid5 · payload")]
    end
    subgraph Consulta["Consulta: query()"]
        U["SDR en /knowledge"] -->|"POST /knowledge/query<br/>(token)"| R["router de la API<br/>solo llama a query()"]
        R --> E["retrieve(): embed(pregunta)<br/>mismo embed() y modelo"]
        E -->|"k=5 · score ≥ 0.25<br/>company = nexova"| D
        D -->|"0 a 5 chunks + score"| G["generate_answer()<br/>prompt de sistema + CONTEXTO"]
        G -->|"GENERATION_MODEL<br/>temperatura 0.1"| L["respuesta + «Fuentes:»"]
        L -->|"200 {answer}"| U
        E -. "error de Qdrant o proveedor" .-> X["503 en español<br/>+ log del servidor"]
        G -. "vacía, cortada o timeout" .-> X
    end
```

**Tiempos.** Cada llamada tiene su límite: conexión 2 s, embedding 4 s, Qdrant 3 s y generación 12 s. El peor caso de una consulta es ≈ 23 s y la interfaz espera 30 s. La API no reintenta: el gateway responde 429 con `Retry-After: 60` tras unas 40 llamadas seguidas, y el SDK se quedaría esperando ese minuto. Los scripts por lotes (`setup()`, la eval) sí reintentan dos veces. Medición en [`analysis.es.md`](./analysis.es.md) §7 (Fase 6).

## 2. Chunking

**El corpus.** Los cuatro documentos son muy cortos (de 0,9 a 1,3 KB) y solo tienen el encabezado `#` del título, sin `##`. Su estructura está en otras marcas: una lista numerada (`service-lines`), bloques con una etiqueta terminada en «:» (`pricing-model`), una lista de plazos seguida de párrafos (`hiring-process-sla`) y pares objeción–respuesta (`objection-handling`).

**La estrategia: un chunk por unidad semántica, con su regla y sus condiciones.** No se usa tamaño fijo ni solapamiento: con documentos de unos 1000 caracteres, un corte por tamaño separaría una cifra de su condición. `knowledge_chunking` reconoce las unidades por la **forma** del bloque (ítem numerado, etiqueta con «:», objeción entre comillas, párrafo), no por el nombre del documento.

- **Reglas que no se separan:**
  - el 22 % va con la facturación 30/30/40 y la garantía de reemplazo de 6 meses;
  - los plazos del SLA van con el párrafo que dice que son promedios;
  - cada objeción va con su respuesta y su condición (feedback específico, 2 años de relación, aprobación de Marcos Ibáñez o de Finanzas).
- **El contexto común se repite:** la frase de entrada y el cierre de `service-lines` («cada línea se contrata de forma independiente») se unen a **cada** uno de los tres ítems. Unido solo al último, una pregunta sobre contratar solo headhunting no lo recuperaría.
- **`section` = ruta de títulos literales:** el `#` del documento, « › » y el título literal de la unidad (la etiqueta antes de «:», el nombre del ítem o la objeción). Un párrafo sin título usa sus primeras palabras literales. Nunca un título inventado. Ejemplo: `Modelo de Tarifas › Formación corporativa`.
- **Lo que se vectoriza** es `section` + línea en blanco + texto: la ruta aporta el tema a un texto que a veces no lo nombra. El payload guarda el texto literal, sin la ruta.

**Resultado real** (`setup()` sobre el corpus versionado; caracteres del texto de cada chunk, sin la ruta):

| `source_document` | Chunks | Caracteres por chunk | Unidades |
|---|---|---|---|
| `service-lines` | 3 | 426 · 438 · 363 | Headhunting ejecutivo y de mandos medios · Outsourcing de equipos de soporte al cliente · Formación corporativa en habilidades blandas y liderazgo |
| `pricing-model` | 3 | 350 · 381 · 374 | Headhunting ejecutivo · Outsourcing de soporte al cliente · Formación corporativa |
| `hiring-process-sla` | 3 | 458 · 242 · 180 | Plazos por tipo de búsqueda con «son promedios» · Escalada a las 4 semanas · Exclusión geográfica |
| `objection-handling` | 4 | 305 · 302 · 268 · 329 | Las cuatro objeciones, cada una con su respuesta |
| **Total** | **13** | 180 a 458 | |

La tabla con lo que mantiene junto cada chunk está en [`analysis.es.md`](./analysis.es.md) §3.1. Lo comprueba `data/process/tests/test_knowledge_chunking.py`: recuentos, títulos literales, ninguna línea perdida ni reescrita y cada regla con su condición.

## 3. Embeddings

| | Valor |
|---|---|
| Modelo de embeddings (`EMBEDDING_MODEL`) | `madrid-spain/openrouter/perplexity/pplx-embed-v1-0.6b` |
| Modelo de generación (`GENERATION_MODEL`) | `madrid-spain/openrouter/openai/gpt-6-luna` |
| Proveedor | El gateway de modelos de 4Geeks para los alumnos de AI Engineering, compatible con OpenAI: `LLM_BASE_URL=https://llm.4geeks.ai` y `LLM_API_KEY` (la clave, solo en el `.env`). Los dos IDs salen del panel de alumno de 4Geeks, con el prefijo `madrid-spain` de la cohorte. SDK `openai` |
| Dimensión | 1024, medida con una llamada real. El código no la fija: `setup()` la saca de los vectores reales |
| Distancia en Qdrant | Coseno (`Distance.COSINE`) |
| `top_k` / `min_score` | 5 / 0.25 (`RAG_TOP_K`, `RAG_MIN_SCORE`) |

- **Dos modelos distintos, comprobado en el código:** `embed()` falla si `EMBEDDING_MODEL` y `GENERATION_MODEL` coinciden, y `generate_answer()` nunca usa `EMBEDDING_MODEL` (tests en `tests/pipelines/test_rag.py`).
- **Uso consistente de `embed()`:** una sola función para indexar y para consultar, con el mismo modelo y el mismo cliente. La forma del texto es distinta a propósito: al indexar, `section` + texto (el tema y el contenido); al consultar, la pregunta tal cual. No se aplica otro preprocesado: ni minúsculas, ni quitar acentos, ni traducir. El corpus y las preguntas están en español.
- **Normalización:** el código no normaliza. El proveedor devuelve vectores sin normalizar (norma 5,37 en una medición del 2026-12-11), y Qdrant, con distancia coseno, los normaliza al guardarlos: los 13 puntos guardados tienen norma 1,0. El score que devuelve `retrieve()` es la similitud coseno.
- **`min_score` = 0.25, calibrado** con 24 preguntas: 13 del dominio, 5 cercanas al dominio y 6 fuera de dominio ([`data/eval/rag/evaluation_report.es.md`](../../data/eval/rag/evaluation_report.es.md) §3):
  - el chunk más alto de una pregunta fuera de dominio puntúa 0.1886, y el chunk útil más bajo del dominio, 0.3129 (la exclusión geográfica en «¿cuánto tarda una búsqueda?»);
  - 0.25 es el punto medio de ese hueco, a 0.061 de cada lado. 0.20 quedaba a 0.011 del ruido y 0.30, a 0.013 de un chunk útil;
  - con 0.25, las seis preguntas fuera de dominio llegan al modelo sin contexto y Recall@3 no cambia.
  - **Lo que el umbral no separa:** tres de las cinco preguntas cercanas al dominio llegan con contexto, porque comparten vocabulario (el «programa de 2 semanas» puntúa 0.6196 contra las tarifas de formación). Que respondan «no hay información suficiente» lo decide el prompt, no el umbral.
  - Si cambia el corpus, el chunking o `EMBEDDING_MODEL`, hay que repetir la calibración. Lo vigila `test_the_calibrated_threshold_separates_the_recorded_groups`.

## 4. Idempotencia de `setup()`

- **La colección se recrea** en cada ejecución: no queda ningún punto de un chunking anterior.
- **Los IDs son deterministas:** `uuid5(uuid5(NAMESPACE_URL, "nexova-platform/nexova_knowledge"), "<source_document>:<chunk_index>")`. Dos ejecuciones escriben los mismos puntos.
- **Embeddings antes de tocar Qdrant:** un fallo del proveedor deja la colección anterior intacta.
- **Comprobado:** dos ejecuciones seguidas contra el Qdrant de Compose dan 13 chunks y 13 puntos ([`analysis.es.md`](./analysis.es.md) §7, Fase 2; se repite en la Fase 9). Los tests lo comprueban con dobles, sin red.

## 5. Prompt de generación

Está en `SYSTEM_PROMPT` de [`knowledge_rag.py`](../../data/pipelines/knowledge_rag.py).

- **Audiencia:** los SDRs y account managers de Ventas, antes o durante una llamada con un prospecto.
- **Voz:** la de un vendedor de Nexova: con seguridad, orientado a cerrar y breve, para que el SDR pueda trasladar la respuesta al prospecto; cuando tiene sentido, propone el siguiente paso comercial.
- **Reglas** (resumidas; vienen del BRIEFING §1, §4 y §6):
  1. Solo la información del CONTEXTO. Ninguna cifra, plazo o condición distinta de la del CONTEXTO.
  2. Si hay cifras distintas para casos distintos, decir a qué caso corresponde cada una y no combinarlas. Se añadió porque varias respuestas mezclaban los plazos del SLA con el «6 a 8 semanas» de `service-lines`.
  3. Redactar con sus palabras, sin pegar fragmentos enteros.
  4. Nunca ofrecer ni insinuar un descuento sobre el 22 %. Lo que no está en el CONTEXTO (bajar al 15 %) requiere aprobación de un humano.
  5. Los plazos son promedios, nunca garantías; la única garantía contractual es el reemplazo de 6 meses.
  6. Transparencia con los clientes de la competencia.
  7. Sin contexto, o con un contexto que no responde: «La base de conocimiento no tiene información suficiente sobre …», sin inventar nada.
  8. Terminar con «Fuentes:» y una línea por fragmento usado (`source_document › section`), o «Fuentes: ninguna».
  9. Español y texto plano, sin Markdown.
- **Temperatura 0.1, fija:** el gateway no es determinista ni con 0.0 (tres respuestas distintas en tres llamadas). Una temperatura baja reduce la variación; la fidelidad la sostienen las reglas y la eval.
- **Citas:** un título de más de 12 palabras se acorta en la cita a sus 8 primeras + «…» (hoy, los dos párrafos sin título del SLA). El payload no cambia.

## 6. Resultados de la eval

Ejecutada el 2026-12-10 UTC; detalle en [`data/eval/rag/evaluation_report.es.md`](../../data/eval/rag/evaluation_report.es.md) y comandos en [`data/eval/README.es.md`](../../data/eval/README.es.md).

| Medida | Resultado |
|---|---|
| Preguntas del dominio ([`data/eval/test-queries.json`](../../data/eval/test-queries.json)) | 13, que cubren los cuatro documentos |
| Recall@3 sin umbral / con 0.25 | **100 %** (13/13) / **100 %** (13/13). El BRIEFING pide ≥ 80 % |
| Recall@1 | 92,3 % (12/13) |
| Score del chunk esperado | mín. 0.3805 · mediana 0.6175 · máx. 0.7475 |
| Comportamiento con gpt-6-luna (24 preguntas, dos rondas) | 24/24 y 24/24 |
| Comportamiento con deepseek-v4-flash | 20/24 y 17/24 |

- **Contexto de la cifra:** con 13 chunks, tres resultados son el 23 % del corpus, así que el 100 % es una prueba fácil. Por eso se informa también Recall@1 y el score del chunk esperado. No hizo falta iterar el chunking.
- **Comportamiento:** las preguntas del dominio responden y citan el documento esperado; la del descuento menciona la aprobación y la del plazo, el promedio. Las cercanas dicen que no hay información o que requiere aprobación, y las de fuera de dominio, «no tiene información suficiente» y «Fuentes: ninguna». Además, toda cifra de la respuesta está en los chunks recuperados (faithfulness heurística de cifras).

**gpt-6-luna frente a deepseek-v4-flash** (a petición del usuario; el segundo modelo, solo en esa ejecución, sin tocar el `.env`):

| | gpt-6-luna | deepseek-v4-flash |
|---|---|---|
| Comprobaciones (dos rondas) | 48/48 | 37/48 |
| Respuestas vacías | 0 | 6 de 48, intermitentes (serían un 503 para el SDR) |
| Lectura a mano de las cercanas | Sin invenciones | Inventó un descuento por volumen en outsourcing y negó la gestión de nóminas sin respaldo |
| Mediana de la generación | 1,0–1,1 s | 1,0–1,1 s (máximos de 3,8 y 4,8 s) |

**Se mantiene gpt-6-luna.** Si el gateway lo retira (ya pasó con otro modelo de su lista), cambiar de modelo exige otra ronda de `behaviour` y la lectura a mano.

## 7. Límites y lo no verificado

- **Corpus diminuto:** 13 chunks. Recall@3 es fácil, el umbral se calibró con 24 preguntas, y el margen de 0.061 por lado es la medida de la confianza.
- **La generación no es determinista** ni a temperatura 0: dos rondas por modelo son una muestra, no una garantía.
- **La faithfulness es una heurística de cifras:** no lee cifras escritas con letras ni detecta una afirmación falsa sin cifras. Las respuestas se leyeron también a mano.
- **Las preguntas cercanas al dominio** pasan el umbral: depende del prompt y del modelo que digan «no hay información suficiente».
- **Proveedor:** el límite de frecuencia del gateway (429 tras unas 40 llamadas seguidas) llega a la API como un 503 «espera un minuto». Si retira un modelo, la API responde 503 hasta que se cambie `GENERATION_MODEL` en el `.env` y se recree `api`.
- **Sin verificar:**
  - otros modelos de embeddings, un corpus mayor o una carga concurrente real;
  - el tema oscuro de `/knowledge`: el backoffice no tiene ninguno.

## 8. Cómo lo reutilizará el agente LangGraph

`query()` es solo `retrieve()` + `generate_answer()`, así que un agente posterior puede llamar a cada paso por separado como nodos de un grafo, sin pasar por la API:

```python
from knowledge_rag import retrieve, generate_answer

def retrieve_node(state):          # nodo de recuperación
    return {"chunks": retrieve(state["question"], k=5)}

def answer_node(state):            # nodo de redacción
    return {"answer": generate_answer(state["question"], state["chunks"])}
```

- **`retrieve(query, *, k, min_score)`** devuelve dicts con el payload (`source_document`, `section`, `chunk_index`, `text`…) y el `score`, de mayor a menor. Un agente puede decidir con eso: volver a preguntar con otra formulación si la lista está vacía, filtrar por `source_document` o mezclar el contexto con otras herramientas.
- **`generate_answer(question, context)`** acepta cualquier lista de chunks con esa forma, también vacía (responde en modo «sin información»).
- **Errores:** los dos propagan las excepciones del proveedor y de Qdrant; `failure_reason(error)` las clasifica (`config`, `rate_limited`, `timeout`, `unavailable`, `generation`) para decidir si reintentar.
- **Reintentos:** por defecto el cliente no reintenta (pensado para la API). Un proceso por lotes puede llamar a `knowledge_index.use_batch_retries()`.
- **Sin dependencias nuevas:** el código de arriba es ilustrativo. LangGraph no está instalado en este hito y añadirlo requiere autorización.
