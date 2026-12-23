"""Tablas de la recepción de RFPs (SQLModel), en la base PostgreSQL de Supabase.

PostgreSQL es la fuente de verdad del ticket, de sus metadatos y de los aspectos clave por
departamento (BRIEFING del Hito 9 §2.3). Las leen la API (`service.py`) y el pipeline del
worker (`data/pipelines/rfp_intake/store.py`), que importa este módulo sin cargar FastAPI.

- `rfp_tickets`: una fila por PDF subido. El estado de negocio es `business_status`: `status`
  (Parte 1) o, cuando empieza la Parte 2, `response_status`. `pipeline_*` y `last_error_*` son el
  estado técnico, aparte; `handoff_*`, el paso a la Parte 2, y `handoff_p3_*`, a la Parte 3.
- `rfp_metadata` (1:1): la clasificación, los metadatos extraídos, la legibilidad y el
  tamaño del Markdown.
- `rfp_department_sections`: una fila por departamento activo, con su último borrador y su
  evaluación. `approval_status`, `approver` y `approved_at` son de la Parte 3: siempre a `NULL`.
- `rfp_pipeline_runs`: una fila por corrida terminada de cualquiera de los dos pipelines, con su trace.
- `rfp_section_iterations`: una fila por vuelta del ciclo generador-evaluador de cada sección.

**No entran en `init_db`:** las crea `migrate.py`, a mano, como `telemetry_events`.
`JSON().with_variant(JSONB)` deja crear las mismas tablas en SQLite en los tests. El
vocabulario y sus valores están en `nexova_shared.rfp`.
"""

from collections.abc import Iterable
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from nexova_shared.rfp import (
    CURRENCY_BY_HQ,
    INITIAL_STATUS,
    INTAKE_STATUSES,
    RESPONSE_STATUSES,
    ClientHq,
    Currency,
    DepartmentId,
    FailureCause,
    HandoffStatus,
    PipelineName,
    PipelineState,
    ResponseHandoffStatus,
    RunOutcome,
    SectionStatus,
    TicketStatus,
)
from sqlalchemy import JSON, CheckConstraint, ColumnElement, DateTime, ForeignKeyConstraint, String, Text, and_, column, or_
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

VOCABULARY_MAX_LENGTH = 32
NAME_MAX_LENGTH = 255
PATH_MAX_LENGTH = 255
CURRENCY_LENGTH = 3
ERROR_CLASS_MAX_LENGTH = 200

# `none_as_null`: un `None` de Python es un `NULL` de SQL, no el `null` de JSON.
_JSON = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


def utc_now() -> datetime:
    return datetime.now(UTC)


def _one_of(name: str, vocabulary: Iterable[StrEnum]) -> ColumnElement[bool]:
    return column(name).in_([member.value for member in vocabulary])


