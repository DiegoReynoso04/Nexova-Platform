"""Nombres de las tareas. Los comparten la API (que las envía por nombre) y el worker.

Aquí y no en `tasks.py`: importar `tasks` carga la instancia de Celery del worker,
que lee `REDIS_URL` del entorno al importarse.
"""

PING_TASK = "task_queue.ping"
TELEMETRY_REPORT_TASK = "task_queue.telemetry_report"
# Hito 9: el análisis de una RFP (`data/pipelines/rfp_intake`). Recibe solo `ticket_id`.
RFP_INTAKE_TASK = "task_queue.rfp_intake"
# Hito 9, Parte 2: los borradores y su evaluación (`data/pipelines/rfp_response`). También solo `ticket_id`.
RFP_RESPONSE_TASK = "task_queue.rfp_response"
