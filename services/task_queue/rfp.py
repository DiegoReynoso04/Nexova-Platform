"""El análisis de una RFP y su respuesta (Hito 9), ejecutados en el worker.

Los pipelines viven en `data/pipelines/rfp_intake` y `rfp_response` y se importan al ejecutar, no al cargar el módulo:
Flower y la API cargan `task_queue` sin él. Aquí solo se traduce: el `ticket_id` del mensaje, el
motor de la base y qué fallos repite la cola.

Límites propios, mayores que los de A7: una RFP son hasta 5 llamadas seguidas al modelo (los
workers por departamento van en paralelo), cada una con un segundo intento y 20 s de tope. La
respuesta son hasta 3 iteraciones de 2 llamadas por departamento, con los departamentos en paralelo.

Al terminar un análisis con departamentos, la tarea publica la de la respuesta. Repetir ese mensaje no
hace daño: solo una corrida puede reclamar el ticket.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from uuid import UUID

from .database import get_engine
from .errors import RetryableTaskError

logger = logging.getLogger("task_queue")

SOFT_TIME_LIMIT_SECONDS = 240
# 60 s más: al saltar el límite blando, LangGraph espera a que acabe la llamada en curso de cada hilo.
TIME_LIMIT_SECONDS = 300
RESPONSE_SOFT_TIME_LIMIT_SECONDS = 360
RESPONSE_TIME_LIMIT_SECONDS = 420
UPLOAD_DIR_VARIABLE = "RFP_UPLOAD_DIR"


def upload_directory() -> Path:
    """La misma carpeta que la API: `RFP_UPLOAD_DIR` o `data/raw/rfp` junto a `data/pipelines` (en la imagen, `/data/raw/rfp`)."""
    value = (os.environ.get(UPLOAD_DIR_VARIABLE) or "").strip()
    if value:
        return Path(value)
    import rfp_intake  # noqa: PLC0415

    pipelines = Path(rfp_intake.__file__).resolve().parents[1]
    data = pipelines.parent if pipelines.parent.name == "data" else pipelines.parent / "data"
    return data / "raw" / "rfp"


def run_rfp_intake(ticket_id: str, *, task_id: str, retries_left: bool) -> dict[str, str]:
    from rfp_intake.runner import Analyser, AnalysisFailedError  # noqa: PLC0415

    identifier = UUID(ticket_id)
    try:
        outcome = Analyser.for_engine(get_engine(), upload_directory()).process(identifier, task_id=task_id, retries_left=retries_left)
    except AnalysisFailedError as error:
        if error.transient:
            raise RetryableTaskError(error.error_class, str(error), retry_after=error.retry_after) from None
        raise
    launch_rfp_response(identifier)
    return {"ticket_id": str(identifier), "outcome": outcome}


def _publish_response(ticket_id: UUID) -> None:
    from .celery_app import app  # noqa: PLC0415
    from .names import RFP_RESPONSE_TASK  # noqa: PLC0415

    app.send_task(RFP_RESPONSE_TASK, kwargs={"ticket_id": str(ticket_id)})


def launch_rfp_response(ticket_id: UUID) -> None:
    """Encola la respuesta si el análisis dejó el ticket esperándola. Nunca convierte en fallo un análisis ya guardado.

    También corre si el análisis se omitió: una reentrega tras morir el proceso justo antes de publicar.
    """
    from rfp_response.store import ResponseStore  # noqa: PLC0415

    store = ResponseStore(get_engine())
    try:
        if not store.is_queued(ticket_id):
            return
        try:
            _publish_response(ticket_id)
        except Exception as error:
            logger.warning("rfp response not queued ticket_id=%s error_class=%s", ticket_id, type(error).__name__)
            store.launch_failed(ticket_id, type(error).__name__)
    except Exception as error:
        logger.warning("rfp response launch not checked ticket_id=%s error_class=%s", ticket_id, type(error).__name__)


def run_rfp_response(ticket_id: str, *, task_id: str, retries_left: bool) -> dict[str, str]:
    from rfp_response.runner import Responder, ResponseFailedError  # noqa: PLC0415

    identifier = UUID(ticket_id)
    try:
        outcome = Responder.for_engine(get_engine()).process(identifier, task_id=task_id, retries_left=retries_left)
    except ResponseFailedError as error:
        if error.transient:
            raise RetryableTaskError(error.error_class, str(error), retry_after=error.retry_after) from None
        raise
    return {"ticket_id": str(identifier), "outcome": outcome}


def recover_stale_tickets() -> None:
    """Al arrancar el worker: los tickets que dejó a medias un proceso muerto pasan a `failed`. Nunca impide arrancar."""
    try:
        from rfp_intake.store import TicketStore  # noqa: PLC0415

        recovered = TicketStore(get_engine()).recover_stale()
    except Exception as error:
        logger.warning("rfp stale tickets not checked error_class=%s", type(error).__name__)
        return
    for ticket_id in recovered:
        logger.warning("rfp ticket marked as failed ticket_id=%s cause=stale", ticket_id)
