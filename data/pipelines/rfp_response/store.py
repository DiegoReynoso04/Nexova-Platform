"""Lo que la respuesta escribe en PostgreSQL, con los modelos de la API y las reglas de la Parte 1.

`ResponseStore.claim` se queda el ticket y devuelve un `ResponseRun`. Cada método de `ResponseRun` es
una transacción corta que bloquea la fila del ticket y comprueba que la corrida sigue siendo su dueña
(`pipeline_run_id`). Así, las secciones que terminan a la vez no se pisan y una corrida que perdió el
ticket no escribe nada.

Cada iteración se guarda al terminar: si la corrida falla a mitad, la siguiente sigue desde ahí.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from app.modules.rfp.evaluation import EvaluationResult
from app.modules.rfp.models import RfpDepartmentSection, RfpPipelineRun, RfpSectionIteration, RfpTicket, business_status, utc_now
from app.modules.rfp.response_handoff import ResponseHandoff
from nexova_shared.rfp import (DepartmentId, FailureCause, HandoffStatus, PipelineName, PipelineState, ResponseHandoffStatus, RunOutcome,
                               SectionStatus, TicketStatus, validate_transition)
from rfp_intake.store import LostTicketError, NotReprocessableError, TicketStore, _is_stale, _mark_error
from sqlmodel import Session, col, select

IN_PROGRESS = (TicketStatus.GENERANDO_BORRADOR, TicketStatus.EN_EVALUACION)
FINISHED_SECTION = (SectionStatus.PASSED, SectionStatus.NEEDS_HUMAN_REVIEW)


@dataclass(frozen=True, slots=True)
class StoredSection:
    """Hasta dónde llegó una sección: su última iteración **evaluada** (0 si no hay ninguna)."""

    department_id: DepartmentId
    status: SectionStatus | None = None
    iteration: int = 0
    draft: str | None = None
    evaluation: EvaluationResult | None = None
    sources: tuple[str, ...] = ()

    @property
    def finished(self) -> bool:
        return self.status in FINISHED_SECTION


@dataclass(frozen=True, slots=True)
class IterationRecord:
    iteration: int
    draft: str
    sources: tuple[str, ...]
    evaluation: EvaluationResult
    status: SectionStatus
    duration_ms: int
    llm_calls: int


@dataclass(frozen=True, slots=True)
class Loaded:
    handoff: dict[str, Any]
    sections: dict[DepartmentId, StoredSection]


def _has_departments(ticket: RfpTicket) -> bool:
    return bool((ticket.handoff_payload or {}).get("departments"))


def _waiting(ticket: RfpTicket) -> bool:
    """El análisis terminó y nadie ha empezado la respuesta."""
    return (ticket.status == TicketStatus.ANALISIS_COMPLETO and ticket.response_status is None
            and ticket.handoff_status == HandoffStatus.PENDING and _has_departments(ticket))


class ResponseStore(TicketStore):
    """La misma base y las mismas sesiones que la recepción, con el reclamo de la respuesta."""

    def iterations(self, ticket_id: UUID) -> list[RfpSectionIteration]:
        with self._session() as session:
            rows = list(session.exec(select(RfpSectionIteration).where(RfpSectionIteration.ticket_id == ticket_id)
                                     .order_by(col(RfpSectionIteration.department_id), col(RfpSectionIteration.iteration))).all())
            session.expunge_all()
            return rows

    def is_queued(self, ticket_id: UUID) -> bool:
        """El análisis lo dejó listo para la respuesta: falta publicar su mensaje (o repetirlo, que no hace daño)."""
        with self._session() as session:
            ticket = session.get(RfpTicket, ticket_id)
            return ticket is not None and _waiting(ticket) and ticket.pipeline_state == PipelineState.QUEUED

    def queue_response(self, ticket_id: UUID) -> None:
        """Prepara un ticket para otro mensaje: uno con el análisis completo o una respuesta que falló."""
        with self._session() as session:
            ticket = session.get(RfpTicket, ticket_id, with_for_update=True)
            if ticket is None:
                raise NotReprocessableError("no existe ningún ticket con ese id")
            if ticket.pipeline_state == PipelineState.RUNNING and not _is_stale(ticket):
                raise NotReprocessableError("hay una corrida trabajando en el ticket ahora mismo")
            if ticket.handoff_p3_status is not None:
                raise NotReprocessableError("la respuesta ya está terminada")
            if ticket.status == TicketStatus.ANALISIS_COMPLETO and not _has_departments(ticket):
                raise NotReprocessableError("la solicitud no necesita a ningún departamento")
            if not _waiting(ticket) and ticket.response_status not in IN_PROGRESS:
                raise NotReprocessableError(f"el ticket está en «{business_status(ticket).value}» y hace falta «{TicketStatus.ANALISIS_COMPLETO.value}»")
            ticket.pipeline_state = PipelineState.QUEUED
            ticket.pipeline_run_id = None
            ticket.updated_at = utc_now()
            session.add(ticket)
            session.commit()

    def launch_failed(self, ticket_id: UUID, error_class: str) -> None:
        """El mensaje de la respuesta no se pudo publicar: se ve como un fallo técnico, no como una espera."""
        with self._session() as session:
            ticket = session.get(RfpTicket, ticket_id, with_for_update=True)
            if ticket is not None and _waiting(ticket) and ticket.pipeline_state == PipelineState.QUEUED:
                _mark_error(ticket, PipelineState.FAILED, error_class, FailureCause.INTERNAL)
                session.add(ticket)
                session.commit()

    def claim_response(self, ticket_id: UUID, task_id: str) -> ResponseRun | None:
        """Se queda el ticket y consume el handoff de la Parte 1, todo en una transacción. `None` si no puede.

        Un ticket a medias (`generando_borrador` o `en_evaluacion`) se retoma si falló, si lo repite la
        cola o si es de esta misma tarea (una reentrega).
        """
        with self._session() as session:
            ticket = session.get(RfpTicket, ticket_id, with_for_update=True)
            if ticket is None or ticket.pipeline_state is None:
                return None
            if ticket.pipeline_state == PipelineState.RUNNING and ticket.pipeline_task_id != task_id and not _is_stale(ticket):
                return None
            now, first = utc_now(), _waiting(ticket)
            if not first and (ticket.response_status not in IN_PROGRESS or ticket.handoff_p3_status is not None):
                return None
            if first:
                ticket.response_status = validate_transition(ticket.status, TicketStatus.GENERANDO_BORRADOR)
                ticket.handoff_status = HandoffStatus.CONSUMED
                ticket.last_error_class = ticket.last_error_cause = ticket.last_error_at = None
            run = ResponseRun(self, ticket_id, uuid4(), 1 if first else ticket.pipeline_attempts + 1)
            ticket.pipeline_state = PipelineState.RUNNING
            ticket.pipeline_attempts = run.attempt
            ticket.pipeline_task_id = task_id
            ticket.pipeline_run_id = run.run_id
            ticket.pipeline_started_at = ticket.updated_at = now
            session.add(ticket)
            session.commit()
            return run


@dataclass(frozen=True, slots=True)
class ResponseRun:
    """Una corrida que es dueña del ticket: todo lo que el grafo lee y escribe."""

    store: ResponseStore
    ticket_id: UUID
    run_id: UUID
    attempt: int

    @contextmanager
    def _owned(self) -> Iterator[tuple[Session, RfpTicket]]:
        with self.store._session() as session:
            ticket = session.get(RfpTicket, self.ticket_id, with_for_update=True)
            if ticket is None or ticket.pipeline_run_id != self.run_id or ticket.response_status not in IN_PROGRESS:
                raise LostTicketError("the ticket does not belong to this run")
            yield session, ticket
            ticket.updated_at = utc_now()
            session.add(ticket)
            session.commit()

    def _section(self, session: Session, department_id: DepartmentId) -> RfpDepartmentSection:
        section = session.get(RfpDepartmentSection, (self.ticket_id, department_id.value))
        if section is None:
            raise LookupError(f"the ticket has no section for {department_id.value}")
        section.updated_at = utc_now()
        session.add(section)
        return section

    def load(self) -> Loaded:
        with self._owned() as (session, ticket):
            rows = session.exec(select(RfpDepartmentSection).where(RfpDepartmentSection.ticket_id == self.ticket_id)).all()
            history = session.exec(select(RfpSectionIteration).where(RfpSectionIteration.ticket_id == self.ticket_id)
                                   .order_by(col(RfpSectionIteration.iteration))).all()
            last = {DepartmentId(item.department_id): item for item in history}
            sections = {}
            for row in rows:
                department, stored = DepartmentId(row.department_id), last.get(DepartmentId(row.department_id))
                status = SectionStatus(row.section_status) if row.section_status else None
                sections[department] = StoredSection(department, status) if stored is None else StoredSection(
                    department, status, stored.iteration, stored.draft_content, EvaluationResult.model_validate(stored.evaluation_results),
                    tuple(stored.sources))
            return Loaded(handoff=dict(ticket.handoff_payload or {}), sections=sections)

    def start_generation(self, department_id: DepartmentId, iteration: int) -> None:
        """El borrador y la evaluación anteriores siguen a la vista hasta que haya otros."""
        with self._owned() as (session, _):
            section = self._section(session, department_id)
            section.iteration, section.section_status = iteration, SectionStatus.GENERATING

    def start_evaluation(self, department_id: DepartmentId, iteration: int, draft: str) -> None:
        with self._owned() as (session, ticket):
            section = self._section(session, department_id)
            section.iteration, section.section_status = iteration, SectionStatus.EVALUATING
            section.draft_content, section.evaluation_results = draft, None
            if ticket.response_status == TicketStatus.GENERANDO_BORRADOR:  # el primero que llega; el ticket no vuelve atrás
                ticket.response_status = validate_transition(ticket.response_status, TicketStatus.EN_EVALUACION)

    def save_iteration(self, record: IterationRecord) -> None:
        department_id, document = record.evaluation.department_id, record.evaluation.document()
        with self._owned() as (session, _):
            section = self._section(session, department_id)
            section.iteration, section.section_status = record.iteration, record.status
            section.draft_content, section.evaluation_results = record.draft, document
            session.add(RfpSectionIteration(
                ticket_id=self.ticket_id, department_id=department_id, iteration=record.iteration, run_id=self.run_id,
                draft_content=record.draft, sources=list(record.sources), evaluation_results=document,
                overall_pass=record.evaluation.overall_pass, duration_ms=record.duration_ms, llm_calls=record.llm_calls))

    def finish(self, handoff: ResponseHandoff) -> None:
        with self._owned() as (_, ticket):
            if handoff.needs_human_review:
                ticket.response_status = validate_transition(ticket.response_status or "", TicketStatus.NEEDS_HUMAN_REVIEW)
            ticket.handoff_p3_payload = handoff.document()
            ticket.handoff_p3_status = ResponseHandoffStatus.READY
            ticket.pipeline_state = None
            ticket.last_error_class = ticket.last_error_cause = ticket.last_error_at = None

    def fail(self, *, error_class: str, cause: FailureCause, will_retry: bool, started_at: datetime, trace: dict[str, Any]) -> None:
        """El estado de negocio no cambia: solo el técnico. Con su trace."""
        with self._owned() as (session, ticket):
            _mark_error(ticket, PipelineState.QUEUED if will_retry else PipelineState.FAILED, error_class, cause)
            session.add(self._row(RunOutcome.FAILED, started_at, trace))

    def record(self, started_at: datetime, trace: dict[str, Any]) -> None:
        with self.store._session() as session:
            session.add(self._row(RunOutcome.COMPLETED, started_at, trace))
            session.commit()

    def _row(self, outcome: RunOutcome, started_at: datetime, trace: dict[str, Any]) -> RfpPipelineRun:
        return RfpPipelineRun(run_id=self.run_id, ticket_id=self.ticket_id, attempt=self.attempt, outcome=outcome, started_at=started_at,
                              finished_at=utc_now(), trace=trace, pipeline=PipelineName.RESPONSE)
