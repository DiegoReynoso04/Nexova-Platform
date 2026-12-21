"""Lo que se guarda al terminar: las filas de la base y el contrato del paso a la Parte 2.

El contrato (`HandoffPayload`) está en `app.modules.rfp.handoff`: lo comparten este pipeline, que lo
escribe, y la API, que lo lee. Sin LLM: solo junta lo que los pasos anteriores ya validaron.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from app.modules.rfp.handoff import (
    Conflict,
    ConflictValue,
    DepartmentAnalysis,
    ExcerptRef,
    HandoffMetadata,
    HandoffPayload,
    KeyAspect,
    UnmappedRequest,
    Workstream,
)
from nexova_shared.rfp import DEPARTMENTS

from .classify import Classification
from .documents import DocumentSize
from .literal import unique
from .metadata import Metadata
from .state import RfpState


@dataclass(frozen=True, slots=True)
class AnalysisRecord:
    """Un análisis terminado. Con `payload=None`, el documento se descartó."""

    classification: Classification
    size: DocumentSize
    metadata: Metadata | None
    readability: dict[str, float] | None
    readability_note: str | None
    payload: HandoffPayload | None


def build_payload(state: RfpState) -> HandoffPayload:
    metadata = state["metadata"]
    fragments = {fragment.id: fragment for fragment in state["fragments"]}
    assigned = {assignment.department_id: assignment.fragment_ids for assignment in state["assignments"]}
    findings = {item.department_id: item for item in state.get("findings", [])}
    departments = [
        DepartmentAnalysis(
            department_id=department_id,
            name=DEPARTMENTS[department_id].name,
            owner=DEPARTMENTS[department_id].owner,
            key_aspects=[KeyAspect(**aspect.model_dump()) for aspect in findings[department_id].key_aspects],
            open_questions=findings[department_id].open_questions,
            source_excerpts=[ExcerptRef(id=fragments[name].id, start=fragments[name].start, end=fragments[name].end, preview=fragments[name].preview)
                             for name in fragment_ids],
        )
        for department_id, fragment_ids in assigned.items()
    ]
    synthesis = state["synthesis"]
    return HandoffPayload(
        ticket_id=UUID(state["ticket_id"]),
        rfp_id=metadata.rfp_id,
        metadata=HandoffMetadata(**metadata.model_dump(exclude={"rfp_id"}), departments_needed=list(assigned)),
        departments=departments,
        overview=synthesis.overview,
        workstreams=[Workstream(department_id=item.department.id, name=item.department.name, owner=item.department.owner,
                                request=item.request, asks=item.asks) for item in synthesis.workstreams],
        open_questions=unique(state.get("open_questions", [])),
        conflicts=[Conflict(topic=item.topic, description=item.description,
                            values=[ConflictValue(source=side.source, value=side.value) for side in item.values])
                   for item in state.get("conflicts", [])],
        unmapped_requests=[UnmappedRequest(request=item.request, reason=item.reason) for item in state["unmapped_requests"]],
    )


def analysis_record(state: RfpState, *, discarded: bool) -> AnalysisRecord:
    return AnalysisRecord(
        classification=state["classification"],
        size=state["size"],
        metadata=None if discarded else state["metadata"],
        readability=state.get("readability"),
        readability_note=state.get("readability_note"),
        payload=None if discarded else build_payload(state),
    )
