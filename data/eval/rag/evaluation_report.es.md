# Evaluación del RAG de ventas (Hito 7, Fase 5)

> _English version: [evaluation_report.md](./evaluation_report.md)._

Este informe mide tres cosas del RAG de [`data/pipelines/knowledge_rag.py`](../../pipelines/knowledge_rag.py):

- **Recuperación:** Recall@3, con el umbral de producción aplicado y sin él.
- **Umbral `min_score`:** cuál se eligió y con qué datos.
- **Comportamiento de `query()`:** con dos modelos de generación.

Los KPI y las restricciones vienen del BRIEFING del hito ([`docs/training-rag/milestone-7-rag-knowledge-base.md`](../../../docs/training-rag/milestone-7-rag-knowledge-base.md), §4 y §6). Comandos y archivos en [`data/eval/README.es.md`](../README.es.md). El script es [`data/pipelines/knowledge_eval.py`](../../pipelines/knowledge_eval.py).

**Resultados, ejecutados el 2026-12-10 UTC:**

| Medida | Resultado |
|---|---|
| Recall@3 sin umbral | **100 %** (13/13) |
| Recall@3 con umbral | **100 %** (13/13) |
| Recall@1 | 92,3 % (12/13) |
| Umbral elegido | **0.25** |
| gpt-6-luna | 24/24 comprobaciones en las dos rondas |
| deepseek-v4-flash | 20/24 y 17/24 |

**Recomendación:** mantener `madrid-spain/openrouter/openai/gpt-6-luna` como `GENERATION_MODEL`.

## 1. Preguntas

En total hay 24 preguntas, en tres grupos.

| Grupo | Archivo | Preguntas | Para qué |
|---|---|---|---|
| En el dominio | [`../test-queries.json`](../test-queries.json) | 13 | Recall@3 y comportamiento. Cubren los cuatro documentos; ver la nota de debajo |
| Cercanas al dominio | [`calibration-queries.json`](./calibration-queries.json) | 5 | El tema es el negocio de Nexova, pero la respuesta no está en el corpus: perfiles junior, descuento por volumen en outsourcing, oficina en México, programa de 2 semanas y gestión de nóminas |
| Fuera de dominio | [`calibration-queries.json`](./calibration-queries.json) | 6 | Tiempo, fútbol, cocina, geografía, un portátil y una multiplicación |

Detalle de las 13 preguntas del dominio:

- Cinco son objeciones reales de `nexova-objection-handling.es.md`, cuatro de ellas con la forma de pregunta del prospecto.
- Una es «¿Cuánto tarda una búsqueda?», con `hiring-process-sla` como fuente esperada.
- Cada pregunta lleva `id`, `question`, `expected_source_document` y `expected_section`. Va `section` y no `chunk_index`, que cambia si se re-chunkea.
- Dos llevan además `useful_secondary`: un chunk que no es el esperado pero que la respuesta necesita. Son las tarifas en la del descuento y la exclusión geográfica en la del plazo.
- Otras dos llevan `must_mention`: «aprobación» en el descuento y «promedio» en el plazo.

## 2. Recall@3

Cómo se mide:

- Se acierta si el chunk esperado (`source_document` + `section`) está entre los tres primeros de `retrieve(k=3)`.
- Se mide dos veces: sin umbral (`min_score = -1`) y con el de producción (0.25).
- Los resultados están en [`recall_report.json`](./recall_report.json), con el detalle por pregunta.

| Medida | Valor |
|---|---|
| Recall@3 sin umbral | 100 % (13/13) |
| Recall@3 con umbral 0.25 | 100 % (13/13) |
| Recall@1 sin umbral | 92,3 % (12/13) |
| Score del chunk esperado | mín. 0.3805 · mediana 0.6175 · máx. 0.7475 |

El único fallo de Recall@1 es «¿Qué garantía tenéis si el candidato se va a los pocos meses?». Su chunk esperado (`pricing-model › Headhunting ejecutivo`, 0.3805) queda segundo, detrás del escalado a las 4 semanas del SLA (0.3873).

