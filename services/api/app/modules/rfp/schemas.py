"""Contrato HTTP de la recepción de RFPs (SPECS Parte M). Pydantic puro: ninguna ruta devuelve un objeto ORM.

El estado de negocio (`status`) y el técnico (`pipeline`) van separados. De un fallo solo
sale la causa, de un vocabulario cerrado; la clase de la excepción se queda en la base
(`scripts/rfp_tickets.py`) y su mensaje, en ningún sitio.
"""

from datetime import datetime
from uuid import UUID

from nexova_shared.rfp import (
    ClientHq,
    Currency,
    DepartmentId,
    FailureCause,
    HandoffStatus,
    PipelineState,
    RunOutcome,
    TicketStatus,
)
from pydantic import BaseModel, ConfigDict

from .handoff import Conflict, ExcerptRef, KeyAspect, UnmappedRequest, Workstream


class _Read(BaseModel):
    model_config = ConfigDict(frozen=True)


class RfpTicketAccepted(_Read):
    """`202 Accepted`: el ticket existe y su análisis está en la cola. Se sigue en `Location`."""

    ticket_id: UUID
    status: TicketStatus


class PipelineStatus(_Read):
    """Estado técnico. `state` es `null` cuando el análisis terminó (bien o con descarte)."""

    state: PipelineState | None
    attempts: int
    error_cause: FailureCause | None
    error_at: datetime | None


class RfpTicketSummary(_Read):
    ticket_id: UUID
    original_filename: str
    status: TicketStatus
    pipeline: PipelineStatus
    client_name: str | None
    departments: list[DepartmentId]
    created_at: datetime
    updated_at: datetime


class RfpClassification(_Read):
    is_rfp: bool
    confidence: float
    reason: str


class RfpReadability(_Read):
    flesch_kincaid_grade: float
    gunning_fog: float
    flesch_reading_ease: float


class RfpDocument(_Read):
    """Tamaño y legibilidad del Markdown convertido. Sin métricas, `readability_note` dice por qué."""

    markdown_chars: int
    markdown_words: int
    markdown_tokens_estimated: int
    readability: RfpReadability | None
    readability_note: str | None


class RfpMetadataRead(_Read):
    client_name: str | None
    client_hq: ClientHq | None
    currency: Currency | None
    services_requested: list[str]
    scope: list[str]
    deadline: str | None
    budget_range: str | None


class RfpDepartmentRead(_Read):
    department_id: DepartmentId
    name: str
    owner: str
    key_aspects: list[KeyAspect]
    open_questions: list[str]
    source_excerpts: list[ExcerptRef]


class RfpAnalysisSummary(_Read):
    """El resumen del sintetizador: «qué pedir a quién», dudas, conflictos y lo que nadie cubre."""

    overview: str
    workstreams: list[Workstream]
    open_questions: list[str]
    conflicts: list[Conflict]
    unmapped_requests: list[UnmappedRequest]


class RfpRunNode(_Read):
    name: str
    duration_ms: int
    ok: bool


class RfpRunSummary(_Read):
    """La última corrida del pipeline, sin el detalle del trace."""

    run_id: UUID
    attempt: int
    outcome: RunOutcome
    started_at: datetime
    finished_at: datetime
    nodes: list[RfpRunNode]
    departments: list[DepartmentId]
    llm_calls: int


class RfpTicketDetail(RfpTicketSummary):
    rfp_id: str | None
    classification: RfpClassification | None
    document: RfpDocument | None
    metadata: RfpMetadataRead | None
    department_sections: list[RfpDepartmentRead]
    summary: RfpAnalysisSummary | None
    handoff_status: HandoffStatus | None
    last_run: RfpRunSummary | None
