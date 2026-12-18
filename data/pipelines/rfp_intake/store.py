"""Lo único que el pipeline escribe en PostgreSQL: las tablas `rfp_*`, con los modelos de la API.

`finish` guarda todo el análisis y cambia el estado del ticket en **una** transacción: la interfaz
nunca ve un análisis a medias, y una corrida que falla antes no deja nada que limpiar.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from app.modules.rfp.models import RfpDepartmentSection, RfpMetadata, RfpTicket, utc_now
from nexova_shared.rfp import HandoffStatus, TicketStatus, validate_transition
from sqlalchemy import Engine
from sqlmodel import Session

from .errors import PipelineError
from .handoff import AnalysisRecord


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

    def _owned(self, session: Session, ticket_id: UUID, run_id: UUID) -> RfpTicket:
        """El ticket, bloqueado, si sigue siendo de esta corrida (`pipeline_run_id`)."""
        ticket = session.get(RfpTicket, ticket_id, with_for_update=True)
        if ticket is None or ticket.status != TicketStatus.ANALIZANDO or ticket.pipeline_run_id != run_id:
            raise LostTicketError("the ticket does not belong to this run")
        return ticket

    def finish(self, ticket_id: UUID, run_id: UUID, record: AnalysisRecord) -> None:
        payload = record.payload
        with Session(self.engine) as session:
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
            ticket.pipeline_state = None
            ticket.last_error_class = ticket.last_error_cause = ticket.last_error_at = None
            ticket.updated_at = utc_now()
            session.add(ticket)
            session.commit()
