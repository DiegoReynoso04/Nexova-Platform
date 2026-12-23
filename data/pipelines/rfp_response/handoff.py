"""La entrada y la salida del pipeline: el handoff de la Parte 1, validado, y el de la Parte 3, sin LLM."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.modules.rfp.handoff import HandoffPayload
from app.modules.rfp.response_handoff import ResponseHandoff, ResponseSection
from nexova_shared.rfp import DepartmentId, SectionStatus
from pydantic import ValidationError
from rfp_intake.errors import PipelineError

from .store import StoredSection


class InvalidHandoffError(PipelineError):
    """El `handoff_payload` guardado no cumple el contrato. El mensaje no repite su contenido."""


def read_handoff(document: Mapping[str, Any]) -> HandoffPayload:
    """`docs/rfp/handoff-schema.json` se genera de `HandoffPayload`: validar con el modelo es validar con el esquema."""
    try:
        return HandoffPayload.model_validate(document)
    except ValidationError as error:
        fields = sorted({".".join(str(part) for part in item["loc"]) or "object" for item in error.errors()})
        raise InvalidHandoffError(f"the Part 1 handoff does not follow its contract: {', '.join(fields)[:200]}") from None


def synthesize(payload: HandoffPayload, sections: Mapping[DepartmentId, StoredSection]) -> ResponseHandoff:
    """Todas las secciones terminadas, también las que necesitan a una persona. Sin texto nuevo."""
    departments = []
    for department in payload.departments:
        section = sections[department.department_id]
        if not section.finished or section.draft is None or section.evaluation is None:
            raise ValueError(f"the section of {department.department_id.value} is not finished")
        departments.append(ResponseSection(
            department_id=department.department_id, name=department.name, owner=department.owner, section_status=section.status,
            iterations=section.iteration, draft_content=section.draft, evaluation=section.evaluation, sources=list(section.sources)))
    metadata = payload.metadata
    return ResponseHandoff(
        ticket_id=payload.ticket_id, rfp_id=payload.rfp_id, client_name=metadata.client_name, client_hq=metadata.client_hq,
        currency=metadata.currency, needs_human_review=any(item.section_status is SectionStatus.NEEDS_HUMAN_REVIEW for item in departments),
        departments=departments)