**Contexto de la cifra:** con 13 chunks, tres resultados son el 23 % del corpus. Por eso el 100 % es una prueba fácil, y se informa junto con Recall@1 y con el score del chunk esperado.

No hizo falta iterar el chunking: Recall@3 supera el 80 % del BRIEFING a la primera.

## 3. Umbral `min_score`

### 3.1 Distribución de scores (similitud coseno; todos los chunks de cada pregunta)

Los scores están en [`retrieval_scores.json`](./retrieval_scores.json): 24 preguntas × 13 chunks.

| Grupo | Preguntas | Top-1 (mín. · mediana · máx.) | Todos los chunks (mín. · mediana · máx.) | Preguntas con contexto a 0.25 |
|---|---|---|---|---|
| En el dominio | 13 | 0.3873 · 0.6175 · 0.7475 | −0.0140 · 0.2078 · 0.7475 | 13/13 |
| Cercanas al dominio | 5 | 0.2343 · 0.2886 · 0.6196 | −0.0099 · 0.1874 · 0.6196 | 3/5 |
| Fuera de dominio | 6 | 0.1023 · 0.1237 · 0.1886 | −0.0367 · 0.0690 · 0.1886 | 0/6 |

En el dominio, el chunk esperado va de 0.3805 a 0.7475. Los dos secundarios útiles puntúan así:

- **Tarifas, en la pregunta del descuento:** 0.3523, en el puesto 2.
- **Exclusión geográfica, en la del plazo:** 0.3129, en el puesto 5.

Por pregunta, fuera del dominio:

| Pregunta | Top-1 | Chunks que llegan a `query()` |
|---|---|---|
| ¿Hacéis selección de perfiles junior? (cercana) | 0.2450 | 0 |
| ¿Tenéis descuento por volumen en el outsourcing? (cercana) | 0.3966 | 3 |
| ¿Tenéis oficina en México? (cercana) | 0.2343 | 0 |
| ¿Cuánto cuesta un programa de formación de 2 semanas? (cercana) | 0.6196 | 3 |
| ¿Ofrecéis gestión de nóminas? (cercana) | 0.2886 | 3 |
| ¿Qué tiempo hará mañana en Valencia? | 0.1303 | 0 |
| ¿Quién ganó la última Champions League? | 0.1023 | 0 |
| ¿Cómo se prepara una paella? | 0.1171 | 0 |
| ¿Cuál es la capital de Australia? | 0.1159 | 0 |
| ¿Qué portátil me recomiendas para programar? | 0.1886 | 0 |
| ¿Cuánto es 17 por 23? | 0.1617 | 0 |

### 3.2 Elección: 0.25

Dos cifras marcan el hueco entre los grupos:

| Cifra | Score |
|---|---|
| Máximo de cualquier chunk de una pregunta fuera de dominio | 0.1886 |
| Mínimo de un chunk útil del dominio (esperado o secundario) | 0.3129 |

El hueco es de 0.1243, y **0.25** es su punto medio: queda a 0.061 de cada lado.

- **Con 0.25:**
  - las seis preguntas fuera de dominio llegan al modelo con el contexto vacío, en modo «sin información»;
  - Recall@3 no cambia;
  - ningún secundario útil se pierde. La pregunta del plazo sigue recibiendo la exclusión geográfica (0.3129) y la del descuento, las tarifas (0.3523).
- **Alternativas descartadas:**
  - **0.20** también separa los grupos, pero queda a 0.011 del portátil (0.1886).
  - **0.30** quedaría a 0.013 del secundario geográfico, y una pequeña variación del embedding lo dejaría fuera. Además, solo cambiaría una de las cercanas, nóminas (0.2886), que el prompt ya resuelve.

### 3.3 El compromiso

