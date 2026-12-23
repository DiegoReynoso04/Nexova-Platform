"""Una corrida de la respuesta: reclama el ticket, ejecuta el grafo y deja constancia de cómo acabó.

Es lo que llaman la tarea de la cola (`task_queue.rfp`) y el script `respond --inline`. Mismo
estado técnico que la recepción: un fallo no cambia el estado de negocio, y lo ya evaluado se conserva.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.modules.rfp.models import utc_now
from nexova_shared.rfp import MAX_ITERATIONS, FailureCause, RunOutcome
from rfp_intake.errors import failure_cause, is_transient, retry_after_seconds
from rfp_intake.llm import Model, call_gateway
from rfp_intake.runner import SKIPPED
from rfp_intake.store import LostTicketError
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from .generators import GENERATORS
from .graph import build_graph, compile_graph
from .policies import Retriever, retrieve_from_knowledge_base
from .section_graph import Tools
from .store import ResponseRun, ResponseStore
from .tracing import ResponseTraceRecorder

logger = logging.getLogger("task_queue")


class ResponseFailedError(Exception):
    """La respuesta falló. El mensaje es seguro: la clase y la causa, sin el texto del proveedor."""

    def __init__(self, error: Exception) -> None:
        self.error_class, self.cause = type(error).__name__, failure_cause(error)
        self.transient, self.retry_after = is_transient(error), retry_after_seconds(error)
        super().__init__(f"rfp response failed (cause={self.cause.value}, error={self.error_class})")


@dataclass(frozen=True, slots=True)
class Responder:
    """Lo que necesita una corrida. El worker usa el gateway y Qdrant reales; los tests, dobles."""

    store: ResponseStore
    model: Model = call_gateway
    retrieve: Retriever = retrieve_from_knowledge_base
    # Solo lo cambian los tests y `respond --inline --max-iterations`: la cola usa siempre la constante.
    max_iterations: int = MAX_ITERATIONS

    @classmethod
    def for_engine(cls, engine: Engine, **options: int) -> Responder:
        return cls(ResponseStore(engine), **options)

    def process(self, ticket_id: UUID, *, task_id: str, retries_left: bool) -> str:
        """`completed`, o `skipped` si el ticket no está para responder."""
        self.store.recover_stale()
        run = self.store.claim_response(ticket_id, task_id)
        if run is None:
            return SKIPPED
        recorder, started_at = ResponseTraceRecorder(), utc_now()
        tools = Tools(model=recorder.counted(self.model), run=run, retrieve=self.retrieve, max_iterations=self.max_iterations)
        try:
            graph = build_graph(tools, wrap=recorder.wrap, wrap_section={item: recorder.for_section(item) for item in GENERATORS})
            compile_graph(graph).invoke({"ticket_id": str(ticket_id)})
        except LostTicketError:
            return SKIPPED  # otra corrida se lo quedó: esta no escribe nada más
        except Exception as error:
            self._fail(run, error, recorder, started_at, retries_left=retries_left)
            if failure_cause(error) is FailureCause.TIME_LIMIT:
                raise  # la cola lo registra en la DLQ como límite de tiempo
            raise ResponseFailedError(error) from None
        try:
            run.record(started_at, recorder.document())
        except SQLAlchemyError as error:
            logger.warning("rfp trace not stored ticket_id=%s run_id=%s error_class=%s", ticket_id, run.run_id, type(error).__name__)
        return RunOutcome.COMPLETED.value

    def _fail(self, run: ResponseRun, error: Exception, recorder: ResponseTraceRecorder, started_at: datetime, *, retries_left: bool) -> None:
        try:
            run.fail(error_class=type(error).__name__, cause=failure_cause(error), will_retry=retries_left and is_transient(error),
                     started_at=started_at, trace=recorder.document())
        except (SQLAlchemyError, LostTicketError) as failure:
            logger.warning("rfp failure not stored ticket_id=%s run_id=%s error_class=%s", run.ticket_id, run.run_id, type(failure).__name__)
