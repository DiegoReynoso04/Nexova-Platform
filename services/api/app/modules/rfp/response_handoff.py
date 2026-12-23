"""Contrato del paso a la Parte 3 (`rfp_tickets.handoff_p3_payload`), versionado.

Lo produce el nodo `synthesize_p3` del pipeline (`data/pipelines/rfp_response`) cuando todas las
secciones han terminado su ciclo, y lo consumirá la aprobación por departamento de la Parte 3.
Documento: docs/rfp/handoff-p3-contract.es.md; esquema JSON generado de estos modelos:
docs/rfp/handoff-p3-schema.json (un test comprueba que coinciden).

Cambiar un campo o su significado obliga a subir `RESPONSE_HANDOFF_VERSION`.
"""

from typing import Literal
from uuid import UUID

from nexova_shared.rfp import ClientHq, Currency, DepartmentId, SectionStatus
from pydantic import BaseModel, ConfigDict

from app.modules.rfp.evaluation import EvaluationResult

RESPONSE_HANDOFF_VERSION = "1.0"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ResponseSection(_Frozen):
    """La sección de un departamento, aprobada por los evaluadores o pendiente de una persona."""

    department_id: DepartmentId
    name: str
    owner: str
    section_status: Literal[SectionStatus.PASSED, SectionStatus.NEEDS_HUMAN_REVIEW]
    iterations: int
    draft_content: str
    # Siempre la del borrador que va con ella.
    evaluation: EvaluationResult
    # Los apartados de la base de conocimiento que el generador dice haber usado.
    sources: list[str]


class ResponseHandoff(_Frozen):
    contract_version: Literal["1.0"] = RESPONSE_HANDOFF_VERSION
    ticket_id: UUID
    rfp_id: str | None
    client_name: str | None
    client_hq: ClientHq | None
    # La moneda de la propuesta sale de la sede (BRIEFING §5); sin sede confirmada, `null`.
    currency: Currency | None
    # Alguna sección agotó su límite de iteraciones.
    needs_human_review: bool
    # Una por departamento activo, en el orden del handoff de la Parte 1.
    departments: list[ResponseSection]

    def document(self) -> dict:
        return self.model_dump(mode="json", by_alias=True)