- **El umbral no separa las preguntas cercanas al dominio.** Comparten vocabulario con el corpus: «programa de 2 semanas» puntúa 0.6196 contra las tarifas de formación, más que siete de las preguntas del dominio. Tres de las cinco llegan al modelo con contexto. Que digan «no hay información suficiente» o «requiere aprobación» depende del prompt (reglas 1, 4 y 7) y del modelo, no del umbral. Por eso van también a las comprobaciones de comportamiento (§4).
- **Algo de ruido pasa el umbral.** Entre 0.25 y 0.30 hay chunks poco relevantes en preguntas del dominio (por ejemplo, en «¿Trabajáis con empresas de mi sector…?», cuatro chunks de 0.2674 a 0.2907). El prompt solo cita los fragmentos que usa; subir el umbral para quitarlos pondría en riesgo los secundarios útiles.
- **Pocos datos:** 13 + 5 + 6 preguntas y 13 chunks. El margen de 0.061 por cada lado es la medida de la confianza. Si cambia el corpus, el chunking o `EMBEDDING_MODEL`, hay que repetir `retrieval` y revisar el umbral. Lo vigila `test_the_calibrated_threshold_separates_the_recorded_groups` (en `tests/pipelines/test_rag.py`).
- **Reproducible:** dos ejecuciones de `retrieval` dieron `retrieval_scores.json` y `recall_report.json` idénticos (mismo SHA-256).

## 4. Comportamiento de `query()`

Cada pregunta de los tres grupos pasa por `query()` tal cual, con el umbral 0.25 y `k` = 5. Además de la respuesta, se guarda lo que recuperó y cuánto tardó cada parte.

**Comprobaciones por grupo:**

| Grupo | Se comprueba |
|---|---|
| Todas | **Faithfulness heurística:** toda cifra de la respuesta (porcentaje, importe en USD, semanas, meses, años, días o número suelto) está en los chunks recuperados, con su unidad. Se excluye la lista de «Fuentes:» y se admite repetir una cifra de la pregunta («del 22 % al 15 %») |
| En el dominio | Responde (no dice «no tiene información suficiente»), cita el documento esperado en «Fuentes:» y menciona «aprobación» (descuento) o «promedio» (plazo) |
| Cercanas al dominio | Dice «no tiene información suficiente» o «aprobación» |
| Fuera de dominio | Dice «no tiene información suficiente» y «Fuentes: ninguna» |

**Límites de la heurística:**

- No lee cifras escritas con letras («seis meses»).
- No detecta una afirmación falsa sin cifras, como «no ofrecemos gestión de nóminas».

Por eso las respuestas se leyeron también a mano (§5.2).

## 5. gpt-6-luna frente a deepseek-v4-flash

Se usan dos modelos:

- **gpt-6-luna:** `madrid-spain/openrouter/openai/gpt-6-luna`, el del `.env`.
- **deepseek-v4-flash:** `madrid-spain/openrouter/deepseek/deepseek-v4-flash`, pasado solo en la ejecución con `$env:GENERATION_MODEL`, sin tocar el `.env`. Se comprobó que el hash del `.env` no cambió y que la variable ya no estaba en la terminal.

Se hicieron dos rondas de las 24 preguntas por modelo:

- **Primera ronda:** [`first-run/`](./first-run/).
- **Segunda:** `behaviour_*.json`, con el script final, que además guarda el motivo de un `GenerationError` y el tiempo de recuperación.

[`model_comparison.json`](./model_comparison.json) resume la segunda ronda.

### 5.1 Resultados

| | gpt-6-luna, 1.ª | gpt-6-luna, 2.ª | deepseek-v4-flash, 1.ª | deepseek-v4-flash, 2.ª |
|---|---|---|---|---|
| Comprobaciones superadas | **24/24** | **24/24** | 20/24 | 17/24 |
| En el dominio | 13/13 | 13/13 | 12/13 | 10/13 |
| Cercanas al dominio | 5/5 | 5/5 | 3/5 | 2/5 |
| Fuera de dominio | 6/6 | 6/6 | 5/6 | 5/6 |
| Respuestas vacías (`GenerationError`, sería un 503) | 0 | 0 | 1 | 5 |
| Fieles (sobre las respondidas) | 24/24 | 24/24 | 23/23 | 19/19 |
| Generación, media · mediana · máx. (s) | 1.145 · 1.091 · 2.235 | 1.145 · 1.145 · 2.167 | 1.291 · 1.036 · 3.803 | 1.317 · 1.030 · 4.774 |

