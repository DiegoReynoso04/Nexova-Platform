"""LangSmith apagado: los datos de Nexova (preguntas, chunks, respuestas) no salen a terceros.

`langgraph` trae `langchain-core`, que trae `langsmith` (transitiva, no autorizada como directa).
LangSmith solo envía trazas si una de estas banderas vale `true` y hay una clave. `switch_off()` las
fija a `false` en el entorno del proceso **antes** de importar `langgraph` (lo llama `agent/__init__.py`),
aunque el `.env` o el sistema las activen. El trace de cada corrida es propio (`agent.tracing`).

Lo comprueba `tests/pipelines/test_agent_graph.py` con un endpoint local que cuenta conexiones.
"""

import os
from collections.abc import MutableMapping

# Las que leen langsmith 0.16 y langchain-core 1.9 para decidir si trazan (las V2 son los nombres antiguos).
TRACING_SWITCHES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2")


def switch_off(environ: MutableMapping[str, str] = os.environ) -> None:
    for name in TRACING_SWITCHES:
        environ[name] = "false"
