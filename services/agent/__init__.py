"""Agente LangGraph de la base de conocimiento de ventas (Hito 8, Parte 1).

Librería de la API, como `telemetry` y `task_queue`: la imagen la copia junto a `app/`
(`services/Dockerfile`) y se importa como `agent`. El grafo llama a `retrieve()` y a
`generate_answer()` de `knowledge_rag` (data/pipelines) como nodos separados; nunca a `query()`.

LangSmith se apaga aquí, al importar el paquete y antes que cualquiera de sus módulos importe
`langgraph` (ver `no_langsmith.py`).

Diseño en `docs/agent/agent-design.md`; decisiones en `docs/agent/analysis.md`.
"""

from agent import no_langsmith

no_langsmith.switch_off()
