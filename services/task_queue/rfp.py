"""El análisis de una RFP (Hito 9), ejecutado en el worker.

El pipeline vive en `data/pipelines/rfp_intake` y se importa al ejecutar, no al cargar el módulo:
Flower y la API cargan `task_queue` sin él. Aquí solo se traduce: el `ticket_id` del mensaje, el
motor de la base y qué fallos repite la cola.

Límites propios, mayores que los de A7: una RFP son hasta 5 llamadas seguidas al modelo (los
workers por departamento van en paralelo), cada una con un segundo intento y 20 s de tope.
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