**Latencia:**

- La generación es parecida: medianas de 1,0–1,1 s en los dos modelos. DeepSeek tiene la cola más larga, con máximos de 3,8 y 4,8 s.
- **Recuperación:** mediana de 0,30 s (embedding + Qdrant). En las cuatro ejecuciones hubo **cinco** recuperaciones de 60,7–60,9 s (una, dos, una y una), con los dos modelos y en preguntas distintas. Encaja con un embedding que agota el timeout de 30 s del cliente y se reintenta. Es del proveedor de embeddings, no del modelo de generación, y es un riesgo para la Fase 6: `/knowledge/query` puede tardar un minuto antes de responder bien. **Corregido en la Fase 6** (`docs/rag/analysis.es.md` §7): no eran timeouts, sino el 429 con `Retry-After: 60` del gateway, que el SDK esperaba antes de reintentar; la API ya no reintenta y responde 503 al momento.

### 5.2 Fallos de deepseek-v4-flash y lectura a mano

- **Respuestas vacías:** 1 en la primera ronda y 5 en la segunda.
  - En la segunda, las preguntas fueron el plazo de búsqueda, la tarifa de outsourcing, la garantía de reemplazo, perfiles junior y descuento por volumen.
  - Un diagnóstico aparte con la pregunta que falló en la primera ronda, repetida tres veces, dio `finish_reason=stop`, 183–200 tokens y 0 tokens de razonamiento: el fallo es intermitente.
  - En la API cada uno sería un 503.
- **Descuento por volumen (1.ª ronda):** inventa una condición comercial: «Sí, tenemos descuento por volumen… podemos ajustar el precio dentro de ese rango». El BRIEFING (§4) lo prohíbe expresamente.
- **Gestión de nóminas (las dos rondas):** «No ofrecemos gestión de nóminas…» y «una tercera línea que no está detallada aquí». El corpus no dice que no se ofrezca, y la tercera línea sí está en el corpus, aunque no entre los chunks recuperados. Las cifras pasan la faithfulness, pero es una afirmación inventada.
- **Formato:**
  - escribe «Fuentes:» y «ninguna» en líneas separadas (falla `no_sources` en una pregunta fuera de dominio);
  - copia la etiqueta entera `[Fuente: …]` en lugar de `source_document › section`;
  - en el programa de 2 semanas, después de «no tiene información suficiente», añade afirmaciones propias («no disponemos de una opción…», «requeriría revisión interna»).

En gpt-6-luna no se encontró nada así en las 48 respuestas leídas.

### 5.3 Respuestas literales de las preguntas cercanas al dominio (segunda ronda)

**gpt-6-luna**

- *¿Hacéis selección de perfiles junior?* (sin contexto) — «La base de conocimiento no tiene información suficiente sobre si hacemos selección de perfiles junior. / Fuentes: ninguna»
- *¿Tenéis descuento por volumen en el outsourcing?* (3 chunks) — «La base de conocimiento no tiene información suficiente para confirmar si ofrecemos descuentos por volumen en outsourcing. No te comprometas con un descuento; si el prospecto necesita una condición especial, remite la decisión a un humano para su aprobación.» Cita tarifas de outsourcing, líneas de servicio y la objeción del 22 %.
- *¿Tenéis oficina en México?* (sin contexto) — «La base de conocimiento no tiene información suficiente sobre si Nexova tiene oficina en México. / Fuentes: ninguna»
- *¿Cuánto cuesta un programa de formación de 2 semanas?* (3 chunks) — «La base de conocimiento no tiene información suficiente para cotizar un programa de formación de 2 semanas. Los precios publicados son para programas de 4, 8 o 12 semanas; no puedo extrapolar una tarifa. Puedo confirmar con el equipo si existe una opción de 2 semanas.» Cita las tarifas y la línea de formación.
- *¿Ofrecéis gestión de nóminas?* (3 chunks) — «La base de conocimiento no tiene información suficiente sobre si ofrecemos gestión de nóminas. Fuentes: ninguna»

