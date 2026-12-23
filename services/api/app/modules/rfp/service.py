"""Tickets de RFP: crear y encolar, listar y leer. Nada del pipeline se ejecuta aquí."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO
from uuid import UUID, uuid4

from nexova_shared.rfp import DEPARTMENTS, INITIAL_STATUS, MAX_ITERATIONS, DepartmentId, PipelineName
from sqlmodel import Session, col, select
from task_queue.client import TaskQueueClient
from task_queue.client import TaskQueueUnavailableError as QueueDownError
from task_queue.names import RFP_INTAKE_TASK

from app.core.errors import ApiError, TaskQueueUnavailableError

from .files import RAW_PDF_PREFIX, clean_filename, delete_pdf, pdf_name, read_pdf, save_pdf
from .models import RfpDepartmentSection, RfpMetadata, RfpPipelineRun, RfpSectionIteration, RfpTicket, business_status
from .schemas import (
    PipelineStatus,
    RfpAnalysisSummary,
    RfpClassification,
    RfpDepartmentRead,
    RfpDocument,
    RfpMetadataRead,
    RfpReadability,
    RfpRunSummary,
    RfpSectionDraft,
    RfpSectionIterationRead,
    RfpTicketAccepted,
    RfpTicketDetail,
    RfpTicketSummary,
)

_DEPARTMENT_ORDER = list(DepartmentId)


class RfpTicketNotFoundError(ApiError):
    def __init__(self) -> None:
        super().__init__(404, "rfp_ticket_not_found", "rfp ticket not found")


@dataclass(frozen=True, slots=True)
class ReceivedPdf:
    name: str
    content: bytes


def receive_pdf(filename: str | None, content_type: str | None, stream: BinaryIO) -> ReceivedPdf:
    name = clean_filename(filename)
    return ReceivedPdf(name, read_pdf(name, content_type, stream))


def create_ticket(session: Session, queue: TaskQueueClient, directory: Path, pdf: ReceivedPdf, *, owner_id: str) -> RfpTicketAccepted:
    """Guarda el PDF, crea el ticket en `analizando` y encola su análisis.

    El mensaje lleva solo el `ticket_id` y se publica después del `commit`: el worker
    siempre encuentra la fila. Si la base o la cola fallan, no queda ni ticket ni archivo.
    """
    ticket_id = uuid4()
    path = save_pdf(directory, ticket_id, pdf.content)
    try:
        ticket = RfpTicket(ticket_id=ticket_id, original_filename=pdf.name, raw_pdf_path=f"{RAW_PDF_PREFIX}/{pdf_name(ticket_id)}")
        session.add(ticket)
        session.commit()
    except BaseException:
        delete_pdf(path)
        raise
    try:
        queue.submit(RFP_INTAKE_TASK, {"ticket_id": str(ticket_id)}, owner_id=owner_id)
    except QueueDownError:
        session.delete(ticket)
        session.commit()
        delete_pdf(path)
        raise TaskQueueUnavailableError() from None
    return RfpTicketAccepted(ticket_id=ticket_id, status=INITIAL_STATUS)


def _pipeline(ticket: RfpTicket) -> PipelineStatus:
    return PipelineStatus(
        state=ticket.pipeline_state,
        attempts=ticket.pipeline_attempts,
        error_cause=ticket.last_error_cause,
        error_at=ticket.last_error_at,
    )


def _departments(values: Sequence[str] | None) -> list[DepartmentId]:
    return [department for department in _DEPARTMENT_ORDER if department in (values or ())]


def _summary_fields(ticket: RfpTicket, metadata: RfpMetadata | None) -> dict[str, Any]:
    return {
        "ticket_id": ticket.ticket_id,
        "original_filename": ticket.original_filename,
        "status": business_status(ticket),
        "pipeline": _pipeline(ticket),
        "client_name": metadata.client_name if metadata else None,
        "departments": _departments(metadata.departments_needed if metadata else None),
        "handoff_p3_status": ticket.handoff_p3_status,
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
    }


def list_tickets(session: Session, limit: int) -> list[RfpTicketSummary]:
    """Los más recientes primero, con una sola consulta (`LEFT JOIN` con los metadatos)."""
    statement = (
        select(RfpTicket, RfpMetadata)
        .join(RfpMetadata, col(RfpMetadata.ticket_id) == col(RfpTicket.ticket_id), isouter=True)
        .order_by(col(RfpTicket.created_at).desc(), col(RfpTicket.ticket_id))
        .limit(limit)
    )
    return [RfpTicketSummary(**_summary_fields(ticket, metadata)) for ticket, metadata in session.exec(statement).all()]


def _document(metadata: RfpMetadata) -> RfpDocument:
    return RfpDocument(
        markdown_chars=metadata.markdown_chars,
        markdown_words=metadata.markdown_words,
        markdown_tokens_estimated=metadata.markdown_tokens_estimated,
        readability=RfpReadability(**metadata.readability) if metadata.readability else None,
        readability_note=metadata.readability_note,
    )


def _draft(section: RfpDepartmentSection) -> RfpSectionDraft | None:
    if section.section_status is None:
        return None
    return RfpSectionDraft.model_validate({
        "section_status": section.section_status,
        "iteration": section.iteration,
        "max_iterations": MAX_ITERATIONS,
        "content": section.draft_content,
        "evaluation": section.evaluation_results,
        "updated_at": section.updated_at,
    })


def _sections(session: Session, ticket_id: UUID) -> list[RfpDepartmentRead]:
    rows = session.exec(select(RfpDepartmentSection).where(RfpDepartmentSection.ticket_id == ticket_id)).all()
    sections = {DepartmentId(row.department_id): row for row in rows}
    return [
        RfpDepartmentRead.model_validate({
            "department_id": department,
            "name": DEPARTMENTS[department].name,
            "owner": DEPARTMENTS[department].owner,
            "key_aspects": sections[department].key_aspects,
            "open_questions": sections[department].open_questions,
            "source_excerpts": sections[department].source_excerpts,
            "draft": _draft(sections[department]),
        })
        for department in _DEPARTMENT_ORDER
        if department in sections
    ]


def _analysis_summary(payload: dict[str, Any] | None) -> RfpAnalysisSummary | None:
    if payload is None:
        return None
    return RfpAnalysisSummary.model_validate({name: payload[name] for name in RfpAnalysisSummary.model_fields})


def _last_run(session: Session, ticket_id: UUID, pipeline: PipelineName) -> RfpRunSummary | None:
    run = session.exec(
        select(RfpPipelineRun).where(RfpPipelineRun.ticket_id == ticket_id, RfpPipelineRun.pipeline == pipeline)
        .order_by(col(RfpPipelineRun.started_at).desc()).limit(1)
    ).first()
    if run is None:
        return None
    return RfpRunSummary.model_validate({
        "run_id": run.run_id,
        "attempt": run.attempt,
        "outcome": run.outcome,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "nodes": run.trace.get("nodes", []),
        "departments": run.trace.get("departments", []),
        "llm_calls": run.trace.get("llm_calls", 0),
    })


def get_ticket(session: Session, ticket_id: UUID) -> RfpTicketDetail:
    ticket = session.get(RfpTicket, ticket_id)
    if ticket is None:
        raise RfpTicketNotFoundError()
    metadata = session.get(RfpMetadata, ticket_id)
    return RfpTicketDetail(
        **_summary_fields(ticket, metadata),
        rfp_id=ticket.rfp_id,
        classification=RfpClassification(
            is_rfp=metadata.is_rfp, confidence=metadata.classification_confidence, reason=metadata.classification_reason
        ) if metadata else None,
        document=_document(metadata) if metadata else None,
        metadata=RfpMetadataRead(
            client_name=metadata.client_name,
            client_hq=metadata.client_hq,
            currency=metadata.currency,
            services_requested=metadata.services_requested or [],
            scope=metadata.scope or [],
            deadline=metadata.deadline,
            budget_range=metadata.budget_range,
        ) if metadata and metadata.is_rfp else None,
        department_sections=_sections(session, ticket_id),
        summary=_analysis_summary(ticket.handoff_payload),
        handoff_status=ticket.handoff_status,
        last_run=_last_run(session, ticket_id, PipelineName.INTAKE),
        last_response_run=_last_run(session, ticket_id, PipelineName.RESPONSE),
    )


def list_iterations(session: Session, ticket_id: UUID) -> list[RfpSectionIterationRead]:
    """La historia del ciclo, por departamento y en orden. Vacía si la respuesta no ha terminado ninguna vuelta."""
    if session.get(RfpTicket, ticket_id) is None:
        raise RfpTicketNotFoundError()
    rows = session.exec(select(RfpSectionIteration).where(RfpSectionIteration.ticket_id == ticket_id)).all()
    rows = sorted(rows, key=lambda row: (_DEPARTMENT_ORDER.index(DepartmentId(row.department_id)), row.iteration))
    return [RfpSectionIterationRead.model_validate({
        "department_id": row.department_id,
        "iteration": row.iteration,
        "draft_content": row.draft_content,
        "evaluation": row.evaluation_results,
        "overall_pass": row.overall_pass,
        "sources": row.sources,
        "duration_ms": row.duration_ms,
        "llm_calls": row.llm_calls,
        "created_at": row.created_at,
    }) for row in rows]
