# Carpeta `data/eval`

Esta carpeta está orientada a **evaluación y validación**: datasets de evaluación, “golden sets”, resultados de experimentos, métricas, y artefactos usados para medir calidad de modelos, RAG, agentes o pipelines.

- **Propósito principal**: centralizar los insumos y salidas de evaluación para asegurar mejoras medibles a lo largo de los hitos del proyecto.
- **Recomendación**: documenta cada set de evaluación (qué mide, cómo se construyó, criterios de éxito) y evita incluir datos sensibles; si es necesario, usa datos sintéticos o anonimizados.

## RAG de ventas (Hito 7)

Evaluación de la recuperación, del umbral `min_score` y del comportamiento de `query()` (`data/pipelines/knowledge_rag.py`). Resultados y justificación del umbral en [`rag/evaluation_report.es.md`](./rag/evaluation_report.es.md).

| Archivo | Qué es |
|---|---|
| `test-queries.json` | 13 preguntas del dominio: `id`, `question`, `expected_source_document`, `expected_section` (la `section` del payload, no el `chunk_index`). Opcionales: `useful_secondary` (chunks que la respuesta necesita además del esperado) y `must_mention` (texto que la respuesta debe contener) |
| `rag/calibration-queries.json` | 5 preguntas cercanas al dominio (sin respuesta en el corpus) y 6 fuera de dominio |
| `rag/retrieval_scores.json` | Score de **todos** los chunks para cada pregunta de los tres grupos. Determinista: dos ejecuciones dan el mismo archivo |
| `rag/recall_report.json` | Recall@3 con `retrieve(k=3)` sin umbral y con el de producción, Recall@1, secundarios útiles, distribución de scores por grupo y margen |
| `rag/behaviour_<modelo>.json` | `query()` sobre las 24 preguntas: respuesta, chunks y scores recuperados, comprobaciones, cifras sin respaldo y latencias. No determinista |
| `rag/first-run/` | Primera ronda de `behaviour` de los dos modelos (antes de registrar el motivo de `GenerationError` y el tiempo de recuperación) |
| `rag/model_comparison.json` | Resumen de los `behaviour_*.json` y preguntas en las que los modelos difieren |

**Comandos.** Desde `services/api`, con Qdrant indexado (`data/pipelines/README.es.md`, `knowledge_index.py`) y el venv de `services/api`, en PowerShell:

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
# Recuperación y umbral (solo embeddings y Qdrant; sale con 1 si Recall@3 con umbral < 80 %):
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py retrieval
# Comportamiento con el GENERATION_MODEL del .env:
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py behaviour
# Otro modelo, solo en esta ejecución (la variable de la terminal gana al .env, que no se toca):
$env:GENERATION_MODEL = "madrid-spain/openrouter/deepseek/deepseek-v4-flash"
uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_eval.py behaviour
Remove-Item Env:GENERATION_MODEL
# Comparación de los behaviour_*.json (sin red):
uv run --no-sync python ../../data/pipelines/knowledge_eval.py compare
```

Si en la terminal hay `LLM_*`, `EMBEDDING_MODEL`, `GENERATION_MODEL`, `RAG_TOP_K` o `RAG_MIN_SCORE` de otra prueba, ganan al `.env`: quitarlas antes. Cuándo repetir:

- `retrieval`: tras cambiar el corpus, el chunking, `EMBEDDING_MODEL`, el umbral o las preguntas.
- `behaviour`: tras cambiar el prompt, la temperatura o `GENERATION_MODEL`.

Los tests del script (sin red) están en `tests/pipelines/test_rag.py`. Uno de ellos comprueba que el umbral por defecto sigue entre los grupos que registra `recall_report.json`.

## Agente LangGraph (Hito 8, Parte 1)

Evals del agente (`services/agent/`) contra **traces reales grabados**, no en vivo: el orden del grafo, sus caminos, su trace y el grounding a través de él. Diseño en [`docs/agent/agent-design.es.md`](../../docs/agent/agent-design.es.md) §7.

| Archivo | Qué es |
|---|---|
| `agent/questions.json` | 6 casos: `id`, `question`, `expected_path` (los nodos en orden) y `why`. El caso de fallo añade `qdrant_url` (un puerto cerrado, para que `retrieve` falle de verdad) |
| `agent/traces/<id>.json` | El trace real de cada caso, tal como lo guardó el agente, más `case_id`. Sin texto de chunks, URLs ni claves (el script de grabación se niega a escribirlos) |

**Grabar** (desde `services/api`, con Qdrant indexado y el gateway respondiendo; no imprime el `.env`):

```powershell
$env:QDRANT_URL = "http://127.0.0.1:6333"
uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py
```

Regrabar tras cambiar el prompt, el umbral, el corpus, el modelo de generación o el grafo, y leer las respuestas nuevas antes de comitearlas.

**Evaluar** (desde la raíz, sin red, Qdrant ni LLM):

```powershell
services\api\.venv\Scripts\python -m pytest tests/pipelines/test_agent_evals.py -W error
```