class RfpTicket(SQLModel, table=True):
    __tablename__ = "rfp_tickets"
    __table_args__ = (
        CheckConstraint(_one_of("status", INTAKE_STATUSES), name="ck_rfp_tickets_status"),
        CheckConstraint(_one_of("pipeline_state", PipelineState), name="ck_rfp_tickets_pipeline_state"),
        CheckConstraint(_one_of("last_error_cause", FailureCause), name="ck_rfp_tickets_last_error_cause"),
        CheckConstraint(_one_of("handoff_status", HandoffStatus), name="ck_rfp_tickets_handoff_status"),
        CheckConstraint(column("pipeline_attempts") >= 0, name="ck_rfp_tickets_attempts_non_negative"),
        CheckConstraint(_one_of("response_status", RESPONSE_STATUSES), name="ck_rfp_tickets_response_status"),
        CheckConstraint(_one_of("handoff_p3_status", ResponseHandoffStatus), name="ck_rfp_tickets_handoff_p3_status"),
    )

    ticket_id: UUID = Field(default_factory=uuid4, primary_key=True)
    # La referencia que trae el propio documento; `NULL` si no la tiene (una RFP informal).
    rfp_id: str | None = Field(default=None, max_length=NAME_MAX_LENGTH)
    original_filename: str = Field(max_length=NAME_MAX_LENGTH)
    status: TicketStatus = Field(default=INITIAL_STATUS, sa_type=String(VOCABULARY_MAX_LENGTH))
    # Relativa a la raíz del repositorio: `data/raw/rfp/<ticket_id>.pdf`.
    raw_pdf_path: str = Field(max_length=PATH_MAX_LENGTH)
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True), index=True)
    updated_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))

    pipeline_state: PipelineState | None = Field(default=PipelineState.QUEUED, sa_type=String(VOCABULARY_MAX_LENGTH), index=True)
    pipeline_attempts: int = Field(default=0)
    pipeline_task_id: str | None = Field(default=None, max_length=64)
    pipeline_run_id: UUID | None = Field(default=None)
    pipeline_started_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    # Clase y causa, nunca el mensaje de la excepción.
    last_error_class: str | None = Field(default=None, max_length=ERROR_CLASS_MAX_LENGTH)
    last_error_cause: FailureCause | None = Field(default=None, sa_type=String(VOCABULARY_MAX_LENGTH))
    last_error_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))

    handoff_status: HandoffStatus | None = Field(default=None, sa_type=String(VOCABULARY_MAX_LENGTH))
    handoff_payload: dict[str, Any] | None = Field(default=None, sa_type=_JSON)

    # Parte 2. `status` se queda en `analisis_completo`; ver `business_status`.
    response_status: TicketStatus | None = Field(default=None, sa_type=String(VOCABULARY_MAX_LENGTH))
    handoff_p3_status: ResponseHandoffStatus | None = Field(default=None, sa_type=String(VOCABULARY_MAX_LENGTH))
    handoff_p3_payload: dict[str, Any] | None = Field(default=None, sa_type=_JSON)


def business_status(ticket: RfpTicket) -> TicketStatus:
    """El estado del ticket: el de la Parte 2 si ya empezó; si no, el de la Parte 1. Único sitio que lo decide."""
    return TicketStatus(ticket.response_status or ticket.status)


class RfpMetadata(SQLModel, table=True):
    __tablename__ = "rfp_metadata"
    __table_args__ = (
        CheckConstraint(_one_of("client_hq", ClientHq), name="ck_rfp_metadata_client_hq"),
        # La moneda es siempre la de la sede (BRIEFING §5): la base tampoco acepta otra. Las dos
        # a `NULL` o ninguna: sin los `IS NOT NULL`, una comparación con `NULL` dejaría pasar la fila.
        CheckConstraint(
            or_(
                and_(column("client_hq").is_(None), column("currency").is_(None)),
                and_(
                    column("client_hq").is_not(None),
                    column("currency").is_not(None),
                    or_(*(and_(column("client_hq") == hq.value, column("currency") == currency.value)
                          for hq, currency in CURRENCY_BY_HQ.items())),
                ),
            ),
            name="ck_rfp_metadata_currency_follows_hq",
        ),
        CheckConstraint(
            and_(column("classification_confidence") >= 0, column("classification_confidence") <= 1),
            name="ck_rfp_metadata_confidence",
        ),
    )

    ticket_id: UUID = Field(primary_key=True, foreign_key="rfp_tickets.ticket_id")
    is_rfp: bool
    classification_confidence: float
    classification_reason: str = Field(sa_type=Text)

    client_name: str | None = Field(default=None, max_length=NAME_MAX_LENGTH)
    client_hq: ClientHq | None = Field(default=None, sa_type=String(VOCABULARY_MAX_LENGTH))
    currency: Currency | None = Field(default=None, sa_type=String(CURRENCY_LENGTH))
    services_requested: list[str] | None = Field(default=None, sa_type=_JSON)
    scope: list[str] | None = Field(default=None, sa_type=_JSON)
    # Tal como lo escribe el documento: «by August 23rd» no tiene año y no se inventa.
    deadline: str | None = Field(default=None, sa_type=Text)
    budget_range: str | None = Field(default=None, sa_type=Text)
    departments_needed: list[str] | None = Field(default=None, sa_type=_JSON)

    # Métricas de legibilidad, o `NULL` con su motivo (`readability_note`).
    readability: dict[str, Any] | None = Field(default=None, sa_type=_JSON)
    readability_note: str | None = Field(default=None, sa_type=Text)
    markdown_chars: int
    markdown_words: int
    markdown_tokens_estimated: int