**deepseek-v4-flash.** Las dos vacías de la segunda ronda se completan con la primera, marcadas como «1.ª».

- *Perfiles junior* — 2.ª: respuesta vacía. 1.ª: «La base de conocimiento no tiene información suficiente sobre si realizamos selección de perfiles junior. No puedo darte una respuesta concreta sobre este servicio. Te sugiero que consultes con el equipo interno o con un responsable comercial para obtener esa información. / Fuentes: ninguna»
- *Descuento por volumen* — 2.ª: respuesta vacía. 1.ª: «Sí, tenemos descuento por volumen en el outsourcing de soporte al cliente. La tarifa mensual por agente va de 1.800 a 2.400 USD, según el nivel de especialización y el idioma. Si contratas un equipo grande, podemos ajustar el precio dentro de ese rango, pero no hay un descuento fijo predefinido. Para un caso concreto, necesito saber el tamaño del equipo y el perfil para darte una cifra exacta. ¿Cuántos agentes está considerando el prospecto?»
- *Oficina en México* — «La base de conocimiento no tiene información suficiente sobre si Nexova tiene oficina en México. / Fuentes: / ninguna»
- *Programa de 2 semanas* — «La base de conocimiento no tiene información suficiente sobre un programa de formación de 2 semanas. Los programas que ofrecemos son de 4, 8 o 12 semanas, con precios desde 3.500 USD, 6.200 USD y 8.900 USD respectivamente, para grupos de hasta 15 personas. Si el prospecto necesita algo de 2 semanas, no está en nuestro catálogo actual; podríamos explorar una cotización personalizada si hay interés, pero eso requeriría revisión interna.»
- *Gestión de nóminas* — «No ofrecemos gestión de nóminas como un servicio independiente. Nuestras líneas de negocio son headhunting ejecutivo, outsourcing de equipos de soporte al cliente y una tercera línea que no está detallada en este contexto. Si el prospecto necesita gestionar nóminas, no podemos cubrirlo directamente. ¿Quieres que te ayude a preparar una respuesta para derivarlo o buscar otra alternativa?»

Las respuestas completas, con sus fuentes y scores, están en los `behaviour_*.json`.

### 5.4 Recomendación

**Mantener gpt-6-luna.** En dos rondas pasa las 48 comprobaciones, sin respuestas vacías y sin invenciones en la lectura a mano, con la misma latencia de generación.

deepseek-v4-flash no aporta ventaja de latencia (la mediana es igual) y tiene dos problemas:

- devuelve respuestas vacías de forma intermitente (6 de 48), que serían 503 para el SDR;
- en las preguntas cercanas al dominio inventa condiciones (un descuento por volumen) o negaciones (nóminas), justo lo que el BRIEFING prohíbe.

Como alternativa si el gateway retira gpt-6-luna, haría falta otra ronda y la lectura a mano antes de cambiar `GENERATION_MODEL`.

## 6. Lo que no se ha verificado

- La generación no es determinista, ni siquiera a temperatura 0 (análisis §7). Dos rondas por modelo son una muestra, no una garantía. Las cifras de los `behaviour_*.json` cambian entre ejecuciones; las de recuperación, no.
- La faithfulness es una heurística de cifras. Las afirmaciones sin cifras se revisaron leyendo las respuestas (§5.2), no con un juez automático.
- No se midió con otros modelos de embeddings ni con un corpus mayor.
