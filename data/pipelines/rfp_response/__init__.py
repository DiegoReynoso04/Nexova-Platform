"""Pipeline de generación y evaluación de respuestas a RFP (Hito 9, Parte 2).

Empieza en el handoff de la Parte 1 (`rfp_tickets.handoff_payload`): ningún módulo de aquí lee el
PDF ni su Markdown. Lo ejecuta el worker (`task_queue.rfp_response`), nunca la API. Reutiliza de
`rfp_intake` lo que no es de un paso concreto: el cliente del modelo, las comprobaciones
literales, las causas de fallo y el apagado de LangSmith, que ocurre al importarlo.

Diseño en `docs/rfp/response-design.es.md`; decisiones en `docs/rfp/response-analysis.es.md`.
"""

import rfp_intake  # noqa: F401  (apaga LangSmith antes de que nada importe `langgraph`)
