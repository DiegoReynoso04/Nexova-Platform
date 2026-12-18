"""Pipeline de recepción y enrutamiento de RFPs (Hito 9, Parte 1).

Un grafo de LangGraph dedicado, aparte del agente de soporte (`services/agent`). Lo ejecuta
el worker de la cola (`services/task_queue`, tarea `task_queue.rfp_intake`), nunca la API.
Corre con las dependencias de `services/api` (misma imagen), no con las de `data/pipelines`.

LangSmith se apaga aquí, antes de que ningún módulo importe `langgraph`: el texto de las
RFPs no sale a terceros aunque el `.env` lo active (las mismas banderas que
`services/agent/no_langsmith.py`; un test comprueba que no divergen).

Diseño en `docs/rfp/design.es.md`; decisiones en `docs/rfp/analysis.es.md`.
"""

import os

TRACING_SWITCHES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2")
for _switch in TRACING_SWITCHES:
    os.environ[_switch] = "false"
