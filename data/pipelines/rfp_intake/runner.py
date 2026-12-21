"""Una corrida del análisis: reclama el ticket, ejecuta el grafo y deja constancia de cómo acabó.

Es lo que llama la tarea de la cola (`task_queue.rfp`). El estado técnico vive aquí: un fallo deja
el ticket en `analizando` con `pipeline_state` `queued` (la cola lo va a repetir) o `failed`
(definitivo), con la clase y la causa del error, y nunca con su mensaje.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID

from app.modules.rfp.models import utc_now
from nexova_shared.rfp import FailureCause, RunOutcome
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from . import documents
from .errors import failure_cause, is_transient, retry_after_seconds
from .graph import Tools, build_graph, compile_graph
from .llm import Model, call_gateway
from .store import Claim, LostTicketError, TicketStore
from .tracing import TraceRecorder

logger = logging.getLogger("task_queue")
SKIPPED = "skipped"


class AnalysisFailedError(Exception):
    """El análisis falló. El mensaje es seguro: la clase y la causa, sin el texto del proveedor."""

    def __init__(self, error_class: str, cause: FailureCause, *, transient: bool, retry_after: int | None) -> None:
        super().__init__(f"rfp analysis failed (cause={cause.value}, error={error_class})")
        self.error_class = error_class
        self.cause = cause
        self.transient = transient
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class Analyser:
    """Lo que necesita una corrida. El worker usa el gateway real; los tests, un doble."""

    store: TicketStore
    directory: Path
    model: Model = call_gateway

    @classmethod
    def for_engine(cls, engine: Engine, directory: Path) -> Analyser:
        return cls(TicketStore(engine), directory)

    def _read(self, ticket_id: str) -> str:
        """El Markdown se guarda por si hay que revisarlo; el grafo usa el que acaba de convertir."""
        markdown = documents.convert_pdf(self.directory / f"{ticket_id}.pdf")
        documents.save_markdown(self.directory / f"{ticket_id}.md", markdown)
        return markdown

    def process(self, ticket_id: UUID, *, task_id: str, retries_left: bool) -> str:
        """El resultado de la corrida (`RunOutcome`) o `skipped` si el ticket no está para analizar."""
        self.store.recover_stale()
        claim = self.store.claim(ticket_id, task_id)
        if claim is None:
            return SKIPPED
        recorder = TraceRecorder()
        started_at = utc_now()
        tools = Tools(read_document=self._read, model=recorder.counted(self.model),
                      persist=lambda identifier, record: self.store.finish(UUID(identifier), claim.run_id, record))
        try:
            final = compile_graph(build_graph(tools, wrap=recorder.wrap)).invoke({"ticket_id": str(ticket_id)})
        except LostTicketError:
            return SKIPPED  # otra corrida se lo quedó: esta no escribe nada
        except Exception as error:
            self._fail(ticket_id, claim, error, recorder, started_at, retries_left=retries_left)
            if failure_cause(error) is FailureCause.TIME_LIMIT:
                raise  # la cola lo registra en la DLQ como límite de tiempo
            raise AnalysisFailedError(type(error).__name__, failure_cause(error), transient=is_transient(error),
                                      retry_after=retry_after_seconds(error)) from None
        outcome = RunOutcome(final["outcome"])
        try:
            self.store.record_run(ticket_id, claim, outcome, started_at, recorder.document())
        except SQLAlchemyError as error:
            # El análisis ya está guardado: quedarse sin su trace no es motivo para repetirlo.
            logger.warning("rfp trace not stored ticket_id=%s run_id=%s error_class=%s", ticket_id, claim.run_id, type(error).__name__)
        return outcome.value

    def _fail(self, ticket_id: UUID, claim: Claim, error: Exception, recorder: TraceRecorder, started_at: datetime,
              *, retries_left: bool) -> None:
        try:
            self.store.fail(ticket_id, claim, error_class=type(error).__name__, cause=failure_cause(error),
                            will_retry=retries_left and is_transient(error), started_at=started_at, trace=recorder.document())
        except (SQLAlchemyError, LostTicketError) as failure:
            # Con la base caída, el ticket queda `running`: lo retoma el reintento (misma tarea) o `recover_stale`.
            logger.warning("rfp failure not stored ticket_id=%s run_id=%s error_class=%s", ticket_id, claim.run_id, type(failure).__name__)
