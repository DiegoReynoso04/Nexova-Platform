"""Lo único que el pipeline escribe en PostgreSQL: las tablas `rfp_*`, con los modelos de la API.

Una corrida es dueña del ticket mientras `pipeline_run_id` sea el suyo: `claim` lo asigna y `finish`
y `fail` lo comprueban con la fila bloqueada. Así, dos mensajes del mismo ticket (una reentrega de
la cola, un reproceso a mano) no lo analizan a la vez ni se pisan.

`finish` guarda todo el análisis y cambia el estado del ticket en **una** transacción: la interfaz
nunca ve un análisis a medias, y una corrida que falla antes no deja nada que limpiar.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from app.modules.rfp.models import ERROR_CLASS_MAX_LENGTH, RfpDepartmentSection, RfpMetadata, RfpPipelineRun, RfpTicket, utc_now
from nexova_shared.rfp import FailureCause, HandoffStatus, PipelineState, RunOutcome, TicketStatus, validate_transition
from sqlalchemy import Engine, text
from sqlmodel import Session, col, select

from .errors import PipelineError
from .handoff import AnalysisRecord


# Un ticket `running` más tiempo que este es de un proceso que murió. Tiene que ser mayor que el límite
# duro de la tarea (`task_queue.rfp.TIME_LIMIT_SECONDS`, 300 s) y que la reentrega de la cola (600 s).
STALE_AFTER_SECONDS = 900
STALE_ERROR_CLASS = "StaleRun"
STATEMENT_TIMEOUT_MS = 10_000


class NotReprocessableError(Exception):
    """El ticket no se puede volver a analizar. El mensaje dice por qué."""


@dataclass(frozen=True, slots=True)
class Claim:
    run_id: UUID
    attempt: int


class LostTicketError(PipelineError):
    """El ticket ya no es de esta corrida: no existe, terminó o lo reclamó otra. No se escribe nada."""


def _metadata_row(ticket_id: UUID, record: AnalysisRecord) -> RfpMetadata:
    values: dict[str, Any] = {} if record.metadata is None else record.metadata.model_dump(exclude={"rfp_id"})
    if record.payload is not None:
        values["departments_needed"] = [department.department_id.value for department in record.payload.departments]
    return RfpMetadata(
        ticket_id=ticket_id,
        is_rfp=record.classification.is_rfp,
        classification_confidence=record.classification.confidence,
        classification_reason=record.classification.reason,
        readability=record.readability,
        readability_note=record.readability_note,
        markdown_chars=record.size.chars,
        markdown_words=record.size.words,
        markdown_tokens_estimated=record.size.tokens_estimated,
        **values,
    )


class TicketStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @contextmanager
    def _session(self) -> Iterator[Session]:
        with Session(self.engine) as session:
            if self.engine.dialect.name == "postgresql":
                session.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
            yield session

    def claim(self, ticket_id: UUID, task_id: str) -> Claim | None:
        """Se queda el ticket, o `None` si no existe, ya terminó o lo está analizando otra tarea.

        Un ticket `running` de **esta** tarea sí se retoma: la cola la ha reentregado porque el
        proceso anterior murió.
        """
        with self._session() as session:
            ticket = session.get(RfpTicket, ticket_id, with_for_update=True)
            if ticket is None or ticket.status != TicketStatus.ANALIZANDO:
                return None
            if ticket.pipeline_state == PipelineState.RUNNING and ticket.pipeline_task_id != task_id and not _is_stale(ticket):
                return None
            now = utc_now()
            claim = Claim(run_id=uuid4(), attempt=ticket.pipeline_attempts + 1)
            ticket.pipeline_state = PipelineState.RUNNING
            ticket.pipeline_attempts = claim.attempt
            ticket.pipeline_task_id = task_id
            ticket.pipeline_run_id = claim.run_id
            ticket.pipeline_started_at = ticket.updated_at = now
            session.add(ticket)
            session.commit()
            return claim

    def _owned(self, session: Session, ticket_id: UUID, run_id: UUID) -> RfpTicket:
        """El ticket, bloqueado, si sigue siendo de esta corrida (`pipeline_run_id`)."""
        ticket = session.get(RfpTicket, ticket_id, with_for_update=True)
        if ticket is None or ticket.status != TicketStatus.ANALIZANDO or ticket.pipeline_run_id != run_id:
            raise LostTicketError("the ticket does not belong to this run")
        return ticket

    def finish(self, ticket_id: UUID, run_id: UUID, record: AnalysisRecord) -> None:
        payload = record.payload
        with self._session() as session:
            ticket = self._owned(session, ticket_id, run_id)
            session.add(_metadata_row(ticket_id, record))
            for department in payload.departments if payload else []:
                row = department.model_dump(mode="json")
                session.add(RfpDepartmentSection(ticket_id=ticket_id, department_id=row["department_id"], key_aspects=row["key_aspects"],
                                                 open_questions=row["open_questions"], source_excerpts=row["source_excerpts"]))
            target = TicketStatus.DESCARTADO if payload is None else TicketStatus.ANALISIS_COMPLETO
            ticket.status = validate_transition(ticket.status, target)
            if payload is not None:
                ticket.rfp_id = payload.rfp_id
                ticket.handoff_status = HandoffStatus.PENDING
                ticket.handoff_payload = payload.model_dump(mode="json")
            # Con algún departamento, el ticket queda ya en cola para la Parte 2 (`rfp_response`): en la misma
            # transacción, para que nadie lo vea parado entre un pipeline y el otro. El mensaje lo publica la tarea.
            ticket.pipeline_state = PipelineState.QUEUED if payload is not None and payload.departments else None
            ticket.last_error_class = ticket.last_error_cause = ticket.last_error_at = None
            ticket.updated_at = utc_now()
            session.add(ticket)
            session.commit()

    def record_run(self, ticket_id: UUID, claim: Claim, outcome: RunOutcome, started_at: datetime, trace: dict[str, Any]) -> None:
        with self._session() as session:
            session.add(_run_row(ticket_id, claim, outcome, started_at, trace))
            session.commit()

    def fail(self, ticket_id: UUID, claim: Claim, *, error_class: str, cause: FailureCause, will_retry: bool,
             started_at: datetime, trace: dict[str, Any]) -> None:
        """El ticket sigue en `analizando`: `queued` si la cola lo repite, `failed` si no. Con su trace."""
        with self._session() as session:
            ticket = self._owned(session, ticket_id, claim.run_id)
            _mark_error(ticket, PipelineState.QUEUED if will_retry else PipelineState.FAILED, error_class, cause)
            session.add(ticket)
            session.add(_run_row(ticket_id, claim, RunOutcome.FAILED, started_at, trace))
            session.commit()

    def recover_stale(self) -> list[UUID]:
        """Pasa a `failed` los tickets `running` que llevan más de `STALE_AFTER_SECONDS`. No los reencola."""
        with self._session() as session:
            limit = utc_now() - timedelta(seconds=STALE_AFTER_SECONDS)
            statement = (select(RfpTicket).where(col(RfpTicket.pipeline_state) == PipelineState.RUNNING, col(RfpTicket.pipeline_started_at) < limit)
                         .with_for_update(skip_locked=True))
            tickets = session.exec(statement).all()
            recovered = [ticket.ticket_id for ticket in tickets]
            for ticket in tickets:
                _mark_error(ticket, PipelineState.FAILED, STALE_ERROR_CLASS, FailureCause.STALE)
                ticket.pipeline_run_id = None  # si el proceso siguiera vivo, ya no puede escribir
                session.add(ticket)
            session.commit()
            return recovered

    def requeue(self, ticket_id: UUID) -> None:
        """Deja el ticket listo para otro mensaje de la cola. Lo encola quien llama."""
        with self._session() as session:
            ticket = session.get(RfpTicket, ticket_id, with_for_update=True)
            if ticket is None:
                raise NotReprocessableError("no existe ningún ticket con ese id")
            if ticket.status != TicketStatus.ANALIZANDO:
                raise NotReprocessableError(f"el ticket ya está en «{ticket.status}», que es un estado final")
            if ticket.pipeline_state == PipelineState.RUNNING and not _is_stale(ticket):
                raise NotReprocessableError("el ticket se está analizando ahora mismo")
            ticket.pipeline_state = PipelineState.QUEUED
            ticket.pipeline_run_id = None
            ticket.updated_at = utc_now()
            session.add(ticket)
            session.commit()

    def tickets(self, limit: int) -> list[RfpTicket]:
        with self._session() as session:
            rows = list(session.exec(select(RfpTicket).order_by(col(RfpTicket.created_at).desc()).limit(limit)).all())
            session.expunge_all()
            return rows

    def runs(self, ticket_id: UUID) -> list[RfpPipelineRun]:
        with self._session() as session:
            statement = select(RfpPipelineRun).where(RfpPipelineRun.ticket_id == ticket_id).order_by(col(RfpPipelineRun.started_at))
            rows = list(session.exec(statement).all())
            session.expunge_all()
            return rows


def _is_stale(ticket: RfpTicket) -> bool:
    started = ticket.pipeline_started_at
    if started is None:
        return True
    started = started if started.tzinfo else started.replace(tzinfo=UTC)  # SQLite no guarda la zona
    return utc_now() - started > timedelta(seconds=STALE_AFTER_SECONDS)


def _mark_error(ticket: RfpTicket, state: PipelineState, error_class: str, cause: FailureCause) -> None:
    ticket.pipeline_state = state
    ticket.last_error_class = error_class[:ERROR_CLASS_MAX_LENGTH]
    ticket.last_error_cause = cause
    ticket.last_error_at = ticket.updated_at = utc_now()


def _run_row(ticket_id: UUID, claim: Claim, outcome: RunOutcome, started_at: datetime, trace: dict[str, Any]) -> RfpPipelineRun:
    return RfpPipelineRun(run_id=claim.run_id, ticket_id=ticket_id, attempt=claim.attempt, outcome=outcome,
                          started_at=started_at, finished_at=utc_now(), trace=trace)