class RfpDepartmentSection(SQLModel, table=True):
    __tablename__ = "rfp_department_sections"
    __table_args__ = (
        CheckConstraint(_one_of("department_id", DepartmentId), name="ck_rfp_department_sections_department"),
        CheckConstraint(_one_of("section_status", SectionStatus), name="ck_rfp_department_sections_section_status"),
        CheckConstraint(column("iteration") >= 1, name="ck_rfp_department_sections_iteration"),
    )

    ticket_id: UUID = Field(primary_key=True, foreign_key="rfp_tickets.ticket_id")
    department_id: DepartmentId = Field(primary_key=True, sa_type=String(VOCABULARY_MAX_LENGTH))
    key_aspects: list[dict[str, Any]] = Field(sa_type=_JSON)
    open_questions: list[str] = Field(sa_type=_JSON)
    source_excerpts: list[dict[str, Any]] = Field(sa_type=_JSON)
    # Parte 2: el último borrador y su evaluación (`NULL` mientras se evalúa). La historia, en `rfp_section_iterations`.
    draft_content: str | None = Field(default=None, sa_type=Text)
    evaluation_results: dict[str, Any] | None = Field(default=None, sa_type=_JSON)
    # Parte 3. Sin usar.
    approval_status: str | None = Field(default=None, max_length=VOCABULARY_MAX_LENGTH)
    approver: str | None = Field(default=None, max_length=NAME_MAX_LENGTH)
    approved_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    # Parte 2. `NULL` hasta que el generador empieza.
    iteration: int | None = Field(default=None)
    section_status: SectionStatus | None = Field(default=None, sa_type=String(VOCABULARY_MAX_LENGTH))
    updated_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class RfpPipelineRun(SQLModel, table=True):
    __tablename__ = "rfp_pipeline_runs"
    __table_args__ = (
        CheckConstraint(_one_of("outcome", RunOutcome), name="ck_rfp_pipeline_runs_outcome"),
        CheckConstraint(_one_of("pipeline", PipelineName), name="ck_rfp_pipeline_runs_pipeline"),
    )

    run_id: UUID = Field(primary_key=True)
    ticket_id: UUID = Field(foreign_key="rfp_tickets.ticket_id", index=True)
    attempt: int
    outcome: RunOutcome = Field(sa_type=String(VOCABULARY_MAX_LENGTH))
    started_at: datetime = Field(sa_type=DateTime(timezone=True))
    finished_at: datetime = Field(sa_type=DateTime(timezone=True))
    trace: dict[str, Any] = Field(sa_type=_JSON)
    # Con valor por defecto en la base: las corridas anteriores a la Parte 2 son todas de recepción.
    pipeline: PipelineName = Field(default=PipelineName.INTAKE, sa_type=String(VOCABULARY_MAX_LENGTH),
                                   sa_column_kwargs={"server_default": PipelineName.INTAKE.value})


class RfpSectionIteration(SQLModel, table=True):
    __tablename__ = "rfp_section_iterations"
    __table_args__ = (
        ForeignKeyConstraint(["ticket_id", "department_id"], ["rfp_department_sections.ticket_id", "rfp_department_sections.department_id"],
                             name="fk_rfp_section_iterations_section"),
        CheckConstraint(column("iteration") >= 1, name="ck_rfp_section_iterations_iteration"),
    )

    ticket_id: UUID = Field(primary_key=True)
    department_id: DepartmentId = Field(primary_key=True, sa_type=String(VOCABULARY_MAX_LENGTH))
    iteration: int = Field(primary_key=True, sa_column_kwargs={"autoincrement": False})
    run_id: UUID
    draft_content: str = Field(sa_type=Text)
    # Los fragmentos de la base de conocimiento que el generador dice haber usado (su cita, no su texto).
    sources: list[str] = Field(sa_type=_JSON)
    evaluation_results: dict[str, Any] = Field(sa_type=_JSON)
    overall_pass: bool
    duration_ms: int
    llm_calls: int
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))


# En orden de creación: las demás dependen de `rfp_tickets`.
RFP_TABLES = (
    RfpTicket.__table__,  # type: ignore[attr-defined]
    RfpMetadata.__table__,  # type: ignore[attr-defined]
    RfpDepartmentSection.__table__,  # type: ignore[attr-defined]
    RfpPipelineRun.__table__,  # type: ignore[attr-defined]
    RfpSectionIteration.__table__,  # type: ignore[attr-defined]
)
