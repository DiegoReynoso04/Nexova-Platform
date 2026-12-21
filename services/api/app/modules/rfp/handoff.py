"""Contrato del paso a la Parte 2 (`rfp_tickets.handoff_payload`), versionado.

Lo produce el nodo `persist_and_handoff` del pipeline (`data/pipelines/rfp_intake`) y lo
consumirán los generadores de borradores de la Parte 2. La API devuelve sus partes en el
detalle del ticket. Documento: docs/rfp/handoff-contract.es.md; esquema JSON generado de
estos modelos: docs/rfp/handoff-schema.json (un test comprueba que coinciden).

Cambiar un campo o su significado obliga a subir `HANDOFF_CONTRACT_VERSION`.
"""

from typing import Literal
from uuid import UUID

from nexova_shared.rfp import ClientHq, Currency, DepartmentId
from pydantic import BaseModel, ConfigDict

HANDOFF_CONTRACT_VERSION = "1.0"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class KeyAspect(_Frozen):
    """Un aspecto clave de un departamento, con los fragmentos de la RFP que lo sostienen."""

    aspect: str
    label: str
    value: str
    source_ids: list[str]


class ExcerptRef(_Frozen):
    """Referencia a un fragmento del Markdown (`data/raw/rfp/<ticket_id>.md`): `texto[start:end]`."""

    id: str
    start: int
    end: int
    preview: str


class DepartmentAnalysis(_Frozen):
    department_id: DepartmentId
    name: str
    owner: str
    key_aspects: list[KeyAspect]
    open_questions: list[str]
    source_excerpts: list[ExcerptRef]


class Workstream(_Frozen):
    """«Qué pedir a quién»: lo que el departamento tiene que aportar a la propuesta."""

    department_id: DepartmentId
    name: str
    owner: str
    request: str
    asks: list[str]


class ConflictValue(_Frozen):
    source: str
    value: str


class Conflict(_Frozen):
    """Dos fuentes dicen cosas distintas del mismo hecho. Se lista; no se resuelve."""

    topic: str
    description: str
    values: list[ConflictValue]


class UnmappedRequest(_Frozen):
    """Algo que pide la RFP y que ningún departamento de Nexova ofrece."""

    request: str
    reason: str


class HandoffMetadata(_Frozen):
    client_name: str | None
    client_hq: ClientHq | None
    currency: Currency | None
    services_requested: list[str]
    scope: list[str]
    deadline: str | None
    budget_range: str | None
    departments_needed: list[DepartmentId]


class HandoffPayload(_Frozen):
    contract_version: Literal["1.0"] = HANDOFF_CONTRACT_VERSION
    ticket_id: UUID
    rfp_id: str | None
    metadata: HandoffMetadata
    departments: list[DepartmentAnalysis]
    overview: str
    workstreams: list[Workstream]
    open_questions: list[str]
    conflicts: list[Conflict]
    unmapped_requests: list[UnmappedRequest]
