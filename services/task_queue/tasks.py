"""Tareas del worker. Los nombres son explícitos (`names.py`): la API las envía por
nombre (`client.TaskQueueClient`), sin importar este módulo.

Cada mensaje lleva solo referencias (C8): `task_queue.telemetry_report` recibe
`start` y `end` (dos fechas ISO); el worker lee `telemetry_events` él mismo.
`task_queue.rfp_intake` y `task_queue.rfp_response` reciben solo `ticket_id`: lo demás lo leen ellas.
"""

from __future__ import annotations

from typing import Any

from celery import Task
from celery.signals import worker_ready

from .celery_app import app
from .database import get_engine
from .names import PING_TASK, RFP_INTAKE_TASK, RFP_RESPONSE_TASK, TELEMETRY_REPORT_TASK
from .rfp import SOFT_TIME_LIMIT_SECONDS as RFP_SOFT_TIME_LIMIT_SECONDS
from .rfp import TIME_LIMIT_SECONDS as RFP_TIME_LIMIT_SECONDS
from .rfp import RESPONSE_SOFT_TIME_LIMIT_SECONDS, RESPONSE_TIME_LIMIT_SECONDS, recover_stale_tickets, run_rfp_intake, run_rfp_response

__all__ = ["PING_TASK", "RFP_INTAKE_TASK", "RFP_RESPONSE_TASK", "TELEMETRY_REPORT_TASK", "ping", "rfp_intake", "rfp_response", "telemetry_report"]


@app.task(name=PING_TASK)
def ping() -> str:
    """Tarea trivial: responde `pong`. Sin argumentos, sin base de datos."""
    return "pong"


@app.task(name=TELEMETRY_REPORT_TASK)
def telemetry_report(start: str, end: str) -> dict[str, Any]:
    """`GET /telemetry/report` (A1): las 5 métricas técnicas del periodo `[start, end)`."""
    from .reports import build_telemetry_report

    return build_telemetry_report(get_engine(), start, end)


@app.task(name=RFP_INTAKE_TASK, bind=True, soft_time_limit=RFP_SOFT_TIME_LIMIT_SECONDS, time_limit=RFP_TIME_LIMIT_SECONDS)
def rfp_intake(self: Task, ticket_id: str) -> dict[str, str]:
    """Analiza una RFP (Hito 9). Devuelve solo el ticket y cómo acabó: el análisis está en la base."""
    return run_rfp_intake(ticket_id, task_id=self.request.id, retries_left=int(self.request.retries or 0) < self.max_retries)


@app.task(name=RFP_RESPONSE_TASK, bind=True, soft_time_limit=RESPONSE_SOFT_TIME_LIMIT_SECONDS, time_limit=RESPONSE_TIME_LIMIT_SECONDS)
def rfp_response(self: Task, ticket_id: str) -> dict[str, str]:
    """Redacta y evalúa las secciones de la respuesta (Hito 9, Parte 2). El resultado está en la base."""
    return run_rfp_response(ticket_id, task_id=self.request.id, retries_left=int(self.request.retries or 0) < self.max_retries)


@worker_ready.connect
def _recover_stale_rfps(**_kwargs: Any) -> None:
    recover_stale_tickets()
